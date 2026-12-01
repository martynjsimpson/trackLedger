"""Structured logging.

``TECHNICAL_ARCHITECTURE.md`` §11 requires structured logs carrying correlation,
job and action identifiers, with sanitised paths and errors and no secrets.

Three properties matter here and are worth stating, because each is easy to lose:

1. **Everything goes through one pipeline.** The stdlib root logger is routed
   into structlog, so uvicorn's and SQLAlchemy's output is rendered and
   *redacted* identically to the application's own. A DSN embedded in a driver
   error is the most likely way a password ever reaches a log, and it arrives
   through stdlib, not through a call to this module.
2. **Redaction runs last.** It is the final processor before rendering, after
   tracebacks have been expanded, so it scrubs exception text too.
3. **Timestamps are UTC.** Stored and emitted in UTC regardless of container
   timezone, so logs from different deployments are comparable.
"""

from __future__ import annotations

import logging
import sys
from typing import TYPE_CHECKING, Any

import structlog

from trackledger.redaction import redact

if TYPE_CHECKING:
    from types import TracebackType

    from structlog.typing import EventDict, Processor, WrappedLogger

__all__ = [
    "bind_context",
    "clear_context",
    "configure_logging",
    "get_logger",
    "log_context",
]

#: Maximum nesting depth walked when redacting a log event. Guards against a
#: self-referential structure turning a log call into a hang.
_MAX_REDACTION_DEPTH = 8

#: Loggers whose default verbosity is unhelpful. SQLAlchemy's engine logger emits
#: every statement at INFO, which would bury real output and risks echoing
#: connection details.
_NOISY_LOGGERS: dict[str, int] = {
    "sqlalchemy.engine": logging.WARNING,
    "sqlalchemy.pool": logging.WARNING,
    "sqlalchemy.dialects": logging.WARNING,
    "sqlalchemy.orm": logging.WARNING,
    # Alembic narrates "Context impl PostgresqlImpl." and "Will assume
    # transactional DDL." on every context it creates, several times per run.
    # trackledger.migrate emits migration_starting and migration_complete with
    # the revisions, which is the information an operator actually needs.
    "alembic.runtime.migration": logging.WARNING,
    "alembic.runtime.plugins": logging.WARNING,
    "alembic.autogenerate": logging.WARNING,
    "alembic.ddl": logging.WARNING,
}


def _redact_value(value: Any, depth: int = 0) -> Any:
    """Recursively redact every string within a log event's value."""
    if depth > _MAX_REDACTION_DEPTH:
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {key: _redact_value(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_value(item, depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact_value(item, depth + 1) for item in value)
    return value


def _redact_processor(
    _logger: WrappedLogger, _method_name: str, event_dict: EventDict
) -> EventDict:
    """Structlog processor applying secret redaction to the whole event.

    Deliberately the last processor before rendering: by this point exception
    information has been expanded into the event, so tracebacks are covered.
    """
    result: EventDict = _redact_value(event_dict)
    return result


def configure_logging(
    level: str = "INFO",
    log_format: str = "json",
    *,
    stream: Any = None,
) -> None:
    """Configure structlog and route stdlib logging through it.

    Idempotent: safe to call again, which matters because uvicorn reconfigures
    logging as it starts up.

    Args:
        level: Minimum level to emit, such as ``"INFO"``.
        log_format: ``"json"`` for production, ``"console"`` for development.
        stream: Output stream; defaults to ``sys.stdout``. Logs go to stdout so
            that container runtimes collect them without stderr interleaving.
    """
    numeric_level = logging.getLevelNamesMapping().get(level.upper(), logging.INFO)
    use_json = log_format.lower() != "console"

    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
    ]

    renderer: Processor
    if use_json:
        # dict_tracebacks renders exceptions as structured data rather than a
        # single embedded string, which keeps JSON logs machine-readable.
        shared.append(structlog.processors.dict_tracebacks)
        renderer = structlog.processors.JSONRenderer(sort_keys=True)
    else:
        shared.append(structlog.processors.format_exc_info)
        renderer = structlog.dev.ConsoleRenderer(colors=stream is None and sys.stdout.isatty())

    structlog.configure(
        processors=[
            *shared,
            _redact_processor,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    formatter = structlog.stdlib.ProcessorFormatter(
        # Applied to records from stdlib loggers that never went through
        # structlog, so uvicorn and SQLAlchemy output is shaped the same way.
        foreign_pre_chain=shared,
        processors=[
            _redact_processor,
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            renderer,
        ],
    )

    handler = logging.StreamHandler(stream if stream is not None else sys.stdout)
    handler.setFormatter(formatter)

    root = logging.getLogger()
    for existing in root.handlers[:]:
        root.removeHandler(existing)
    root.addHandler(handler)
    root.setLevel(numeric_level)

    # uvicorn installs its own handlers; clear them so records propagate to the
    # root handler above and are rendered and redacted once, not twice.
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "fastapi"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True

    for name, logger_level in _NOISY_LOGGERS.items():
        logging.getLogger(name).setLevel(logger_level)


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a bound structlog logger.

    Callers normally pass ``__name__``.
    """
    logger: structlog.stdlib.BoundLogger = structlog.stdlib.get_logger(name)
    return logger


def bind_context(**values: Any) -> None:
    """Bind values onto every subsequent log event in this context.

    Used for correlation, job and action identifiers, which should appear on
    every line emitted while handling a request or job without each call site
    having to pass them.
    """
    structlog.contextvars.bind_contextvars(**values)


def clear_context() -> None:
    """Clear all bound context values."""
    structlog.contextvars.clear_contextvars()


class log_context:  # noqa: N801 — used as a context manager, reads as a verb phrase
    """Bind log context for the duration of a block, then restore what was there.

    >>> with log_context(correlation_id="abc123"):
    ...     get_logger(__name__).info("handling request")

    Restores the previous values on exit rather than clearing them, so nesting
    works and an inner block cannot discard an outer block's context.
    """

    def __init__(self, **values: Any) -> None:
        self._values = values
        self._tokens: Any = None

    def __enter__(self) -> None:
        self._tokens = structlog.contextvars.bind_contextvars(**self._values)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._tokens is not None:
            structlog.contextvars.reset_contextvars(**self._tokens)
        self._tokens = None
