"""The owner's decisions about proposals (ADR-0033, ADR-0034, ADR-0035)."""

from __future__ import annotations

import threading
import uuid
from contextlib import contextmanager
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from tests.planning_catalogue import PASSWORD, pair_of_copies
from trackledger.api.app import create_app
from trackledger.persistence.analysis import ReviewDecision
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileRevision, Library
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    DecisionPreview,
    DecisionPreviewItem,
    DecisionVerb,
    SimulationRun,
    Verdict,
)
from trackledger.planning import decisions
from trackledger.planning.policies import ensure_policies

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration


def removals(catalogue: Catalogue) -> dict[str, uuid.UUID]:
    """``{folder: id}`` of the current quarantine proposals."""
    with catalogue.factory() as session:
        rows = session.execute(
            select(File.relative_path, Action.id)
            .join(Action, Action.target_file_id == File.id)
            .where(Action.status == "proposed", Action.type == "quarantine_file")
        ).all()
    return {path.split("/")[0]: ident for path, ident in rows}


def genre_choice(catalogue: Catalogue) -> tuple[uuid.UUID, uuid.UUID]:
    """Two proposals that oppose each other: House and Techno for one blank."""
    keeper = catalogue.file("keeper.mp3", artist="A", title="T", album="L")
    house = catalogue.file("house.mp3", artist="A", title="T", genre="House")
    techno = catalogue.file("techno.mp3", artist="A", title="T", genre="Techno")
    catalogue.group(keeper, house, techno)
    catalogue.run()
    with catalogue.factory() as session:
        rows = session.scalars(select(Action).where(Action.facet == "genre")).all()
    found = {a.changes[0]["after"]: a.id for a in rows}
    return found["House"], found["Techno"]


def decide(
    catalogue: Catalogue, action_id: uuid.UUID, verdict: Verdict, **kwargs: Any
) -> ActionDecision:
    with catalogue.factory.begin() as session:
        decision, _rejected = decisions.decide(
            session, catalogue.library_id, action_id, verdict, **kwargs
        )
    return decision


def refusal(catalogue: Catalogue, action_id: uuid.UUID, verdict: Verdict) -> str:
    with pytest.raises(decisions.DecisionRefusedError) as refused:
        decide(catalogue, action_id, verdict)
    return refused.value.code


def preview_of(
    catalogue: Catalogue, verb: DecisionVerb = DecisionVerb.APPROVE, **kwargs: Any
) -> DecisionPreview:
    kwargs.setdefault("action_type", "quarantine_file")
    kwargs.setdefault("evidence_classes", ["payload"])
    with catalogue.factory.begin() as session:
        return decisions.create_preview(session, catalogue.library_id, verb=verb, **kwargs)


def confirm(catalogue: Catalogue, preview: DecisionPreview) -> DecisionPreview:
    with catalogue.factory.begin() as session:
        return decisions.confirm_preview(
            session, catalogue.library_id, preview.id, preview.eligible
        )


def standing(catalogue: Catalogue) -> dict[uuid.UUID, str]:
    """``{action id: verdict}`` of the active decisions."""
    with catalogue.factory() as session:
        return dict(
            session.execute(
                select(ActionDecision.action_id, ActionDecision.verdict).where(
                    ActionDecision.revoked_at.is_(None)
                )
            ).all()
        )


def history(catalogue: Catalogue, action_id: uuid.UUID) -> list[tuple[str, str | None]]:
    """``(verdict, revoke reason)``, oldest first."""
    with catalogue.factory() as session:
        return [
            (d.verdict, d.revoke_reason)
            for d in session.scalars(
                select(ActionDecision)
                .where(ActionDecision.action_id == action_id)
                .order_by(ActionDecision.decided_at)
            )
        ]


@contextmanager
def signed_in(catalogue: Catalogue) -> Iterator[TestClient]:
    app = create_app(catalogue.settings, engine=catalogue.engine)
    with TestClient(app) as client:
        client.post("/api/v1/auth/login", json={"username": "owner", "password": PASSWORD})
        yield client


class TestBulk:
    def test_evidence_that_changes_after_the_preview_neither_joins_nor_slips_through(
        self, catalogue: Catalogue
    ) -> None:
        copies = {folder: pair_of_copies(catalogue, folder) for folder in "abcd"}
        catalogue.run()
        frozen = removals(catalogue)
        preview = preview_of(catalogue)
        assert (preview.matched, preview.eligible) == (4, 4)

        # A new match, a member that goes missing, one superseded and one decided.
        pair_of_copies(catalogue, "new")
        catalogue.retag(copies["c"][1], genre="House")
        catalogue.run()
        with catalogue.factory.begin() as session:
            session.execute(
                update(File).where(File.relative_path == "b/copy.mp3").values(state="missing")
            )
        decide(catalogue, frozen["d"], Verdict.REJECTED)
        confirmed = confirm(catalogue, preview)

        assert (confirmed.applied, confirmed.skipped) == (1, 3)
        with catalogue.factory() as session:
            skips = dict(
                session.execute(
                    select(DecisionPreviewItem.action_id, DecisionPreviewItem.skip_reason)
                ).all()
            )
        assert skips == {
            frozen["a"]: None,
            frozen["b"]: "source_changed",
            frozen["c"]: "no_longer_current",
            frozen["d"]: "already_rejected",
        }
        assert standing(catalogue) == {frozen["a"]: "approved", frozen["d"]: "rejected"}
        assert removals(catalogue)["new"] not in standing(catalogue)

    def test_a_refused_confirmation_writes_nothing_and_a_repeated_one_changes_nothing(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue, "a")
        pair_of_copies(catalogue, "b")
        catalogue.run()
        request = {"verb": "approve", "type": "quarantine_file", "evidence_classes": ["payload"]}

        with signed_in(catalogue) as client:

            def new_preview() -> dict[str, Any]:
                response = client.post("/api/v1/actions/decisions/previews", json=request)
                assert response.status_code == 201
                return dict(response.json())

            def send(preview: dict[str, Any], count: int) -> Any:
                url = f"/api/v1/actions/decisions/previews/{preview['id']}/confirm"
                return client.post(url, json={"expected_count": count})

            expired, open_ = new_preview(), new_preview()
            with catalogue.factory.begin() as session:
                session.execute(
                    update(DecisionPreview)
                    .where(DecisionPreview.id == uuid.UUID(expired["id"]))
                    .values(expires_at=utc_now() - timedelta(seconds=1))
                )

            for preview, count, code in (
                (expired, 2, "preview_expired"),
                (open_, 1, "expected_count_mismatch"),
            ):
                response = send(preview, count)
                assert (response.status_code, response.json()["code"]) == (409, code)
                assert standing(catalogue) == {}

            listed = client.get(f"/api/v1/actions/decisions/previews/{open_['id']}/items").json()
            assert [i["target_path"] for i in listed["items"]] == ["a/copy.mp3", "b/copy.mp3"]

            first = send(open_, 2).json()
            second = send(open_, 2).json()

        assert (first["applied"], first["skipped"]) == (2, 0)
        assert second == first
        assert len(standing(catalogue)) == 2
        with catalogue.factory.begin() as session:
            assert decisions.prune_previews(session) == 1
            assert session.scalars(select(DecisionPreview.id)).all() == [uuid.UUID(open_["id"])]

    def test_revoking_spares_what_was_decided_after_the_preview_and_keeps_the_record(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue, "a")
        pair_of_copies(catalogue, "b")
        catalogue.run()
        confirm(catalogue, preview_of(catalogue))
        ids = removals(catalogue)
        preview = preview_of(catalogue, DecisionVerb.REVOKE, decision=Verdict.APPROVED)
        with catalogue.factory.begin() as session:
            decisions.revoke(session, catalogue.library_id, ids["b"])
        decide(catalogue, ids["b"], Verdict.APPROVED)

        confirmed = confirm(catalogue, preview)

        assert (confirmed.applied, confirmed.skipped) == (1, 1)
        assert standing(catalogue) == {ids["b"]: "approved"}
        assert history(catalogue, ids["a"]) == [("approved", "owner_revoked")]

    def test_a_selection_stays_inside_its_kind_and_never_picks_a_side(
        self, catalogue: Catalogue
    ) -> None:
        genre_choice(catalogue)

        other_evidence = preview_of(catalogue, evidence_classes=["bytes"])
        tags = preview_of(catalogue, action_type="set_tag_fields")

        assert other_evidence.matched == 0
        assert (tags.matched, tags.eligible) == (2, 0)
        with catalogue.factory() as session:
            listed = session.scalars(
                select(Action.type)
                .join(DecisionPreviewItem, DecisionPreviewItem.action_id == Action.id)
                .where(DecisionPreviewItem.preview_id == tags.id)
            ).all()
        assert set(listed) == {"set_tag_fields"}

    def test_an_ignored_filter_would_widen_a_selection_so_it_is_refused(
        self, catalogue: Catalogue
    ) -> None:
        kind = {"verb": "approve", "type": "quarantine_file", "evidence_classes": ["bytes"]}
        with signed_in(catalogue) as client:
            for body in (
                {k: v for k, v in kind.items() if k != "type"},
                kind | {"evidence_classes": []},
                kind | {"folder": "a"},
            ):
                response = client.post("/api/v1/actions/decisions/previews", json=body)
                assert response.status_code == 422, body


class TestDecisionsAcrossSimulations:
    def test_approval_ends_with_its_proposal_and_rejection_does_not(
        self, catalogue: Catalogue
    ) -> None:
        copies = {folder: pair_of_copies(catalogue, folder) for folder in "ab"}
        catalogue.run()
        ids = removals(catalogue)
        decide(catalogue, ids["a"], Verdict.APPROVED)
        decide(catalogue, ids["b"], Verdict.REJECTED)

        catalogue.run()
        assert standing(catalogue) == {ids["a"]: "approved", ids["b"]: "rejected"}

        for folder in "ab":
            catalogue.retag(copies[folder][1], genre="House")
        changed = catalogue.run()

        assert changed.counters["approvals_ended"] == 1
        assert history(catalogue, ids["a"]) == [("approved", "superseded")]
        # The replacements are new questions; the old answers do not carry over.
        assert set(removals(catalogue).values()).isdisjoint(standing(catalogue))

        for folder in "ab":
            catalogue.retag(copies[folder][1], genre=None)
        catalogue.run()

        assert removals(catalogue) == ids
        assert standing(catalogue) == {ids["b"]: "rejected"}

    def test_changing_your_mind_is_recorded_rather_than_overwritten(
        self, catalogue: Catalogue
    ) -> None:
        pair_of_copies(catalogue, "a")
        catalogue.run()
        ident = removals(catalogue)["a"]

        first = decide(catalogue, ident, Verdict.APPROVED)
        assert decide(catalogue, ident, Verdict.APPROVED).id == first.id
        decide(catalogue, ident, Verdict.REJECTED)
        with signed_in(catalogue) as client:
            url = f"/api/v1/actions/{ident}/decision/revoke"
            assert client.post(url).status_code == 200
            assert client.post(url).json()["code"] == "not_decided"
            shown = client.get(f"/api/v1/actions/{ident}").json()

        assert shown["decision"] is None
        assert sorted((d["verdict"], d["revoke_reason"]) for d in shown["decision_history"]) == [
            ("approved", "replaced"),
            ("rejected", "owner_revoked"),
        ]


def _reread(catalogue: Catalogue) -> None:
    """A rescan that reads a file again in place (ADR-0014)."""
    with catalogue.factory.begin() as session:
        session.execute(update(FileRevision).values(observed_at=utc_now()))


def _lender_goes_missing(catalogue: Catalogue) -> None:
    # Not the counterpart: the second copy a merged release drew from.
    with catalogue.factory.begin() as session:
        session.execute(update(File).where(File.relative_path == "two.mp3").values(state="missing"))


def _new_rule_version(catalogue: Catalogue) -> None:
    settings = catalogue.settings.model_copy(update={"keeper_lossy_floor_bps": 96_000})
    with catalogue.factory.begin() as session:
        ensure_policies(session, session.get_one(Library, catalogue.library_id), settings)


def _older_evaluator(catalogue: Catalogue) -> None:
    with catalogue.factory.begin() as session:
        session.execute(update(SimulationRun).values(evaluator_version="1"))


def _review_answer(catalogue: Catalogue) -> None:
    with catalogue.factory.begin() as session:
        file = session.scalars(select(File).where(File.relative_path == "keeper.mp3")).one()
        session.add(
            ReviewDecision(
                library_id=catalogue.library_id,
                group_key="elsewhere",
                file_id=file.id,
                revision_id=file.current_revision_id,
                disposition="keeper",
                source="owner",
            )
        )


@pytest.mark.parametrize(
    ("happens", "code"),
    [
        (_reread, "source_changed"),
        (_lender_goes_missing, "source_changed"),
        (_new_rule_version, "rules_changed"),
        (_older_evaluator, "rules_changed"),
        (_review_answer, "decision_changed"),
    ],
)
def test_a_proposal_the_world_has_moved_past_can_be_rejected_but_not_approved(
    catalogue: Catalogue, happens: Callable[[Catalogue], None], code: str
) -> None:
    full = {"album": "L", "album_artist": "A", "genre": "G", "bpm": "120", "comment": "c"}
    keeper = catalogue.file("keeper.mp3", artist="A", title="T", **full)
    one = catalogue.file("one.mp3", artist="A", title="T", album="L", year="1999")
    two = catalogue.file("two.mp3", artist="A", title="T", album="L", track_number="3")
    catalogue.group(keeper, one, two)
    catalogue.run()
    with catalogue.factory() as session:
        action = session.scalars(select(Action).where(Action.facet == "release")).one()
    assert action.target_file_id == keeper[0]
    assert {str(one[0]), str(two[0])} <= set(action.evidence["source_revisions"])

    happens(catalogue)

    assert refusal(catalogue, action.id, Verdict.APPROVED) == code
    assert standing(catalogue) == {}
    decide(catalogue, action.id, Verdict.REJECTED)


class TestContradictoryProposals:
    def test_choosing_one_rejects_the_other_only_when_named_exactly(
        self, catalogue: Catalogue
    ) -> None:
        house, techno = genre_choice(catalogue)

        with signed_in(catalogue) as client:

            def approve(ident: uuid.UUID, **extra: Any) -> Any:
                body = {"verdict": "approved", **extra}
                return client.post(f"/api/v1/actions/{ident}/decision", json=body)

            bare = approve(house).json()
            wrong = approve(house, reject_competing=[str(uuid.uuid4())]).json()
            assert (bare["code"], wrong["code"]) == ("conflicting", "competing_changed")
            assert [c["id"] for c in bare["competing"]] == [str(techno)]
            assert standing(catalogue) == {}

            chosen = approve(house, reject_competing=[str(techno)])
            assert chosen.json()["rejected_competing"] == [str(techno)]
            assert approve(techno).json()["code"] == "approved_competitor"
            assert standing(catalogue) == {house: "approved", techno: "rejected"}

            # Withdrawing the rejection contests the approval without ending it.
            client.post(f"/api/v1/actions/{techno}/decision/revoke")
            shown = client.get(f"/api/v1/actions/{house}").json()

        assert (shown["decision"]["verdict"], shown["contested"]) == ("approved", True)

    def test_two_approvals_at_once_cannot_both_succeed(self, catalogue: Catalogue) -> None:
        house, techno = genre_choice(catalogue)
        outcome: list[str] = []

        def rival() -> None:
            try:
                decide(catalogue, techno, Verdict.APPROVED, reject_competing=[house])
                outcome.append("approved")
            except decisions.DecisionRefusedError as refused:
                outcome.append(refused.code)

        thread = threading.Thread(target=rival, daemon=True)
        with catalogue.factory.begin() as session:
            decisions.decide(
                session,
                catalogue.library_id,
                house,
                Verdict.APPROVED,
                reject_competing=[techno],
            )
            thread.start()
            thread.join(timeout=1)
            waited = thread.is_alive()
        thread.join(timeout=30)

        assert waited
        assert outcome == ["approved_competitor"]
        assert standing(catalogue) == {house: "approved", techno: "rejected"}
