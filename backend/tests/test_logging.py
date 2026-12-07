"""Tests for structured logging.

The important assertions here are the ones about *foreign* log records — output
from uvicorn and SQLAlchemy that never passed through this project's logger. That
is the realistic path by which a password reaches a log file: a connection error
carrying the whole DSN, raised by the driver, logged by SQLAlchemy. Testing only
our own log calls would prove the easy half.
"""

from __future__ import annotations

import io
import json
import logging
from typing import TYPE_CHECKING, Any

import pytest

from tests.conftest import AWKWARD_PASSWORD
from trackledger.logging import (
    bind_context,
    clear_context,
    configure_logging,
    get_logger,
    log_context,
)
from trackledger.redaction import PLACEHOLDER, register_secret

if TYPE_CHECKING:
    from collections.abc import Iterator

    from trackledger.config import Settings


@pytest.fixture
def captured() -> Iterator[io.StringIO]:
    """Configure JSON logging into an in-memory stream and tear it down after."""
    stream = io.StringIO()
    configure_logging(level="DEBUG", log_format="json", stream=stream)
    yield stream
    clear_context()
    logging.getLogger().handlers.clear()


def _records(stream: io.StringIO) -> list[dict[str, Any]]:
    """Parse captured output as one JSON object per line."""
    return [json.loads(line) for line in stream.getvalue().splitlines() if line.strip()]


class TestJsonOutput:
    def test_emits_one_json_object_per_event(self, captured: io.StringIO) -> None:
        get_logger(__name__).info("something_happened", count=3)
        records = _records(captured)
        assert len(records) == 1
        assert records[0]["event"] == "something_happened"
        assert records[0]["count"] == 3

    def test_includes_level_logger_and_timestamp(self, captured: io.StringIO) -> None:
        get_logger("trackledger.test").warning("careful")
        record = _records(captured)[0]
        assert record["level"] == "warning"
        assert record["logger"] == "trackledger.test"
        assert "timestamp" in record

    def test_timestamps_are_utc_iso8601(self, captured: io.StringIO) -> None:
        """UTC regardless of container timezone, so deployments are comparable."""
        get_logger(__name__).info("timed")
        timestamp = _records(captured)[0]["timestamp"]
        assert timestamp.endswith("Z"), timestamp

    def test_respects_the_configured_level(self) -> None:
        stream = io.StringIO()
        configure_logging(level="WARNING", log_format="json", stream=stream)
        logger = get_logger(__name__)
        logger.debug("suppressed")
        logger.info("also_suppressed")
        logger.warning("emitted")
        events = [record["event"] for record in _records(stream)]
        assert events == ["emitted"]
        logging.getLogger().handlers.clear()


class TestRedactionInLogs:
    """No credential may reach log output, by any route."""

    def test_redacts_a_registered_secret_in_the_message(self, captured: io.StringIO) -> None:
        register_secret("logged-secret-value")
        get_logger(__name__).error("connection failed for logged-secret-value")
        assert "logged-secret-value" not in captured.getvalue()

    def test_redacts_a_registered_secret_in_a_keyword_value(self, captured: io.StringIO) -> None:
        register_secret("kwarg-secret-value")
        get_logger(__name__).info("attempt", credential="kwarg-secret-value")
        assert "kwarg-secret-value" not in captured.getvalue()

    def test_redacts_inside_nested_structures(self, captured: io.StringIO) -> None:
        register_secret("nested-secret-value")
        get_logger(__name__).info(
            "attempt",
            detail={"connection": {"candidates": ["nested-secret-value"]}},
        )
        assert "nested-secret-value" not in captured.getvalue()

    def test_redacts_a_dsn_that_was_never_registered(self, captured: io.StringIO) -> None:
        get_logger(__name__).error(
            "could not connect",
            url="postgresql+psycopg://trackledger:unregistered@db:5432/trackledger",
        )
        output = captured.getvalue()
        assert "unregistered" not in output
        assert PLACEHOLDER in output

    def test_redacts_output_from_foreign_stdlib_loggers(self, captured: io.StringIO) -> None:
        """The realistic leak path: SQLAlchemy logging a driver error with the DSN.

        This record never touches structlog's API, so it exercises the
        ProcessorFormatter chain rather than the structlog chain.
        """
        register_secret("sqlalchemy-leaked-password")
        logging.getLogger("sqlalchemy.engine").error(
            "connection to server failed: password authentication failed "
            "for postgresql://trackledger:sqlalchemy-leaked-password@db:5432/trackledger"
        )
        output = captured.getvalue()
        assert "sqlalchemy-leaked-password" not in output
        assert output.strip(), "the foreign record should still have been emitted"

    def test_redacts_output_from_uvicorn_loggers(self, captured: io.StringIO) -> None:
        register_secret("uvicorn-leaked-password")
        logging.getLogger("uvicorn.error").warning(
            "startup problem involving uvicorn-leaked-password"
        )
        assert "uvicorn-leaked-password" not in captured.getvalue()

    def test_redacts_secrets_inside_exception_tracebacks(self, captured: io.StringIO) -> None:
        """A password in an exception message must not survive in the traceback."""
        register_secret("exception-secret-value")
        logger = get_logger(__name__)
        try:
            raise RuntimeError("connect failed: postgresql://u:exception-secret-value@db:5432/x")
        except RuntimeError:
            logger.exception("job_failed")
        output = captured.getvalue()
        assert "exception-secret-value" not in output
        assert "job_failed" in output

    def test_redacts_a_settings_password_without_explicit_registration(
        self, captured: io.StringIO, settings: Settings
    ) -> None:
        """Constructing Settings is enough; no call site has to remember."""
        get_logger(__name__).error(
            "database unreachable",
            dsn=settings.sqlalchemy_url.get_secret_value(),
        )
        assert AWKWARD_PASSWORD not in captured.getvalue()


class TestLogContext:
    """Correlation, job and action identifiers bound once and carried along."""

    def test_bound_context_appears_on_every_event(self, captured: io.StringIO) -> None:
        bind_context(correlation_id="corr-123")
        logger = get_logger(__name__)
        logger.info("first")
        logger.info("second")
        assert all(record["correlation_id"] == "corr-123" for record in _records(captured))

    def test_clear_context_removes_it(self, captured: io.StringIO) -> None:
        bind_context(correlation_id="corr-123")
        clear_context()
        get_logger(__name__).info("after_clear")
        assert "correlation_id" not in _records(captured)[0]

    def test_context_manager_binds_within_the_block(self, captured: io.StringIO) -> None:
        with log_context(job_id="job-7"):
            get_logger(__name__).info("inside")
        get_logger(__name__).info("outside")
        records = _records(captured)
        assert records[0]["job_id"] == "job-7"
        assert "job_id" not in records[1]

    def test_context_manager_restores_outer_context(self, captured: io.StringIO) -> None:
        """An inner block must not discard an outer block's context."""
        with log_context(correlation_id="outer"):
            with log_context(correlation_id="inner"):
                get_logger(__name__).info("deep")
            get_logger(__name__).info("shallow")
        records = _records(captured)
        assert records[0]["correlation_id"] == "inner"
        assert records[1]["correlation_id"] == "outer"

    def test_context_is_restored_even_if_the_block_raises(self, captured: io.StringIO) -> None:
        with log_context(correlation_id="outer"):
            with pytest.raises(ValueError, match="boom"), log_context(correlation_id="inner"):
                raise ValueError("boom")
            get_logger(__name__).info("after_failure")
        assert _records(captured)[0]["correlation_id"] == "outer"


class TestConsoleFormat:
    """Development output. Human-readable rather than JSON, equally redacted."""

    def test_emits_non_json_output(self) -> None:
        stream = io.StringIO()
        configure_logging(level="INFO", log_format="console", stream=stream)
        get_logger(__name__).info("readable_event", detail="value")
        output = stream.getvalue()
        assert "readable_event" in output
        with pytest.raises(json.JSONDecodeError):
            json.loads(output.splitlines()[0])
        logging.getLogger().handlers.clear()

    def test_still_redacts(self) -> None:
        stream = io.StringIO()
        configure_logging(level="INFO", log_format="console", stream=stream)
        register_secret("console-secret-value")
        get_logger(__name__).error("failure with console-secret-value")
        assert "console-secret-value" not in stream.getvalue()
        logging.getLogger().handlers.clear()


class TestIdempotentConfiguration:
    def test_reconfiguring_does_not_duplicate_handlers(self) -> None:
        """uvicorn reconfigures logging during startup; events must appear once."""
        stream = io.StringIO()
        configure_logging(level="INFO", log_format="json", stream=stream)
        configure_logging(level="INFO", log_format="json", stream=stream)
        get_logger(__name__).info("once_only")
        assert len(_records(stream)) == 1
        logging.getLogger().handlers.clear()


class TestRedactionDepth:
    """Redaction walks nested structures to a bounded depth.

    The bound exists so that a self-referential structure turns a log call into a
    redacted line rather than a hang or a ``RecursionError`` inside the logging
    path, where an exception would take the request that was only trying to
    report something.
    """

    @staticmethod
    def _nest(leaf: object, depth: int) -> object:
        value = leaf
        for _ in range(depth):
            value = {"inner": [value]}
        return value

    def test_the_walk_stops_at_the_bound_however_deep_the_structure_is(self) -> None:
        """Called directly: the redaction walk's own termination, not the renderer's.

        The JSON renderer has recursion limits of its own and would fail on a
        structure this deep regardless; that is not what the bound is for.
        """
        from trackledger.logging import _redact_value

        register_secret("deep-secret-value")
        deep = self._nest("leaf", 5000)
        # No RecursionError: the walk gave up at the bound and returned the rest as it was.
        assert _redact_value(deep) is not None

    def test_a_self_referential_structure_does_not_hang_the_redaction_walk(self) -> None:
        loop: dict[str, Any] = {}
        loop["me"] = loop
        # The JSON renderer cannot serialise a cycle, and that is its failure to
        # report; what is asserted is that *redaction* terminates on it.
        from trackledger.logging import _redact_value

        assert _redact_value({"loop": loop}) is not None

    def test_secrets_are_redacted_at_every_depth_the_walk_covers(
        self, captured: io.StringIO
    ) -> None:
        from trackledger.logging import _MAX_REDACTION_DEPTH

        register_secret("covered-secret-value")
        # Each level of `_nest` is a dict and a list, so two steps of depth apiece.
        covered = (_MAX_REDACTION_DEPTH - 1) // 2
        get_logger(__name__).info("nested", detail=self._nest("covered-secret-value", covered))
        assert "covered-secret-value" not in captured.getvalue()

    def test_the_bound_is_deep_enough_for_what_the_application_logs(self) -> None:
        """Real payloads are two or three levels: an error with a detail dict holding a list."""
        from trackledger.logging import _MAX_REDACTION_DEPTH

        assert _MAX_REDACTION_DEPTH >= 6
