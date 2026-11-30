"""Command-line entry point.

The same image runs the API, the workers and the migration task, distinguished
only by their command (``TECHNICAL_ARCHITECTURE.md`` §3.1). This module is that
dispatcher.

Subcommands are added as the work they drive is implemented, so there are no
stubs here that exit with "not implemented":

- ``config-check`` — available now (work item W2)
- ``migrate`` — work item W3
- ``worker`` — work item W4
- ``api`` — work item W5
"""

from __future__ import annotations

import argparse
import sys
from typing import TYPE_CHECKING

from trackledger.__about__ import __version__
from trackledger.config import ConfigurationError, load_settings, settings_as_json
from trackledger.logging import configure_logging, get_logger

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["build_parser", "main"]

#: Exit codes. Distinct so that a container restart loop can be diagnosed from
#: the exit status alone, without reading the logs first.
EXIT_OK = 0
EXIT_ERROR = 1
EXIT_CONFIG_ERROR = 2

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
