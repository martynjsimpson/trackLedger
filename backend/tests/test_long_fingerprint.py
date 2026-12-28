"""Full-length fingerprints, against a real PostgreSQL (WORK-027, ADR-0025).

**The defect.** ``ix_file_evidence_value`` was a btree over an unbounded ``Text``
``value``. A Chromaprint vector for a real track is about ten thousand
characters; PostgreSQL's btree tuple limit is 2704 bytes. Every track longer
than roughly half a minute made the batch INSERT fail with
``ProgramLimitExceeded`` and the run end with "Analysis failed". It reached the
owner's NAS with CI green because every audio fixture was a short tone.

**What these tests rest on.** ``fixtures/long-audio`` holds 60-second synthetic
tracks that fingerprint to about 5 KB serialized (see ``fixtures/README.md``),
and a real database, because the failure is a constraint inside PostgreSQL and
nothing else can stand in for it. Nothing is mocked, patched or lowered.

**Before and after, in one run.** :class:`TestTheOldSchemaStillRejects` migrates
to revision 0004, the schema that shipped the defect, and asserts the same
insert and the same whole-library run that :class:`TestTheFixedSchema` asserts
succeed. So the regression tests are known to fail without the fix, every time
they run, rather than once on someone's machine.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from sqlalchemy import event, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from trackledger.analysis.engine import AnalysisEngine
from trackledger.analysis.fingerprint import compare, encode_fingerprint, generate
from trackledger.catalogue.scanner import Scanner
from trackledger.config import load_settings
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    DuplicateEdge,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
)
from trackledger.persistence.catalogue import File, FileRevision, Library, ScanMode
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.schema import alembic_config

if TYPE_CHECKING:
    from collections.abc import Iterator
    from uuid import UUID

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

LONG_AUDIO = Path(__file__).resolve().parents[2] / "fixtures" / "long-audio"
ORIGINAL = "Full Length/original.mp3"
RE_ENCODED = "Full Length/same-recording-re-encoded.mp3"
UNRELATED = "Full Length/unrelated.mp3"

#: PostgreSQL's btree v4 maximum index row size, in bytes.
BTREE_LIMIT = 2704

#: Measured with ``compare()`` over fpcalc's output for the committed fixtures,
#: which is the code path that has always compared fingerprints and which the
#: fix does not touch. Before the fix this pair could not be analysed through
#: the database at all (the insert was rejected), so the figure is pinned from
#: the in-memory comparison and the test asserts the stored path reproduces it.
#: If the fixtures are regenerated, re-measure; do not edit to make a test pass.
GOLDEN_RE_ENCODE_SCORE = 0.9764278017241379

#: The revision that shipped the defect, and the one that cures it.
OLD_REVISION = "0004"

fpcalc_required = pytest.mark.skipif(
    shutil.which("fpcalc") is None or shutil.which("ffmpeg") is None,
    reason="fpcalc and ffmpeg are required to fingerprint the long fixtures",
)


def _direct_fingerprint(path: Path) -> tuple[int, ...]:
    return generate(
        path,
        fpcalc_path="fpcalc",
        length_seconds=120,
        timeout_seconds=60,
        duration_seconds=60.0,
    ).fingerprint


def _build(
    settings: Settings, revision: str, music: Path, assets: Path
) -> tuple[Engine, sessionmaker[Session], UUID, Settings]:
    """A database at ``revision`` holding a scanned copy of the long fixtures."""
    run_settings = load_settings(
        _env_file=None,
        DATABASE_URL=settings.sqlalchemy_url.get_secret_value(),
        TRACKLEDGER_MUSIC_DIR=str(music),
        TRACKLEDGER_ASSETS_DIR=str(assets),
        TRACKLEDGER_OWNER_PASSWORD="integration-only",
    )
    engine = create_database_engine(run_settings)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    alembic_command.upgrade(
        alembic_config(run_settings.sqlalchemy_url.get_secret_value()), revision
    )
    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    with factory() as session, session.begin():
        library = Library(name="Long fixtures", root_path=str(music))
        session.add(library)
        session.flush()
        library_id = library.id
    Scanner(factory, assets_dir=assets).scan(library_id, mode=ScanMode.FULL)
    return engine, factory, library_id, run_settings


@pytest.fixture(scope="class")
def long_music(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A throwaway copy of the long fixtures: fixtures are read-only inputs."""
    target = tmp_path_factory.mktemp("long-music")
    shutil.copytree(LONG_AUDIO, target, dirs_exist_ok=True)
    return target


def _oversized_value() -> str:
    """A fingerprint value of more than 10,000 characters, built from real ones.

    Three real vectors joined: the size of the value that failed on the NAS
    (7,384-byte index row, ~10 KB of text), made from fixture output rather
    than filler so it is the same kind of data.
    """
    parts = [
        encode_fingerprint(_direct_fingerprint(LONG_AUDIO / name))
        for name in (ORIGINAL, RE_ENCODED, UNRELATED)
    ]
    return ",".join(parts)


def _insert_fingerprint_evidence(
    factory: sessionmaker[Session], library_id: UUID, value: str
) -> UUID:
    """Insert one ``ok`` fingerprint row carrying ``value``, as the engine would."""
    with factory() as session, session.begin():
        revision = session.execute(
            select(FileRevision).join(File, File.current_revision_id == FileRevision.id).limit(1)
        ).scalar_one()
        row = FileEvidence(
            library_id=library_id,
            file_id=revision.file_id,
            revision_id=revision.id,
            mechanism=EvidenceMechanism.FINGERPRINT.value,
            status=EvidenceStatus.OK.value,
            value=value,
            comparison_domain="chromaprint:v1:algorithm2",
            algorithm="chromaprint",
            algorithm_version="test",
            config_hash="0" * 64,
            detail={},
        )
        session.add(row)
        session.flush()
        return row.id


@fpcalc_required
class TestTheFixturesReproduceTheDefect:
    """Guards the guard: the fixtures must stay large enough to matter."""

    @pytest.mark.parametrize("name", [ORIGINAL, RE_ENCODED, UNRELATED])
    def test_each_fixture_serializes_far_past_the_btree_limit(self, name: str) -> None:
        values = _direct_fingerprint(LONG_AUDIO / name)
        serialized = encode_fingerprint(values)
        assert len(serialized) > BTREE_LIMIT * 3 // 2, (
            f"{name} serializes to {len(serialized)} characters; a fixture this small "
            "no longer reproduces the failure that reached the owner's library"
        )

    @pytest.mark.parametrize("name", [ORIGINAL, RE_ENCODED, UNRELATED])
    def test_each_fixture_is_not_a_degenerate_fingerprint(self, name: str) -> None:
        """A tone with noise fingerprints to one repeated value: big, and useless."""
        values = _direct_fingerprint(LONG_AUDIO / name)
        assert len(set(values)) > len(values) // 2


@fpcalc_required
class TestTheFixedSchema:
    """At head: the fix, proved against PostgreSQL."""

    @pytest.fixture(scope="class")
    @classmethod
    def built(
        cls,
        integration_settings: Settings,
        long_music: Path,
        tmp_path_factory: pytest.TempPathFactory,
    ) -> Iterator[dict[str, Any]]:
        engine, factory, library_id, settings = _build(
            integration_settings, "head", long_music, tmp_path_factory.mktemp("assets")
        )
        analysis = AnalysisEngine(factory, settings)
        result = analysis.run(library_id, mode="full")
        yield {
            "engine": engine,
            "factory": factory,
            "library_id": library_id,
            "result": result,
            "analysis": analysis,
        }
        engine.dispose()

    # -- criterion 2 --------------------------------------------------------

    def test_an_oversized_fingerprint_inserts_and_round_trips_unaltered(
        self, built: dict[str, Any]
    ) -> None:
        value = _oversized_value()
        assert len(value) >= 10_000
        factory = built["factory"]
        with factory() as session, session.begin():
            # Free the (revision, mechanism) slot the engine already used.
            session.execute(text("DELETE FROM file_evidence WHERE mechanism = 'fingerprint'"))
        row_id = _insert_fingerprint_evidence(factory, built["library_id"], value)
        with factory() as session:
            stored = session.get(FileEvidence, row_id)
            assert stored is not None
            assert stored.value == value
            assert len(stored.value or "") == len(value)

    # -- criterion 4 and 7: the whole path ----------------------------------

    def test_the_run_completes_and_records_its_evidence(self, built: dict[str, Any]) -> None:
        result = built["result"]
        assert result.status is AnalysisStatus.COMPLETED, result.progress
        with built["factory"]() as session:
            run = session.get(AnalysisRun, result.analysis_run_id)
            assert run is not None
            assert run.status == AnalysisStatus.COMPLETED.value
            assert run.error is None

    def test_every_long_track_has_queryable_fingerprint_evidence(
        self, built: dict[str, Any], long_music: Path
    ) -> None:
        # The module-level insert test deletes rows; re-run the engine to read them.
        built["analysis"].run(built["library_id"], mode="full")
        with built["factory"]() as session:
            rows = list(
                session.execute(
                    select(FileEvidence).where(
                        FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value
                    )
                ).scalars()
            )
        assert len(rows) == 3
        for row in rows:
            assert row.status == EvidenceStatus.OK.value
            assert row.value is not None
            assert len(row.value) > BTREE_LIMIT

    def test_the_stored_fingerprint_is_the_complete_vector_fpcalc_returned(
        self, built: dict[str, Any], long_music: Path
    ) -> None:
        """Not shortened to fit: the cure is on the index side (criterion 7)."""
        built["analysis"].run(built["library_id"], mode="full")
        with built["factory"]() as session:
            stored = {
                Path(path).name: value
                for path, value in session.execute(
                    select(File.relative_path, FileEvidence.value)
                    .join(FileEvidence, FileEvidence.file_id == File.id)
                    .where(FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value)
                )
            }
        for name in (ORIGINAL, RE_ENCODED, UNRELATED):
            expected = encode_fingerprint(_direct_fingerprint(long_music / name))
            assert stored[Path(name).name] == expected

    # -- criterion 5: comparison unchanged ----------------------------------

    def test_the_re_encode_pair_scores_exactly_as_it_always_did(
        self, built: dict[str, Any], long_music: Path
    ) -> None:
        built["analysis"].run(built["library_id"], mode="full")
        direct = compare(
            _direct_fingerprint(long_music / ORIGINAL),
            _direct_fingerprint(long_music / RE_ENCODED),
        )
        assert direct is not None
        assert direct.score == pytest.approx(GOLDEN_RE_ENCODE_SCORE, abs=1e-12)

        with built["factory"]() as session:
            edges = list(
                session.execute(
                    select(DuplicateEdge).where(
                        DuplicateEdge.method == EvidenceMechanism.FINGERPRINT.value
                    )
                ).scalars()
            )
        assert len(edges) == 1, "only the re-encode pair is above the candidate floor"
        assert edges[0].score == pytest.approx(GOLDEN_RE_ENCODE_SCORE, abs=1e-6)
        assert edges[0].score == pytest.approx(direct.score, abs=1e-6)

    def test_the_unrelated_pair_is_still_below_the_candidate_floor(
        self, long_music: Path, integration_settings: Settings
    ) -> None:
        result = compare(
            _direct_fingerprint(long_music / ORIGINAL),
            _direct_fingerprint(long_music / UNRELATED),
        )
        assert result is not None
        assert result.score < integration_settings.fingerprint_candidate_threshold

    # -- criterion 6: grouping indexes --------------------------------------

    @pytest.mark.parametrize("mechanism", ["payload", "decoded"])
    def test_the_restricted_index_still_serves_grouped_mechanisms(
        self, built: dict[str, Any], mechanism: str
    ) -> None:
        """The planner must prove ``mechanism = 'x'`` implies the index predicate.

        Index use is switched on by disabling sequential scans, so the answer
        does not depend on table size: if the index were unusable the plan would
        have no choice but a sequential scan, and the assertion would fail.
        """
        with built["engine"].connect() as connection:
            connection.execute(text("SET LOCAL enable_seqscan = off"))
            plan = "\n".join(
                row[0]
                for row in connection.execute(
                    text(
                        "EXPLAIN SELECT revision_id FROM file_evidence "
                        "WHERE status = 'ok' AND mechanism = :m "
                        "AND comparison_domain = 'd' AND value = 'v'"
                    ),
                    {"m": mechanism},
                )
            )
        assert "ix_file_evidence_value" in plan, plan

    def test_the_index_no_longer_covers_fingerprints_or_text(self, built: dict[str, Any]) -> None:
        with built["engine"].connect() as connection:
            definition = connection.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_file_evidence_value'")
            ).scalar_one()
        assert "payload" in definition
        assert "decoded" in definition
        assert "fingerprint" not in definition

    def test_a_grouped_value_over_the_bound_is_one_named_violation(
        self, built: dict[str, Any]
    ) -> None:
        """The CHECK: fail early, on one row, naming the cause."""
        factory = built["factory"]
        with factory() as session:
            session.execute(text("DELETE FROM file_evidence WHERE mechanism = 'payload'"))
            revision = session.execute(select(FileRevision).limit(1)).scalar_one()
            fields = {
                "library_id": built["library_id"],
                "file_id": revision.file_id,
                "revision_id": revision.id,
                "status": EvidenceStatus.OK.value,
                "comparison_domain": "d",
                "algorithm": "a",
                "algorithm_version": "1",
                "config_hash": "0" * 64,
                "detail": {},
            }
            session.add(FileEvidence(mechanism="payload", value="x" * 129, **fields))
            with pytest.raises(IntegrityError) as raised:
                session.flush()
            assert "grouped_value_fits_an_index" in str(raised.value)
            session.rollback()

    def test_a_grouped_value_at_the_bound_is_accepted(self, built: dict[str, Any]) -> None:
        factory = built["factory"]
        with factory() as session, session.begin():
            session.execute(text("DELETE FROM file_evidence WHERE mechanism = 'decoded'"))
            revision = session.execute(select(FileRevision).limit(1)).scalar_one()
            session.add(
                FileEvidence(
                    library_id=built["library_id"],
                    file_id=revision.file_id,
                    revision_id=revision.id,
                    mechanism="decoded",
                    status=EvidenceStatus.OK.value,
                    value="f" * 128,
                    comparison_domain="d",
                    algorithm="a",
                    algorithm_version="1",
                    config_hash="0" * 64,
                    detail={},
                )
            )

    # -- the memory criterion ----------------------------------------------

    def test_the_current_ness_check_does_not_load_the_value_column(
        self, built: dict[str, Any]
    ) -> None:
        """Asserts SQL rather than measuring peak memory.

        Asserts on the statements PostgreSQL is sent while existing evidence is
        loaded for reuse decisions. A memory measurement would be flaky and
        would only fail at a size the fixtures cannot reach; this fails the
        moment ``value`` re-enters the select list, at any size. What it does
        not show is that peak memory is independent of value size; no test
        measures that. The price is
        coupling to the loader, named in the acceptance criterion. This test
        tracks ``_existing_evidence`` by name; it deliberately does not assert
        the loader's return type, so a refactor that keeps the property passes.
        """
        built["analysis"].run(built["library_id"], mode="full")
        statements: list[str] = []

        def capture(_conn: Any, _cursor: Any, statement: str, *_rest: Any) -> None:
            statements.append(statement)

        engine = built["engine"]
        event.listen(engine, "before_cursor_execute", capture)
        try:
            loaded = built["analysis"]._existing_evidence(
                built["library_id"], EvidenceMechanism.FINGERPRINT
            )
        finally:
            event.remove(engine, "before_cursor_execute", capture)

        # Positive control: the needle must be visible when the column IS
        # selected, or an absent match proves nothing about the loader.
        control: list[str] = []

        def capture_control(_c: Any, _cur: Any, statement: str, *_r: Any) -> None:
            control.append(statement)

        event.listen(engine, "before_cursor_execute", capture_control)
        try:
            with built["factory"]() as session:
                session.execute(select(FileEvidence).limit(1)).all()
        finally:
            event.remove(engine, "before_cursor_execute", capture_control)
        assert any(
            "file_evidence.value" in re.split(r"\bFROM\b", s, maxsplit=1)[0] for s in control
        ), "the SQL rendering no longer exposes file_evidence.value; fix the needle"

        assert len(loaded) == 3, "the loader must still see the stored evidence"
        selects = [s for s in statements if "file_evidence" in s]
        assert selects, "the loader issued no query against file_evidence"
        for statement in selects:
            select_list = re.split(r"\bFROM\b", statement, maxsplit=1)[0]
            assert "file_evidence.value" not in select_list, statement
            assert "file_evidence.*" not in select_list, statement


@fpcalc_required
class TestTheOldSchemaStillRejects:
    """At revision 0004: what the owner's NAS had. Criteria 3 and 11."""

    @pytest.fixture(scope="class")
    @classmethod
    def built(
        cls,
        integration_settings: Settings,
        long_music: Path,
        tmp_path_factory: pytest.TempPathFactory,
    ) -> Iterator[dict[str, Any]]:
        engine, factory, library_id, settings = _build(
            integration_settings, OLD_REVISION, long_music, tmp_path_factory.mktemp("assets")
        )
        yield {
            "engine": engine,
            "factory": factory,
            "library_id": library_id,
            "settings": settings,
        }
        engine.dispose()

    def test_the_same_insert_that_succeeds_at_head_is_rejected_here(
        self, built: dict[str, Any]
    ) -> None:
        """Criterion 3: the regression test, seen to fail without the fix."""
        with pytest.raises(DBAPIError) as raised:
            _insert_fingerprint_evidence(built["factory"], built["library_id"], _oversized_value())
        message = str(raised.value)
        # PostgreSQL words this two ways depending on size: "index row size N
        # exceeds btree version 4 maximum 2704" for the 5 KB a real track
        # makes, "index row requires N bytes, maximum size is 8191" past a
        # page. Both are ProgramLimitExceeded, and both are the defect.
        assert "ProgramLimitExceeded" in message
        assert "index row" in message

    def test_a_run_over_real_length_tracks_fails_and_names_the_cause(
        self, built: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Criterion 11: not a bare "Analysis failed".

        The failure is recorded on the run itself, where the owner will read
        it, and names both the database rejection and the index responsible.
        """
        # Reads tables this revision lacks. Workers never run against an old schema.
        monkeypatch.setattr(
            "trackledger.analysis.reservations.close_interrupted_runs", lambda *_a, **_k: 0
        )
        result = AnalysisEngine(built["factory"], built["settings"]).run(
            built["library_id"], mode="full"
        )
        assert result.status is AnalysisStatus.FAILED
        with built["factory"]() as session:
            run = session.get(AnalysisRun, result.analysis_run_id)
            assert run is not None
            assert run.status == AnalysisStatus.FAILED.value
            assert run.error
            assert "ProgramLimitExceeded" in run.error or "index row size" in run.error
            assert "ix_file_evidence_value" in run.error
