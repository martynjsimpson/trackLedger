"""Tests for the command-line entry point.

``config-check`` is the first thing an operator runs when a deployment will not
start, so its contract matters: distinct exit codes, an actionable message on
stderr when configuration is wrong, and no credentials in anything it prints.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

import pytest

from tests.conftest import AWKWARD_PASSWORD
from trackledger import __version__
from trackledger.cli import EXIT_CONFIG_ERROR, EXIT_ERROR, EXIT_OK, build_parser, main
from trackledger.redaction import PLACEHOLDER

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def _reset_logging() -> Iterator[None]:
    """The CLI configures logging; do not leak handlers between tests."""
    yield
    logging.getLogger().handlers.clear()


class TestParser:
    def test_exposes_config_check(self) -> None:
        parser = build_parser()
        args = parser.parse_args(["config-check"])
        assert args.command == "config-check"

    def test_exposes_migrate(self) -> None:
        parser = build_parser()
        assert parser.parse_args(["migrate"]).command == "migrate"
        assert parser.parse_args(["migrate", "--status"]).status is True

    def test_exposes_every_implemented_command(self) -> None:
        parser = build_parser()
        for command in ("config-check", "migrate", "worker", "api"):
            args = parser.parse_args(
                [command, "--pool", "analysis"] if command == "worker" else [command]
            )
            assert args.command == command

    def test_exposes_no_release_0_7_commands(self) -> None:
        """``execution`` is release 0.7 and must never appear by accident.

        ``scan`` belongs to release 0.2. Both are here as scope tripwires: this
        test failing means functionality from a later release has started to
        land.
        """
        parser = build_parser()
        for command in ("execution", "scan", "organise", "quarantine"):
            with pytest.raises(SystemExit):
                parser.parse_args([command])

    def test_reports_the_version(self, capsys: pytest.CaptureFixture[str]) -> None:
        with pytest.raises(SystemExit) as exc_info:
            main(["--version"])
        assert exc_info.value.code == EXIT_OK
        assert __version__ in capsys.readouterr().out


class TestNoCommand:
    def test_prints_help_and_fails(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main([]) == EXIT_ERROR
        assert "config-check" in capsys.readouterr().err


class TestConfigCheck:
    def test_succeeds_with_valid_configuration(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("DB_PASSWORD", AWKWARD_PASSWORD)
        assert main(["config-check"]) == EXIT_OK
        summary = json.loads(_summary_json(capsys.readouterr().out))
        assert summary["version"] == __version__

    def test_prints_no_credentials(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("DB_PASSWORD", AWKWARD_PASSWORD)
        main(["config-check"])
        captured = capsys.readouterr()
        assert AWKWARD_PASSWORD not in captured.out
        assert AWKWARD_PASSWORD not in captured.err
        assert PLACEHOLDER in captured.out

    def test_shows_useful_connection_detail(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """Redacted, but still diagnostic: host, port and database remain."""
        monkeypatch.setenv("DB_PASSWORD", "secret-password-value")
        monkeypatch.setenv("DB_HOST", "postgres.internal")
        monkeypatch.setenv("DB_PORT", "15432")
        main(["config-check"])
        summary = json.loads(_summary_json(capsys.readouterr().out))
        assert "postgres.internal:15432" in summary["database"]["url"]
        assert "secret-password-value" not in summary["database"]["url"]

    def test_fails_with_config_error_exit_code(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Exit 2 is distinguishable from a crash, from the status alone."""
        assert main(["config-check"]) == EXIT_CONFIG_ERROR
        assert EXIT_CONFIG_ERROR != EXIT_ERROR

    def test_error_message_is_actionable(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["config-check"])
        stderr = capsys.readouterr().err
        assert "DB_PASSWORD" in stderr
        assert ".env.example" in stderr

    def test_error_goes_to_stderr_not_stdout(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["config-check"])
        captured = capsys.readouterr()
        assert "invalid" in captured.err.lower()
        assert captured.out == ""

    def test_reports_the_override_source(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://u:p@external:5432/db")
        assert main(["config-check"]) == EXIT_OK
        summary = json.loads(_summary_json(capsys.readouterr().out))
        assert summary["database"]["source"] == "DATABASE_URL override"


def _summary_json(stdout: str) -> str:
    """Extract the JSON summary, ignoring any log lines that follow it."""
    decoder = json.JSONDecoder()
    _, end = decoder.raw_decode(stdout.lstrip())
    return stdout.lstrip()[:end]
