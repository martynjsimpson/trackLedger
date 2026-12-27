"""What a simulation does around the rules: publication, lifecycle and loading.

Catalogue rows are seeded directly; the rules themselves are covered without a
database in ``test_planning_evaluate.py`` (ADR-0029, ADR-0031, ADR-0032).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.orm import sessionmaker

from trackledger.analysis import reservations
from trackledger.analysis.review import lock_review, pair_group_key
from trackledger.config import load_settings
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    OperationKind,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileRevision, FileTags, Library
from trackledger.persistence.planning import Action, Policy, PolicyKind, SimulationRun
from trackledger.planning import simulate
from trackledger.planning.conflicts import conflict_counts, conflict_members
from trackledger.planning.policies import PolicyError, current_policies, ensure_policies

if TYPE_CHECKING:
    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

PASSWORD = "planning-password"


@dataclass
class Catalogue:
    engine: Engine
    settings: Settings
    factory: sessionmaker[Any]
    library_id: uuid.UUID

    def file(self, path: str, **tags: str) -> tuple[uuid.UUID, uuid.UUID]:
        with self.factory.begin() as session:
            record = File(
                library_id=self.library_id,
                relative_path=path,
                normalised_path=path,
                state="present",
                kind="audio_supported",
            )
            session.add(record)
            session.flush()
            revision = FileRevision(
                file_id=record.id,
                size_bytes=1000,
                mtime_ns=1,
                sha256=uuid.uuid4().hex * 2,
                parse_status="ok",
                container="mp3",
                audio_codec="mp3",
                bitrate_bps=320_000,
                bitrate_source="frame_header",
                observer_version="test",
            )
            session.add(revision)
            session.flush()
            record.current_revision_id = revision.id
            session.add(FileTags(revision_id=revision.id, has_tags=True, **tags))
            return record.id, revision.id

    def group(self, *members: tuple[uuid.UUID, uuid.UUID]) -> str:
        key = f"payload:{uuid.uuid4().hex}"
        with self.factory.begin() as session:
            row = DuplicateGroup(
                library_id=self.library_id,
                group_key=key,
                relation="payload",
                relation_version="v1",
                comparison_domain="test",
                shared_value=uuid.uuid4().hex,
                member_count=len(members),
                total_bytes=1,
            )
            session.add(row)
            session.flush()
            for file_id, revision_id in members:
                session.add(
                    DuplicateGroupMember(group_id=row.id, file_id=file_id, revision_id=revision_id)
                )
        return key

    def retag(self, revision_id: uuid.UUID, **tags: str | None) -> None:
        with self.factory.begin() as session:
            session.execute(
                update(FileTags).where(FileTags.revision_id == revision_id).values(**tags)
            )

    def run(self, **kwargs: Any) -> simulate.SimulationResult:
        settings = kwargs.pop("settings", self.settings)
        return simulate.run_simulation(self.factory, settings, self.library_id, **kwargs)

    def published(self) -> dict[uuid.UUID, tuple[str, str | None, str]]:
        """``{id: (status, stale reason, facet)}`` for everything ever published."""
        with self.factory() as session:
            return {
                a.id: (a.status, a.stale_reason, a.facet)
                for a in session.scalars(select(Action).where(Action.status != "draft"))
            }

    def current(self) -> dict[str, uuid.UUID]:
        """``{facet: id}`` of the current proposals."""
        return {
            facet: ident
            for ident, (status, _reason, facet) in self.published().items()
            if status == "proposed"
        }


@pytest.fixture
def catalogue(migrated_engine: Engine, test_database_url: str) -> Catalogue:
    settings = load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )
    factory = sessionmaker(migrated_engine, expire_on_commit=False)
    with factory.begin() as session:
        library = Library(name="Planning", root_path="/music")
        session.add(library)
        session.flush()
        ensure_policies(session, library, settings)
        library_id = library.id
    return Catalogue(migrated_engine, settings, factory, library_id)


def pair_of_copies(catalogue: Catalogue, folder: str = "a") -> tuple[uuid.UUID, uuid.UUID]:
    """A better-tagged keeper and a bare copy. Returns their revision ids."""
    keeper = catalogue.file(f"{folder}/keeper.mp3", artist="A", title="T", album="L")
    copy = catalogue.file(f"{folder}/copy.mp3", artist="A", title="T")
    catalogue.group(keeper, copy)
    return keeper[1], copy[1]


class TestLifecycle:
    def test_changed_evidence_supersedes_and_returning_evidence_restores_the_id(
        self, catalogue: Catalogue
    ) -> None:
        _keeper, copy = pair_of_copies(catalogue)
        catalogue.run()
        original = catalogue.current()["state"]

        catalogue.retag(copy, genre="House")
        changed = catalogue.run()
        replacement = catalogue.current()

        assert replacement["state"] != original
        assert set(replacement) == {"state", "genre"}
        assert catalogue.published()[original][:2] == ("stale", "superseded")
        assert changed.counters["proposals_superseded"] == 1

        catalogue.retag(copy, genre=None)
        catalogue.run()
        rows = catalogue.published()

        assert catalogue.current() == {"state": original}
        assert rows[original][:2] == ("proposed", None)
        assert rows[replacement["state"]][:2] == ("stale", "superseded")
        assert rows[replacement["genre"]][:2] == ("stale", "no_longer_proposed")

    @pytest.mark.parametrize("interruption", ["cancelled", "limit", "crash", "altered_rules"])
    def test_a_run_that_does_not_finish_leaves_the_previous_proposals_current(
        self, catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch, interruption: str
    ) -> None:
        _keeper, copy = pair_of_copies(catalogue)
        pair_of_copies(catalogue, "b")
        catalogue.run()
        before = catalogue.published()
        catalogue.retag(copy, genre="House")
        one_set_at_a_time = catalogue.settings.model_copy(update={"simulation_batch_size": 1})

        if interruption == "cancelled":
            calls = iter([False])
            result = catalogue.run(
                settings=one_set_at_a_time, should_stop=lambda: next(calls, True)
            )
            assert result.status == "cancelled"
        elif interruption == "limit":
            capped = one_set_at_a_time.model_copy(update={"simulation_max_proposals": 2})
            with pytest.raises(simulate.ProposalLimitError, match="SIMULATION_MAX_PROPOSALS"):
                catalogue.run(settings=capped)
        elif interruption == "crash":
            publish = simulate._publish

            def die_after_publishing(*args: Any) -> None:
                publish(*args)
                raise RuntimeError("died before commit")

            monkeypatch.setattr(simulate, "_publish", die_after_publishing)
            with pytest.raises(RuntimeError, match="died"):
                catalogue.run()
            monkeypatch.undo()
        else:
            with catalogue.factory.begin() as session:
                session.execute(
                    update(Policy)
                    .where(Policy.kind == PolicyKind.DUPLICATE_ELIGIBILITY.value)
                    .values(rules={"schema": 1, "tampered": True})
                )
            with pytest.raises(PolicyError, match="altered"):
                catalogue.run()

        assert catalogue.published() == before
        with catalogue.factory() as session:
            statuses = sorted(session.scalars(select(SimulationRun.status)))
            # Nothing left holding the library against the next operation.
            assert reservations.blocking_operation(session, catalogue.library_id) is None
        assert statuses == sorted(
            ["completed", "cancelled" if interruption == "cancelled" else "failed"]
        )

    def test_a_new_keeper_setting_is_a_new_version_and_replaces_the_proposals(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        original = catalogue.current()["state"]
        preferred = catalogue.settings.model_copy(update={"keeper_lossy_floor_bps": 96_000})
        with catalogue.factory.begin() as session:
            library = session.get_one(Library, catalogue.library_id)
            ensure_policies(session, library, preferred)
            ensure_policies(session, library, preferred)
            versions = {
                kind: row.version
                for kind, row in current_policies(session, catalogue.library_id).items()
            }

        catalogue.run()

        assert versions[PolicyKind.KEEPER_RANKING] == 2
        assert set(versions.values()) == {1, 2}
        assert catalogue.current()["state"] != original
        assert catalogue.published()[original][:2] == ("stale", "superseded")

    def test_a_library_with_proposals_can_still_be_deleted(self, catalogue: Catalogue) -> None:
        pair_of_copies(catalogue)
        catalogue.run()

        with catalogue.factory.begin() as session:
            session.delete(session.get_one(Library, catalogue.library_id))

        assert catalogue.published() == {}


class TestOwnerDecisionsAreLoaded:
    def test_the_stored_keeper_is_honoured_and_a_revoked_one_is_not(
        self, catalogue: Catalogue
    ) -> None:
        better = catalogue.file("better.mp3", artist="A", title="T", album="L")
        chosen = catalogue.file("chosen.mp3")
        key = catalogue.group(better, chosen)
        with catalogue.factory.begin() as session:
            for member, revoked in ((chosen, None), (better, utc_now())):
                session.add(
                    ReviewDecision(
                        library_id=catalogue.library_id,
                        group_key=key,
                        file_id=member[0],
                        revision_id=member[1],
                        disposition="keeper",
                        source="owner",
                        revoked_at=revoked,
                    )
                )

        catalogue.run()

        with catalogue.factory() as session:
            (action,) = session.scalars(select(Action).where(Action.type == "quarantine_file"))
        assert (action.target_file_id, action.counterpart_file_id) == (better[0], chosen[0])

    @pytest.mark.parametrize(
        ("verdict", "automatic", "proposals", "held"),
        [
            ("equivalent", False, 1, None),
            ("equivalent", True, 0, "rule_accepted_pair_needs_review"),
            ("distinct", False, 0, "marked_distinct"),
        ],
    )
    def test_a_stored_pair_verdict_decides_what_is_proposed(
        self,
        catalogue: Catalogue,
        verdict: str,
        automatic: bool,
        proposals: int,
        held: str | None,
    ) -> None:
        a = catalogue.file("a.mp3", artist="A", title="T", album="L")
        b = catalogue.file("b.mp3")
        first, second = sorted((a, b), key=lambda m: str(m[1]))
        if verdict == "distinct":
            catalogue.group(a, b)
        with catalogue.factory.begin() as session:
            lock_review(session, catalogue.library_id)
            session.add(
                PairDecision(
                    library_id=catalogue.library_id,
                    file_a_id=first[0],
                    revision_a_id=first[1],
                    file_b_id=second[0],
                    revision_b_id=second[1],
                    verdict=verdict,
                    automatic=automatic,
                )
            )

        result = catalogue.run()

        assert result.counters["proposals_current"] == proposals
        with catalogue.factory() as session:
            run = session.get_one(SimulationRun, result.run_id)
        assert set(run.held) == ({held} if held else set())
        if held == "rule_accepted_pair_needs_review":
            assert run.held[held]["examples"] == [pair_group_key(first[1], second[1])]


class TestConflicts:
    """The other three kinds, over hand-written proposals."""

    def test_each_kind_names_exactly_the_proposals_that_compete(self, catalogue: Catalogue) -> None:
        files = {name: catalogue.file(f"{name}.mp3") for name in "abcdefgh"}
        rows: dict[str, uuid.UUID] = {}

        with catalogue.factory.begin() as session:

            def propose(
                name: str,
                target: str,
                counterpart: str,
                *,
                removes: bool = True,
                after: str = "x",
                status: str = "proposed",
            ) -> None:
                rows[name] = uuid.uuid4()
                session.add(
                    Action(
                        id=rows[name],
                        library_id=catalogue.library_id,
                        action_key=uuid.uuid4().hex,
                        type="quarantine_file" if removes else "set_tag_fields",
                        facet="state" if removes else "genre",
                        target_file_id=files[target][0],
                        target_revision_id=files[target][1],
                        counterpart_file_id=files[counterpart][0],
                        counterpart_revision_id=files[counterpart][1],
                        parameters={},
                        changes=[{"field": "genre", "before": None, "after": after}],
                        basis="policy",
                        evidence_class="bytes",
                        evidence_fingerprint="0" * 64,
                        evidence={},
                        reasons=[{"code": "x", "message": "x"}],
                        status=status,
                        stale_reason="superseded" if status == "stale" else None,
                    )
                )

            # a would be removed against two different survivors.
            propose("a_keeps_b", "a", "b")
            propose("a_keeps_c", "a", "c")
            # d relies on e, which is itself removed.
            propose("d_keeps_e", "d", "e")
            propose("e_keeps_f", "e", "f")
            # g is edited and removed.
            propose("edit_g", "g", "h", removes=False)
            propose("remove_g", "g", "h")
            # Neither an agreeing edit nor a superseded one competes.
            propose("edit_h", "h", "f", removes=False)
            propose("agrees", "h", "b", removes=False)
            propose("old", "h", "f", removes=False, after="y", status="stale")

        with catalogue.factory() as session:
            members = conflict_members(catalogue.library_id)
            found: dict[tuple[str, str], set[uuid.UUID]] = {}
            for kind, key, ident in session.execute(select(members)):
                found.setdefault((kind, key), set()).add(ident)
            counts = conflict_counts(session, catalogue.library_id)

        assert sorted((kind, sorted(ids)) for (kind, _key), ids in found.items()) == sorted(
            (kind, sorted(rows[name] for name in names))
            for kind, names in (
                ("competing_survivors", ("a_keeps_b", "a_keeps_c")),
                ("retained_file_removed", ("d_keeps_e", "e_keeps_f")),
                ("edit_target_removed", ("edit_g", "remove_g")),
            )
        )
        assert counts["competing_values"] == 0


@pytest.mark.parametrize("busy", ["reserved", "queued"])
def test_a_second_simulation_is_refused_with_409(catalogue: Catalogue, busy: str) -> None:
    from trackledger.api.app import create_app

    app = create_app(catalogue.settings, engine=catalogue.engine)
    with TestClient(app) as client:
        client.post("/api/v1/auth/login", json={"username": "owner", "password": PASSWORD})
        if busy == "reserved":
            with catalogue.factory.begin() as session:
                reservations.acquire(
                    session, catalogue.library_id, OperationKind.ANALYSIS, lease_seconds=60
                )
        else:
            assert client.post("/api/v1/simulations").status_code == 202

        assert client.post("/api/v1/simulations").status_code == 409
