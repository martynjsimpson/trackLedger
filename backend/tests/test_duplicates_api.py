"""The analysis and duplicate-review API, against a real database.

Three things this file is for:

**Authentication.** Every route must refuse an anonymous request. The existing
suite asserts this by enumerating the app's real routes, which covers the new
ones automatically — so what is tested here is that the routes behave correctly
*once* authenticated, and a spot check that they refuse when not.

**Counts that mean what they say.** The summary endpoint must count distinct
files and keep candidates, confirmed equality, reviewed equivalence and keeper
decisions apart. Summing them would report a file in three groups three times
and imply three removable copies where there is one.

**Refusals returning something usable.** A bulk action that would empty a group
has to come back with the conflicting groups named, not a bare 409 — because
the interface has to tell the owner which group to look at.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from trackledger.analysis.inheritance import suggest_inheritance
from trackledger.persistence.analysis import (
    BlockKind,
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    EdgeClassification,
    EvidenceBlock,
    EvidenceMechanism,
    GroupRelation,
    InheritanceSuggestion,
    KeeperOutcome,
    KeeperRecommendation,
    ReviewDecision,
)
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    Library,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine

    from trackledger.config import Settings

pytestmark = pytest.mark.integration

PASSWORD = "api-review-password"


@pytest.fixture
def api_settings(test_database_url: str) -> Settings:
    from trackledger.config import load_settings

    return load_settings(
        _env_file=None,
        DATABASE_URL=test_database_url,
        TRACKLEDGER_OWNER_USERNAME="owner",
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )


@pytest.fixture
def seeded(migrated_engine: Engine, api_settings: Settings) -> dict[str, Any]:
    """A catalogue with one equality group, one candidate pair and suggestions."""
    from sqlalchemy.orm import Session

    with Session(migrated_engine) as session, session.begin():
        library = Library(name="API", root_path="/music")
        session.add(library)
        session.flush()

        built: dict[str, Any] = {}
        for name, path, tags in (
            ("keeper", "Album/keeper.mp3", {"artist": "A", "title": "T", "album": "Album"}),
            ("copy", "Elsewhere/copy.mp3", {"artist": "A", "title": "T"}),
            ("other", "Other/other.mp3", {"artist": "B", "title": "U"}),
        ):
            record = File(
                library_id=library.id,
                relative_path=path,
                normalised_path=path.casefold(),
                state=FileState.PRESENT.value,
                kind=FileKind.AUDIO_SUPPORTED.value,
            )
            session.add(record)
            session.flush()
            revision = FileRevision(
                file_id=record.id,
                size_bytes=4_000_000,
                mtime_ns=1,
                sha256=uuid.uuid4().hex * 2,
                parse_status="ok",
                container="mp3",
                audio_codec="mp3",
                bitrate_bps=320_000,
                bitrate_source="frame_header",
                sample_rate_hz=44_100,
                channels=2,
                duration_seconds=210.0,
                observer_version="0.2.0",
            )
            session.add(revision)
            session.flush()
            record.current_revision_id = revision.id
            session.add(
                FileTags(
                    revision_id=revision.id,
                    has_tags=True,
                    **tags,
                    artist_normalised=(tags.get("artist") or "").casefold() or None,
                    title_normalised=(tags.get("title") or "").casefold() or None,
                    album_normalised=(tags.get("album") or "").casefold() or None,
                )
            )
            session.flush()
            built[name] = (record, revision)

        group_key = "bytes:sha256:" + "a" * 64
        group = DuplicateGroup(
            library_id=library.id,
            group_key=group_key,
            relation=GroupRelation.BYTES.value,
            relation_version="v1",
            comparison_domain="sha256",
            shared_value="a" * 64,
            member_count=2,
            total_bytes=8_000_000,
        )
        session.add(group)
        session.flush()
        for name in ("keeper", "copy"):
            record, revision = built[name]
            session.add(
                DuplicateGroupMember(group_id=group.id, file_id=record.id, revision_id=revision.id)
            )
        session.add(
            KeeperRecommendation(
                library_id=library.id,
                group_key=group_key,
                outcome=KeeperOutcome.RECOMMENDED.value,
                recommended_file_id=built["keeper"][0].id,
                reason_code="metadata_completeness",
                explanation={"summary": "Better tagged, identical audio."},
            )
        )
        session.add(
            InheritanceSuggestion(
                library_id=library.id,
                group_key=group_key,
                target_file_id=built["keeper"][0].id,
                target_revision_id=built["keeper"][1].id,
                source_file_id=built["copy"][0].id,
                source_revision_id=built["copy"][1].id,
                field="genre",
                proposed_value="Electronic",
                rationale="The keeper has no genre.",
            )
        )

        first, second = sorted(
            (built["keeper"][1], built["other"][1]), key=lambda revision: str(revision.id)
        )
        session.add(
            DuplicateEdge(
                library_id=library.id,
                revision_a_id=first.id,
                revision_b_id=second.id,
                file_a_id=first.file_id,
                file_b_id=second.file_id,
                method=EvidenceMechanism.FINGERPRINT.value,
                method_version="v1",
                config_hash="deadbeef",
                classification=EdgeClassification.PROBABLE_RECORDING.value,
                score=0.93,
                evidence={
                    "coverage": 0.95,
                    "offset": 0,
                    "thresholds": {"fingerprint_match": 0.85},
                },
            )
        )
        session.flush()
        library_id = library.id
        # Identifiers captured inside the transaction. Reading them from the
        # ORM objects afterwards raises DetachedInstanceError, because the
        # session that loaded them has closed.
        identifiers = {name: (record.id, revision.id) for name, (record, revision) in built.items()}

    return {
        "library_id": library_id,
        "group_key": group_key,
        "files": identifiers,
        "engine": migrated_engine,
        "settings": api_settings,
    }


@pytest.fixture
def client(seeded: dict[str, Any]) -> Iterator[TestClient]:
    from trackledger.api.app import create_app

    app = create_app(seeded["settings"], engine=seeded["engine"])
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/auth/login", json={"username": "owner", "password": PASSWORD}
        )
        assert response.status_code == 200
        yield test_client


class TestAuthentication:
    def test_every_duplicate_route_refuses_anonymous_access(self, seeded: dict[str, Any]) -> None:
        from trackledger.api.app import create_app

        app = create_app(seeded["settings"], engine=seeded["engine"])
        with TestClient(app) as anonymous:
            for path in (
                "/api/v1/duplicates/summary",
                "/api/v1/duplicates/groups",
                f"/api/v1/duplicates/group?key={seeded['group_key']}",
                "/api/v1/duplicates/pairs",
                "/api/v1/analysis/status",
                "/api/v1/analysis/runs",
            ):
                assert anonymous.get(path).status_code == 401, f"GET {path}"
            for path in (
                "/api/v1/analysis/runs",
                "/api/v1/duplicates/selection",
                "/api/v1/duplicates/group/decisions",
                "/api/v1/duplicates/bulk/accept-keepers",
            ):
                assert anonymous.post(path, json={}).status_code == 401, f"POST {path}"


class TestSummary:
    def test_counts_are_kept_apart_rather_than_summed(self, client: TestClient) -> None:
        """There is deliberately no single "duplicates" number."""
        body = client.get("/api/v1/duplicates/summary").json()
        assert body["groups"]["total"] == 1
        assert body["groups"]["by_relation"]["bytes"] == 1
        assert body["candidate_pairs"]["total"] == 1
        assert body["candidate_pairs"]["by_classification"]["probable_recording"] == 1
        assert "duplicates" not in body

    def test_files_are_counted_distinctly(self, client: TestClient) -> None:
        """The keeper is in a group *and* in a candidate pair, and is one file."""
        body = client.get("/api/v1/duplicates/summary").json()
        assert body["files"]["in_equality_groups"] == 2
        assert body["files"]["with_any_evidence"] == 3

    def test_redundant_copies_are_members_minus_one_per_group(self, client: TestClient) -> None:
        body = client.get("/api/v1/duplicates/summary").json()
        assert body["files"]["redundant_copies_in_equality_groups"] == 1

    def test_the_meanings_are_served_with_the_counts(self, client: TestClient) -> None:
        """So the interface never keeps its own copy of the semantics."""
        body = client.get("/api/v1/duplicates/summary").json()
        assert body["meanings"]["relations"]["bytes"]["label"] == "Identical files"
        assert body["meanings"]["relations"]["bytes"]["caution"]
        assert body["meanings"]["classifications"]["text_candidate"]["caution"]

    def test_review_progress_is_reported(self, client: TestClient) -> None:
        body = client.get("/api/v1/duplicates/summary").json()
        assert body["groups"]["reviewed"] == 0
        assert body["groups"]["awaiting_review"] == 1


class TestGroups:
    def test_a_page_of_groups_carries_its_recommendation(self, client: TestClient) -> None:
        body = client.get("/api/v1/duplicates/groups").json()
        assert body["total"] == 1
        group = body["groups"][0]
        assert group["relation"] == "bytes"
        assert group["recommendation"]["outcome"] == "recommended"
        assert group["needs_review"] is True

    def test_filters_are_allowlisted(self, client: TestClient) -> None:
        assert client.get("/api/v1/duplicates/groups?relation=nonsense").status_code == 422
        assert client.get("/api/v1/duplicates/groups?sort=nonsense").status_code == 422
        assert client.get("/api/v1/duplicates/groups?decision_status=nonsense").status_code == 422
        assert client.get("/api/v1/duplicates/groups?recommendation=nonsense").status_code == 422

    def test_filtering_by_relation_works(self, client: TestClient) -> None:
        assert client.get("/api/v1/duplicates/groups?relation=bytes").json()["total"] == 1
        assert client.get("/api/v1/duplicates/groups?relation=decoded").json()["total"] == 0

    def test_group_detail_compares_members_side_by_side(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        body = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        assert body["member_count"] == 2
        member = body["members"][0]
        for field in (
            "path",
            "container",
            "audio_codec",
            "bitrate_bps",
            "bitrate_source",
            "sample_rate_hz",
            "tags",
            "artwork",
            "evidence",
        ):
            assert field in member, field

    def test_a_bitrate_is_never_sent_without_its_source(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """An ALAC file's declared rate is the decoded PCM rate.

        The number alone misleads, so the provenance travels with it.
        """
        body = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        for member in body["members"]:
            if member["bitrate_bps"] is not None:
                assert member["bitrate_source"] is not None

    def test_group_detail_includes_the_reasoning_and_the_suggestions(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        body = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        assert body["recommendation"]["explanation"]["summary"]
        assert body["inheritance"][0]["field"] == "genre"
        assert body["inheritance"][0]["intent"] == "proposed"

    def test_an_unknown_group_is_a_404(self, client: TestClient) -> None:
        response = client.get(
            "/api/v1/duplicates/group", params={"key": "bytes:sha256:" + "0" * 64}
        )
        assert response.status_code == 404


class TestDecisions:
    def test_a_decision_is_recorded_and_visible(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        keeper = str(seeded["files"]["keeper"][0])
        copy = str(seeded["files"]["copy"][0])
        response = client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": keeper, "disposition": "keeper"},
                    {"file_id": copy, "disposition": "unwanted"},
                ],
            },
        )
        assert response.status_code == 200
        assert response.json()["recorded"] == 2

        detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        dispositions = {member["path"]: member["disposition"] for member in detail["members"]}
        assert dispositions == {
            "Album/keeper.mp3": "keeper",
            "Elsewhere/copy.mp3": "unwanted",
        }

    def test_emptying_a_group_is_refused_with_the_group_named(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """A bare 409 would leave the interface nothing to show."""
        response = client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": str(seeded["files"]["keeper"][0]), "disposition": "unwanted"},
                    {"file_id": str(seeded["files"]["copy"][0]), "disposition": "unwanted"},
                ],
            },
        )
        assert response.status_code == 409
        body = response.json()
        assert "no copy to keep" in body["message"]
        # The conflicting groups reach the interface, because that is what the
        # owner needs in order to act.
        assert body["details"]["conflicts"][0]["group_key"] == seeded["group_key"]

    def test_an_invalid_disposition_is_refused_by_validation(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        response = client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": str(seeded["files"]["keeper"][0]), "disposition": "deleted"}
                ],
            },
        )
        assert response.status_code == 422

    def test_a_decision_can_be_revoked(self, client: TestClient, seeded: dict[str, Any]) -> None:
        client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": str(seeded["files"]["copy"][0]), "disposition": "unwanted"}
                ],
            },
        )
        detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        decision_id = detail["decision_history"][0]["id"]

        response = client.post(f"/api/v1/duplicates/decisions/{decision_id}/revoke")
        assert response.status_code == 200
        assert response.json()["revoked"] is True

    def test_the_summary_moves_with_the_decisions(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        before = client.get("/api/v1/duplicates/summary").json()
        assert before["decisions"]["dispositions"]["keeper"] == 0

        client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": str(seeded["files"]["keeper"][0]), "disposition": "keeper"}
                ],
            },
        )
        after = client.get("/api/v1/duplicates/summary").json()
        assert after["decisions"]["dispositions"]["keeper"] == 1
        assert after["groups"]["reviewed"] == 1
        assert after["groups"]["awaiting_review"] == 0


class TestPairs:
    def test_superseded_pair_is_hidden_and_cannot_receive_a_verdict(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        from sqlalchemy.orm import Session

        endpoint = "/api/v1/duplicates/pairs"
        pair = client.get(endpoint).json()["pairs"][0]
        with Session(seeded["engine"]) as session, session.begin():
            file = session.get(File, uuid.UUID(pair["a"]["file_id"]))
            assert file is not None
            file.current_revision_id = None
        assert client.get(endpoint).json()["total"] == 0
        assert client.get("/api/v1/duplicates/summary").json()["candidate_pairs"]["total"] == 0
        response = client.post(f"{endpoint}/{pair['id']}/decision", json={"verdict": "equivalent"})
        assert response.status_code == 404

    def test_two_revisions_at_one_path_are_never_candidates(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        from sqlalchemy.orm import sessionmaker

        from trackledger.analysis.engine import AnalysisEngine

        library_id = seeded["library_id"]
        file_id, current_id = seeded["files"]["keeper"]
        other_id, other_revision = seeded["files"]["other"]
        factory = sessionmaker(seeded["engine"])
        with factory.begin() as session:
            old = FileRevision(
                file_id=file_id,
                size_bytes=100,
                mtime_ns=1,
                sha256="a" * 64,
                parse_status="ok",
                observer_version="0.3.6",
            )
            session.add(old)
            session.flush()
            a, b = sorted([old.id, current_id])
            session.add(
                DuplicateEdge(
                    library_id=library_id,
                    file_a_id=file_id,
                    file_b_id=file_id,
                    revision_a_id=a,
                    revision_b_id=b,
                    method="text",
                    method_version="v1",
                    config_hash="test",
                    classification="related_candidate",
                )
            )
            for kind in (BlockKind.TEXT, BlockKind.FINGERPRINT):
                for fid, revision in (
                    (file_id, old.id),
                    (file_id, current_id),
                    (other_id, other_revision),
                ):
                    session.add(
                        EvidenceBlock(
                            library_id=library_id,
                            file_id=fid,
                            revision_id=revision,
                            block_kind=kind.value,
                            block_key="shared",
                        )
                    )

        engine = AnalysisEngine(factory, seeded["settings"])
        for kind in (BlockKind.TEXT, BlockKind.FINGERPRINT):
            blocks = dict(engine._blocks(library_id, kind))
            assert set(blocks["shared"]) == {current_id, other_revision}
        pairs = client.get("/api/v1/duplicates/pairs").json()
        assert pairs["total"] == 1
        assert pairs["pairs"][0]["a"]["file_id"] != pairs["pairs"][0]["b"]["file_id"]
        assert client.get("/api/v1/duplicates/summary").json()["candidate_pairs"]["total"] == 1

    def test_a_page_of_pairs_carries_both_sides_and_the_evidence(self, client: TestClient) -> None:
        body = client.get("/api/v1/duplicates/pairs").json()
        assert body["total"] == 1
        pair = body["pairs"][0]
        assert pair["classification"] == "probable_recording"
        assert pair["score"] == pytest.approx(0.93)
        assert pair["evidence"]["coverage"] == pytest.approx(0.95)
        assert pair["a"]["playable"] and pair["b"]["playable"]
        assert pair["a"]["path"]
        assert pair["b"]["path"]
        assert pair["meaning"]["caution"]

    def test_pair_filters_are_allowlisted(self, client: TestClient) -> None:
        assert client.get("/api/v1/duplicates/pairs?classification=x").status_code == 422
        assert client.get("/api/v1/duplicates/pairs?method=x").status_code == 422
        assert client.get("/api/v1/duplicates/pairs?decision=x").status_code == 422

    def test_filtering_by_undecided_finds_the_pair(self, client: TestClient) -> None:
        assert client.get("/api/v1/duplicates/pairs?decision=undecided").json()["total"] == 1
        assert client.get("/api/v1/duplicates/pairs?decision=distinct").json()["total"] == 0

    def test_rejecting_a_pair_records_it_durably(self, client: TestClient) -> None:
        pair_id = client.get("/api/v1/duplicates/pairs").json()["pairs"][0]["id"]
        response = client.post(
            f"/api/v1/duplicates/pairs/{pair_id}/decision",
            json={"verdict": "distinct", "rationale": "Different mixes."},
        )
        assert response.status_code == 200
        assert response.json()["verdict"] == "distinct"

        listed = client.get("/api/v1/duplicates/pairs?decision=distinct").json()
        assert listed["total"] == 1
        assert listed["pairs"][0]["decision"]["verdict"] == "distinct"

    def test_confirming_a_pair_answers_the_keeper_question_immediately(
        self, client: TestClient
    ) -> None:
        """Rather than making the owner wait for the next analysis run."""
        pair_id = client.get("/api/v1/duplicates/pairs").json()["pairs"][0]["id"]
        response = client.post(
            f"/api/v1/duplicates/pairs/{pair_id}/decision", json={"verdict": "equivalent"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["review_group_key"].startswith("pair:")
        assert body["recommendation"] is not None

        group = client.get(
            "/api/v1/duplicates/group", params={"key": body["review_group_key"]}
        ).json()
        assert group["member_count"] == 2
        assert group["meaning"]["label"] == "Confirmed equivalent"

    def test_an_unknown_pair_is_a_404(self, client: TestClient) -> None:
        response = client.post(
            f"/api/v1/duplicates/pairs/{uuid.uuid4()}/decision",
            json={"verdict": "distinct"},
        )
        assert response.status_code == 404


class TestSelectionAndBulk:
    def test_selection_returns_explicit_keys_rather_than_a_filter(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """ "All 412 exact matches" has to mean *those* 412."""
        body = client.post("/api/v1/duplicates/selection", json={"relation": "bytes"}).json()
        assert body["count"] == 1
        assert body["group_keys"] == [seeded["group_key"]]
        assert body["truncated"] is False

    def test_selection_spans_every_matching_group_not_a_page(self, client: TestClient) -> None:
        """Asserted by comparing against the unpaginated total."""
        total = client.get("/api/v1/duplicates/groups?page_size=1").json()["total"]
        selected = client.post("/api/v1/duplicates/selection", json={}).json()
        assert selected["count"] == total

    def test_a_bulk_accept_previews_before_it_applies(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        body = client.post(
            "/api/v1/duplicates/bulk/accept-keepers",
            json={"group_keys": [seeded["group_key"]], "dry_run": True},
        ).json()
        assert body["dry_run"] is True
        assert body["groups_to_apply"] == 1
        assert body["copies_to_mark_unwanted"] == 1
        assert body["preview"][0]["keeper_file_id"] == str(seeded["files"]["keeper"][0])

        # And nothing was recorded.
        assert client.get("/api/v1/duplicates/summary").json()["groups"]["reviewed"] == 0

    def test_a_bulk_accept_applies_when_asked(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        body = client.post(
            "/api/v1/duplicates/bulk/accept-keepers",
            json={"group_keys": [seeded["group_key"]], "dry_run": False},
        ).json()
        assert body["groups_applied"] == 1

        detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        dispositions = {member["path"]: member["disposition"] for member in detail["members"]}
        assert dispositions["Album/keeper.mp3"] == "keeper"
        assert dispositions["Elsewhere/copy.mp3"] == "unwanted"

    def test_a_count_mismatch_refuses_the_whole_action(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """The owner approved a number, and a different number is not it."""
        response = client.post(
            "/api/v1/duplicates/bulk/accept-keepers",
            json={
                "group_keys": [seeded["group_key"]],
                "expected_count": 7,
                "dry_run": False,
            },
        )
        assert response.status_code == 409
        assert "Nothing was changed" in response.json()["message"]

    def test_a_confirmed_pair_in_a_bulk_selection_is_excepted(self, client: TestClient) -> None:
        """Acoustic evidence is never settled in bulk, whatever it scores."""
        pair_id = client.get("/api/v1/duplicates/pairs").json()["pairs"][0]["id"]
        confirmed = client.post(
            f"/api/v1/duplicates/pairs/{pair_id}/decision", json={"verdict": "equivalent"}
        ).json()

        body = client.post(
            "/api/v1/duplicates/bulk/accept-keepers",
            json={"group_keys": [confirmed["review_group_key"]], "dry_run": True},
        ).json()
        assert body["groups_to_apply"] == 0
        assert "individual review" in body["exceptions"][0]["reason"]

    def test_bulk_never_overwrites_an_existing_decision(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        client.post(
            "/api/v1/duplicates/group/decisions",
            json={
                "group_key": seeded["group_key"],
                "decisions": [
                    {"file_id": str(seeded["files"]["copy"][0]), "disposition": "keeper"}
                ],
            },
        )
        body = client.post(
            "/api/v1/duplicates/bulk/accept-keepers",
            json={"group_keys": [seeded["group_key"]], "dry_run": False},
        ).json()
        assert body["groups_applied"] == 0
        assert "already decided" in body["exceptions"][0]["reason"]


class TestInheritance:
    def test_accepting_a_suggestion_records_intent_and_says_nothing_was_written(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        suggestion_id = detail["inheritance"][0]["id"]

        response = client.post(
            f"/api/v1/duplicates/inheritance/{suggestion_id}", json={"intent": "accepted"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["intent"] == "accepted"
        assert "Nothing has been written" in body["note"]

    def test_declining_is_recorded_too(self, client: TestClient, seeded: dict[str, Any]) -> None:
        detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
        suggestion_id = detail["inheritance"][0]["id"]
        response = client.post(
            f"/api/v1/duplicates/inheritance/{suggestion_id}", json={"intent": "declined"}
        )
        assert response.json()["intent"] == "declined"

    def test_an_answer_that_stops_matching_the_group_says_so(
        self, client: TestClient, seeded: dict[str, Any], migrated_engine: Engine
    ) -> None:
        from sqlalchemy.orm import Session

        params = {"key": seeded["group_key"]}
        before = client.get("/api/v1/duplicates/group", params=params).json()["inheritance"][0]
        client.post(f"/api/v1/duplicates/inheritance/{before['id']}", json={"intent": "accepted"})

        with Session(migrated_engine) as session, session.begin():
            record = session.get(File, seeded["files"]["copy"][0])
            assert record is not None
            revision = FileRevision(
                file_id=record.id,
                size_bytes=1,
                mtime_ns=2,
                sha256=uuid.uuid4().hex * 2,
                parse_status="ok",
                observer_version="0.2.0",
            )
            session.add(revision)
            session.flush()
            record.current_revision_id = revision.id
            session.add(FileTags(revision_id=revision.id, has_tags=False))
            member = session.scalars(
                select(DuplicateGroupMember).where(DuplicateGroupMember.file_id == record.id)
            ).one()
            member.revision_id = revision.id
            session.flush()
            suggest_inheritance(session, seeded["library_id"], seeded["group_key"])

        after = client.get("/api/v1/duplicates/group", params=params).json()["inheritance"][0]
        assert (before["applies"], after["applies"]) == (True, False)
        assert after["rationale"] != before["rationale"]

    def test_an_unknown_suggestion_is_a_404(self, client: TestClient) -> None:
        response = client.post(
            f"/api/v1/duplicates/inheritance/{uuid.uuid4()}", json={"intent": "accepted"}
        )
        assert response.status_code == 404


class TestAnalysisStatus:
    def test_coverage_is_reported_per_mechanism_with_its_meaning(self, client: TestClient) -> None:
        body = client.get("/api/v1/analysis/status").json()
        mechanisms = {entry["mechanism"]: entry for entry in body["mechanisms"]}
        assert set(mechanisms) == {"payload", "decoded", "fingerprint", "text"}
        for entry in mechanisms.values():
            assert entry["label"]
            assert entry["establishes"]
            assert "eligible_files" in entry
            assert "not_yet_analysed" in entry

    def test_nothing_analysed_is_not_reported_as_nothing_found(self, client: TestClient) -> None:
        """The seeded catalogue has evidence rows for nothing."""
        body = client.get("/api/v1/analysis/status").json()
        for entry in body["mechanisms"]:
            assert entry["with_evidence"] == 0
            assert entry["not_yet_analysed"] == entry["eligible_files"]
        assert body["last_analysis"] is None

    def test_analysis_staleness_is_separate_from_scan_status(self, client: TestClient) -> None:
        body = client.get("/api/v1/analysis/status").json()
        assert "last_scan" in body
        assert "last_analysis" in body
        assert "analysis_is_stale" in body

    def test_the_capability_report_is_included(self, client: TestClient) -> None:
        body = client.get("/api/v1/analysis/status").json()
        assert {program["name"] for program in body["capabilities"]["programs"]} == {
            "ffmpeg",
            "fpcalc",
            "keyfinder-cli",
        }

    def test_the_payload_algorithms_are_published(self, client: TestClient) -> None:
        """So the interface can show which rule produced a digest."""
        body = client.get("/api/v1/analysis/status").json()
        payload = next(entry for entry in body["mechanisms"] if entry["mechanism"] == "payload")
        assert set(payload["algorithms"]) == {"mp3", "flac", "mp4"}


class TestStartingAnalysis:
    def test_a_run_is_enqueued(self, client: TestClient) -> None:
        response = client.post("/api/v1/analysis/runs", json={"mode": "incremental"})
        assert response.status_code == 202
        body = response.json()
        assert body["state"] == "queued"
        assert body["mechanisms"]

    def test_an_unknown_mechanism_is_refused(self, client: TestClient) -> None:
        response = client.post("/api/v1/analysis/runs", json={"mechanisms": ["telepathy"]})
        assert response.status_code == 422
        assert "Unknown mechanism" in response.json()["message"]

    def test_an_invalid_mode_is_refused(self, client: TestClient) -> None:
        assert client.post("/api/v1/analysis/runs", json={"mode": "sideways"}).status_code == 422

    def test_a_held_library_refuses_a_new_run(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """And says which operation holds it, so the owner can act."""
        from sqlalchemy.orm import Session

        from trackledger.analysis.reservations import acquire
        from trackledger.persistence.analysis import OperationKind

        with Session(seeded["engine"]) as session, session.begin():
            acquire(
                session,
                seeded["library_id"],
                OperationKind.SCAN,
                lease_seconds=300,
            )

        response = client.post("/api/v1/analysis/runs", json={})
        assert response.status_code == 409
        assert "scan is already running" in response.json()["message"]

    def test_the_api_does_not_write_the_reservation_table(
        self, client: TestClient, seeded: dict[str, Any]
    ) -> None:
        """The API role may not, so the check has to be read-only.

        A reservation left behind by a killed container is reported as not
        blocking and the worker reclaims it; the API must not try.
        """
        from sqlalchemy.orm import Session

        from trackledger.analysis.reservations import acquire
        from trackledger.persistence.analysis import LibraryOperation, OperationKind

        with Session(seeded["engine"]) as session, session.begin():
            acquire(session, seeded["library_id"], OperationKind.SCAN)

        assert client.post("/api/v1/analysis/runs", json={}).status_code == 202

        with Session(seeded["engine"]) as session:
            row = session.execute(
                select(LibraryOperation).where(LibraryOperation.library_id == seeded["library_id"])
            ).scalar_one()
            assert row.released_at is None, "the API must not have released it"


class TestOverviewIntegration:
    def test_the_duplicates_metric_is_no_longer_unavailable(self, client: TestClient) -> None:
        body = client.get("/api/v1/catalogue/overview").json()
        keys = {metric["key"]: metric for metric in body["metrics"]}
        assert "duplicates" not in keys
        assert "duplicate_groups" in keys
        assert "duplicate_candidates" in keys

    def test_before_any_analysis_the_metrics_are_not_analysed_not_zero(
        self, client: TestClient
    ) -> None:
        """Zero would claim the library has no duplicates. Nothing has looked."""
        body = client.get("/api/v1/catalogue/overview").json()
        keys = {metric["key"]: metric for metric in body["metrics"]}
        for key in ("duplicate_groups", "duplicate_candidates"):
            assert keys[key]["state"] == "not_analysed"
            assert keys[key]["count"] is None
            assert "nothing analyses on deployment" in keys[key]["detail"]


def test_review_decisions_are_written_by_the_api_role(
    client: TestClient, seeded: dict[str, Any]
) -> None:
    """A decision arrives from a click and is saved while the owner watches.

    The API role is read-only over catalogue data — files, revisions, tags,
    evidence — and writes only the owner's own decisions. This is the line, and
    it is worth a test because widening it is how an API ends up able to rewrite
    the record of what is on disk.
    """
    from sqlalchemy.orm import Session

    response = client.post(
        "/api/v1/duplicates/group/decisions",
        json={
            "group_key": seeded["group_key"],
            "decisions": [{"file_id": str(seeded["files"]["keeper"][0]), "disposition": "keeper"}],
        },
    )
    assert response.status_code == 200
    with Session(seeded["engine"]) as session:
        assert (
            session.execute(
                select(ReviewDecision).where(ReviewDecision.group_key == seeded["group_key"])
            ).scalar_one()
            is not None
        )


def test_durable_keeper_batch(client: TestClient, seeded: dict[str, Any]) -> None:
    from types import SimpleNamespace

    from sqlalchemy.orm import sessionmaker

    from trackledger.jobs.keeper_batch import make_keeper_handler

    preview = client.post("/api/v1/duplicates/keeper-batches", json={}).json()
    assert preview["groups_to_apply"] == 1
    url = "/api/v1/duplicates/keeper-batches/" + preview["batch_id"]
    confirmed = client.post(url).json()
    assert confirmed["job_id"] == client.post(url).json()["job_id"]
    context = SimpleNamespace(
        payload={"batch_id": preview["batch_id"]},
        should_stop=lambda: False,
        checkpoint=lambda **_kwargs: None,
    )
    run = make_keeper_handler(sessionmaker(seeded["engine"]))
    assert run(context)["saved"] == 1
    assert run(context)["saved"] == 1
    assert client.get(url).json()["saved"] == 1
    assert client.get("/api/v1/duplicates/summary").json()["groups"]["reviewed"] == 1


def test_recording_preview_and_manual_precedence(client: TestClient) -> None:
    endpoint = "/api/v1/duplicates/recording-rules"
    rules = client.get(endpoint).json()
    assert rules["audio"] is False
    rules["audio"] = True
    preview = client.post(endpoint + "/preview", json=rules).json()
    assert preview["pending"] == 1
    pair = client.get("/api/v1/duplicates/pairs").json()["pairs"][0]
    assert (
        client.post(
            f"/api/v1/duplicates/pairs/{pair['id']}/decision", json={"verdict": "distinct"}
        ).status_code
        == 200
    )
    assert client.put(endpoint, json=rules).status_code == 200
    assert client.post(endpoint + "/preview", json=rules).json()["manual"] == 1
    assert client.get("/api/v1/duplicates/pairs?decision=undecided").json()["total"] == 0
    assert (
        client.get("/api/v1/job-activity?pane=queued").json()["jobs"][0]["kind"]
        == "recording_review"
    )


def test_automatic_verdict_reconciles_and_yields_to_owner(
    client: TestClient, seeded: dict[str, Any]
) -> None:
    from types import SimpleNamespace

    from sqlalchemy.orm import sessionmaker

    from trackledger.jobs.recording_review import make_review_handler
    from trackledger.persistence.analysis import RecordingMeasurement

    factory = sessionmaker(seeded["engine"])
    with factory.begin() as session:
        edge = session.scalars(select(DuplicateEdge)).one()
        session.add(
            RecordingMeasurement(
                revision_a_id=edge.revision_a_id,
                revision_b_id=edge.revision_b_id,
                evidence={
                    "score": 1.0,
                    "coverage": 1.0,
                    "boundary_ok": True,
                    "weakest": 1.0,
                    "weakest_at": 0,
                    "duration": 0.01,
                    "leading": 1,
                    "trailing": 1.6,
                },
            )
        )
    endpoint = "/api/v1/duplicates/recording-rules"
    rules = {**client.get(endpoint).json(), "audio": True, "coverage": 0.90, "similarity": 0.90}
    ctx = SimpleNamespace(
        payload={"library_id": str(seeded["library_id"]), "apply": True},
        should_stop=lambda: False,
        checkpoint=lambda **_kwargs: None,
    )
    worker = make_review_handler(seeded["settings"], factory)
    assert client.post(endpoint + "/preview", json=rules).json()["audio"] == 1
    client.put(endpoint, json=rules).raise_for_status()
    worker(ctx)
    pair = client.get("/api/v1/duplicates/pairs?decision=automatic").json()["pairs"][0]
    assert pair["decision"]["automatic"] and pair["decision"]["verdict"] == "equivalent"
    rules["trailing"] = 0.5
    assert client.post(endpoint + "/preview", json=rules).json()["withdraw"] == 1
    client.put(endpoint, json=rules).raise_for_status()
    worker(ctx)
    assert client.get("/api/v1/duplicates/pairs?decision=undecided").json()["total"] == 1
    client.post(
        f"/api/v1/duplicates/pairs/{pair['id']}/decision", json={"verdict": "distinct"}
    ).raise_for_status()
    rules["trailing"] = 2
    client.put(endpoint, json=rules).raise_for_status()
    worker(ctx)
    assert client.get("/api/v1/duplicates/pairs?decision=distinct").json()["total"] == 1


def test_cancelled_job_appears_in_history(client: TestClient) -> None:
    job_id = client.post("/api/v1/system/jobs/synthetic", json={}).json()["job_id"]
    assert client.post(f"/api/v1/jobs/{job_id}/cancel").json()["state"] == "cancelled"
    for filters in ({}, {"state": "cancelled"}):
        history = client.get("/api/v1/job-activity", params={"pane": "history", **filters}).json()
        assert any(
            job["job_id"] == job_id and job["state"] == "cancelled" for job in history["jobs"]
        )
