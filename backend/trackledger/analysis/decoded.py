"""Decoded-audio equality: hashing the samples a decoder produces.

DUP-07 asks for decoded-audio equality "where supported", distinguished from
encoded-payload and acoustic similarity, with its comparison semantics
documented. This is that, and the semantics are the whole of it:

**What is hashed.** The raw PCM FFmpeg writes for the file's first audio stream,
at the file's **own** sample rate and channel count, in signed 32-bit
little-endian samples. No resampling, no downmix, no volume normalisation, no
precision discarded. The architecture is explicit that doing any of those and
then calling the result exact equality is not acceptable, so none of them is
done.

**Why 32-bit, when the audio may be 16.** A fixed representation is what lets a
16-bit FLAC and a 16-bit ALAC of the same recording produce the same digest —
which is the case this mechanism exists for. FFmpeg's conversion from 16-bit to
32-bit is a left shift: lossless, deterministic, and the same for both inputs.
A 16-bit and a 24-bit master of the same performance hold genuinely different
samples and correctly do *not* match.

**Why only lossless codecs.** For MP3 and AAC this is computed as
``unsupported``, with that reason recorded, and the decision is in
[ADR-0017](../../../docs/adr/0017-encoded-payload-hash-domains.md). Two lossy
files with identical encoded payloads already group by payload equality, and
decoding them adds nothing. Two lossy files with *different* payloads never
decode identically. So for lossy audio the mechanism can only confirm what is
already known or produce nothing — at the cost of decoding the entire library.

**What equality here does and does not mean.** Identical decoded samples mean
the two files play identically. They do not mean the files share bytes, a
provenance or a history, and they are not permission to remove either one. A
24-bit master downconverted to 16-bit and the original 16-bit release can decode
identically and have entirely different value to their owner.
"""

from __future__ import annotations

import contextlib
import hashlib
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from trackledger.analysis.capabilities import (
    ExternalProgramFailedError,
    ExternalProgramTimeoutError,
)
from trackledger.catalogue.formats import AudioCodec

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "ALGORITHM",
    "LOSSLESS_CODECS",
    "SAMPLE_FORMAT",
    "VERSION",
    "DecodeFailedError",
    "DecodeUnsupportedError",
    "DecodedResult",
    "decode_hash",
]

ALGORITHM = "ffmpeg-pcm"
VERSION = "v1"

#: The fixed sample representation. Part of the comparison domain, because two
#: digests taken at different representations are not comparable.
SAMPLE_FORMAT = "s32le"

#: Codecs for which this mechanism runs. Lossy codecs are reported unsupported
#: with their reason rather than decoded for no benefit.
LOSSLESS_CODECS = frozenset({AudioCodec.FLAC, AudioCodec.ALAC})

#: Read size when draining the decoder. The PCM stream is far larger than the
#: file — six minutes of 44.1 kHz stereo at 32 bits is about 127 MB — so it is
#: hashed as it arrives and never held.
_CHUNK_BYTES = 1 << 20


class DecodeUnsupportedError(Exception):
    """This mechanism does not apply to this file, and trying again will not help."""


class DecodeFailedError(Exception):
    """Decoding was attempted and did not produce a usable result."""


@dataclass(frozen=True, slots=True)
class DecodedResult:
    """One file's decoded-audio digest, with the conditions it was taken under."""

    algorithm: str
    version: str
    digest: str
    #: Sample representation, rate and channel count. Two digests are
    #: comparable only when these match, which is why they are the domain.
    comparison_domain: str
    sample_rate_hz: int
    channels: int
    sample_count: int
    pcm_bytes: int
    duration_ms: int
    detail: dict[str, Any] = field(default_factory=dict)


def _probe_stream(ffmpeg: str, path: Path, *, timeout_seconds: float) -> tuple[int, int]:
    """The first audio stream's sample rate and channel count.

    Read from FFmpeg itself rather than from the catalogue's stored properties.
    The digest has to be labelled with the parameters the decode actually ran
    at, and a value copied from a different tool's reading of the same file is
    not that — particularly for ALAC, where 0.2.5 found the container's declared
    figures describe the decoded stream rather than the stored one.

    ``ffmpeg`` with no output file prints the stream description to stderr and
    exits non-zero by design, so the banner is parsed from the failure. That is
    FFmpeg's documented behaviour, not a workaround for an error.
    """
    from trackledger.analysis.capabilities import run_bounded

    argv = [ffmpeg, "-nostdin", "-hide_banner", "-i", str(path)]
    try:
        _stdout, stderr = run_bounded(argv, timeout_seconds=timeout_seconds)
        banner = stderr
    except ExternalProgramFailedError as exc:
        banner = exc.stderr
    except ExternalProgramTimeoutError as exc:
        raise DecodeFailedError(str(exc)) from exc
    except OSError as exc:
        raise DecodeFailedError(f"could not run {ffmpeg}: {exc}") from exc

    rate: int | None = None
    channels: int | None = None
    for line in banner.splitlines():
        stripped = line.strip()
        if not stripped.startswith("Stream #") or "Audio:" not in stripped:
            continue
        for field_text in stripped.split(","):
            token = field_text.strip()
            if token.endswith("Hz") and rate is None:
                with contextlib.suppress(ValueError):
                    rate = int(token[:-2].strip())
            elif channels is None:
                channels = _CHANNEL_LAYOUTS.get(token)
        if rate is not None and channels is not None:
            break

    if rate is None or channels is None:
        raise DecodeFailedError(
            "could not read the sample rate and channel count from FFmpeg's stream "
            "description, so a decoded digest could not be labelled with the "
            "conditions it was taken under"
        )
    return rate, channels


#: FFmpeg's channel layout names, mapped to a count. Only the layouts a music
#: library actually contains; anything else is reported rather than guessed.
_CHANNEL_LAYOUTS: dict[str, int] = {
    "mono": 1,
    "stereo": 2,
    "2.1": 3,
    "3.0": 3,
    "quad": 4,
    "4.0": 4,
    "5.0": 5,
    "5.1": 6,
    "6.1": 7,
    "7.1": 8,
}


def decode_hash(
    path: Path,
    *,
    codec: str | None,
    ffmpeg_path: str,
    timeout_seconds: float,
) -> DecodedResult:
    """Decode ``path`` and hash its PCM.

    Args:
        path: The file, read-only. FFmpeg is given it as an argument and writes
            to stdout; it is never given an output path.
        codec: The codec the scan detected. Lossy codecs are refused here
            rather than decoded.
        ffmpeg_path: The program to run.
        timeout_seconds: Wall-clock limit for each of the two invocations.

    Raises:
        DecodeUnsupportedError: Lossy, or no codec was detected.
        DecodeFailedError: FFmpeg failed, timed out, or produced nothing usable.
    """
    if codec is None:
        raise DecodeUnsupportedError(
            "no codec was detected for this file, so there is nothing to decode. "
            "Its parse status says why"
        )
    try:
        resolved = AudioCodec(codec)
    except ValueError as exc:
        raise DecodeUnsupportedError(f"'{codec}' is not a codec this release decodes") from exc

    if resolved not in LOSSLESS_CODECS:
        raise DecodeUnsupportedError(
            f"{resolved.value} is lossy, so decoded equality is not computed for it. "
            "Two lossy files with the same encoded payload already group by payload "
            "equality, and two with different payloads never decode identically — so "
            "decoding would confirm what is known or find nothing, at the cost of "
            "decoding the whole library. See ADR-0017"
        )

    started = time.monotonic()
    sample_rate, channels = _probe_stream(ffmpeg_path, path, timeout_seconds=timeout_seconds)

    argv = [
        ffmpeg_path,
        "-nostdin",
        "-hide_banner",
        "-v",
        "error",
        "-i",
        str(path),
        # The first audio stream, explicitly. A file with several would
        # otherwise have one chosen for it by FFmpeg's own preference.
        "-map",
        "0:a:0",
        # No -ar and no -ac: the native rate and channel count are kept, which
        # is the whole point. Adding either would resample or downmix and the
        # result would not be the file's audio.
        "-c:a",
        f"pcm_{SAMPLE_FORMAT}",
        "-f",
        SAMPLE_FORMAT,
        "-",
    ]

    # Streamed rather than run through `run_bounded`, which captures output
    # into memory: the PCM is far larger than the file, and six minutes of
    # 44.1 kHz stereo is about 127 MB. `_stream_digest` consumes and discards
    # it in fixed-size chunks instead, so memory is constant.
    try:
        digest, pcm_bytes = _stream_digest(argv, timeout_seconds=timeout_seconds)
    except OSError as exc:
        raise DecodeFailedError(f"could not run {ffmpeg_path}: {exc}") from exc

    bytes_per_sample = 4 * channels
    if pcm_bytes == 0:
        raise DecodeFailedError("FFmpeg produced no audio at all")
    if pcm_bytes % bytes_per_sample:
        raise DecodeFailedError(
            f"the decoded stream is {pcm_bytes} bytes, which is not a whole number of "
            f"{channels}-channel samples; the decode was truncated"
        )

    sample_count = pcm_bytes // bytes_per_sample
    return DecodedResult(
        algorithm=ALGORITHM,
        version=VERSION,
        digest=digest,
        comparison_domain=f"{ALGORITHM}:{VERSION}:{SAMPLE_FORMAT}:{sample_rate}:{channels}",
        sample_rate_hz=sample_rate,
        channels=channels,
        sample_count=sample_count,
        pcm_bytes=pcm_bytes,
        duration_ms=int((time.monotonic() - started) * 1000),
        detail={
            "codec": resolved.value,
            "sample_format": SAMPLE_FORMAT,
            "decoder": "ffmpeg",
            "resampled": False,
            "downmixed": False,
            "normalised": False,
            "duration_seconds": round(sample_count / sample_rate, 6) if sample_rate else None,
            "limitations": [
                "Identical decoded samples mean the two files play identically. They "
                "are not evidence of shared bytes, shared provenance or equal value, "
                "and are not permission to remove either file.",
                "An edit list is applied as a player would apply it, so an encoder's "
                "priming samples are excluded on the containers that declare them.",
                "Only lossless codecs are decoded. A lossy codec is recorded "
                "unsupported with its reason.",
            ],
        },
    )


def _stream_digest(argv: list[str], *, timeout_seconds: float) -> tuple[str, int]:
    """Run ``argv`` and hash its stdout as it arrives.

    The one place in this package that holds a live pipe, and it is bounded by
    the only thing that can bound it: the data is consumed and discarded in
    fixed-size chunks, so memory is constant however long the audio is. The
    deadline is checked between chunks, which is what makes the timeout real
    for a decoder that is producing output slowly rather than hanging.
    """
    import subprocess

    digest = hashlib.sha256()
    total = 0
    deadline = time.monotonic() + timeout_seconds

    process = subprocess.Popen(  # noqa: S603 - argv array, no shell, program from configuration
        argv,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        assert process.stdout is not None  # noqa: S101 - guaranteed by stdout=PIPE
        while True:
            chunk = process.stdout.read(_CHUNK_BYTES)
            if not chunk:
                break
            digest.update(chunk)
            total += len(chunk)
            if time.monotonic() > deadline:
                process.kill()
                raise DecodeFailedError(
                    f"decoding exceeded its {timeout_seconds:g}s limit after "
                    f"{total} bytes and was stopped"
                )
        stderr = (process.stderr.read() if process.stderr else b"")[:64_000]
        returncode = process.wait(timeout=10)
    except DecodeFailedError:
        raise
    except Exception as exc:  # pragma: no cover - defensive
        process.kill()
        raise DecodeFailedError(f"decoding failed: {type(exc).__name__}: {exc}") from exc
    finally:
        if process.poll() is None:  # pragma: no cover - defensive
            process.kill()
        if process.stdout is not None:
            process.stdout.close()
        if process.stderr is not None:
            process.stderr.close()

    if returncode != 0:
        raise DecodeFailedError(
            f"FFmpeg exited {returncode}: "
            f"{stderr.decode('utf-8', 'replace').strip() or 'no detail'}"
        )
    return digest.hexdigest(), total
