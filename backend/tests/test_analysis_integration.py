"""The analysis engine, end to end, against PostgreSQL and the real fixtures.

These are the tests that would have caught the three defects running the engine
actually found: quality reported incomparable inside groups whose audio is
identical by construction, pairs already proven equal being re-listed as
acoustic candidates, and short audio recorded as a failure. None of them was
visible from unit tests of the parts.

They need a real database — `FOR UPDATE SKIP LOCKED`, partial unique indexes,
`array_agg` and JSONB are all load-bearing here — and they scan the committed
fixture library first, because analysis derives everything from catalogued
revisions.

The whole fixture library is scanned once per test module and the catalogue is
reused, because a full scan of 51 files is a few seconds and doing it per test
would dominate the run. Each test that mutates decisions does so under its own
group key or cleans up after itself.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, sessionmaker

from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.analysis.engine import AnalysisEngine
from trackledger.analysis.reservations import LibraryBusyError, acquire, active_operation, release
from trackledger.analysis.review import group_members, pair_group_key
from trackledger.catalogue.scanner import Scanner
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    EdgeClassification,
    EvidenceBlock,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    GroupRelation,
    InheritanceSuggestion,
    KeeperOutcome,
    KeeperRecommendation,
    OperationKind,
)
from trackledger.persistence.catalogue import File, FileRevision, Library, ScanMode

if TYPE_CHECKING:
    from collections.abc import Iterator

    from trackledger.analysis.engine import AnalysisProgress
    from trackledger.config import Settings

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"


@pytest.fixture(scope="module")
def analysis_settings(test_database_url: str, tmp_path_factory: pytest.TempPathFactory) -> Settings:
    """Settings pointed at the fixture library and a disposable assets directory.

    The database comes from the shared ``test_database_url`` fixture, so the
    reachability probe and its skip-versus-fail decision apply here too.
    """
    from trackledger.config import load_settings

    url = test_database_url
    assets = tmp_path_factory.mktemp("assets")
    return load_settings(
        _env_file=None,
        DATABASE_URL=url,
        TRACKLEDGER_MUSIC_DIR=str(FIXTURES),
        TRACKLEDGER_ASSETS_DIR=str(assets),
        TRACKLEDGER_OWNER_PASSWORD="integration-only",
    )


@pytest.fixture(scope="module")
def analysed(analysis_settings: Settings) -> Iterator[dict[str, Any]]:
    """A scanned and analysed fixture library, built once for the module.

    Returns the library id, the session factory and the first run's result, so
    tests can assert against a real analysis rather than a constructed one.
    """
    from alembic import command as alembic_command
    from sqlalchemy import text

    from trackledger.persistence.engine import create_database_engine
    from trackledger.persistence.schema import alembic_config

    engine = create_database_engine(analysis_settings)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA public CASCADE"))
        connection.execute(text("CREATE SCHEMA public"))
    alembic_command.upgrade(
        alembic_config(analysis_settings.sqlalchemy_url.get_secret_value()), "head"
    )

    factory = sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    with factory() as session, session.begin():
        library = Library(name="Fixtures", root_path=str(FIXTURES))
        session.add(library)
        session.flush()
        library_id = library.id

    Scanner(factory, assets_dir=Path(analysis_settings.assets_dir)).scan(
        library_id, mode=ScanMode.FULL
    )
    result = AnalysisEngine(factory, analysis_settings).run(library_id, mode="full")

    yield {
        "library_id": library_id,
        "factory": factory,
        "engine": engine,
        "result": result,
        "settings": analysis_settings,
    }
    engine.dispose()


def paths_in(session: Session, group: DuplicateGroup) -> set[str]:
    return set(
        session.execute(
            select(File.relative_path)
            .join(DuplicateGroupMember, DuplicateGroupMember.file_id == File.id)
            .where(DuplicateGroupMember.group_id == group.id)
        ).scalars()
    )


def group_containing(session: Session, relation: GroupRelation, path: str) -> DuplicateGroup | None:
    for group in (
        session.execute(select(DuplicateGroup).where(DuplicateGroup.relation == relation.value))
        .scalars()
        .all()
    ):
        if any(member.endswith(path) for member in paths_in(session, group)):
            return group
    return None


def file_id_for(session: Session, path_suffix: str) -> Any:
    return session.execute(
        select(File.id).where(File.relative_path.like(f"%{path_suffix}"))
    ).scalar_one()


class TestTheRunItself:
    def test_the_run_completes_and_is_recorded(self, analysed: dict[str, Any]) -> None:
        result = analysed["result"]
        assert result.status is AnalysisStatus.COMPLETED
        assert result.progress.files_considered > 40

        with analysed["factory"]() as session:
            run = session.get(AnalysisRun, result.analysis_run_id)
            assert run is not None
            assert run.status == AnalysisStatus.COMPLETED.value
            assert run.finished_at is not None
            assert set(run.mechanisms) == {"payload", "decoded", "fingerprint", "text"}

    def test_coverage_is_claimed_complete_only_when_it_really_is(
        self, analysed: dict[str, Any]
    ) -> None:
        """Complete coverage is a claim, and this run is entitled to make it.

        Every eligible file got every mechanism it supports, no cap fired and
        no external program was missing. The *incomplete* case is asserted in
        :class:`TestCapabilityDegradation`, where a run with a missing decoder
        must report incomplete coverage however many files it did manage.
        """
        result = analysed["result"]
        assert result.progress.evidence_failed == 0
        assert result.progress.evidence_unavailable == 0
        assert result.progress.blocks_capped == 0
        assert result.progress.pairs_capped is False
        assert result.coverage_complete is True

    def test_audio_too_short_to_fingerprint_is_not_counted_as_a_failure(
        self, analysed: dict[str, Any]
    ) -> None:
        """The 0.2.5 fixtures are one- and two-second tones.

        Chromaprint cannot describe them and never will, so they are
        ``unsupported`` with the reason recorded. Counting them as failures
        would mark every run's coverage incomplete and re-attempt them for
        ever over files that are perfectly fine.
        """
        with analysed["factory"]() as session:
            reasons = list(
                session.execute(
                    select(FileEvidence.detail).where(
                        FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value,
                        FileEvidence.status == EvidenceStatus.UNSUPPORTED.value,
                    )
                ).scalars()
            )
            assert reasons, "the short 0.2.5 tone fixtures should land here"
            assert any(
                "less than Chromaprint can describe" in reason["reason"]
                or "fewer than the" in reason["reason"]
                for reason in reasons
            )

    def test_the_mount_identity_is_recorded(self, analysed: dict[str, Any]) -> None:
        """The dormant 0.2 column, populated at last.

        On a container with a real mount this records the device; on a
        developer's machine there may be no mountinfo entry, in which case
        "unknown" is recorded as unknown rather than as agreement.
        """
        with analysed["factory"]() as session:
            library = session.get(Library, analysed["library_id"])
            assert library is not None
            mount = analysed["result"].detail["mount_identity"]
            assert mount["known"] == (library.mount_identity is not None)

    def test_the_reservation_is_released_afterwards(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            assert active_operation(session, analysed["library_id"]) is None

    def test_the_capabilities_are_recorded_with_the_run(self, analysed: dict[str, Any]) -> None:
        """So a run that could not fingerprint says why, months later."""
        capabilities = analysed["result"].detail["capabilities"]
        assert {program["name"] for program in capabilities["programs"]} == {
            "ffmpeg",
            "fpcalc",
            "keyfinder-cli",
        }

    def test_coverage_excludes_superseded_revisions(self, analysed: dict[str, Any]) -> None:
        from unittest.mock import Mock

        from trackledger.api.analysis_routes import analysis_status

        with analysed["factory"]() as session:

            def covered() -> int:
                status = analysis_status(session, analysed["settings"], Mock())
                return next(
                    int(row["with_evidence"])
                    for row in status["mechanisms"]
                    if row["mechanism"] == "text"
                )

            before = covered()
            file = session.execute(
                select(File)
                .join(FileEvidence, File.current_revision_id == FileEvidence.revision_id)
                .where(FileEvidence.mechanism == "text", FileEvidence.status == "ok")
                .limit(1)
            ).scalar_one()
            file.current_revision_id = None
            session.flush()
            assert covered() == before - 1


class TestExactGrouping:
    def test_byte_identical_copies_are_one_group(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.BYTES, "01 - Identical.mp3")
            assert group is not None
            assert group.member_count == 3
            assert paths_in(session, group) == {
                "Duplicates/Exact copies/01 - Identical.mp3",
                "Duplicates/Exact copies/01 - Identical (copy).mp3",
                "Duplicates/Misleading names/dl_0049823.mp3",
            }

    def test_a_misleading_filename_is_still_grouped(self, analysed: dict[str, Any]) -> None:
        """Byte equality does not care what a file is called.

        `dl_0049823.mp3` shares no text with its two siblings, so text matching
        would never have paired it. The hash does.
        """
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.BYTES, "dl_0049823.mp3")
            assert group is not None
            assert group.member_count == 3

    def test_byte_grouping_needs_no_analysis_evidence(self, analysed: dict[str, Any]) -> None:
        """It comes from the SHA-256 the scan already recorded.

        Which is why the owner's existing 50,140-file catalogue can be grouped
        by byte equality the moment 0.3 is deployed, before anything is read.
        """
        with analysed["factory"]() as session:
            byte_groups = session.execute(
                select(func.count())
                .select_from(DuplicateGroup)
                .where(DuplicateGroup.relation == GroupRelation.BYTES.value)
            ).scalar_one()
            assert byte_groups >= 1
            assert (
                session.execute(
                    select(func.count())
                    .select_from(FileEvidence)
                    .where(FileEvidence.mechanism == "bytes")
                ).scalar_one()
                == 0
            ), "there is deliberately no 'bytes' mechanism"

    def test_unreadable_files_are_not_grouped_by_their_placeholder_hash(
        self, analysed: dict[str, Any]
    ) -> None:
        """The scanner stores sixty-four zeros for a file it could not open.

        Grouping on that would put every unreadable file in the library into
        one enormous "identical" group.
        """
        with analysed["factory"]() as session:
            placeholder = "0" * 64
            grouped = session.execute(
                select(func.count())
                .select_from(DuplicateGroup)
                .where(DuplicateGroup.shared_value == placeholder)
            ).scalar_one()
            assert grouped == 0


class TestPayloadGrouping:
    @pytest.mark.parametrize(
        ("suffix", "relation_domain"),
        [
            (".mp3", "mp3-frames:v1:mp3"),
            (".flac", "flac-frames:v1:flac"),
            (".m4a", "mp4-samples:v1:aac"),
        ],
    )
    def test_the_same_audio_with_different_tags_groups_per_container(
        self, analysed: dict[str, Any], suffix: str, relation_domain: str
    ) -> None:
        with analysed["factory"]() as session:
            group = session.execute(
                select(DuplicateGroup).where(
                    DuplicateGroup.relation == GroupRelation.PAYLOAD.value,
                    DuplicateGroup.comparison_domain == relation_domain,
                )
            ).scalars()
            matching = [
                found
                for found in group
                if paths_in(session, found)
                == {
                    f"Duplicates/Same audio different tags/album-edition{suffix}",
                    f"Duplicates/Same audio different tags/single-edition{suffix}",
                }
            ]
            assert len(matching) == 1

    def test_payload_groups_never_mix_codecs(self, analysed: dict[str, Any]) -> None:
        """Comparability is in the key, so this cannot happen by construction.

        Asserted anyway, because "cannot happen by construction" is a claim
        about code that changes.
        """
        with analysed["factory"]() as session:
            for group in (
                session.execute(
                    select(DuplicateGroup).where(
                        DuplicateGroup.relation == GroupRelation.PAYLOAD.value
                    )
                )
                .scalars()
                .all()
            ):
                codecs = set(
                    session.execute(
                        select(FileRevision.audio_codec)
                        .join(
                            DuplicateGroupMember,
                            DuplicateGroupMember.revision_id == FileRevision.id,
                        )
                        .where(DuplicateGroupMember.group_id == group.id)
                    ).scalars()
                )
                assert len(codecs) == 1, f"{group.group_key} mixes {codecs}"

    def test_the_group_key_carries_the_algorithm_version(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            keys = list(
                session.execute(
                    select(DuplicateGroup.group_key).where(
                        DuplicateGroup.relation == GroupRelation.PAYLOAD.value
                    )
                ).scalars()
            )
            assert keys
            assert all(":v1:" in key for key in keys)


class TestDecodedGrouping:
    def test_flac_and_alac_of_the_same_pcm_group_together(self, analysed: dict[str, Any]) -> None:
        """The case decoded comparison exists for.

        Different containers, different stored bytes, identical samples. No
        payload hash can see this and no byte hash can either.
        """
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.DECODED, "as-flac.flac")
            assert group is not None
            assert paths_in(session, group) == {
                "Duplicates/Same PCM across containers/as-flac.flac",
                "Duplicates/Same PCM across containers/as-alac.m4a",
            }

    def test_the_domain_records_the_decode_conditions(self, analysed: dict[str, Any]) -> None:
        """Sample format, rate and channels, so two digests are comparable."""
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.DECODED, "as-flac.flac")
            assert group is not None
            assert group.comparison_domain.startswith("ffmpeg-pcm:v1:s32le:")

    def test_lossy_files_have_no_decoded_evidence(self, analysed: dict[str, Any]) -> None:
        """ADR-0017: computed for lossless codecs only, with the reason recorded."""
        with analysed["factory"]() as session:
            rows = session.execute(
                select(FileRevision.audio_codec, FileEvidence.status, FileEvidence.detail)
                .join(FileRevision, FileRevision.id == FileEvidence.revision_id)
                .where(FileEvidence.mechanism == EvidenceMechanism.DECODED.value)
            ).all()
            assert rows
            for codec, status, detail in rows:
                if codec in {"mp3", "aac"}:
                    assert status == EvidenceStatus.UNSUPPORTED.value
                    assert "lossy" in detail["reason"]
                elif codec in {"flac", "alac"}:
                    assert status == EvidenceStatus.OK.value


class TestCandidatePairs:
    def test_a_re_encode_is_a_probable_recording(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            edge = self._edge_between(session, "Re-encoded/source.flac", "Re-encoded/at-64.mp3")
            assert edge is not None
            assert edge.classification == EdgeClassification.PROBABLE_RECORDING.value
            assert edge.evidence["duration_corroborates"] is True
            assert edge.evidence["coverage"] >= 0.8

    def test_a_radio_edit_is_related_and_not_established(self, analysed: dict[str, Any]) -> None:
        """The case the coverage definition exists for.

        The edit matches the opening of the mix almost perfectly. Measured
        against the longer fingerprint its coverage is about half, and its
        duration does not corroborate — so it is related, not the same.
        """
        with analysed["factory"]() as session:
            edge = self._edge_between(
                session, "Versions/Extended Mix.flac", "Versions/Radio Edit.flac"
            )
            assert edge is not None
            assert edge.classification == EdgeClassification.RELATED_CANDIDATE.value
            assert edge.evidence["coverage"] < 0.8
            assert edge.evidence["duration_corroborates"] is False

    def test_the_chain_is_two_edges_and_not_a_group_of_three(
        self, analysed: dict[str, Any]
    ) -> None:
        """A~B~C where A and C share nothing. The PRD asks for this by name.

        B resembles A and B resembles C. If fuzzy edges were merged
        transitively, all three would be one group and the review would invite
        the owner to discard two files that are not copies of each other.
        """
        with analysed["factory"]() as session:
            a_b = self._edge_between(
                session, "Chain/A - only master.flac", "Chain/B - shared intro.flac"
            )
            b_c = self._edge_between(
                session, "Chain/B - shared intro.flac", "Chain/C - only alt.flac"
            )
            a_c = self._edge_between(
                session, "Chain/A - only master.flac", "Chain/C - only alt.flac"
            )
            assert a_b is not None, "B must relate to A"
            assert b_c is not None, "B must relate to C"
            assert a_c is None, "A and C must not be related at all"

            for edge in (a_b, b_c):
                assert edge.classification != EdgeClassification.PROBABLE_RECORDING.value

            # And no group contains any two of them.
            for group in session.execute(select(DuplicateGroup)).scalars().all():
                members = paths_in(session, group)
                assert len({path for path in members if "/Chain/" in path}) <= 1

    def test_the_same_title_on_different_recordings_is_text_only(
        self, analysed: dict[str, Any]
    ) -> None:
        """Identical tags, unrelated audio. Text must never raise it higher."""
        with analysed["factory"]() as session:
            edges = self._edges_between(
                session,
                "Same title different recording/version-one.mp3",
                "Same title different recording/version-two.mp3",
            )
            assert edges, "identical tags must at least generate a candidate"
            assert {edge.method for edge in edges} == {EvidenceMechanism.TEXT.value}
            assert all(
                edge.classification == EdgeClassification.TEXT_CANDIDATE.value for edge in edges
            )

    def test_pairs_already_in_an_equality_group_are_not_re_listed(
        self, analysed: dict[str, Any]
    ) -> None:
        """One relationship, several kinds of evidence — not several lists.

        The two files with the same payload also fingerprint identically. If
        both were recorded, the review would ask the same question twice and
        the counts would imply two removable copies where there is one.
        """
        with analysed["factory"]() as session:
            edges = self._edges_between(
                session,
                "Same audio different tags/album-edition.flac",
                "Same audio different tags/single-edition.flac",
            )
            assert edges == []

            skipped = analysed["result"].detail["pairs_already_established"]
            assert sum(skipped.values()) > 0

    def test_every_edge_is_canonically_ordered(self, analysed: dict[str, Any]) -> None:
        """So a pair has one row whichever way round it was discovered."""
        with analysed["factory"]() as session:
            for edge in session.execute(select(DuplicateEdge)).scalars().all():
                assert str(edge.revision_a_id) < str(edge.revision_b_id)

    def test_every_edge_carries_its_thresholds(self, analysed: dict[str, Any]) -> None:
        """A classification without the thresholds that produced it is unreadable."""
        with analysed["factory"]() as session:
            for edge in session.execute(select(DuplicateEdge)).scalars().all():
                assert edge.evidence.get("thresholds")
                assert edge.config_hash

    @staticmethod
    def _edges_between(session: Session, first: str, second: str) -> list[DuplicateEdge]:
        a = file_id_for(session, first)
        b = file_id_for(session, second)
        return list(
            session.execute(
                select(DuplicateEdge).where(
                    ((DuplicateEdge.file_a_id == a) & (DuplicateEdge.file_b_id == b))
                    | ((DuplicateEdge.file_a_id == b) & (DuplicateEdge.file_b_id == a))
                )
            ).scalars()
        )

    @classmethod
    def _edge_between(cls, session: Session, first: str, second: str) -> DuplicateEdge | None:
        edges = cls._edges_between(session, first, second)
        fingerprints = [
            edge for edge in edges if edge.method == EvidenceMechanism.FINGERPRINT.value
        ]
        return fingerprints[0] if fingerprints else None


class TestKeeperRecommendations:
    def test_every_group_has_a_recommendation(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            groups = set(session.execute(select(DuplicateGroup.group_key)).scalars())
            recommended = set(session.execute(select(KeeperRecommendation.group_key)).scalars())
            assert groups <= recommended

    def test_an_equality_group_resolves_rather_than_stalling_on_bitrates(
        self, analysed: dict[str, Any]
    ) -> None:
        """The AAC pair that used to come back unresolved.

        Both files have the same payload hash, so their audio is identical —
        and an AAC bitrate is a container claim that cannot be compared. The
        group must resolve on metadata, not stall on a number.
        """
        with analysed["factory"]() as session:
            group = session.execute(
                select(DuplicateGroup).where(
                    DuplicateGroup.comparison_domain == "mp4-samples:v1:aac"
                )
            ).scalar_one()
            recommendation = session.execute(
                select(KeeperRecommendation).where(
                    KeeperRecommendation.group_key == group.group_key
                )
            ).scalar_one()
            assert recommendation.outcome == KeeperOutcome.RECOMMENDED.value

    def test_the_better_tagged_copy_wins_when_the_audio_is_identical(
        self, analysed: dict[str, Any]
    ) -> None:
        """Three byte-identical copies in different release contexts."""
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.PAYLOAD, "from-the-album.mp3")
            assert group is not None
            recommendation = session.execute(
                select(KeeperRecommendation).where(
                    KeeperRecommendation.group_key == group.group_key
                )
            ).scalar_one()
            keeper = session.execute(
                select(File.relative_path).where(File.id == recommendation.recommended_file_id)
            ).scalar_one()
            assert keeper.endswith("from-the-album.mp3")
            # The album copy and the compilation copy carry the *same number* of
            # populated fields — both have title, artist, album, album artist,
            # track and year — so metadata ties and artwork decides. Which is
            # the right answer: the album copy is the one with the cover.
            assert recommendation.reason_code == "artwork_quality"

    def test_every_recommendation_explains_itself(self, analysed: dict[str, Any]) -> None:
        with analysed["factory"]() as session:
            for row in session.execute(select(KeeperRecommendation)).scalars().all():
                assert row.explanation.get("summary")
                assert row.reason_code


class TestInheritanceSuggestions:
    def test_an_untagged_copy_offers_its_siblings_nothing_and_receives_plenty(
        self, analysed: dict[str, Any]
    ) -> None:
        """The compilation family: one fully tagged, one compilation, one bare."""
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.PAYLOAD, "from-the-album.mp3")
            assert group is not None
            suggestions = (
                session.execute(
                    select(InheritanceSuggestion).where(
                        InheritanceSuggestion.group_key == group.group_key
                    )
                )
                .scalars()
                .all()
            )
            assert suggestions, "the keeper is missing values its siblings have"

    def test_a_competing_album_is_a_conflict_and_not_a_merge(
        self, analysed: dict[str, Any]
    ) -> None:
        """DUP-08: preserve the keeper's valid album, review the competing one.

        The compilation copy's album is correct for the compilation and wrong
        for the album copy. Filling it in would corrupt the keeper.
        """
        with analysed["factory"]() as session:
            group = group_containing(session, GroupRelation.PAYLOAD, "from-the-album.mp3")
            assert group is not None
            album = session.execute(
                select(InheritanceSuggestion).where(
                    InheritanceSuggestion.group_key == group.group_key,
                    InheritanceSuggestion.field == "album",
                )
            ).scalar_one_or_none()
            assert album is not None
            assert album.conflict is True
            assert any(
                entry["value"] == "Massive Hits Volume 4" for entry in album.conflicting_values
            )

    def test_suggestions_start_as_proposed_and_nothing_is_written(
        self, analysed: dict[str, Any]
    ) -> None:
        with analysed["factory"]() as session:
            intents = set(session.execute(select(InheritanceSuggestion.intent)).scalars())
            assert intents <= {"proposed"}


class TestIncrementalReuse:
    def test_a_second_run_computes_nothing_new(self, analysed: dict[str, Any]) -> None:
        """Incremental analysis is the normal path, not an optimisation.

        A library that has not changed must cost nothing to re-analyse, or the
        owner will not re-run it after adding ten files.
        """
        engine = AnalysisEngine(analysed["factory"], analysed["settings"])
        second = engine.run(analysed["library_id"], mode="incremental")
        assert second.status is AnalysisStatus.COMPLETED
        assert second.progress.evidence_computed == 0
        assert second.progress.evidence_reused > 0

    def test_reused_evidence_and_pairs_checkpoint_before_stage_end(
        self, analysed: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from itertools import count
        from types import SimpleNamespace

        # Advance only the analysis clock. The database lease still uses real time.
        ticks = count(step=analysed["settings"].job_lease_seconds / 2)
        monkeypatch.setattr(
            "trackledger.analysis.engine.time", SimpleNamespace(monotonic=ticks.__next__)
        )
        checkpoints: dict[str, set[int]] = {}

        def report(progress: AnalysisProgress) -> None:
            checkpoints.setdefault(progress.stage, set()).add(progress.current)

        engine = AnalysisEngine(analysed["factory"], analysed["settings"], on_progress=report)
        result = engine.run(analysed["library_id"], mode="incremental")
        assert result.status is AnalysisStatus.COMPLETED
        for stage in ("text evidence", "text candidates"):
            # The initial and final checkpoints alone would leave a long run unprotected.
            assert len(checkpoints[stage]) > 2

    def test_a_second_run_records_no_duplicate_evidence_rows(
        self, analysed: dict[str, Any]
    ) -> None:
        with analysed["factory"]() as session:
            duplicated = session.execute(
                select(func.count()).select_from(
                    select(FileEvidence.revision_id, FileEvidence.mechanism)
                    .group_by(FileEvidence.revision_id, FileEvidence.mechanism)
                    .having(func.count() > 1)
                    .subquery()
                )
            ).scalar_one()
            assert duplicated == 0

    def test_a_changed_algorithm_version_invalidates_only_its_own_mechanism(
        self, analysed: dict[str, Any]
    ) -> None:
        """A payload rule improving must not invalidate fingerprints.

        Simulated by rewriting the stored version, which is exactly what a
        version bump looks like to the reuse check.
        """
        factory = analysed["factory"]
        with factory() as session, session.begin():
            session.execute(
                update(FileEvidence)
                .where(FileEvidence.mechanism == EvidenceMechanism.PAYLOAD.value)
                .values(algorithm_version="v0")
            )
            fingerprints_before = session.execute(
                select(func.count())
                .select_from(FileEvidence)
                .where(FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value)
            ).scalar_one()

        result = AnalysisEngine(factory, analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        assert result.progress.evidence_computed > 0

        with factory() as session:
            stale = session.execute(
                select(func.count())
                .select_from(FileEvidence)
                .where(
                    FileEvidence.mechanism == EvidenceMechanism.PAYLOAD.value,
                    FileEvidence.algorithm_version == "v0",
                )
            ).scalar_one()
            assert stale == 0, "every payload row should have been recomputed"
            fingerprints_after = session.execute(
                select(func.count())
                .select_from(FileEvidence)
                .where(FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value)
            ).scalar_one()
            assert fingerprints_after == fingerprints_before

    def test_blocking_keys_are_replaced_rather_than_accumulated(
        self, analysed: dict[str, Any]
    ) -> None:
        with analysed["factory"]() as session:
            duplicated = session.execute(
                select(func.count()).select_from(
                    select(
                        EvidenceBlock.revision_id,
                        EvidenceBlock.block_kind,
                        EvidenceBlock.block_key,
                    )
                    .group_by(
                        EvidenceBlock.revision_id,
                        EvidenceBlock.block_kind,
                        EvidenceBlock.block_key,
                    )
                    .having(func.count() > 1)
                    .subquery()
                )
            ).scalar_one()
            assert duplicated == 0


class TestCancellation:
    def test_a_run_that_is_asked_to_stop_stops_and_says_so(self, analysed: dict[str, Any]) -> None:
        """Cancellation at a safe item boundary, through a real run.

        Previously tested only at the queue boundary; this stops an analysis
        part-way and asserts the catalogue is left consistent.
        """
        stop_after: list[int] = []

        def should_stop() -> bool:
            stop_after.append(1)
            return len(stop_after) > 5

        engine = AnalysisEngine(analysed["factory"], analysed["settings"], should_stop=should_stop)
        result = engine.run(analysed["library_id"], mode="full")
        assert result.status is AnalysisStatus.CANCELLED
        assert result.coverage_complete is False

        with analysed["factory"]() as session:
            run = session.get(AnalysisRun, result.analysis_run_id)
            assert run is not None
            assert run.status == AnalysisStatus.CANCELLED.value
            # And the reservation is given up, so the next run is not blocked.
            assert active_operation(session, analysed["library_id"]) is None

    def test_the_library_is_analysable_again_after_a_cancellation(
        self, analysed: dict[str, Any]
    ) -> None:
        result = AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        assert result.status is AnalysisStatus.COMPLETED


class TestReservations:
    def test_two_operations_cannot_hold_one_library(self, analysed: dict[str, Any]) -> None:
        """The partial unique index decides, not a check-then-act count."""
        factory = analysed["factory"]
        with factory() as session, session.begin():
            held = acquire(session, analysed["library_id"], OperationKind.SCAN, lease_seconds=300)
        try:
            with factory() as session, session.begin(), pytest.raises(LibraryBusyError):
                acquire(
                    session,
                    analysed["library_id"],
                    OperationKind.ANALYSIS,
                    lease_seconds=300,
                )
        finally:
            with factory() as session, session.begin():
                release(session, held)

    def test_analysis_refuses_to_start_while_a_scan_holds_the_library(
        self, analysed: dict[str, Any]
    ) -> None:
        """The hazard the reservation exists for: a scan rewriting revisions."""
        factory = analysed["factory"]
        with factory() as session, session.begin():
            held = acquire(session, analysed["library_id"], OperationKind.SCAN, lease_seconds=300)
        try:
            # The engine's own acquisition raises, which the run records as a
            # failure rather than letting it escape — so the owner sees "a scan
            # is already running" on the Jobs page instead of a stack trace.
            with pytest.raises(LibraryBusyError):
                AnalysisEngine(factory, analysed["settings"]).run(
                    analysed["library_id"], mode="incremental"
                )
        finally:
            with factory() as session, session.begin():
                release(session, held)

    def test_a_reservation_with_no_job_is_reclaimed(self, analysed: dict[str, Any]) -> None:
        """A row left by a killed container must not block the owner for ever."""
        factory = analysed["factory"]
        with factory() as session, session.begin():
            acquire(session, analysed["library_id"], OperationKind.SCAN)
        with factory() as session, session.begin():
            from trackledger.analysis.reservations import reclaim_stale

            assert reclaim_stale(session) >= 1
            assert active_operation(session, analysed["library_id"]) is None


class TestReadOnlySafety:
    def test_the_fixture_library_is_byte_identical_after_analysis(
        self, analysed: dict[str, Any]
    ) -> None:
        """The invariant the whole release rests on.

        The module fixture has already run a full scan and several full
        analyses over this library by the time this executes, including
        decoding every lossless file and fingerprinting every readable one.
        """
        import hashlib
        import subprocess

        digests = {}
        for path in sorted(FIXTURES.rglob("*")):
            if path.is_file():
                digests[path] = hashlib.sha256(path.read_bytes()).hexdigest()

        AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="full"
        )

        changed = [
            str(path.relative_to(FIXTURES))
            for path, digest in digests.items()
            if hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ]
        assert changed == [], f"analysis modified {changed}"
        del subprocess

    def test_no_new_file_appeared_in_the_library(self, analysed: dict[str, Any]) -> None:
        """Artwork and temporary files go to the assets mount, never the library."""
        before = {path for path in FIXTURES.rglob("*") if path.is_file()}
        AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        after = {path for path in FIXTURES.rglob("*") if path.is_file()}
        assert after == before


class TestCapabilityDegradation:
    def test_transient_probe_failure_expires(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from types import SimpleNamespace
        from unittest.mock import Mock

        from trackledger.analysis import capabilities

        clock = Mock(return_value=0.0)
        probe = Mock(
            side_effect=[
                capabilities.ExternalProgramTimeoutError("slow startup"),
                (b"fpcalc version 1", ""),
                (b"", ""),
                (b"ffmpeg version 7", ""),
                (b"fpcalc version 1", ""),
                (b"", ""),
            ]
        )
        monkeypatch.setattr(capabilities, "time", SimpleNamespace(monotonic=clock))
        monkeypatch.setattr("trackledger.analysis.capabilities.shutil.which", lambda path: path)
        monkeypatch.setattr(capabilities, "run_bounded", probe)
        paths = ("retry-test-ffmpeg", "retry-test-fpcalc")
        assert not capability_report(*paths).ffmpeg.is_available
        assert not capability_report(*paths).ffmpeg.is_available
        clock.return_value = 61.0
        assert capability_report(*paths).ffmpeg.is_available
        clock.return_value = 3600.0
        assert capability_report(*paths).ffmpeg.is_available
        assert probe.call_count == 6

    def test_a_missing_decoder_is_reported_not_fatal(self, analysed: dict[str, Any]) -> None:
        """ADR-0016's central requirement, exercised rather than asserted.

        An analysis configured with a program that does not exist must complete,
        record the mechanisms it could not run as unavailable with the reason,
        and leave every other kind of evidence intact.
        """
        from trackledger.analysis.capabilities import clear_capability_cache
        from trackledger.config import load_settings

        # Clear the evidence those mechanisms produced first. Losing FFmpeg
        # must not erase evidence already obtained — that is correct, and it
        # is why this has to start from nothing to exercise the path at all.
        with analysed["factory"]() as session, session.begin():
            session.execute(
                delete(FileEvidence).where(
                    FileEvidence.mechanism.in_(
                        [
                            EvidenceMechanism.DECODED.value,
                            EvidenceMechanism.FINGERPRINT.value,
                        ]
                    )
                )
            )

        clear_capability_cache()
        settings = load_settings(
            _env_file=None,
            DATABASE_URL=analysed["settings"].sqlalchemy_url.get_secret_value(),
            TRACKLEDGER_MUSIC_DIR=str(FIXTURES),
            TRACKLEDGER_ASSETS_DIR=str(analysed["settings"].assets_dir),
            TRACKLEDGER_OWNER_PASSWORD="integration-only",
            TRACKLEDGER_FFMPEG_PATH="no-such-ffmpeg-program",
            TRACKLEDGER_FPCALC_PATH="no-such-fpcalc-program",
        )
        try:
            result = AnalysisEngine(analysed["factory"], settings).run(
                analysed["library_id"], mode="full"
            )
            assert result.status is AnalysisStatus.COMPLETED
            assert result.progress.evidence_unavailable > 0
            assert result.coverage_complete is False

            with analysed["factory"]() as session:
                reasons = list(
                    session.execute(
                        select(FileEvidence.detail).where(
                            FileEvidence.status == EvidenceStatus.UNAVAILABLE.value
                        )
                    ).scalars()
                )
            assert reasons
            assert any("not installed" in reason["reason"] for reason in reasons)

            report = capability_report("no-such-ffmpeg-program", "no-such-fpcalc-program")
            assert not report.available(Capability.DECODE_AUDIO)
            assert "Every other kind of evidence is unaffected" in report.reason_unavailable(
                Capability.DECODE_AUDIO
            )
        finally:
            clear_capability_cache()

    def test_payload_and_text_evidence_survive_without_any_external_program(
        self, analysed: dict[str, Any]
    ) -> None:
        with analysed["factory"]() as session:
            for mechanism in (EvidenceMechanism.PAYLOAD, EvidenceMechanism.TEXT):
                usable = session.execute(
                    select(func.count())
                    .select_from(FileEvidence)
                    .where(
                        FileEvidence.mechanism == mechanism.value,
                        FileEvidence.status == EvidenceStatus.OK.value,
                    )
                ).scalar_one()
                assert usable > 0, mechanism.value


class TestGroupResolution:
    def test_a_confirmed_pair_resolves_as_a_review_group(self, analysed: dict[str, Any]) -> None:
        """Pair keys and equality-group keys share one address space."""
        with analysed["factory"]() as session:
            edge = session.execute(
                select(DuplicateEdge)
                .where(DuplicateEdge.method == EvidenceMechanism.FINGERPRINT.value)
                .limit(1)
            ).scalar_one()
            key = pair_group_key(edge.revision_a_id, edge.revision_b_id)
            members = group_members(session, analysed["library_id"], key)
            assert len(members) == 2

    def test_a_group_whose_members_vanish_is_removed_on_the_next_run(
        self, analysed: dict[str, Any]
    ) -> None:
        """Groups are reconciled, not accumulated."""
        factory = analysed["factory"]
        with factory() as session, session.begin():
            group = (
                session.execute(
                    select(DuplicateGroup).where(
                        DuplicateGroup.relation == GroupRelation.PAYLOAD.value
                    )
                )
                .scalars()
                .first()
            )
            assert group is not None
            orphan_key = "payload:mp3-frames:v1:mp3:" + "f" * 64
            session.add(
                DuplicateGroup(
                    library_id=analysed["library_id"],
                    group_key=orphan_key,
                    relation=GroupRelation.PAYLOAD.value,
                    relation_version="v1",
                    comparison_domain="mp3-frames:v1:mp3",
                    shared_value="f" * 64,
                    member_count=2,
                )
            )

        AnalysisEngine(factory, analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        with factory() as session:
            assert (
                session.execute(
                    select(func.count())
                    .select_from(DuplicateGroup)
                    .where(DuplicateGroup.group_key == orphan_key)
                ).scalar_one()
                == 0
            )


def test_evidence_cascades_when_a_revision_is_deleted(analysed: dict[str, Any]) -> None:
    """Evidence describes an observation and must not outlive it.

    Not a hypothetical: `file_revision` cascades from `file`, which cascades
    from `library`, so a library removed in a later release would otherwise
    leave evidence pointing at nothing.
    """
    factory = analysed["factory"]
    with factory() as session, session.begin():
        revision_id = session.execute(select(FileEvidence.revision_id).limit(1)).scalar_one()
        session.execute(delete(FileRevision).where(FileRevision.id == revision_id))
    with factory() as session:
        assert (
            session.execute(
                select(func.count())
                .select_from(FileEvidence)
                .where(FileEvidence.revision_id == revision_id)
            ).scalar_one()
            == 0
        )


class TestFullVersusIncremental:
    """What "full" promises, and what "incremental" promises.

    The two have to differ in a way an owner can rely on. A full reanalysis
    that skipped everything looking current would be an incremental run with a
    different name — which is what it was until the release gate caught it: a
    full run over an already-analysed library computed nothing at all.
    """

    def test_a_full_run_recomputes_everything(self, analysed: dict[str, Any]) -> None:
        result = AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="full"
        )
        assert result.status is AnalysisStatus.COMPLETED
        assert result.progress.evidence_reused == 0, "full means full"
        assert result.progress.evidence_computed > 0

    def test_an_incremental_run_immediately_afterwards_computes_nothing(
        self, analysed: dict[str, Any]
    ) -> None:
        AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="full"
        )
        second = AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        assert second.progress.evidence_computed == 0
        assert second.progress.evidence_reused > 0

    def test_installing_a_missing_program_needs_no_full_reanalysis(
        self, analysed: dict[str, Any]
    ) -> None:
        """``unavailable`` describes the deployment, so it is always retried.

        An owner who installs FFmpeg should get decoded evidence on their next
        ordinary run, not have to know that a full reanalysis is required.
        """
        factory = analysed["factory"]
        with factory() as session, session.begin():
            session.execute(
                update(FileEvidence)
                .where(FileEvidence.mechanism == EvidenceMechanism.DECODED.value)
                .values(status=EvidenceStatus.UNAVAILABLE.value, value=None)
            )

        result = AnalysisEngine(factory, analysed["settings"]).run(
            analysed["library_id"], mode="incremental"
        )
        assert result.progress.evidence_computed > 0
        with factory() as session:
            remaining = session.execute(
                select(func.count())
                .select_from(FileEvidence)
                .where(
                    FileEvidence.mechanism == EvidenceMechanism.DECODED.value,
                    FileEvidence.status == EvidenceStatus.UNAVAILABLE.value,
                )
            ).scalar_one()
            assert remaining == 0


class TestOversizedCandidateBlock:
    """A block bigger than the cap is skipped, counted, and never reported as covered.

    Comparing every pair in a block of thousands identically titled files is the
    quadratic blow-up the cap exists to prevent. Skipping must not be silent: the
    run has to say it did not look.
    """

    def test_a_block_over_the_cap_is_counted_and_coverage_is_not_claimed(
        self, analysed: dict[str, Any]
    ) -> None:
        capped = analysed["settings"].model_copy(update={"analysis_max_block_size": 1})
        result = AnalysisEngine(analysed["factory"], capped).run(
            analysed["library_id"], mode="full"
        )

        assert result.status is AnalysisStatus.COMPLETED
        assert result.progress.blocks_capped > 0, "the fixture library has blocks of two or more"
        assert result.coverage_complete is False

    def test_the_uncapped_run_afterwards_claims_coverage_again(
        self, analysed: dict[str, Any]
    ) -> None:
        result = AnalysisEngine(analysed["factory"], analysed["settings"]).run(
            analysed["library_id"], mode="full"
        )
        assert result.progress.blocks_capped == 0
        assert result.coverage_complete is True
