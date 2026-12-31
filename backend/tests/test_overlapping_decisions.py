"""Decisions on groups that share files: ADR-0109 and ADR-0110, through the routes.

The shape is two byte-identical copies that are also in a wider identical-audio
group, whose keeper is neither of them.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from tests.planning_catalogue import PASSWORD
from trackledger.analysis.review import decide_pair, pair_group_key
from trackledger.api.app import create_app
from trackledger.jobs.keeper_batch import make_keeper_handler
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    KeeperOutcome,
    KeeperRecommendation,
    PairVerdict,
)
from trackledger.persistence.catalogue import File, FileRevision
from trackledger.persistence.planning import Action, SimulationRun

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

KEEPER, ONE, TWO = "z/keeper.mp3", "a/one.mp3", "b/two.mp3"
ACCEPTED = {KEEPER: "keeper", ONE: "unwanted", TWO: "unwanted"}
API = "/api/v1/duplicates"


class Nested:
    """``wide`` holds all three copies; ``small`` holds the two byte-identical ones."""

    def __init__(self, catalogue: Catalogue, client: TestClient) -> None:
        self.catalogue = catalogue
        self.client = client
        self.copies = {path: catalogue.file(path, artist="A", title="T") for path in (ONE, TWO)}
        self.copies[KEEPER] = catalogue.file(KEEPER, artist="A", title="T", album="L")
        self.wide = self._group("payload", KEEPER, [KEEPER, ONE, TWO])
        self.small = self._group("bytes", ONE, [ONE, TWO])

    def _group(self, relation: str, recommended: str, paths: list[str]) -> str:
        key = f"{relation}:{uuid.uuid4().hex}"
        with self.catalogue.factory.begin() as session:
            group = DuplicateGroup(
                library_id=self.catalogue.library_id,
                group_key=key,
                relation=relation,
                relation_version="v1",
                comparison_domain="test",
                shared_value=uuid.uuid4().hex,
                member_count=len(paths),
                total_bytes=1,
            )
            session.add(group)
            session.flush()
            for path in paths:
                file_id, revision_id = self.copies[path]
                session.add(
                    DuplicateGroupMember(
                        group_id=group.id, file_id=file_id, revision_id=revision_id
                    )
                )
            session.add(
                KeeperRecommendation(
                    library_id=self.catalogue.library_id,
                    group_key=key,
                    outcome=KeeperOutcome.RECOMMENDED.value,
                    recommended_file_id=self.copies[recommended][0],
                    reason_code="metadata_completeness",
                    explanation={"summary": "Better tagged."},
                )
            )
        return key

    def confirmed_pair(self, first: str, second: str) -> str:
        revisions = (self.copies[first][1], self.copies[second][1])
        with self.catalogue.factory.begin() as session:
            decide_pair(session, self.catalogue.library_id, *revisions, PairVerdict.EQUIVALENT)
        return pair_group_key(*revisions)

    def decide(self, key: str, **answers: str) -> Any:
        """``answers`` by name: ``keeper``, ``one``, ``two`` or ``stranger``."""
        paths = {"keeper": KEEPER, "one": ONE, "two": TWO, "stranger": "c/stranger.mp3"}
        return self.client.post(
            f"{API}/group/decisions",
            json={
                "group_key": key,
                "decisions": [
                    {"file_id": str(self.copies[paths[name]][0]), "disposition": disposition}
                    for name, disposition in answers.items()
                ],
            },
        )

    def accept_wide_by_hand(self) -> None:
        response = self.decide(self.wide, keeper="keeper", one="unwanted", two="unwanted")
        assert response.status_code == 200, response.text

    def bulk(self, *keys: str, dry_run: bool = False) -> dict[str, Any]:
        response = self.client.post(
            f"{API}/bulk/accept-keepers", json={"group_keys": list(keys), "dry_run": dry_run}
        )
        assert response.status_code == 200, response.text
        return dict(response.json())

    def background(self) -> dict[str, Any]:
        """Preview, confirm and run the keeper job; returns its status."""
        preview = self.client.post(f"{API}/keeper-batches", json={}).json()
        url = f"{API}/keeper-batches/{preview['batch_id']}"
        self.client.post(url).raise_for_status()
        make_keeper_handler(self.catalogue.factory)(
            SimpleNamespace(
                payload={"batch_id": preview["batch_id"]},
                should_stop=lambda: False,
                checkpoint=lambda **_kwargs: None,
            )
        )
        return dict(self.client.get(url).json())

    def detail(self, key: str) -> dict[str, Any]:
        return dict(self.client.get(f"{API}/group", params={"key": key}).json())

    def dispositions(self, key: str) -> dict[str, str | None]:
        return {m["path"]: m["disposition"] for m in self.detail(key)["members"]}

    def history(self, key: str, path: str) -> list[dict[str, Any]]:
        file_id = str(self.copies[path][0])
        return [row for row in self.detail(key)["decision_history"] if row["file_id"] == file_id]

    def simulate(self) -> tuple[set[str], set[str]]:
        """The paths proposed for removal, and the reasons anything was held."""
        run = self.catalogue.run()
        paths = {file_id: path for path, (file_id, _revision) in self.copies.items()}
        with self.catalogue.factory() as session:
            removed = {
                paths[target]
                for target in session.scalars(
                    select(Action.target_file_id).where(
                        Action.type == "quarantine_file", Action.status == "proposed"
                    )
                )
            }
            held = set(session.get_one(SimulationRun, run.run_id).held)
        return removed, held


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    app = create_app(catalogue.settings, engine=catalogue.engine)
    with TestClient(app) as signed_in:
        signed_in.post(
            "/api/v1/auth/login", json={"username": "owner", "password": PASSWORD}
        ).raise_for_status()
        yield signed_in


@pytest.fixture
def nested(catalogue: Catalogue, client: TestClient) -> Nested:
    return Nested(catalogue, client)


@pytest.mark.parametrize("route", ["drawer", "bulk", "background"])
def test_the_wider_group_is_accepted_over_two_byte_identical_copies(
    nested: Nested, route: str
) -> None:
    if route == "drawer":
        nested.accept_wide_by_hand()
    elif route == "bulk":
        # The smaller group last: applied after the wider one it must not undo it.
        body = nested.bulk(nested.wide, nested.small)
        assert body["applied"] == [nested.wide], body["exceptions"]
    else:
        status = nested.background()
        assert [s for s in status["skips"] if s["group_key"] == nested.wide] == []

    assert nested.dispositions(nested.wide) == ACCEPTED


@pytest.mark.parametrize("route", ["drawer", "bulk"])
def test_an_earlier_smaller_keeper_is_removed_after_the_wider_group(
    nested: Nested, route: str
) -> None:
    if route == "drawer":
        nested.decide(nested.small, one="keeper", two="unwanted").raise_for_status()
        nested.accept_wide_by_hand()
    else:
        assert nested.bulk(nested.small)["applied"] == [nested.small]
        body = nested.bulk(nested.wide)
        assert body["applied"] == [nested.wide], body["exceptions"]

    removed, held = nested.simulate()

    assert removed == {ONE, TWO}
    assert "contradictory_decisions" not in held
    earlier = nested.history(nested.small, ONE)
    assert [(row["disposition"], row["revoked_at"] is not None) for row in earlier] == [
        ("keeper", True)
    ]


@pytest.mark.parametrize("route", ["bulk", "background"])
@pytest.mark.parametrize("chosen", ["keeper", "retain"])
def test_a_bulk_accept_skips_a_group_over_a_hand_made_keep_and_names_the_file(
    nested: Nested, route: str, chosen: str
) -> None:
    nested.decide(nested.small, one=chosen).raise_for_status()

    if route == "bulk":
        body = nested.bulk(nested.wide)
        assert body["groups_applied"] == 0
        skips = body["exceptions"]
    else:
        skips = nested.background()["skips"]
    (reason,) = [s["reason"] for s in skips if s["group_key"] == nested.wide]

    assert ONE in reason
    assert nested.dispositions(nested.small)[ONE] == chosen
    assert set(nested.dispositions(nested.wide).values()) == {None}

    # The same answers made by hand do replace it.
    nested.accept_wide_by_hand()
    assert nested.dispositions(nested.small)[ONE] is None
    (earlier,) = nested.history(nested.small, ONE)
    assert earlier["disposition"] == chosen and earlier["revoked_at"] is not None


def test_a_bulk_accept_leaves_an_agreeing_hand_answer_as_the_owners(nested: Nested) -> None:
    nested.decide(nested.small, two="unwanted").raise_for_status()

    body = nested.bulk(nested.wide)

    assert body["applied"] == [nested.wide], body["exceptions"]
    (answer,) = nested.history(nested.small, TWO)
    assert (answer["source"], answer["revoked_at"]) == ("owner", None)


def test_a_settled_smaller_group_is_no_longer_waiting(nested: Nested) -> None:
    nested.accept_wide_by_hand()
    client = nested.client

    waiting = client.get(f"{API}/groups", params={"decision_status": "undecided"}).json()
    assert [g["group_key"] for g in waiting["groups"]] == []
    listed = {g["group_key"]: g for g in client.get(f"{API}/groups").json()["groups"]}
    assert listed[nested.small]["needs_review"] is False
    assert listed[nested.small]["settled_by"] == nested.wide
    assert listed[nested.wide]["settled_by"] is None
    assert nested.detail(nested.small)["settled_by"] == nested.wide
    assert client.get(f"{API}/summary").json()["groups"]["awaiting_review"] == 0
    assert nested.bulk(nested.small, dry_run=True)["groups_to_apply"] == 0
    assert client.post(f"{API}/keeper-batches", json={}).json()["groups_to_apply"] == 0


def test_a_confirmed_pair_never_supplies_the_surviving_copy(nested: Nested) -> None:
    nested.copies["c/stranger.mp3"] = nested.catalogue.file("c/stranger.mp3")
    pair = nested.confirmed_pair(ONE, "c/stranger.mp3")
    nested.decide(pair, stranger="keeper").raise_for_status()

    response = nested.decide(nested.small, one="unwanted", two="unwanted")

    assert response.status_code == 409
    assert set(nested.dispositions(nested.small).values()) == {None}


def test_the_surviving_copy_cannot_be_marked_not_wanted_afterwards(nested: Nested) -> None:
    nested.accept_wide_by_hand()
    nested.copies["c/stranger.mp3"] = nested.catalogue.file("c/stranger.mp3")
    # A pair of its own keeps a copy, so only the identical-audio set can refuse.
    pair = nested.confirmed_pair(KEEPER, "c/stranger.mp3")

    response = nested.decide(pair, keeper="unwanted")

    assert response.status_code == 409, response.text
    assert KEEPER in response.json()["message"]
    assert nested.dispositions(pair)[KEEPER] is None
    assert nested.dispositions(nested.wide) == ACCEPTED


@pytest.mark.parametrize("fault", ["missing", "unplayable"])
def test_a_kept_copy_that_is_missing_or_unplayable_does_not_protect_the_others(
    nested: Nested, fault: str
) -> None:
    nested.decide(nested.wide, keeper="keeper").raise_for_status()
    file_id, revision_id = nested.copies[KEEPER]
    with nested.catalogue.factory.begin() as session:
        if fault == "missing":
            session.execute(update(File).where(File.id == file_id).values(state="missing"))
        else:
            session.execute(
                update(FileRevision)
                .where(FileRevision.id == revision_id)
                .values(parse_status="unreadable")
            )

    response = nested.decide(nested.small, one="unwanted", two="unwanted")

    assert response.status_code == 409, response.text


@pytest.mark.parametrize(("playable", "keep"), [(True, KEEPER), (False, ONE)])
def test_a_refusal_names_the_files_and_which_to_keep(
    nested: Nested, playable: bool, keep: str
) -> None:
    if not playable:
        with nested.catalogue.factory.begin() as session:
            session.execute(
                update(FileRevision)
                .where(FileRevision.id == nested.copies[KEEPER][1])
                .values(parse_status="unreadable")
            )

    response = nested.decide(nested.wide, keeper="unwanted", one="unwanted", two="unwanted")

    assert response.status_code == 409
    body = response.json()
    (conflict,) = [c for c in body["details"]["conflicts"] if c["group_key"] == nested.wide]
    assert {f["path"] for f in conflict["files"]} == {KEEPER, ONE, TWO}
    assert conflict["keep"] == {"file_id": str(nested.copies[keep][0]), "path": keep}
    for path in (KEEPER, ONE, TWO):
        assert path in body["message"]
    assert f"Keep {keep}" in body["message"]


def test_a_keep_another_group_relies_on_is_withdrawn_only_after_the_removals(
    nested: Nested,
) -> None:
    nested.decide(nested.small, one="keeper").raise_for_status()
    nested.accept_wide_by_hand()

    def withdraw(path: str) -> Any:
        (row,) = [r for r in nested.history(nested.wide, path) if r["revoked_at"] is None]
        return nested.client.post(f"{API}/decisions/{row['id']}/revoke")

    refused = withdraw(KEEPER)
    assert refused.status_code == 409, refused.text
    message = refused.json()["message"]
    assert "Not wanted" in message
    assert ONE in message and TWO in message

    for path in (ONE, TWO, KEEPER):
        response = withdraw(path)
        assert response.status_code == 200, response.text

    # The earlier answer does not come back: the smaller group waits again.
    assert set(nested.dispositions(nested.small).values()) == {None}
    waiting = nested.client.get(f"{API}/groups", params={"decision_status": "undecided"}).json()
    assert {g["group_key"] for g in waiting["groups"]} == {nested.wide, nested.small}


def test_nothing_is_removed_once_the_kept_copy_has_gone(nested: Nested) -> None:
    nested.accept_wide_by_hand()
    with nested.catalogue.factory.begin() as session:
        session.execute(
            update(File).where(File.id == nested.copies[KEEPER][0]).values(state="missing")
        )
        # The next analysis drops a missing file from its groups.
        session.execute(
            delete(DuplicateGroupMember).where(
                DuplicateGroupMember.file_id == nested.copies[KEEPER][0]
            )
        )

    removed, held = nested.simulate()

    assert removed == set()
    assert "no_surviving_copy" in held
