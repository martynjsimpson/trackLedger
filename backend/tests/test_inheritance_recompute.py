"""Recomputing a group's inheritance suggestions keeps the owner's answers (WORK-052).

The loss is in which rows a recomputation deletes, so it needs a real database.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import select

from trackledger.analysis.inheritance import suggest_inheritance
from trackledger.persistence.analysis import (
    DuplicateGroup,
    DuplicateGroupMember,
    GroupRelation,
    InheritanceIntent,
    InheritanceSuggestion,
    KeeperOutcome,
    KeeperRecommendation,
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
    from sqlalchemy.orm import Session

pytestmark = pytest.mark.integration

KEY = "payload:v1:" + "a" * 64


def _revise(session: Session, record: File, tags: dict[str, str]) -> FileRevision:
    revision = FileRevision(
        file_id=record.id,
        size_bytes=1,
        mtime_ns=1,
        sha256=uuid.uuid4().hex * 2,
        parse_status="ok",
        container="mp3",
        audio_codec="mp3",
        observer_version="t",
    )
    session.add(revision)
    session.flush()
    record.current_revision_id = revision.id
    session.add(FileTags(revision_id=revision.id, has_tags=True, **tags))
    session.flush()
    return revision


def _seed(
    session: Session, copies: dict[str, dict[str, str]]
) -> tuple[uuid.UUID, dict[str, File], dict[str, DuplicateGroupMember]]:
    """A group of these copies, with the one named ``keeper`` recommended."""
    library = Library(name="R", root_path="/music")
    session.add(library)
    session.flush()
    group = DuplicateGroup(
        library_id=library.id,
        group_key=KEY,
        relation=GroupRelation.PAYLOAD.value,
        relation_version="v1",
        comparison_domain="x",
        shared_value="a" * 64,
        member_count=len(copies),
        total_bytes=1,
    )
    session.add(group)
    session.flush()
    files, members = {}, {}
    for name, tags in copies.items():
        record = File(
            library_id=library.id,
            relative_path=name,
            normalised_path=name,
            state=FileState.PRESENT.value,
            kind=FileKind.AUDIO_SUPPORTED.value,
        )
        session.add(record)
        session.flush()
        revision = _revise(session, record, tags)
        member = DuplicateGroupMember(group_id=group.id, file_id=record.id, revision_id=revision.id)
        session.add(member)
        files[name], members[name] = record, member
    session.add(
        KeeperRecommendation(
            library_id=library.id,
            group_key=KEY,
            outcome=KeeperOutcome.RECOMMENDED.value,
            recommended_file_id=files["keeper"].id,
            reason_code="x",
            explanation={},
        )
    )
    session.flush()
    return library.id, files, members


def _rows(session: Session) -> dict[str, tuple[uuid.UUID, str]]:
    session.expire_all()
    return {r.field: (r.id, r.intent) for r in session.scalars(select(InheritanceSuggestion))}


def _answer(session: Session, field: str, intent: InheritanceIntent) -> None:
    row = session.scalars(
        select(InheritanceSuggestion).where(InheritanceSuggestion.field == field)
    ).one()
    row.intent = intent.value
    row.decided_at = datetime.now(UTC)
    session.flush()


def _strip_tags(
    session: Session, files: dict[str, File], members: dict[str, DuplicateGroupMember]
) -> None:
    members["copy"].revision_id = _revise(session, files["copy"], {}).id
    session.flush()


@pytest.mark.parametrize("intent", [InheritanceIntent.ACCEPTED, InheritanceIntent.DECLINED])
def test_a_recomputation_yielding_nothing_removes_only_the_unanswered(
    db_session: Session, intent: InheritanceIntent
) -> None:
    library_id, files, members = _seed(
        db_session, {"keeper": {}, "copy": {"genre": "House", "comment": "cue"}}
    )
    assert suggest_inheritance(db_session, library_id, KEY) == 2
    _answer(db_session, "genre", intent)
    answered_id = _rows(db_session)["genre"][0]

    _strip_tags(db_session, files, members)

    assert suggest_inheritance(db_session, library_id, KEY) == 0
    assert _rows(db_session) == {"genre": (answered_id, intent.value)}


def test_an_answer_survives_when_the_group_still_yields_other_suggestions(
    db_session: Session,
) -> None:
    library_id, files, members = _seed(
        db_session, {"keeper": {}, "copy": {"genre": "House"}, "other": {"comment": "cue"}}
    )
    suggest_inheritance(db_session, library_id, KEY)
    _answer(db_session, "genre", InheritanceIntent.DECLINED)
    before = _rows(db_session)

    _strip_tags(db_session, files, members)

    assert suggest_inheritance(db_session, library_id, KEY) == 1
    assert _rows(db_session) == before


def test_losing_the_recommended_keeper_removes_only_the_unanswered(db_session: Session) -> None:
    library_id, _, _ = _seed(
        db_session, {"keeper": {}, "copy": {"genre": "House", "comment": "cue"}}
    )
    suggest_inheritance(db_session, library_id, KEY)
    _answer(db_session, "genre", InheritanceIntent.DECLINED)
    answered = _rows(db_session)["genre"]

    recommendation = db_session.scalars(select(KeeperRecommendation)).one()
    recommendation.outcome = KeeperOutcome.UNRESOLVED.value
    recommendation.recommended_file_id = None
    db_session.flush()

    assert suggest_inheritance(db_session, library_id, KEY) == 0
    assert _rows(db_session) == {"genre": answered}
