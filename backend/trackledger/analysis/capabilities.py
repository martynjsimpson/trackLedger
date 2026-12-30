"""Which external programs this deployment actually has.

Release 0.3 is the first release that needs a program it does not ship as a
Python package: FFmpeg to decode audio, and Chromaprint's ``fpcalc`` to
fingerprint it. Both are installed in the backend image, and both are
**optional** — see
[ADR-0016](../../../docs/adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md).

That is not defensive politeness. It is what keeps the licensing position the
owner's to change: remove the two packages from the Dockerfile and the
deployment still runs, with exact, payload and text evidence intact and the
other two mechanisms reporting ``unavailable`` and saying why. A missing program
must therefore be a *reported capability*, never an import error and never a
failed job.

**Working programs are cached per process. Unusable programs are rechecked after a minute.** The programs do not
appear and disappear underneath a running worker, and probing them per file
would add two process starts to every file in a 45,000-file library.

Every invocation in this package goes through :func:`run_bounded`: an argument
array, no shell, an explicit timeout, and output read without buffering audio in
memory. Filenames from the owner's library are untrusted input and are passed as
arguments, never interpolated into a command string.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from trackledger.logging import get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = [
    "Capability",
    "CapabilityReport",
    "ExternalProgram",
    "ExternalProgramFailedError",
    "ExternalProgramTimeoutError",
    "ProgramStatus",
    "clear_capability_cache",
    "probe_program",
    "run_bounded",
]

_logger = get_logger(__name__)

# Allow for loading shared libraries on a cold start.
_PROBE_TIMEOUT_SECONDS = 15.0
_PROBE_RETRY_SECONDS = 60.0

#: Cap on captured output. A version banner is a few hundred bytes; anything
#: larger is a program misbehaving, and reading it unbounded is how a worker
#: runs out of memory.
MAX_CAPTURED_BYTES = 256 * 1024


class Capability(StrEnum):
    """An external capability an evidence mechanism depends on."""

    #: Decoding audio to PCM, for decoded-audio equality.
    DECODE_AUDIO = "decode_audio"
    #: Chromaprint fingerprint generation.
    FINGERPRINT = "fingerprint"
    #: Musical key, from ``keyfinder-cli`` (ADR-0101).
    MEASURE_KEY = "measure_key"


class ProgramStatus(StrEnum):
    """Whether an external program can be used."""

    #: Found on PATH (or at the configured path) and it answered a version probe.
    AVAILABLE = "available"
    #: Not found at all.
    MISSING = "missing"
    #: Found, but it did not answer a version probe — wrong binary, broken
    #: install, or refused to run. Treated exactly like missing for scheduling
    #: purposes, and reported differently because the remedy differs.
    UNUSABLE = "unusable"


class ExternalProgramTimeoutError(Exception):
    """A bounded subprocess exceeded its timeout and was killed."""


class ExternalProgramFailedError(Exception):
    """A bounded subprocess exited non-zero."""

    def __init__(self, message: str, *, returncode: int, stderr: str) -> None:
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


@dataclass(frozen=True, slots=True)
class ExternalProgram:
    """One external program, as this process found it."""

    name: str
    configured_path: str
    status: ProgramStatus
    #: Resolved absolute path, when it was found.
    resolved_path: str | None = None
    #: Version string as the program reported it, trimmed to one line.
    version: str | None = None
    #: Why it cannot be used, when it cannot.
    detail: str | None = None

    @property
    def is_available(self) -> bool:
        return self.status is ProgramStatus.AVAILABLE

    def as_dict(self) -> dict[str, str | None]:
        """A shape safe to return from the API and to log.

        Deliberately omits ``resolved_path``: a filesystem path inside the
        container is operator configuration and is not disclosed, the same
        reasoning the mount probe already applies to the host path.
        """
        return {
            "name": self.name,
            "status": self.status.value,
            "version": self.version,
            "detail": self.detail,
        }


@dataclass(frozen=True, slots=True)
class CapabilityReport:
    """What this deployment can and cannot do, and why."""

    ffmpeg: ExternalProgram
    fpcalc: ExternalProgram
    keyfinder: ExternalProgram

    def available(self, capability: Capability) -> bool:
        return self.program_for(capability).is_available

    def program_for(self, capability: Capability) -> ExternalProgram:
        if capability is Capability.DECODE_AUDIO:
            return self.ffmpeg
        if capability is Capability.MEASURE_KEY:
            return self.keyfinder
        return self.fpcalc

    def reason_unavailable(self, capability: Capability) -> str:
        """One sentence an operator can act on.

        Written for the person reading the Duplicates page, not for a log: it
        names the program, the variable that points at it, and what is lost.
        """
        program = self.program_for(capability)
        if program.is_available:  # pragma: no cover - callers check first
            return ""
        if capability is Capability.MEASURE_KEY:
            lost = (
                "is not installed" if program.status is ProgramStatus.MISSING else "cannot be run"
            )
            return f"keyfinder-cli {lost}, so key cannot be measured. Tempo is unaffected."
        what = (
            "decoded-audio comparison"
            if capability is Capability.DECODE_AUDIO
            else "acoustic fingerprinting"
        )
        variable = (
            "TRACKLEDGER_FFMPEG_PATH"
            if capability is Capability.DECODE_AUDIO
            else "TRACKLEDGER_FPCALC_PATH"
        )
        if program.status is ProgramStatus.MISSING:
            return (
                f"{program.name} is not installed, so {what} is unavailable. "
                f"Install it in the backend image, or set {variable} to its path. "
                "Every other kind of evidence is unaffected."
            )
        return (
            f"{program.name} was found but could not be run ({program.detail}), so "
            f"{what} is unavailable. Every other kind of evidence is unaffected."
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "programs": [p.as_dict() for p in (self.ffmpeg, self.fpcalc, self.keyfinder)],
            "capabilities": {
                capability.value: {
                    "available": self.available(capability),
                    "detail": None
                    if self.available(capability)
                    else self.reason_unavailable(capability),
                }
                for capability in Capability
            },
        }


def run_bounded(
    argv: Sequence[str],
    *,
    timeout_seconds: float,
    capture_stdout: bool = True,
    max_output_bytes: int = MAX_CAPTURED_BYTES,
) -> tuple[bytes, str]:
    """Run ``argv`` with no shell, a timeout and bounded captured output.

    Args:
        argv: The program and its arguments. An array, never a string: a
            filename from the owner's library can contain anything, and the one
            reliable way to keep it an argument is never to build a command
            line out of it.
        timeout_seconds: Wall-clock limit. On expiry the process is killed.
        capture_stdout: Whether stdout is wanted. ``False`` discards it, for
            calls whose output is a side effect rather than a result.
        max_output_bytes: Truncation limit for captured stdout and stderr.

    Returns:
        ``(stdout, stderr)``, stdout as bytes because PCM is not text.

    Raises:
        ExternalProgramTimeoutError: The timeout expired.
        ExternalProgramFailedError: The program exited non-zero.
        OSError: The program could not be started.
    """
    try:
        completed = subprocess.run(  # noqa: S603 - argv array, no shell, caller-validated program
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE if capture_stdout else subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            timeout=timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ExternalProgramTimeoutError(
            f"{argv[0]} exceeded its {timeout_seconds:g}s limit and was stopped"
        ) from exc

    stderr = _decode(completed.stderr, max_output_bytes)
    if completed.returncode != 0:
        raise ExternalProgramFailedError(
            f"{argv[0]} exited {completed.returncode}: {stderr.strip() or 'no detail'}",
            returncode=completed.returncode,
            stderr=stderr,
        )
    stdout = (completed.stdout or b"")[:max_output_bytes] if capture_stdout else b""
    return stdout, stderr


def _decode(raw: bytes | None, limit: int) -> str:
    """Decode captured output defensively.

    ``errors="replace"``: a decoder's stderr can carry a filename's raw bytes,
    and a diagnostic that raises while being read is worse than one with a
    replacement character in it.
    """
    if not raw:
        return ""
    return raw[:limit].decode("utf-8", "replace")


#: Matches the leading version token in the banners these programs print, e.g.
#: ``ffmpeg version 7.1.5-0+deb13u1 Copyright ...`` and
#: ``fpcalc version 1.5.1 (FFmpeg ...)``.
_VERSION = re.compile(r"version\s+(\S+)")


def probe_program(name: str, configured_path: str, version_argument: str) -> ExternalProgram:
    """Find ``configured_path`` and ask it for its version.

    A program that is present but will not report a version is reported
    :attr:`ProgramStatus.UNUSABLE` rather than available, because the next thing
    asked of it would be a 60 MB decode and failing that per file is a far worse
    way to discover the same fact.
    """
    resolved = shutil.which(configured_path)
    if resolved is None:
        return ExternalProgram(
            name=name,
            configured_path=configured_path,
            status=ProgramStatus.MISSING,
            detail=f"'{configured_path}' was not found on PATH",
        )

    try:
        stdout, stderr = run_bounded(
            [resolved, version_argument], timeout_seconds=_PROBE_TIMEOUT_SECONDS
        )
    except (ExternalProgramTimeoutError, ExternalProgramFailedError, OSError) as exc:
        return ExternalProgram(
            name=name,
            configured_path=configured_path,
            status=ProgramStatus.UNUSABLE,
            resolved_path=resolved,
            detail=str(exc),
        )

    banner = (_decode(stdout, MAX_CAPTURED_BYTES) or stderr).strip().splitlines()
    first = banner[0].strip() if banner else ""
    match = _VERSION.search(first)
    return ExternalProgram(
        name=name,
        configured_path=configured_path,
        status=ProgramStatus.AVAILABLE,
        resolved_path=resolved,
        version=match.group(1) if match else (first[:128] or None),
    )


#: Written by the image build: the program has no option that prints its version.
_KEYFINDER_VERSION = Path("/usr/share/doc/keyfinder-cli/VERSION")


def _probe_keyfinder(configured_path: str) -> ExternalProgram:
    program = probe_program("keyfinder-cli", configured_path, "-h")
    if not program.is_available:
        return program
    try:
        version = _KEYFINDER_VERSION.read_text(encoding="utf-8").strip()[:128] or None
    except (OSError, UnicodeDecodeError):
        version = None
    return replace(program, version=version)


@lru_cache(maxsize=8)
def _cached_report(
    ffmpeg_path: str, fpcalc_path: str, keyfinder_path: str
) -> tuple[CapabilityReport, float]:
    report = CapabilityReport(
        ffmpeg=probe_program("ffmpeg", ffmpeg_path, "-version"),
        fpcalc=probe_program("fpcalc", fpcalc_path, "-version"),
        keyfinder=_probe_keyfinder(keyfinder_path),
    )
    _logger.info(
        "analysis_capabilities",
        ffmpeg=report.ffmpeg.status.value,
        ffmpeg_version=report.ffmpeg.version,
        fpcalc=report.fpcalc.status.value,
        fpcalc_version=report.fpcalc.version,
        keyfinder=report.keyfinder.status.value,
    )
    unusable = any(
        p.status is ProgramStatus.UNUSABLE for p in (report.ffmpeg, report.fpcalc, report.keyfinder)
    )
    return report, time.monotonic() + _PROBE_RETRY_SECONDS if unusable else float("inf")


def capability_report(
    ffmpeg_path: str, fpcalc_path: str, keyfinder_path: str = "keyfinder-cli"
) -> CapabilityReport:
    """Probe the programs, cached per process and per configured path."""
    report, expires = _cached_report(ffmpeg_path, fpcalc_path, keyfinder_path)
    if time.monotonic() >= expires:
        _cached_report.cache_clear()
        report, _ = _cached_report(ffmpeg_path, fpcalc_path, keyfinder_path)
    return report


def clear_capability_cache() -> None:
    """Forget cached probes. For tests, and for ``config-check``."""
    _cached_report.cache_clear()
