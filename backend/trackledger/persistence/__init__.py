"""Persistence: models, engine, sessions, schema introspection.

Synchronous SQLAlchemy 2 throughout; see
``docs/adr/0006-synchronous-database-access.md``.
"""

from trackledger.persistence.base import Base, utc_now
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)
from trackledger.persistence.engine import (
    dispose_engine,
    get_engine,
    get_sessionmaker,
    ping,
    server_version,
    session_scope,
)
from trackledger.persistence.library import ensure_library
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
    "Asset",
    "Base",
    "DeploymentMarker",
    "File",
    "FileArtwork",
    "FileRevision",
    "FileState",
    "FileTags",
    "Job",
    "JobEvent",
    "JobEventKind",
    "JobKind",
    "JobState",
    "Library",
    "ParseStatus",
    "ScanMode",
    "ScanRun",
    "ScanStatus",
    "WorkerHeartbeat",
    "dispose_engine",
    "ensure_library",
    "get_engine",
    "get_sessionmaker",
    "ping",
    "server_version",
    "session_scope",
    "utc_now",
]
