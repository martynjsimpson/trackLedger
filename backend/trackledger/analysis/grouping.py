"""Building equality groups, without ever enumerating a pair.

Three relations are transitive within one comparison domain — identical bytes,
identical encoded payload, identical decoded samples — so each produces groups
rather than pairs. That distinction is the whole reason this module exists
separately from :mod:`trackledger.analysis.engine`'s pair handling.

**Why grouping instead of pairing matters so much here.** The owner's library
contains groups of identical files, and some of them are large: a track that
ended up in twelve playlist folders, an album imported four times. A group of
500 identical files is 124,750 pairs. Materialising those would be slower to
produce, enormous to store, and impossible to review — and it would present
124,750 "duplicates" where there are 499 removable copies.
`TECHNICAL_ARCHITECTURE.md` §7 rules it out: "Avoid quadratic materialisation of
exact groups". So a group of 500 is 501 rows, and the review shows one question.

**Why the group key is derived rather than generated.** A ``uuid4()`` primary
key would change every time groups were rebuilt, and every keeper decision
attached to the old one would be orphaned — silently, because nothing would
error. The key is instead derived from the relation, its version, the comparison
domain and the shared hash, so the same five identical files compute the same
key on every run for ever, and a decision made today is still attached to the
same question next month.

**Why the comparison domain is in the key.** Two payload hashes are comparable
only when the algorithm, its version and the codec all match; two decoded hashes
only at the same sample format, rate and channel count. Putting the domain in
the key makes an incomparable pair *unable* to share a group, rather than
relying on a check somewhere that somebody has to remember to write.

The grouping itself is one ``GROUP BY`` per relation. No file is read: byte
equality comes from the SHA-256 the scan already recorded, and the other two
from evidence rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    GroupRelation,
)
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    ParseStatus,
)

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = ["BYTES_RELATION_VERSION", "group_key_for", "rebuild_groups"]

_logger = get_logger(__name__)

#: Version of the byte-equality relation. SHA-256 of the whole file is what it
#: has always been, so this has no reason to move — but the key carries it, so
#: that if it ever did, old groups and their decisions would be distinguishable
#: from new ones rather than silently conflated.
BYTES_RELATION_VERSION = "v1"

#: Comparison domain for byte equality. Named rather than empty so every group
#: key has the same four-part shape.
_BYTES_DOMAIN = "sha256"


def group_key_for(relation: GroupRelation, domain: str, value: str) -> str:
    """The stable identity of one equality group.

    ``<relation>:<comparison domain>:<shared value>``. The domain already
    carries the algorithm and its version for payload and decoded evidence, so
    the key is complete without repeating them.
    """
    return f"{relation.value}:{domain}:{value}"


@dataclass(frozen=True, slots=True)
class _DesiredGroup:
    """A group as this run computes it, before it is reconciled with the database."""

    group_key: str
    relation: GroupRelation
    relation_version: str
    comparison_domain: str
    shared_value: str
    members: tuple[tuple[UUID, UUID], ...]
    total_bytes: int


def _version_from_domain(domain: str) -> str:
    """The algorithm version embedded in a comparison domain.

    Domains are built as ``algorithm:version:...`` by every mechanism, so the
    second part is the version. Falls back to the whole domain rather than
    raising: a version column that reads oddly is recoverable, and refusing to
    group a file because its domain string surprised us is not.
    """
    parts = domain.split(":")
    return parts[1] if len(parts) > 1 else domain


def _byte_groups(session: Session, library_id: UUID) -> list[_DesiredGroup]:
    """Groups of byte-identical files, from the catalogue's own hashes.

    No file is read. This is the one relation that costs nothing and works on
    the owner's existing catalogue the moment 0.3 is deployed, before any
    analysis has run at all.

    ``parse_status = 'unreadable'`` is excluded, and the reason is specific: the
    scanner records a placeholder hash of sixty-four zeros for a file it could
    not open, because a revision needs *a* hash. Including those would put every
    unreadable file in the library into one enormous "identical" group — which
    is exactly the kind of confident nonsense a duplicate finder must not
    produce.
    """
    rows = session.execute(
        select(
            FileRevision.sha256,
            func.array_agg(File.id),
            func.array_agg(FileRevision.id),
            func.sum(FileRevision.size_bytes),
        )
        .join(File, File.current_revision_id == FileRevision.id)
        .where(
            File.library_id == library_id,
            File.state == FileState.PRESENT.value,
            File.kind == FileKind.AUDIO_SUPPORTED.value,
            FileRevision.parse_status != ParseStatus.UNREADABLE.value,
        )
        .group_by(FileRevision.sha256)
        .having(func.count() > 1)
    ).all()

    return [
        _DesiredGroup(
            group_key=group_key_for(GroupRelation.BYTES, _BYTES_DOMAIN, sha256),
            relation=GroupRelation.BYTES,
            relation_version=BYTES_RELATION_VERSION,
            comparison_domain=_BYTES_DOMAIN,
            shared_value=sha256,
            members=tuple(zip(file_ids, revision_ids, strict=True)),
            total_bytes=int(total or 0),
        )
        for sha256, file_ids, revision_ids, total in rows
    ]


def _evidence_groups(
    session: Session,
    library_id: UUID,
    mechanism: EvidenceMechanism,
    relation: GroupRelation,
) -> list[_DesiredGroup]:
    """Groups sharing one evidence value within one comparison domain.

    Grouped on ``(comparison_domain, value)`` together, never on the value
    alone. Two payload hashes that happen to collide across codecs, or two
    decoded hashes taken at different sample rates, are not evidence of
    anything — and grouping on the value alone is precisely how they would be
    presented as though they were.
    """
    rows = session.execute(
        select(
            FileEvidence.comparison_domain,
            FileEvidence.value,
            func.array_agg(FileEvidence.file_id),
            func.array_agg(FileEvidence.revision_id),
            func.sum(FileRevision.size_bytes),
        )
        .join(FileRevision, FileRevision.id == FileEvidence.revision_id)
        .join(File, File.id == FileEvidence.file_id)
        .where(
            FileEvidence.library_id == library_id,
            FileEvidence.mechanism == mechanism.value,
            FileEvidence.status == EvidenceStatus.OK.value,
            # Only files still present and still current take part. Evidence
            # about a revision that is no longer the file's current one is
            # history, not a live duplicate.
            File.state == FileState.PRESENT.value,
            File.current_revision_id == FileEvidence.revision_id,
        )
        .group_by(FileEvidence.comparison_domain, FileEvidence.value)
        .having(func.count() > 1)
    ).all()

    return [
        _DesiredGroup(
            group_key=group_key_for(relation, domain, value),
            relation=relation,
            relation_version=_version_from_domain(domain),
            comparison_domain=domain,
            shared_value=value,
            members=tuple(zip(file_ids, revision_ids, strict=True)),
            total_bytes=int(total or 0),
        )
        for domain, value, file_ids, revision_ids, total in rows
        # `value` is NOT NULL whenever the status is `ok`, enforced by the
        # `value_present_only_when_ok` CHECK. Narrowed here rather than cast,
        # because a NULL reaching this point would mean the constraint is gone
        # and silently grouping on it would be the worst possible response.
        if value is not None
    ]


def rebuild_groups(session: Session, library_id: UUID, analysis_run_id: UUID) -> dict[str, int]:
    """Rebuild every equality group for ``library_id``.

    Reconciled rather than truncated and rewritten: a group whose membership is
    unchanged keeps its row, its ``first_seen_at`` and its id, so "this group
    has been here since March" stays true. A group that no longer has two
    members is removed — and the decisions that referred to it are *not*,
    because they are keyed on the group key rather than on the row, and a group
    that splits and later reforms finds its decisions waiting.

    Returns the number of groups per relation, for the run's counters.
    """
    desired: list[_DesiredGroup] = []
    desired.extend(_byte_groups(session, library_id))
    desired.extend(
        _evidence_groups(session, library_id, EvidenceMechanism.PAYLOAD, GroupRelation.PAYLOAD)
    )
    desired.extend(
        _evidence_groups(session, library_id, EvidenceMechanism.DECODED, GroupRelation.DECODED)
    )

    wanted_keys = {group.group_key for group in desired}

    # Remove groups this run did not produce. Their members cascade.
    # With no wanted keys at all — a library with no duplicates — every group
    # goes, which is the correct answer and needs no special case beyond not
    # handing `notin_` an empty set.
    removal = delete(DuplicateGroup).where(DuplicateGroup.library_id == library_id)
    if wanted_keys:
        removal = removal.where(DuplicateGroup.group_key.notin_(wanted_keys))
    removed = session.execute(removal)
    removed_count = int(getattr(removed, "rowcount", 0) or 0)

    counts: dict[str, int] = {relation.value: 0 for relation in GroupRelation}
    for group in desired:
        statement = (
            pg_insert(DuplicateGroup)
            .values(
                library_id=library_id,
                group_key=group.group_key,
                relation=group.relation.value,
                relation_version=group.relation_version,
                comparison_domain=group.comparison_domain,
                shared_value=group.shared_value,
                member_count=len(group.members),
                total_bytes=group.total_bytes,
                analysis_run_id=analysis_run_id,
            )
            .on_conflict_do_update(
                index_elements=["library_id", "group_key"],
                set_={
                    "member_count": len(group.members),
                    "total_bytes": group.total_bytes,
                    "relation_version": group.relation_version,
                    "analysis_run_id": analysis_run_id,
                    "updated_at": func.now(),
                },
            )
            .returning(DuplicateGroup.id)
        )
        group_id = session.execute(statement).scalar_one()

        # Membership is replaced wholesale. A group whose members changed is a
        # different set of files answering the same question, and merging the
        # two lists would leave a file that moved away still listed in it.
        session.execute(
            delete(DuplicateGroupMember).where(DuplicateGroupMember.group_id == group_id)
        )
        session.bulk_insert_mappings(
            DuplicateGroupMember,
            [
                {"group_id": group_id, "file_id": file_id, "revision_id": revision_id}
                for file_id, revision_id in group.members
            ],
        )
        counts[group.relation.value] += 1

    _logger.info(
        "duplicate_groups_rebuilt",
        library_id=str(library_id),
        removed=removed_count,
        **{f"{relation}_groups": count for relation, count in counts.items()},
    )
    return counts


def member_payload(group: DuplicateGroup) -> list[dict[str, Any]]:  # pragma: no cover - helper
    """Members of ``group`` as plain dictionaries. For tests and diagnostics."""
    return [
        {"file_id": str(member.file_id), "revision_id": str(member.revision_id)}
        for member in group.members
    ]
