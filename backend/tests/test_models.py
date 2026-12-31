"""Tests for the database models that need no database.

These assert properties of the schema *definition*: that constraint names are
deterministic, that enums and CHECK constraints agree, and that release 0.1's
scope boundaries hold. The last group matters most — they are the tests that fail
if release 0.2+ functionality starts creeping into the schema.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast

import pytest
from sqlalchemy import DateTime, Index, Table, UniqueConstraint
from sqlalchemy.schema import CheckConstraint

from trackledger.persistence.base import NAMING_CONVENTION, Base, UtcDateTime, utc_now
from trackledger.persistence.models import (
    WORKER_POOLS,
    DeploymentMarker,
    Job,
    JobEvent,
    JobEventKind,
    JobKind,
    JobState,
    WorkerHeartbeat,
)

#: Every table the current release is allowed to define.
#:
#: This is a scope tripwire, not bookkeeping. Adding a table here should be a
#: deliberate act recorded in the release plan, not something noticed later.
EXPECTED_TABLES = {
    "file_peaks",
    # release 0.6.1: tempo and key measured from the audio
    "audio_analysis",
    # release 0.1 — deployment proof
    "deployment_marker",
    "worker_heartbeat",
    "job",
    "job_event",
    # release 0.2 — catalogue
    "library",
    "scan_run",
    "file",
    "file_revision",
    "file_tags",
    "asset",
    "file_artwork",
    # release 0.3 — duplicate discovery and review
    "analysis_run",
    "library_operation",
    "file_evidence",
    "evidence_block",
    "duplicate_group",
    "duplicate_group_member",
    "duplicate_edge",
    "keeper_recommendation",
    "keeper_batch",
    "keeper_batch_item",
    "review_decision",
    "pair_decision",
    "recording_policy",
    "recording_measurement",
    "inheritance_suggestion",
    # release 0.5.7 — lasting declines
    "declined_value",
    # release 0.4 — rules, simulation and proposals
    "policy",
    "simulation_run",
    "action",
    "action_policy",
    "action_dependency",
    # the owner's decisions about them
    "action_decision",
    "decision_preview",
    "decision_preview_item",
    # release 0.4.3 — the frozen execution batch
    "batch",
    "batch_action",
    # release 0.4.5 — the stored path preview
    "path_preview",
    "path_preview_item",
    "path_preview_clash",
    # release 0.5 — metadata providers
    "provider_consent",
    "provider_throttle",
    "provider_cache",
    "metadata_lookup_item",
    "metadata_result",
    "metadata_candidate",
    "metadata_decision",
    "metadata_accept_preview",
    "metadata_accept_preview_item",
    "metadata_album",
    # release 0.5.3 — what a simulation found wrong with the tags
    "metadata_problem",
    # release 0.5.5 - rules and searching by hand
    "metadata_rule",
    "metadata_rule_answer",
    "metadata_manual_search",
    # 0.5.4: one name for each artist (ADR-0076, ADR-0077).
    "track_artist",
    "artist_mapping",
    # 0.5.8: what a planned move rests on (ADR-0094).
    "action_move",
    # 0.6.0: the cover found for a release (ADR-0099).
    "release_cover",
    # 0.6.3: the clean-up stages the owner has skipped (ADR-0112).
    "workspace_skip",
}


class TestReleaseScope:
    """Release 0.1 is a deployment proof. The schema must not drift beyond it."""

    def test_defines_only_the_four_expected_tables(self) -> None:
        """A new table here is either 0.2 scope creep or an undocumented change.

        If this fails because a table was added deliberately, the release plan
        and the release record should say why before this list is widened.
        """
        assert set(Base.metadata.tables) == EXPECTED_TABLES

    def test_defines_no_release_0_4_plus_tables(self) -> None:
        """Field decisions, release matching and execution belong to later releases.

        0.3 added duplicate grouping, evidence and review decisions, so those
        tables are no longer forbidden — they are in ``EXPECTED_TABLES`` above,
        which is the deliberate act this tripwire exists to require.

        0.4 added rules, proposals and the batch, 0.5 provider lookups. A journal
        is still later work.
        """
        forbidden = {
            # later metadata
            "field_decision",
            "release",
            "release_track",
            # 0.7 execution
            "operation_journal",
            "backup",
            "quarantine_entry",
        }
        assert not forbidden & set(Base.metadata.tables)

    def test_has_no_execution_worker_pool(self) -> None:
        """Execution arrives in release 0.7, with a separate owner go/no-go."""
        assert "execution" not in WORKER_POOLS
        assert set(WORKER_POOLS) == {"analysis", "metadata", "media"}

    def test_defines_only_the_expected_job_kinds(self) -> None:
        """0.2 adds library_scan, 0.3 duplicate_analysis. Beyond these is later work.

        0.5 adds metadata_lookup, 0.5.8 move_planning, which writes proposals only, and 0.6.1
        audio_measurement, which reads files.
        No ``execute_batch``: that is 0.7, and a job
        kind is the most visible way it would arrive early.
        """
        assert {kind.value for kind in JobKind} == {
            "peak_envelope",
            "synthetic_noop",
            "library_scan",
            "duplicate_analysis",
            "policy_simulation",
            "metadata_lookup",
            "move_planning",
            "audio_measurement",
        }

    def test_no_column_references_music_file_mutation(self) -> None:
        """A column implying a planned file mutation would be 0.4+ scope."""
        suspicious = {"destination_path", "target_path", "vault_path", "backup_path"}
        for table in Base.metadata.tables.values():
            assert not suspicious & set(table.columns.keys()), table.name


class TestNamingConvention:
    """Deterministic constraint names keep migrations reproducible."""

    def test_convention_is_applied_to_the_metadata(self) -> None:
        assert Base.metadata.naming_convention == NAMING_CONVENTION

    def test_every_constraint_has_an_explicit_name(self) -> None:
        """An unnamed constraint cannot reliably be dropped by a later migration."""
        for table in Base.metadata.tables.values():
            for constraint in table.constraints:
                assert constraint.name is not None, f"{table.name}: {constraint}"

    def test_every_index_has_an_explicit_name(self) -> None:
        for table in Base.metadata.tables.values():
            for index in table.indexes:
                assert index.name, f"{table.name}: unnamed index"

    def test_check_constraint_names_follow_the_convention(self) -> None:
        checks = [
            constraint.name
            for table in Base.metadata.tables.values()
            for constraint in table.constraints
            if isinstance(constraint, CheckConstraint)
        ]
        assert checks
        assert all(str(name).startswith("ck_") for name in checks)


class TestJobStateEnum:
    """The Python enum and the database CHECK constraint must agree."""

    def test_check_constraint_matches_the_enum(self) -> None:
        """Otherwise Python would accept a state the database rejects."""
        constraint = _named_check(Job, "ck_job_state_is_known")
        expression = str(constraint.sqltext)
        for state in JobState:
            assert f"'{state.value}'" in expression, state

    def test_pool_check_matches_the_declared_pools(self) -> None:
        constraint = _named_check(Job, "ck_job_pool_is_known")
        expression = str(constraint.sqltext)
        for pool in WORKER_POOLS:
            assert f"'{pool}'" in expression, pool
        assert "'execution'" not in expression

    def test_event_check_matches_the_event_enum(self) -> None:
        constraint = _named_check(JobEvent, "ck_job_event_event_is_known")
        expression = str(constraint.sqltext)
        for kind in JobEventKind:
            assert f"'{kind.value}'" in expression, kind

    def test_pause_states_are_absent(self) -> None:
        """Deliberately not implemented in 0.1; see JobState's docstring.

        Nothing in 0.1 can usefully pause, and an untested state in a CHECK
        constraint is a liability rather than foresight.
        """
        assert "paused" not in {state.value for state in JobState}
        assert "pause_requested" not in {state.value for state in JobState}

    def test_terminal_states_are_terminal(self) -> None:
        assert JobState.terminal() == {JobState.SUCCEEDED, JobState.FAILED, JobState.CANCELLED}
        assert not JobState.terminal() & JobState.claimable()

    def test_only_queued_jobs_are_claimable(self) -> None:
        assert JobState.claimable() == {JobState.QUEUED}


class TestJobConstraints:
    """Invariants the queue's correctness depends on."""

    def test_lease_fields_must_be_consistent(self) -> None:
        """A half-set lease would break fencing: see TECHNICAL_ARCHITECTURE §5."""
        constraint = _named_check(Job, "ck_job_lease_fields_consistent")
        assert "lease_token" in str(constraint.sqltext)
        assert "lease_expires_at" in str(constraint.sqltext)

    def test_idempotency_key_is_unique(self) -> None:
        """Deduplicates logically identical work (§5)."""
        uniques = {
            tuple(column.name for column in constraint.columns)
            for constraint in _table(Job).constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert ("idempotency_key",) in uniques

    def test_claim_index_is_partial_on_queued(self) -> None:
        """The claim query is the hot path; the index must not span job history."""
        index = _named_index(Job, "ix_job_claimable")
        where = index.dialect_options["postgresql"].get("where")
        assert where is not None
        assert "queued" in str(where)

    def test_expired_lease_index_is_partial_on_running(self) -> None:
        index = _named_index(Job, "ix_job_expired_leases")
        where = index.dialect_options["postgresql"].get("where")
        assert where is not None
        assert "running" in str(where)

    def test_attempt_counters_cannot_go_negative(self) -> None:
        names = {
            constraint.name
            for constraint in _table(Job).constraints
            if isinstance(constraint, CheckConstraint)
        }
        assert "ck_job_attempts_not_negative" in names
        assert "ck_job_max_attempts_positive" in names


class TestDeploymentMarker:
    """The persistence proof. One row, immutable."""

    def test_singleton_is_constrained_to_one(self) -> None:
        constraint = _named_check(DeploymentMarker, "ck_deployment_marker_singleton_is_one")
        assert "singleton = 1" in str(constraint.sqltext)

    def test_singleton_is_unique(self) -> None:
        """The CHECK alone would allow many rows all holding 1."""
        uniques = {
            tuple(column.name for column in constraint.columns)
            for constraint in _table(DeploymentMarker).constraints
            if isinstance(constraint, UniqueConstraint)
        }
        assert ("singleton",) in uniques

    def test_records_the_version_that_created_it(self) -> None:
        assert not _table(DeploymentMarker).columns["created_by_version"].nullable


class TestTimestampColumns:
    """Timezone-aware timestamps, enforced at the column level."""

    def test_every_timestamp_column_is_timezone_aware(self) -> None:
        """A naive timestamp here is a data-integrity bug, not a style choice."""
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, DateTime | UtcDateTime):
                    impl = column.type
                    assert getattr(impl, "timezone", False) is True, (
                        f"{table.name}.{column.name} is not timezone-aware"
                    )

    def test_utc_now_returns_an_aware_datetime(self) -> None:
        now = utc_now()
        assert now.tzinfo is not None
        assert now.utcoffset() == UTC.utcoffset(None)

    def test_utc_datetime_rejects_a_naive_value(self) -> None:
        """Refuse rather than silently reinterpret in the session's timezone."""
        with pytest.raises(ValueError, match="naive datetime"):
            UtcDateTime().process_bind_param(datetime(2026, 1, 1, 12, 0), None)  # noqa: DTZ001

    def test_utc_datetime_accepts_an_aware_value(self) -> None:
        value = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
        assert UtcDateTime().process_bind_param(value, None) == value

    def test_utc_datetime_normalises_to_utc(self) -> None:
        from datetime import timedelta, timezone

        value = datetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=5)))
        result = UtcDateTime().process_bind_param(value, None)
        assert result is not None
        assert result.utcoffset() == UTC.utcoffset(None)
        assert result.hour == 7

    def test_passes_none_through(self) -> None:
        assert UtcDateTime().process_bind_param(None, None) is None
        assert UtcDateTime().process_result_value(None, None) is None


class TestRepr:
    def test_repr_names_the_primary_key_only(self) -> None:
        """Row data can include payloads and paths; keep them out of logs."""
        marker = DeploymentMarker(created_by_version="0.1.0", note="secret-ish note")
        rendered = repr(marker)
        assert "DeploymentMarker" in rendered
        assert "secret-ish note" not in rendered

    def test_repr_works_on_a_heartbeat(self) -> None:
        assert "WorkerHeartbeat" in repr(WorkerHeartbeat(pool="analysis"))


def _table(model: type[Base]) -> Table:
    """Return a model's Table, typed.

    ``DeclarativeBase.__table__`` is annotated as ``FromClause``, which has no
    ``constraints`` or ``indexes``; every mapped class here is backed by a real
    ``Table``.
    """
    return cast("Table", model.__table__)


def _named_check(model: type[Base], name: str) -> CheckConstraint:
    for constraint in _table(model).constraints:
        if isinstance(constraint, CheckConstraint) and constraint.name == name:
            return constraint
    raise AssertionError(f"no CHECK constraint named {name}")


def _named_index(model: type[Base], name: str) -> Index:
    for index in _table(model).indexes:
        if index.name == name:
            return index
    raise AssertionError(f"no index named {name}")
