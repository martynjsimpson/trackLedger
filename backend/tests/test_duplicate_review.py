"""Review decisions, their protections, and the duplicate API.

The protections are the point of this file. Evidence that is merely wrong is
recoverable; a decision that leaves the owner with no copy of a track is not,
once 0.4 turns it into a proposal and 0.7 acts on it. So the tests that matter
most here are the ones asserting a refusal:

- **Last-keeper protection across overlapping groups.** A file is routinely in
  several groups at once, and marking it unwanted in the group on screen can
  empty a group that is not. DUP-06 requires "at least one valid retained file"
  and detection of "conflicting keeper decisions across overlapping groups".
- **Staleness instead of silent carry-forward.** A decision made against bytes
  that no longer exist is neither honoured nor discarded.
- **Bulk restricted to proven equality.** "Never silently bulk-mark weak
  candidates as unwanted."

Built on a small synthetic catalogue rather than the fixture library, because
these tests need to *construct* awkward shapes — overlapping groups, a changed
revision, a group with no valid member — and constructing them directly is
clearer than finding audio that happens to produce them.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import func, select

from trackledger.analysis.review import (
    DecisionRefusedError,
    apply_decisions,
    audio_is_identical_for,
    bulk_acceptable,
    decide_pair,
    group_state,
    groups_containing,
    is_bulk_eligible,
    pair_group_key,
    parse_pair_group_key,
    revoke_decision,
)
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    GroupRelation,
    KeeperOutcome,
    KeeperRecommendation,
    PairVerdict,
    ReviewDecision,
    ReviewDisposition,
)
from trackledger.persistence.catalogue import File, FileKind, FileRevision, FileState, Library

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration


@pytest.fixture
def catalogue(db_session: Session) -> dict[str, Any]:
    """A small synthetic catalogue: one library, several files and revisions."""
    library = Library(name="Review", root_path="/music")
    db_session.add(library)
    db_session.flush()

    def add_file(path: str, *, parse_status: str = "ok", codec: str | None = "mp3") -> Any:
        record = File(
            library_id=library.id,
            relative_path=path,
            normalised_path=path.casefold(),
            state=FileState.PRESENT.value,
            kind=FileKind.AUDIO_SUPPORTED.value,
        )
        db_session.add(record)
        db_session.flush()
        revision = FileRevision(
            file_id=record.id,
            size_bytes=1_000_000,
            mtime_ns=1,
            sha256=uuid.uuid4().hex * 2,
            parse_status=parse_status,
            container="mp3",
            audio_codec=codec,
            bitrate_bps=320_000,
            bitrate_source="frame_header",
            sample_rate_hz=44_100,
            channels=2,
            duration_seconds=200.0,
            observer_version="0.2.0",
        )
        db_session.add(revision)
        db_session.flush()
        record.current_revision_id = revision.id
        db_session.flush()
        return record, revision

    files = {
        "a": add_file("Album/a.mp3"),
        "b": add_file("Album/b.mp3"),
        "c": add_file("Other/c.mp3"),
        "broken": add_file("Album/broken.mp3", parse_status="malformed", codec=None),
    }
    db_session.flush()
    return {"library": library, "files": files, "session": db_session}


def make_group(
    session: Session,
    library_id: Any,
    key: str,
    members: list[tuple[Any, Any]],
    *,
    relation: GroupRelation = GroupRelation.BYTES,
) -> DuplicateGroup:
    group = DuplicateGroup(
        library_id=library_id,
        group_key=key,
        relation=relation.value,
        relation_version="v1",
        comparison_domain="sha256",
        shared_value=key.rsplit(":", 1)[-1],
        member_count=len(members),
    )
    session.add(group)
    session.flush()
    for record, revision in members:
        session.add(
            DuplicateGroupMember(group_id=group.id, file_id=record.id, revision_id=revision.id)
        )
    session.flush()
    return group


class TestGroupKeys:
    def test_a_pair_key_is_canonical_whichever_way_round(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        assert pair_group_key(first, second) == pair_group_key(second, first)

    def test_a_pair_key_round_trips(self) -> None:
        first, second = uuid.uuid4(), uuid.uuid4()
        parsed = parse_pair_group_key(pair_group_key(first, second))
        assert parsed is not None
        assert set(parsed) == {str(first), str(second)}

    def test_an_equality_key_is_not_a_pair_key(self) -> None:
        assert parse_pair_group_key("bytes:sha256:" + "a" * 64) is None

    @pytest.mark.parametrize(
        ("key", "identical"),
        [
            ("bytes:sha256:" + "a" * 64, True),
            ("payload:mp3-frames:v1:mp3:" + "a" * 64, True),
            ("decoded:ffmpeg-pcm:v1:s32le:44100:2:" + "a" * 64, True),
            (f"pair:{uuid.uuid4()}:{uuid.uuid4()}", False),
        ],
    )
    def test_only_equality_relations_establish_identical_audio(
        self, key: str, identical: bool
    ) -> None:
        """A confirmed pair is the owner's judgement, not a proof about bytes.

        Which is why the quality question is open for it and settled for the
        other three.
        """
        assert audio_is_identical_for(key) is identical
        assert is_bulk_eligible(key) is identical


class TestRecordingDecisions:
    def test_a_decision_is_recorded_against_the_revision(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "1" * 64
        make_group(session, catalogue["library"].id, key, [a, b])

        recorded = apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )
        assert len(recorded) == 2
        assert {decision.revision_id for decision in recorded} == {a[1].id, b[1].id}

    def test_a_later_decision_supersedes_rather_than_overwrites(
        self, catalogue: dict[str, Any]
    ) -> None:
        """DUP-04 requires prior intent never to be silently discarded."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "2" * 64
        make_group(session, catalogue["library"].id, key, [a, b])

        apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )
        apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.RETAIN},
        )

        history = (
            session.execute(
                select(ReviewDecision).where(
                    ReviewDecision.group_key == key, ReviewDecision.file_id == a[0].id
                )
            )
            .scalars()
            .all()
        )
        assert len(history) == 2
        assert sum(1 for row in history if row.revoked_at is None) == 1
        superseded = next(row for row in history if row.revoked_at is not None)
        assert superseded.revoke_reason == "superseded"

    def test_a_file_outside_the_group_is_refused(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b, c = (catalogue["files"][name] for name in ("a", "b", "c"))
        key = "bytes:sha256:" + "3" * 64
        make_group(session, catalogue["library"].id, key, [a, b])

        with pytest.raises(DecisionRefusedError, match="not members"):
            apply_decisions(
                session, catalogue["library"].id, key, {c[0].id: ReviewDisposition.UNWANTED}
            )

    def test_a_group_that_no_longer_exists_is_refused(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a = catalogue["files"]["a"]
        with pytest.raises(DecisionRefusedError, match="no members"):
            apply_decisions(
                session,
                catalogue["library"].id,
                "bytes:sha256:" + "9" * 64,
                {a[0].id: ReviewDisposition.KEEPER},
            )


class TestLastKeeperProtection:
    """The one outcome that must never be reachable."""

    def test_marking_every_member_unwanted_is_refused(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "4" * 64
        make_group(session, catalogue["library"].id, key, [a, b])

        with pytest.raises(DecisionRefusedError) as raised:
            apply_decisions(
                session,
                catalogue["library"].id,
                key,
                {
                    a[0].id: ReviewDisposition.UNWANTED,
                    b[0].id: ReviewDisposition.UNWANTED,
                },
            )
        assert raised.value.conflicts
        assert raised.value.conflicts[0]["group_key"] == key

    def test_nothing_is_recorded_when_a_set_is_refused(self, catalogue: dict[str, Any]) -> None:
        """Atomic: a partially applied set is how a group ends up empty."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "5" * 64
        make_group(session, catalogue["library"].id, key, [a, b])

        with pytest.raises(DecisionRefusedError):
            apply_decisions(
                session,
                catalogue["library"].id,
                key,
                {
                    a[0].id: ReviewDisposition.UNWANTED,
                    b[0].id: ReviewDisposition.UNWANTED,
                },
            )
        assert (
            session.execute(
                select(func.count())
                .select_from(ReviewDecision)
                .where(ReviewDecision.group_key == key)
            ).scalar_one()
            == 0
        )

    def test_an_overlapping_group_is_protected_too(self, catalogue: dict[str, Any]) -> None:
        """The hard half of DUP-06, and the reason this is not a per-group check.

        File ``b`` is in two groups: with ``a`` by bytes, and with ``c`` by
        payload. Marking ``b`` unwanted while looking at the first group is
        fine there — ``a`` survives — and it empties the second, where ``c`` is
        already unwanted. Nobody has chosen to keep ``a``, so it does not stand
        for the second group (ADR-0109). The refusal has to name that group.
        """
        session = catalogue["session"]
        a, b, c = (catalogue["files"][name] for name in ("a", "b", "c"))
        first = "bytes:sha256:" + "6" * 64
        second = "payload:mp3-frames:v1:mp3:" + "7" * 64
        make_group(session, catalogue["library"].id, first, [a, b])
        make_group(
            session,
            catalogue["library"].id,
            second,
            [b, c],
            relation=GroupRelation.PAYLOAD,
        )

        apply_decisions(
            session,
            catalogue["library"].id,
            second,
            {b[0].id: ReviewDisposition.KEEPER, c[0].id: ReviewDisposition.UNWANTED},
        )

        with pytest.raises(DecisionRefusedError) as raised:
            apply_decisions(
                session,
                catalogue["library"].id,
                first,
                {b[0].id: ReviewDisposition.UNWANTED},
            )
        named = {conflict["group_key"] for conflict in raised.value.conflicts}
        assert second in named, "the refusal must name the group it would empty"

    def test_an_invalid_file_cannot_be_the_surviving_copy(self, catalogue: dict[str, Any]) -> None:
        """ "Require at least one **valid** retained file."""
        session = catalogue["session"]
        a, broken = catalogue["files"]["a"], catalogue["files"]["broken"]
        key = "bytes:sha256:" + "8" * 64
        make_group(session, catalogue["library"].id, key, [a, broken])

        with pytest.raises(DecisionRefusedError):
            apply_decisions(
                session,
                catalogue["library"].id,
                key,
                {
                    a[0].id: ReviewDisposition.UNWANTED,
                    broken[0].id: ReviewDisposition.KEEPER,
                },
            )

    def test_retaining_a_copy_satisfies_the_protection(self, catalogue: dict[str, Any]) -> None:
        """Retain is as good as keeper for survival. The owner may keep several."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "aa" * 32
        make_group(session, catalogue["library"].id, key, [a, b])

        recorded = apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.RETAIN, b[0].id: ReviewDisposition.UNWANTED},
        )
        assert len(recorded) == 2

    def test_revoking_a_keeper_leaves_the_group_needing_review(
        self, catalogue: dict[str, Any]
    ) -> None:
        """Withdrawing a keeper is allowed, and cannot empty a group.

        Worth stating because the opposite looks plausible. Revoking removes a
        decision, and a file with *no* decision is not unwanted — it is simply
        undecided, and an undecided valid file is one nothing proposes to
        remove. So the group goes back to needing review with a surviving copy
        rather than ending up with none.

        ``revoke_decision`` still carries the protection. It is a guard against
        a future change to what "surviving" means, not a path reachable today,
        and that is the honest description of it.
        """
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "bb" * 32
        make_group(session, catalogue["library"].id, key, [a, b])

        recorded = apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )
        keeper = next(row for row in recorded if row.file_id == a[0].id)

        assert revoke_decision(session, catalogue["library"].id, keeper.id) is True
        state = group_state(session, catalogue["library"].id, key)
        assert a[0].id not in state.dispositions
        assert state.dispositions[b[0].id] == ReviewDisposition.UNWANTED.value
        assert state.has_surviving_copy, "the undecided copy is still a copy to keep"

    def test_an_undecided_valid_member_counts_as_surviving(self, catalogue: dict[str, Any]) -> None:
        """Which is why "mark every member unwanted" is the reachable danger.

        Nothing proposes to remove a file nobody has marked. The protection has
        to catch the set that marks *all* of them, and that is what it catches.
        """
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "ff" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        apply_decisions(
            session, catalogue["library"].id, key, {b[0].id: ReviewDisposition.UNWANTED}
        )
        assert group_state(session, catalogue["library"].id, key).has_surviving_copy

    def test_revoking_an_unwanted_decision_is_allowed(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "cc" * 32
        make_group(session, catalogue["library"].id, key, [a, b])

        recorded = apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )
        unwanted = next(row for row in recorded if row.file_id == b[0].id)
        assert revoke_decision(session, catalogue["library"].id, unwanted.id) is True

        state = group_state(session, catalogue["library"].id, key)
        assert b[0].id not in state.dispositions


class TestStaleness:
    def test_a_changed_revision_makes_a_decision_stale(self, catalogue: dict[str, Any]) -> None:
        """New bytes at the same path mean the decision was about something else.

        It is not honoured and it is not deleted: it is visibly stale and asked
        about again.
        """
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "dd" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )

        replacement = FileRevision(
            file_id=b[0].id,
            size_bytes=2_000_000,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="0.2.0",
        )
        session.add(replacement)
        session.flush()
        b[0].current_revision_id = replacement.id
        session.flush()

        state = group_state(session, catalogue["library"].id, key)
        assert b[0].id in state.stale_files
        assert b[0].id not in state.dispositions
        assert (
            session.execute(
                select(func.count())
                .select_from(ReviewDecision)
                .where(
                    ReviewDecision.file_id == b[0].id,
                    ReviewDecision.revoked_at.is_(None),
                )
            ).scalar_one()
            == 1
        ), "the decision is still recorded, just not active"

    def test_a_stale_unwanted_decision_does_not_empty_a_group(
        self, catalogue: dict[str, Any]
    ) -> None:
        """A decision about bytes that no longer exist must not be what decides."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "ee" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        apply_decisions(
            session,
            catalogue["library"].id,
            key,
            {a[0].id: ReviewDisposition.KEEPER, b[0].id: ReviewDisposition.UNWANTED},
        )

        replacement = FileRevision(
            file_id=a[0].id,
            size_bytes=3_000_000,
            mtime_ns=3,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="0.2.0",
        )
        session.add(replacement)
        session.flush()
        a[0].current_revision_id = replacement.id
        session.flush()

        state = group_state(session, catalogue["library"].id, key)
        assert state.has_surviving_copy, "a stale keeper leaves the group needing review"


class TestPairDecisions:
    def test_a_distinct_verdict_is_recorded_against_the_revision_pair(
        self, catalogue: dict[str, Any]
    ) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        decision = decide_pair(
            session,
            catalogue["library"].id,
            a[1].id,
            b[1].id,
            PairVerdict.DISTINCT,
            rationale="Different mixes.",
        )
        assert decision.verdict == PairVerdict.DISTINCT.value
        assert str(decision.revision_a_id) < str(decision.revision_b_id)

    def test_a_pair_verdict_is_order_independent(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        decide_pair(session, catalogue["library"].id, a[1].id, b[1].id, PairVerdict.DISTINCT)
        decide_pair(session, catalogue["library"].id, b[1].id, a[1].id, PairVerdict.EQUIVALENT)

        from trackledger.persistence.analysis import PairDecision

        active = (
            session.execute(select(PairDecision).where(PairDecision.revoked_at.is_(None)))
            .scalars()
            .all()
        )
        assert len(active) == 1
        assert active[0].verdict == PairVerdict.EQUIVALENT.value

    def test_confirming_a_pair_makes_it_a_review_group(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        decide_pair(session, catalogue["library"].id, a[1].id, b[1].id, PairVerdict.EQUIVALENT)
        key = pair_group_key(a[1].id, b[1].id)
        assert key in groups_containing(session, catalogue["library"].id, [a[0].id])

    def test_a_rejected_pair_is_not_a_review_group(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        decide_pair(session, catalogue["library"].id, a[1].id, b[1].id, PairVerdict.DISTINCT)
        assert groups_containing(session, catalogue["library"].id, [a[0].id]) == set()

    def test_a_missing_revision_is_refused(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a = catalogue["files"]["a"]
        with pytest.raises(DecisionRefusedError, match="no longer exists"):
            decide_pair(
                session,
                catalogue["library"].id,
                a[1].id,
                uuid.uuid4(),
                PairVerdict.DISTINCT,
            )


class TestBulkEligibility:
    def _recommend(
        self, session: Session, library_id: Any, key: str, file_id: Any, outcome: KeeperOutcome
    ) -> None:
        session.add(
            KeeperRecommendation(
                library_id=library_id,
                group_key=key,
                outcome=outcome.value,
                recommended_file_id=file_id if outcome is KeeperOutcome.RECOMMENDED else None,
                reason_code="test",
                explanation={"summary": "because the test said so"},
            )
        )
        session.flush()

    def test_a_recommended_equality_group_is_eligible(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "11" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        self._recommend(session, catalogue["library"].id, key, a[0].id, KeeperOutcome.RECOMMENDED)

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == [key]
        assert exceptions == []

    def test_a_confirmed_pair_is_never_bulk_eligible(self, catalogue: dict[str, Any]) -> None:
        """ "Never silently bulk-mark weak candidates as unwanted."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = pair_group_key(a[1].id, b[1].id)
        decide_pair(session, catalogue["library"].id, a[1].id, b[1].id, PairVerdict.EQUIVALENT)
        self._recommend(session, catalogue["library"].id, key, a[0].id, KeeperOutcome.RECOMMENDED)

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == []
        assert "individual review" in exceptions[0]["reason"]

    def test_an_unresolved_group_is_excepted_with_its_reason(
        self, catalogue: dict[str, Any]
    ) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "22" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        self._recommend(session, catalogue["library"].id, key, None, KeeperOutcome.UNRESOLVED)

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == []
        assert exceptions[0]["reason"] == "because the test said so"

    def test_a_group_with_no_recommendation_is_excepted(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "33" * 32
        make_group(session, catalogue["library"].id, key, [a, b])

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == []
        assert "no keeper recommendation" in exceptions[0]["reason"]

    def test_an_already_decided_group_is_never_overwritten(self, catalogue: dict[str, Any]) -> None:
        """A bulk action must not undo a judgement the owner made by hand."""
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "44" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        self._recommend(session, catalogue["library"].id, key, a[0].id, KeeperOutcome.RECOMMENDED)
        apply_decisions(session, catalogue["library"].id, key, {b[0].id: ReviewDisposition.KEEPER})

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == []
        assert "already decided" in exceptions[0]["reason"]

    def test_a_group_with_a_stale_decision_is_excepted(self, catalogue: dict[str, Any]) -> None:
        session = catalogue["session"]
        a, b = catalogue["files"]["a"], catalogue["files"]["b"]
        key = "bytes:sha256:" + "55" * 32
        make_group(session, catalogue["library"].id, key, [a, b])
        self._recommend(session, catalogue["library"].id, key, a[0].id, KeeperOutcome.RECOMMENDED)
        apply_decisions(session, catalogue["library"].id, key, {b[0].id: ReviewDisposition.RETAIN})

        replacement = FileRevision(
            file_id=b[0].id,
            size_bytes=4_000_000,
            mtime_ns=4,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="0.2.0",
        )
        session.add(replacement)
        session.flush()
        b[0].current_revision_id = replacement.id
        session.flush()

        eligible, exceptions = bulk_acceptable(session, catalogue["library"].id, [key])
        assert eligible == []
        assert "changed since" in exceptions[0]["reason"]


class TestGroupsContaining:
    def test_every_group_a_file_belongs_to_is_found(self, catalogue: dict[str, Any]) -> None:
        """Without this, last-keeper protection could only see one group."""
        session = catalogue["session"]
        a, b, c = (catalogue["files"][name] for name in ("a", "b", "c"))
        first = "bytes:sha256:" + "66" * 32
        second = "payload:mp3-frames:v1:mp3:" + "77" * 32
        make_group(session, catalogue["library"].id, first, [a, b])
        make_group(
            session,
            catalogue["library"].id,
            second,
            [b, c],
            relation=GroupRelation.PAYLOAD,
        )
        decide_pair(session, catalogue["library"].id, b[1].id, c[1].id, PairVerdict.EQUIVALENT)

        found = groups_containing(session, catalogue["library"].id, [b[0].id])
        assert first in found
        assert second in found
        assert pair_group_key(b[1].id, c[1].id) in found

    def test_no_files_means_no_groups(self, catalogue: dict[str, Any]) -> None:
        assert groups_containing(catalogue["session"], catalogue["library"].id, []) == set()
