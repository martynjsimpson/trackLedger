"""Command-line entry point.

The same image runs the API, the workers and the migration task, distinguished
only by their command (``TECHNICAL_ARCHITECTURE.md`` §3.1). This module is that
dispatcher.

Subcommands are added as the work they drive is implemented, so there are no
stubs here that exit with "not implemented":

- ``config-check`` — available (work item W2)
- ``migrate`` — available (work item W3)
- ``worker`` — available (work item W4)
- ``api`` — available (work item W5)
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from trackledger.__about__ import __version__
from trackledger.config import ConfigurationError, load_settings, settings_as_json
from trackledger.logging import configure_logging, get_logger
from trackledger.persistence.models import WORKER_POOLS

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["build_parser", "main"]

#: Exit codes. Distinct so that a container restart loop can be diagnosed from
#: the exit status alone, without reading the logs first.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFIG_ERROR = 2
#: Database unreachable within the wait timeout.
EXIT_DATABASE_UNAVAILABLE = 3
#: Database is at a revision this build does not know about; refused.
EXIT_SCHEMA_AHEAD = 4
#: Migrations ran but did not reach the expected head.
EXIT_MIGRATION_INCOMPLETE = 5
#: Schema is not current (reported by `migrate --status`).
EXIT_SCHEMA_NOT_CURRENT = 6

_DESCRIPTION = """\
TrackLedger backend.

Release 0.1 is a deployment proof: it performs no music processing of any kind.
"""


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Separated from :func:`main` so tests can inspect the interface without
    executing anything.
    """
    parser = argparse.ArgumentParser(
        prog="trackledger",
        description=_DESCRIPTION,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"trackledger {__version__}",
    )

    subcommands = parser.add_subparsers(dest="command", metavar="COMMAND")

    check = subcommands.add_parser(
        "config-check",
        help="Validate configuration and print a redacted summary",
        description=(
            "Validate the environment-based configuration without connecting to "
            "anything, then print the effective settings with credentials "
            "redacted. Intended as the first diagnostic step when a deployment "
            "will not start. Exits 2 if configuration is invalid."
        ),
    )
    check.set_defaults(handler=_handle_config_check)

    migrate = subcommands.add_parser(
        "migrate",
        help="Apply database migrations",
        description=(
            "Bring the database schema to the revision this build expects, then "
            "ensure the installation marker exists. Idempotent: running it "
            "against an already current database applies nothing and succeeds. "
            "Waits for the database to accept connections before starting, so a "
            "cold stack start is not mistaken for a failure. Exit codes: 0 "
            "success, 2 invalid configuration, 3 database unreachable, 4 "
            "database newer than this build (refused), 5 migrations did not "
            "reach the expected revision."
        ),
    )
    migrate.add_argument(
        "--status",
        action="store_true",
        help="Report migration state without applying anything (exit 6 if not current)",
    )
    migrate.add_argument(
        "--wait-seconds",
        type=float,
        default=60.0,
        metavar="SECONDS",
        help="How long to wait for the database before giving up (default: 60)",
    )
    migrate.set_defaults(handler=_handle_migrate)

    worker = subcommands.add_parser(
        "worker",
        help="Run a background worker",
        description=(
            "Run a worker for one job pool. Waits for the database and for the "
            "schema to reach the revision this build expects before claiming "
            "work, so container start order does not matter. Shuts down "
            "co-operatively on SIGTERM: it finishes the item it is on, then "
            "exits. Release 0.1 implements one job kind, a synthetic no-op that "
            "touches no files."
        ),
    )
    worker.add_argument(
        "--pool",
        required=True,
        choices=list(WORKER_POOLS),
        help="Which job pool this worker serves",
    )
    worker.set_defaults(handler=_handle_worker)

    api = subcommands.add_parser(
        "api",
        help="Run the HTTP API server",
        description=(
            "Run the FastAPI application with uvicorn. The production stack "
            "publishes no API port: the web container proxies /api over the "
            "private Compose network. Release 0.1 has no authentication, so "
            "deploy it on a trusted private network or behind an "
            "authenticating reverse proxy."
        ),
    )
    api.add_argument("--host", default=None, help="Bind address (default: TRACKLEDGER_API_HOST)")
    api.add_argument(
        "--port", type=int, default=None, help="Bind port (default: TRACKLEDGER_API_PORT)"
    )
    api.add_argument(
        "--reload", action="store_true", help="Reload on code changes (development only)"
    )
    api.set_defaults(handler=_handle_api)

    return parser


def _handle_config_check(_args: argparse.Namespace) -> int:
    """Validate configuration and print a redacted summary."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        # Written to stderr unformatted rather than logged: logging is itself
        # configured from these settings, and the reader is an operator looking
        # at container output, not a log aggregator.
        sys.stderr.write(f"{exc}\n")
        return EXIT_CONFIG_ERROR

    configure_logging(level=settings.log_level, log_format=settings.log_format)
    sys.stdout.write(f"{settings_as_json(settings)}\n")

    logger = get_logger(__name__)
    logger.info(
        "configuration_valid",
        version=settings.version,
        log_format=settings.log_format,
        database_url=settings.safe_database_url,
        database_url_source=(
            "DATABASE_URL override" if settings.database_url_is_override else "DB_* variables"
        ),
    )
    return EXIT_OK


def _handle_migrate(args: argparse.Namespace) -> int:
    """Apply migrations, or report migration state."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_CONFIG_ERROR

    configure_logging(level=settings.log_level, log_format=settings.log_format)

    # Imported here rather than at module scope so that `config-check` and
    # `--help` do not require the database stack to be importable. A broken
    # persistence import must not stop an operator from inspecting configuration.
    from trackledger.migrate import apply_migrations, report_status

    if args.status:
        return report_status(settings)
    return apply_migrations(settings, wait_seconds=args.wait_seconds)


def _handle_worker(args: argparse.Namespace) -> int:
    """Run a worker for the requested pool."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_CONFIG_ERROR

    configure_logging(level=settings.log_level, log_format=settings.log_format)

    from trackledger.jobs.worker import run_worker

    return run_worker(settings, args.pool)


def _handle_api(args: argparse.Namespace) -> int:
    """Run the HTTP API server."""
    try:
        settings = load_settings()
    except ConfigurationError as exc:
        sys.stderr.write(f"{exc}\n")
        return EXIT_CONFIG_ERROR

    configure_logging(level=settings.log_level, log_format=settings.log_format)

    import uvicorn

    from trackledger.api.app import create_app

    host = args.host or settings.api_host
    port = args.port or settings.api_port

    if args.reload:
        # The reloader needs an import string rather than an instance.
        uvicorn.run(
            "trackledger.api.factory:app",
            host=host,
            port=port,
            reload=True,
            log_config=None,
        )
        return EXIT_OK

    # log_config=None so uvicorn does not replace the structured logging
    # configured above; its records are routed through structlog instead.
    uvicorn.run(create_app(settings), host=host, port=port, log_config=None, access_log=True)
    return EXIT_OK


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return a process exit code.

    Returns rather than exits, so that tests can assert on the code without
    catching :class:`SystemExit`. The console script wraps this in
    :func:`sys.exit`.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help(sys.stderr)
        return EXIT_ERROR

    result: int = handler(args)
    return result


if __name__ == "__main__":
    sys.exit(main())
