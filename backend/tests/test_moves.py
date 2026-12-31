"""Moves planned from a path preview: planning, what stops one counting, and batches.

Driven through the API and the worker (ADR-0052, ADR-0093 to ADR-0095). Which
names clash is in ``test_naming``; the database roles are in
``test_roles_integration``.
"""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

import hashlib
import shutil
import stat
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from alembic import command as alembic_command
from mutagen.id3 import ID3, TIT2, TPE1
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import sessionmaker

from tests.planning_catalogue import pair_of_copies
from tests.test_batches import assemble, confirm
from tests.test_naming_previews import custom, preview, save
from tests.test_planning_decisions import signed_in
from tests.test_projected_state import decision_rows, get, post
from trackledger.analysis import reservations
from trackledger.api import workspace_routes
from trackledger.catalogue.scanner import Scanner
from trackledger.catalogue.traversal import normalise_path
from trackledger.jobs.handlers import JobAborted
from trackledger.jobs.move_handler import make_move_handler
from trackledger.jobs.worker import Worker
from trackledger.persistence.analysis import AnalysisRun, OperationKind, ReviewDecision
from trackledger.persistence.catalogue import File, FileRevision, Library, ScanMode, ScanRun
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    ActionDependency,
    ActionMove,
    SimulationRun,
)
from trackledger.persistence.schema import alembic_config, current_revision, expected_head
from trackledger.planning import moves
from trackledger.planning.workspace import (
    SKIPPABLE,
    Facts,
    JourneyStage,
    next_step,
    stages,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1"
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"
BY_TITLE = custom("", "{title}")


class Moves:
    """A catalogue, a signed-in owner and the worker that plans."""

    def __init__(self, catalogue: Catalogue, client: TestClient) -> None:
        self.catalogue = catalogue
        self.client = client
        self.version = 1
        self.template = BY_TITLE
        self.preview_id = ""

    def add(self, path: str, **tags: str | None) -> tuple[uuid.UUID, uuid.UUID]:
        return self.catalogue.file(path, **tags)

    def save(self, template: dict[str, Any] = BY_TITLE) -> None:
        response = save(self.client, template, self.version)
        assert response.status_code == 200, response.text
        self.version, self.template = response.json()["version"], template

    def preview(self) -> dict[str, str]:
        """Take a preview and return ``{path: status}``."""
        self.preview_id = preview(self.client, self.template)["id"]
        files = get(self.client, f"/naming/previews/{self.preview_id}/files", page_size=200)
        return {f["current_path"]: f["status"] for f in files["files"]}

    @property
    def url(self) -> str:
        return f"/naming/previews/{self.preview_id}/plan"

    def check(self, search: str = "") -> dict[str, Any]:
        return get(self.client, self.url, search=search)

    def request(self, search: str, count: int, left: int) -> Any:
        body = {"search": search, "expected_count": count, "expected_left": left}
        return self.client.post(f"{API}{self.url}", json=body)

    def run_job(self, job_id: str) -> dict[str, Any]:
        assert Worker(self.catalogue.settings, "analysis", engine=self.catalogue.engine)._run_one()
        return get(self.client, f"/jobs/{job_id}")

    def plan(self, search: str = "") -> dict[str, Any]:
        """Check, plan exactly what was shown, and run the job. Returns its detail."""
        found = self.check(search)
        response = self.request(search, found["moves"], found["left"]["total"])
        assert response.status_code == 202, response.text
        job = self.run_job(response.json()["job_id"])
        assert job["state"] == "succeeded", job["error"]
        return next(e["detail"] for e in job["events"] if e["event"] == "succeeded")

    def rows(self, **params: Any) -> dict[str, dict[str, Any]]:
        """``{present path: row}`` of the current moves."""
        found = get(self.client, "/actions", type="move_file", page_size=100, **params)
        return {row["target"]["path"]: row for row in found["actions"]}

    def standing(self) -> dict[str, tuple[str | None, str | None]]:
        """``{present path: (why it does not count, verdict)}``."""
        return {
            path: (row["blocked"], row["decision"] and row["decision"]["verdict"])
            for path, row in self.rows().items()
        }

    def destinations(self) -> dict[str, str]:
        return {path: row["changes"][0]["after"] for path, row in self.rows().items()}

    def decide(self, path: str, verdict: str = "approved", *, status: int = 200) -> Any:
        url = f"/actions/{self.rows()[path]['id']}/decision"
        return post(self.client, url, {"verdict": verdict}, status)

    def approve(self, *paths: str) -> None:
        for path in paths:
            self.decide(path)

    def revoke(self, action_id: str) -> None:
        post(self.client, f"/actions/{action_id}/decision/revoke")

    def bulk(self, verb: str = "approve", kind: str = "move_file", **filters: Any) -> Any:
        evidence = "path_template" if kind == "move_file" else "payload"
        body = {"verb": verb, "type": kind, "evidence_classes": [evidence], **filters}
        return post(self.client, "/actions/decisions/previews", body, 201)

    def operations(self) -> list[tuple[str, str, list[int]]]:
        batch = assemble(self.client)
        found = get(self.client, f"/batches/{batch['id']}/operations", page_size=100)
        return [
            (row["type"], row["target_path"], [b["position"] for b in row["runs_after"]])
            for row in found["operations"]
        ]

    def count(self, model: type[Any], *where: Any) -> int:
        with self.catalogue.factory() as session:
            return int(session.scalar(select(func.count()).select_from(model).where(*where)) or 0)

    def moves_written(self) -> int:
        return self.count(Action, Action.type == "move_file")


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


@pytest.fixture
def k(catalogue: Catalogue, client: TestClient) -> Moves:
    return Moves(catalogue, client)


def planned(k: Moves, **titles: str) -> None:
    """A file per ``name=title``, previewed and planned by title."""
    for name, title in titles.items():
        k.add(f"{name}.mp3", title=title)
    k.save()
    k.preview()
    k.plan()


class TestWhatStopsAMoveCounting:
    """Every reason, and that planning the same path again brings the approval back."""

    def test_a_file_that_appears_at_the_destination_stops_approval_and_a_batch(
        self, k: Moves
    ) -> None:
        planned(k, a="one", b="two", c="three")
        k.approve("a.mp3")
        batch = assemble(k.client)
        k.add("ONE.mp3")
        k.add("two.mp3")

        refused = k.decide("b.mp3", status=409)
        bulk = k.bulk()
        confirmed = confirm(k.client, batch)

        assert refused["code"] == "destination_taken"
        assert k.standing() == {
            "a.mp3": ("destination_taken", "approved"),
            "b.mp3": ("destination_taken", None),
            "c.mp3": (None, None),
        }
        assert (bulk["matched"], bulk["eligible"]) == (3, 1)
        assert (confirmed.status_code, confirmed.json()["code"]) == (409, "batch_changed")

    @pytest.mark.parametrize(
        "late",
        ["MUSIC/other.mp3", "music/SUB", "music/sub/x.mp3/inside.mp3"],
        ids=["folder_in_other_capitals", "file_where_a_folder_goes", "folder_where_the_file_goes"],
    )
    def test_a_late_folder_or_file_name_too_close_stops_it(self, k: Moves, late: str) -> None:
        k.add("in/a.mp3", artist="music", album="sub", title="x")
        k.save(custom("{artist}/{album}", "{title}"))
        k.preview()
        k.plan()
        k.approve("in/a.mp3")
        k.add("unrelated.mp3")
        assert k.standing()["in/a.mp3"] == (None, "approved")

        k.add(late)

        assert k.standing()["in/a.mp3"] == ("destination_taken", "approved")

    def test_two_moves_to_one_place_after_a_rejection_is_withdrawn(self, k: Moves) -> None:
        _file, first = k.add("x/1.mp3", title="N")
        _other, second = k.add("y/2.mp3", title="M")
        k.save()
        k.preview()
        k.plan()
        old = k.rows()["x/1.mp3"]["id"]
        k.decide("x/1.mp3", "rejected")
        k.catalogue.retag(first, title="Q")
        k.catalogue.retag(second, title="N")
        k.preview()
        k.plan()

        k.revoke(old)

        found = get(k.client, "/actions", type="move_file")["actions"]
        same = {
            r["target"]["path"]: r["blocked"] for r in found if r["changes"][0]["after"] == "N.mp3"
        }
        assert same == {"x/1.mp3": "destination_taken", "y/2.mp3": "destination_taken"}

    def test_a_changed_file(self, k: Moves) -> None:
        planned(k, a="one")
        k.approve("a.mp3")
        with k.catalogue.factory.begin() as session:
            session.execute(update(FileRevision).values(observed_at=func.clock_timestamp()))

        assert k.standing()["a.mp3"] == ("move_file_changed", "approved")
        k.preview()
        k.plan()
        assert k.standing()["a.mp3"] == (None, "approved")

    def test_a_newly_saved_template(self, k: Moves) -> None:
        planned(k, a="one")
        k.approve("a.mp3")

        # Another version that names the file the same way.
        k.save(BY_TITLE | {"track_digits": 3})

        assert k.standing()["a.mp3"] == ("template_changed", "approved")
        k.preview()
        k.plan()
        assert k.standing()["a.mp3"] == (None, "approved")

    def test_changed_tag_approvals(self, k: Moves) -> None:
        keeper = k.add("d/keeper.mp3", artist="A", title="Kept", album="L")
        copy = k.add("d/copy.mp3", artist="A", title="Kept", genre="House")
        k.catalogue.group(keeper, copy)
        k.catalogue.run()
        with k.catalogue.factory() as session:
            tag = session.scalars(select(Action.id).where(Action.facet == "genre")).one()
        post(
            k.client, f"/actions/{k.catalogue.current()['state']}/decision", {"verdict": "rejected"}
        )
        k.save(custom("", "{title} {artist} {album}"))
        k.preview()
        k.plan()
        moved = "d/keeper.mp3"
        k.approve(moved)

        post(k.client, f"/actions/{tag}/decision", {"verdict": "approved"})
        assert k.standing()[moved] == ("tags_changed", "approved")

        k.preview()
        k.plan()
        assert k.standing()[moved] == (None, "approved")
        with k.catalogue.factory() as session:
            waits = session.scalars(
                select(ActionDependency.predecessor_id).where(
                    ActionDependency.successor_id == uuid.UUID(k.rows()[moved]["id"])
                )
            ).all()
        assert waits == [tag]
        k.revoke(str(tag))
        assert k.standing()[moved] == ("tags_changed", "approved")

    def test_changed_reserved_places(self, k: Moves) -> None:
        planned(k, a="one")
        k.approve("a.mp3")
        with k.catalogue.factory.begin() as session:
            session.execute(update(Library).values(exclusions=["elsewhere"]))

        assert k.standing()["a.mp3"] == ("places_changed", "approved")
        k.preview()
        k.plan()
        assert k.standing()["a.mp3"] == (None, "approved")

    def test_a_file_that_may_now_be_removed(self, k: Moves) -> None:
        keeper = k.add("in/keeper.mp3", artist="A", title="Kept", album="L")
        copy = k.add("in/copy.mp3", artist="A", title="Copy")
        k.save()
        k.preview()
        k.plan()
        k.approve("in/copy.mp3")

        k.catalogue.group(keeper, copy)
        k.catalogue.run()

        assert k.standing()["in/copy.mp3"] == ("may_be_removed", "approved")
        removal = k.catalogue.current()["state"]
        post(k.client, f"/actions/{removal}/decision", {"verdict": "rejected"})
        assert k.standing()["in/copy.mp3"] == (None, "approved")


class TestRemovalsAndOrder:
    def test_a_move_into_a_removed_copys_place(self, k: Moves) -> None:
        keeper = k.add("in/T.mp3", title="T", artist="A", album="L")
        duplicate = k.add("T.mp3", title="T", artist="A")
        k.catalogue.group(keeper, duplicate)
        k.catalogue.run()
        k.save()
        assert k.preview()["in/T.mp3"] == "clash"
        removal = k.catalogue.current()["state"]
        url = f"/actions/{removal}/decision"
        post(k.client, url, {"verdict": "approved"})
        assert k.preview() == {"in/T.mp3": "moves"}
        k.plan()
        k.approve("in/T.mp3")

        assert k.standing() == {"in/T.mp3": (None, "approved")}
        assert k.operations() == [
            ("quarantine_file", "T.mp3", []),
            ("move_file", "in/T.mp3", [1]),
        ]

        k.revoke(str(removal))
        assert k.rows()["in/T.mp3"]["waiting_count"] == 1
        post(k.client, url, {"verdict": "rejected"})
        assert k.standing() == {"in/T.mp3": ("destination_taken", "approved")}

    def test_a_chain_is_ordered_and_nothing_goes_ahead_of_what_it_waits_for(self, k: Moves) -> None:
        planned(k, **{"1": "2", "2": "3", "3": "4"})
        k.approve("1.mp3", "2.mp3", "3.mp3")

        assert k.operations() == [
            ("move_file", "3.mp3", []),
            ("move_file", "2.mp3", [1]),
            ("move_file", "1.mp3", [2]),
        ]

        # Unapproving the far end holds back the whole chain, not only its neighbour.
        k.revoke(k.rows()["3.mp3"]["id"])
        ready = get(k.client, "/batches/readiness")
        assert (ready["ready"]["operations"], ready["left_out"]["total"]) == (0, 2)
        assert {p: r["waiting_count"] for p, r in k.rows().items()} == {
            "1.mp3": 1,
            "2.mp3": 1,
            "3.mp3": 0,
        }
        assert list(k.rows(stage="held_up")) == ["1.mp3", "2.mp3"]

        k.decide("3.mp3", "rejected")
        assert k.standing()["2.mp3"] == ("destination_taken", "approved")
        assert list(k.rows(stage="held_up")) == ["1.mp3", "2.mp3"]


class TestPlanning:
    def test_a_count_that_differs_writes_nothing_in_the_request_or_the_job(self, k: Moves) -> None:
        planned_files = {"a.mp3": "one", "p.mp3": "same", "q.mp3": "same"}
        for path, title in planned_files.items():
            k.add(path, title=title)
        k.save()
        k.preview()

        more = k.request("", 2, 2)
        unagreed = k.request("", 1, 0)

        assert [(r.status_code, r.json()["code"]) for r in (more, unagreed)] == [
            (409, "count_changed")
        ] * 2
        queued = k.request("", 1, 2).json()
        k.add("one.mp3")
        job = k.run_job(queued["job_id"])
        assert (job["state"], job["error"]) == (
            "failed",
            "The number of files has changed. Check again.",
        )
        assert k.moves_written() == 0

    def test_clashing_files_are_named_and_only_the_others_are_planned(self, k: Moves) -> None:
        for path, title in {"a.mp3": "one", "p/x.mp3": "Same", "p/y.mp3": "same"}.items():
            k.add(path, title=title)
        k.save()
        k.preview()

        found = k.check()

        assert (found["moves"], found["left"]["total"], found["problems"]) == (1, 2, [])
        assert [f["current_path"] for f in found["left"]["files"]] == ["p/x.mp3", "p/y.mp3"]
        assert k.plan() == {
            "planned": 1,
            "kept": 0,
            "left": 2,
            "ended": 0,
            "approvals_ended": 0,
        }
        assert list(k.rows()) == ["a.mp3"]
        assert k.standing()["a.mp3"] == (None, None)

    def test_a_swap_and_a_ring_are_clashes_and_so_is_what_waits_on_them(self, k: Moves) -> None:
        titles = {"a": "b", "b": "a", "c": "d", "d": "e", "e": "c", "w": "a", "Case": "case"}
        for name, title in titles.items():
            k.add(f"{name}.mp3", title=title)
        k.save()

        states = k.preview()
        kinds = get(k.client, f"/naming/previews/{k.preview_id}/clashes", kind="swap")
        found = k.check()

        # w waits for a, which the ring keeps where it is.
        assert {p for p, s in states.items() if s == "clash"} == {f"{n}.mp3" for n in "abcdew"}
        assert [g["member_count"] for g in kinds["clashes"]] == [2, 3]
        left = {f["current_path"]: f["code"] for f in found["left"]["files"]}
        # Each says what kind of clash the preview found: b and w both want a's name.
        assert left == dict.fromkeys((f"{n}.mp3" for n in "acde"), "swap") | dict.fromkeys(
            ("b.mp3", "w.mp3"), "same_destination"
        )
        assert found["moves"] == 1

    def test_behind_after_anything_it_rests_on_changes_but_not_after_approving_a_move(
        self, k: Moves
    ) -> None:
        planned(k, a="one", b="two")
        k.preview()
        k.approve("a.mp3")
        assert k.check()["problems"] == []

        since = text("SELECT clock_timestamp()")

        def scanned(session: Any) -> None:
            session.add(
                ScanRun(
                    library_id=k.catalogue.library_id,
                    mode="full",
                    status="completed",
                    files_added=1,
                    finished_at=session.scalar(since),
                )
            )

        def analysed(session: Any) -> None:
            session.add(
                AnalysisRun(
                    library_id=k.catalogue.library_id,
                    mode="incremental",
                    status="completed",
                    finished_at=session.scalar(since),
                )
            )

        def reviewed(session: Any) -> None:
            file = session.scalars(select(File).limit(1)).one()
            session.add(
                ReviewDecision(
                    library_id=k.catalogue.library_id,
                    group_key="g",
                    file_id=file.id,
                    revision_id=file.current_revision_id,
                    disposition="keeper",
                    source="owner",
                    decided_at=session.scalar(since),
                )
            )

        def reserved(session: Any) -> None:
            session.execute(update(Library).values(exclusions=["x"]))

        for change in (scanned, analysed, reviewed, None, reserved):
            k.preview()
            if change is None:
                k.catalogue.run()
            else:
                with k.catalogue.factory.begin() as session:
                    change(session)
            name = "simulated" if change is None else change.__name__
            refused = k.request("", 1, 0)
            assert (refused.status_code, refused.json()["code"]) == (
                409,
                "preview_out_of_date",
            ), name

        pair_of_copies(k.catalogue, "z")
        k.catalogue.run()
        k.preview()
        post(
            k.client, f"/actions/{k.catalogue.current()['state']}/decision", {"verdict": "approved"}
        )
        assert k.request("", 1, 0).json()["code"] == "preview_out_of_date"

    def test_refused_for_a_template_that_is_not_the_saved_one(self, k: Moves) -> None:
        k.add("a.mp3", title="one")
        k.preview()

        assert k.request("", 1, 0).json()["code"] == "template_not_saved"

        k.save()
        k.preview()
        k.save(custom("", "{title} x"))
        assert k.request("", 1, 0).json()["code"] == "template_not_saved"
        assert k.moves_written() == 0

    def test_refused_while_the_library_is_busy_or_planning_is_waiting(self, k: Moves) -> None:
        k.add("a.mp3", title="one")
        k.save()
        k.preview()
        with k.catalogue.factory.begin() as session:
            held = reservations.acquire(
                session, k.catalogue.library_id, OperationKind.SCAN, lease_seconds=600
            )
        assert k.request("", 1, 0).json()["code"] == "library_busy"
        with k.catalogue.factory.begin() as session:
            reservations.release(session, held)

        assert k.request("", 1, 0).status_code == 202
        assert k.request("", 1, 0).json()["code"] == "already_planning"
        assert [p["code"] for p in k.check()["problems"]] == ["already_planning"]

    def test_a_job_stopped_part_way_writes_nothing(
        self, k: Moves, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        k.add("a.mp3", title="one")
        k.save()
        k.preview()

        class Context:
            def __init__(self) -> None:
                self.payload = {
                    "library_id": str(k.catalogue.library_id),
                    "preview_id": k.preview_id,
                    "search": "",
                    "expected_count": 1,
                    "expected_left": 0,
                }

            def checkpoint(self, **_: Any) -> None:
                pass

            def should_stop(self) -> bool:
                return True

        with pytest.raises(JobAborted):
            make_move_handler(k.catalogue.factory)(Context())

        def killed(*_: Any) -> None:
            raise RuntimeError("killed")

        monkeypatch.setattr(Context, "should_stop", killed)
        with pytest.raises(RuntimeError, match="killed"):
            make_move_handler(k.catalogue.factory)(Context())
        assert (k.moves_written(), k.count(ActionMove)) == (0, 0)

    def test_a_rejected_move_is_not_offered_again(self, k: Moves) -> None:
        planned(k, a="one", b="two")
        k.decide("a.mp3", "rejected")
        before = k.rows()["a.mp3"]["id"]
        k.preview()

        found = k.check()
        k.plan()

        assert [f["code"] for f in found["left"]["files"]] == ["rejected_before"]
        assert (found["moves"], found["already_planned"], found["will_end"]) == (1, 1, 0)
        assert k.rows()["a.mp3"]["id"] == before
        assert k.standing()["a.mp3"] == (None, "rejected")

    def test_a_filtered_plan_leaves_other_moves_alone(self, k: Moves) -> None:
        planned(k, a="one", b="two")
        k.approve("a.mp3", "b.mp3")
        k.save(custom("", "{title} x"))
        k.preview()

        found = k.check("a.mp3")
        k.plan("a.mp3")

        assert (found["matched"], found["moves"], found["will_end"]) == (1, 1, 1)
        assert found["approvals_ending"] == 1
        assert k.standing() == {
            "a.mp3": (None, None),
            "b.mp3": ("template_changed", "approved"),
        }

        k.preview()
        k.plan()
        assert k.destinations() == {"a.mp3": "one x.mp3", "b.mp3": "two x.mp3"}

    def test_an_unfiltered_plan_ends_moves_for_files_no_longer_in_the_preview(
        self, k: Moves
    ) -> None:
        planned(k, a="one", b="two")
        k.approve("a.mp3", "b.mp3")
        with k.catalogue.factory.begin() as session:
            session.execute(
                update(File).where(File.relative_path == "b.mp3").values(state="missing")
            )
        k.preview()

        detail = k.plan()

        assert (detail["ended"], detail["approvals_ended"], detail["kept"]) == (1, 1, 1)
        assert k.standing() == {"a.mp3": (None, "approved")}

    def test_a_filter_that_splits_a_folder_being_respelled_leaves_those_files(
        self, k: Moves
    ) -> None:
        k.add("abba/1.mp3", artist="ABBA", title="one")
        k.add("abba/2.mp3", artist="ABBA", title="two")
        k.save(custom("{artist}", "{title}"))
        k.preview()

        split = k.check("1.mp3")

        assert split["moves"] == 0
        assert [f["code"] for f in split["left"]["files"]] == ["folder_spelling"]
        assert [p["code"] for p in split["problems"]] == ["nothing_to_plan"]
        assert k.request("1.mp3", 0, 1).json()["code"] == "nothing_to_plan"
        k.plan()
        k.approve("abba/1.mp3")
        assert k.standing()["abba/1.mp3"] == (None, "approved")
        k.decide("abba/2.mp3", "rejected")
        assert k.standing()["abba/1.mp3"] == ("destination_taken", "approved")


class TestWhatThePlanReadsBesideThePreview:
    def test_a_file_that_may_be_removed_is_left_where_it_is(self, k: Moves) -> None:
        keeper = k.add("in/keeper.mp3", artist="A", title="Kept", album="L")
        copy = k.add("in/copy.mp3", artist="A", title="Copy")
        k.catalogue.group(keeper, copy)
        k.catalogue.run()
        k.save()
        k.preview()

        found = k.check()
        k.plan()

        assert [(f["current_path"], f["code"]) for f in found["left"]["files"]] == [
            ("in/copy.mp3", "may_be_removed")
        ]
        assert list(k.rows()) == ["in/keeper.mp3"]

    def test_a_filtered_plan_waits_for_a_planned_move_outside_the_filter(self, k: Moves) -> None:
        k.add("1.mp3", title="2")
        k.add("2.mp3", title="3")
        k.save()
        k.preview()
        k.plan("3")

        k.plan("1.mp3")
        k.approve("1.mp3", "2.mp3")

        assert k.operations() == [("move_file", "2.mp3", []), ("move_file", "1.mp3", [1])]

    def test_the_job_refuses_a_preview_that_fell_behind_while_it_was_queued(self, k: Moves) -> None:
        k.add("a.mp3", title="one")
        k.save()
        k.preview()
        queued = k.request("", 1, 0).json()
        k.save(BY_TITLE | {"track_digits": 3})

        job = k.run_job(queued["job_id"])

        refusal = moves.REFUSAL_MEANING["template_not_saved"]
        assert (job["state"], job["error"]) == ("failed", refusal)
        assert k.moves_written() == 0


def respelled(k: Moves, *names: str) -> None:
    """Files in ``music/``, planned into ``Music/``."""
    for name in names:
        k.add(f"music/{name}.mp3", artist="Music", title=f"{name}2")
    k.save(custom("{artist}", "{title}"))
    k.preview()
    k.plan()


class TestAFolderBeingRespelled:
    def test_one_approved_alone_waits_for_the_rest_of_the_folder(self, k: Moves) -> None:
        respelled(k, "a", "b", "c")
        k.approve("music/a.mp3")

        row = k.rows()["music/a.mp3"]
        detail = get(k.client, f"/actions/{row['id']}")
        ready = get(k.client, "/batches/readiness")

        assert (row["blocked"], row["waiting_count"], detail["waiting_count"]) == (None, 2, 2)
        assert [(p["target_path"], p["reason"], p["applies"]) for p in detail["predecessors"]] == [
            ("music/b.mp3", "same_folder_spelling", False),
            ("music/c.mp3", "same_folder_spelling", False),
        ]
        assert (ready["ready"]["operations"], ready["left_out"]["total"]) == (0, 1)
        assert list(k.rows(stage="held_up")) == ["music/a.mp3"]
        assert list(k.rows(waiting=True)) == ["music/a.mp3"]
        assert k.client.post(f"{API}/batches").status_code == 409

    def test_a_folder_approved_in_full_waits_for_nothing(self, k: Moves) -> None:
        respelled(k, "a", "b", "c")

        # One at a time and then in bulk: neither is refused for the others.
        k.approve("music/a.mp3")
        bulk = k.bulk()
        post(
            k.client,
            f"/actions/decisions/previews/{bulk['id']}/confirm",
            {"expected_count": bulk["eligible"]},
        )

        assert bulk["eligible"] == 2
        assert [row["waiting_count"] for row in k.rows().values()] == [0, 0, 0]
        assert list(k.rows(stage="approved_ready")) == [f"music/{n}.mp3" for n in "abc"]
        assert [op[2] for op in k.operations()] == [[], [], []]

    def test_an_open_batch_notices_a_folder_mate_losing_its_approval(self, k: Moves) -> None:
        respelled(k, "a", "b")
        k.approve("music/a.mp3", "music/b.mp3")
        batch = assemble(k.client)

        k.revoke(k.rows()["music/b.mp3"]["id"])
        confirmed = confirm(k.client, batch)

        assert (confirmed.status_code, confirmed.json()["code"]) == (409, "batch_changed")
        changes = confirmed.json()["changes"]["items"]
        assert {(c["target_path"], c["code"]) for c in changes} >= {
            ("music/a.mp3", "waiting"),
            ("music/b.mp3", "approval_ended"),
        }

    def test_a_copy_in_the_old_folder_that_is_being_removed_counts_as_leaving(
        self, k: Moves
    ) -> None:
        keeper = k.add("in/T.mp3", artist="Music", title="T", album="L")
        duplicate = k.add("music/T.mp3", artist="Music", title="T")
        k.catalogue.group(keeper, duplicate)
        k.catalogue.run()
        removal = f"/actions/{k.catalogue.current()['state']}/decision"
        post(k.client, removal, {"verdict": "approved"})
        k.save(custom("{artist}", "{title}"))
        k.preview()
        k.plan()
        k.approve("in/T.mp3")
        assert k.rows()["in/T.mp3"]["waiting_count"] == 0

        post(k.client, removal + "/revoke")

        assert k.rows()["in/T.mp3"]["waiting_count"] == 1


def test_a_waiting_predecessor_does_not_apply(k: Moves) -> None:
    planned(k, **{"1": "2", "2": "3", "3": "4"})
    k.approve("1.mp3", "2.mp3")

    detail = get(k.client, f"/actions/{k.rows()['1.mp3']['id']}")

    assert detail["waiting_count"] == 1
    assert [(p["target_path"], p["applies"]) for p in detail["predecessors"]] == [("2.mp3", False)]


@pytest.mark.parametrize("changed", ["template", "reserved_places"])
def test_a_setting_saved_while_planning_runs_shows_on_the_moves(
    k: Moves, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    k.add("a.mp3", title="one", artist="X")
    k.save()
    k.preview()
    queued = k.request("", 1, 0).json()
    work_out = moves.work_out

    def racing(*args: Any) -> Any:
        found = work_out(*args)
        if changed == "template":
            k.save(custom("{artist}", "{title}"))
        else:
            with k.catalogue.factory.begin() as session:
                session.execute(update(Library).values(exclusions=["elsewhere"]))
        return found

    monkeypatch.setattr(moves, "work_out", racing)

    assert k.run_job(queued["job_id"])["state"] == "succeeded"

    code = "template_changed" if changed == "template" else "places_changed"
    assert k.standing()["a.mp3"] == (code, None)


@pytest.mark.parametrize("gone", [True, False], ids=["file_missing", "already_at_its_name"])
def test_planning_can_end_moves_when_there_is_nothing_to_plan(k: Moves, gone: bool) -> None:
    file, revision = k.add("a.mp3", title="one")
    k.add("z.mp3", title="z")
    k.save()
    k.preview()
    k.plan()
    k.approve("a.mp3")
    with k.catalogue.factory.begin() as session:
        if gone:
            session.execute(update(File).where(File.id == file).values(state="missing"))
    if not gone:
        k.catalogue.retag(revision, title="a")
        k.save(BY_TITLE | {"track_digits": 3})
    k.preview()

    found = k.check()
    detail = k.plan()

    assert (found["moves"], found["will_end"], found["problems"]) == (0, 1, [])
    assert (detail["planned"], detail["ended"], detail["approvals_ended"]) == (0, 1, 1)
    assert k.rows() == {}


def test_a_move_held_by_a_possible_removal_is_not_offered_for_planning_again(
    k: Moves, monkeypatch: pytest.MonkeyPatch
) -> None:
    told: list[Facts] = []

    def note(listed: list[JourneyStage], facts: Facts) -> Any:
        told.append(facts)
        return next_step(listed, facts)

    monkeypatch.setattr(workspace_routes, "next_step", note)
    keeper = k.add("in/keeper.mp3", artist="A", title="Kept", album="L")
    copy = k.add("in/copy.mp3", artist="A", title="Copy")
    k.save()
    k.preview()
    k.plan()

    k.catalogue.group(keeper, copy)
    k.catalogue.run()
    get(k.client, "/workspace")

    assert k.standing()["in/copy.mp3"] == ("may_be_removed", None)
    assert told[-1].moves_lapsed == 0


def moves_only(**facts: Any) -> Facts:
    """A library with a duplicate check and a preview, and only the stages for moves in play."""
    return Facts(
        scan_completed=True,
        eligible_files=1,
        analysed=True,
        previewed=True,
        skipped=SKIPPABLE,
        **facts,
    )


@pytest.mark.parametrize(
    ("moves_facts", "approving", "batching"),
    [
        ({"moves_ready": 1}, "approve_moves", None),
        ({"moves_approved_ready": 1}, "simulate", "batch"),
        ({"moves_lapsed": 1}, "replan_moves", None),
        ({"moves_approved_ready": 1, "open_batch": "draft"}, "simulate", "confirm_batch"),
        ({}, "simulate", None),
    ],
)
def test_moves_are_offered_before_a_first_simulation(
    moves_facts: dict[str, Any], approving: str, batching: str | None
) -> None:
    facts = moves_only(**moves_facts)

    listed = stages(facts)
    advice = {stage.key: stage.advice for stage in listed}

    assert (approve := advice["approve"]) is not None
    assert approve.key == approving
    batch = advice["batch"]
    assert (None if batch is None else batch.key) == batching
    # Artists and tag problems are not known without one, and that stage is earlier.
    step = next_step(listed, facts)
    assert (step.key, step.stage) == ("simulate", "tidy")


class TestCountedApart:
    def test_a_simulation_leaves_moves_approvals_and_conflicts_alone(self, k: Moves) -> None:
        pair_of_copies(k.catalogue, "in")
        k.catalogue.run()
        k.add("a.mp3", title="one")
        k.add("b.mp3", title="two")
        k.save(custom("out", "{title}"))
        k.preview()
        k.plan()
        k.approve("a.mp3")

        def seen() -> tuple[Any, ...]:
            summary = get(k.client, "/actions/summary")
            return (
                k.standing(),
                decision_rows(k.catalogue),
                summary["conflicts"],
                summary["moves"],
            )

        before = seen()
        result = k.catalogue.run()

        assert seen() == before
        assert result.counters["approvals_ended"] == 0
        assert result.counters["proposals_withdrawn"] == 0

    def test_planning_approving_and_withdrawing_moves_leave_other_decisions_identical(
        self, k: Moves
    ) -> None:
        pair_of_copies(k.catalogue, "in")
        k.catalogue.run()
        removal = k.catalogue.current()["state"]
        post(k.client, f"/actions/{removal}/decision", {"verdict": "approved"})
        others = decision_rows(k.catalogue)
        k.add("a.mp3", title="one")
        k.save(custom("out", "{title}"))
        k.preview()

        k.plan()
        k.approve("a.mp3")
        k.revoke(k.rows()["a.mp3"]["id"])
        k.save(custom("", "{title}"))
        k.preview()
        k.plan()

        assert [row for row in decision_rows(k.catalogue) if row[0] == others[0][0]] == others
        assert get(k.client, f"/actions/{removal}")["decision"]["verdict"] == "approved"

    def test_counts_lists_bulk_and_workspace_agree(self, k: Moves) -> None:
        pair_of_copies(k.catalogue, "in")
        k.catalogue.run()

        def figures() -> dict[str, tuple[int, Any]]:
            workspace = get(k.client, "/workspace")
            return {
                f["key"]: (f["count"], f["opens"])
                for state in workspace["states"]
                for f in state["figures"]
                if f["unit"] == "proposal"
            }

        def listed_total(opens: dict[str, Any]) -> int:
            return int(get(k.client, "/actions", **opens["filters"])["total"])

        def totals() -> tuple[Any, ...]:
            summary = get(k.client, "/actions/summary")
            return (
                get(k.client, "/actions")["total"],
                summary["by_status"],
                summary["by_decision"],
                summary["files_affected"],
                {key: value for key, value in figures().items() if "moves" not in key},
            )

        without = totals()
        assert not [key for key in figures() if key.startswith("moves")]
        for name, title in {"1": "2", "2": "3", "3": "4", "a": "one", "b": "two"}.items():
            k.add(f"{name}.mp3", title=title)
        k.save(custom("", "{title}"))
        k.preview()
        k.plan()
        k.approve("1.mp3", "a.mp3")

        assert totals() == without
        now = figures()
        moved = {key: value for key, value in now.items() if key.startswith("moves")}
        assert {key: value[0] for key, value in moved.items()} == {
            "moves_ready_to_approve": get(k.client, "/actions/summary")["moves"]["undecided"],
            "moves_approved_ready": 1,
            "moves_held_up": 1,
        }
        for key, (count, opens) in now.items():
            assert listed_total(opens) == count, key
        bulk = k.bulk(stage="ready_to_approve")
        assert (bulk["matched"], bulk["eligible"]) == (moved["moves_ready_to_approve"][0],) * 2

        def grouped(**params: str) -> list[str]:
            found = get(k.client, "/actions/groups", group_by="type", **params)["groups"]
            return [group["label"] for group in found]

        assert "Move or rename" not in grouped()
        assert grouped(type="move_file") == ["Move or rename"]

    def test_the_next_step_is_told_about_moves(
        self, k: Moves, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        told: list[Facts] = []

        def note(listed: list[JourneyStage], facts: Facts) -> Any:
            told.append(facts)
            return next_step(listed, facts)

        monkeypatch.setattr(workspace_routes, "next_step", note)
        planned(k, a="one", b="two")
        k.approve("a.mp3")
        get(k.client, "/workspace")
        k.save(BY_TITLE | {"track_digits": 3})
        get(k.client, "/workspace")

        assert [(f.moves_ready, f.moves_approved_ready, f.moves_lapsed) for f in told] == [
            (1, 1, 0),
            (0, 0, 2),
        ]


@pytest.mark.parametrize(
    ("moves_facts", "key", "title"),
    [
        ({"moves_lapsed": 1, "moves_ready": 2}, "replan_moves", "Plan 1 move again"),
        (
            {"moves_ready": 2000, "moves_approved_ready": 1},
            "approve_moves",
            "Review 2,000 planned moves",
        ),
        (
            {"moves_approved_ready": 2, "approved_ready": 1},
            "batch",
            "Put together a batch of 3 approved changes",
        ),
    ],
)
def test_the_next_step_offers_the_moves(moves_facts: dict[str, Any], key: str, title: str) -> None:
    facts = moves_only(simulated=True, **moves_facts)

    step = next_step(stages(facts), facts)

    assert (step.key, step.title) == (key, title)


def _snapshot(music: Path) -> dict[str, tuple[str, int]]:
    return {
        str(p.relative_to(music)): (
            hashlib.sha256(p.read_bytes()).hexdigest(),
            p.stat().st_mtime_ns,
        )
        for p in sorted(music.rglob("*"))
        if p.is_file()
    }


def test_planning_approving_and_batching_a_read_only_library_changes_nothing(
    catalogue: Catalogue, tmp_path: Path
) -> None:
    source = next(p for p in sorted(FIXTURES.rglob("*.mp3")) if "malformed" not in p.name)
    music = tmp_path / "music"
    (music / "in").mkdir(parents=True)
    shutil.copy(source, music / "in" / "a.mp3")
    tags = ID3(music / "in" / "a.mp3")
    tags.delall("TIT2")
    tags.delall("TPE1")
    tags.add(TIT2(encoding=3, text="Title"))
    tags.add(TPE1(encoding=3, text="Artist"))
    tags.save(music / "in" / "a.mp3")
    with catalogue.factory.begin() as session:
        session.execute(update(Library).values(root_path=str(music)))
    Scanner(catalogue.factory, assets_dir=tmp_path / "assets").scan(
        catalogue.library_id, mode=ScanMode.FULL
    )
    for path in [*music.rglob("*"), music]:
        path.chmod(path.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    before = _snapshot(music)
    try:
        with signed_in(catalogue) as client:
            k = Moves(catalogue, client)
            k.save()
            k.preview()
            k.plan()
            k.approve("in/a.mp3")
            batch = assemble(client)
            assert confirm(client, batch).status_code == 200

        assert _snapshot(music) == before
    finally:
        for path in [music, *music.rglob("*")]:
            path.chmod(path.stat().st_mode | stat.S_IWUSR)


def test_the_downgrade_removes_moves_their_decisions_and_their_batch(
    catalogue: Catalogue, test_database_url: str
) -> None:
    pair_of_copies(catalogue, "in")
    catalogue.run()
    removal = catalogue.current()["state"]
    with signed_in(catalogue) as client:
        k = Moves(catalogue, client)
        post(client, f"/actions/{removal}/decision", {"verdict": "approved"})
        k.add("a.mp3", title="one")
        k.save(custom("out", "{title}"))
        k.preview()
        k.plan()
        k.approve("a.mp3")
        k.bulk("revoke", decision="approved")
        assemble(client)
    others = [row for row in decision_rows(catalogue) if row[2] == removal]
    catalogue.engine.dispose()
    config = alembic_config(test_database_url)

    alembic_command.downgrade(config, "0020")

    with sessionmaker(catalogue.engine)() as session:
        kept = session.execute(text("SELECT type FROM action WHERE status = 'proposed'")).scalars()
        assert "move_file" not in set(kept)
        assert session.scalar(text("SELECT count(*) FROM batch")) == 0
        decided = session.execute(text("SELECT action_id FROM action_decision")).scalars().all()
        assert decided == [row[2] for row in others]
    catalogue.engine.dispose()
    alembic_command.upgrade(config, "head")
    assert current_revision(catalogue.engine) == expected_head()


def test_a_place_key_is_the_normalised_destination(k: Moves) -> None:
    k.add("a.mp3", title="ÉTÉ")
    k.save()
    k.preview()
    k.plan()

    with k.catalogue.factory() as session:
        assert session.scalar(select(ActionMove.place_key)) == normalise_path("ÉTÉ.mp3")
    assert set(moves.LEFT_MEANING) >= {"swap", "clash", "may_be_removed", "rejected_before"}
    assert k.count(SimulationRun) == 0
    assert k.count(ActionDecision) == 0
