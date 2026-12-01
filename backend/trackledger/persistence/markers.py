"""Deployment marker: the persistence proof.

``PRD.md`` §8.1 requires release 0.1 to "store a test marker and verify
persistence after container restart and stack removal/recreation with the same
bind paths".

The marker is the installation's identity: one immutable row, written the first
time the application starts against a database. Its ``id`` and ``created_at``
outlive every container, so after a stack is destroyed and recreated against the
same host paths, unchanged values are direct evidence the data survived. If they
change, the volume was lost — the exact failure this exists to surface, and one a
passing health check would otherwise hide, because a brand-new empty database is
perfectly healthy.

That is why the marker is never recreated silently as though nothing happened.
Losing it is information.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from trackledger.logging import get_logger
from trackledger.persistence.models import DeploymentMarker

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

__all__ = ["InstallationIdentity", "ensure_deployment_marker", "read_deployment_marker"]

_logger = get_logger(__name__)

#: The marker table holds exactly one row, identified by this constant.
_SINGLETON = 1


@dataclass(frozen=True, slots=True)
class InstallationIdentity:
    """Identity of this installation, safe to expose on a status endpoint.

    Carries no credentials and no host paths — only an opaque identifier, when
    the installation was first initialised, and which version did it.
    """

    installation_id: UUID
    created_at: datetime
    created_by_version: str
    created_by_build_sha: str | None = None

    @property
    def age_seconds(self) -> float:
        """Seconds since this installation was first initialised."""
        from trackledger.persistence.base import utc_now

        return (utc_now() - self.created_at).total_seconds()


def ensure_deployment_marker(
    session: Session, *, version: str, build_sha: str | None = None
) -> InstallationIdentity:
    """Return the installation identity, creating it if this is a fresh database.

    Safe to call concurrently from several containers starting at once, which is
    the normal case: the API and both workers come up together once the migration
    task finishes. ``ON CONFLICT DO NOTHING`` against the singleton unique
    constraint makes the insert a no-op for whichever callers lose the race, so
    they all observe the same identity rather than one of them failing to start.
    """
    candidate_id = uuid4()
    statement = (
        pg_insert(DeploymentMarker)
        .values(
            id=candidate_id,
            singleton=_SINGLETON,
            created_by_version=version,
            created_by_build_sha=build_sha,
        )
        .on_conflict_do_nothing(index_elements=["singleton"])
    )
    session.execute(statement)
    session.flush()

    marker = read_deployment_marker(session)
    if marker is None:  # pragma: no cover - the insert above guarantees a row
        raise RuntimeError("Deployment marker missing immediately after insert")

    # Whether this caller created the installation, or lost the race and is
    # observing one created a moment ago by another container, is told by which
    # identifier survived.
    if marker.installation_id == candidate_id:
        _logger.info(
            "installation_initialised",
            installation_id=str(marker.installation_id),
            version=version,
        )
    return marker


def read_deployment_marker(session: Session) -> InstallationIdentity | None:
    """Return the installation identity, or ``None`` on a fresh database."""
    row = session.execute(
        select(DeploymentMarker).where(DeploymentMarker.singleton == _SINGLETON)
    ).scalar_one_or_none()
    if row is None:
        return None
    return InstallationIdentity(
        installation_id=row.id,
        created_at=row.created_at,
        created_by_version=row.created_by_version,
        created_by_build_sha=row.created_by_build_sha,
    )
