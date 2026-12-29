"""The frozen execution batch (ADR-0041 to ADR-0045).

What the database roles may do to a batch is in ``test_roles_integration``.
"""

from __future__ import annotations

import ast
import threading
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select, update

from tests.planning_catalogue import pair_of_copies
from tests.test_planning_decisions import (
    _reread,
    decide,
    genre_choice,
    removals,
    signed_in,
    standing,
)
from trackledger.api import batch_routes
from trackledger.jobs.worker import Worker
from trackledger.persistence.catalogue import FileRevision, Library
from trackledger.persistence.engine import create_database_engine
from trackledger.persistence.models import Job
from trackledger.persistence.planning import Action, Batch, BatchAction, Verdict
from trackledger.planning import batches, decisions

if TYPE_CHECKING:
    from collections.abc import Callable

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1"


def dependent_pair(catalogue: Catalogue, folder: str = "a") -> None:
    """A copy with a genre its keeper lacks: its removal waits for that tag edit.

    ``copy.mp3`` sorts before ``keeper.mp3``, so path order alone would put the
    removal first.
    """
    _keeper, copy = pair_of_copies(catalogue, folder)
    catalogue.retag(copy, genre="House")


def approve_all(catalogue: Catalogue) -> None:
    for ident in catalogue.current().values():
        decide(catalogue, ident, Verdict.APPROVED)


def approve_everything(catalogue: Catalogue) -> None:
    """As ``approve_all``, for several folders: ``current()`` keeps one id per facet."""
    for ident, (status, _reason, _facet) in catalogue.published().items():
        if status == "proposed":
            decide(catalogue, ident, Verdict.APPROVED)


def revoke(catalogue: Catalogue, action_id: uuid.UUID) -> None:
    with catalogue.factory.begin() as session:
        decisions.revoke(session, catalogue.library_id, action_id)


def tag_edit(catalogue: Catalogue) -> uuid.UUID:
    with catalogue.factory() as session:
        action: Action = session.scalars(select(Action).where(Action.facet == "genre")).one()
    return action.id


def assemble(client: TestClient) -> dict[str, Any]:
    response = client.post(f"{API}/batches")
    assert response.status_code == 201, response.text
    return dict(response.json())


def confirm(client: TestClient, batch: dict[str, Any], manifest_hash: str | None = None) -> Any:
    body = {"manifest_hash": manifest_hash or batch["manifest_hash"]}
    return client.post(f"{API}/batches/{batch['id']}/confirm", json=body)


def read(client: TestClient, path: str) -> dict[str, Any]:
    response = client.get(f"{API}{path}")
    assert response.status_code == 200, response.text
    return dict(response.json())


def stored(catalogue: Catalogue) -> list[tuple[Any, ...]]:
    """Every frozen row, with the hash sealing it."""
    with catalogue.factory() as session:
        return [
            tuple(row)
            for row in session.execute(
                select(Batch.manifest_hash, *BatchAction.__table__.c)
                .join(BatchAction, BatchAction.batch_id == Batch.id)
                .order_by(Batch.created_at, BatchAction.position)
            )
        ]


def count(catalogue: Catalogue, model: type[Any]) -> int:
    with catalogue.factory() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


def codes(reasons: list[dict[str, Any]]) -> dict[str, int]:
    return {reason["code"]: reason["count"] for reason in reasons}


def maintain(catalogue: Catalogue) -> None:
    Worker(catalogue.settings, "analysis", engine=catalogue.engine)._maintain()


class TestAssembly:
    @pytest.mark.parametrize("then", [None, _reread], ids=["current", "lapsed"])
    def test_an_approval_in_a_conflict_blocks_and_every_side_is_named(
        self, catalogue: Catalogue, then: Callable[[Catalogue], None] | None
    ) -> None:
        pair_of_copies(catalogue, "z")
        house, techno = genre_choice(catalogue)
        decide(catalogue, removals(catalogue)["z"], Verdict.APPROVED)

        with signed_in(catalogue) as client:
            # The two genres contradict each other, but nobody has approved either.
            batch = assemble(client)
            assert batch["operation_count"] == 1
            client.post(f"{API}/batches/{batch['id']}/discard")

            decide(catalogue, house, Verdict.APPROVED, reject_competing=[techno])
            revoke(catalogue, techno)
            if then:
                then(catalogue)
            readiness = read(client, "/batches/readiness")
            refused = client.post(f"{API}/batches")

        assert (refused.status_code, refused.json()["code"]) == (409, "unresolved_conflicts")
        assert not readiness["can_assemble"]
        for conflicts in (readiness["conflicts"], refused.json()["conflicts"]):
            assert set(conflicts["action_ids"]) == {str(house), str(techno)}
            named = {entry["id"] for item in conflicts["items"] for entry in item["competing"]}
            assert str(techno) in named
        assert count(catalogue, Batch) == 1

    def test_waiting_and_lapsed_approvals_are_left_out_and_say_why(
        self, catalogue: Catalogue
    ) -> None:
        dependent_pair(catalogue, "a")
        pair_of_copies(catalogue, "b")
        pair_of_copies(catalogue, "c")
        catalogue.run()
        ids = removals(catalogue)
        approve_everything(catalogue)
        revoke(catalogue, tag_edit(catalogue))
        revoke(catalogue, ids["c"])
        with catalogue.factory.begin() as session:
            lapsed = session.get_one(Action, ids["b"]).target_revision_id
            session.execute(
                update(FileRevision)
                .where(FileRevision.id == lapsed)
                .values(observed_at=func.clock_timestamp())
            )
        expected = {"source_changed": 1, "waiting": 1}

        with signed_in(catalogue) as client:
            nothing = client.post(f"{API}/batches")
            decide(catalogue, ids["c"], Verdict.APPROVED)
            readiness = read(client, "/batches/readiness")
            batch = assemble(client)
            again = client.post(f"{API}/batches")
            operations = read(client, f"/batches/{batch['id']}/operations")["operations"]

        assert (nothing.status_code, nothing.json()["code"]) == (409, "nothing_ready")
        assert codes(nothing.json()["left_out"]["reasons"]) == expected
        assert codes(readiness["left_out"]["reasons"]) == expected
        assert [o["action_id"] for o in operations] == [str(ids["c"])]
        assert (again.json()["code"], again.json()["batch_id"]) == ("batch_open", batch["id"])

    def test_the_review_counts_by_kind_names_files_and_orders_edits_before_removals(
        self, catalogue: Catalogue
    ) -> None:
        dependent_pair(catalogue, "a")
        pair_of_copies(catalogue, "b")
        catalogue.run()
        approve_everything(catalogue)

        with signed_in(catalogue) as client:
            ready = read(client, "/batches/readiness")["ready"]
            batch = assemble(client)
            url = f"/batches/{batch['id']}/operations"
            listed = read(client, url)["operations"]
            filtered = read(client, f"{url}?type=quarantine_file&page_size=1&page=1")
            files = read(client, f"{url}?view=files")["files"]

        kinds = {"quarantine_file": 2, "set_tag_fields": 1}
        assert ready == {"operations": 3, "files_affected": 3, "by_type": kinds}
        assert (batch["by_type"], batch["files_affected"], batch["dependency_count"]) == (
            kinds,
            3,
            1,
        )
        assert [(o["type"], o["target_path"]) for o in listed] == [
            ("set_tag_fields", "a/keeper.mp3"),
            ("quarantine_file", "a/copy.mp3"),
            ("quarantine_file", "b/copy.mp3"),
        ]
        edit = {"position": 1, "type": "set_tag_fields", "facet": "genre"}
        assert [o["runs_after"] for o in listed] == [
            [],
            [edit | {"target_path": "a/keeper.mp3"}],
            [],
        ]
        # A predecessor is named even when the page and the filter leave it out.
        assert (filtered["total"], filtered["pages"]) == (2, 2)
        assert filtered["operations"][0]["runs_after"] == listed[1]["runs_after"]
        assert [(f["path"], f["count"], f["types"]) for f in files] == [
            ("a/copy.mp3", 1, ["quarantine_file"]),
            ("a/keeper.mp3", 1, ["set_tag_fields"]),
            ("b/copy.mp3", 1, ["quarantine_file"]),
        ]

    def test_two_assemblies_at_once_make_one_batch(self, catalogue: Catalogue) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        outcome: list[str] = []

        def rival() -> None:
            try:
                with catalogue.factory.begin() as session:
                    batches.assemble(session, catalogue.library_id)
                outcome.append("assembled")
            except batches.BatchRefusedError as refused:
                outcome.append(refused.code)

        thread = threading.Thread(target=rival, daemon=True)
        with catalogue.factory.begin() as session:
            batches.assemble(session, catalogue.library_id)
            thread.start()
            thread.join(timeout=1)
            waited = thread.is_alive()
        thread.join(timeout=30)

        assert waited
        assert outcome == ["batch_open"]
        assert count(catalogue, Batch) == 1


class TestFrozen:
    def test_later_decisions_and_simulations_are_reported_and_alter_nothing(
        self, catalogue: Catalogue
    ) -> None:
        dependent_pair(catalogue, "a")
        _keeper, superseded = pair_of_copies(catalogue, "b")
        catalogue.run()
        approve_everything(catalogue)

        with signed_in(catalogue) as client:
            batch = assemble(client)
            frozen = stored(catalogue)
            assert read(client, f"/batches/{batch['id']}/changes")["still_matches"]

            revoke(catalogue, tag_edit(catalogue))
            pair_of_copies(catalogue, "new")
            catalogue.retag(superseded, genre="Techno")
            # Must complete although the batch names a proposal it retires.
            catalogue.run()
            decide(catalogue, removals(catalogue)["new"], Verdict.APPROVED)
            changes = read(client, f"/batches/{batch['id']}/changes")
            after = read(client, f"/batches/{batch['id']}")

        assert stored(catalogue) == frozen
        assert after == batch
        assert not changes["still_matches"]
        assert changes["approved_since"] == 1
        assert [(i["target_path"], i["code"]) for i in changes["items"]] == [
            ("a/keeper.mp3", "approval_ended"),
            ("a/copy.mp3", "waiting"),
            ("b/copy.mp3", "approval_ended"),
        ]

    @pytest.mark.parametrize(
        ("happens", "code"),
        [
            ("read_again", "source_changed"),
            ("withdrawn", "approval_ended"),
            # The batch relied on the earlier approval, not on any approval.
            ("approved_again", "approval_ended"),
        ],
    )
    def test_a_batch_that_no_longer_holds_cannot_be_confirmed(
        self, catalogue: Catalogue, happens: str, code: str
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        ident = removals(catalogue)["a"]

        with signed_in(catalogue) as client:
            batch = assemble(client)
            if happens == "read_again":
                _reread(catalogue)
            else:
                revoke(catalogue, ident)
            if happens == "approved_again":
                decide(catalogue, ident, Verdict.APPROVED)
            refused = confirm(client, batch)
            after = read(client, f"/batches/{batch['id']}")

        assert (refused.status_code, refused.json()["code"]) == (409, "batch_changed")
        assert codes(refused.json()["changes"]["reasons"]) == {code: 1}
        assert after == batch

    def test_a_different_music_folder_stops_confirmation_and_changes_nothing(
        self, catalogue: Catalogue, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        with catalogue.factory.begin() as session:
            session.get_one(Library, catalogue.library_id).mount_identity = "8:1:ext4"
        monkeypatch.setattr(batch_routes, "identity_of", lambda _path: "9:7:nfs")

        with signed_in(catalogue) as client:
            batch = assemble(client)
            refused = confirm(client, batch)
            after = read(client, f"/batches/{batch['id']}")
            # A folder that cannot be identified is not known to be different.
            monkeypatch.setattr(batch_routes, "identity_of", lambda _path: None)
            accepted = confirm(client, batch)

        assert (refused.status_code, refused.json()["code"]) == (409, "library_mount_changed")
        assert after == batch
        assert accepted.status_code == 200, accepted.text
        with catalogue.factory() as session:
            assert session.get_one(Library, catalogue.library_id).mount_identity == "8:1:ext4"

    @pytest.mark.parametrize(
        ("tampered", "code"), [(False, "manifest_mismatch"), (True, "manifest_damaged")]
    )
    def test_only_the_batch_that_was_reviewed_can_be_confirmed(
        self, catalogue: Catalogue, tampered: bool, code: str
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)

        with signed_in(catalogue) as client:
            batch = assemble(client)
            if tampered:
                with catalogue.factory.begin() as session:
                    row = session.scalars(select(BatchAction)).one()
                    row.operation = row.operation | {"parameters": {"altered": True}}
            refused = confirm(client, batch, None if tampered else "0" * 64)
            after = read(client, f"/batches/{batch['id']}")

        assert (refused.status_code, refused.json()["code"]) == (409, code)
        assert after["state"] == "draft"


class TestConfirmation:
    def test_nothing_but_the_owners_confirm_request_confirms(self, catalogue: Catalogue) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)

        with signed_in(catalogue) as client:
            batch = assemble(client)
            pair_of_copies(catalogue, "b")
            catalogue.run()
            approve_everything(catalogue)
            maintain(catalogue)
            read(client, "/batches/readiness")
            read(client, f"/batches/{batch['id']}/changes")
            untouched = read(client, f"/batches/{batch['id']}")
            confirmed = confirm(client, batch).json()

        assert (untouched["state"], untouched["confirmed_at"]) == ("draft", None)
        assert (confirmed["state"], confirmed["confirmed_by"]) == ("confirmed", "owner")
        assert confirmed["confirmed_at"] > confirmed["created_at"]

    def test_only_the_batch_routes_can_reach_confirmation(self) -> None:
        """A job or a command that imported it would be a second way to confirm."""
        package = Path(batches.__file__).parents[1]
        users: dict[str, set[str]] = {}
        for path in package.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.ImportFrom):
                    names = {f"{node.module}.{alias.name}" for alias in node.names}
                elif isinstance(node, ast.Import):
                    names = {alias.name for alias in node.names}
                else:
                    continue
                for name in names:
                    if name.startswith("trackledger.planning.batches"):
                        users.setdefault(path.relative_to(package).as_posix(), set()).add(
                            name.removeprefix("trackledger.planning.").removeprefix("batches.")
                        )

        assert users == {
            "api/batch_routes.py": {"batches"},
            # Reads the open batch for the suggested next step.
            "api/workspace_routes.py": {"open_batch", "state_of"},
            "jobs/worker.py": {"prune_discarded"},
        }

    def test_a_confirmed_batch_survives_a_restart_and_starts_nothing(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        approved, jobs = standing(catalogue), count(catalogue, Job)
        with signed_in(catalogue) as client:
            batch = assemble(client)
            confirmed = confirm(client, batch).json()
            assert confirm(client, batch).json() == confirmed
        frozen = stored(catalogue)

        catalogue.engine.dispose()
        engine = create_database_engine(catalogue.settings)
        restarted = type(catalogue)(
            engine, catalogue.settings, catalogue.factory, catalogue.library_id
        )
        try:
            maintain(restarted)
            with signed_in(restarted) as client:
                assert read(client, f"/batches/{batch['id']}") == confirmed
        finally:
            engine.dispose()

        assert stored(catalogue) == frozen
        assert count(catalogue, Job) == jobs
        assert standing(catalogue) == approved

    def test_closing_keeps_the_approvals_and_only_discarded_drafts_are_pruned(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        approved = standing(catalogue)

        with signed_in(catalogue) as client:

            def close(batch: dict[str, Any], how: str) -> Any:
                return client.post(f"{API}/batches/{batch['id']}/{how}")

            first = assemble(client)
            assert close(first, "withdraw").json()["code"] == "not_confirmed"
            discarded = close(first, "discard").json()
            assert close(first, "discard").json() == discarded

            second = assemble(client)
            confirm(client, second)
            assert close(second, "discard").json()["code"] == "not_draft"
            withdrawn = close(second, "withdraw").json()
            assert close(second, "withdraw").json() == withdrawn
            for refused in (
                confirm(client, second),
                client.get(f"{API}/batches/{second['id']}/changes"),
            ):
                assert (refused.status_code, refused.json()["code"]) == (409, "batch_closed")

            third = assemble(client)
            maintain(catalogue)
            gone = client.get(f"{API}/batches/{first['id']}")
            unknown = confirm(client, third | {"id": str(uuid.uuid4())})
            kept = [read(client, f"/batches/{b['id']}")["state"] for b in (second, third)]

        assert (discarded["state"], withdrawn["state"]) == ("discarded", "withdrawn")
        assert (gone.status_code, unknown.status_code) == (404, 404)
        assert kept == ["withdrawn", "draft"]
        assert standing(catalogue) == approved
        assert count(catalogue, BatchAction) == 2

    def test_a_library_with_a_batch_can_still_be_deleted(self, catalogue: Catalogue) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        approve_all(catalogue)
        with catalogue.factory.begin() as session:
            batches.assemble(session, catalogue.library_id)

        with catalogue.factory.begin() as session:
            session.delete(session.get_one(Library, catalogue.library_id))

        assert (count(catalogue, Batch), count(catalogue, BatchAction)) == (0, 0)
