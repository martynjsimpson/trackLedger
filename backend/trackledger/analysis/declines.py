"""Values the owner declined, and which copies each decline covers (ADR-0091).

The one definition of "same track" and "same value" outside migration 0020.
"""

from __future__ import annotations

import itertools
import unicodedata
from typing import TYPE_CHECKING

from sqlalchemy import select

from trackledger.analysis.grouping import group_key_for
from trackledger.persistence.analysis import (
    DeclinedValue,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    GroupRelation,
)
from trackledger.persistence.catalogue import FileRevision, ParseStatus

if TYPE_CHECKING:
    from collections.abc import Collection
    from uuid import UUID

    from sqlalchemy.orm import Session

__all__ = ["active_declines", "audio_of", "declined_for", "same"]

_CHUNK = 10_000


def same(field: str, value: str) -> str:
    """The form two values are compared in. Capitals still count."""
    if field == "artwork":
        return value
    return unicodedata.normalize("NFC", value.strip())


def audio_of(session: Session, revision_ids: Collection[UUID]) -> dict[UUID, set[str]]:
    """The keys that identify each revision's audio, or its bytes."""
    found: dict[UUID, set[str]] = {}
    for chunk in itertools.batched(revision_ids, _CHUNK, strict=False):
        for revision_id, mechanism, domain, value in session.execute(
            select(
                FileEvidence.revision_id,
                FileEvidence.mechanism,
                FileEvidence.comparison_domain,
                FileEvidence.value,
            ).where(
                FileEvidence.revision_id.in_(chunk),
                FileEvidence.status == EvidenceStatus.OK.value,
                FileEvidence.mechanism.in_(
                    [EvidenceMechanism.PAYLOAD.value, EvidenceMechanism.DECODED.value]
                ),
            )
        ):
            key = group_key_for(GroupRelation(mechanism), domain, str(value))
            found.setdefault(revision_id, set()).add(key)
        # An unreadable revision's hash is a placeholder that every other one shares.
        for revision_id, sha256 in session.execute(
            select(FileRevision.id, FileRevision.sha256).where(
                FileRevision.id.in_(chunk),
                FileRevision.parse_status != ParseStatus.UNREADABLE.value,
            )
        ):
            key = group_key_for(GroupRelation.BYTES, "sha256", sha256)
            found.setdefault(revision_id, set()).add(key)
    return found


def active_declines(session: Session, library_id: UUID) -> list[DeclinedValue]:
    """Newest first."""
    return list(
        session.scalars(
            select(DeclinedValue)
            .where(DeclinedValue.library_id == library_id, DeclinedValue.revoked_at.is_(None))
            .order_by(DeclinedValue.decided_at.desc(), DeclinedValue.id)
        )
    )


def declined_for(
    session: Session, library_id: UUID, revision_ids: Collection[UUID]
) -> dict[UUID, frozenset[tuple[str, str]]]:
    """``(field, same(value))`` declined for each revision that has any.

    A set of copies is covered by the union over its members.
    """
    declines = active_declines(session, library_id)
    if not declines:
        return {}
    by_key: dict[str, set[tuple[str, str]]] = {}
    for row in declines:
        for key in row.audio:
            by_key.setdefault(key, set()).add((row.field, same(row.field, row.value)))
    found = {}
    for revision_id, keys in audio_of(session, revision_ids).items():
        declined = frozenset().union(*(by_key.get(key, ()) for key in keys))
        if declined:
            found[revision_id] = declined
    return found
