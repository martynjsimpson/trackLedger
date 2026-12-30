"""A declined value holds for the track's audio, and disturbs nothing else (WORK-076).

Real database, because what is covered is found by query and the promise about
approvals is kept by the simulation (ADR-0091, ADR-0092).
"""

from __future__ import annotations

import unicodedata
import uuid
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select

from tests.test_batches import approve_everything
from tests.test_metadata_answers import standing
from tests.test_planning_decisions import decide, signed_in
from tests.test_planning_tidying import counted
from trackledger.analysis.declines import declined_for
from trackledger.analysis.inheritance import suggest_inheritance
from trackledger.analysis.review import pair_group_key
from trackledger.persistence.analysis import (
    DeclinedValue,
    DuplicateGroup,
    DuplicateGroupMember,
    FileEvidence,
    InheritanceSuggestion,
    KeeperOutcome,
    KeeperRecommendation,
    PairDecision,
)
from trackledger.persistence.catalogue import Asset, FileArtwork, FileRevision, FileTags
from trackledger.persistence.planning import Action, ActionDependency, Verdict
from trackledger.planning import decisions

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1/duplicates"
IMAGE = "a" * 64

Copy = tuple[uuid.UUID, uuid.UUID]


def hears(catalogue: Catalogue, copy: Copy, audio: str) -> Copy:
    with catalogue.factory.begin() as session:
        session.add(
            FileEvidence(
                library_id=catalogue.library_id,
                file_id=copy[0],
                revision_id=copy[1],
                mechanism="payload",
                status="ok",
                value=audio,
                comparison_domain="mp3",
                algorithm="t",
                algorithm_version="1",
                config_hash="0" * 64,
            )
        )
    return copy


def track(catalogue: Catalogue, path: str, audio: str = "song", **tags: str) -> Copy:
    return hears(catalogue, catalogue.file(path, artist="A", title="T", **tags), audio)


def keeper(catalogue: Catalogue, path: str = "keeper.mp3") -> Copy:
    return track(catalogue, path, album="L", comment="c", bpm="1")


def art(catalogue: Catalogue, copy: Copy, sha256: str = IMAGE) -> None:
    with catalogue.factory.begin() as session:
        if session.get(Asset, sha256) is None:
            session.add(Asset(sha256=sha256, size_bytes=1, storage_key=sha256))
            session.flush()
        session.add(
            FileArtwork(
                revision_id=copy[1],
                position=0,
                picture_type=3,
                asset_sha256=sha256,
                source="embedded",
            )
        )


def suggestions(catalogue: Catalogue, kept: Copy, key: str) -> dict[str, InheritanceSuggestion]:
    """Recompute a group's suggestions, with ``kept`` recommended."""
    with catalogue.factory.begin() as session:
        row = session.scalar(
            select(KeeperRecommendation).where(KeeperRecommendation.group_key == key)
        )
        if row is None:
            session.add(
                KeeperRecommendation(
                    library_id=catalogue.library_id,
                    group_key=key,
                    outcome=KeeperOutcome.RECOMMENDED.value,
                    recommended_file_id=kept[0],
                    reason_code="x",
                    explanation={},
                )
            )
        else:
            row.recommended_file_id = kept[0]
        session.flush()
        suggest_inheritance(session, catalogue.library_id, key)
    with catalogue.factory() as session:
        found = session.scalars(
            select(InheritanceSuggestion).where(
                InheritanceSuggestion.group_key == key,
                InheritanceSuggestion.target_file_id == kept[0],
            )
        )
        return {s.field: s for s in found}


def answer(client: TestClient, suggestion: InheritanceSuggestion, intent: str) -> None:
    response = client.post(f"{API}/inheritance/{suggestion.id}", json={"intent": intent})
    assert response.status_code == 200, response.text


def detail(client: TestClient, key: str) -> dict[str, Any]:
    return dict(client.get(f"{API}/group", params={"key": key}).json())


def take_back(client: TestClient, key: str) -> int:
    ids = [i for entry in detail(client, key)["declined"] for i in entry["ids"]]
    response = client.post(f"{API}/declined/revoke", json={"ids": ids})
    assert response.status_code == 200, response.text
    return int(response.json()["revoked"])


def new_revision(catalogue: Catalogue, copy: Copy, key: str, audio: str, **tags: str) -> Copy:
    with catalogue.factory.begin() as session:
        revision = FileRevision(
            file_id=copy[0],
            size_bytes=1001,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="test",
        )
        session.add(revision)
        session.flush()
        session.add(FileTags(revision_id=revision.id, has_tags=True, **tags))
        member = session.scalars(
            select(DuplicateGroupMember)
            .join(DuplicateGroup)
            .where(DuplicateGroup.group_key == key, DuplicateGroupMember.file_id == copy[0])
        ).one()
        member.revision_id = revision.id
        session.get_one(FileRevision, copy[1]).file.current_revision_id = revision.id
        changed = (copy[0], revision.id)
    return hears(catalogue, changed, audio)


def proposed(catalogue: Catalogue) -> dict[uuid.UUID, tuple[str, str]]:
    """``{id: (type, facet)}`` of the current proposals."""
    with catalogue.factory() as session:
        return {
            a.id: (a.type, a.facet)
            for a in session.scalars(select(Action).where(Action.status == "proposed"))
        }


def facets(catalogue: Catalogue) -> set[str]:
    return {facet for kind, facet in proposed(catalogue).values() if kind != "quarantine_file"}


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as found:
        yield found


def test_a_declined_value_is_not_offered_by_another_copy_and_a_different_one_is(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    house = track(catalogue, "house.mp3", genre="House")
    art(catalogue, house)
    key = catalogue.group(kept, house)
    found = suggestions(catalogue, kept, key)
    answer(client, found["genre"], "declined")
    answer(client, found["artwork"], "declined")

    again = track(catalogue, "again.mp3", genre=" House ")
    art(catalogue, again)
    other = track(catalogue, "other.mp3", genre="house")
    wider = catalogue.group(kept, house, again, other)
    offered = suggestions(catalogue, kept, wider)
    catalogue.run()

    assert set(offered) == {"genre"}
    assert offered["genre"].proposed_value == "house"
    assert [v["value"] for v in offered["genre"].conflicting_values] == []
    changes = [
        a["changes"][0]["after"]
        for a in client.get("/api/v1/actions", params={"page_size": 100}).json()["actions"]
        if a["type"] != "quarantine_file"
    ]
    assert changes == ["house"]


def test_the_same_word_in_another_unicode_form_is_the_same_value(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    composed = track(catalogue, "one.mp3", genre=unicodedata.normalize("NFC", "Café"))
    key = catalogue.group(kept, composed)
    answer(client, suggestions(catalogue, kept, key)["genre"], "declined")
    decomposed = track(catalogue, "two.mp3", genre=unicodedata.normalize("NFD", "Café"))

    assert suggestions(catalogue, kept, catalogue.group(kept, decomposed)) == {}


def test_a_decline_outlives_retagging_and_a_new_keeper_but_not_new_audio(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    house = track(catalogue, "house.mp3", genre="House")
    key = catalogue.group(kept, house)
    answer(client, suggestions(catalogue, kept, key)["genre"], "declined")

    house = new_revision(catalogue, house, key, "song", genre="House", comment="x")
    assert "genre" not in suggestions(catalogue, kept, key)
    kept = new_revision(catalogue, kept, key, "song", album="M")
    assert "genre" not in suggestions(catalogue, kept, key)

    # Neither file of the decline: only the audio is the same.
    bare = track(catalogue, "bare.mp3")
    added = track(catalogue, "added.mp3", genre="House")
    assert "genre" not in suggestions(catalogue, bare, catalogue.group(bare, added))

    different = track(catalogue, "new-bare.mp3", "other tune")
    donor = track(catalogue, "new-donor.mp3", "other tune", genre="House")
    assert "genre" in suggestions(catalogue, different, catalogue.group(different, donor))


def test_two_unreadable_files_do_not_share_a_decline(catalogue: Catalogue) -> None:
    first, second = catalogue.file("a.mp3"), catalogue.file("b.mp3")
    with catalogue.factory.begin() as session:
        for _file, revision_id in (first, second):
            revision = session.get_one(FileRevision, revision_id)
            revision.parse_status, revision.sha256 = "unreadable", "0" * 64
        session.add(
            DeclinedValue(
                library_id=catalogue.library_id,
                field="genre",
                value="House",
                audio=[f"bytes:sha256:{'0' * 64}"],
            )
        )
    with catalogue.factory() as session:
        assert declined_for(session, catalogue.library_id, [first[1], second[1]]) == {}


def test_a_keeper_holding_the_declined_image_still_has_artwork(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    donor = track(catalogue, "donor.mp3")
    art(catalogue, donor)
    key = catalogue.group(kept, donor)
    answer(client, suggestions(catalogue, kept, key)["artwork"], "declined")
    art(catalogue, kept)
    other = track(catalogue, "other.mp3")
    art(catalogue, other, "b" * 64)

    assert suggestions(catalogue, kept, catalogue.group(kept, donor, other)) == {}
    catalogue.run()
    assert facets(catalogue) == set()


def test_a_decline_keeps_other_approvals_and_taking_it_back_asks_again(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    house = track(catalogue, "house.mp3", genre="House")
    key = catalogue.group(kept, house, track(catalogue, "bare.mp3"))
    suggestion = suggestions(catalogue, kept, key)["genre"]
    catalogue.run()
    approve_everything(catalogue)
    before = proposed(catalogue)
    removals = {i for i, (kind, _facet) in before.items() if kind == "quarantine_file"}
    (genre,) = set(before) - removals
    assert len(removals) == 2

    answer(client, suggestion, "declined")
    answer(client, suggestion, "declined")

    assert standing(catalogue)[genre] == "decision_changed"
    summary = client.get("/api/v1/actions/summary").json()
    assert "decisions" in summary["inputs_changed"]
    (entry,) = detail(client, key)["declined"]
    assert (entry["field"], entry["value"], len(entry["ids"])) == ("genre", "House", 1)
    assert detail(client, key)["inheritance"] == []

    catalogue.run()

    assert set(proposed(catalogue)) == removals
    assert counted(catalogue) == removals
    # Nothing left waiting on the withdrawn proposal.
    assert client.post("/api/v1/batches").json()["operation_count"] == 2

    assert take_back(client, key) == 1
    assert detail(client, key)["declined"] == []
    again = client.post(f"{API}/declined/revoke", json={"ids": entry["ids"]})
    assert again.json() == {"revoked": 0}
    unknown = client.post(f"{API}/declined/revoke", json={"ids": [str(uuid.uuid4())]})
    assert unknown.status_code == 404

    catalogue.run()

    assert set(proposed(catalogue)) == removals | {genre}
    assert genre not in counted(catalogue)


def test_after_a_take_back_the_removal_waits_for_the_value(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    house = track(catalogue, "house.mp3", genre="House")
    key = catalogue.group(kept, house)
    answer(client, suggestions(catalogue, kept, key)["genre"], "declined")
    catalogue.run()
    approve_everything(catalogue)

    take_back(client, key)

    assert "decisions" in client.get("/api/v1/actions/summary").json()["inputs_changed"]
    assert list(standing(catalogue).values()) == ["decision_changed"]

    catalogue.run()

    refused = client.post("/api/v1/batches").json()
    assert refused["code"] == "nothing_ready"
    assert [r["code"] for r in refused["left_out"]["reasons"]] == ["waiting"]


def test_an_old_decline_taken_back_is_not_an_answer_any_more(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = keeper(catalogue)
    house = track(catalogue, "house.mp3", genre="House")
    key = catalogue.group(kept, house)
    old = suggestions(catalogue, kept, key)["genre"]
    # As 0.5.6 left it, with the carried decline since revoked.
    with catalogue.factory.begin() as session:
        session.get_one(InheritanceSuggestion, old.id).intent = "declined"

    assert [(i["field"], i["intent"]) for i in detail(client, key)["inheritance"]] == [
        ("genre", "proposed")
    ]

    bare = track(catalogue, "bare.mp3")
    wider = catalogue.group(kept, house, bare)
    with catalogue.factory.begin() as session:
        session.get_one(InheritanceSuggestion, old.id).group_key = wider

    assert suggestions(catalogue, bare, wider)["genre"].intent == "proposed"


@pytest.mark.parametrize("field", ["genre", "artwork"])
def test_the_later_of_accepting_and_declining_wins(
    catalogue: Catalogue, client: TestClient, field: str
) -> None:
    kept = keeper(catalogue)
    donor = track(catalogue, "donor.mp3", genre="House")
    art(catalogue, donor)
    key = catalogue.group(kept, donor)
    suggestion = suggestions(catalogue, kept, key)[field]

    answer(client, suggestion, "declined")
    answer(client, suggestion, "accepted")
    assert detail(client, key)["declined"] == []
    catalogue.run()
    assert field in facets(catalogue)

    answer(client, suggestion, "declined")
    assert field not in {s["field"] for s in detail(client, key)["inheritance"]}
    catalogue.run()
    assert field not in facets(catalogue)
    with catalogue.factory() as session:
        assert session.get_one(InheritanceSuggestion, suggestion.id).intent == "proposed"


def confirm_pair(catalogue: Catalogue, one: Copy, two: Copy) -> str:
    first, second = sorted((one, two), key=lambda copy: str(copy[1]))
    with catalogue.factory.begin() as session:
        session.add(
            PairDecision(
                library_id=catalogue.library_id,
                file_a_id=first[0],
                revision_a_id=first[1],
                file_b_id=second[0],
                revision_b_id=second[1],
                verdict="equivalent",
                automatic=False,
            )
        )
    return pair_group_key(one[1], two[1])


def pair_beside_a_group(catalogue: Catalogue) -> tuple[Copy, Copy, str, str]:
    """A group of one audio, and another recording confirmed the same as one of them."""
    kept = keeper(catalogue)
    donor = track(catalogue, "a.mp3", genre="House")
    shared = track(catalogue, "y.mp3", genre="House")
    key = catalogue.group(kept, donor, shared)
    other = track(catalogue, "x.mp3", "remix", album="L", comment="c", bpm="1")
    return kept, other, key, confirm_pair(catalogue, other, shared)


def on_paths(catalogue: Catalogue) -> dict[tuple[str, str], uuid.UUID]:
    """``{(target path, counterpart path): id}`` of the current proposals."""
    with catalogue.factory() as session:
        return {
            (a.evidence["target"]["path"], a.evidence["counterpart"]["path"]): a.id
            for a in session.scalars(select(Action).where(Action.status == "proposed"))
        }


def test_a_decline_blocks_every_set_holding_its_audio_and_no_other(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept, _other, key, _pair = pair_beside_a_group(catalogue)
    apart = track(catalogue, "apart.mp3", "elsewhere", album="L")
    catalogue.group(apart, track(catalogue, "apart-copy.mp3", "elsewhere"))
    suggestion = suggestions(catalogue, kept, key)["genre"]
    catalogue.run()
    ids = on_paths(catalogue)
    # Neither file of the decline is in this pair, only the audio of one of them.
    tag, unrelated = ids["x.mp3", "y.mp3"], ids["apart-copy.mp3", "apart.mp3"]
    for action_id in (tag, unrelated):
        decide(catalogue, action_id, Verdict.APPROVED)

    answer(client, suggestion, "declined")

    assert standing(catalogue) == {tag: "decision_changed", unrelated: None}
    assert client.post("/api/v1/batches").json()["operation_count"] == 1


def test_taking_back_blocks_a_pair_holding_the_audio_and_its_removal_then_waits(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept, _other, key, _pair = pair_beside_a_group(catalogue)
    answer(client, suggestions(catalogue, kept, key)["genre"], "declined")
    catalogue.run()
    ids = on_paths(catalogue)
    removal = ids["y.mp3", "x.mp3"]
    with catalogue.factory.begin() as session:
        decisions.decide(
            session,
            catalogue.library_id,
            removal,
            Verdict.APPROVED,
            reject_competing=[ids["y.mp3", "keeper.mp3"]],
        )

    take_back(client, key)

    assert standing(catalogue)[removal] == "decision_changed"
    catalogue.run()
    with catalogue.factory() as session:
        needs = set(
            session.scalars(
                select(ActionDependency.predecessor_id).where(
                    ActionDependency.successor_id == removal
                )
            )
        )
    assert on_paths(catalogue)["x.mp3", "y.mp3"] in needs


def test_an_acceptance_made_on_the_pair_is_withdrawn_and_stays_withdrawn(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept, other, key, pair = pair_beside_a_group(catalogue)
    on_pair = suggestions(catalogue, other, pair)["genre"]
    answer(client, on_pair, "accepted")

    answer(client, suggestions(catalogue, kept, key)["genre"], "declined")
    take_back(client, key)

    assert [i["intent"] for i in detail(client, pair)["inheritance"]] == ["proposed"]


def test_a_keepers_own_value_is_never_offered_and_declined_ones_are_not_listed(
    catalogue: Catalogue, client: TestClient
) -> None:
    kept = track(catalogue, "keeper.mp3", album="L", comment="c", bpm="1", genre="Acid")
    copies = [
        track(catalogue, f"{genre}.mp3", genre=genre) for genre in ("Acid", "House", "Techno")
    ]
    key = catalogue.group(kept, *copies)
    first = suggestions(catalogue, kept, key)["genre"]
    assert first.proposed_value == "House"

    answer(client, first, "declined")
    second = suggestions(catalogue, kept, key)["genre"]
    answer(client, second, "declined")

    assert second.proposed_value == "Techno"
    assert detail(client, key)["inheritance"] == []
    # Declined after the list was computed: shown without the declined value.
    take_back(client, key)
    offered = suggestions(catalogue, kept, key)["genre"]
    with catalogue.factory.begin() as session:
        session.add(
            DeclinedValue(
                library_id=catalogue.library_id,
                field="genre",
                value="Techno",
                audio=["payload:mp3:song"],
            )
        )
    (row,) = detail(client, key)["inheritance"]
    assert row["id"] == str(offered.id)
    assert [v["value"] for v in row["conflicting_values"]] == ["Acid", "House"]


def test_one_take_back_covers_a_long_list(client: TestClient) -> None:
    ids = [str(uuid.uuid4()) for _ in range(1000)]
    # Unknown, not refused for its length.
    assert client.post(f"{API}/declined/revoke", json={"ids": ids}).status_code == 404
