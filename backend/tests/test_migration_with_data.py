"""Migrations against a database that holds data, not an empty schema.

The round-trip tests upgrade, downgrade and upgrade an empty database. Two things
only show up with rows present: the 0005 downgrade, which is designed to refuse
once fingerprint evidence exists (ADR-0025), and a library row created by an
earlier schema version being reconciled by the current code.
"""

from __future__ import annotations

import shutil
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from alembic import command as alembic_command
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from tests.planning_catalogue import pair_of_copies
from tests.test_batches import approve_everything
from tests.test_declined_values import IMAGE, art, hears
from tests.test_planning_tidying import (
    accepted,
    chosen_album,
    counted,
    current,
    tidying,
    typed,
)
from trackledger.analysis.declines import declined_for
from trackledger.analysis.reservations import acquire, release
from trackledger.catalogue.scanner import Scanner
from trackledger.config import load_settings
from trackledger.enrichment import answers
from trackledger.enrichment.answers import lock, type_value
from trackledger.enrichment.results import album_counts
from trackledger.jobs import queue
from trackledger.persistence.analysis import (
    DeclinedValue,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    InheritanceSuggestion,
    OperationKind,
)
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileRevision,
    Library,
    ScanMode,
)
from trackledger.persistence.enrichment import (
    MetadataDecision,
    MetadataLookupItem,
    ReleaseCover,
)
from trackledger.persistence.library import ensure_library
from trackledger.persistence.models import Job
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ArtistMapping,
    Batch,
    DecisionVerb,
    Verdict,
)
from trackledger.persistence.schema import alembic_config, current_revision, expected_head
from trackledger.planning.batches import assemble
from trackledger.planning.decisions import confirm_preview, create_preview, decide
from trackledger.planning.policies import ensure_policies, save_template
from trackledger.planning.previews import create_preview as create_preview_of_paths
from trackledger.planning.rules import default_template

if TYPE_CHECKING:
    from alembic.config import Config
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

_FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"


def _mp3() -> Path:
    for candidate in sorted(_FIXTURES.rglob("*.mp3")):
        if "_quarantine" not in candidate.parts and "malformed" not in candidate.name:
            return candidate
    pytest.skip("no usable fixture MP3")


def _wait_for_older_snapshots(engine: Engine) -> None:
    """CREATE INDEX includes a deleted row that an older snapshot might still see.

    That is any snapshot taken in this database before the delete, such as
    autovacuum's, and any new one while a transaction older than the delete is
    open anywhere on the server.
    """
    deadline = time.monotonic() + 60
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        after = connection.execute(text("SELECT pg_current_xact_id()::text")).scalar_one()
        while not connection.execute(
            text(
                "SELECT pg_snapshot_xmin(pg_current_snapshot()) > CAST(:after AS xid8) "
                "AND NOT EXISTS (SELECT FROM pg_stat_activity "
                "WHERE datname = current_database() AND pid <> pg_backend_pid() "
                "AND age(backend_xmin) >= age(CAST(CAST(:after AS xid8) AS xid)))"
            ),
            {"after": after},
        ).scalar_one():
            assert time.monotonic() < deadline, "an older transaction stayed open on the server"
            time.sleep(0.1)


class TestDowngradeRefusesWhileFingerprintsExist:
    @pytest.fixture
    def populated(
        self, migrated_engine: Engine, test_database_url: str, tmp_path: Path
    ) -> tuple[Config, sessionmaker[Session]]:
        music = tmp_path / "music"
        music.mkdir()
        shutil.copy(_mp3(), music / "a.mp3")
        (tmp_path / "assets").mkdir()
        factory = sessionmaker(migrated_engine, expire_on_commit=False)
        with factory() as session, session.begin():
            library = Library(name="L", root_path=str(music))
            session.add(library)
            session.flush()
            library_id = library.id
        Scanner(factory, assets_dir=tmp_path / "assets").scan(library_id, mode=ScanMode.FULL)
        with factory() as session, session.begin():
            revision = session.execute(select(FileRevision)).scalars().first()
            assert revision is not None
            session.add(
                FileEvidence(
                    library_id=library_id,
                    file_id=revision.file_id,
                    revision_id=revision.id,
                    mechanism=EvidenceMechanism.FINGERPRINT.value,
                    status=EvidenceStatus.OK.value,
                    value=",".join(
                        str(n * 2654435761 % 4294967296) for n in range(1, 900)
                    ),  # incompressible, past the btree limit
                    comparison_domain="chromaprint:v1:algorithm2",
                    algorithm="chromaprint",
                    algorithm_version="test",
                    config_hash="0" * 64,
                    detail={},
                )
            )
        return alembic_config(test_database_url), factory

    def test_the_downgrade_stops_and_leaves_everything_as_it_was(
        self, populated: tuple[Config, sessionmaker[Session]], migrated_engine: Engine
    ) -> None:
        config, factory = populated
        with pytest.raises(DBAPIError):
            alembic_command.downgrade(config, "0004")

        # One transaction: the steps before the failing one were undone with it.
        assert current_revision(migrated_engine) == expected_head()
        with factory() as session:
            rows = session.execute(select(FileEvidence.value)).scalars().all()
        assert len(rows) == 1
        assert rows[0] is not None
        assert len(rows[0]) > 2704

    def test_the_documented_remedy_lets_it_proceed_and_the_upgrade_returns(
        self, populated: tuple[Config, sessionmaker[Session]], migrated_engine: Engine
    ) -> None:
        config, factory = populated
        with factory() as session, session.begin():
            session.execute(text("DELETE FROM file_evidence WHERE mechanism = 'fingerprint'"))
        _wait_for_older_snapshots(migrated_engine)
        alembic_command.downgrade(config, "0004")
        assert current_revision(migrated_engine) == "0004"
        alembic_command.upgrade(config, "head")
        assert current_revision(migrated_engine) == expected_head()


class TestDowngradeAfterASimulation:
    def test_a_simulation_reservation_does_not_block_the_downgrade(
        self, migrated_engine: Engine, test_database_url: str
    ) -> None:
        """The narrower CHECK cannot be restored over a row it forbids."""
        config = alembic_config(test_database_url)
        with migrated_engine.begin() as connection:
            library_id = connection.execute(
                text(
                    "INSERT INTO library (id, name, root_path) "
                    "VALUES (gen_random_uuid(), 'L', '/music') RETURNING id"
                )
            ).scalar_one()
        with sessionmaker(migrated_engine).begin() as session:
            held = acquire(session, library_id, OperationKind.SIMULATION, lease_seconds=60)
            release(session, held)

        alembic_command.downgrade(config, "0008")
        alembic_command.upgrade(config, "head")

        assert current_revision(migrated_engine) == expected_head()


class TestDowngradeAfterDecisions:
    def test_the_decisions_go_and_the_proposals_stay(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        config = alembic_config(test_database_url)
        with catalogue.factory.begin() as session:
            preview = create_preview(
                session,
                catalogue.library_id,
                verb=DecisionVerb.APPROVE,
                action_type="quarantine_file",
                evidence_classes=["payload"],
            )
            confirm_preview(session, catalogue.library_id, preview.id, 1)
        before = catalogue.published()

        alembic_command.downgrade(config, "0009")
        alembic_command.upgrade(config, "head")

        assert current_revision(catalogue.engine) == expected_head()
        assert catalogue.published() == before
        with catalogue.factory() as session:
            assert session.scalars(select(ActionDecision)).all() == []


class TestDowngradeAfterABatch:
    def test_the_batch_goes_and_the_approvals_stay(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        (action_id,) = catalogue.current().values()
        with catalogue.factory.begin() as session:
            decide(session, catalogue.library_id, action_id, Verdict.APPROVED)
            assemble(session, catalogue.library_id)
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0010")
        alembic_command.upgrade(config, "head")

        assert current_revision(catalogue.engine) == expected_head()
        with catalogue.factory() as session:
            assert session.scalars(select(Batch)).all() == []
            assert session.scalars(select(ActionDecision.action_id)).all() == [action_id]


class TestDowngradeAfterATypedValue:
    def test_its_approved_proposal_and_batch_go_and_the_rest_stay(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        keeper_revision, _ = pair_of_copies(catalogue)
        with catalogue.factory.begin() as session:
            file_id = session.get_one(FileRevision, keeper_revision).file_id
            type_value(session, catalogue.library_id, file_id, keeper_revision, "genre", "Dub")
        catalogue.run()
        copied = {ident for facet, ident in catalogue.current().items() if facet != "genre"}
        with catalogue.factory.begin() as session:
            decide(session, catalogue.library_id, catalogue.current()["genre"], Verdict.APPROVED)
            assemble(session, catalogue.library_id)
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0013")
        alembic_command.upgrade(config, "head")

        assert current_revision(catalogue.engine) == expected_head()
        assert set(catalogue.published()) == copied
        with catalogue.factory() as session:
            assert session.scalars(select(Batch)).all() == []


class TestLibraryFromAnEarlierSchema:
    def test_a_row_written_at_0002_is_reconciled_not_duplicated(
        self, clean_engine: Engine, test_database_url: str, tmp_path: Path
    ) -> None:
        config = alembic_config(test_database_url)
        alembic_command.upgrade(config, "0002")
        with clean_engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO library (id, name, root_path) VALUES (gen_random_uuid(), 'Old name', '/old-root')"
                )
            )
        alembic_command.upgrade(config, "head")

        settings = load_settings(
            _env_file=None,
            DATABASE_URL=test_database_url,
            TRACKLEDGER_MUSIC_DIR="/music",
            TRACKLEDGER_LIBRARY_NAME="New name",
        )
        factory = sessionmaker(clean_engine)
        with factory() as session, session.begin():
            before = session.execute(select(Library.id)).scalar_one()
            library = ensure_library(session, settings)
            assert library.id == before
        with factory() as session:
            rows = session.execute(select(Library)).scalars().all()
            assert len(rows) == 1
            assert (rows[0].name, rows[0].root_path) == ("New name", "/music")
            assert session.execute(select(File)).scalars().all() == []


class TestUpgradeFrom044:
    def test_approvals_and_the_batch_survive_and_the_new_pages_work(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        with catalogue.factory.begin() as session:
            (action_id,) = catalogue.current().values()
            decide(session, catalogue.library_id, action_id, Verdict.APPROVED)
            assemble(session, catalogue.library_id)
        config = alembic_config(test_database_url)
        # 0.4.4's schema, holding what it held: nothing in it uses the new tables.
        alembic_command.downgrade(config, "0011")
        query = text(
            "SELECT (SELECT json_agg(d ORDER BY d.id) FROM action_decision d), "
            "(SELECT json_agg(b) FROM batch b), "
            "(SELECT json_agg(a ORDER BY a.position) FROM batch_action a)"
        )
        with catalogue.engine.connect() as connection:
            before = tuple(connection.execute(query).one())

        alembic_command.upgrade(config, "head")

        with catalogue.engine.connect() as connection:
            assert tuple(connection.execute(query).one()) == before
        with catalogue.factory.begin() as session:
            library = session.get_one(Library, catalogue.library_id)
            save_template(session, library.id, default_template(), 1)
            made = create_preview_of_paths(session, library, default_template())
            # The approved removal still counts, so only the keeper is a track.
            assert (made.counts["tracks"], made.basis["set_aside"]) == (1, 1)


class TestUpgradeFrom051:
    def test_answers_and_approvals_survive_and_albums_start_as_to_find(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        keeper = catalogue.file("a/keeper.mp3", artist="A", title="T", album="L")
        catalogue.group(keeper, catalogue.file("a/copy.mp3", artist="A", title="T"))
        accepted, revision_id = catalogue.file("b.mp3", artist="Old", title="Song")
        snapshot: dict[str, object] = {"title": "Song", "artist_credit": [], "url": "u"}
        with catalogue.factory.begin() as session:
            session.add(
                MetadataDecision(
                    library_id=catalogue.library_id,
                    file_id=accepted,
                    revision_id=revision_id,
                    kind="match",
                    provider="musicbrainz",
                    recording_id=uuid.uuid4(),
                    fields=[{"field": "artist", "value": "New", "replace": True}],
                    snapshot=snapshot,
                    source="owner",
                )
            )
            type_value(session, catalogue.library_id, accepted, revision_id, "genre", "Dub")
            lock(session, catalogue.library_id, accepted, revision_id, "album_artist")
        catalogue.run()
        approve_everything(catalogue)
        with catalogue.factory.begin() as session:
            assemble(session, catalogue.library_id)
        config = alembic_config(test_database_url)
        alembic_command.downgrade(config, "0014")
        # 0.5.1's schema and what it held; the columns added since are not among them.
        query = text(
            "SELECT (SELECT json_agg(m ORDER BY m.id) FROM metadata_decision m), "
            "(SELECT json_agg(d ORDER BY d.id) FROM action_decision d), "
            "(SELECT json_agg(a ORDER BY a.id) FROM action a), "
            "(SELECT json_agg(b) FROM batch b)"
        )
        with catalogue.engine.connect() as connection:
            before = tuple(connection.execute(query).one())
        assert all(before)

        alembic_command.upgrade(config, "head")

        with catalogue.engine.connect() as connection:
            after = tuple(connection.execute(query).one())
        for row in after[0]:
            assert row.pop("release_id") is None
            assert row.pop("asset_sha256") is None
        assert after == before
        # As ``trackledger migrate`` does after upgrading.
        with catalogue.factory.begin() as session:
            library = session.get_one(Library, catalogue.library_id)
            ensure_policies(session, library, catalogue.settings)
        catalogue.run()
        with catalogue.factory() as session:
            counted = album_counts(session, catalogue.library_id)
        assert {state: n for state, n in counted.items() if n} == {"to_find": 1}


class TestUpgradeFrom052:
    def test_every_approval_still_counts_once_credits_are_tidied(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        # One approval of each class, each on a track whose credit could be tidied.
        keeper = catalogue.file("a/keeper.mp3", artist="A feat. B", title="T", genre="Dub")
        catalogue.group(keeper, catalogue.file("a/copy.mp3", artist="A feat. B", title="T"))
        other = catalogue.file("c/keeper.mp3", artist="C feat. D", title="U", album="L")
        catalogue.group(
            other, catalogue.file("c/copy.mp3", artist="C feat. D", title="U", genre="House")
        )
        typed_track = catalogue.file("typed.mp3", artist="E ft. F", title="V")
        typed(catalogue, typed_track, "artist", "E feat. G")
        matched = catalogue.file("matched.mp3", artist="H feat. I", title="Old")
        accepted(catalogue, matched, [("H", " feat. "), ("I", "")], title="New")
        album = catalogue.file("album.mp3", artist="J feat. K", title="W")
        chosen_album(catalogue, album, "Chosen")
        tidying(catalogue, False)
        catalogue.run()
        approve_everything(catalogue)
        approved = counted(catalogue)
        with catalogue.factory() as session:
            classes = {
                (a.type, a.facet, a.evidence_class)
                for a in session.scalars(select(Action).where(Action.id.in_(approved)))
            }
        assert {kind for kind, _facet, _class in classes} == {"quarantine_file", "set_tag_fields"}
        assert {"owner_typed", "metadata_match"} <= {c for _kind, _facet, c in classes}
        assert {"genre", "artist", "title", "release"} <= {facet for _kind, facet, _ in classes}
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0015")
        alembic_command.upgrade(config, "head")
        with catalogue.factory.begin() as session:
            library = session.get_one(Library, catalogue.library_id)
            ensure_policies(session, library, catalogue.settings)
        assert counted(catalogue) == approved
        catalogue.run()

        assert counted(catalogue) == approved
        # Tidying did run: the album change does not touch the credit beside it.
        assert album[0] in {a.target_file_id for a in current(catalogue) if a.facet == "credit"}


class TestUpgradeFrom053:
    def test_approvals_stand_and_a_downgrade_takes_only_the_chosen_names(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        keeper = catalogue.file("a/keeper.mp3", artist="A feat. B", title="T", genre="Dub")
        catalogue.group(keeper, catalogue.file("a/copy.mp3", artist="A feat. B", title="T"))
        typed_track = catalogue.file("typed.mp3", artist="E", title="V")
        typed(catalogue, typed_track, "artist", "E feat. G")
        matched = catalogue.file("matched.mp3", artist="H ft I", title="Old")
        accepted(catalogue, matched, [("H", " feat. "), ("I", "")], title="New")
        album = catalogue.file("album.mp3", artist="J feat. K", title="W")
        chosen_album(catalogue, album, "Chosen")
        catalogue.run()
        approve_everything(catalogue)
        approved = counted(catalogue)
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0016")
        alembic_command.upgrade(config, "head")
        catalogue.run()

        assert counted(catalogue) == approved
        with catalogue.factory() as session:
            classes = set(
                session.scalars(select(Action.evidence_class).where(Action.id.in_(approved)))
            )
        assert {"owner_typed", "metadata_match", "credit_format"} <= classes

        named = catalogue.file("named.mp3", artist="NAMED", title="T")
        artist_id = str(uuid.uuid4())
        credited = [{"name": "Named", "joinphrase": "", "artist_id": artist_id}]
        with catalogue.factory.begin() as session:
            session.add(
                MetadataDecision(
                    library_id=catalogue.library_id,
                    file_id=named[0],
                    revision_id=named[1],
                    kind="match",
                    provider="musicbrainz",
                    recording_id=uuid.uuid4(),
                    fields=[],
                    snapshot={"title": "T", "url": "u", "artist_credit": credited},
                    source="owner",
                )
            )
            session.add(
                ArtistMapping(
                    library_id=catalogue.library_id,
                    provider="musicbrainz",
                    artist_id=uuid.UUID(artist_id),
                    name="Named",
                    change=[],
                    keep=[],
                    unmatched=[],
                    snapshot={"provider_name": "Named", "disambiguation": None},
                )
            )
        catalogue.run()
        with catalogue.factory.begin() as session:
            chosen = session.scalars(
                select(Action).where(Action.evidence_class == "artist_mapping")
            ).one()
            decide(session, catalogue.library_id, chosen.id, Verdict.APPROVED)
            assemble(session, catalogue.library_id)

        alembic_command.downgrade(config, "0016")
        alembic_command.upgrade(config, "head")

        with catalogue.factory() as session:
            assert session.scalars(select(Batch)).all() == []
        assert counted(catalogue) == approved


class TestUpgradeFrom056:
    def test_old_declines_are_carried_over_and_end_no_approval(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        kept = catalogue.file("a/keeper.mp3", artist="A", title="T", album="L", comment="c")
        donor = catalogue.file("a/copy.mp3", artist="A", title="T", genre="House", bpm="1")
        key = catalogue.group(kept, donor)
        hears(catalogue, donor, "song")
        art(catalogue, donor)
        declined_at = datetime(2026, 1, 2, tzinfo=UTC)
        with catalogue.factory.begin() as session:
            session.add(
                InheritanceSuggestion(
                    library_id=catalogue.library_id,
                    group_key=key,
                    target_file_id=kept[0],
                    target_revision_id=kept[1],
                    source_file_id=donor[0],
                    source_revision_id=donor[1],
                    field="artwork",
                    proposed_asset_sha256=IMAGE,
                    intent="declined",
                    decided_at=declined_at,
                )
            )
            for field, value, intent, at in (
                ("genre", " House ", "declined", declined_at),
                # Accepted again later, so not copied.
                ("bpm", "1", "declined", declined_at),
                ("bpm", "1", "accepted", declined_at + timedelta(days=1)),
            ):
                source = donor if intent == "declined" else kept
                target = kept if intent == "declined" else donor
                session.add(
                    InheritanceSuggestion(
                        library_id=catalogue.library_id,
                        group_key=key,
                        target_file_id=target[0],
                        target_revision_id=target[1],
                        source_file_id=source[0],
                        source_revision_id=source[1],
                        field=field,
                        proposed_value=value,
                        intent=intent,
                        decided_at=at,
                    )
                )
            # 0.5.6 did not propose what had been declined.
            for field, value in (("genre", "House"), ("artwork", IMAGE)):
                session.add(
                    DeclinedValue(
                        library_id=catalogue.library_id,
                        field=field,
                        value=value,
                        audio=["payload:mp3:song"],
                    )
                )
        catalogue.run()
        approve_everything(catalogue)
        approved = counted(catalogue)
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0019")
        alembic_command.upgrade(config, "head")

        with catalogue.factory() as session:
            rows = {r.field: r for r in session.scalars(select(DeclinedValue))}
            assert {r.field: r.value for r in rows.values()} == {"genre": "House", "artwork": IMAGE}
            row = rows["genre"]
            assert row.decided_at == declined_at
            assert (row.target_file_id, row.source_file_id) == (kept[0], donor[0])
        # The same reach as a new decline: a later copy of the audio is covered.
        later = hears(catalogue, catalogue.file("b/later.mp3"), "song")
        with catalogue.factory() as session:
            assert declined_for(session, catalogue.library_id, [later[1]]) == {
                later[1]: frozenset({("genre", "House"), ("artwork", IMAGE)})
            }
        assert counted(catalogue) == approved
        catalogue.run()
        assert counted(catalogue) == approved


class TestDowngradeFromCovers:
    def test_cover_proposals_and_their_batch_go_and_the_other_approvals_stay(
        self, catalogue: Catalogue, test_database_url: str
    ) -> None:
        file_id, revision_id = catalogue.file("a.mp3", artist="A", title="T")
        release, recording = uuid.uuid4(), uuid.uuid4()
        about = (catalogue.library_id, file_id, revision_id)
        with catalogue.factory.begin() as session:
            session.add(Asset(sha256=IMAGE, size_bytes=1, mime_type="image/jpeg", storage_key="x"))
            session.flush()
            session.add(
                ReleaseCover(
                    provider="coverartarchive",
                    release_id=release,
                    outcome="found",
                    asset_sha256=IMAGE,
                )
            )
            recorded = {"title": "T", "artist_credit": [], "url": "u"}
            answers._record(
                session,
                *about,
                "match",
                provider="musicbrainz",
                recording_id=recording,
                snapshot=recorded | {"version": None},
            )
            answers._record(
                session,
                *about,
                "album",
                provider="musicbrainz",
                recording_id=recording,
                release_id=release,
                snapshot={"title": "L", "credit": "A", "reason": None, "recording": recorded},
            )
            answers.type_value(session, *about, "genre", "House")
            answers.use_cover(session, *about, release, IMAGE)
            runs = {}
            for question in ("cover", "recording"):
                runs[question] = uuid.uuid4()
                payload = {"run_id": str(runs[question]), "question": question}
                queue.enqueue(session, kind="metadata_lookup", pool="metadata", payload=payload)
                session.add(
                    MetadataLookupItem(
                        run_id=runs[question],
                        file_id=file_id,
                        library_id=catalogue.library_id,
                    )
                )
        catalogue.run()
        approve_everything(catalogue)
        with catalogue.factory.begin() as session:
            assemble(session, catalogue.library_id)
        config = alembic_config(test_database_url)

        alembic_command.downgrade(config, "0021")
        alembic_command.upgrade(config, "head")

        with catalogue.factory() as session:
            assert [a.type for a in session.scalars(select(Action))] == ["set_tag_fields"]
            assert session.scalars(select(Batch)).all() == []
            kinds = session.scalars(select(MetadataDecision.kind)).all()
            assert sorted(kinds) == ["album", "field", "match"]
            assert len(session.scalars(select(ActionDecision)).all()) == 1
            # A queued cover job would run as a recording lookup on the release before.
            assert [j.payload["question"] for j in session.scalars(select(Job))] == ["recording"]
            assert session.scalars(select(MetadataLookupItem.run_id)).all() == [runs["recording"]]
