"""Environment-based runtime configuration.

Every setting is supplied by the environment, so the same image runs in local
development, CI and production with no rebuild (``TECHNICAL_ARCHITECTURE.md``
§3.1). Configuration is validated once at startup and fails fast with an
actionable message, because the alternative on a NAS is a container that restarts
forever with a connection timeout that names the wrong cause.

Database credentials follow the contract in
``docs/adr/0003-database-credential-contract.md``: the discrete ``DB_*``
variables are canonical and this module assembles the DSN, percent-encoding the
password so that generated passwords containing ``@``, ``/``, ``:``, ``?``, ``#``
or ``%`` work without the operator knowing what percent-encoding is.
``DATABASE_URL`` remains supported as an explicit override.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote, urlsplit

from pydantic import (
    AfterValidator,
    BeforeValidator,
    Field,
    SecretStr,
    ValidationError,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from trackledger.__about__ import __version__
from trackledger.redaction import redact_url, register_secret

__all__ = [
    "ConfigurationError",
    "LogFormat",
    "LogLevel",
    "Settings",
    "get_settings",
    "load_settings",
]

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
LogFormat = Literal["json", "console"]

#: Which database role this process connects as.
#:
#: ``TECHNICAL_ARCHITECTURE.md`` §3 requires separate least-privilege roles from
#: release 0.2. Each container declares its own role rather than the code
#: threading a role argument through every call site, so the Compose file is
#: where the mapping is visible and auditable.
#:
#: ``owner``   migrations and role bootstrap. The only role with DDL.
#: ``api``     reads the catalogue; enqueues and cancels jobs. No DDL.
#: ``worker``  reads and writes catalogue and operational tables. No DDL.
DatabaseRole = Literal["owner", "api", "worker"]

#: Worker pools that exist in release 0.1. Both are placeholders that run the
#: synthetic job handler; neither performs music processing. The ``execution``
#: pool is deliberately absent and must not be added before release 0.7.
WorkerPool = Literal["analysis", "metadata", "media"]


def _upper(value: Any) -> Any:
    return value.upper() if isinstance(value, str) else value


def _empty_to_none(value: Any) -> Any:
    """Treat a blank value as absent.

    Compose turns ``${DATABASE_URL:-}`` into an empty string rather than
    omitting the variable, and Portainer makes blank variables trivially easy to
    create. Without this, an optional setting left blank is parsed as a real
    value — which surfaced as "Could not parse SQLAlchemy URL from given URL
    string" when the production stack first started.
    """
    if isinstance(value, str) and not value.strip():
        return None
    return value


def _stripped(value: Any) -> Any:
    """Without surrounding whitespace, and absent if nothing is left."""
    return (value.strip() or None) if isinstance(value, str) else value


def _header_safe(value: SecretStr | None) -> SecretStr | None:
    # The message must not carry the value: it is a secret.
    if value is not None and not re.fullmatch(r"[!-~]+", value.get_secret_value()):
        raise ValueError("may hold only letters, digits and punctuation, with no spaces.")
    return value


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


class ConfigurationError(RuntimeError):
    """Configuration is missing or invalid.

    Carries a message intended to be read by whoever is deploying the stack, not
    only by a developer with the source to hand.
    """


class Settings(BaseSettings):
    """Validated runtime configuration.

    Construct through :func:`load_settings`, which turns validation failures into
    a :class:`ConfigurationError` carrying an operator-readable message.
    """

    model_config = SettingsConfigDict(
        # Both locations are read so that the backend works when run from the
        # repository root or from backend/. Absent files are ignored, which is
        # the normal case in a container.
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # An empty environment variable means "not set", not "set to an empty
        # string". Compose turns `${DATABASE_URL:-}` into an empty value rather
        # than omitting it, and Portainer makes blank variables trivially easy
        # to create, so without this an optional setting left blank is parsed as
        # a real value. For DATABASE_URL that surfaced as
        # "Could not parse SQLAlchemy URL from given URL string" on startup.
        env_ignore_empty=True,
        # A rejected value can be a secret, and pydantic repeats it in its error.
        hide_input_in_errors=True,
    )

    # -- Database: discrete variables are canonical (ADR-0003) ---------------

    db_host: str = Field(
        default="db",
        validation_alias="DB_HOST",
        description="Database hostname on the internal Compose network.",
    )
    db_port: int = Field(default=5432, ge=1, le=65535, validation_alias="DB_PORT")
    db_name: str = Field(default="trackledger", min_length=1, validation_alias="DB_NAME")
    db_user: str = Field(default="trackledger", min_length=1, validation_alias="DB_USER")
    db_password: Annotated[SecretStr | None, BeforeValidator(_empty_to_none)] = Field(
        default=None, validation_alias="DB_PASSWORD"
    )

    #: Role this process connects as. Set per service in the Compose files.
    db_role: DatabaseRole = Field(default="owner", validation_alias="TRACKLEDGER_DB_ROLE")

    #: Credentials for the least-privilege runtime roles. Required from 0.2 when
    #: the corresponding role is in use; the owner role's credentials are never
    #: a fallback, because silently falling back would defeat the separation.
    db_api_user: str = Field(default="trackledger_api", validation_alias="DB_API_USER")
    db_api_password: Annotated[SecretStr | None, BeforeValidator(_empty_to_none)] = Field(
        default=None, validation_alias="DB_API_PASSWORD"
    )
    db_worker_user: str = Field(default="trackledger_worker", validation_alias="DB_WORKER_USER")
    db_worker_password: Annotated[SecretStr | None, BeforeValidator(_empty_to_none)] = Field(
        default=None, validation_alias="DB_WORKER_PASSWORD"
    )

    #: Explicit override. When set it wins, and the caller owns the encoding.
    database_url: Annotated[SecretStr | None, BeforeValidator(_empty_to_none)] = Field(
        default=None, validation_alias="DATABASE_URL"
    )

    db_pool_size: int = Field(default=5, ge=1, le=50, validation_alias="TRACKLEDGER_DB_POOL_SIZE")
    db_connect_timeout_seconds: int = Field(
        default=10, ge=1, le=120, validation_alias="TRACKLEDGER_DB_CONNECT_TIMEOUT_SECONDS"
    )

    # -- Logging -------------------------------------------------------------

    log_level: Annotated[LogLevel, BeforeValidator(_upper)] = Field(
        default="INFO", validation_alias="TRACKLEDGER_LOG_LEVEL"
    )
    log_format: Annotated[LogFormat, BeforeValidator(_lower)] = Field(
        default="json", validation_alias="TRACKLEDGER_LOG_FORMAT"
    )

    # -- Container mount points ----------------------------------------------
    # Paths inside the container. The music directory is mounted read-only and
    # release 0.1 never reads its contents: it only confirms the mount exists,
    # is readable and is genuinely read-only. See ADR-0005.

    music_dir: Path = Field(default=Path("/music"), validation_alias="TRACKLEDGER_MUSIC_DIR")
    assets_dir: Path = Field(default=Path("/assets"), validation_alias="TRACKLEDGER_ASSETS_DIR")

    # -- Library (release 0.2) -----------------------------------------------
    # The library row is provisioned from these on first migration. There is no
    # setup UI, so without this a fresh deployment has nothing to scan and no
    # way to create it.

    library_name: str = Field(
        default="Music library",
        min_length=1,
        max_length=128,
        validation_alias="TRACKLEDGER_LIBRARY_NAME",
    )
    #: Subtree reserved for quarantine, relative to the library root (CAT-11).
    #: Never catalogued, whether or not it exists yet.
    quarantine_dir: str = Field(
        default="_quarantine",
        min_length=1,
        max_length=255,
        validation_alias="TRACKLEDGER_QUARANTINE_DIR",
    )
    #: Comma-separated directories to exclude, relative to the library root.
    scan_exclusions: str = Field(default="", validation_alias="TRACKLEDGER_SCAN_EXCLUSIONS")

    # -- Workers and jobs ----------------------------------------------------

    worker_heartbeat_seconds: float = Field(
        default=10.0, gt=0, le=3600, validation_alias="TRACKLEDGER_WORKER_HEARTBEAT_SECONDS"
    )
    worker_heartbeat_stale_seconds: float = Field(
        default=45.0, gt=0, le=86400, validation_alias="TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS"
    )
    job_lease_seconds: float = Field(
        default=60.0, gt=0, le=86400, validation_alias="TRACKLEDGER_JOB_LEASE_SECONDS"
    )
    job_poll_interval_seconds: float = Field(
        default=2.0, gt=0, le=3600, validation_alias="TRACKLEDGER_JOB_POLL_INTERVAL_SECONDS"
    )
    job_max_attempts: int = Field(
        default=3, ge=1, le=100, validation_alias="TRACKLEDGER_JOB_MAX_ATTEMPTS"
    )

    media_concurrency: int = Field(
        default=1, ge=1, le=8, validation_alias="TRACKLEDGER_MEDIA_CONCURRENCY"
    )
    peaks_bucket_count: int = Field(
        default=2000, ge=100, le=8000, validation_alias="TRACKLEDGER_PEAKS_BUCKET_COUNT"
    )
    peaks_decode_timeout_seconds: int = Field(
        default=300, ge=1, le=3600, validation_alias="TRACKLEDGER_PEAKS_DECODE_TIMEOUT_SECONDS"
    )
    peaks_max_decoded_seconds: int = Field(
        default=7200, ge=1, le=43200, validation_alias="TRACKLEDGER_PEAKS_MAX_DECODED_SECONDS"
    )

    # -- Duplicate analysis (release 0.3) ------------------------------------
    # Every one of these is a bound, and every default is conservative. The NAS
    # runs other services, and release 0.3 is the first one that decodes audio
    # and starts subprocesses: a limit nobody set is a limit the owner's other
    # containers discover for us.

    #: External programs, by path or by name on PATH. Configurable so an
    #: operator can point at their own build — an LGPL-only FFmpeg, say. Both
    #: are optional: absent, the mechanisms needing them report unavailable.
    #: See ADR-0016.
    ffmpeg_path: str = Field(default="ffmpeg", validation_alias="TRACKLEDGER_FFMPEG_PATH")
    fpcalc_path: str = Field(default="fpcalc", validation_alias="TRACKLEDGER_FPCALC_PATH")
    #: Works out musical key, and is optional in the same way (ADR-0101).
    keyfinder_path: str = Field(
        default="keyfinder-cli", validation_alias="TRACKLEDGER_KEYFINDER_PATH"
    )

    #: How many CPU/IO-heavy analysis tasks may run at once. One by default,
    #: which is a deliberate choice rather than an oversight: the owner's NAS
    #: serves other things. It applies to subprocess mechanisms, where threads
    #: genuinely parallelise; payload extraction is Python-bound and sequential.
    analysis_concurrency: int = Field(
        default=1, ge=1, le=8, validation_alias="TRACKLEDGER_ANALYSIS_CONCURRENCY"
    )
    #: A malformed or hostile file must not occupy a worker indefinitely.
    analysis_subprocess_timeout_seconds: float = Field(
        default=120.0,
        gt=0,
        le=3600,
        validation_alias="TRACKLEDGER_ANALYSIS_SUBPROCESS_TIMEOUT_SECONDS",
    )
    #: Files per commit. Matches the scanner's batch, so a cancelled run loses
    #: at most this much work.
    analysis_batch_size: int = Field(
        default=50, ge=1, le=1000, validation_alias="TRACKLEDGER_ANALYSIS_BATCH_SIZE"
    )

    #: Largest candidate block that will be expanded into pairs. A block of
    #: 2,000 files called "Track 01" is quadratic on its own, so beyond this it
    #: is reported as capped rather than silently expanded or silently dropped.
    analysis_max_block_size: int = Field(
        default=500, ge=2, le=100_000, validation_alias="TRACKLEDGER_ANALYSIS_MAX_BLOCK_SIZE"
    )
    #: Bounds how many candidates any one file contributes.
    analysis_max_candidates_per_file: int = Field(
        default=50, ge=1, le=10_000, validation_alias="TRACKLEDGER_ANALYSIS_MAX_CANDIDATES_PER_FILE"
    )
    #: Bounds a single run's recorded pairs.
    analysis_max_pairs_per_run: int = Field(
        default=250_000,
        ge=1,
        le=50_000_000,
        validation_alias="TRACKLEDGER_ANALYSIS_MAX_PAIRS_PER_RUN",
    )

    #: Seconds of audio fingerprinted. Chromaprint's own default is 120, which
    #: is long enough for alignment on a full track and bounds decode cost.
    fingerprint_length_seconds: int = Field(
        default=120, ge=10, le=3600, validation_alias="TRACKLEDGER_FINGERPRINT_LENGTH_SECONDS"
    )
    #: Similarity at or above which a pair may be classified as probably the
    #: same recording — **only** with coverage and duration corroboration.
    #: Measured on synthetic fixtures (ADR-0021); not a calibrated probability.
    fingerprint_match_threshold: float = Field(
        default=0.85, gt=0.5, le=1.0, validation_alias="TRACKLEDGER_FINGERPRINT_MATCH_THRESHOLD"
    )
    #: Similarity at or above which a pair is worth a human look, and nothing
    #: more. Below it, nothing is recorded.
    fingerprint_candidate_threshold: float = Field(
        default=0.70, gt=0.5, le=1.0, validation_alias="TRACKLEDGER_FINGERPRINT_CANDIDATE_THRESHOLD"
    )
    #: Fraction of the *longer* fingerprint the aligned overlap must cover.
    #: Against the longer one deliberately: a 20-second radio edit matches the
    #: opening of a 40-second extended mix perfectly, and measuring coverage
    #: against the shorter fingerprint would call that a full-track match.
    fingerprint_min_coverage: float = Field(
        default=0.80, gt=0.0, le=1.0, validation_alias="TRACKLEDGER_FINGERPRINT_MIN_COVERAGE"
    )
    #: Permitted duration difference, as a fraction of the longer duration.
    fingerprint_duration_tolerance: float = Field(
        default=0.05, gt=0.0, le=1.0, validation_alias="TRACKLEDGER_FINGERPRINT_DURATION_TOLERANCE"
    )
    #: Text similarity at or above which a pair becomes a text candidate.
    #: Text never establishes equivalence, whatever this is set to.
    text_match_threshold: float = Field(
        default=0.88, gt=0.0, le=1.0, validation_alias="TRACKLEDGER_TEXT_MATCH_THRESHOLD"
    )

    #: Whether decoded-audio comparison runs at all. Separate from whether
    #: FFmpeg is present, so an operator can decline the cost without
    #: uninstalling anything.
    decoded_comparison_enabled: bool = Field(
        default=True, validation_alias="TRACKLEDGER_DECODED_COMPARISON_ENABLED"
    )

    #: The one cross-codec quality exception (ADR-0020). A lossy file whose
    #: measured bitrate is below this loses to a lossless copy of the same
    #: recording; at or above it, the comparison is held for review instead.
    keeper_lossy_floor_bps: int = Field(
        default=192_000, ge=0, le=10_000_000, validation_alias="TRACKLEDGER_KEEPER_LOSSY_FLOOR_BPS"
    )
    #: Ordered, comma-separated path prefixes preferred when quality, metadata
    #: and artwork cannot separate two copies. Earlier wins. Empty means fall
    #: through to the shallower path and then the deterministic tie-breaker.
    keeper_path_preferences: str = Field(
        default="", validation_alias="TRACKLEDGER_KEEPER_PATH_PREFERENCES"
    )

    # -- Metadata providers (release 0.5) ------------------------------------

    #: How long a provider's answer is reused (ADR-0056).
    metadata_cache_days: int = Field(
        default=90, ge=1, le=3650, validation_alias="TRACKLEDGER_METADATA_CACHE_DAYS"
    )
    metadata_empty_cache_days: int = Field(
        default=14, ge=1, le=3650, validation_alias="TRACKLEDGER_METADATA_EMPTY_CACHE_DAYS"
    )

    # -- Policy simulation (release 0.4) -------------------------------------

    #: Evaluation units handled per transaction.
    simulation_batch_size: int = Field(
        default=50, ge=1, le=1000, validation_alias="TRACKLEDGER_SIMULATION_BATCH_SIZE"
    )
    #: A run producing more proposals than this fails and publishes nothing.
    simulation_max_proposals: int = Field(
        default=250_000,
        ge=1,
        le=1_000_000,
        validation_alias="TRACKLEDGER_SIMULATION_MAX_PROPOSALS",
    )

    # -- Single-owner authentication (release 0.2) ---------------------------
    # PRD.md §8.2: deployment-configured credentials, no account setup UI, no
    # defaults. A default password on a NAS application is a vulnerability, not
    # a convenience, so there is deliberately none.

    owner_username: str = Field(
        default="owner",
        min_length=1,
        max_length=64,
        validation_alias="TRACKLEDGER_OWNER_USERNAME",
    )
    owner_password: Annotated[SecretStr | None, BeforeValidator(_empty_to_none)] = Field(
        default=None, validation_alias="TRACKLEDGER_OWNER_PASSWORD"
    )
    session_lifetime_seconds: int = Field(
        default=60 * 60 * 24 * 7,
        ge=300,
        le=60 * 60 * 24 * 90,
        validation_alias="TRACKLEDGER_SESSION_LIFETIME_SECONDS",
    )
    #: Set only when the deployment terminates TLS elsewhere and the browser
    #: reaches TrackLedger over plain HTTP on a trusted LAN. The session cookie
    #: is marked Secure unless this is true.
    allow_insecure_cookies: bool = Field(
        default=False, validation_alias="TRACKLEDGER_ALLOW_INSECURE_COOKIES"
    )

    # -- API server ----------------------------------------------------------
    # Internal only. The production stack publishes no API port; the web
    # container proxies /api over the private Compose network.

    api_host: str = Field(default="0.0.0.0", validation_alias="TRACKLEDGER_API_HOST")  # noqa: S104
    api_port: int = Field(default=8000, ge=1, le=65535, validation_alias="TRACKLEDGER_API_PORT")

    # -- Build traceability --------------------------------------------------

    build_sha: Annotated[str | None, BeforeValidator(_empty_to_none)] = Field(
        default=None,
        max_length=64,
        validation_alias="TRACKLEDGER_BUILD_SHA",
        description="Commit SHA baked in at image build time, for traceability.",
    )

    # -- AcoustID (ADR-0089) --------------------------------------------------

    acoustid_app_key: Annotated[
        SecretStr | None, BeforeValidator(_stripped), AfterValidator(_header_safe)
    ] = Field(default=None, validation_alias="TRACKLEDGER_ACOUSTID_APP_KEY")
    acoustid_user_key: Annotated[
        SecretStr | None, BeforeValidator(_stripped), AfterValidator(_header_safe)
    ] = Field(default=None, validation_alias="TRACKLEDGER_ACOUSTID_USER_KEY")

    # -- Validation ----------------------------------------------------------

    @model_validator(mode="after")
    def _require_database_credentials(self) -> Settings:
        if self.database_url is None and self.db_password is None:
            raise ValueError(
                "No database credentials configured. Set DB_PASSWORD (recommended), "
                "or set DATABASE_URL to a complete connection URL. "
                "See .env.example section 4."
            )
        return self

    @model_validator(mode="after")
    def _heartbeat_staleness_exceeds_interval(self) -> Settings:
        if self.worker_heartbeat_stale_seconds <= self.worker_heartbeat_seconds:
            raise ValueError(
                "TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS "
                f"({self.worker_heartbeat_stale_seconds}) must be greater than "
                f"TRACKLEDGER_WORKER_HEARTBEAT_SECONDS ({self.worker_heartbeat_seconds}), "
                "otherwise every worker is reported stale between heartbeats. "
                "A multiple of three to five times the interval is a reasonable margin."
            )
        return self

    @model_validator(mode="after")
    def _lease_outlives_heartbeat(self) -> Settings:
        if self.job_lease_seconds <= self.worker_heartbeat_seconds:
            raise ValueError(
                f"TRACKLEDGER_JOB_LEASE_SECONDS ({self.job_lease_seconds}) must be greater "
                f"than TRACKLEDGER_WORKER_HEARTBEAT_SECONDS ({self.worker_heartbeat_seconds}), "
                "otherwise a job's lease expires before its worker can renew it and the job "
                "is retried while still running."
            )
        return self

    @model_validator(mode="after")
    def _register_secrets_for_redaction(self) -> Settings:
        """Register credentials so they are scrubbed from all log output.

        Done here rather than at each call site, so that a secret reaching a log
        line by an unexpected route — a driver error embedding the DSN, say — is
        still redacted.
        """
        for secret in (
            self.db_password,
            self.db_api_password,
            self.db_worker_password,
            self.owner_password,
            self.acoustid_app_key,
            self.acoustid_user_key,
        ):
            if secret is not None:
                register_secret(secret.get_secret_value())
        if self.database_url is not None:
            register_secret(_password_from_url(self.database_url.get_secret_value()))
        return self

    # -- Derived values ------------------------------------------------------

    @property
    def exclusion_list(self) -> list[str]:
        """Configured exclusions, split and cleaned."""
        return [part.strip().strip("/") for part in self.scan_exclusions.split(",") if part.strip()]

    @property
    def keeper_path_preference_list(self) -> list[str]:
        """Preferred path prefixes, in order. Earlier wins.

        Cleaned the same way exclusions are, so ``/Lossless/, Albums`` and
        ``Lossless,Albums`` configure the same thing.
        """
        return [
            part.strip().strip("/")
            for part in self.keeper_path_preferences.split(",")
            if part.strip()
        ]

    @property
    def analysis_thresholds(self) -> dict[str, float]:
        """Every threshold that changes how evidence is classified.

        Collected in one place because they are hashed into the configuration
        hash stored with each piece of evidence: changing a threshold has to
        invalidate the classifications it produced, and a threshold that is not
        in this mapping would silently fail to.
        """
        return {
            "fingerprint_match": self.fingerprint_match_threshold,
            "fingerprint_candidate": self.fingerprint_candidate_threshold,
            "fingerprint_min_coverage": self.fingerprint_min_coverage,
            "fingerprint_duration_tolerance": self.fingerprint_duration_tolerance,
            "text_match": self.text_match_threshold,
        }

    @property
    def acoustid_missing(self) -> list[str]:
        """The AcoustID settings still to be given. Identifying by sound needs both."""
        given = {
            "TRACKLEDGER_ACOUSTID_APP_KEY": self.acoustid_app_key,
            "TRACKLEDGER_ACOUSTID_USER_KEY": self.acoustid_user_key,
        }
        return [name for name, value in given.items() if value is None]

    @property
    def version(self) -> str:
        """Application version, baked in at image build time."""
        return __version__

    def credentials_for(self, role: DatabaseRole) -> tuple[str, SecretStr]:
        """Return the username and password for ``role``.

        Raises:
            ConfigurationError: If the role's password is not configured. The
                owner role is deliberately not a fallback: silently connecting
                with full privileges because a password was missing would defeat
                the separation while appearing to work.
        """
        if role == "api":
            if self.db_api_password is None:
                raise ConfigurationError(
                    "DB_API_PASSWORD is not set, but this process runs as the 'api' "
                    "database role. Set DB_API_PASSWORD, or set TRACKLEDGER_DB_ROLE=owner "
                    "to use the single-role configuration from release 0.1. "
                    "See .env.example section 4."
                )
            return self.db_api_user, self.db_api_password
        if role == "worker":
            if self.db_worker_password is None:
                raise ConfigurationError(
                    "DB_WORKER_PASSWORD is not set, but this process runs as the 'worker' "
                    "database role. Set DB_WORKER_PASSWORD, or set TRACKLEDGER_DB_ROLE=owner "
                    "to use the single-role configuration from release 0.1. "
                    "See .env.example section 4."
                )
            return self.db_worker_user, self.db_worker_password
        if self.db_password is None:
            raise ConfigurationError(
                "No database credentials configured. Set DB_PASSWORD, or set "
                "DATABASE_URL to a complete connection URL."
            )
        return self.db_user, self.db_password

    @property
    def sqlalchemy_url(self) -> SecretStr:
        """The database URL for this process's role, as a secret.

        Returned wrapped so that reaching the raw value is always a deliberate
        ``.get_secret_value()`` at the call site, and never an accidental
        interpolation into a log message.
        """
        if self.database_url is not None:
            return self.database_url

        user, password = self.credentials_for(self.db_role)
        return SecretStr(
            "postgresql+psycopg://"
            f"{quote(user, safe='')}:{quote(password.get_secret_value(), safe='')}"
            f"@{self.db_host}:{self.db_port}/{quote(self.db_name, safe='')}"
        )

    @property
    def safe_database_url(self) -> str:
        """The database URL with its password replaced. Safe to log or display."""
        return redact_url(self.sqlalchemy_url.get_secret_value())

    @property
    def database_url_is_override(self) -> bool:
        """Whether DATABASE_URL was set explicitly rather than assembled."""
        return self.database_url is not None

    def safe_summary(self) -> dict[str, Any]:
        """A redacted summary of effective configuration.

        Safe for logs, the ``config-check`` command and operator diagnostics. It
        reports only the database URL with its password removed, and deliberately
        excludes host paths, which are deployment-specific and belong to the
        operator rather than in application output.
        """
        return {
            "version": self.version,
            "build_sha": self.build_sha,
            "database": {
                "role": self.db_role,
                "url": self.safe_database_url,
                "source": "DATABASE_URL override"
                if self.database_url_is_override
                else "DB_* variables",
                "pool_size": self.db_pool_size,
                "connect_timeout_seconds": self.db_connect_timeout_seconds,
            },
            "logging": {"level": self.log_level, "format": self.log_format},
            "api": {"host": self.api_host, "port": self.api_port},
            "auth": {
                "owner_username": self.owner_username,
                "configured": self.owner_password is not None,
                "session_lifetime_seconds": self.session_lifetime_seconds,
                "secure_cookies": not self.allow_insecure_cookies,
            },
            "mounts": {
                "music_dir": str(self.music_dir),
                "assets_dir": str(self.assets_dir),
            },
            "library": {
                "name": self.library_name,
                "quarantine_dir": self.quarantine_dir,
                "exclusions": self.exclusion_list,
            },
            "workers": {
                "heartbeat_seconds": self.worker_heartbeat_seconds,
                "heartbeat_stale_seconds": self.worker_heartbeat_stale_seconds,
                "pools": ["analysis", "metadata", "media"],
            },
            "jobs": {
                "lease_seconds": self.job_lease_seconds,
                "poll_interval_seconds": self.job_poll_interval_seconds,
                "max_attempts": self.job_max_attempts,
            },
            "metadata": {
                "cache_days": self.metadata_cache_days,
                "empty_cache_days": self.metadata_empty_cache_days,
                "acoustid_app_key_set": self.acoustid_app_key is not None,
                "acoustid_user_key_set": self.acoustid_user_key is not None,
            },
            "simulation": {
                "batch_size": self.simulation_batch_size,
                "max_proposals": self.simulation_max_proposals,
            },
            "analysis": {
                "ffmpeg_path": self.ffmpeg_path,
                "fpcalc_path": self.fpcalc_path,
                "keyfinder_path": self.keyfinder_path,
                "concurrency": self.analysis_concurrency,
                "subprocess_timeout_seconds": self.analysis_subprocess_timeout_seconds,
                "batch_size": self.analysis_batch_size,
                "max_block_size": self.analysis_max_block_size,
                "max_candidates_per_file": self.analysis_max_candidates_per_file,
                "max_pairs_per_run": self.analysis_max_pairs_per_run,
                "decoded_comparison_enabled": self.decoded_comparison_enabled,
                "fingerprint": {
                    "length_seconds": self.fingerprint_length_seconds,
                    "match_threshold": self.fingerprint_match_threshold,
                    "candidate_threshold": self.fingerprint_candidate_threshold,
                    "min_coverage": self.fingerprint_min_coverage,
                    "duration_tolerance": self.fingerprint_duration_tolerance,
                },
                "text_match_threshold": self.text_match_threshold,
                "keeper": {
                    "lossy_floor_bps": self.keeper_lossy_floor_bps,
                    "path_preferences": self.keeper_path_preference_list,
                },
            },
        }


def _password_from_url(url: str) -> str | None:
    """Extract the password from a URL's userinfo, if present.

    Used only to register the value for redaction. Deliberately tolerant: a URL
    this cannot parse yields ``None`` and is left to the driver to reject.
    """
    try:
        return urlsplit(url).password
    except ValueError:
        return None


def load_settings(**overrides: Any) -> Settings:
    """Load and validate settings, or raise :class:`ConfigurationError`.

    Pydantic's own error text is accurate but assumes the reader knows the field
    names. This re-presents it in terms of the environment variables an operator
    actually sets, which is what they have in front of them in Portainer.
    """
    try:
        return Settings(**overrides)
    except ValidationError as exc:
        raise ConfigurationError(_format_validation_error(exc)) from exc


#: Prefixes pydantic adds to messages raised from validators. Useful to a
#: developer reading a stack trace, noise to an operator reading container output.
_PYDANTIC_MESSAGE_PREFIXES = ("Value error, ", "Assertion failed, ")


def _format_validation_error(exc: ValidationError) -> str:
    lines = ["TrackLedger configuration is invalid:", ""]
    for error in exc.errors():
        message = str(error["msg"])
        for prefix in _PYDANTIC_MESSAGE_PREFIXES:
            if message.startswith(prefix):
                message = message.removeprefix(prefix)
                break
        location = ".".join(str(part) for part in error["loc"])
        if location:
            variable = _ENV_VARIABLE_BY_FIELD.get(location, location.upper())
            lines.append(f"  {variable}: {message}")
        else:
            # A model-level validator has no field location. Its message already
            # names the variables involved, so a prefix would only get in the way.
            lines.append(f"  {message}")
    lines += [
        "",
        "Every setting is supplied by the environment. See .env.example for the",
        "complete reference, including which variables are required.",
    ]
    return "\n".join(lines)


#: Maps field names back to the environment variable an operator sets, so that
#: error messages name what they would actually edit.
_ENV_VARIABLE_BY_FIELD: dict[str, str] = {
    "db_host": "DB_HOST",
    "db_port": "DB_PORT",
    "db_name": "DB_NAME",
    "db_user": "DB_USER",
    "db_password": "DB_PASSWORD",
    "db_role": "TRACKLEDGER_DB_ROLE",
    "db_api_user": "DB_API_USER",
    "db_api_password": "DB_API_PASSWORD",
    "db_worker_user": "DB_WORKER_USER",
    "db_worker_password": "DB_WORKER_PASSWORD",
    "database_url": "DATABASE_URL",
    "db_pool_size": "TRACKLEDGER_DB_POOL_SIZE",
    "db_connect_timeout_seconds": "TRACKLEDGER_DB_CONNECT_TIMEOUT_SECONDS",
    "log_level": "TRACKLEDGER_LOG_LEVEL",
    "log_format": "TRACKLEDGER_LOG_FORMAT",
    "music_dir": "TRACKLEDGER_MUSIC_DIR",
    "assets_dir": "TRACKLEDGER_ASSETS_DIR",
    "library_name": "TRACKLEDGER_LIBRARY_NAME",
    "quarantine_dir": "TRACKLEDGER_QUARANTINE_DIR",
    "scan_exclusions": "TRACKLEDGER_SCAN_EXCLUSIONS",
    "worker_heartbeat_seconds": "TRACKLEDGER_WORKER_HEARTBEAT_SECONDS",
    "worker_heartbeat_stale_seconds": "TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS",
    "job_lease_seconds": "TRACKLEDGER_JOB_LEASE_SECONDS",
    "job_poll_interval_seconds": "TRACKLEDGER_JOB_POLL_INTERVAL_SECONDS",
    "job_max_attempts": "TRACKLEDGER_JOB_MAX_ATTEMPTS",
    "owner_username": "TRACKLEDGER_OWNER_USERNAME",
    "owner_password": "TRACKLEDGER_OWNER_PASSWORD",
    "session_lifetime_seconds": "TRACKLEDGER_SESSION_LIFETIME_SECONDS",
    "allow_insecure_cookies": "TRACKLEDGER_ALLOW_INSECURE_COOKIES",
    "metadata_cache_days": "TRACKLEDGER_METADATA_CACHE_DAYS",
    "metadata_empty_cache_days": "TRACKLEDGER_METADATA_EMPTY_CACHE_DAYS",
    "acoustid_app_key": "TRACKLEDGER_ACOUSTID_APP_KEY",
    "acoustid_user_key": "TRACKLEDGER_ACOUSTID_USER_KEY",
    "simulation_batch_size": "TRACKLEDGER_SIMULATION_BATCH_SIZE",
    "simulation_max_proposals": "TRACKLEDGER_SIMULATION_MAX_PROPOSALS",
    "api_host": "TRACKLEDGER_API_HOST",
    "api_port": "TRACKLEDGER_API_PORT",
    "build_sha": "TRACKLEDGER_BUILD_SHA",
}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings, loading them on first use.

    Cached because configuration is immutable for a process's lifetime. Tests
    that need different values should construct :class:`Settings` directly, or
    call ``get_settings.cache_clear()``.
    """
    return load_settings()


def settings_as_json(settings: Settings) -> str:
    """Render a redacted configuration summary as indented JSON."""
    return json.dumps(settings.safe_summary(), indent=2, sort_keys=True)
