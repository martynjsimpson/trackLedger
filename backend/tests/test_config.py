"""Tests for runtime configuration.

Covers the credential contract agreed in
``docs/adr/0003-database-credential-contract.md``, whose Verification section
names the behaviour that must be proven here, plus the fail-fast validation that
keeps a misconfigured container from restarting forever with a misleading error.
"""

from __future__ import annotations

import json
import traceback
from typing import TYPE_CHECKING
from urllib.parse import unquote, urlsplit

import pytest

from tests.conftest import AWKWARD_PASSWORD
from trackledger.config import ConfigurationError, Settings, get_settings, load_settings
from trackledger.redaction import PLACEHOLDER, redact

if TYPE_CHECKING:
    from collections.abc import Callable

type SettingsFactory = Callable[..., Settings]


class TestDsnAssembly:
    """Discrete DB_* variables are canonical; this module assembles the DSN."""

    def test_assembles_from_discrete_variables(self, make_settings: SettingsFactory) -> None:
        settings = make_settings(
            DB_HOST="db",
            DB_PORT="5432",
            DB_NAME="trackledger",
            DB_USER="trackledger",
            DB_PASSWORD="simple",
        )
        assert settings.sqlalchemy_url.get_secret_value() == (
            "postgresql+psycopg://trackledger:simple@db:5432/trackledger"
        )

    def test_percent_encodes_an_awkward_password(self, make_settings: SettingsFactory) -> None:
        """The reason this ADR exists.

        A generated password contains the characters that break a hand-written
        URL. The assembled DSN must round-trip back to the original password, or
        the operator gets an authentication failure that points at the host.
        """
        settings = make_settings(DB_PASSWORD=AWKWARD_PASSWORD)
        url = settings.sqlalchemy_url.get_secret_value()

        parsed = urlsplit(url)
        assert parsed.password is not None
        assert unquote(parsed.password) == AWKWARD_PASSWORD
        # The structural parts must still be recoverable, which is exactly what
        # an unencoded "p@ss/w:rd" would have destroyed.
        assert parsed.hostname == "db"
        assert parsed.port == 5432
        assert parsed.path == "/trackledger"

    @pytest.mark.parametrize(
        "password",
        ["p@ssword", "pa/ss", "pa:ss", "pa?ss", "pa#ss", "pa%ss", "p ass", "100%@/:#?"],
    )
    def test_round_trips_every_awkward_character(
        self, make_settings: SettingsFactory, password: str
    ) -> None:
        settings = make_settings(DB_PASSWORD=password)
        parsed = urlsplit(settings.sqlalchemy_url.get_secret_value())
        assert parsed.password is not None
        assert unquote(parsed.password) == password
        assert parsed.hostname == "db"

    def test_encodes_username_and_database_name(self, make_settings: SettingsFactory) -> None:
        settings = make_settings(DB_USER="user@domain", DB_NAME="my db")
        parsed = urlsplit(settings.sqlalchemy_url.get_secret_value())
        assert parsed.username is not None
        assert unquote(parsed.username) == "user@domain"
        assert unquote(parsed.path) == "/my db"

    def test_honours_non_default_host_and_port(self, make_settings: SettingsFactory) -> None:
        settings = make_settings(DB_HOST="postgres.internal", DB_PORT="15432")
        parsed = urlsplit(settings.sqlalchemy_url.get_secret_value())
        assert parsed.hostname == "postgres.internal"
        assert parsed.port == 15432


class TestDatabaseUrlOverride:
    """DATABASE_URL remains supported, and wins when set."""

    def test_takes_precedence_over_discrete_variables(self, make_settings: SettingsFactory) -> None:
        override = "postgresql+psycopg://other:other-pass@elsewhere:5433/otherdb"
        settings = make_settings(DATABASE_URL=override, DB_PASSWORD="ignored-password")
        assert settings.sqlalchemy_url.get_secret_value() == override
        assert settings.database_url_is_override is True

    def test_is_accepted_without_a_discrete_password(self, make_settings: SettingsFactory) -> None:
        """An external database needs no DB_PASSWORD at all."""
        settings = load_settings(
            _env_file=None,
            DATABASE_URL="postgresql+psycopg://u:p@external:5432/db",
        )
        assert settings.database_url_is_override is True

    def test_discrete_variables_are_reported_as_the_source_by_default(
        self, settings: Settings
    ) -> None:
        assert settings.database_url_is_override is False


class TestMissingCredentials:
    """Fail fast, naming the variable the operator would actually edit."""

    def test_raises_when_no_credentials_are_configured(self) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            load_settings(_env_file=None)
        message = str(exc_info.value)
        assert "DB_PASSWORD" in message
        assert "DATABASE_URL" in message
        assert ".env.example" in message

    def test_error_names_environment_variables_not_field_names(self) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            load_settings(_env_file=None, DB_PASSWORD="x", DB_PORT="99999")
        message = str(exc_info.value)
        assert "DB_PORT" in message
        assert "db_port" not in message


class TestCrossFieldValidation:
    """Combinations that are individually valid but collectively broken."""

    def test_rejects_staleness_threshold_below_heartbeat_interval(
        self, make_settings: SettingsFactory
    ) -> None:
        """Otherwise every worker is reported stale between its own heartbeats."""
        with pytest.raises(ConfigurationError) as exc_info:
            make_settings(
                TRACKLEDGER_WORKER_HEARTBEAT_SECONDS="30",
                TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS="10",
            )
        assert "HEARTBEAT_STALE_SECONDS" in str(exc_info.value)

    def test_rejects_equal_heartbeat_and_staleness(self, make_settings: SettingsFactory) -> None:
        with pytest.raises(ConfigurationError):
            make_settings(
                TRACKLEDGER_WORKER_HEARTBEAT_SECONDS="10",
                TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS="10",
            )

    def test_rejects_lease_shorter_than_heartbeat_interval(
        self, make_settings: SettingsFactory
    ) -> None:
        """Otherwise a running job is retried while its worker still holds it."""
        with pytest.raises(ConfigurationError) as exc_info:
            make_settings(
                TRACKLEDGER_WORKER_HEARTBEAT_SECONDS="30",
                TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS="120",
                TRACKLEDGER_JOB_LEASE_SECONDS="20",
            )
        assert "JOB_LEASE_SECONDS" in str(exc_info.value)

    def test_accepts_sane_defaults(self, settings: Settings) -> None:
        assert settings.worker_heartbeat_seconds < settings.worker_heartbeat_stale_seconds
        assert settings.worker_heartbeat_seconds < settings.job_lease_seconds


class TestFieldCoercion:
    """Operators type values by hand; be forgiving about case."""

    @pytest.mark.parametrize("value", ["debug", "DEBUG", "Debug"])
    def test_log_level_is_case_insensitive(
        self, make_settings: SettingsFactory, value: str
    ) -> None:
        assert make_settings(TRACKLEDGER_LOG_LEVEL=value).log_level == "DEBUG"

    @pytest.mark.parametrize("value", ["console", "CONSOLE", "Console"])
    def test_log_format_is_case_insensitive(
        self, make_settings: SettingsFactory, value: str
    ) -> None:
        assert make_settings(TRACKLEDGER_LOG_FORMAT=value).log_format == "console"

    def test_rejects_an_unknown_log_level(self, make_settings: SettingsFactory) -> None:
        with pytest.raises(ConfigurationError) as exc_info:
            make_settings(TRACKLEDGER_LOG_LEVEL="chatty")
        assert "TRACKLEDGER_LOG_LEVEL" in str(exc_info.value)

    def test_defaults_match_the_documented_contract(self, settings: Settings) -> None:
        """These defaults are published in .env.example and must not drift."""
        assert settings.db_host == "db"
        assert settings.db_port == 5432
        assert settings.db_name == "trackledger"
        assert settings.db_user == "trackledger"
        assert settings.log_level == "INFO"
        assert settings.log_format == "json"
        assert str(settings.music_dir) == "/music"
        assert str(settings.assets_dir) == "/assets"
        assert settings.job_max_attempts == 3


class TestSecretHandling:
    """Credentials must not be reachable by accident."""

    def test_password_is_not_in_the_repr(self, settings: Settings) -> None:
        assert AWKWARD_PASSWORD not in repr(settings)

    def test_password_is_not_in_the_model_dump(self, settings: Settings) -> None:
        assert AWKWARD_PASSWORD not in str(settings.model_dump())

    def test_safe_database_url_is_redacted(self, settings: Settings) -> None:
        safe = settings.safe_database_url
        assert AWKWARD_PASSWORD not in safe
        assert PLACEHOLDER in safe
        # Still useful for diagnosis: host, port and database remain visible.
        assert "db:5432/trackledger" in safe

    def test_safe_database_url_redacts_an_override_too(
        self, make_settings: SettingsFactory
    ) -> None:
        settings = make_settings(DATABASE_URL="postgresql+psycopg://u:override-secret@host:5432/db")
        assert "override-secret" not in settings.safe_database_url

    def test_sqlalchemy_url_is_wrapped_as_a_secret(self, settings: Settings) -> None:
        """Reaching the real value must be a deliberate act at the call site."""
        assert AWKWARD_PASSWORD not in str(settings.sqlalchemy_url)
        # The real DSN carries the password percent-encoded, so decode before
        # comparing rather than expecting the raw string to appear verbatim.
        parsed = urlsplit(settings.sqlalchemy_url.get_secret_value())
        assert parsed.password is not None
        assert unquote(parsed.password) == AWKWARD_PASSWORD

    def test_constructing_settings_registers_the_password_for_redaction(
        self, settings: Settings
    ) -> None:
        """Registration happens on validation, so later logs are covered."""
        from trackledger.redaction import redact

        assert AWKWARD_PASSWORD not in redact(f"error with {AWKWARD_PASSWORD}")

    def test_registers_an_override_password_for_redaction(
        self, make_settings: SettingsFactory
    ) -> None:
        from trackledger.redaction import redact

        make_settings(DATABASE_URL="postgresql://u:url-only-secret@h:5432/d")
        assert "url-only-secret" not in redact("mentioning url-only-secret")


class TestSafeSummary:
    """The redacted summary used by config-check and operator diagnostics."""

    def test_contains_no_credentials(self, settings: Settings) -> None:
        rendered = json.dumps(settings.safe_summary())
        assert AWKWARD_PASSWORD not in rendered
        assert "p%40ss" not in rendered

    def test_reports_the_credential_source(self, settings: Settings) -> None:
        assert settings.safe_summary()["database"]["source"] == "DB_* variables"

    def test_reports_override_as_the_source_when_set(self, make_settings: SettingsFactory) -> None:
        settings = make_settings(DATABASE_URL="postgresql://u:p@h:5432/d")
        assert settings.safe_summary()["database"]["source"] == "DATABASE_URL override"

    def test_lists_only_the_release_0_1_worker_pools(self, settings: Settings) -> None:
        """An 'execution' pool must not exist before release 0.7."""
        pools = settings.safe_summary()["workers"]["pools"]
        assert pools == ["analysis", "metadata", "media"]
        assert "execution" not in pools

    def test_is_json_serialisable(self, settings: Settings) -> None:
        json.dumps(settings.safe_summary())


class TestAcoustIDKeys:
    """Two secrets that go into request headers (ADR-0089)."""

    def test_both_are_needed_stripped_and_never_printed(
        self, make_settings: SettingsFactory
    ) -> None:
        from trackledger.config import settings_as_json

        settings = make_settings(
            TRACKLEDGER_ACOUSTID_APP_KEY=" app-key-S3CRET\n", TRACKLEDGER_ACOUSTID_USER_KEY="  "
        )

        assert settings.acoustid_missing == ["TRACKLEDGER_ACOUSTID_USER_KEY"]
        assert settings.acoustid_app_key is not None
        assert settings.acoustid_app_key.get_secret_value() == "app-key-S3CRET"
        assert "S3CRET" not in settings_as_json(settings) + repr(settings) + str(settings)
        assert "S3CRET" not in redact("refused app-key-S3CRET")

    @pytest.mark.parametrize("value", ["S3CRET with-space", "S3CRET\r\nInjected: 1", "S3CRETé"])
    @pytest.mark.parametrize(
        "variable", ["TRACKLEDGER_ACOUSTID_APP_KEY", "TRACKLEDGER_ACOUSTID_USER_KEY"]
    )
    def test_a_key_no_header_can_hold_is_refused_without_repeating_it(
        self, make_settings: SettingsFactory, variable: str, value: str
    ) -> None:
        with pytest.raises(ConfigurationError) as raised:
            make_settings(**{variable: value})

        # What an operator reads, and what a traceback in a container log would show.
        shown = "".join(traceback.format_exception(raised.value))
        assert variable in str(raised.value)
        assert "S3CRET" not in shown


class TestGetSettings:
    """Process-wide cached accessor."""

    def test_returns_the_same_instance(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DB_PASSWORD", "cached-password")
        assert get_settings() is get_settings()

    def test_cache_clear_reloads(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DB_PASSWORD", "first-password")
        first = get_settings()
        get_settings.cache_clear()
        monkeypatch.setenv("DB_NAME", "renamed")
        assert get_settings() is not first
        assert get_settings().db_name == "renamed"


class TestEnvironmentSourcing:
    """Settings must genuinely come from the environment, not only from kwargs."""

    def test_reads_values_from_the_environment(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv("DB_PASSWORD", "from-environment")
        monkeypatch.setenv("DB_NAME", "env_db")
        monkeypatch.setenv("TRACKLEDGER_LOG_FORMAT", "console")
        settings = load_settings(_env_file=None)
        assert settings.db_name == "env_db"
        assert settings.log_format == "console"
        assert "from-environment" in settings.sqlalchemy_url.get_secret_value()

    def test_version_is_reported(self, settings: Settings) -> None:
        from trackledger import __version__

        assert settings.version == __version__


class TestErrorMessagePresentation:
    """The message an operator reads in container output.

    Pydantic's own text is accurate but leaks internals: a field location of
    ``()`` for model-level validators, and a ``Value error,`` prefix. Neither
    helps someone looking at a Portainer log.
    """

    def test_strips_pydantic_boilerplate_prefixes(self) -> None:
        message = str(_capture_config_error())
        assert "Value error," not in message
        assert "Assertion failed," not in message

    def test_omits_an_empty_field_location(self) -> None:
        message = str(_capture_config_error())
        assert "(CONFIGURATION)" not in message
        assert "(configuration)" not in message

    def test_still_names_the_variables_to_set(self) -> None:
        message = str(_capture_config_error())
        assert "DB_PASSWORD" in message
        assert "DATABASE_URL" in message


def _capture_config_error() -> ConfigurationError:
    with pytest.raises(ConfigurationError) as exc_info:
        load_settings(_env_file=None)
    return exc_info.value


class TestSqlalchemyUrlRobustness:
    """The DSN property must not rely on an assert for its invariant."""

    def test_raises_when_credentials_were_removed_after_validation(
        self, settings: Settings
    ) -> None:
        """``model_copy`` bypasses validators, so the guard must be a real check.

        An ``assert`` would also be stripped by ``python -O``, turning this into
        an unhandled ``TypeError`` deep inside URL assembly.
        """
        stripped = settings.model_copy(update={"database_url": None, "db_password": None})
        with pytest.raises(ConfigurationError, match="No database credentials"):
            _ = stripped.sqlalchemy_url


class TestBlankValuesAreAbsentValues:
    """An empty variable means "not set".

    Compose turns ``${DATABASE_URL:-}`` into an empty string rather than omitting
    the variable, and Portainer makes blank variables trivially easy to create.
    Without this the blank was parsed as a real value, which surfaced as "Could not
    parse SQLAlchemy URL from given URL string" the first time the production stack
    started. Covered only indirectly until now.
    """

    @pytest.mark.parametrize("blank", ["", " ", "   \t"])
    def test_a_blank_database_url_does_not_override_the_discrete_variables(
        self, make_settings: SettingsFactory, blank: str
    ) -> None:
        settings = make_settings(DATABASE_URL=blank, DB_PASSWORD="from-discrete")
        assert settings.database_url is None
        assert settings.database_url_is_override is False
        assert "from-discrete" in settings.sqlalchemy_url.get_secret_value()

    def test_the_failure_it_fixed_through_the_real_environment(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """What the container actually sees, rather than a keyword argument."""
        monkeypatch.setenv("DATABASE_URL", "")
        monkeypatch.setenv("DB_PASSWORD", "from-the-environment")
        settings = load_settings(_env_file=None)
        assert settings.database_url_is_override is False
        assert settings.sqlalchemy_url.get_secret_value().startswith("postgresql+psycopg://")

    @pytest.mark.parametrize(
        ("variable", "attribute"),
        [
            ("TRACKLEDGER_OWNER_PASSWORD", "owner_password"),
            ("DB_API_PASSWORD", "db_api_password"),
            ("DB_WORKER_PASSWORD", "db_worker_password"),
            ("TRACKLEDGER_BUILD_SHA", "build_sha"),
        ],
    )
    def test_every_optional_setting_treats_blank_as_unset(
        self, make_settings: SettingsFactory, variable: str, attribute: str
    ) -> None:
        settings = make_settings(**{variable: ""})
        assert getattr(settings, attribute) is None

    def test_a_blank_owner_password_still_fails_authentication_setup(
        self, make_settings: SettingsFactory
    ) -> None:
        """Blank is absent, and absent has no default: it must not become an empty password."""
        from trackledger.api.auth import owner_password_hash

        settings = make_settings(TRACKLEDGER_OWNER_PASSWORD="")
        with pytest.raises(RuntimeError, match="TRACKLEDGER_OWNER_PASSWORD is not set"):
            owner_password_hash(settings)

    def test_a_blank_required_password_is_reported_as_missing_not_as_empty(self) -> None:
        with pytest.raises(ConfigurationError) as caught:
            load_settings(_env_file=None, DB_PASSWORD="")
        assert "DB_PASSWORD" in str(caught.value)

    def test_a_real_value_is_untouched(self, make_settings: SettingsFactory) -> None:
        assert make_settings(TRACKLEDGER_BUILD_SHA="abc123").build_sha == "abc123"


class TestSettingsAsJson:
    """The operator-facing summary, asserted directly rather than through the CLI."""

    def test_is_valid_indented_json_with_stable_key_order(self, settings: Settings) -> None:
        from trackledger.config import settings_as_json

        rendered = settings_as_json(settings)
        assert json.loads(rendered) == settings.safe_summary()
        assert rendered.startswith('{\n  "')
        keys = [line.split('"')[1] for line in rendered.splitlines() if line.startswith('  "')]
        assert keys == sorted(keys), "keys are sorted so two summaries can be diffed"

    def test_has_every_documented_section(self, settings: Settings) -> None:
        from trackledger.config import settings_as_json

        summary = json.loads(settings_as_json(settings))
        for section in (
            "database",
            "logging",
            "api",
            "auth",
            "mounts",
            "library",
            "workers",
            "jobs",
        ):
            assert section in summary, section
        assert summary["database"]["source"] == "DB_* variables"
        assert summary["auth"]["configured"] is False

    def test_never_contains_a_secret(self, make_settings: SettingsFactory) -> None:
        from trackledger.config import settings_as_json

        settings = make_settings(
            TRACKLEDGER_OWNER_PASSWORD="owner-secret-value",
            DB_API_PASSWORD="api-secret-value",
            DB_WORKER_PASSWORD="worker-secret-value",
        )
        rendered = settings_as_json(settings)
        for secret in (
            AWKWARD_PASSWORD,
            "owner-secret-value",
            "api-secret-value",
            "worker-secret-value",
        ):
            assert secret not in rendered
        assert json.loads(rendered)["auth"]["configured"] is True
