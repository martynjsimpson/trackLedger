"""HTTP API.

Release 0.1 exposes health, readiness, a genuine system-status report and a
synthetic background job. No endpoint mutates the filesystem, and none reads the
music library's contents.
"""

from trackledger.api.app import API_PREFIX, create_app
from trackledger.api.status import CheckState, SystemStatus, assemble_status

__all__ = ["API_PREFIX", "CheckState", "SystemStatus", "assemble_status", "create_app"]
