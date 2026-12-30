"""What the keeper is missing that another copy already has.

DUP-08's suggestion half. The common and genuinely useful case: two copies of a
track, where the one with better audio has no artwork and a blank album, and the
one you are about to mark unwanted has both. Marking it unwanted and losing that
metadata is a real loss, and noticing it afterwards is too late.

So for each reviewable group with a recommended keeper, this records what could
be transferred from the other members, with the source, the proposed value, the
competing values and the reason. **It writes nothing.** 0.3 produces no tag
write and no proposal; the accept or decline recorded against each suggestion is
the intent 0.4 turns into a ``SET_TAG_FIELDS`` or ``SET_ARTWORK`` proposal, and
which 0.7 must satisfy *before* quarantining the source it came from.

Three rules, each from DUP-08 and each one a thing not to do:

**Fill gaps; never overwrite.** A field the keeper already has is not suggested
for replacement. Its value is an observation of the file, and this release has
no evidence that another copy's value is more correct — only that it is
different. A difference is recorded as a conflict for review, not acted on.

**Album is handled more carefully than anything else.** "Preserve the keeper's
valid existing album by default, and review competing album values rather than
blindly merging them." Release-specific fields are the ones that corrupt a
library when merged carelessly: a track's album, its track number, its disc
number and its year belong to the release it came from, and a compilation copy's
values are correct for the compilation and wrong for the keeper. Those are
suggested only when the keeper has nothing at all, and flagged when the group
disagrees.

**Custom tags are not discarded, and not merged either.** A DJ's comment field
may hold cue points, keys, energy ratings, years of work. It is suggested when
the keeper's is empty and never when it is not, and it is never combined.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.analysis.declines import declined_for, same
from trackledger.analysis.review import (
    candidates_for_group,
    recommendation_for,
)
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    InheritanceIntent,
    InheritanceSuggestion,
    KeeperOutcome,
)
from trackledger.persistence.catalogue import Asset, FileArtwork

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = ["ARTWORK_FIELD", "RELEASE_SPECIFIC_FIELDS", "SUGGESTIBLE_FIELDS", "suggest_inheritance"]

_logger = get_logger(__name__)

#: The pseudo-field for an embedded image.
ARTWORK_FIELD = "artwork"

#: Fields that describe the *release* a copy came from rather than the
#: recording. Suggested only into an empty field, and flagged when the group
#: disagrees: a compilation copy's album, track number and year are correct for
#: the compilation and wrong for an album copy, and merging them is how a
#: library's release information quietly becomes nonsense.
RELEASE_SPECIFIC_FIELDS = frozenset(
    {"album", "album_artist", "track_number", "disc_number", "year"}
)

#: Fields worth transferring, in the order they are suggested. Identity first,
#: then release context, then the DJ-specific fields a real working library
#: depends on.
SUGGESTIBLE_FIELDS: tuple[str, ...] = (
    "artist",
    "title",
    "album",
    "album_artist",
    "year",
    "track_number",
    "disc_number",
    "genre",
    "bpm",
    "musical_key",
    "comment",
)


@dataclass(frozen=True, slots=True)
class _Suggestion:
    """One proposed transfer, before it is written."""

    field: str
    source_file_id: UUID
    source_revision_id: UUID
    value: str | None
    asset_sha256: str | None
    conflict: bool
    conflicting_values: list[dict[str, Any]]
    rationale: str


def _clean(value: str | None) -> str | None:
    return value.strip() if value and value.strip() else None


def suggest_inheritance(
    session: Session,
    library_id: UUID,
    group_key: str,
    *,
    analysis_run_id: UUID | None = None,
) -> int:
    """Recompute inheritance suggestions for one group. Returns how many.

    Unanswered suggestions that no longer apply are removed. One the owner has
    accepted is never removed, whether or not it is still produced: recomputing
    must not quietly un-answer a question they have answered. A declined value is
    not suggested from any copy (ADR-0091).
    """
    recommendation = recommendation_for(session, library_id, group_key)
    if recommendation is None or recommendation.outcome != KeeperOutcome.RECOMMENDED.value:
        # Nothing to inherit *into*. A group with no agreed keeper has no
        # target, and picking one here would be making the decision the review
        # exists to ask about.
        _discard_unanswered(session, library_id, group_key)
        return 0
    keeper_file_id = recommendation.recommended_file_id
    if keeper_file_id is None:  # pragma: no cover - guarded by outcome
        return 0

    candidates = candidates_for_group(session, library_id, group_key)
    keeper = next((c for c in candidates if c.file_id == keeper_file_id), None)
    if keeper is None or len(candidates) < 2:
        _discard_unanswered(session, library_id, group_key)
        return 0
    others = [c for c in candidates if c.file_id != keeper_file_id]

    artwork = _artwork_by_revision(session, [c.revision_id for c in candidates])

    declined: frozenset[tuple[str, str]] = frozenset().union(
        *declined_for(session, library_id, [c.revision_id for c in candidates]).values()
    )
    # Only the other copies' images: a keeper holding the declined one still has artwork.
    for candidate in others:
        artwork[candidate.revision_id] = [
            image
            for image in artwork.get(candidate.revision_id, [])
            if (ARTWORK_FIELD, image["sha256"]) not in declined
        ]

    suggestions: list[_Suggestion] = []
    for field_name in SUGGESTIBLE_FIELDS:
        suggestion = _suggest_field(field_name, keeper, others, declined)
        if suggestion is not None:
            suggestions.append(suggestion)

    image = _suggest_artwork(keeper, others, artwork)
    if image is not None:
        suggestions.append(image)

    return _store(
        session,
        library_id,
        group_key,
        keeper_file_id=keeper.file_id,
        keeper_revision_id=keeper.revision_id,
        suggestions=suggestions,
        analysis_run_id=analysis_run_id,
    )


def _suggest_field(
    field_name: str, keeper: Any, others: list[Any], declined: frozenset[tuple[str, str]]
) -> _Suggestion | None:
    """Suggest one field, or ``None`` if there is nothing worth suggesting."""
    keeper_value = _clean(keeper.tags.get(field_name))

    values: dict[str, list[Any]] = {}
    for candidate in others:
        value = _clean(candidate.tags.get(field_name))
        if value is not None and (field_name, same(field_name, value)) not in declined:
            values.setdefault(value, []).append(candidate)

    if not values:
        return None

    competing = [
        {"value": value, "sources": [c.relative_path for c in sources]}
        for value, sources in sorted(values.items())
    ]

    if keeper_value is not None:
        # The keeper has a value. It is never replaced — "do not overwrite
        # observed metadata" — but a disagreement is worth showing, because the
        # owner may know which is right and this release cannot.
        differing = [
            entry
            for entry in competing
            if same(field_name, str(entry["value"])) != same(field_name, keeper_value)
        ]
        if not differing:
            return None
        best_value = str(differing[0]["value"])
        sources = values[best_value]
        return _Suggestion(
            field=field_name,
            source_file_id=sources[0].file_id,
            source_revision_id=sources[0].revision_id,
            value=best_value,
            asset_sha256=None,
            conflict=True,
            conflicting_values=[{"value": keeper_value, "sources": ["(the keeper)"]}, *differing],
            rationale=(
                f"The keeper already has a {field_name}. Another copy in this group "
                "holds a different one, shown for review. Nothing will be changed "
                "unless you accept it."
            ),
        )

    # The keeper's field is empty, so filling it loses nothing.
    if len(values) > 1 and field_name in RELEASE_SPECIFIC_FIELDS:
        best_value, sources = sorted(values.items())[0]
        return _Suggestion(
            field=field_name,
            source_file_id=sources[0].file_id,
            source_revision_id=sources[0].revision_id,
            value=best_value,
            asset_sha256=None,
            conflict=True,
            conflicting_values=competing,
            rationale=(
                f"The keeper has no {field_name}, and the other copies disagree about "
                "it. This is a release-specific field — a compilation copy's value is "
                "correct for the compilation and wrong here — so choose rather than "
                "letting it be filled in."
            ),
        )

    best_value, sources = sorted(values.items())[0]
    return _Suggestion(
        field=field_name,
        source_file_id=sources[0].file_id,
        source_revision_id=sources[0].revision_id,
        value=best_value,
        asset_sha256=None,
        conflict=False,
        conflicting_values=competing if len(values) > 1 else [],
        rationale=(
            f"The keeper has no {field_name}; {sources[0].relative_path} has one. "
            "Filling an empty field loses nothing."
        ),
    )


def _artwork_by_revision(
    session: Session, revision_ids: list[UUID]
) -> dict[UUID, list[dict[str, Any]]]:
    """Embedded images per revision, largest first."""
    if not revision_ids:
        return {}
    rows = session.execute(
        select(
            FileArtwork.revision_id,
            FileArtwork.asset_sha256,
            Asset.width,
            Asset.height,
            Asset.size_bytes,
            Asset.mime_type,
            FileArtwork.picture_type,
        )
        .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
        .where(FileArtwork.revision_id.in_(revision_ids))
        .order_by(
            func.coalesce(Asset.width, 0) * func.coalesce(Asset.height, 0),
            Asset.size_bytes,
        )
    ).all()
    found: dict[UUID, list[dict[str, Any]]] = {}
    for revision_id, sha256, width, height, size, mime, picture_type in rows:
        found.setdefault(revision_id, []).insert(
            0,
            {
                "sha256": sha256,
                "width": width,
                "height": height,
                "size_bytes": size,
                "mime_type": mime,
                "picture_type": picture_type,
            },
        )
    return found


def _suggest_artwork(
    keeper: Any, others: list[Any], artwork: dict[UUID, list[dict[str, Any]]]
) -> _Suggestion | None:
    """Suggest an embedded image when the keeper has none.

    Only when it has none. Replacing artwork the keeper already carries would
    be overwriting an observation on the strength of nothing better than pixel
    count, and the owner may have chosen that cover deliberately.
    """
    if artwork.get(keeper.revision_id):
        return None

    best: tuple[Any, dict[str, Any]] | None = None
    for candidate in others:
        for image in artwork.get(candidate.revision_id, []):
            area = (image["width"] or 0) * (image["height"] or 0)
            if best is None or area > ((best[1]["width"] or 0) * (best[1]["height"] or 0)):
                best = (candidate, image)
    if best is None:
        return None

    source, image = best
    dimensions = (
        f"{image['width']}x{image['height']}"
        if image["width"] and image["height"]
        else "undeclared dimensions"
    )
    return _Suggestion(
        field=ARTWORK_FIELD,
        source_file_id=source.file_id,
        source_revision_id=source.revision_id,
        value=None,
        asset_sha256=image["sha256"],
        conflict=False,
        conflicting_values=[],
        rationale=(
            f"The keeper carries no embedded artwork; {source.relative_path} has an "
            f"image at {dimensions}. The bytes are already stored, deduplicated by "
            "content."
        ),
    )


def _discard_unanswered(
    session: Session, library_id: UUID, group_key: str, *, keep: Sequence[UUID] = ()
) -> None:
    # The intent is tested in the DELETE itself, so an answer committed after the
    # rows were read is not lost.
    session.execute(
        delete(InheritanceSuggestion).where(
            InheritanceSuggestion.library_id == library_id,
            InheritanceSuggestion.group_key == group_key,
            InheritanceSuggestion.intent == InheritanceIntent.PROPOSED.value,
            InheritanceSuggestion.id.not_in(keep),
        )
    )


def _store(
    session: Session,
    library_id: UUID,
    group_key: str,
    *,
    keeper_file_id: UUID,
    keeper_revision_id: UUID,
    suggestions: list[_Suggestion],
    analysis_run_id: UUID | None,
) -> int:
    """Bring this group's stored suggestions up to date, keeping every answered one."""
    existing = (
        session.execute(
            select(InheritanceSuggestion)
            .where(
                InheritanceSuggestion.library_id == library_id,
                InheritanceSuggestion.group_key == group_key,
            )
            .order_by(InheritanceSuggestion.decided_at)
        )
        .scalars()
        .all()
    )
    stored = {(r.target_revision_id, r.source_revision_id, r.field): r for r in existing}
    # An acceptance follows the same value to a new keeper; the latest one wins.
    answered = {
        (r.field, r.source_revision_id): (r.intent, r.decided_at)
        for r in existing
        if r.intent == InheritanceIntent.ACCEPTED.value
    }

    current: list[UUID] = []
    rows = []
    for suggestion in suggestions:
        evidence: dict[str, Any] = {
            "proposed_value": suggestion.value,
            "proposed_asset_sha256": suggestion.asset_sha256,
            "conflict": suggestion.conflict,
            "conflicting_values": suggestion.conflicting_values,
            "rationale": suggestion.rationale,
            "analysis_run_id": analysis_run_id,
        }
        row = stored.get((keeper_revision_id, suggestion.source_revision_id, suggestion.field))
        if row is not None:
            # Updated in place: the intent is the owner's, including a withdrawn one.
            for name, value in evidence.items():
                setattr(row, name, value)
            current.append(row.id)
            continue
        intent, decided_at = answered.get(
            (suggestion.field, suggestion.source_revision_id),
            (InheritanceIntent.PROPOSED.value, None),
        )
        rows.append(
            {
                **evidence,
                "library_id": library_id,
                "group_key": group_key,
                "target_file_id": keeper_file_id,
                "target_revision_id": keeper_revision_id,
                "source_file_id": suggestion.source_file_id,
                "source_revision_id": suggestion.source_revision_id,
                "field": suggestion.field,
                "intent": intent,
                "decided_at": decided_at,
            }
        )

    _discard_unanswered(session, library_id, group_key, keep=current)
    if rows:
        statement = pg_insert(InheritanceSuggestion).values(rows)
        session.execute(
            statement.on_conflict_do_nothing(
                index_elements=[
                    "group_key",
                    "target_revision_id",
                    "source_revision_id",
                    "field",
                ]
            )
        )
    return len(suggestions)
