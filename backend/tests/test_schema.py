"""Tests for migration state introspection.

The unit tests here protect one property that is easy to lose and expensive to
discover late: that the migration history has exactly one head. A branched
history makes ``upgrade head`` ambiguous, and the symptom on a NAS is a
deployment that migrates to an arbitrary branch and then fails on a missing
column.
"""

from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory

from trackledger.persistence.schema import (
    MigrationState,
    MigrationStatus,
    alembic_config,
    expected_head,
    migrations_path,
)


class TestMigrationsPath:
    """The migration scripts must be locatable from the installed package."""

    def test_resolves_inside_the_package(self) -> None:
        """Not relative to the working directory: containers vary."""
        path = migrations_path()
        assert path.is_dir()
        assert path.name == "migrations"
        assert (path / "env.py").is_file()
        assert (path / "versions").is_dir()

    def test_is_independent_of_the_working_directory(self, tmp_path: Path) -> None:
        import os

        original = Path.cwd()
        try:
            os.chdir(tmp_path)
            assert migrations_path().is_dir()
        finally:
            os.chdir(original)


class TestExpectedHead:
    """What revision does this build expect? Answerable with no database."""

    def test_returns_a_revision_without_a_database(self) -> None:
        """Must work when the database is unreachable, for the status endpoint."""
        head = expected_head()
        assert head is not None
        # Asserted as a non-empty revision rather than a literal, so adding a
        # migration does not fail a test about reading the scripts at all.
        assert head.isdigit()

    def test_history_has_exactly_one_head(self) -> None:
        """A branched history makes 'upgrade head' ambiguous.

        Cheap to assert now, confusing to diagnose once it reaches a NAS.
        """
        script = ScriptDirectory.from_config(alembic_config())
        heads = script.get_heads()
        assert len(heads) == 1, f"expected one head, found {sorted(heads)}"

    def test_history_is_linear(self) -> None:
        """Every revision has at most one parent."""
        script = ScriptDirectory.from_config(alembic_config())
        for revision in script.walk_revisions():
            parents = revision.down_revision
            assert parents is None or isinstance(parents, str), (
                f"revision {revision.revision} has multiple parents: {parents}"
            )

    def test_every_revision_defines_both_directions(self) -> None:
        """Downgrade must exist: the upgrade procedure documents rollback."""
        versions = migrations_path() / "versions"
        for script_file in versions.glob("*.py"):
            source = script_file.read_text()
            assert "def upgrade()" in source, script_file.name
            assert "def downgrade()" in source, script_file.name

    def test_migrations_do_not_import_application_code(self) -> None:
        """A migration is history; it must survive refactors of the application.

        Importing ``trackledger`` from a migration means a later rename breaks
        the ability to migrate an old database forward.
        """
        versions = migrations_path() / "versions"
        for script_file in versions.glob("*.py"):
            source = script_file.read_text()
            assert "import trackledger" not in source, script_file.name
            assert "from trackledger" not in source, script_file.name
            assert "trackledger." not in source, script_file.name


class TestAlembicConfig:
    def test_sets_the_script_location(self) -> None:
        config = alembic_config()
        assert config.get_main_option("script_location") == str(migrations_path())

    def test_does_not_set_a_url_by_default(self) -> None:
        """Credentials have one source; alembic.ini is not it (ADR-0003)."""
        assert alembic_config().get_main_option("sqlalchemy.url", None) is None

    def test_accepts_an_explicit_url(self) -> None:
        config = alembic_config("postgresql+psycopg://u:p@h:5432/d")
        assert config.get_main_option("sqlalchemy.url") == "postgresql+psycopg://u:p@h:5432/d"


class TestMigrationStatus:
    """The readiness gate's data model."""

    def test_up_to_date_is_ready(self) -> None:
        status = MigrationStatus(MigrationState.UP_TO_DATE, current="0001", expected="0001")
        assert status.is_ready is True

    def test_every_other_state_is_not_ready(self) -> None:
        for state in MigrationState:
            if state is MigrationState.UP_TO_DATE:
                continue
            status = MigrationStatus(state, current="x", expected="0001")
            assert status.is_ready is False, state

    def test_models_every_outcome_as_a_distinct_state(self) -> None:
        """Five distinct outcomes, because they have five different remedies.

        - ``up_to_date``      nothing to do
        - ``pending``         finish migrating
        - ``not_initialised`` migrate for the first time
        - ``ahead``           deploy the matching version, or restore a backup —
                              never migrate further
        - ``unknown``         fix connectivity, not the schema

        Collapsing any pair sends an operator to the wrong remedy. Reporting a
        database outage as a pending migration is the costly one.
        """
        values = [state.value for state in MigrationState]
        assert len(values) == len(set(values)) == 5
        assert set(values) == {
            "up_to_date",
            "pending",
            "not_initialised",
            "ahead",
            "unknown",
        }

    def test_unknown_is_never_treated_as_ready(self) -> None:
        """ "Cannot tell" must not pass a readiness gate."""
        status = MigrationStatus(MigrationState.UNKNOWN, current=None, expected="0001")
        assert status.is_ready is False

    def test_status_is_immutable(self) -> None:
        """It crosses into API responses; it should not be mutable in transit."""
        import dataclasses

        status = MigrationStatus(MigrationState.UP_TO_DATE, "0001", "0001")
        try:
            status.current = "0002"  # type: ignore[misc]
        except dataclasses.FrozenInstanceError:
            return
        raise AssertionError("MigrationStatus should be frozen")

    def test_carries_no_credentials(self) -> None:
        """Revision identifiers are opaque; nothing else goes in."""
        status = MigrationStatus(MigrationState.UP_TO_DATE, "0001", "0001")
        fields = {"state", "current", "expected"}
        assert {f.name for f in status.__dataclass_fields__.values()} == fields
