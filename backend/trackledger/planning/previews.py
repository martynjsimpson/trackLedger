"""Storing what a template would do to the whole library (ADR-0051).

Nothing here opens a file. A preview is a report: it proposes nothing and is
never edited, only replaced.
"""

from __future__ import annotations

from itertools import batched
from typing import TYPE_CHECKING, Any, Final
from uuid import uuid4

from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.dialects.postgresql import distinct_on

from trackledger.persistence.analysis import (
    AnalysisRun,
    DeclinedValue,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.catalogue import File, FileKind, FileState, ScanRun
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionStatus,
    ActionType,
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    PathStatus,
    PolicyKind,
    SimulationRun,
    Verdict,
)
from trackledger.planning import projection
from trackledger.planning.canonical import digest
from trackledger.planning.naming import Template, clashes, swaps
from trackledger.planning.policies import current_policies
from trackledger.planning.projection import TAG_FIELDS

if TYPE_CHECKING:
    from datetime import datetime
    from uuid import UUID

    from sqlalchemy.orm import Session

    from trackledger.persistence.catalogue import Library

__all__ = [
    "CLASH_MEANING",
    "MAX_TRACKS",
    "PreviewRefusedError",
    "changed_since",
    "create_preview",
    "latest_preview",
    "prune_path_previews",
    "reserved_places",
    "scan_changes",
    "search_condition",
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
    "swap": ("These tracks would take each other's names, so none of them can go first."),
}

_CHANGES: Final = {
    "scan": "A scan has changed the library since.",
    "analysis": "Duplicates have been checked for again since.",
    "reviews": "You have made decisions about duplicates since.",
    "approvals": "You have made decisions about proposals since.",
    "simulation": "A simulation has run since.",
    "reserved_places": "The quarantine folder or the excluded folders have changed since.",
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

    found = clashes(moving.items(), staying) + swaps(moving, current)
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
            Action.type != ActionType.MOVE_FILE.value,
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


def search_condition(search: str) -> Any:
    """The preview items a path search matches."""
    return or_(
        PathPreviewItem.current_path.icontains(search, autoescape=True),
        PathPreviewItem.projected_path.icontains(search, autoescape=True),
    )


def scan_changes(library_id: UUID, since: datetime) -> tuple[Any, ...]:
    """A scan that changed the catalogue and has not finished before ``since``."""
    changed = (
        ScanRun.files_added + ScanRun.files_updated + ScanRun.files_missing + ScanRun.files_promoted
    )
    # A scan with no finish may have been killed: its counts are saved as it goes.
    unfinished_or_later = or_(ScanRun.finished_at.is_(None), ScanRun.finished_at > since)
    return ScanRun.library_id == library_id, unfinished_or_later, changed > 0


def changed_since(session: Session, library: Library, preview: PathPreview) -> list[dict[str, str]]:
    """What a preview rests on that has moved since it was taken."""
    library_id, since = library.id, preview.created_at

    def any_row(*conditions: Any) -> bool:
        return bool(session.scalar(select(select(1).where(*conditions).exists())))

    changed = {
        "scan": any_row(*scan_changes(library_id, since)),
        "analysis": any_row(AnalysisRun.library_id == library_id, AnalysisRun.finished_at > since),
        "reviews": any_row(
            ReviewDecision.library_id == library_id,
            or_(ReviewDecision.decided_at > since, ReviewDecision.revoked_at > since),
        )
        or any_row(
            PairDecision.library_id == library_id,
            or_(PairDecision.decided_at > since, PairDecision.revoked_at > since),
        )
        or any_row(
            InheritanceSuggestion.library_id == library_id,
            InheritanceSuggestion.decided_at > since,
        )
        or any_row(
            DeclinedValue.library_id == library_id,
            or_(DeclinedValue.decided_at > since, DeclinedValue.revoked_at > since),
        ),
        # A decision about a move changes no path, so it leaves a preview current.
        "approvals": any_row(
            ActionDecision.library_id == library_id,
            ActionDecision.action_id == Action.id,
            Action.type != ActionType.MOVE_FILE.value,
            or_(ActionDecision.decided_at > since, ActionDecision.revoked_at > since),
        ),
        "simulation": any_row(
            SimulationRun.library_id == library_id, SimulationRun.finished_at > since
        ),
        "reserved_places": preview.basis["reserved_places"] != reserved_places(library),
    }
    return [{"code": code, "message": _CHANGES[code]} for code, now in changed.items() if now]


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
