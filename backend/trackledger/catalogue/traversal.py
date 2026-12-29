"""Safe, read-only traversal of the music library.

This module decides which paths the catalogue is allowed to see. Everything
downstream trusts it, so the rules it enforces are worth stating plainly:

**Symlinks are not followed.** A symlink inside the library pointing outside it
would otherwise let the catalogue escape its root, and a symlink loop would make
traversal never terminate. They are recorded as skipped, not silently ignored.

**Exclusions are pruned during traversal, not filtered afterwards** (CAT-11).
Filtering after the fact means the excluded tree is still read, still hashed,
and still counted — and one bug away from being catalogued. Pruning means it is
never visited.

**Quarantine is reserved whether or not it exists.** The default `_quarantine`
subtree is excluded from the first scan onward, so a file placed there by hand —
or by release 0.7 — is never catalogued. Previous quarantine locations stay
excluded too, so changing the setting cannot silently re-ingest what was
quarantined under the old path.

**Coverage is tracked honestly.** A directory that cannot be read makes the run
incomplete. ``PRD.md`` CAT-02 requires that a partial scan never cause files to
be marked missing, and the only way to honour that is to know when coverage was
partial.

Nothing here writes, moves, renames or opens a file for anything but reading.
"""

from __future__ import annotations

import os
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING

from trackledger.catalogue.formats import (
    ANCILLARY_SUFFIXES,
    SUPPORTED_SUFFIXES,
    classify_suffix,
)
from trackledger.logging import get_logger
from trackledger.persistence.catalogue import FileKind

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

__all__ = [
    "ALWAYS_PRUNED",
    "DEFAULT_QUARANTINE_DIR",
    # Re-exported, not redefined: traversal's notion of "audio" IS the format
    # registry's, and saying so here is what lets a caller ask this module what
    # it will treat as audio without a second source of truth existing.
    "SUPPORTED_SUFFIXES",
    "ExclusionRules",
    "SkipReason",
    "TraversalResult",
    "WalkEntry",
    "is_contained",
    "normalise_path",
    "walk_library",
]

_logger = get_logger(__name__)

#: Reserved by default, per CAT-11.
DEFAULT_QUARANTINE_DIR = "_quarantine"

# Which formats count as audio is declared in one place, and it is not here:
# traversal asks the registry rather than carrying its own opinion. Before
# 0.2.5 this module held `frozenset({".mp3"})` and the observer separately
# tested `!= ".mp3"`, so support was asserted twice and could disagree.

#: Directories never worth descending into, regardless of configuration.
ALWAYS_PRUNED = frozenset(
    {
        ".git",
        ".svn",
        "@eaDir",
        ".DS_Store",
        "#recycle",
        ".Trash",
        "$RECYCLE.BIN",
        "lost+found",
        ".@__thumb",
    }
)


class SkipReason(StrEnum):
    """Why a path was not catalogued. Recorded, never silent."""

    SYMLINK = "symlink"
    EXCLUDED = "excluded"
    QUARANTINED = "quarantined"
    OUTSIDE_ROOT = "outside_root"
    UNREADABLE = "unreadable"
    NOT_A_FILE = "not_a_file"


@dataclass(frozen=True, slots=True)
class WalkEntry:
    """One file the scanner should consider."""

    absolute_path: Path
    relative_path: str
    size_bytes: int
    mtime_ns: int
    inode: int | None
    is_audio: bool
    is_ancillary: bool
    #: Classification by extension (:class:`~trackledger.persistence.catalogue.FileKind`),
    #: persisted on the file so the composition figures can tell an unsupported
    #: WAV master from a cover image. Both were "unsupported" before 0.2.5.
    kind: FileKind = FileKind.OTHER


@dataclass
class TraversalResult:
    """What a walk found, and what it could not see."""

    files_seen: int = 0
    bytes_seen: int = 0
    directories_visited: int = 0
    #: Paths skipped, with the reason. Bounded so a pathological tree cannot
    #: exhaust memory; the count is always exact even when the list is capped.
    skipped: list[tuple[str, SkipReason]] = field(default_factory=list)
    skipped_count: int = 0
    #: Directories that could not be read. Their contents are unknown, not
    #: absent — which is why this makes coverage incomplete.
    inaccessible: list[tuple[str, str]] = field(default_factory=list)

    @property
    def coverage_complete(self) -> bool:
        """Whether every path asked for was actually examined.

        False if anything was unreadable. ``PRD.md`` CAT-02: a partial scan must
        never cause files to be marked missing.
        """
        return not self.inaccessible

    def record_skip(self, relative: str, reason: SkipReason, *, limit: int = 1000) -> None:
        self.skipped_count += 1
        if len(self.skipped) < limit:
            self.skipped.append((relative, reason))


@dataclass(frozen=True)
class ExclusionRules:
    """Which subtrees a scan must not descend into.

    Built once per scan from the library's configuration, so the decision for
    each directory is a cheap set membership test rather than repeated parsing.
    """

    #: Path segments, relative to the root, that are pruned. Stored as POSIX
    #: strings with no leading or trailing separator, through :func:`normalise_path`:
    #: an exclusion typed in other capitals or accent form still excludes.
    excluded: frozenset[str]
    #: Quarantine locations, current and previous. Kept apart from ``excluded``
    #: only so the skip reason can say which it was.
    quarantine: frozenset[str]

    @classmethod
    def build(
        cls,
        *,
        quarantine_path: str = DEFAULT_QUARANTINE_DIR,
        previous_quarantine_paths: Sequence[str] = (),
        exclusions: Sequence[str] = (),
    ) -> ExclusionRules:
        quarantine = {_comparable(p) for p in (quarantine_path, *previous_quarantine_paths)}
        quarantine.discard("")
        excluded = {_comparable(p) for p in exclusions}
        excluded.discard("")
        return cls(excluded=frozenset(excluded), quarantine=frozenset(quarantine))

    def reason_for(self, relative: str) -> SkipReason | None:
        """Why ``relative`` should be pruned, or ``None`` to descend.

        Matches the path itself and any ancestor, so excluding ``a/b`` also
        prunes ``a/b/c`` without needing to list it.
        """
        candidate = _comparable(relative)
        if not candidate:
            return None
        parts = PurePosixPath(candidate).parts
        for depth in range(1, len(parts) + 1):
            prefix = "/".join(parts[:depth])
            if prefix in self.quarantine:
                return SkipReason.QUARANTINED
            if prefix in self.excluded:
                return SkipReason.EXCLUDED
        return None


def _clean_relative(value: str) -> str:
    """Normalise a configured relative path to a comparable form."""
    return (
        PurePosixPath(value.strip().strip("/")).as_posix().removeprefix("./")
        if value.strip()
        else ""
    )


def _comparable(value: str) -> str:
    return normalise_path(_clean_relative(value))


def normalise_path(relative: str) -> str:
    """Casefolded, Unicode-normalised form of a path, for collision detection.

    NFC then casefold. Kept alongside the original spelling, never instead of
    it: two paths differing only by Unicode form or case are a collision worth
    detecting, and the original is what the filesystem actually holds.
    """
    return unicodedata.normalize("NFC", relative).casefold()


def walk_library(
    root: Path,
    rules: ExclusionRules,
    *,
    result: TraversalResult | None = None,
    should_stop: object = None,
) -> Iterator[WalkEntry]:
    """Yield every catalogueable file beneath ``root``.

    Depth-first, without following symlinks, pruning excluded and quarantined
    subtrees before descending into them.

    Args:
        root: The library root. Must exist and be a directory.
        rules: Subtrees to prune.
        result: Accumulates counts, skips and inaccessible paths. Supply one to
            read the outcome; a fresh one is used otherwise.
        should_stop: Optional zero-argument callable. Checked once per
            directory, so cancellation takes effect at a directory boundary
            rather than mid-read.

    Raises:
        NotADirectoryError: If ``root`` is not a readable directory. A scan that
            cannot start must fail loudly rather than report an empty library.
    """
    outcome = result if result is not None else TraversalResult()
    resolved_root = root.resolve()

    if not resolved_root.is_dir():
        raise NotADirectoryError(f"Library root is not a directory: {root}")

    stack: list[Path] = [resolved_root]
    while stack:
        if should_stop is not None and callable(should_stop) and should_stop():
            _logger.info("traversal_stopped", directories_visited=outcome.directories_visited)
            return

        directory = stack.pop()
        relative_dir = _relative_to(resolved_root, directory)
        outcome.directories_visited += 1

        try:
            entries = list(os.scandir(directory))
        except OSError as exc:
            # Unknown, not empty. This is what makes coverage incomplete.
            outcome.inaccessible.append(
                (relative_dir or ".", f"{type(exc).__name__}: {exc.strerror or exc}")
            )
            _logger.warning(
                "directory_unreadable", path=relative_dir or ".", error=exc.strerror or str(exc)
            )
            continue

        for entry in entries:
            relative = _join_relative(relative_dir, entry.name)

            # Symlinks are never followed, whether they point at a file or a
            # directory. Checked before anything else, because every later
            # check would otherwise act on the target rather than the link.
            try:
                if entry.is_symlink():
                    outcome.record_skip(relative, SkipReason.SYMLINK)
                    continue
            except OSError:
                outcome.record_skip(relative, SkipReason.UNREADABLE)
                continue

            try:
                is_directory = entry.is_dir(follow_symlinks=False)
            except OSError as exc:
                outcome.inaccessible.append(
                    (relative, f"{type(exc).__name__}: {exc.strerror or exc}")
                )
                continue

            if is_directory:
                if entry.name in ALWAYS_PRUNED:
                    outcome.record_skip(relative, SkipReason.EXCLUDED)
                    continue
                reason = rules.reason_for(relative)
                if reason is not None:
                    # Pruned here, before descending. The subtree is never read.
                    outcome.record_skip(relative, reason)
                    continue
                child = Path(entry.path)
                if not is_contained(resolved_root, child):
                    outcome.record_skip(relative, SkipReason.OUTSIDE_ROOT)
                    continue
                stack.append(child)
                continue

            try:
                if not entry.is_file(follow_symlinks=False):
                    outcome.record_skip(relative, SkipReason.NOT_A_FILE)
                    continue
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                outcome.record_skip(relative, SkipReason.UNREADABLE)
                continue

            # A file directly inside an excluded or quarantined directory is
            # already unreachable, but a rule may name a file path explicitly.
            if rules.reason_for(relative) is not None:
                outcome.record_skip(relative, rules.reason_for(relative) or SkipReason.EXCLUDED)
                continue

            suffix = Path(entry.name).suffix.lower()
            outcome.files_seen += 1
            outcome.bytes_seen += stat.st_size

            yield WalkEntry(
                absolute_path=Path(entry.path),
                relative_path=relative,
                size_bytes=stat.st_size,
                mtime_ns=stat.st_mtime_ns,
                inode=getattr(stat, "st_ino", None),
                is_audio=suffix in SUPPORTED_SUFFIXES,
                is_ancillary=suffix in ANCILLARY_SUFFIXES,
                kind=classify_suffix(suffix),
            )


def _relative_to(root: Path, path: Path) -> str:
    try:
        relative = path.relative_to(root)
    except ValueError:  # pragma: no cover - containment is checked before descent
        return ""
    return "" if str(relative) == "." else relative.as_posix()


def _join_relative(directory: str, name: str) -> str:
    return f"{directory}/{name}" if directory else name


def is_contained(root: Path, candidate: Path) -> bool:
    """Whether ``candidate`` is genuinely beneath ``root``.

    Compares resolved paths rather than string prefixes, so ``/music-other``
    is not mistaken for a child of ``/music`` and a bind mount or hardlink
    cannot smuggle a path out of the tree.

    ``root`` must already be resolved. Public because the media resolver
    (ADR-0024) applies the same test to a path it is about to open, and one
    containment rule is the point.
    """
    try:
        return candidate.resolve().is_relative_to(root)
    except OSError:
        return False
