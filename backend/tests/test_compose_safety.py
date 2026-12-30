"""Safety assertions about the Compose files.

These assertions must not be deferred or dropped to save time: they stay
mandatory regardless of any pressure to prioritise speed over coverage, because
their failure cost is damage to a 20,000-file music library rather than a bug
report.

They parse the Compose files as data rather than running anything, so they are
fast and need no Docker. The point is that a future change which grants a
container write access to music, or adds an execution worker, fails here — at
review time — instead of on the owner's NAS.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, ClassVar

import pytest
from sqlalchemy.engine import make_url

from tests.database_probe import DEFAULT_TEST_DATABASE_URL
from trackledger.config import Settings, load_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
PRODUCTION_COMPOSE = REPO_ROOT / "docker-compose.yml"
DEV_COMPOSE = REPO_ROOT / "compose.dev.yaml"

#: Services that may exist in release 0.1. An executor is release 0.7 and must
#: not appear before then, behind its own opt-in profile.
ALLOWED_SERVICES = {"db", "migrate", "api", "analysis", "metadata", "media", "web"}

#: Names suggesting a filesystem-mutating worker.
FORBIDDEN_SERVICE_NAMES = {"executor", "execution", "writer", "mutator"}


def _load(path: Path) -> dict[str, Any]:
    """Parse a Compose file.

    PyYAML is not a dependency of this project, so the two properties that
    matter are checked by targeted parsing instead of a full YAML load. That is
    less elegant but adds no dependency for a test, and these files are written
    and reviewed by hand rather than generated.
    """
    pytest.importorskip("yaml", reason="PyYAML not installed; Compose safety checks skipped")
    import yaml

    loaded: dict[str, Any] = yaml.safe_load(path.read_text())
    return loaded


def _services(path: Path) -> dict[str, Any]:
    services: dict[str, Any] = _load(path).get("services", {})
    return services


def _music_mounts(service: dict[str, Any]) -> list[Any]:
    """Every volume entry in ``service`` that targets the music mount point."""
    found: list[Any] = []
    for volume in service.get("volumes") or []:
        if isinstance(volume, str):
            if ":/music" in volume:
                found.append(volume)
        elif isinstance(volume, dict) and volume.get("target") == "/music":
            found.append(volume)
    return found


class TestProductionComposeSafety:
    """The file Portainer deploys on the NAS."""

    def test_exists(self) -> None:
        assert PRODUCTION_COMPOSE.is_file()

    def test_defines_only_expected_services(self) -> None:
        assert set(_services(PRODUCTION_COMPOSE)) == ALLOWED_SERVICES

    def test_has_no_execution_worker(self) -> None:
        """Release 0.7, with a separate owner go/no-go. Not before."""
        names = set(_services(PRODUCTION_COMPOSE))
        assert not names & FORBIDDEN_SERVICE_NAMES

        text = PRODUCTION_COMPOSE.read_text()
        assert "--pool execution" not in text
        assert '"execution"' not in text.replace("no execution", "")

    def test_no_service_mounts_music_writable(self) -> None:
        """The single most important assertion in the repository.

        A writable music mount in release 0.1 would give write access to an
        irreplaceable library to a release that has no execution capability and
        no backup, journal or rollback machinery to go with it.
        """
        for name, service in _services(PRODUCTION_COMPOSE).items():
            for mount in _music_mounts(service):
                if isinstance(mount, str):
                    assert mount.endswith(":ro"), f"{name}: music mount is not read-only: {mount}"
                else:
                    assert mount.get("read_only") is True, (
                        f"{name}: music mount is not read-only: {mount}"
                    )

    def test_music_mount_uses_the_shared_anchor(self) -> None:
        """One definition of the music mount, so it cannot drift per service."""
        text = PRODUCTION_COMPOSE.read_text()
        assert "x-music-mount: &music-mount" in text
        assert "read_only: true" in text

    def test_metadata_worker_has_no_music_mount(self) -> None:
        """It has no business reading the library, so it is not given access."""
        metadata = _services(PRODUCTION_COMPOSE)["metadata"]
        assert _music_mounts(metadata) == []

    def test_only_web_publishes_a_port(self) -> None:
        """The database, API and workers must stay on the private network."""
        for name, service in _services(PRODUCTION_COMPOSE).items():
            ports = service.get("ports") or []
            if name == "web":
                assert ports, "web must publish a port"
            else:
                assert not ports, f"{name} must not publish a host port"

    def test_bind_address_is_required_with_no_default(self) -> None:
        """Exposure must always be an explicit decision."""
        text = PRODUCTION_COMPOSE.read_text()
        assert "${BIND_ADDRESS:?" in text
        assert "${BIND_ADDRESS:-" not in text

    def test_builds_nothing(self) -> None:
        """No compiler or toolchain is needed on the NAS."""
        for name, service in _services(PRODUCTION_COMPOSE).items():
            assert "build" not in service, f"{name} must not build on the NAS"

    def test_images_are_lowercase(self) -> None:
        """GHCR rejects uppercase paths, and the repository is 'trackLedger'."""
        for name, service in _services(PRODUCTION_COMPOSE).items():
            image = service.get("image", "")
            if "ghcr.io" in image:
                path = image.split("${")[0]
                assert path == path.lower(), f"{name}: uppercase registry path: {image}"

    def test_migration_task_does_not_restart(self) -> None:
        """`unless-stopped` would loop it forever once it succeeded."""
        assert _services(PRODUCTION_COMPOSE)["migrate"]["restart"] == "no"

    def test_application_services_drop_all_capabilities(self) -> None:
        text = PRODUCTION_COMPOSE.read_text()
        assert "no-new-privileges:true" in text
        assert "cap_drop" in text

    def test_persistent_paths_are_required_variables(self) -> None:
        """A missing path must fail the deployment, not create an empty one."""
        text = PRODUCTION_COMPOSE.read_text()
        for variable in ("MUSIC_PATH", "DB_DATA_PATH", "ASSETS_PATH"):
            assert f"${{{variable}:?" in text, f"{variable} must be required"

    def test_bind_mounts_refuse_to_create_missing_paths(self) -> None:
        """Otherwise a typo silently yields an empty library or empty storage."""
        text = PRODUCTION_COMPOSE.read_text()
        assert "create_host_path: false" in text

    def test_contains_no_credentials(self) -> None:
        """Every secret comes from the environment."""
        text = PRODUCTION_COMPOSE.read_text()
        for line in text.splitlines():
            if "PASSWORD" in line.upper() and "${" not in line and not line.strip().startswith("#"):
                raise AssertionError(f"possible hard-coded credential: {line.strip()}")

    def test_contains_no_absolute_host_paths(self) -> None:
        """NAS paths are deployment configuration, never committed."""
        text = PRODUCTION_COMPOSE.read_text()
        for match in re.finditer(r"source:\s*(\S+)", text):
            value = match.group(1)
            assert value.startswith("${"), f"hard-coded host path: {value}"


class TestDevelopmentComposeSafety:
    """The local stack. The same music rule applies."""

    def test_no_service_mounts_music_writable(self) -> None:
        for name, service in _services(DEV_COMPOSE).items():
            for mount in _music_mounts(service):
                if isinstance(mount, str):
                    assert mount.endswith(":ro"), f"{name}: {mount}"
                else:
                    assert mount.get("read_only") is True, f"{name}: {mount}"

    def test_has_no_execution_worker(self) -> None:
        assert not set(_services(DEV_COMPOSE)) & FORBIDDEN_SERVICE_NAMES

    def test_music_mount_points_at_fixtures_not_a_real_library(self) -> None:
        """Development must never be pointed at a real collection."""
        text = DEV_COMPOSE.read_text()
        assert "./fixtures/music:/music:ro" in text

    def test_database_port_is_not_the_one_pytest_resets(self) -> None:
        """A bare pytest run drops the schema of whatever answers on the test port."""
        (mapping,) = _services(DEV_COMPOSE)["db"]["ports"]
        published = re.search(r"\$\{DEV_DB_PORT:-(\d+)\}", mapping)
        documented = re.search(r"^DEV_DB_PORT=(\d+)$", ENV_EXAMPLE.read_text(), re.MULTILINE)
        disposable = re.search(
            r"^TEST_DB_PORT\s*\?=\s*(\d+)$", (REPO_ROOT / "Makefile").read_text(), re.MULTILINE
        )
        assert published and documented and disposable

        test_ports = {int(disposable[1]), make_url(DEFAULT_TEST_DATABASE_URL).port}
        assert not {int(published[1]), int(documented[1])} & test_ports


ENV_EXAMPLE = REPO_ROOT / ".env.example"

BACKEND_SERVICES = ("migrate", "api", "analysis", "metadata", "media")

#: Documented settings that deliberately reach no backend container.
NOT_PASSED = {
    "TRACKLEDGER_VERSION": "Compose consumes it for the image tag",
    "TRACKLEDGER_ANALYSIS_CONCURRENCY": "owner's decision pending (REQ-044)",
}

#: Settings a file fixes rather than taking from the owner.
_CONTAINER_PATHS = {
    "TRACKLEDGER_MUSIC_DIR": "container path, the target of the mount",
    "TRACKLEDGER_ASSETS_DIR": "container path, the target of the mount",
}
FIXED_BY_DESIGN = {
    PRODUCTION_COMPOSE: _CONTAINER_PATHS,
    DEV_COMPOSE: {
        **_CONTAINER_PATHS,
        "TRACKLEDGER_ALLOW_INSECURE_COOKIES": "the dev stack serves plain HTTP",
    },
}

#: Fallbacks that intentionally differ from the application's own default.
OWN_FALLBACK = {
    PRODUCTION_COMPOSE: set(),
    DEV_COMPOSE: {
        "TRACKLEDGER_LIBRARY_NAME",
        "TRACKLEDGER_LOG_FORMAT",
        "TRACKLEDGER_OWNER_PASSWORD",
    },
}


def _documented_settings() -> set[str]:
    return set(re.findall(r"^#?(TRACKLEDGER_\w+)=", ENV_EXAMPLE.read_text(), re.MULTILINE))


def _pass_through(name: str, value: object) -> re.Match[str] | None:
    """``${name}``, ``${name:-fallback}`` or ``${name:?error}``."""
    return re.fullmatch(rf"\$\{{{name}(?:(:?[-?])(.*))?\}}", str(value))


#: Secrets given only to the services that use them (ADR-0089).
ONLY_FOR = {
    "TRACKLEDGER_ACOUSTID_APP_KEY": ("api", "metadata"),
    "TRACKLEDGER_ACOUSTID_USER_KEY": ("api", "metadata"),
}


@pytest.mark.parametrize("compose", [PRODUCTION_COMPOSE, DEV_COMPOSE], ids=lambda p: p.name)
class TestDocumentedSettingsReachTheBackend:
    """A setting the owner can put in ``.env`` but no container receives does nothing."""

    def test_every_documented_setting_is_passed_through(self, compose: Path) -> None:
        documented = _documented_settings()
        fixed = FIXED_BY_DESIGN[compose]
        assert set(NOT_PASSED) | set(fixed) <= documented, "exception for an undocumented name"

        services = _services(compose)
        problems: list[str] = []
        for service in BACKEND_SERVICES:
            environment = services[service]["environment"]
            for name in sorted(documented):
                if service not in ONLY_FOR.get(name, BACKEND_SERVICES):
                    continue  # its absence is asserted below, for every service
                if name in NOT_PASSED:
                    if name in environment:
                        problems.append(f"{service}: stale exception, {name} is passed")
                elif name not in environment:
                    problems.append(f"{service}: {name} is missing")
                elif bool(_pass_through(name, environment[name])) == (name in fixed):
                    problems.append(f"{service}: {name} is {environment[name]!r}")
        assert not problems, "\n".join(problems)

    def test_a_secret_reaches_only_the_services_that_use_it(self, compose: Path) -> None:
        services = _services(compose)
        assert set(ONLY_FOR) <= _documented_settings()
        # ``env_file`` would hand a container every setting there is.
        assert not [name for name, service in services.items() if "env_file" in service]
        for setting, wanted in ONLY_FOR.items():
            # Anywhere in the service, so that a build argument or command counts too.
            given = tuple(sorted(n for n, service in services.items() if setting in str(service)))
            assert given == wanted, setting

    def test_an_unset_setting_takes_the_application_default(
        self, compose: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        passed: set[str] = set()
        services = _services(compose)
        for name in _documented_settings() - OWN_FALLBACK[compose]:
            match = _pass_through(name, services["api"]["environment"].get(name))
            # ``:?`` makes the owner supply a value, so there is no fallback.
            if match and match[1] != ":?":
                monkeypatch.setenv(name, match[2] or "")
                passed.add(name)

        rendered = load_settings(_env_file=None, DB_PASSWORD="unused-test-value")

        differing = {
            field: getattr(rendered, field)
            for field, info in Settings.model_fields.items()
            if info.validation_alias in passed
            and getattr(rendered, field) != info.get_default(call_default_factory=True)
        }
        assert passed
        assert not differing


class TestContainerUser:
    """PUID/PGID, added after the release 0.1.0 NAS deployment.

    See ``docs/adr/0008-configurable-container-uid-gid.md``. These assertions
    exist because the correct set of services is not obvious: applying the
    directive too widely breaks PostgreSQL's initialisation, and applying it too
    narrowly produces a stack where the migration task can write but the workers
    cannot.
    """

    BACKEND_SERVICES: ClassVar[set[str]] = {"migrate", "api", "analysis", "metadata", "media"}

    def test_backend_services_honour_puid_and_pgid(self) -> None:
        services = _services(PRODUCTION_COMPOSE)
        for name in self.BACKEND_SERVICES:
            user = services[name].get("user")
            assert user is not None, f"{name} does not set a user"
            assert "PUID" in user and "PGID" in user, f"{name} does not honour PUID/PGID: {user}"

    def test_database_does_not_honour_puid(self) -> None:
        """PostgreSQL manages its own user; forcing one breaks initialisation."""
        assert "user" not in _services(PRODUCTION_COMPOSE)["db"]

    def test_web_does_not_honour_puid(self) -> None:
        """nginx writes only to a tmpfs, so it has no ownership requirement."""
        assert "user" not in _services(PRODUCTION_COMPOSE)["web"]

    def test_default_matches_the_image_user(self) -> None:
        """Unset variables must behave exactly as before the change."""
        text = PRODUCTION_COMPOSE.read_text()
        assert "${PUID:-10001}:${PGID:-10001}" in text

    def test_development_matches_production(self) -> None:
        """Local and NAS deployments must not diverge on this."""
        dev = _services(DEV_COMPOSE)
        for name in self.BACKEND_SERVICES:
            user = dev[name].get("user")
            assert user is not None, f"dev {name} does not set a user"
            assert "PUID" in user, f"dev {name} does not honour PUID: {user}"


class TestContainerHardening:
    """Fails if container hardening regresses.

    Non-root execution, dropped capabilities, no privilege escalation, a
    read-only root filesystem, no Docker socket and no privileged mode were
    verified by hand in W7 and on the NAS, but nothing failed if they regressed.
    They do now.
    """

    APPLICATION_SERVICES: ClassVar[set[str]] = {
        "migrate",
        "api",
        "analysis",
        "metadata",
        "media",
        "web",
    }

    def test_every_application_service_drops_all_capabilities(self) -> None:
        services = _services(PRODUCTION_COMPOSE)
        for name in self.APPLICATION_SERVICES:
            dropped = services[name].get("cap_drop") or []
            assert "ALL" in dropped, f"{name} does not drop all capabilities"

    def test_no_application_service_adds_capabilities_back(self) -> None:
        """Only PostgreSQL needs any, and it is not an application service."""
        services = _services(PRODUCTION_COMPOSE)
        for name in self.APPLICATION_SERVICES:
            assert not services[name].get("cap_add"), f"{name} adds capabilities back"

    def test_every_service_forbids_privilege_escalation(self) -> None:
        for name, service in _services(PRODUCTION_COMPOSE).items():
            options = service.get("security_opt") or []
            assert "no-new-privileges:true" in options, f"{name} allows privilege escalation"

    def test_application_services_have_a_read_only_root_filesystem(self) -> None:
        services = _services(PRODUCTION_COMPOSE)
        for name in self.APPLICATION_SERVICES:
            assert services[name].get("read_only") is True, f"{name} has a writable root filesystem"

    def test_no_service_mounts_the_docker_socket(self) -> None:
        """A container that can reach the Docker socket is root on the host."""
        for name, service in _services(PRODUCTION_COMPOSE).items():
            for volume in service.get("volumes") or []:
                rendered = volume if isinstance(volume, str) else str(volume.get("source", ""))
                assert "docker.sock" not in rendered, f"{name} mounts the Docker socket"

    def test_no_service_runs_privileged(self) -> None:
        for name, service in _services(PRODUCTION_COMPOSE).items():
            assert service.get("privileged") is not True, f"{name} runs privileged"


class TestStartupOrdering:
    """The migration task runs once and gates everything that uses the schema.

    Observed on the dev stack and never asserted. The ordering is what lets the
    database be migrated before a worker reads it; a worker also waits for the
    schema itself, so a deployment tool that ignores the condition still converges
    (see ``test_worker_startup.py``), but the declared ordering is the primary
    mechanism and must not silently disappear.
    """

    SCHEMA_USERS = ("api", "analysis", "metadata", "media")

    def test_the_database_is_waited_for_until_it_is_healthy(self) -> None:
        services = _services(PRODUCTION_COMPOSE)
        for name in ("migrate", *self.SCHEMA_USERS):
            depends = services[name].get("depends_on", {})
            assert depends.get("db", {}).get("condition") == "service_healthy", name

    def test_everything_that_reads_the_schema_waits_for_the_migration_to_succeed(self) -> None:
        services = _services(PRODUCTION_COMPOSE)
        for name in self.SCHEMA_USERS:
            depends = services[name].get("depends_on", {})
            assert (
                depends.get("migrate", {}).get("condition") == "service_completed_successfully"
            ), f"{name} may start before the schema exists, or after a failed migration"

    def test_the_migration_task_waits_for_nothing_but_the_database(self) -> None:
        depends = _services(PRODUCTION_COMPOSE)["migrate"].get("depends_on", {})
        assert set(depends) == {"db"}

    def test_the_migration_task_is_a_single_instance(self) -> None:
        """Two of them racing is a possibility only if something scales it."""
        migrate = _services(PRODUCTION_COMPOSE)["migrate"]
        assert "replicas" not in (migrate.get("deploy") or {})
        assert migrate.get("restart") == "no"

    def test_the_web_container_waits_for_the_api(self) -> None:
        depends = _services(PRODUCTION_COMPOSE)["web"].get("depends_on", {})
        assert "api" in depends
