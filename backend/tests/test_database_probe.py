"""Tests for the integration-test skip guard.

The guard must tell "no database here" (skip) from "a database was specified and
is broken" (fail). Getting that wrong in either direction is a real defect: skip
too eagerly and a broken CI database passes as green; skip too rarely and
``make verify`` errors on every machine without a database running.

The end-to-end cases run pytest in a subprocess against one small integration
module, because the behaviour under test is how a fixture's outcome is reported.
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

from tests import database_probe
from tests.database_probe import Availability

BACKEND_DIR = Path(__file__).resolve().parent.parent
#: A small integration module whose every test depends on ``test_database_url``.
TARGET_MODULE = "tests/test_migrate_integration.py"


def _closed_port() -> int:
    """A localhost TCP port with nothing listening on it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _refused_url() -> str:
    return f"postgresql+psycopg://u:secret-pw@127.0.0.1:{_closed_port()}/db"


def _run_target(url: str | None, *, require: bool) -> tuple[dict[str, int], str]:
    """Run the target integration module with the given environment; return outcome counts."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("TRACKLEDGER_")}
    if url is not None:
        env[database_probe.TEST_DATABASE_URL_VAR] = url
    if require:
        env[database_probe.REQUIRE_DATABASE_VAR] = "1"
    completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
        [
            sys.executable,
            "-m",
            "pytest",
            TARGET_MODULE,
            "-q",
            "-p",
            "no:cacheprovider",
            "--no-header",
        ],
        cwd=BACKEND_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    output = completed.stdout + completed.stderr
    assert "secret-pw" not in output, "the password leaked into pytest output"
    summary = [line for line in output.splitlines() if line.strip()][-1]
    counts = {
        m.group(2): int(m.group(1))
        for m in re.finditer(r"(\d+) (passed|skipped|errors?|failed)", summary)
    }
    counts["error"] = counts.pop("errors", counts.get("error", 0))
    return counts, output


class TestProbeClassification:
    def test_refused_connection_is_absent(self) -> None:
        result = database_probe.probe(_refused_url())
        assert result.availability is Availability.ABSENT

    def test_unparseable_url_is_broken_not_absent(self) -> None:
        result = database_probe.probe("this is not a url")
        assert result.availability is Availability.BROKEN

    def test_result_never_contains_the_password(self) -> None:
        result = database_probe.probe(_refused_url())
        assert "secret-pw" not in result.url
        assert "secret-pw" not in result.message

    def test_hung_host_is_bounded_by_the_timeout(self) -> None:
        # 10.255.255.1 is typically unroutable: packets are dropped, not refused.
        # Whether it hangs or fails fast depends on the network, but either way
        # the probe must return promptly and must not call it broken.
        started = time.monotonic()
        result = database_probe.probe("postgresql+psycopg://u:p@10.255.255.1:5432/db", timeout=1)
        assert time.monotonic() - started < 10
        assert result.availability is Availability.ABSENT

    def test_default_timeout_is_short(self) -> None:
        assert 0 < database_probe.PROBE_TIMEOUT_SECONDS <= 5


class TestSkipReasonWording:
    def test_skip_reason_contains_the_strings_ci_greps_for(self) -> None:
        # COUPLING WITH .github/workflows/ci.yml: the CI gate there fails the job
        # if any skipped test's message matches (case-insensitively)
        # "TRACKLEDGER_TEST_DATABASE_URL" or "test database". It is the second line
        # of defence against this guard skipping when the require flag is set.
        # Rewording the message so both are lost would silently blind that gate
        # while CI stays green. If you change these, change ci.yml with them.
        outcome, reason = database_probe.decide(_refused_url(), required=False)
        assert outcome == "skip"
        assert reason is not None
        lowered = reason.lower()
        assert "trackledger_test_database_url" in lowered
        assert "test database" in lowered


class TestDecision:
    def test_absent_skips_when_not_required(self) -> None:
        outcome, reason = database_probe.decide(_refused_url(), required=False)
        assert outcome == "skip"
        assert reason is not None
        assert "make dev-db" in reason

    def test_absent_fails_when_required(self) -> None:
        outcome, reason = database_probe.decide(_refused_url(), required=True)
        assert outcome == "fail"
        assert reason is not None
        assert database_probe.REQUIRE_DATABASE_VAR in reason

    def test_broken_url_fails_even_when_not_required(self) -> None:
        outcome, _ = database_probe.decide("this is not a url", required=False)
        assert outcome == "fail"

    @pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", "on"])
    def test_require_flag_truthy_values(self, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(database_probe.REQUIRE_DATABASE_VAR, value)
        assert database_probe.database_required() is True

    @pytest.mark.parametrize("value", ["", "0", "false", "no"])
    def test_require_flag_falsy_values(self, value: str, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(database_probe.REQUIRE_DATABASE_VAR, value)
        assert database_probe.database_required() is False

    def test_unset_or_empty_variable_uses_the_dev_database_default(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(database_probe.TEST_DATABASE_URL_VAR, raising=False)
        assert database_probe.resolve_url() == database_probe.DEFAULT_TEST_DATABASE_URL
        monkeypatch.setenv(database_probe.TEST_DATABASE_URL_VAR, "")
        assert database_probe.resolve_url() == database_probe.DEFAULT_TEST_DATABASE_URL


class TestGuardEndToEnd:
    """What a developer or CI actually sees, from a separate pytest process."""

    def test_present_but_unreachable_url_skips_rather_than_errors(self) -> None:
        # The original defect: the variable is set (as make always sets it) and
        # nothing is listening. This must skip.
        counts, out = _run_target(_refused_url(), require=False)
        assert counts.get("skipped", 0) > 0, out
        assert counts.get("error", 0) == 0, out
        assert counts.get("failed", 0) == 0, out
        assert "make dev-db" in out

    def test_unreachable_database_fails_when_required(self) -> None:
        # CI declares a database mandatory; a silent skip there would hide a
        # broken service container.
        counts, out = _run_target(_refused_url(), require=True)
        assert counts.get("error", 0) > 0, out
        assert counts.get("skipped", 0) == 0, out

    def test_malformed_url_fails_rather_than_skips(self) -> None:
        counts, out = _run_target("not-a-database-url", require=False)
        assert counts.get("error", 0) > 0, out
        assert counts.get("skipped", 0) == 0, out


@pytest.mark.integration
class TestWrongButPresentDatabase:
    """The regression a naive "cannot connect, so skip" guard would introduce."""

    def test_wrong_password_is_broken_not_absent(self, test_database_url: str) -> None:
        wrong = (
            make_url(test_database_url)
            .set(password="definitely-wrong-pw")
            .render_as_string(hide_password=False)
        )
        result = database_probe.probe(wrong)
        assert result.availability is Availability.BROKEN
        assert "definitely-wrong-pw" not in result.message
        assert "definitely-wrong-pw" not in result.url

    def test_wrong_database_name_is_broken_not_absent(self, test_database_url: str) -> None:
        wrong = (
            make_url(test_database_url)
            .set(database="no_such_database_xyz")
            .render_as_string(hide_password=False)
        )
        assert database_probe.probe(wrong).availability is Availability.BROKEN

    def test_wrong_password_fails_the_suite_rather_than_skipping(
        self, test_database_url: str
    ) -> None:
        wrong = (
            make_url(test_database_url)
            .set(password="definitely-wrong-pw")
            .render_as_string(hide_password=False)
        )
        counts, out = _run_target(wrong, require=False)
        assert counts.get("error", 0) > 0, out
        assert counts.get("skipped", 0) == 0, out
        assert "definitely-wrong-pw" not in out

    def test_correct_url_actually_runs_the_tests(self, test_database_url: str) -> None:
        counts, out = _run_target(test_database_url, require=True)
        assert counts.get("passed", 0) > 0, out
        assert counts.get("skipped", 0) == 0, out
        assert counts.get("error", 0) == 0, out
