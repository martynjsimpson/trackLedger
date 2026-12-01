"""Persistence: models, engine, sessions, schema introspection.

Synchronous SQLAlchemy 2 throughout; see
``docs/adr/0006-synchronous-database-access.md``.
"""

from trackledger.persistence.base import Base, utc_now
from trackledger.persistence.engine import (
    dispose_engine,
    get_engine,
    get_sessionmaker,
    ping,
    server_version,
    session_scope,
)
from trackledger.persistence.models import (
    DeploymentMarker,
    Job,
    JobEvent,
    JobEventKind,
    JobKind,
    JobState,
    WorkerHeartbeat,
)

__all__ = [
    "Base",
    "DeploymentMarker",
    "Job",
    "JobEvent",
    "JobEventKind",
    "JobKind",
    "JobState",
    "WorkerHeartbeat",
    "dispose_engine",
    "get_engine",
    "get_sessionmaker",
    "ping",
    "server_version",
    "session_scope",
    "utc_now",
]
