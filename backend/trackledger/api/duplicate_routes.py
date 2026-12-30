"""The duplicate review API.

Four properties this module exists to get right, each of them a requirement
that is easy to satisfy incorrectly.

**Counts use distinct files and never double-count overlapping evidence.** A
file is routinely in several groups at once — byte-identical to one copy,
payload-identical to another, acoustically matched to a third. Adding up group
sizes would report it three times and imply three removable copies where there
is one. :func:`summary` counts distinct files, and keeps candidates, confirmed
equality, reviewed equivalence and keeper decisions apart as separate figures
rather than summing them into one "duplicates" number.

**Filters and sort keys are allowlisted**, exactly as the catalogue's are. A
query parameter never reaches SQL as an identifier.

**Bulk selection is frozen, not re-evaluated.** "Accept the recommended keeper
for all 412 exact matches" has to mean *those* 412. A filter re-run at apply
time would silently include groups built since, which is how a bulk action ends
up settling something nobody reviewed. So selection returns explicit group keys
and the apply step takes them, with a preview and its exceptions first.

**Nothing stale is presented as current.** A decision made against a revision
that has since changed is reported as stale rather than as intent, a group
containing one is flagged, and a capped analysis run is reported as incomplete
coverage. "Never present stale, incomplete, failed, unsupported or unanalysed
evidence as a clean result" is the brief's wording and this is where it is kept.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import case, func, select, text, union

from trackledger.analysis.declines import active_declines, audio_of, same
from trackledger.analysis.inheritance import ARTWORK_FIELD
from trackledger.analysis.recording_match import RecordingRules
from trackledger.analysis.review import (
    DecisionRefusedError,
    apply_decisions,
    bulk_acceptable,
    candidates_for_group,
    current_candidate_pair,
    decide_pair,
    group_members,
    group_state,
    lock_review,
    pair_group_key,
    recommend_for_pair,
    recommendation_for,
    settling_groups,
    waiting_for_decision,
)
from trackledger.analysis.review import revoke_decision as revoke
from trackledger.api.deps import OwnerDep, SessionDep, SettingsDep
from trackledger.api.job_table import shown_error
from trackledger.jobs.queue import enqueue
from trackledger.jobs.recording_review import pair_rows, rule_for, rule_preview
from trackledger.logging import get_logger
from trackledger.measurement.states import quality_of
from trackledger.media.resolution import playable
from trackledger.persistence.analysis import (
    DeclinedValue,
    DeclineRevokeReason,
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    EdgeClassification,
    EvidenceMechanism,
    FileEvidence,
    GroupRelation,
    InheritanceIntent,
    InheritanceSuggestion,
    KeeperBatch,
    KeeperBatchItem,
    KeeperOutcome,
    KeeperRecommendation,
    PairDecision,
    PairVerdict,
    RecordingPolicy,
    ReviewDecision,
    ReviewDisposition,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileRevision,
    FileTags,
    Library,
)
from trackledger.persistence.library import resolve_library
from trackledger.persistence.models import Job
from trackledger.planning.conflicts import favour_hash_joins

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["duplicate_router"]

_logger = get_logger(__name__)

duplicate_router = APIRouter(tags=["duplicates"])

MAX_PAGE_SIZE = 100
MAX_SELECTION = 20_000

#: How groups may be sorted. Allowlisted: a sort key never arrives as a string
#: and reaches SQL.
GROUP_SORTS: dict[str, Any] = {
    "members": DuplicateGroup.member_count,
    "size": DuplicateGroup.total_bytes,
    "first_seen": DuplicateGroup.first_seen_at,
    "key": DuplicateGroup.group_key,
}

#: What each relation claims, in the words the review shows. Served with every
#: group so the interface never has to restate the semantics — and so "identical
#: bytes" is never rendered as "duplicate".
RELATION_MEANING: dict[str, dict[str, str]] = {
    GroupRelation.BYTES.value: {
        "label": "Identical files",
        "claim": "Byte-for-byte identical, including tags and artwork.",
        "caution": (
            "Identical bytes are strong identity evidence. They are not permission "
            "to remove a file: two copies in different places can both be wanted."
        ),
    },
    GroupRelation.PAYLOAD.value: {
        "label": "Identical audio",
        "claim": (
            "The same encoded audio under one documented rule for this codec. Tags "
            "and artwork differ."
        ),
        "caution": (
            "The audio is the same. The album, artwork and context may be deliberately different."
        ),
    },
    GroupRelation.DECODED.value: {
        "label": "Identical when decoded",
        "claim": (
            "The decoded samples are identical, at the same sample rate and channel "
            "count. The stored bytes differ."
        ),
        "caution": (
            "These play identically. That does not make them the same release, and "
            "it is not evidence about provenance."
        ),
    },
}

CLASSIFICATION_MEANING: dict[str, dict[str, str]] = {
    EdgeClassification.PROBABLE_RECORDING.value: {
        "label": "Probably the same recording",
        "claim": (
            "Aligned acoustic similarity, with coverage and duration corroborating. "
            "Review before deciding."
        ),
        "caution": (
            "A score is evidence, not a probability. Confirm it yourself before any "
            "copy is marked unwanted."
        ),
    },
    EdgeClassification.RELATED_CANDIDATE.value: {
        "label": "Related",
        "claim": (
            "Acoustically similar, but coverage, duration or a version marker "
            "contradicts a full-track match."
        ),
        "caution": (
            "This is what a radio edit against an extended mix looks like, and what "
            "two mixes sharing an introduction look like. Usually both are wanted."
        ),
    },
    EdgeClassification.TEXT_CANDIDATE.value: {
        "label": "Similar tags",
        "claim": "Artist, title, filename and duration agree closely.",
        "caution": (
            "Text never establishes that two files hold the same recording. A "
            "different recording of the same song looks exactly like this."
        ),
    },
}


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------


class MemberDecision(BaseModel):
    """One file's disposition within a group."""

    file_id: uuid.UUID
    disposition: Annotated[str, Field(pattern="^(keeper|retain|unwanted)$")]


class GroupDecisionRequest(BaseModel):
    """Record dispositions for members of one review group."""

    group_key: Annotated[str, Field(min_length=1, max_length=256)]
    decisions: list[MemberDecision] = Field(min_length=1)
    rationale: str | None = Field(default=None, max_length=2000)


class PairDecisionRequest(BaseModel):
    """Accept or reject one candidate pair."""

    verdict: Annotated[str, Field(pattern="^(distinct|equivalent)$")]
    rationale: str | None = Field(default=None, max_length=2000)


class SelectionRequest(BaseModel):
    """Freeze the current group filter into explicit keys."""

    relation: str | None = None
    decision_status: str | None = None
    recommendation: str | None = None
    min_members: int | None = Field(default=None, ge=2)


class BulkAcceptRequest(BaseModel):
    """Accept the recommended keeper across a frozen selection of groups."""

    group_keys: list[str] = Field(min_length=1, max_length=MAX_SELECTION)
    #: What the owner was shown. A mismatch refuses the whole action rather
    #: than applying a different number of changes than they approved.
    expected_count: int | None = None
    #: When true, nothing is changed and the preview is returned.
    dry_run: bool = True


class InheritanceDecisionRequest(BaseModel):
    """Accept or decline one suggested transfer."""

    intent: Annotated[str, Field(pattern="^(accepted|declined|proposed)$")]


class RevokeDeclinedRequest(BaseModel):
    """Take back declined values."""

    ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _library(session: Session) -> Library:
    library = resolve_library(session)
    if library is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No library is configured. Set one in Settings first.",
        )
    return library


def _member_detail(session: Session, library_id: uuid.UUID, group_key: str) -> list[dict[str, Any]]:
    """Every member of a group, with what the review compares side by side."""
    candidates = candidates_for_group(session, library_id, group_key)
    if not candidates:
        return []

    revision_ids = [candidate.revision_id for candidate in candidates]
    library = session.get(Library, library_id)
    eligible = {
        revision.id
        for file, revision in session.execute(
            select(File, FileRevision)
            .join(FileRevision, FileRevision.id == File.current_revision_id)
            .where(FileRevision.id.in_(revision_ids))
        )
        if playable(file, revision, library)
    }
    artwork: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for revision_id, sha256, width, height, size, mime, picture_type, source in session.execute(
        select(
            FileArtwork.revision_id,
            FileArtwork.asset_sha256,
            Asset.width,
            Asset.height,
            Asset.size_bytes,
            Asset.mime_type,
            FileArtwork.picture_type,
            FileArtwork.source,
        )
        .join(Asset, Asset.sha256 == FileArtwork.asset_sha256)
        .where(FileArtwork.revision_id.in_(revision_ids))
        .order_by(FileArtwork.position)
    ).all():
        artwork.setdefault(revision_id, []).append(
            {
                "sha256": sha256,
                "width": width,
                "height": height,
                "size_bytes": size,
                "mime_type": mime,
                "picture_type": picture_type,
                "source": source,
            }
        )

    evidence: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for row in session.execute(
        select(FileEvidence).where(FileEvidence.revision_id.in_(revision_ids))
    ).scalars():
        evidence.setdefault(row.revision_id, []).append(_evidence_payload(row))

    state = group_state(session, library_id, group_key)
    quality = quality_of(session, revision_ids)
    return [
        {
            "file_id": str(candidate.file_id),
            "playable": candidate.revision_id in eligible,
            "revision_id": str(candidate.revision_id),
            "path": candidate.relative_path,
            "size_bytes": candidate.size_bytes,
            "sha256": candidate.sha256,
            "parse_status": candidate.parse_status,
            "valid": candidate.is_valid,
            "container": candidate.container,
            "audio_codec": candidate.audio_codec,
            "lossless": candidate.lossless,
            "bit_depth": candidate.bit_depth,
            "bitrate_bps": candidate.bitrate_bps,
            # Never sent without its source. An ALAC file's container-declared
            # bitrate is the decoded PCM rate, and the number alone misleads.
            "bitrate_source": candidate.bitrate_source,
            "sample_rate_hz": candidate.sample_rate_hz,
            "channels": candidate.channels,
            "duration_seconds": candidate.duration_seconds,
            "tags": dict(candidate.tags),
            "artwork": artwork.get(candidate.revision_id, []),
            "evidence": evidence.get(candidate.revision_id, []),
            "quality": quality.get(candidate.revision_id),
            "disposition": state.dispositions.get(candidate.file_id),
            "decision_is_stale": candidate.file_id in state.stale_files,
        }
        for candidate in candidates
    ]


def _evidence_payload(row: FileEvidence) -> dict[str, Any]:
    """One evidence row as the review shows it.

    The fingerprint's own value is deliberately omitted: it is a thousand
    integers that mean nothing to a reader, and sending it would make every
    group response large for no benefit. Its measurements are in the detail.
    """
    value = row.value
    if row.mechanism == EvidenceMechanism.FINGERPRINT.value and value:
        value = None
    return {
        "mechanism": row.mechanism,
        "status": row.status,
        "value": value,
        "comparison_domain": row.comparison_domain,
        "algorithm": row.algorithm,
        "algorithm_version": row.algorithm_version,
        "computed_at": row.computed_at.isoformat(),
        "duration_ms": row.duration_ms,
        "detail": dict(row.detail),
    }


def _group_row(
    session: Session,
    library_id: uuid.UUID,
    group: DuplicateGroup,
    recommendation: KeeperRecommendation | None,
    keeper_path: str | None,
    settled_by: str | None,
) -> dict[str, Any]:
    state = group_state(session, library_id, group.group_key)
    return {
        "group_key": group.group_key,
        "relation": group.relation,
        "relation_version": group.relation_version,
        "comparison_domain": group.comparison_domain,
        "meaning": RELATION_MEANING.get(group.relation, {}),
        "member_count": group.member_count,
        "total_bytes": group.total_bytes,
        "first_seen_at": group.first_seen_at.isoformat(),
        "updated_at": group.updated_at.isoformat(),
        "recommendation": (
            None
            if recommendation is None
            else {
                "outcome": recommendation.outcome,
                "recommended_file_id": (
                    str(recommendation.recommended_file_id)
                    if recommendation.recommended_file_id
                    else None
                ),
                "reason_code": recommendation.reason_code,
                "summary": recommendation.explanation.get("summary"),
                "path": keeper_path,
            }
        ),
        "decided_members": len(state.dispositions),
        "stale_decisions": len(state.stale_files),
        "needs_review": not state.dispositions and settled_by is None,
        "settled_by": settled_by,
    }


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------


def _representative_edges(query: Any) -> Any:
    """One card per revision pair, preferring the stronger acoustic evidence."""
    edge = DuplicateEdge
    ranked = query.with_only_columns(
        edge.id,
        func.row_number()
        .over(
            partition_by=(edge.revision_a_id, edge.revision_b_id),
            order_by=(
                case(
                    (edge.classification == "probable_recording", 0),
                    (edge.method == "fingerprint", 1),
                    else_=2,
                ),
                edge.id,
            ),
        )
        .label("position"),
    ).subquery()
    return select(ranked.c.id).where(ranked.c.position == 1)


@duplicate_router.get("/duplicates/summary")
def summary(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    """Headline counts, with each kind of thing counted separately.

    There is deliberately no single "duplicates" number. A file byte-identical
    to one copy and acoustically similar to another is one file in two
    different situations, and the useful answer is both figures rather than
    their sum.
    """
    library = _library(session)

    groups_by_relation = dict(
        session.execute(
            select(DuplicateGroup.relation, func.count())
            .where(DuplicateGroup.library_id == library.id)
            .group_by(DuplicateGroup.relation)
        ).all()
    )
    current_pairs = current_candidate_pair(library.id)
    pairs_by_classification = dict(
        session.execute(
            select(DuplicateEdge.classification, func.count())
            .where(
                DuplicateEdge.id.in_(
                    _representative_edges(select(DuplicateEdge).where(current_pairs))
                )
            )
            .group_by(DuplicateEdge.classification)
        ).all()
    )

    # Distinct files, across both kinds of evidence. A UNION rather than a sum:
    # summing would count a file in three groups three times and imply three
    # removable copies.
    in_groups = (
        select(DuplicateGroupMember.file_id.label("file_id"))
        .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
        .where(DuplicateGroup.library_id == library.id)
    )
    edge_a = select(DuplicateEdge.file_a_id.label("file_id")).where(current_pairs)
    edge_b = select(DuplicateEdge.file_b_id.label("file_id")).where(current_pairs)
    files_in_groups = int(
        session.execute(
            select(func.count()).select_from(in_groups.distinct().subquery())
        ).scalar_one()
    )
    files_with_any_evidence = int(
        session.execute(
            select(func.count()).select_from(union(in_groups, edge_a, edge_b).subquery())
        ).scalar_one()
    )

    #: Removable copies, if every group's recommendation were accepted. Members
    #: minus one per group, over proven equality groups only — the honest
    #: reading of "how much is genuinely duplicated".
    redundant = int(
        session.execute(
            select(func.coalesce(func.sum(DuplicateGroup.member_count - 1), 0)).where(
                DuplicateGroup.library_id == library.id
            )
        ).scalar_one()
    )

    recommendations = dict(
        session.execute(
            select(KeeperRecommendation.outcome, func.count())
            .where(KeeperRecommendation.library_id == library.id)
            .group_by(KeeperRecommendation.outcome)
        ).all()
    )
    dispositions = dict(
        session.execute(
            select(ReviewDecision.disposition, func.count())
            .where(
                ReviewDecision.library_id == library.id,
                ReviewDecision.revoked_at.is_(None),
            )
            .group_by(ReviewDecision.disposition)
        ).all()
    )
    verdicts = dict(
        session.execute(
            select(PairDecision.verdict, func.count())
            .where(
                PairDecision.library_id == library.id,
                PairDecision.revoked_at.is_(None),
            )
            .group_by(PairDecision.verdict)
        ).all()
    )

    total_groups = sum(groups_by_relation.values())
    favour_hash_joins(session)
    awaiting = int(
        session.execute(
            select(func.count())
            .select_from(DuplicateGroup)
            .where(DuplicateGroup.library_id == library.id, waiting_for_decision(library.id))
        ).scalar_one()
    )

    return {
        "groups": {
            "total": total_groups,
            "by_relation": {
                relation.value: groups_by_relation.get(relation.value, 0)
                for relation in GroupRelation
            },
            "reviewed": total_groups - awaiting,
            "awaiting_review": awaiting,
        },
        "candidate_pairs": {
            "total": sum(pairs_by_classification.values()),
            "by_classification": {
                classification.value: pairs_by_classification.get(classification.value, 0)
                for classification in EdgeClassification
            },
        },
        "files": {
            "in_equality_groups": files_in_groups,
            "with_any_evidence": files_with_any_evidence,
            "redundant_copies_in_equality_groups": redundant,
        },
        "recommendations": {
            outcome.value: recommendations.get(outcome.value, 0) for outcome in KeeperOutcome
        },
        "decisions": {
            "dispositions": {
                disposition.value: dispositions.get(disposition.value, 0)
                for disposition in ReviewDisposition
            },
            "pair_verdicts": {
                verdict.value: verdicts.get(verdict.value, 0) for verdict in PairVerdict
            },
        },
        "meanings": {
            "relations": RELATION_MEANING,
            "classifications": CLASSIFICATION_MEANING,
        },
    }


# ---------------------------------------------------------------------------
# Groups
# ---------------------------------------------------------------------------


def group_query(
    library_id: uuid.UUID,
    *,
    relation: str | None,
    decision_status: str | None,
    recommendation: str | None,
    min_members: int | None,
) -> Any:
    query = select(DuplicateGroup).where(DuplicateGroup.library_id == library_id)

    if relation:
        if relation not in {member.value for member in GroupRelation}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown relation '{relation}'. Expected one of: "
                    f"{', '.join(member.value for member in GroupRelation)}."
                ),
            )
        query = query.where(DuplicateGroup.relation == relation)

    if min_members is not None:
        query = query.where(DuplicateGroup.member_count >= min_members)

    if decision_status:
        if decision_status == "undecided":
            query = query.where(waiting_for_decision(library_id))
        elif decision_status == "decided":
            query = query.where(~waiting_for_decision(library_id))
        else:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Unknown decision_status. Expected 'decided' or 'undecided'.",
            )

    if recommendation:
        if recommendation not in {member.value for member in KeeperOutcome}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown recommendation '{recommendation}'. Expected one of: "
                    f"{', '.join(member.value for member in KeeperOutcome)}."
                ),
            )
        matching = select(KeeperRecommendation.group_key).where(
            KeeperRecommendation.library_id == library_id,
            KeeperRecommendation.outcome == recommendation,
        )
        query = query.where(DuplicateGroup.group_key.in_(matching))

    return query


@duplicate_router.get("/duplicates/groups")
def list_groups(
    session: SessionDep,
    _owner: OwnerDep,
    relation: Annotated[str | None, Query(max_length=16)] = None,
    decision_status: Annotated[str | None, Query(max_length=16)] = None,
    recommendation: Annotated[str | None, Query(max_length=24)] = None,
    min_members: Annotated[int | None, Query(ge=2)] = None,
    sort: Annotated[str, Query(max_length=16)] = "members",
    direction: Annotated[str, Query(pattern="^(asc|desc)$")] = "desc",
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 25,
) -> dict[str, Any]:
    """A page of equality groups, filtered and sorted server-side."""
    library = _library(session)
    column = GROUP_SORTS.get(sort)
    if column is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Cannot sort by '{sort}'. Expected one of: {', '.join(sorted(GROUP_SORTS))}.",
        )

    query = group_query(
        library.id,
        relation=relation,
        decision_status=decision_status,
        recommendation=recommendation,
        min_members=min_members,
    )
    if decision_status:
        favour_hash_joins(session)
    total = int(session.execute(select(func.count()).select_from(query.subquery())).scalar_one())
    ordering = column.desc() if direction == "desc" else column.asc()
    groups = (
        session.execute(
            query.order_by(ordering, DuplicateGroup.group_key)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    if decision_status:
        favour_hash_joins(session, on=False)

    keys = [group.group_key for group in groups]
    settled = settling_groups(session, library.id, keys)
    recommendations: dict[str, tuple[KeeperRecommendation, str | None]] = {}
    if keys:
        recommendations = {
            row.group_key: (row, path)
            for row, path in session.execute(
                select(KeeperRecommendation, File.relative_path)
                .outerjoin(File, File.id == KeeperRecommendation.recommended_file_id)
                .where(
                    KeeperRecommendation.library_id == library.id,
                    KeeperRecommendation.group_key.in_(keys),
                )
            )
        }

    rows: list[dict[str, Any]] = []
    for group in groups:
        recommended, keeper_path = recommendations.get(group.group_key, (None, None))
        rows.append(
            _group_row(
                session,
                library.id,
                group,
                recommended,
                keeper_path,
                settled.get(group.group_key),
            )
        )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "groups": rows,
    }


@duplicate_router.get("/duplicates/group")
def get_group(
    session: SessionDep,
    _owner: OwnerDep,
    key: Annotated[str, Query(min_length=1, max_length=256)],
) -> dict[str, Any]:
    """One review group in full: members side by side, evidence and reasoning.

    Taken as a query parameter rather than a path segment because a group key
    contains colons and a hash, and URL-encoding it through a path is a source
    of bugs for no benefit.
    """
    library = _library(session)
    members = _member_detail(session, library.id, key)
    if not members:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "No such review group. It may have been rebuilt by a later check "
                "for duplicates; reload the list."
            ),
        )

    group = session.execute(
        select(DuplicateGroup).where(
            DuplicateGroup.library_id == library.id,
            DuplicateGroup.group_key == key,
        )
    ).scalar_one_or_none()
    recommendation = recommendation_for(session, library.id, key)
    state = group_state(session, library.id, key)

    suggestions = (
        session.execute(
            select(InheritanceSuggestion).where(
                InheritanceSuggestion.library_id == library.id,
                InheritanceSuggestion.group_key == key,
            )
        )
        .scalars()
        .all()
    )
    revisions = dict(group_members(session, library.id, key))
    declined = _declines_covering(session, library.id, set(revisions.values()))
    covered = {(d.field, same(d.field, d.value)) for d in declined}
    suggestions = [row for row in suggestions if not _is_covered(row, covered)]
    kept_revision = (
        revisions.get(recommendation.recommended_file_id)
        if recommendation is not None
        and recommendation.outcome == KeeperOutcome.RECOMMENDED.value
        and recommendation.recommended_file_id is not None
        else None
    )
    applies = {
        row.id: row.target_revision_id == kept_revision
        and row.source_revision_id in revisions.values()
        for row in suggestions
    }
    # An old ``declined`` answer that no decline covers has been taken back.
    intents = {
        row.id: InheritanceIntent.PROPOSED.value
        if row.intent == InheritanceIntent.DECLINED.value
        else row.intent
        for row in suggestions
    }
    suggestions = [row for row in suggestions if applies[row.id] or row.intent == intents[row.id]]
    decisions = (
        session.execute(
            select(ReviewDecision)
            .where(
                ReviewDecision.library_id == library.id,
                ReviewDecision.group_key == key,
            )
            .order_by(ReviewDecision.decided_at.desc())
        )
        .scalars()
        .all()
    )

    return {
        "group_key": key,
        "relation": group.relation if group else "confirmed_pair",
        "meaning": (
            RELATION_MEANING.get(group.relation, {})
            if group
            else {
                "label": "Confirmed equivalent",
                "claim": "You confirmed these two hold the same recording.",
                "caution": (
                    "This is your judgement, not the algorithm's. The evidence that "
                    "prompted it is shown with the pair."
                ),
            }
        ),
        "member_count": len(members),
        "settled_by": settling_groups(session, library.id, [key]).get(key),
        "members": members,
        "recommendation": (
            None
            if recommendation is None
            else {
                "outcome": recommendation.outcome,
                "recommended_file_id": (
                    str(recommendation.recommended_file_id)
                    if recommendation.recommended_file_id
                    else None
                ),
                "reason_code": recommendation.reason_code,
                "explanation": dict(recommendation.explanation),
                "computed_at": recommendation.computed_at.isoformat(),
            }
        ),
        "stale_decisions": [str(file_id) for file_id in sorted(state.stale_files, key=str)],
        "inheritance": [
            {
                "id": str(row.id),
                "field": row.field,
                "target_file_id": str(row.target_file_id),
                "source_file_id": str(row.source_file_id),
                "proposed_value": row.proposed_value,
                "proposed_asset_sha256": row.proposed_asset_sha256,
                "conflict": row.conflict,
                "conflicting_values": _offered(row, covered),
                "rationale": (
                    row.rationale
                    if applies[row.id] or intents[row.id] == InheritanceIntent.PROPOSED.value
                    else (
                        f"You {row.intent} this, and your answer is kept. It no longer "
                        "matches this group: the recommended keeper or the copy it came "
                        "from has changed."
                    )
                ),
                "intent": intents[row.id],
                "applies": applies[row.id],
            }
            for row in suggestions
        ],
        "declined": _declined_payload(declined),
        "decision_history": [
            {
                "id": str(row.id),
                "file_id": str(row.file_id),
                "revision_id": str(row.revision_id),
                "disposition": row.disposition,
                "source": row.source,
                "rationale": row.rationale,
                "decided_at": row.decided_at.isoformat(),
                "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
                "revoke_reason": row.revoke_reason,
            }
            for row in decisions
        ],
    }


@duplicate_router.post("/duplicates/group/decisions")
def record_group_decisions(
    body: GroupDecisionRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Record dispositions for members of one group, or refuse the whole set."""
    library = _library(session)
    wanted = {
        decision.file_id: ReviewDisposition(decision.disposition) for decision in body.decisions
    }
    try:
        recorded = apply_decisions(
            session,
            library.id,
            body.group_key,
            wanted,
            rationale=body.rationale,
        )
    except DecisionRefusedError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "conflicts": exc.conflicts},
        ) from exc
    session.commit()
    return {
        "group_key": body.group_key,
        "recorded": len(recorded),
        "dispositions": {str(file_id): d.value for file_id, d in wanted.items()},
    }


@duplicate_router.post("/duplicates/decisions/{decision_id}/revoke")
def revoke_group_decision(
    decision_id: uuid.UUID, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Withdraw one review decision.

    Refused when it would leave a group with no copy to keep — revoking a
    keeper can empty a group exactly as marking the last copy unwanted can.
    """
    library = _library(session)
    try:
        revoked = revoke(session, library.id, decision_id)
    except DecisionRefusedError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "conflicts": exc.conflicts},
        ) from exc
    if not revoked:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No such active decision.",
        )
    session.commit()
    return {"decision_id": str(decision_id), "revoked": True}


# ---------------------------------------------------------------------------
# Candidate pairs
# ---------------------------------------------------------------------------


def pair_query(
    library_id: uuid.UUID,
    *,
    classification: str | None,
    method: str | None,
    decision: str | None,
) -> Any:
    """Current candidate edges under the list's filters, before one is picked per pair."""
    query = select(DuplicateEdge).where(current_candidate_pair(library_id))

    if classification:
        if classification not in {member.value for member in EdgeClassification}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=(
                    f"Unknown classification '{classification}'. Expected one of: "
                    f"{', '.join(member.value for member in EdgeClassification)}."
                ),
            )
        query = query.where(DuplicateEdge.classification == classification)
    if method:
        if method not in {EvidenceMechanism.FINGERPRINT.value, EvidenceMechanism.TEXT.value}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Unknown method. Expected 'fingerprint' or 'text'.",
            )
        query = query.where(DuplicateEdge.method == method)

    if decision:
        decided = select(PairDecision.id).where(
            PairDecision.revision_a_id == DuplicateEdge.revision_a_id,
            PairDecision.revision_b_id == DuplicateEdge.revision_b_id,
            PairDecision.library_id == library_id,
            PairDecision.revoked_at.is_(None),
        )
        if decision == "undecided":
            query = query.where(~decided.exists())
        elif decision == "automatic":
            query = query.where(decided.where(PairDecision.automatic.is_(True)).exists())
        elif decision in {member.value for member in PairVerdict}:
            query = query.where(decided.where(PairDecision.verdict == decision).exists())
        else:
            raise HTTPException(422, "Unknown decision filter.")

    return query


@duplicate_router.get("/duplicates/pairs")
def list_pairs(
    session: SessionDep,
    _owner: OwnerDep,
    classification: Annotated[str | None, Query(max_length=24)] = None,
    method: Annotated[str | None, Query(max_length=24)] = None,
    decision: Annotated[str | None, Query(max_length=16)] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = 25,
) -> dict[str, Any]:
    """A page of candidate pairs, newest and strongest first."""
    library = _library(session)
    query = pair_query(library.id, classification=classification, method=method, decision=decision)
    # Straight after a first large analysis there are no statistics, and nested
    # loops over the new pairs do not finish.
    favour_hash_joins(session)
    query = select(DuplicateEdge).where(DuplicateEdge.id.in_(_representative_edges(query)))
    total = int(session.execute(select(func.count()).select_from(query.subquery())).scalar_one())
    edges = (
        session.execute(
            query.order_by(DuplicateEdge.score.desc().nullslast(), DuplicateEdge.id)
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    # Lookups of a few ids from here, where a nested loop is right.
    favour_hash_joins(session, on=False)
    quality = quality_of(
        session, [side for edge in edges for side in (edge.revision_a_id, edge.revision_b_id)]
    )

    return {
        "total": total,
        "page": page,
        "page_size": page_size,
        "pages": (total + page_size - 1) // page_size if total else 0,
        "pairs": [_pair_row(session, edge, library, quality) for edge in edges],
    }


def _pair_row(
    session: Session,
    edge: DuplicateEdge,
    library: Library,
    quality: dict[uuid.UUID, dict[str, Any]],
) -> dict[str, Any]:
    sides = {
        revision.id: {
            "file_id": str(file.id),
            "revision_id": str(revision.id),
            "playable": file.current_revision_id == revision.id
            and playable(file, revision, library),
            "path": file.relative_path,
            "duration_seconds": revision.duration_seconds,
            "container": revision.container,
            "audio_codec": revision.audio_codec,
            "codec": revision.codec,
            "bitrate_bps": revision.bitrate_bps,
            "bitrate_mode": revision.bitrate_mode,
            "bitrate_source": revision.bitrate_source,
            "bit_depth": revision.bit_depth,
            "sample_rate_hz": revision.sample_rate_hz,
            "lossless": revision.lossless,
            "artist": artist,
            "title": title,
            "album": album,
            "quality": quality.get(revision.id),
        }
        for file, revision, artist, title, album in session.execute(
            select(File, FileRevision, FileTags.artist, FileTags.title, FileTags.album)
            .join(FileRevision, FileRevision.file_id == File.id)
            .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
            .where(FileRevision.id.in_((edge.revision_a_id, edge.revision_b_id)))
        ).all()
    }

    verdict = session.execute(
        select(PairDecision).where(
            PairDecision.revision_a_id == edge.revision_a_id,
            PairDecision.revision_b_id == edge.revision_b_id,
            PairDecision.revoked_at.is_(None),
        )
    ).scalar_one_or_none()

    policy = session.get(RecordingPolicy, library.id)
    verification = None
    if policy is not None:
        row = pair_rows(session, library.id, (edge.revision_a_id, edge.revision_b_id)).first()
        if row is not None:
            _, reason = rule_for(row, RecordingRules(**policy.rules))
            verification = {**(row.evidence or {}), "explanation": reason}
    return {
        "id": str(edge.id),
        "method": edge.method,
        "verification": verification,
        "method_version": edge.method_version,
        "classification": edge.classification,
        "meaning": CLASSIFICATION_MEANING.get(edge.classification, {}),
        "score": edge.score,
        "evidence": dict(edge.evidence),
        "a": sides.get(edge.revision_a_id),
        "b": sides.get(edge.revision_b_id),
        "decision": (
            None
            if verdict is None
            else {
                "automatic": verdict.automatic,
                "verdict": verdict.verdict,
                "rationale": verdict.rationale,
                "decided_at": verdict.decided_at.isoformat(),
            }
        ),
        "review_group_key": pair_group_key(edge.revision_a_id, edge.revision_b_id),
        "first_seen_at": edge.first_seen_at.isoformat(),
    }


@duplicate_router.post("/duplicates/pairs/{edge_id}/decision")
def record_pair_decision(
    edge_id: uuid.UUID,
    body: PairDecisionRequest,
    session: SessionDep,
    settings: SettingsDep,
    _owner: OwnerDep,
) -> dict[str, Any]:
    """Accept or reject one candidate pair.

    ``distinct`` is the durable rejection: a rerun must not ask again.
    ``equivalent`` promotes the pair into a review group of two, from which
    keeper decisions become available.
    """
    library = _library(session)
    edge = session.scalar(
        select(DuplicateEdge).where(DuplicateEdge.id == edge_id, current_candidate_pair(library.id))
    )
    if edge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such pair.")

    try:
        decision = decide_pair(
            session,
            library.id,
            edge.revision_a_id,
            edge.revision_b_id,
            PairVerdict(body.verdict),
            rationale=body.rationale,
        )
    except DecisionRefusedError as exc:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"message": str(exc), "conflicts": exc.conflicts},
        ) from exc

    group_key = pair_group_key(edge.revision_a_id, edge.revision_b_id)
    recommended: dict[str, Any] | None = None
    if decision.verdict == PairVerdict.EQUIVALENT.value:
        keeper = recommend_for_pair(session, library.id, group_key, settings)
        if keeper is not None:
            recommended = {
                "outcome": keeper.outcome.value,
                "recommended_file_id": (
                    str(keeper.recommended_file_id) if keeper.recommended_file_id else None
                ),
                "reason_code": keeper.reason_code,
                "summary": keeper.explanation.get("summary"),
            }

    session.commit()
    return {
        "pair_id": str(edge_id),
        "verdict": decision.verdict,
        "review_group_key": group_key,
        "recommendation": recommended,
    }


# ---------------------------------------------------------------------------
# Selection and bulk
# ---------------------------------------------------------------------------


@duplicate_router.post("/duplicates/selection")
def create_selection(
    body: SelectionRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Freeze the current group filter into an explicit list of keys.

    The same discipline the catalogue's selection uses, and for the same
    reason: "all 412 exact matches" has to mean *those* 412. A filter re-run
    when the action is applied would silently include groups built since, which
    is how a bulk action settles something nobody looked at.

    Selection spans every matching group, not the loaded page.
    """
    library = _library(session)
    query = group_query(
        library.id,
        relation=body.relation,
        decision_status=body.decision_status,
        recommendation=body.recommendation,
        min_members=body.min_members,
    )
    favour_hash_joins(session)
    keys = list(
        session.execute(
            query.with_only_columns(DuplicateGroup.group_key)
            .order_by(DuplicateGroup.group_key)
            .limit(MAX_SELECTION + 1)
        ).scalars()
    )
    truncated = len(keys) > MAX_SELECTION
    if truncated:
        keys = keys[:MAX_SELECTION]
    return {
        "count": len(keys),
        "truncated": truncated,
        "group_keys": keys,
        "filter": body.model_dump(exclude_none=True),
    }


@duplicate_router.post("/duplicates/bulk/accept-keepers")
def bulk_accept_keepers(
    body: BulkAcceptRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    """Accept the recommended keeper across a frozen selection of groups.

    **Exact relations only**, and the restriction is not configurable. Byte,
    payload and decoded equality are proven facts about the audio; acoustic and
    text candidates are not, and the brief is explicit that weak candidates must
    never be silently bulk-marked unwanted. A group of either kind in the
    selection appears in the exceptions and is skipped.

    Defaults to a dry run. The preview lists the groups that will be settled,
    the files affected and every exception with its reason — before anything is
    changed, not after.
    """
    library = _library(session)

    if body.expected_count is not None and body.expected_count != len(body.group_keys):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"This request carries {len(body.group_keys)} groups but you were shown "
                f"{body.expected_count}. Nothing was changed. Reload the selection."
            ),
        )

    if not body.dry_run:
        lock_review(session, library.id)
    eligible, exceptions = bulk_acceptable(session, library.id, body.group_keys)

    preview: list[dict[str, Any]] = []
    affected_files = 0
    for group_key in eligible:
        recommendation = recommendation_for(session, library.id, group_key)
        if recommendation is None or recommendation.recommended_file_id is None:
            continue  # pragma: no cover - bulk_acceptable already filtered these
        state = group_state(session, library.id, group_key)
        unwanted = [
            file_id
            for file_id, _revision in state.members
            if file_id != recommendation.recommended_file_id
        ]
        affected_files += len(state.members)
        preview.append(
            {
                "group_key": group_key,
                "keeper_file_id": str(recommendation.recommended_file_id),
                "unwanted_file_ids": [str(file_id) for file_id in unwanted],
                "members": len(state.members),
                "reason": recommendation.explanation.get("summary"),
            }
        )

    if body.dry_run:
        return {
            "dry_run": True,
            "groups_requested": len(body.group_keys),
            "groups_to_apply": len(preview),
            "files_affected": affected_files,
            "copies_to_mark_unwanted": sum(len(entry["unwanted_file_ids"]) for entry in preview),
            "preview": preview,
            "exceptions": exceptions,
        }

    applied: list[str] = []
    failures: list[dict[str, Any]] = list(exceptions)
    # Widest first, so that a group a wider one settles is skipped rather than
    # applied over it.
    for entry in sorted(preview, key=lambda entry: (-entry["members"], entry["group_key"])):
        wanted = {
            uuid.UUID(entry["keeper_file_id"]): ReviewDisposition.KEEPER,
            **{
                uuid.UUID(file_id): ReviewDisposition.UNWANTED
                for file_id in entry["unwanted_file_ids"]
            },
        }
        try:
            with session.begin_nested():
                apply_decisions(
                    session,
                    library.id,
                    entry["group_key"],
                    wanted,
                    source="bulk_accept",
                    rationale="Accepted the recommended keeper in a bulk action.",
                )
        except DecisionRefusedError as exc:
            # One refusal must not abandon the rest, and must not be silent.
            failures.append({"group_key": entry["group_key"], "reason": str(exc)})
            continue
        applied.append(entry["group_key"])

    session.commit()
    _logger.info(
        "bulk_keepers_accepted",
        groups_applied=len(applied),
        groups_skipped=len(failures),
    )
    return {
        "dry_run": False,
        "groups_requested": len(body.group_keys),
        "groups_applied": len(applied),
        "applied": applied,
        "exceptions": failures,
    }


# ---------------------------------------------------------------------------
# Inheritance
# ---------------------------------------------------------------------------


def _declines_covering(
    session: Session, library_id: uuid.UUID, revision_ids: set[uuid.UUID]
) -> list[DeclinedValue]:
    """Active declines that hold for a set of copies, newest first."""
    declines = active_declines(session, library_id)
    if not declines:
        return []
    keys: set[str] = set().union(*audio_of(session, revision_ids).values())
    return [row for row in declines if keys.intersection(row.audio)]


def _value_of(suggestion: InheritanceSuggestion) -> str | None:
    if suggestion.field == ARTWORK_FIELD:
        return suggestion.proposed_asset_sha256
    return (suggestion.proposed_value or "").strip() or None


def _is_covered(suggestion: InheritanceSuggestion, covered: set[tuple[str, str]]) -> bool:
    value = _value_of(suggestion)
    return value is not None and (suggestion.field, same(suggestion.field, value)) in covered


def _offered(
    suggestion: InheritanceSuggestion, covered: set[tuple[str, str]]
) -> list[dict[str, Any]]:
    """The competing values, without the declined ones. The keeper's own always shows."""
    return [
        entry
        for entry in suggestion.conflicting_values
        if entry["sources"] == ["(the keeper)"]
        or (suggestion.field, same(suggestion.field, entry["value"])) not in covered
    ]


def _declined_payload(declines: list[DeclinedValue]) -> list[dict[str, Any]]:
    """One entry per value, newest first."""
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for row in declines:
        artwork = row.field == ARTWORK_FIELD
        entry = found.setdefault(
            (row.field, same(row.field, row.value)),
            {
                "field": row.field,
                "value": None if artwork else row.value,
                "asset_sha256": row.value if artwork else None,
                "ids": [],
                "declined_at": row.decided_at.isoformat(),
            },
        )
        entry["ids"].append(str(row.id))
    return list(found.values())


def _decline(session: Session, suggestion: InheritanceSuggestion) -> None:
    """Remember the value for the audio of both copies, and withdraw acceptances of it."""
    value = _value_of(suggestion)
    revisions = {suggestion.target_revision_id, suggestion.source_revision_id}
    audio: set[str] = set().union(*audio_of(session, revisions).values())
    if value is None or not audio:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This suggestion can no longer be declined. Reload the page.",
        )
    wanted = (suggestion.field, same(suggestion.field, value))
    if not any(
        (row.field, same(row.field, row.value)) == wanted and audio.intersection(row.audio)
        for row in active_declines(session, suggestion.library_id)
    ):
        session.add(
            DeclinedValue(
                library_id=suggestion.library_id,
                field=suggestion.field,
                value=value,
                audio=sorted(audio),
                target_file_id=suggestion.target_file_id,
                source_file_id=suggestion.source_file_id,
                decided_at=utc_now(),
            )
        )
    accepted = [
        row
        for row in session.scalars(
            select(InheritanceSuggestion).where(
                InheritanceSuggestion.library_id == suggestion.library_id,
                InheritanceSuggestion.field == suggestion.field,
                InheritanceSuggestion.intent == InheritanceIntent.ACCEPTED.value,
            )
        )
        if _is_covered(row, {wanted})
    ]
    # Wherever it was accepted: any copy holding this audio is covered.
    heard = audio_of(
        session, {r for row in accepted for r in (row.target_revision_id, row.source_revision_id)}
    )
    for row in accepted:
        keys = heard.get(row.target_revision_id, set()) | heard.get(row.source_revision_id, set())
        if audio & keys:
            row.intent = InheritanceIntent.PROPOSED.value
            row.decided_at = None


def _end_declines(session: Session, suggestion: InheritanceSuggestion) -> None:
    """Accepting a value ends the declines of it that cover these copies."""
    revisions = {suggestion.target_revision_id, suggestion.source_revision_id}
    revisions.update(
        revision
        for _file, revision in group_members(session, suggestion.library_id, suggestion.group_key)
    )
    for row in _declines_covering(session, suggestion.library_id, revisions):
        if _is_covered(suggestion, {(row.field, same(row.field, row.value))}):
            row.revoked_at = utc_now()
            row.revoke_reason = DeclineRevokeReason.ACCEPTED.value


@duplicate_router.post("/duplicates/inheritance/{suggestion_id}")
def decide_inheritance(
    suggestion_id: uuid.UUID,
    body: InheritanceDecisionRequest,
    session: SessionDep,
    _owner: OwnerDep,
) -> dict[str, Any]:
    """Accept or decline one suggested transfer.

    Either records what you want and **writes nothing** to any file. An accepted
    value is proposed by the next simulation. A declined value is not suggested
    or proposed for this track again, whichever copy has it.
    """
    library = _library(session)
    lock_review(session, library.id)
    suggestion = session.get(InheritanceSuggestion, suggestion_id)
    if suggestion is None or suggestion.library_id != library.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such suggestion.")

    intent = InheritanceIntent(body.intent)
    if intent is InheritanceIntent.DECLINED:
        # The suggestion is left alone: an answer on it would change the identity
        # of every proposal for these copies (ADR-0092).
        _decline(session, suggestion)
    else:
        if intent is InheritanceIntent.ACCEPTED:
            _end_declines(session, suggestion)
        suggestion.intent = intent.value
        suggestion.decided_at = None if intent is InheritanceIntent.PROPOSED else utc_now()
    session.commit()
    return {
        "suggestion_id": str(suggestion_id),
        "intent": intent.value,
        "note": "Recorded. Nothing has been written to any file.",
    }


@duplicate_router.post("/duplicates/declined/revoke")
def revoke_declined(
    body: RevokeDeclinedRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, int]:
    """Take back declined values, so they can be suggested again."""
    library = _library(session)
    lock_review(session, library.id)
    wanted = set(body.ids)
    rows = session.scalars(
        select(DeclinedValue).where(
            DeclinedValue.library_id == library.id, DeclinedValue.id.in_(wanted)
        )
    ).all()
    if len(rows) != len(wanted):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No such declined value.")
    active = [row for row in rows if row.revoked_at is None]
    for row in active:
        row.revoked_at = utc_now()
        row.revoke_reason = DeclineRevokeReason.OWNER_REVOKED.value
    session.commit()
    return {"revoked": len(active)}


@duplicate_router.post("/duplicates/keeper-batches")
def preview_keepers(
    body: SelectionRequest, session: SessionDep, _owner: OwnerDep
) -> dict[str, Any]:
    library = _library(session)
    batch = KeeperBatch(library_id=library.id, total=0)
    session.add(batch)
    session.flush()
    favour_hash_joins(session)
    waiting = list(
        session.scalars(
            select(DuplicateGroup.group_key).where(
                DuplicateGroup.library_id == library.id, waiting_for_decision(library.id)
            )
        )
    )
    rows = session.execute(
        text("""
      WITH eligible AS (
        SELECT g.group_key,g.member_count,k.recommended_file_id,
               jsonb_object_agg(m.file_id::text,m.revision_id::text) AS members
        FROM duplicate_group g
        JOIN keeper_recommendation k USING (library_id,group_key)
        JOIN duplicate_group_member m ON m.group_id=g.id
        JOIN file f ON f.id=m.file_id
        WHERE g.library_id=:library AND (:relation='' OR g.relation=:relation)
          AND g.relation IN ('bytes','payload','decoded')
          AND k.outcome='recommended' AND k.recommended_file_id IS NOT NULL
          AND g.group_key = ANY(:waiting)
        GROUP BY g.group_key,g.member_count,k.recommended_file_id
        HAVING bool_and(f.current_revision_id IS NOT DISTINCT FROM m.revision_id)
          AND bool_or(m.file_id=k.recommended_file_id)
      )
      INSERT INTO keeper_batch_item (batch_id,position,group_key,keeper_id,members)
      SELECT :batch,row_number() OVER (ORDER BY member_count DESC,group_key)-1,group_key,recommended_file_id,members FROM eligible
      RETURNING position
    """),
        {
            "batch": batch.id,
            "library": library.id,
            "relation": body.relation or "",
            "waiting": waiting,
        },
    )
    batch.total = len(rows.all())
    sample = list(
        session.execute(
            select(KeeperBatchItem, KeeperRecommendation.explanation)
            .join(
                KeeperRecommendation,
                (KeeperRecommendation.library_id == library.id)
                & (KeeperRecommendation.group_key == KeeperBatchItem.group_key),
            )
            .where(KeeperBatchItem.batch_id == batch.id)
            .order_by(KeeperBatchItem.position)
            .limit(50)
        )
    )
    files = session.scalar(
        text(
            "SELECT count(*) FROM keeper_batch_item i, lateral jsonb_object_keys(i.members) WHERE i.batch_id=:batch"
        ),
        {"batch": batch.id},
    )
    matching = session.scalar(
        select(func.count()).select_from(
            group_query(
                library.id,
                relation=body.relation,
                decision_status=None,
                recommendation=None,
                min_members=None,
            ).subquery()
        )
    )
    result = {
        "batch_id": str(batch.id),
        "dry_run": True,
        "groups_requested": matching,
        "groups_to_apply": batch.total,
        "files_affected": files,
        "copies_to_mark_unwanted": int(files or 0) - batch.total,
        "exceptions": [],
        "preview": [
            {
                "group_key": i.group_key,
                "keeper_file_id": str(i.keeper_id),
                "members": len(i.members),
                "reason": explanation.get("summary"),
            }
            for i, explanation in sample
        ],
    }
    session.commit()
    return result


@duplicate_router.post("/duplicates/keeper-batches/{batch_id}")
def confirm_keepers(batch_id: uuid.UUID, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    batch = session.get(KeeperBatch, batch_id, with_for_update=True)
    if not batch or not batch.total:
        raise HTTPException(404, "No eligible suggestions in this preview")
    if not batch.job_id:
        job = enqueue(
            session,
            kind="accept_keepers",
            pool="analysis",
            payload={"batch_id": str(batch.id)},
            idempotency_key=f"keepers:{batch.id}",
        )
        batch.job_id = job.id
    job_id = batch.job_id
    session.commit()
    return {"job_id": str(job_id)}


@duplicate_router.get("/duplicates/keeper-batches/{batch_id}")
def keeper_status(
    batch_id: uuid.UUID,
    session: SessionDep,
    _owner: OwnerDep,
    page: Annotated[int, Query(ge=1)] = 1,
) -> dict[str, Any]:
    batch = session.get(KeeperBatch, batch_id)
    if not batch:
        raise HTTPException(404, "Keeper batch not found")
    job = session.get(Job, batch.job_id) if batch.job_id else None
    skips = session.scalars(
        select(KeeperBatchItem)
        .where(KeeperBatchItem.batch_id == batch.id, KeeperBatchItem.skip_reason.is_not(None))
        .order_by(KeeperBatchItem.position)
        .offset((page - 1) * 50)
        .limit(50)
    )
    return {
        "job_id": str(job.id) if job else None,
        "state": job.state if job else "preview",
        "error": shown_error(session, job.error) if job else None,
        "total": batch.total,
        "saved": batch.saved,
        "processed": batch.processed,
        "skips": [{"group_key": item.group_key, "reason": item.skip_reason} for item in skips],
    }


@duplicate_router.get("/duplicates/recording-rules")
def recording_rules(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    policy = session.get(RecordingPolicy, library.id)
    return policy.rules if policy else RecordingRules().model_dump()


@duplicate_router.post("/duplicates/recording-rules/preview")
def preview_rules(body: RecordingRules, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    return rule_preview(session, _library(session).id, body)


@duplicate_router.post("/duplicates/recording-rules/verify")
def verify_candidates(session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    lock_review(session, library.id)
    job = session.scalar(
        select(Job)
        .where(
            Job.kind == "recording_review",
            Job.payload["library_id"].as_string() == str(library.id),
            Job.state.in_(["running", "queued"]),
        )
        .limit(1)
    )
    if not job:
        job = enqueue(
            session,
            kind="recording_review",
            pool="analysis",
            payload={"library_id": str(library.id), "verify": True},
        )
    job_id = job.id
    session.commit()
    return {"job_id": str(job_id)}


@duplicate_router.put("/duplicates/recording-rules")
def save_rules(body: RecordingRules, session: SessionDep, _owner: OwnerDep) -> dict[str, Any]:
    library = _library(session)
    lock_review(session, library.id)
    session.merge(RecordingPolicy(library_id=library.id, rules=body.model_dump()))
    job = enqueue(
        session,
        kind="recording_review",
        pool="analysis",
        payload={"library_id": str(library.id), "apply": True},
    )
    job_id = job.id
    session.commit()
    return {"job_id": str(job_id)}
