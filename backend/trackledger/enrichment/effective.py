"""The answers that count: the owner's, and a rule's where the owner gave none (ADR-0080).

Everything that reads an accepted match or album reads :func:`effective_answers`.
Undo and history read the owner's own table.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    String,
    Text,
    Uuid,
    and_,
    case,
    cast,
    false,
    literal,
    null,
    or_,
    select,
    union_all,
)
from sqlalchemy.orm import aliased

from trackledger.persistence.catalogue import File
from trackledger.persistence.enrichment import (
    MetadataDecision,
    MetadataRule,
    MetadataRuleAnswer,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.sql.selectable import Subquery

__all__ = ["effective_answers", "strength_of"]


def strength_of(source: Any, artist: Any) -> Any:
    """``named``, ``agrees``, ``partly`` or null, in SQL (ADR-0082).

    ``source`` is how a candidate was found and ``artist`` how its artist compared.
    """
    searched = source.in_(("search", "sound"))
    return case(
        (source.in_(("isrc", "recording_id")), "named"),
        (and_(searched, artist == "agrees"), "agrees"),
        (and_(searched, artist == "partly"), "partly"),
    )


def effective_answers(library_id: UUID) -> Subquery:
    """The owner's active answers and the rule answers that apply now.

    The columns are ``metadata_decision``'s, with ``rule_id``. A rule answer has no
    ``id`` and ``source`` ``rule``. An album accepted by a rule counts only while the
    track's match is for the same recording.
    """
    owner = MetadataDecision
    own = select(
        owner.id,
        owner.library_id,
        owner.file_id,
        owner.revision_id,
        owner.kind,
        owner.subject,
        owner.provider,
        owner.recording_id,
        owner.release_id,
        owner.asset_sha256,
        owner.locked,
        owner.value,
        owner.fields,
        owner.snapshot,
        owner.source,
        owner.preview_id,
        owner.decided_at,
        cast(null(), Uuid).label("rule_id"),
    ).where(owner.library_id == library_id, owner.revoked_at.is_(None))

    answer, rule = MetadataRuleAnswer, MetadataRule
    other, other_rule = aliased(MetadataRuleAnswer), aliased(MetadataRule)
    slot, rejected, match = (aliased(MetadataDecision) for _ in range(3))
    # The track's match, the owner's or else a rule's, is for the album's recording.
    same_recording = case(
        (
            match.id.is_not(None),
            and_(
                match.recording_id == answer.recording_id, match.revision_id == answer.revision_id
            ),
        ),
        else_=and_(
            other.recording_id == answer.recording_id,
            other.revision_id == answer.revision_id,
            other_rule.id.is_not(None),
        ),
    )
    ruled = (
        select(
            cast(null(), Uuid),
            answer.library_id,
            answer.file_id,
            answer.revision_id,
            answer.kind,
            cast(literal(""), String(64)),
            answer.provider,
            answer.recording_id,
            answer.release_id,
            cast(null(), String(64)),
            false(),
            cast(null(), Text),
            answer.fields,
            answer.snapshot,
            cast(literal("rule"), String(24)),
            cast(null(), Uuid),
            answer.created_at,
            answer.rule_id,
        )
        .join(rule, and_(rule.id == answer.rule_id, rule.revoked_at.is_(None)))
        .join(
            File,
            and_(File.id == answer.file_id, File.current_revision_id == answer.revision_id),
        )
        .outerjoin(
            slot,
            and_(
                slot.file_id == answer.file_id,
                slot.kind == answer.kind,
                slot.subject == "",
                slot.revoked_at.is_(None),
            ),
        )
        .outerjoin(
            rejected,
            and_(
                rejected.file_id == answer.file_id,
                rejected.kind == "reject",
                rejected.subject == cast(answer.recording_id, String),
                rejected.revoked_at.is_(None),
            ),
        )
        .outerjoin(
            match,
            and_(
                match.file_id == answer.file_id,
                match.kind == "match",
                match.subject == "",
                match.revoked_at.is_(None),
            ),
        )
        .outerjoin(other, and_(other.file_id == answer.file_id, other.kind == "match"))
        .outerjoin(
            other_rule, and_(other_rule.id == other.rule_id, other_rule.revoked_at.is_(None))
        )
        .where(
            answer.library_id == library_id,
            slot.id.is_(None),
            rejected.id.is_(None),
            or_(answer.kind == "match", same_recording),
        )
    )
    return union_all(own, ruled).subquery()
