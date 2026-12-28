"""Storing what a template would do to the whole library (ADR-0051).

Nothing here opens a file. A preview is a report: it proposes nothing and is
never edited, only replaced.
"""

from __future__ import annotations

from itertools import batched
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

from sqlalchemy import delete, func, insert, select
from sqlalchemy.dialects.postgresql import distinct_on

from trackledger.persistence.catalogue import File, FileKind, FileState
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    PathStatus,
    PolicyKind,
    Verdict,
)
from trackledger.planning import projection
from trackledger.planning.canonical import digest
from trackledger.planning.naming import Template, clashes
from trackledger.planning.policies import current_policies
from trackledger.planning.projection import TAG_FIELDS

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = [
    "CLASH_MEANING",
    "MAX_TRACKS",
    "PreviewRefusedError",
    "create_preview",
    "latest_preview",
    "prune_path_previews",
    "reserved_places",
]

MAX_TRACKS: Final = 200_000
_ROWS_PER_INSERT: Final = 2_000
_MEMBERS_KEPT: Final = 50

CLASH_MEANING: Final = {
    "same_destination": "These tracks would all get the same name.",
    "occupied": "Another file that is staying where it is already has this name.",
    "folder_spelling": (
        "These folder names differ only in capitals or in how accents are stored. Many "
        "systems treat them as one folder."
    ),
    "file_and_folder": "A file and a folder would have the same name.",
}

_REFUSALS: Final = {
    "nothing_to_preview": "No scan has found any music files yet.",
    "too_many_files": "This library is too large to preview in one go.",
    "preview_running": "A preview is already being worked out. Try again in a moment.",
}


class PreviewRefusedError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(_REFUSALS[code])
        self.code = code
        self.message = _REFUSALS[code]


def reserved_places(library: Library) -> list[str]:
    """Where no template may put a file (PRD EXEC-12)."""
    places = [library.quarantine_path, *library.previous_quarantine_paths, *library.exclusions]
    return list(dict.fromkeys(str(p) for p in places if p))


def create_preview(session: Session, library: Library, rules: dict[str, Any]) -> PathPreview:
    """Work out and store where every track would go. The caller commits.

    Raises:
        naming.TemplateError: The template is refused.
        PreviewRefusedError: There is nothing to do, too much, or one is running.
    """
    reserved = reserved_places(library)
    template = Template(rules, reserved)
    library_id = library.id
    key = func.hashtextextended(f"path_preview:{library_id}", 0)
    if not session.scalar(select(func.pg_try_advisory_xact_lock(key))):
        raise PreviewRefusedError("preview_running")
    # Before anything is read, so that a change made meanwhile is reported.
    started = session.scalar(select(func.clock_timestamp()))
    tracks = (
        File.library_id == library_id,
        File.state == FileState.PRESENT.value,
        File.kind == FileKind.AUDIO_SUPPORTED.value,
    )
    count = session.scalar(select(func.count()).select_from(File).where(*tracks)) or 0
    if not count:
        raise PreviewRefusedError("nothing_to_preview")
    if count > MAX_TRACKS:
        raise PreviewRefusedError("too_many_files")

    applied = projection.applying_once(session, library_id)
    used = _what_was_used(session, library_id, applied)
    set_aside: set[UUID] = used.pop("removed_ids")
    selection = projection.enrichment_selection(session, library_id, applied=applied)
    rows = sorted(
        session.execute(selection).mappings(),
        key=lambda row: (row["relative_path"], row["file_id"]),
    )
    rendered = [
        template.render(row["relative_path"], {field: row[field] for field in TAG_FIELDS})
        for row in rows
    ]

    current = {row["file_id"]: row["relative_path"] for row in rows}
    moving = {
        row["file_id"]: result.path
        for row, result in zip(rows, rendered, strict=True)
        if result.status == PathStatus.MOVES.value and result.path is not None
    }
    staying = [(ident, path) for ident, path in current.items() if ident not in moving]
    other_files = 0
    # Artwork, playlists and the like stay put, and still hold their names.
    for file_id, path, state in session.execute(
        select(File.id, File.relative_path, File.state).where(
            File.library_id == library_id, File.state != FileState.MISSING.value
        )
    ):
        if file_id in current or file_id in set_aside:
            continue
        current[file_id] = path
        staying.append((file_id, path))
        other_files += state != FileState.QUARANTINED.value

    found = clashes(moving.items(), staying)
    blocked = {ident for clash in found for ident, _, moves in clash.members if moves}

    preview_id = uuid4()
    items = []
    counts = dict.fromkeys((status.value for status in PathStatus), 0)
    for position, (row, result) in enumerate(zip(rows, rendered, strict=True), start=1):
        status = PathStatus.CLASH.value if row["file_id"] in blocked else result.status
        counts[status] += 1
        items.append(
            {
                "preview_id": preview_id,
                "position": position,
                "file_id": row["file_id"],
                "revision_id": row["revision_id"],
                "current_path": row["relative_path"],
                "projected_path": result.path,
                "status": status,
                "notes": result.notes(),
            }
        )

    saved = current_policies(session, library_id).get(PolicyKind.PATH_NAMING)
    preview = PathPreview(
        id=preview_id,
        library_id=library_id,
        template=rules,
        basis={
            **used,
            "state": projection.View.APPROVED.value,
            "set_aside": len(set_aside),
            "saved_version": saved.version
            if saved is not None and saved.rules_hash == digest(rules)
            else None,
            "reserved_places": reserved,
        },
        counts={
            "tracks": len(rows),
            **counts,
            "clash_groups": len(found),
            "other_files_staying": other_files,
        },
        created_at=started,
    )
    session.add(preview)
    session.flush()
    for chunk in batched(items, _ROWS_PER_INSERT, strict=False):
        session.execute(insert(PathPreviewItem), list(chunk))
    groups = (
        {
            "preview_id": preview_id,
            "position": position,
            "kind": clash.kind,
            "differs_by": clash.differs_by,
            "place": clash.place,
            "member_count": len(clash.members),
            "members": [
                {
                    "file_id": str(ident),
                    "current_path": current[ident],
                    "projected_path": path,
                    "moves": moves,
                }
                for ident, path, moves in clash.members[:_MEMBERS_KEPT]
            ],
        }
        for position, clash in enumerate(found, start=1)
    )
    for chunk in batched(groups, _ROWS_PER_INSERT // 10, strict=False):
        session.execute(insert(PathPreviewClash), list(chunk))
    return preview


def _what_was_used(session: Session, library_id: UUID, applied: Any) -> dict[str, Any]:
    """Counts for the line that says which approvals a preview used."""
    changed = projection.overlay(applied, projection.View.APPROVED)
    removed_ids: set[UUID] = set()
    with_changes = 0
    for file_id, removed in session.execute(
        select(changed.c.file_id, changed.c.removed)
        .join(File, File.id == changed.c.file_id)
        .where(File.state == FileState.PRESENT.value, File.kind == FileKind.AUDIO_SUPPORTED.value)
    ):
        if removed:
            removed_ids.add(file_id)
        else:
            with_changes += 1
    approved = session.scalar(
        select(func.count())
        .select_from(ActionDecision)
        .join(Action, Action.id == ActionDecision.action_id)
        .where(
            Action.library_id == library_id,
            Action.status == ActionStatus.PROPOSED.value,
            ActionDecision.revoked_at.is_(None),
            ActionDecision.verdict == Verdict.APPROVED.value,
        )
    )
    counted = session.scalar(select(func.count()).select_from(applied).where(applied.c.approved))
    return {
        "removed_ids": removed_ids,
        "files_with_approved_changes": with_changes,
        "approvals_not_counted": (approved or 0) - (counted or 0),
    }


def latest_preview(session: Session, library_id: UUID) -> PathPreview | None:
    return session.scalar(
        select(PathPreview)
        .where(PathPreview.library_id == library_id)
        .order_by(PathPreview.created_at.desc(), PathPreview.id)
        .limit(1)
    )


def prune_path_previews(session: Session) -> int:
    """Delete every preview that is not its library's newest. The API role cannot."""
    newest = (
        select(PathPreview.id)
        .ext(distinct_on(PathPreview.library_id))
        .order_by(PathPreview.library_id, PathPreview.created_at.desc(), PathPreview.id)
    )
    result = session.execute(
        delete(PathPreview)
        .where(PathPreview.id.not_in(newest))
        .execution_options(synchronize_session=False)
    )
    return int(getattr(result, "rowcount", 0) or 0)
