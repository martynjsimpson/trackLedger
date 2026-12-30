"""Acoustic fingerprints: generating them, indexing them, and comparing them.

Chromaprint through its own ``fpcalc`` tool. A fingerprint is a sequence of
32-bit sub-fingerprints, each describing roughly an eighth of a second of audio,
and two recordings of the same performance produce sequences that differ in a
small fraction of their bits.

Four things here are easy to get wrong, and each one is a correctness property
rather than a refinement:

**Comparison is alignment-aware, and is never string distance.** Two files of
the same recording are routinely offset from each other: an encoder adds priming
samples, a rip starts a fraction of a second early, a radio edit begins at the
second verse. The comparison therefore searches offsets and reports the best,
with the offset it found. The architecture forbids the alternative in as many
words — "Do not compare fingerprint strings via ordinary string distance" — and
it is forbidden because an edit distance over the printed form of a fingerprint
measures nothing about audio at all.

**Coverage is measured against the longer fingerprint.** This is the subtle one.
A 20-second radio edit matches the opening of a 40-second extended mix almost
perfectly, and if coverage were the overlap divided by the *shorter*
fingerprint, that pair would score 1.0 at full coverage and be classified as the
same recording. Measured against the longer one it scores 0.46, which is what it
is: a strong partial match, worth reviewing, not a full-track equivalence. This
was observed on fixtures before it was written down — see ADR-0021.

**A score is not a probability.** It is the fraction of bits that agree over the
aligned region. It is reported with its coverage, its offset and the duration
difference, and the interface labels it as evidence rather than confidence.
Thresholds are tuned on synthetic fixtures and configurable, and no accuracy is
claimed beyond those fixtures.

**A short prefix match does not establish equivalence.** Alternate mixes and
edits share introductions constantly. So a classification of "probably the same
recording" requires three things together: similarity, coverage of the longer
fingerprint, and corroborating duration. Any one of them alone gets a pair
looked at, never accepted.
"""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from trackledger.analysis.capabilities import (
    ExternalProgramFailedError,
    ExternalProgramTimeoutError,
    run_bounded,
)

if TYPE_CHECKING:
    from pathlib import Path

#: Audio shorter than this cannot fill Chromaprint's analysis window. Measured
#: against fpcalc 1.5.1 and 1.6.2 rather than taken from documentation.
TOO_SHORT_SECONDS = 3.0


def _is_too_short(duration_seconds: float | None) -> bool:
    """Whether a known duration explains an empty fingerprint.

    ``None`` means the catalogue has no duration for this file, which happens
    when its parse failed — and in that case "broken" is the better guess than
    "short", so this returns ``False`` and the outcome is recorded as a failure.
    """
    return duration_seconds is not None and duration_seconds < TOO_SHORT_SECONDS


__all__ = [
    "ALGORITHM",
    "CHROMAPRINT_ALGORITHM",
    "FINGERPRINT_BLOCK_KEYS",
    "TOO_SHORT_SECONDS",
    "VERSION",
    "FingerprintComparison",
    "FingerprintFailedError",
    "FingerprintResult",
    "FingerprintTooShortError",
    "block_keys",
    "compare",
    "compress",
    "decode_fingerprint",
    "encode_fingerprint",
    "generate",
]

ALGORITHM = "chromaprint"
VERSION = "v1"

#: Chromaprint's own algorithm selector. 2 is its default and the one AcoustID
#: uses; pinned explicitly so a future fpcalc changing its default does not
#: silently make every stored fingerprint incomparable with every new one.
CHROMAPRINT_ALGORITHM = 2

#: How many blocking keys a fingerprint contributes. Enough that two recordings
#: of the same performance reliably collide on at least one, few enough that the
#: index stays a few tens of rows per file rather than hundreds.
FINGERPRINT_BLOCK_KEYS = 24

#: Bits of each sampled sub-fingerprint used as a blocking key. The high bits
#: carry the coarsest features, so they survive re-encoding; using all 32 would
#: make a key so specific that a 128 kbps re-encode would never collide with its
#: source, and blocking is about recall.
_BLOCK_KEY_BITS = 20

#: Offsets searched when aligning two fingerprints, in sub-fingerprints. Each is
#: about 0.124 s, so this is roughly ±7 seconds — enough for an encoder's
#: priming, a sloppy rip and a missing count-in, and bounded so comparison stays
#: cheap enough for tens of thousands of pairs.
MAX_ALIGNMENT_OFFSET = 60

#: Below this many sub-fingerprints in the aligned region, a score means
#: nothing. Ten sub-fingerprints is 320 bits, at which the agreement of two
#: unrelated recordings is tightly concentrated around a half — about 2.8%
#: standard deviation — so a 0.85 threshold is still a long way from chance.
MIN_OVERLAP = 10

#: A fingerprint shorter than this describes too little audio to identify a
#: recording by.
#:
#: Twelve sub-fingerprints is roughly four seconds, and the relationship is not
#: linear: Chromaprint has to fill its analysis window before it emits anything,
#: so a 40-second file yields about 7.5 per second while a 4-second file yields
#: under 3 per second. Measured, not assumed — a 4-second fixture produced 11.
MIN_FINGERPRINT_LENGTH = 12

#: The sub-fingerprints in the first 120 seconds, which is what AcoustID holds.
_ACOUSTID_LENGTH = 948


class FingerprintFailedError(Exception):
    """A fingerprint could not be generated, and retrying might work."""


class FingerprintTooShortError(Exception):
    """There is not enough audio here to fingerprint.

    Distinct from :class:`FingerprintFailedError`, and the distinction is not
    pedantic. A two-second interlude, a sound effect or a locked groove is a
    perfectly good file that Chromaprint cannot describe, and it will never
    become describable however many times it is retried. Recording it as a
    failure would mark the run's coverage incomplete and re-attempt it on every
    full reanalysis, for ever, over something that is not wrong.
    """


@dataclass(frozen=True, slots=True)
class FingerprintResult:
    """One file's acoustic fingerprint."""

    algorithm: str
    version: str
    #: Chromaprint's raw sub-fingerprints.
    fingerprint: tuple[int, ...]
    #: The duration fpcalc reported for what it analysed.
    analysed_seconds: float
    #: Whether the analysis was cut short by the configured length, so the
    #: fingerprint describes the opening of the track rather than all of it.
    truncated: bool
    comparison_domain: str
    duration_ms: int
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FingerprintComparison:
    """The result of aligning two fingerprints."""

    #: Fraction of bits agreeing over the aligned region. Evidence, not
    #: probability.
    score: float
    #: Best alignment, in sub-fingerprints. Positive means B starts later.
    offset: int
    #: Sub-fingerprints compared.
    overlap: int
    #: Overlap as a fraction of the **longer** fingerprint.
    coverage: float

    def as_dict(self) -> dict[str, float | int]:
        return {
            "score": round(self.score, 4),
            "offset": self.offset,
            "overlap": self.overlap,
            "coverage": round(self.coverage, 4),
            "offset_seconds": round(self.offset * 0.1238, 3),
        }


def encode_fingerprint(values: tuple[int, ...] | list[int]) -> str:
    """Render a fingerprint for storage.

    Comma-separated unsigned decimal. Chosen over base64 of packed bytes
    because it is the form ``fpcalc`` itself prints, so a stored value can be
    compared against the tool's output by eye when something looks wrong — and
    because the alternative saves space in a column that is not the problem.
    """
    return ",".join(str(value) for value in values)


def compress(values: tuple[int, ...] | list[int]) -> str:
    """The form AcoustID takes, as ``fpcalc`` prints it without ``-raw`` (ADR-0086)."""
    # Unsigned, or the shift below never ends on a negative value.
    values = [value & 0xFFFFFFFF for value in values[:_ACOUSTID_LENGTH]]
    normal: list[int] = []
    exceptional: list[int] = []
    previous = 0
    for value in values:
        diff, previous = value ^ previous, value
        bit, last = 1, 0
        while diff:
            if diff & 1:
                gap, last = bit - last, bit
                normal.append(min(gap, 7))
                if gap >= 7:
                    exceptional.append(gap - 7)
            diff >>= 1
            bit += 1
        normal.append(0)
    # The algorithm is written zero-based.
    header = bytes([CHROMAPRINT_ALGORITHM - 1]) + len(values).to_bytes(3, "big")
    packed = header + _packed(normal, 3) + _packed(exceptional, 5)
    return base64.urlsafe_b64encode(packed).decode("ascii").rstrip("=")


def _packed(numbers: list[int], width: int) -> bytes:
    """``width`` bits each, least significant first, padded to a whole byte."""
    out = bytearray()
    held, bits = 0, 0
    for number in numbers:
        held |= number << bits
        bits += width
        while bits >= 8:
            out.append(held & 0xFF)
            held >>= 8
            bits -= 8
    if bits:
        out.append(held)
    return bytes(out)


def decode_fingerprint(stored: str) -> tuple[int, ...]:
    """Parse a stored fingerprint.

    Raises:
        ValueError: The stored value is not a fingerprint. Raised rather than
            returning an empty tuple, which would compare as "no similarity"
            and silently turn corrupt evidence into a confident answer.
    """
    if not stored:
        raise ValueError("empty fingerprint")
    return tuple(int(part) for part in stored.split(","))


def generate(
    path: Path,
    *,
    fpcalc_path: str,
    length_seconds: int,
    timeout_seconds: float,
    duration_seconds: float | None = None,
) -> FingerprintResult:
    """Fingerprint ``path`` with ``fpcalc``.

    Args:
        path: The file, read-only.
        fpcalc_path: The program to run.
        length_seconds: Seconds of audio to analyse.
        timeout_seconds: Wall-clock limit.
        duration_seconds: The duration the catalogue measured, where it has one.
            Used only to tell "too short to fingerprint" from "this file is
            broken" when fpcalc returns nothing — two outcomes that look
            identical from the outside and need opposite responses.

    Raises:
        FingerprintTooShortError: There is too little audio to describe.
        FingerprintFailedError: fpcalc failed or timed out.
    """
    started = time.monotonic()
    argv = [
        fpcalc_path,
        "-raw",
        "-json",
        "-algorithm",
        str(CHROMAPRINT_ALGORITHM),
        "-length",
        str(length_seconds),
        str(path),
    ]
    try:
        stdout, _stderr = run_bounded(argv, timeout_seconds=timeout_seconds)
    except ExternalProgramTimeoutError as exc:
        raise FingerprintFailedError(str(exc)) from exc
    except ExternalProgramFailedError as exc:
        detail = exc.stderr.strip() or "no detail"
        # fpcalc reports "Empty fingerprint" both for a file too short to fill
        # its analysis window and for one it could not decode. The catalogue's
        # measured duration is what tells them apart.
        if "empty fingerprint" in detail.lower() and _is_too_short(duration_seconds):
            raise FingerprintTooShortError(
                f"{duration_seconds:.1f} seconds of audio is less than Chromaprint can "
                "describe, so this file has no fingerprint. Its byte, payload and "
                "decoded evidence are unaffected."
            ) from exc
        raise FingerprintFailedError(f"fpcalc could not fingerprint this file: {detail}") from exc
    except OSError as exc:
        raise FingerprintFailedError(f"could not run {fpcalc_path}: {exc}") from exc

    try:
        payload = json.loads(stdout.decode("utf-8", "replace"))
        raw = payload["fingerprint"]
        analysed = float(payload["duration"])
    except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
        raise FingerprintFailedError(f"fpcalc's output could not be read: {exc}") from exc

    if not isinstance(raw, list) or not raw:
        raise FingerprintFailedError("fpcalc returned an empty fingerprint")
    values = tuple(int(value) & 0xFFFFFFFF for value in raw)
    if len(values) < MIN_FINGERPRINT_LENGTH:
        raise FingerprintTooShortError(
            f"the fingerprint is {len(values)} sub-fingerprints, fewer than the "
            f"{MIN_FINGERPRINT_LENGTH} needed to identify a recording by. This file "
            f"holds {analysed:.1f} seconds of audio"
        )

    return FingerprintResult(
        algorithm=ALGORITHM,
        version=VERSION,
        fingerprint=values,
        analysed_seconds=analysed,
        # fpcalc stops at the configured length, so a longer track is described
        # by its opening only. Recorded, because it bounds what a comparison
        # against it can mean.
        truncated=analysed >= length_seconds - 0.5,
        comparison_domain=f"{ALGORITHM}:{VERSION}:algorithm{CHROMAPRINT_ALGORITHM}",
        duration_ms=int((time.monotonic() - started) * 1000),
        detail={
            "sub_fingerprints": len(values),
            "analysed_seconds": analysed,
            "requested_length_seconds": length_seconds,
            "chromaprint_algorithm": CHROMAPRINT_ALGORITHM,
            "limitations": [
                "A fingerprint describes what the audio sounds like, not what the "
                "file contains. Similarity is evidence of a shared recording, never "
                "proof, and never a calibrated probability.",
                "Where the analysis was truncated, the fingerprint describes the "
                "opening of the track. Two tracks that share an introduction and "
                "diverge later can look identical to it.",
            ],
        },
    )


def block_keys(fingerprint: tuple[int, ...]) -> list[str]:
    """Blocking keys for one fingerprint.

    Sampled evenly along the fingerprint rather than taken from its start, so a
    file whose opening differs — a missing count-in, a different fade — still
    shares keys with its counterpart from the middle of the track.

    Returned as hex text, because the index column is text and a stable short
    representation is all a blocking key needs to be.
    """
    if not fingerprint:
        return []
    count = min(FINGERPRINT_BLOCK_KEYS, len(fingerprint))
    step = max(1, len(fingerprint) // count)
    shift = 32 - _BLOCK_KEY_BITS
    keys = {
        f"{(fingerprint[index] >> shift) & ((1 << _BLOCK_KEY_BITS) - 1):05x}"
        for index in range(0, len(fingerprint), step)
    }
    return sorted(keys)[:FINGERPRINT_BLOCK_KEYS]


def compare(
    a: tuple[int, ...],
    b: tuple[int, ...],
    *,
    max_offset: int = MAX_ALIGNMENT_OFFSET,
) -> FingerprintComparison | None:
    """Align two fingerprints and report the best agreement found.

    Returns ``None`` when no offset produces an overlap worth scoring — two
    fingerprints too short, or too far apart in length, to say anything about.
    ``None`` is deliberately not a score of zero: "I cannot tell" and "these are
    unrelated" are different answers, and conflating them would report the first
    as the second.

    The score is the fraction of bits agreeing across the aligned region.
    """
    if not a or not b:
        return None

    best: FingerprintComparison | None = None
    longer = max(len(a), len(b))

    for offset in range(-max_offset, max_offset + 1):
        if offset >= 0:
            left, right = a, b[offset:]
        else:
            left, right = a[-offset:], b
        overlap = min(len(left), len(right))
        if overlap < MIN_OVERLAP:
            continue

        # Hamming distance over the aligned region. `bit_count` on the XOR is
        # the whole comparison: 32 bits per sub-fingerprint, and the fraction
        # that agree is the score.
        errors = 0
        for first, second in zip(left[:overlap], right[:overlap], strict=False):
            errors += (first ^ second).bit_count()
        score = 1.0 - errors / (32.0 * overlap)

        if best is None or score > best.score:
            best = FingerprintComparison(
                score=score,
                offset=offset,
                overlap=overlap,
                # Against the longer fingerprint, deliberately. See the module
                # docstring: measuring against the shorter one would call a
                # radio edit a full-track match.
                coverage=overlap / longer,
            )
    return best
