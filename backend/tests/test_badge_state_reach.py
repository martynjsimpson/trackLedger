"""Three review states the fixture library cannot produce, established for real.

WORK-039. The 50 files under ``fixtures/music`` never reach a pair the owner's
recording rules matched automatically, a pair the owner judged by hand, or a
file whose review has gone stale. That is not a gap in the audio: all three
are *decisions* held in PostgreSQL, not properties of any file, so no file can
carry them and a generator script would be generating the wrong thing. They are
reached by establishing the state against a real database and reading it back
through the real API, which is what the interface's badges are rendered from:

``Automatically matched``
    ``pair.decision.automatic`` is true. Reached by running the real
    ``recording_review`` handler against a measured pair under a saved policy,
    not by writing the flag.
``you judged: <verdict>``
    ``pair.decision.automatic`` is false and ``verdict`` is the owner's.
``changed since reviewed``
    ``member.decision_is_stale`` is true and the group reports it. Reached by
    giving a reviewed file a new current revision, which is how a rescan finds
    changed bytes.

The fourth badge in WORK-039, ``Degraded``, is deliberately absent. No check in
``trackledger/api/status.py`` returns ``CheckState.DEGRADED`` today (every
``state=`` in that module is ok, failed or unknown; degraded exists only in the
enum and in the aggregate), so no stack state, seeded or otherwise, can make
the API say it. The frontend renders it from a payload the test supplies; see
``frontend/tests/components/badge-states.test.tsx``.

The seeding builds on ``test_duplicates_api``'s catalogue rather than a second
copy of it.
"""

# Fixtures imported from test_duplicates_api are used by parameter name, which ruff reads as
# redefinition. That is how pytest wants them shared short of a conftest change.
# ruff: noqa: F811
from __future__ import annotations

import uuid
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from tests.test_duplicates_api import api_settings, client, seeded  # noqa: F401
from trackledger.jobs.recording_review import make_review_handler
from trackledger.persistence.analysis import DuplicateEdge, RecordingMeasurement
from trackledger.persistence.catalogue import File, FileRevision

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

pytestmark = pytest.mark.integration

PAIRS = "/api/v1/duplicates/pairs"
RULES = "/api/v1/duplicates/recording-rules"


def _run_review_handler(seeded: dict[str, Any]) -> None:
    ctx = SimpleNamespace(
        payload={"library_id": str(seeded["library_id"]), "apply": True},
        should_stop=lambda: False,
        checkpoint=lambda **_kwargs: None,
    )
    make_review_handler(seeded["settings"], sessionmaker(seeded["engine"]))(ctx)


def _measure_the_pair(seeded: dict[str, Any]) -> None:
    with sessionmaker(seeded["engine"]).begin() as session:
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


def test_an_automatically_matched_pair_is_reachable(
    client: TestClient, seeded: dict[str, Any]
) -> None:
    assert client.get(PAIRS).json()["pairs"][0]["decision"] is None, (
        "the control: undecided to begin with"
    )
    _measure_the_pair(seeded)
    rules = {**client.get(RULES).json(), "audio": True, "coverage": 0.90, "similarity": 0.90}
    client.put(RULES, json=rules).raise_for_status()
    _run_review_handler(seeded)

    pair = client.get(f"{PAIRS}?decision=automatic").json()["pairs"][0]
    assert pair["decision"]["automatic"] is True
    assert pair["decision"]["verdict"] == "equivalent"


@pytest.mark.parametrize("verdict", ["equivalent", "distinct"])
def test_a_pair_with_a_recorded_owner_verdict_is_reachable(
    client: TestClient, verdict: str
) -> None:
    pair = client.get(PAIRS).json()["pairs"][0]
    client.post(f"{PAIRS}/{pair['id']}/decision", json={"verdict": verdict}).raise_for_status()

    decided = client.get(PAIRS).json()["pairs"][0]["decision"]
    assert decided["automatic"] is False, "an owner's verdict is never reported as automatic"
    assert decided["verdict"] == verdict
    assert client.get(f"{PAIRS}?decision=automatic").json()["total"] == 0


def test_a_file_whose_review_has_gone_stale_is_reachable(
    client: TestClient, seeded: dict[str, Any]
) -> None:
    keeper, _ = seeded["files"]["keeper"]
    copy, _ = seeded["files"]["copy"]
    client.post(
        "/api/v1/duplicates/group/decisions",
        json={
            "group_key": seeded["group_key"],
            "decisions": [
                {"file_id": str(keeper), "disposition": "keeper"},
                {"file_id": str(copy), "disposition": "unwanted"},
            ],
        },
    ).raise_for_status()
    detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
    assert not any(m["decision_is_stale"] for m in detail["members"]), (
        "the control: nothing is stale yet"
    )
    assert detail["stale_decisions"] == []

    # A rescan found new bytes at the same path: the file gains a revision.
    with Session(seeded["engine"]) as session, session.begin():
        replacement = FileRevision(
            file_id=copy,
            size_bytes=5_000_000,
            mtime_ns=2,
            sha256=uuid.uuid4().hex * 2,
            parse_status="ok",
            container="mp3",
            audio_codec="mp3",
            observer_version="0.2.0",
        )
        session.add(replacement)
        session.flush()
        session.get_one(File, copy).current_revision_id = replacement.id

    detail = client.get("/api/v1/duplicates/group", params={"key": seeded["group_key"]}).json()
    stale = {m["file_id"] for m in detail["members"] if m["decision_is_stale"]}
    assert stale == {str(copy)}
    assert detail["stale_decisions"] == [str(copy)]
    groups = client.get("/api/v1/duplicates/groups").json()["groups"]
    assert [g["stale_decisions"] for g in groups] == [1]
