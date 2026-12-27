"""The approved and all-proposed states, and the approvals that stop holding (ADR-0037, 0038)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import delete, select, update

from tests.test_planning_decisions import genre_choice, signed_in
from trackledger.analysis.review import lock_review
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    InheritanceSuggestion,
    PairDecision,
    ReviewDecision,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import (
    Asset,
    File,
    FileArtwork,
    FileRevision,
    FileTags,
    Library,
)
from trackledger.persistence.planning import ActionDecision
from trackledger.planning import naming, projection
from trackledger.planning.policies import ensure_policies
from trackledger.planning.rules import default_template

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

COVER = "c" * 64
VIEWS = ("observed", "approved", "all_proposed")


@dataclass
class Copies:
    """A keeper, a copy that can lend it a genre and a cover, a bare third and an outsider."""

    keeper: tuple[uuid.UUID, uuid.UUID]
    copy: tuple[uuid.UUID, uuid.UUID]
    spare: tuple[uuid.UUID, uuid.UUID]
    lone: tuple[uuid.UUID, uuid.UUID]
    key: str


def names(artist: str, title: str) -> dict[str, str]:
    """Tags with the normalised forms the scanner would have stored."""
    return {
        "artist": artist,
        "artist_normalised": artist.casefold(),
        "title": title,
        "title_normalised": title.casefold(),
    }


def seed(catalogue: Catalogue, folder: str = "a") -> Copies:
    keeper = catalogue.file(
        f"{folder}/keeper.mp3",
        album="L",
        album_normalised="l",
        year="1999",
        comment="c",
        **names("A", "T"),
    )
    copy = catalogue.file(f"{folder}/copy.mp3", genre="House", **names("A", "T"))
    spare = catalogue.file(f"{folder}/spare.mp3", **names("A", "T"))
    lone = catalogue.file(f"{folder}/lone.mp3", **names("Zed", "Other"))
    with catalogue.factory.begin() as session:
        if session.get(Asset, COVER) is None:
            session.add(Asset(sha256=COVER, size_bytes=1, storage_key="cc/cover"))
            session.flush()
        session.add(FileArtwork(revision_id=copy[1], asset_sha256=COVER, position=0))
    return Copies(keeper, copy, spare, lone, catalogue.group(keeper, copy, spare))


def get(client: TestClient, url: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"/api/v1{url}", params=params)
    assert response.status_code == 200, (url, response.text)
    return dict(response.json())


def post(client: TestClient, url: str, body: Any = None, status: int = 200) -> dict[str, Any]:
    response = client.post(f"/api/v1{url}", json=body)
    assert response.status_code == status, (url, response.text)
    return dict(response.json())


def proposals(client: TestClient, **params: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """``{(file name, facet): row}`` of the current proposals that match."""
    rows = get(client, "/actions", **params)["actions"]
    return {(row["target"]["path"].split("/", 1)[1], row["facet"]): row for row in rows}


def decide(client: TestClient, row: dict[str, Any], verdict: str = "approved") -> None:
    post(client, f"/actions/{row['id']}/decision", {"verdict": verdict})


def revoke(client: TestClient, row: dict[str, Any]) -> dict[str, Any]:
    return post(client, f"/actions/{row['id']}/decision/revoke")


def listed(client: TestClient, view: str, **params: Any) -> dict[str, dict[str, Any]]:
    """``{path: row}`` of the catalogue in ``view``."""
    body = get(client, "/catalogue/files", view=view, **params)
    assert body["view"] == view
    assert body["total"] == len(body["files"])
    return {row["path"]: row for row in body["files"]}


def decision_rows(catalogue: Catalogue) -> list[tuple[Any, ...]]:
    with catalogue.factory() as session:
        table = ActionDecision.__table__
        return [tuple(row) for row in session.execute(select(table).order_by(table.c.id))]


# The keeper takes the copy's genre and cover, then the copy and the spare are set aside.
QUARANTINE_COPY = ("copy.mp3", "state")
GENRE = ("keeper.mp3", "genre")
ARTWORK = ("keeper.mp3", "artwork")


@pytest.fixture
def library(catalogue: Catalogue) -> Copies:
    seeded = seed(catalogue)
    catalogue.run()
    return seeded


@pytest.fixture
def client(catalogue: Catalogue, library: Copies) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


def _new_source_revision(catalogue: Catalogue, seeded: Copies) -> None:
    file_id = seeded.copy[0]
    with catalogue.factory.begin() as session:
        revision = FileRevision(
            file_id=file_id,
            size_bytes=2000,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="test",
        )
        session.add(revision)
        session.flush()
        session.add(FileTags(revision_id=revision.id, has_tags=True, genre="Techno"))
        session.execute(
            update(File).where(File.id == file_id).values(current_revision_id=revision.id)
        )


def _new_policy_version(catalogue: Catalogue, _seeded: Copies) -> None:
    settings = catalogue.settings.model_copy(update={"keeper_lossy_floor_bps": 1000})
    with catalogue.factory.begin() as session:
        ensure_policies(session, session.get_one(Library, catalogue.library_id), settings)


def _copy_joins_a_named_group(catalogue: Catalogue, seeded: Copies) -> None:
    with catalogue.factory.begin() as session:
        group = session.scalars(
            select(DuplicateGroup).where(DuplicateGroup.group_key == seeded.key)
        ).one()
        session.add(
            DuplicateGroupMember(
                group_id=group.id, file_id=seeded.lone[0], revision_id=seeded.lone[1]
            )
        )


def _copy_joins_through_a_new_group(catalogue: Catalogue, seeded: Copies) -> None:
    catalogue.group(seeded.spare, seeded.lone)


def _group_vanishes(catalogue: Catalogue, seeded: Copies) -> None:
    with catalogue.factory.begin() as session:
        session.execute(delete(DuplicateGroup).where(DuplicateGroup.group_key == seeded.key))


def _third_copy_goes_missing(catalogue: Catalogue, seeded: Copies) -> None:
    with catalogue.factory.begin() as session:
        session.execute(update(File).where(File.id == seeded.spare[0]).values(state="missing"))


@pytest.mark.parametrize(
    ("happens", "code"),
    [
        pytest.param(_new_source_revision, "source_changed", id="source-revision"),
        pytest.param(_new_policy_version, "rules_changed", id="policy-version"),
        pytest.param(_copy_joins_a_named_group, "copies_changed", id="evidence-named-group"),
        pytest.param(_copy_joins_through_a_new_group, "copies_changed", id="evidence-new-group"),
        pytest.param(_group_vanishes, "copies_changed", id="evidence-group-gone"),
        pytest.param(_third_copy_goes_missing, "source_changed", id="evidence-third-copy"),
    ],
)
def test_a_change_under_an_approval_flags_it_and_takes_its_effect_away(
    catalogue: Catalogue,
    library: Copies,
    client: TestClient,
    happens: Callable[[Catalogue, Copies], None],
    code: str,
) -> None:
    before = proposals(client)
    chosen = [before[key] for key in (GENRE, ARTWORK, QUARANTINE_COPY)]
    for row in chosen:
        decide(client, row)
    assert get(client, "/catalogue/projection")["approved"]["applied"] == 3
    recorded = decision_rows(catalogue)

    happens(catalogue, library)

    ids = {row["id"] for row in chosen}
    flagged = proposals(client, needs_revalidation=True)
    assert {row["id"] for row in flagged.values()} == ids
    assert {row["blocked"] for row in flagged.values()} == {code}
    # Approved is not enough: a predecessor that no longer holds is still waited on.
    assert flagged[QUARANTINE_COPY]["waiting_count"] == 2
    assert get(client, "/actions/summary")["needs_revalidation"] == 3
    grouped = get(client, "/actions/groups", group_by="status", needs_revalidation=True)
    assert sum(group["count"] for group in grouped["groups"]) == 3
    comparison = get(client, "/catalogue/projection")["approved"]
    assert (comparison["applied"], comparison["needs_revalidation"]) == (0, 3)
    for row in listed(client, "approved").values():
        assert row["projected_changes"] == []
    keeper = get(client, f"/catalogue/files/{library.keeper[0]}/projection")
    assert {(n["facet"], n["reason"], n["decision"]) for n in keeper["not_applied"]} >= {
        ("genre", code, "approved"),
        ("artwork", code, "approved"),
    }
    assert decision_rows(catalogue) == recorded


def _read_again(catalogue: Catalogue, seeded: Copies) -> None:
    with catalogue.factory.begin() as session:
        session.execute(
            update(FileRevision)
            .where(FileRevision.id == seeded.copy[1])
            .values(observed_at=utc_now())
        )


def test_simulating_again_restores_an_approval_only_when_the_facts_are_the_same(
    catalogue: Catalogue, library: Copies, client: TestClient
) -> None:
    before = proposals(client)
    decide(client, before[GENRE])

    _read_again(catalogue, library)
    assert proposals(client)[GENRE]["needs_revalidation"]
    catalogue.run()

    restored = proposals(client)[GENRE]
    assert (restored["id"], restored["needs_revalidation"]) == (before[GENRE]["id"], False)
    assert listed(client, "approved")["a/keeper.mp3"]["genre"] == "House"
    assert get(client, "/actions/summary")["approval_ended"] == 0

    catalogue.retag(library.copy[1], genre="Techno")
    catalogue.run()

    ended = proposals(client, approval_ended=True)
    assert set(ended) == {GENRE}
    assert ended[GENRE]["id"] != before[GENRE]["id"]
    assert ended[GENRE]["decision"] is None
    assert get(client, "/actions/summary")["approval_ended"] == 1
    assert listed(client, "approved")["a/keeper.mp3"]["genre"] is None
    preview = post(
        client,
        "/actions/decisions/previews",
        {
            "verb": "approve",
            "type": "set_tag_fields",
            "evidence_classes": ["payload"],
            "approval_ended": True,
        },
        status=201,
    )
    assert (preview["matched"], preview["eligible"]) == (1, 1)


def test_a_proposal_resting_on_your_pair_verdict_has_no_group_to_go_missing(
    catalogue: Catalogue,
) -> None:
    first, second = sorted(
        (catalogue.file("p/keeper.mp3", album="L", **names("A", "T")), catalogue.file("p/b.mp3")),
        key=lambda member: str(member[1]),
    )
    with catalogue.factory.begin() as session:
        lock_review(session, catalogue.library_id)
        session.add(
            PairDecision(
                library_id=catalogue.library_id,
                file_a_id=first[0],
                revision_a_id=first[1],
                file_b_id=second[0],
                revision_b_id=second[1],
                verdict="equivalent",
            )
        )
    catalogue.run()

    with signed_in(catalogue) as client:
        assert [row["blocked"] for row in proposals(client).values()] == [None]


def test_revoking_recomputes_the_projection_and_flags_what_depended_on_it(
    client: TestClient, library: Copies
) -> None:
    rows = proposals(client)
    decide(client, rows[QUARANTINE_COPY])
    # Removal first: it applies, or the copy would return to enrichment, but it waits.
    assert listed(client, "approved", state="quarantined").keys() == {"a/copy.mp3"}
    assert proposals(client)[QUARANTINE_COPY]["waiting_count"] == 2
    decide(client, rows[GENRE])
    decide(client, rows[ARTWORK])
    assert proposals(client, waiting=True) == {}

    revoked = revoke(client, rows[GENRE])

    assert revoked["dependents_flagged"] == {
        "count": 1,
        "action_ids": [rows[QUARANTINE_COPY]["id"]],
    }
    assert listed(client, "approved")["a/keeper.mp3"]["genre"] is None
    assert listed(client, "approved", state="quarantined").keys() == {"a/copy.mp3"}
    waiting = proposals(client, waiting=True)
    assert set(waiting) == {QUARANTINE_COPY}
    # The owner's own revocation is not an approval that ended.
    assert proposals(client, approval_ended=True) == {}
    assert waiting[QUARANTINE_COPY]["waiting_count"] == 1
    assert get(client, "/actions/summary")["waiting"] == 1
    assert get(client, "/catalogue/projection")["approved"]["waiting"] == 1
    copy = get(client, f"/catalogue/files/{library.copy[0]}/projection")
    assert copy["waiting"] == [{"action_id": rows[QUARANTINE_COPY]["id"], "count": 1}]
    detail = get(client, f"/actions/{rows[QUARANTINE_COPY]['id']}")
    assert {p["facet"]: (p["decision"], p["applies"]) for p in detail["predecessors"]} == {
        "genre": (None, False),
        "artwork": ("approved", True),
    }

    decide(client, rows[GENRE])
    preview = post(
        client,
        "/actions/decisions/previews",
        {
            "verb": "revoke",
            "type": "set_tag_fields",
            "evidence_classes": ["payload"],
            "decision": "approved",
        },
        status=201,
    )
    url = f"/actions/decisions/previews/{preview['id']}/confirm"
    confirmed = post(client, url, {"expected_count": preview["eligible"]})
    assert confirmed["dependents_flagged"] == 1


def test_contradicting_proposals_change_neither_view_and_are_counted(
    catalogue: Catalogue,
) -> None:
    house, techno = genre_choice(catalogue)

    with signed_in(catalogue) as client:
        for view in VIEWS:
            assert listed(client, view)["keeper.mp3"]["genre"] is None, view
        comparison = get(client, "/catalogue/projection")
        assert comparison["all_proposed"]["conflicting"] == 2

        post(
            client,
            f"/actions/{house}/decision",
            {"verdict": "approved", "reject_competing": [str(techno)]},
        )
        assert listed(client, "approved")["keeper.mp3"]["genre"] == "House"
        # Withdrawing the rejection contests the approval without ending it.
        post(client, f"/actions/{techno}/decision/revoke")

        assert listed(client, "approved")["keeper.mp3"]["genre"] is None
        approved = get(client, "/catalogue/projection")["approved"]
        assert (approved["contested"], approved["needs_revalidation"]) == (1, 0)


def test_each_view_counts_what_it_lists_and_says_which_it_is(
    catalogue: Catalogue, library: Copies, client: TestClient
) -> None:
    observed_before = listed(client, "observed")
    rows = proposals(client)
    decide(client, rows[QUARANTINE_COPY])
    decide(client, rows[ARTWORK])
    decide(client, rows[("spare.mp3", "state")], "rejected")

    assert listed(client, "observed") == observed_before
    assert all(row["projected_changes"] == [] for row in observed_before.values())
    approved, proposed = listed(client, "approved"), listed(client, "all_proposed")

    def changes(found: dict[str, dict[str, Any]]) -> set[tuple[str, str, str]]:
        return {
            (path, change["field"], change["projected"])
            for path, row in found.items()
            for change in row["projected_changes"]
        }

    # The default listing drops set-aside files, so ask for them by state.
    approved_gone = listed(client, "approved", state="quarantined")
    proposed_gone = listed(client, "all_proposed", state="quarantined")
    assert changes(approved) | changes(approved_gone) == {
        ("a/keeper.mp3", "artwork", COVER),
        ("a/copy.mp3", "state", "quarantined"),
    }
    assert changes(proposed) | changes(proposed_gone) == changes(approved) | changes(
        approved_gone
    ) | {("a/keeper.mp3", "genre", "House")}

    comparison = get(client, "/catalogue/projection")
    for metric in comparison["metrics"]:
        for view in VIEWS:
            if metric["filter"]:
                params = {"issue": metric["filter"]}
            else:
                params = {"state": "quarantined" if metric["key"] == "set_aside" else "present"}
            total = get(client, "/catalogue/files", view=view, **params)["total"]
            assert total == metric[view], (metric["key"], view)
    assert comparison["rejected"] == 1

    for view in VIEWS:
        chosen = post(client, "/catalogue/selection", {"view": view})
        assert chosen["view"] == view
        assert chosen["count"] == len(listed(client, view))
    post(client, "/catalogue/selection", {"veiw": "approved"}, status=422)
    for url in ("/catalogue/browse", "/catalogue/distribution", "/catalogue/overview"):
        assert get(client, url)["view"] == "observed", url


EVIDENCE = (
    File,
    FileRevision,
    FileTags,
    FileArtwork,
    Asset,
    DuplicateGroup,
    DuplicateGroupMember,
    ReviewDecision,
    PairDecision,
    InheritanceSuggestion,
    ActionDecision,
)


def observed_rows(catalogue: Catalogue) -> dict[str, list[str]]:
    with catalogue.factory() as session:
        return {
            model.__tablename__: sorted(
                repr(tuple(row)) for row in session.execute(select(model.__table__))
            )
            for model in EVIDENCE
        }


def test_reading_any_projection_leaves_observed_records_and_evidence_alone(
    catalogue: Catalogue, library: Copies, client: TestClient
) -> None:
    rows = proposals(client)
    for key in (GENRE, ARTWORK, QUARANTINE_COPY):
        decide(client, rows[key])
    before = observed_rows(catalogue)

    for view in VIEWS:
        listed(client, view, sort="artist", search="a", artist="a")
        post(client, "/catalogue/selection", {"view": view})
    get(client, "/catalogue/projection")
    for file_id, _revision in (library.keeper, library.copy):
        get(client, f"/catalogue/files/{file_id}/projection")
        get(client, f"/catalogue/files/{file_id}")
    with catalogue.factory.begin() as session:
        session.execute(projection.enrichment_selection(session, catalogue.library_id)).all()
        for view in projection.View:
            projection.projected_tags(session, catalogue.library_id, library.keeper[0], view)

    assert observed_rows(catalogue) == before


def test_approving_a_tag_does_not_change_what_the_next_simulation_proposes(
    catalogue: Catalogue, client: TestClient
) -> None:
    before = proposals(client)
    decide(client, before[GENRE])
    decide(client, before[QUARANTINE_COPY])

    catalogue.run()

    after = proposals(client)
    assert {key: row["id"] for key, row in after.items()} == {
        key: row["id"] for key, row in before.items()
    }
    assert after[GENRE]["decision"]["verdict"] == "approved"
    assert after[QUARANTINE_COPY]["decision"]["verdict"] == "approved"


def test_enrichment_leaves_out_only_approved_removals_and_reads_approved_tags(
    catalogue: Catalogue,
) -> None:
    for folder in ("approved", "undecided", "rejected", "stale"):
        seeded = seed(catalogue, folder)
        if folder == "stale":
            stale = seeded
    catalogue.run()

    with signed_in(catalogue) as client:
        rows = get(client, "/actions", page_size=100)["actions"]
        found = {(row["target"]["path"], row["facet"]): row for row in rows}
        decide(client, found[("approved/keeper.mp3", "genre")])
        decide(client, found[("approved/copy.mp3", "state")])
        decide(client, found[("rejected/copy.mp3", "state")], "rejected")
        decide(client, found[("stale/copy.mp3", "state")])
        _read_again(catalogue, stale)

        with catalogue.factory.begin() as session:
            selected = {
                row.relative_path: row.genre
                for row in session.execute(
                    projection.enrichment_selection(session, catalogue.library_id)
                )
            }

    assert "approved/copy.mp3" not in selected
    assert {"undecided/copy.mp3", "rejected/copy.mp3", "stale/copy.mp3"} <= set(selected)
    assert len(selected) == 15
    assert selected["approved/keeper.mp3"] == "House"
    assert selected["undecided/keeper.mp3"] is None


def test_an_approved_artist_reaches_the_path_preview_and_the_projected_filters(
    catalogue: Catalogue,
) -> None:
    keeper = catalogue.file(
        "in/keeper.mp3", album="L", title="T", title_normalised="t", genre="G", year="1999"
    )
    # casefold() and SQL lower() disagree about this name.
    copy = catalogue.file("in/copy.mp3", **names("Strauß", "T"))
    catalogue.group(keeper, copy)
    catalogue.run()
    rules = default_template()
    rules["folder"] = {"preset": "custom", "pattern": "{artist}"}
    rules["filename"] = {"preset": "custom", "pattern": "{artist} - {title}"}
    template = naming.Template(rules, [])

    with signed_in(catalogue) as client:
        decide(client, proposals(client)[("keeper.mp3", "artist")])

        with catalogue.factory.begin() as session:
            tags = {
                view: projection.projected_tags(session, catalogue.library_id, keeper[0], view)
                for view in (projection.View.OBSERVED, projection.View.APPROVED)
            }
        found = listed(client, "approved", artist="Strauß")
        searched = listed(client, "approved", search="STRAUSS keeper")

    approved = tags[projection.View.APPROVED]
    assert template.render("in/keeper.mp3", approved).path == "Strauß/Strauß - T.mp3"
    observed = template.render("in/keeper.mp3", tags[projection.View.OBSERVED])
    assert (observed.path, observed.fallbacks) == (
        "Unknown Artist/Unknown Artist - T.mp3",
        ("artist",),
    )
    assert set(found) == {"in/keeper.mp3", "in/copy.mp3"}
    assert set(searched) == {"in/keeper.mp3"}


def test_a_file_that_does_not_exist_has_no_projection(client: TestClient) -> None:
    assert client.get(f"/api/v1/catalogue/files/{uuid.uuid4()}/projection").status_code == 404
