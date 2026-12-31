"""``GET /workspace`` against real lists: each count, its availability, and no gating."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select, update

from tests.planning_catalogue import pair_of_copies
from tests.test_planning_decisions import decide, genre_choice, removals, signed_in
from trackledger.persistence.analysis import (
    AnalysisRun,
    DuplicateEdge,
    DuplicateGroup,
    FileEvidence,
    KeeperRecommendation,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileKind, FileRevision, ScanRun
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job
from trackledger.persistence.planning import Action, ActionDecision, Policy, Verdict

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1"
STAGES = ("ready_to_approve", "to_check", "needs_choice", "approved_ready", "held_up")


def read(client: TestClient, path: str, **params: Any) -> dict[str, Any]:
    response = client.get(f"{API}{path}", params=params)
    assert response.status_code == 200, response.text
    return dict(response.json())


def figures(workspace: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {f["key"]: f for state in workspace["states"] for f in state["figures"]}


def listed(client: TestClient, key: str, opens: dict[str, Any]) -> int:
    """The total of the list that ``opens`` leads to."""
    filters = dict(opens["filters"])
    if opens["page"] == "jobs":
        return int(read(client, "/job-activity", pane=key)["total"])
    if opens["page"] == "duplicates":
        tabs = {"candidates": "/duplicates/pairs", "groups": "/duplicates/groups"}
        return int(read(client, tabs[filters.pop("tab")], **filters)["total"])
    path = {"catalogue": "/catalogue/files", "proposals": "/actions"}[opens["page"]]
    return int(read(client, path, **filters)["total"])


def scanned(catalogue: Catalogue, status: str = "completed") -> None:
    now = utc_now()
    done = status == "completed"
    with catalogue.factory.begin() as session:
        session.add(
            ScanRun(
                library_id=catalogue.library_id,
                mode="incremental",
                status=status,
                files_seen=20 if done else 0,
                started_at=now,
                finished_at=now if done else None,
            )
        )


def analysed(catalogue: Catalogue, status: str = "completed", skip: str = "") -> None:
    """A finished analysis run, with every file but ``skip`` compared."""
    now = utc_now()
    with catalogue.factory.begin() as session:
        session.add(
            AnalysisRun(
                library_id=catalogue.library_id,
                mode="incremental",
                status=status,
                started_at=now,
                finished_at=now,
            )
        )
        if status != "completed":
            return
        read_files = File.current_revision_id.is_not(None)
        for file in session.scalars(select(File).where(File.relative_path != skip, read_files)):
            for mechanism in ("decoded", "fingerprint", "text"):
                session.add(
                    FileEvidence(
                        library_id=catalogue.library_id,
                        file_id=file.id,
                        revision_id=file.current_revision_id,
                        mechanism=mechanism,
                        algorithm="x",
                        algorithm_version="1",
                        config_hash="c",
                        status="unsupported",
                        comparison_domain="x",
                        detail={},
                    )
                )


def candidate(catalogue: Catalogue, *names: str) -> None:
    """Two files that may be one recording, found by two methods: still one pair."""
    left, right = sorted(
        (catalogue.file(name, artist="Z", title="Z", album="Z") for name in names),
        key=lambda ids: str(ids[1]),
    )
    with catalogue.factory.begin() as session:
        for method, classification in (
            ("text", "text_candidate"),
            ("fingerprint", "probable_recording"),
        ):
            session.add(
                DuplicateEdge(
                    library_id=catalogue.library_id,
                    file_a_id=left[0],
                    file_b_id=right[0],
                    revision_a_id=left[1],
                    revision_b_id=right[1],
                    method=method,
                    method_version="1",
                    config_hash="c",
                    classification=classification,
                    score=0.9,
                    evidence={},
                )
            )


def unread_files(catalogue: Catalogue) -> None:
    """Files a scan lists and never reads, so they have no revision; one has since gone."""
    with catalogue.factory.begin() as session:
        for path, state, kind in (
            ("notes.txt", "unsupported", FileKind.ANCILLARY),
            ("Album/take.wav", "unsupported", FileKind.AUDIO_UNSUPPORTED),
            ("gone.txt", "missing", FileKind.ANCILLARY),
        ):
            session.add(
                File(
                    library_id=catalogue.library_id,
                    relative_path=path,
                    normalised_path=path.casefold(),
                    state=state,
                    kind=kind.value,
                )
            )


def mixed_library(catalogue: Catalogue) -> None:
    """Undecided, approved, rejected, contradicting, waiting and lapsed proposals."""
    copies = {folder: pair_of_copies(catalogue, folder)[1] for folder in "abcde"}
    catalogue.retag(copies["d"], genre="House")  # d's removal waits for this tag edit
    revision = catalogue.file("untimed.mp3")[1]
    with catalogue.factory.begin() as session:
        session.add(
            AudioAnalysis(
                revision_id=revision,
                measure="tempo",
                library_id=catalogue.library_id,
                status="measured",
                level="check",
                value="87.50",
                algorithm="tl-tempo",
                version="1",
                detail={},
            )
        )
    genre_choice(catalogue)
    with catalogue.factory() as session:
        # By target: d's keeper is offered "House" too, so genre_choice's answer may be either.
        house = next(
            action.id
            for action in session.scalars(
                select(Action)
                .join(File, File.id == Action.target_file_id)
                .where(Action.facet == "genre", File.relative_path == "keeper.mp3")
            )
            if action.changes[0]["after"] == "House"
        )
    removal = removals(catalogue)
    decide(catalogue, removal["a"], Verdict.APPROVED)
    decide(catalogue, removal["b"], Verdict.REJECTED)
    decide(catalogue, removal["d"], Verdict.APPROVED)
    with catalogue.factory.begin() as session:
        # decide() refuses this, but an approval made before the rival appeared looks the same.
        session.add(
            ActionDecision(
                library_id=catalogue.library_id,
                action_id=house,
                verdict="approved",
                source="individual",
            )
        )
        session.execute(
            update(File).where(File.relative_path == "c/copy.mp3").values(state="missing")
        )
    candidate(catalogue, "p/1.mp3", "p/2.mp3")
    unread_files(catalogue)
    broken = catalogue.file("broken.mp3")[1]
    with catalogue.factory.begin() as session:
        session.execute(
            update(FileRevision).where(FileRevision.id == broken).values(parse_status="unreadable")
        )
        group = session.scalars(select(DuplicateGroup.group_key)).first()
        session.add(
            KeeperRecommendation(
                library_id=catalogue.library_id,
                group_key=group,
                outcome="unresolved",
                reason_code="x",
            )
        )
        session.add(Job(kind="peak_envelope", pool="analysis", payload={}))
        session.add(
            Job(
                kind="peak_envelope",
                pool="analysis",
                payload={},
                state="running",
                started_at=utc_now(),
                lease_token=uuid.uuid4(),
                claimed_by=uuid.uuid4(),
                lease_expires_at=utc_now() + timedelta(hours=1),
            )
        )
    scanned(catalogue)
    analysed(catalogue, skip="e/copy.mp3")


def test_every_count_is_the_total_of_the_list_it_opens(catalogue: Catalogue) -> None:
    mixed_library(catalogue)

    with signed_in(catalogue) as client:
        workspace = read(client, "/workspace")
        shown = figures(workspace)
        for key, figure in shown.items():
            assert figure["count"], f"{key} is not exercised by this library"
            assert figure["count"] == listed(client, key, figure["opens"]), key
        for issue in workspace["issues"]:
            for view in ("now", "projected"):
                measure = issue[view]
                assert measure["count"] == listed(client, issue["key"], measure["opens"]), (
                    issue["key"],
                    view,
                )

        # The stages partition what is not rejected, and "approved" is what a batch would take.
        rejected = read(client, "/actions", decision="rejected")["total"]
        assert rejected
        assert (
            sum(shown[stage]["count"] for stage in STAGES) + rejected
            == (read(client, "/actions")["total"])
        )
        readiness = read(client, "/batches/readiness")
        assert shown["approved_ready"]["count"] == readiness["ready"]["operations"]
        # The fixture must hold both reasons an approval can be held up.
        assert readiness["left_out"]["total"] and readiness["conflicts"]["total"]

        # A bulk decision narrowed to a stage must cover no more than the list shows.
        preview = client.post(
            f"{API}/actions/decisions/previews",
            json={
                "verb": "approve",
                "type": "quarantine_file",
                "evidence_classes": ["payload"],
                "stage": "ready_to_approve",
            },
        )
        assert preview.status_code == 201, preview.text
        wanted = {"stage": "ready_to_approve", "type": "quarantine_file"}
        rows = read(client, "/actions", **wanted)["actions"]
        items = read(client, f"/actions/decisions/previews/{preview.json()['id']}/items")
        assert {item["action_id"] for item in items["items"]} == {row["id"] for row in rows}
        assert preview.json()["matched"] == len(rows)
        assert (
            len(rows)
            < read(client, "/actions", type="quarantine_file", decision="undecided")["total"]
        )


def test_scanned_but_never_analysed_is_not_analysed_rather_than_zero(
    catalogue: Catalogue,
) -> None:
    catalogue.file("only.mp3", artist="A", title="T", album="L")
    scanned(catalogue)

    with signed_in(catalogue) as client:
        before = figures(read(client, "/workspace"))
        assert (before["not_compared"]["state"], before["not_compared"]["count"]) == ("ok", 1)
        for key in ("pairs", "keepers", *STAGES):
            figure = before[key]
            assert (figure["state"], figure["count"], figure["opens"]) == (
                "not_analysed",
                None,
                None,
            ), key

        analysed(catalogue)
        after = figures(read(client, "/workspace"))
        assert (after["pairs"]["state"], after["pairs"]["count"]) == ("ok", 0)


@pytest.mark.parametrize("status", ["cancelled", "failed"])
def test_a_first_analysis_that_did_not_complete_has_measured_nothing(
    catalogue: Catalogue, status: str
) -> None:
    catalogue.file("only.mp3")
    scanned(catalogue)
    analysed(catalogue, status=status)

    with signed_in(catalogue) as client:
        metrics = read(client, "/catalogue/overview")["metrics"]
        duplicates = [m for m in metrics if m["key"].startswith("duplicate_")]
        assert duplicates
        assert {(m["state"], m["count"]) for m in duplicates} == {("not_analysed", None)}
        assert figures(read(client, "/workspace"))["pairs"]["state"] == "not_analysed"


def test_a_first_scan_still_running_has_no_count_yet(catalogue: Catalogue) -> None:
    scanned(catalogue, status="running")

    with signed_in(catalogue) as client:
        shown = figures(read(client, "/workspace"))
        assert (shown["not_compared"]["state"], shown["not_compared"]["count"]) == (
            "in_progress",
            None,
        )
        # A scan with no job is still listed as running work.
        running = shown["running"]
        assert running["count"] == listed(client, "running", running["opens"]) == 1


def test_work_recommended_later_or_never_is_still_accepted_with_scan_advised(
    catalogue: Catalogue,
) -> None:
    catalogue.file("only.mp3")

    with signed_in(catalogue) as client:
        assert read(client, "/workspace")["next_step"]["key"] == "scan"
        for path, body in (("/analysis/runs", {}), ("/simulations", None)):
            accepted = client.post(f"{API}{path}", json=body)
            assert accepted.status_code == 202, accepted.text
            client.post(f"{API}/jobs/{accepted.json()['job_id']}/cancel")
            assert read(client, "/workspace")["next_step"]["key"] == "scan"


def test_approving_and_batching_work_while_something_else_is_advised(
    catalogue: Catalogue,
) -> None:
    pair_of_copies(catalogue)
    catalogue.run()
    removal = removals(catalogue)["a"]
    decide(catalogue, removal, Verdict.REJECTED)
    candidate(catalogue, "p/1.mp3", "p/2.mp3")
    scanned(catalogue)
    analysed(catalogue)
    catalogue.run()

    with signed_in(catalogue) as client:
        assert read(client, "/workspace")["next_step"]["key"] == "compare"

        approved = client.post(f"{API}/actions/{removal}/decision", json={"verdict": "approved"})
        assert approved.status_code == 200, approved.text
        batch = client.post(f"{API}/batches")
        assert batch.status_code == 201, batch.text
        assert read(client, "/workspace")["next_step"]["key"] == "compare"

        confirmed = client.post(
            f"{API}/batches/{batch.json()['id']}/confirm",
            json={"manifest_hash": batch.json()["manifest_hash"]},
        )
        assert confirmed.status_code == 200, confirmed.text
        # Confirming is not carrying out: progress stays unmeasured, not zero.
        verified = read(client, "/workspace")["verified"]
        assert (verified["state"], verified["count"]) == ("unavailable", None)


def test_a_new_naming_rule_version_alone_does_not_put_proposals_behind(
    catalogue: Catalogue,
) -> None:
    catalogue.run()
    with catalogue.factory.begin() as session:
        session.add(
            Policy(
                library_id=catalogue.library_id,
                kind="path_naming",
                version=2,
                rules={"mode": "preserve", "schema": 1},
                rules_hash="0" * 64,
                source="owner",
            )
        )

    with signed_in(catalogue) as client:
        assert read(client, "/actions/summary")["inputs_changed"] == []
