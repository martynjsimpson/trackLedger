"""The stages through ``GET /workspace``: each figure's list, skipping, and what is running.

The library is mostly written as rows: each figure needs tracks in one state, and
reaching them all through providers would test the providers.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import timedelta
from typing import TYPE_CHECKING, Any

import pytest
from pydantic import SecretStr
from sqlalchemy import create_engine, delete, select, text
from sqlalchemy.exc import ProgrammingError

from tests.planning_catalogue import pair_of_copies
from tests.test_batches import assemble, confirm
from tests.test_covers import chosen
from tests.test_metadata_answers import rescanned
from tests.test_moves import Moves
from tests.test_planning_decisions import decide, removals, signed_in
from tests.test_workspace import analysed, mixed_library, read, scanned
from trackledger.enrichment import answers
from trackledger.enrichment.albums import REASON_WORDS
from trackledger.enrichment.covers import COVER_PROVIDER
from trackledger.enrichment.matching import RULES_VERSION
from trackledger.measurement.tempo_key import METHODS
from trackledger.persistence.analysis import KeeperRecommendation
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import Asset, File, FileArtwork, FileTags
from trackledger.persistence.enrichment import MetadataAlbum, MetadataResult, ReleaseCover
from trackledger.persistence.measurement import AudioAnalysis
from trackledger.persistence.models import Job
from trackledger.persistence.planning import (
    ArtistMapping,
    MetadataProblem,
    SimulationRun,
    TrackArtist,
    Verdict,
    WorkspaceSkip,
)
from trackledger.persistence.roles import ensure_roles
from trackledger.planning.rules import RELEASE_FIELDS, default_template
from trackledger.providers.musicbrainz import MusicBrainz

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1"
SKIPPABLE = ("musicbrainz", "acoustid", "covers", "tempo_key")


def by_key(workspace: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {stage["key"]: stage for stage in workspace["stages"]}


def journey(client: TestClient) -> dict[str, dict[str, Any]]:
    return by_key(read(client, "/workspace"))


def skip(client: TestClient, stage: str, skipped: bool = True) -> Any:
    return client.put(f"{API}/workspace/stages/{stage}/skip", json={"skipped": skipped})


def turn(client: TestClient, provider: str) -> None:
    response = client.put(f"{API}/metadata/providers/{provider}", json={"enabled": True})
    assert response.status_code == 200, response.text


# -- the library behind every figure ---------------------------------------


def looked_up(
    catalogue: Catalogue, path: str, status: str | None, **result: Any
) -> tuple[uuid.UUID, uuid.UUID]:
    """A track, and with ``status`` what a lookup of it found."""
    file_id, revision_id = catalogue.file(path, artist="Solo", title=path)
    if status is not None:
        with catalogue.factory.begin() as session:
            session.add(
                MetadataResult(
                    file_id=file_id,
                    library_id=catalogue.library_id,
                    revision_id=revision_id,
                    **{
                        "status": status,
                        "reason": "nothing_found",
                        "observed_artist": "Solo",
                        "observed_title": path,
                        "approval_ids": [],
                        "rules_version": RULES_VERSION,
                    }
                    | result,
                )
            )
    return file_id, revision_id


def accepted(
    catalogue: Catalogue, path: str, release: uuid.UUID | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    """A track whose match the owner accepted, and with ``release`` its album."""
    file_id, revision_id = catalogue.file(path, artist="Solo", title=path)
    recording_id = uuid.uuid5(uuid.NAMESPACE_URL, path)
    if release is not None:
        chosen(catalogue, file_id, str(release), recording_id=recording_id)
        return file_id, revision_id
    snapshot = {"title": "T", "artist_credit": [], "url": "https://example.test/r"}
    with catalogue.factory.begin() as session:
        answers._record(
            session,
            catalogue.library_id,
            file_id,
            revision_id,
            "match",
            provider="musicbrainz",
            recording_id=recording_id,
            snapshot=snapshot | {"version": None, "source": "isrc", "comparison": None},
        )
    return file_id, revision_id


def album_found(catalogue: Catalogue, path: str, status: str, rules_version: int = 1) -> None:
    file_id, revision_id = accepted(catalogue, path)
    with catalogue.factory.begin() as session:
        tags = session.get_one(FileTags, revision_id)
        session.add(
            MetadataAlbum(
                file_id=file_id,
                library_id=catalogue.library_id,
                recording_id=uuid.uuid5(uuid.NAMESPACE_URL, path),
                revision_id=revision_id,
                status=status,
                reason=next(iter(REASON_WORDS)),
                observed=[getattr(tags, name) for name in RELEASE_FIELDS],
                rules_version=rules_version,
                release={"id": str(uuid.uuid4())} if status == "clear" else None,
                alternatives=[],
                release_count=1,
                fetched_at=utc_now(),
            )
        )


def asset(catalogue: Catalogue) -> str:
    sha = hashlib.sha256(b"picture").hexdigest()
    with catalogue.factory.begin() as session:
        if session.get(Asset, sha) is None:
            session.add(Asset(sha256=sha, size_bytes=7, mime_type="image/jpeg", storage_key=sha))
    return sha


def cover_found(catalogue: Catalogue, path: str, outcome: str | None) -> None:
    release = uuid.uuid4()
    accepted(catalogue, path, release)
    if outcome is None:
        return
    with catalogue.factory.begin() as session:
        session.add(
            ReleaseCover(
                provider=COVER_PROVIDER,
                release_id=release,
                outcome=outcome,
                reason="x" if outcome == "failed" else None,
                asset_sha256=asset(catalogue) if outcome == "found" else None,
                expires_at=utc_now() + timedelta(days=1) if outcome == "not_found" else None,
            )
        )


def lookups_albums_and_covers(catalogue: Catalogue) -> None:
    """Two or more tracks behind some figures, so a total of one cannot pass by luck."""
    looked_up(catalogue, "lookup/matched-1", "matched")
    looked_up(catalogue, "lookup/matched-2", "matched")
    looked_up(catalogue, "lookup/ambiguous", "ambiguous")
    looked_up(catalogue, "lookup/unmatched-asked", "unmatched", sound="nothing")
    looked_up(catalogue, "lookup/unmatched-refused", "unmatched", sound="refused")
    looked_up(catalogue, "lookup/unmatched", "unmatched")
    looked_up(catalogue, "lookup/retagged", "matched", observed_title="Before")
    looked_up(catalogue, "lookup/never", None)
    rescanned(catalogue, accepted(catalogue, "lookup/changed")[0])

    accepted(catalogue, "album/to-find")
    album_found(catalogue, "album/clear", "clear")
    album_found(catalogue, "album/review", "review")
    album_found(catalogue, "album/unresolved", "unresolved")
    album_found(catalogue, "album/old-rules", "review", rules_version=0)
    file_id, revision_id = accepted(catalogue, "album/rematched", uuid.uuid4())
    with catalogue.factory.begin() as session:
        answers._record(
            session,
            catalogue.library_id,
            file_id,
            revision_id,
            "match",
            provider="musicbrainz",
            recording_id=uuid.uuid4(),
            snapshot={
                "title": "T",
                "artist_credit": [],
                "url": "u",
                "version": None,
                "source": "isrc",
                "comparison": None,
            },
        )

    for outcome in (None, "found", "failed", "not_found"):
        cover_found(catalogue, f"cover/{outcome}", outcome)
    # A cover chosen for a release that is no longer the chosen one.
    file_id, revision_id = accepted(catalogue, "cover/moved", uuid.uuid4())
    with catalogue.factory.begin() as session:
        answers._record(
            session,
            catalogue.library_id,
            file_id,
            revision_id,
            "cover",
            provider=COVER_PROVIDER,
            recording_id=uuid.uuid5(uuid.NAMESPACE_URL, "cover/moved"),
            release_id=uuid.uuid4(),
            asset_sha256=asset(catalogue),
            snapshot={},
        )


def pictured_copy(catalogue: Catalogue) -> uuid.UUID:
    """A keeper with no picture whose copy has one; returns the keeper."""
    keeper_revision, copy_revision = pair_of_copies(catalogue, "art")
    with catalogue.factory.begin() as session:
        session.add(
            FileArtwork(
                revision_id=copy_revision,
                asset_sha256=asset(catalogue),
                picture_type=3,
                source="id3-apic",
                position=0,
            )
        )
        keeper: uuid.UUID = session.scalars(
            select(File.id).where(File.current_revision_id == keeper_revision)
        ).one()
    return keeper


def readings(catalogue: Catalogue) -> None:
    for status in ("failed", "unknown"):
        revision = catalogue.file(f"audio/{status}.mp3")[1]
        with catalogue.factory.begin() as session:
            for measure, (algorithm, version) in METHODS.items():
                session.add(
                    AudioAnalysis(
                        revision_id=revision,
                        measure=measure,
                        library_id=catalogue.library_id,
                        status=status,
                        reason="x",
                        algorithm=algorithm,
                        version=version,
                        detail={},
                    )
                )


def simulation_findings(catalogue: Catalogue) -> None:
    """Artists and problems, as if the last simulation had found them."""
    several, new = uuid.uuid4(), uuid.uuid4()
    files = [catalogue.file(f"found/{n}.mp3", title=f"found {n}") for n in range(6)]
    with catalogue.factory.begin() as session:
        run = session.scalars(
            select(SimulationRun.id)
            .where(SimulationRun.status == "completed")
            .order_by(SimulationRun.started_at.desc())
        ).first()
        about = [
            {
                "library_id": catalogue.library_id,
                "run_id": run,
                "file_id": file_id,
                "revision_id": revision_id,
            }
            for file_id, revision_id in files
        ]
        for row, artist, written in (
            (0, several, "Sevral"),
            (1, several, "SEVRAL"),
            (2, new, "Otherwise"),
        ):
            session.add(
                TrackArtist(
                    **about[row],
                    field="artist",
                    written=written,
                    provider="musicbrainz",
                    artist_id=artist,
                    credited=written,
                    provider_name="Several",
                )
            )
        session.add(
            ArtistMapping(
                library_id=catalogue.library_id,
                provider="musicbrainz",
                artist_id=new,
                name="N",
                change=[],
                keep=[],
                unmatched=[],
                snapshot={"provider_name": "N", "disambiguation": None},
            )
        )
        for row, kind in enumerate(
            ("placeholder", "malformed", "conflicting", "credit", "spelled")
        ):
            # Two fields of one track, which is still one track.
            for field in ("artist", "title"):
                session.add(
                    MetadataProblem(
                        **about[row], field=field, kind=kind, reason="too_long", value="v"
                    )
                )
        session.add(
            MetadataProblem(**about[5], field="artist", kind="credit", reason="too_long", value="v")
        )


def every_figure(catalogue: Catalogue, client: TestClient) -> None:
    """Something behind every figure but the two that need a batch."""
    mixed_library(catalogue)
    # Its queued job would be the one the worker takes instead of move planning.
    with catalogue.factory.begin() as session:
        session.execute(delete(Job))
    lookups_albums_and_covers(catalogue)
    keeper = pictured_copy(catalogue)
    suggested = catalogue.group(
        catalogue.file("sugg/1.mp3", title="s1"), catalogue.file("sugg/2.mp3", title="s2")
    )
    with catalogue.factory.begin() as session:
        session.add(
            KeeperRecommendation(
                library_id=catalogue.library_id,
                group_key=suggested,
                outcome="recommended",
                reason_code="x",
            )
        )
    readings(catalogue)
    catalogue.run()
    chosen(catalogue, keeper, str(uuid.uuid4()), recording_id=uuid.uuid4())
    catalogue.run()

    moves = Moves(catalogue, client)
    for name, title in {"1": "2", "2": "3", "3": "4", "a": "one", "b": "two"}.items():
        moves.add(f"{name}.mp3", title=title)
    moves.save()
    moves.preview()
    moves.plan()
    moves.approve("1.mp3", "a.mp3")
    moves.add("later/x.mp3", title="a new place")
    moves.preview()

    catalogue.file("unchecked.mp3", title="unchecked")
    simulation_findings(catalogue)
    for provider in ("musicbrainz", "coverartarchive"):
        turn(client, provider)


def listed(client: TestClient, opens: dict[str, Any]) -> int:
    """The total of the list that ``opens`` leads to."""
    page, filters = opens["page"], dict(opens["filters"])
    if page == "catalogue":
        return int(read(client, "/catalogue/files", **filters)["total"])
    if page == "proposals":
        return int(read(client, "/actions", **filters)["total"])
    if page == "duplicates":
        tab = {"candidates": "pairs", "groups": "groups"}[filters.pop("tab")]
        return int(read(client, f"/duplicates/{tab}", **filters)["total"])
    if page == "naming":
        latest = read(client, "/naming/previews/latest")
        preview = latest.get("preview", latest)["id"]
        return int(read(client, f"/naming/previews/{preview}/files", **filters)["total"])
    if page == "batch":
        batch = read(client, "/batches/readiness")["open_batch"]["id"]
        return int(read(client, f"/batches/{batch}/operations")["total"])
    assert page == "metadata", opens
    path = {
        "matches": "/metadata/review/files",
        "albums": "/metadata/albums",
        "covers": "/metadata/covers",
        "audio": "/audio/tracks",
        "artists": "/metadata/artists",
        "problems": "/metadata/problems",
    }[filters.pop("tab")]
    return int(read(client, path, **filters)["total"])


FIGURES: dict[str, set[str]] = {
    "scan": {"files"},
    "duplicates": {"not_compared", "keepers", "pairs", "suggested_keepers"},
    "musicbrainz": {
        "needs_another_look",
        "not_looked_up",
        "out_of_date",
        "matched",
        "ambiguous",
        "unmatched",
    },
    "acoustid": {"to_ask"},
    "tidy": {
        "album_needs_another_look",
        "album_clear",
        "album_review",
        "album_to_find",
        "album_out_of_date",
        "album_unresolved",
        "several_spellings",
        "new_spelling",
        "problem_placeholder",
        "problem_malformed",
        "problem_conflicting",
        "problem_credit",
        "problem_spelled",
    },
    "covers": {"needs_another_look", "to_find", "ready", "failed", "not_found", "copy_offers"},
    "tempo_key": {"not_measured", "failed", "unknown"},
    "naming": {"moves_to_plan", "clashes"},
    "approve": {
        "approved_conflicting",
        "ready_to_approve",
        "needs_choice",
        "to_check",
        "moves_ready",
        "held_up",
        "moves_held_up",
    },
    "batch": {"approved_ready", "moves_approved_ready"},
}


@pytest.mark.parametrize("stage", list(FIGURES))
def test_every_figure_counts_what_the_list_it_opens_totals(
    catalogue: Catalogue, stage: str
) -> None:
    with signed_in(catalogue) as client:
        every_figure(catalogue, client)

    with signed_in(catalogue) as client:
        figures = {f["key"]: f for f in journey(client)[stage]["figures"]}
        assert set(figures) == FIGURES[stage]

        shown = {key: figure["count"] for key, figure in figures.items()}
        totals = {
            key: listed(client, figure["opens"]) if figure["opens"] else None
            for key, figure in figures.items()
        }
        assert all(shown.values()), f"not exercised by this library: {shown}"
        assert shown == totals


def test_a_batch_figure_counts_the_changes_in_the_batch(catalogue: Catalogue) -> None:
    pair_of_copies(catalogue)
    catalogue.run()
    decide(catalogue, removals(catalogue)["a"], Verdict.APPROVED)
    scanned(catalogue)

    with signed_in(catalogue) as client:
        draft = assemble(client)
        for key in ("draft_batch", "confirmed_batch"):
            figure = {f["key"]: f for f in journey(client)["batch"]["figures"]}[key]
            assert figure["count"] == listed(client, figure["opens"]) > 0, key
            assert figure["unit"] == "change"
            if key == "draft_batch":
                assert confirm(client, draft).status_code == 200


@pytest.mark.parametrize(
    ("filters", "acceptable"), [({}, 2), ({"state": "matched"}, 2), ({"sound": "to_ask"}, 0)]
)
def test_bulk_acceptance_takes_no_more_than_the_filtered_list_shows(
    catalogue: Catalogue, filters: dict[str, str], acceptable: int
) -> None:
    lookups_albums_and_covers(catalogue)

    with signed_in(catalogue) as client:
        shown = read(client, "/metadata/review/files", **filters)
        preview = client.post(f"{API}/metadata/accept-previews", json={"kind": "match", **filters})

    assert preview.status_code == 201, preview.text
    assert shown["total"]
    assert preview.json()["matched"] == shown["acceptable"] == acceptable


# -- waiting, working and the next step, from the database ------------------


def test_each_stage_is_reported_from_what_is_stored(catalogue: Catalogue) -> None:
    catalogue.file("only.mp3", artist="A", title="T")

    with signed_in(catalogue) as client:
        before = journey(client)
        assert before["scan"]["state"] == "left"
        assert before["musicbrainz"]["waiting_for"] == {
            "stage": "scan",
            "what": "the first scan",
            "owner_can_act": False,
        }
        assert read(client, "/workspace")["next_step"]["stage"] == "scan"

        scanned(catalogue)
        analysed(catalogue)
        after = journey(client)
        assert after["scan"]["state"] == after["duplicates"]["state"] == "done"
        assert after["musicbrainz"]["waiting_for"]["what"] == "you to turn on MusicBrainz"
        assert after["musicbrainz"]["opens"] == {"page": "metadata", "filters": {"tab": "matches"}}
        assert after["acoustid"]["waiting_for"]["what"] == (
            "the settings TRACKLEDGER_ACOUSTID_APP_KEY and TRACKLEDGER_ACOUSTID_USER_KEY"
        )
        step = read(client, "/workspace")["next_step"]
        assert (step["key"], step["stage"]) == ("turn_on", "musicbrainz")
        assert step["opens"] == {"page": "settings", "filters": {}}


@pytest.mark.parametrize(
    ("kind", "payload", "stage"),
    [
        ("metadata_lookup", {}, "musicbrainz"),
        ("metadata_lookup", {"question": "recording"}, "musicbrainz"),
        ("metadata_lookup", {"question": "album"}, "tidy"),
        ("metadata_lookup", {"question": "cover"}, "covers"),
        ("metadata_lookup", {"question": "manual"}, None),
        ("audio_measurement", {"what": "missing"}, "tempo_key"),
        ("audio_measurement", {"what": "all"}, "tempo_key"),
        ("audio_measurement", {"what": "quality"}, None),
        ("move_planning", {}, "naming"),
        ("library_scan", {}, "scan"),
        ("duplicate_analysis", {}, "duplicates"),
        ("policy_simulation", {}, "approve"),
    ],
)
def test_a_job_puts_the_stage_it_works_on_to_working(
    catalogue: Catalogue, kind: str, payload: dict[str, str], stage: str | None
) -> None:
    catalogue.file("only.mp3")
    scanned(catalogue)
    with catalogue.factory.begin() as session:
        session.add(
            Job(
                kind=kind,
                pool="analysis",
                payload={"library_id": str(catalogue.library_id)} | payload,
            )
        )

    with signed_in(catalogue) as client:
        working = [key for key, s in journey(client).items() if s["state"] == "working"]

    assert working == ([] if stage is None else [stage])


@pytest.mark.parametrize(
    ("question", "on", "keys", "state"),
    [
        ("recording", True, True, "working"),
        ("recording", False, True, "waiting"),
        ("recording", True, False, "waiting"),
        ("album", True, True, "left"),
    ],
)
def test_a_recording_lookup_is_also_asking_by_sound_when_acoustid_can_be_used(
    catalogue: Catalogue, question: str, on: bool, keys: bool, state: str
) -> None:
    looked_up(catalogue, "unmatched.mp3", "unmatched")
    scanned(catalogue)
    analysed(catalogue)
    without_keys = catalogue.settings
    key = SecretStr("test-key")
    with_keys = without_keys.model_copy(update={"acoustid_app_key": key, "acoustid_user_key": key})
    catalogue.settings = with_keys
    with signed_in(catalogue) as client:
        turn(client, "musicbrainz")
        if on:
            turn(client, "acoustid")
    with catalogue.factory.begin() as session:
        payload = {"library_id": str(catalogue.library_id), "question": question}
        session.add(Job(kind="metadata_lookup", pool="metadata", payload=payload))

    catalogue.settings = with_keys if keys else without_keys
    with signed_in(catalogue) as client:
        assert journey(client)["acoustid"]["state"] == state


# -- skipping ---------------------------------------------------------------


def stored(catalogue: Catalogue) -> dict[str, Any]:
    """Everything a skip must leave alone."""
    with catalogue.engine.connect() as connection:
        tables = connection.scalars(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                "AND tablename NOT IN ('workspace_skip', 'session') ORDER BY 1"
            )
        ).all()
        return {
            name: connection.scalar(
                text(f"SELECT md5(string_agg(t::text, ',' ORDER BY t::text)) FROM \"{name}\" t")  # noqa: S608
            )
            for name in tables
        }


def test_a_skip_is_kept_taken_back_and_changes_nothing_else(catalogue: Catalogue) -> None:
    mixed_library(catalogue)
    with signed_in(catalogue) as client:
        turn(client, MusicBrainz.key)
        before = stored(catalogue)
        for stage in SKIPPABLE:
            answered = skip(client, stage)
            assert answered.status_code == 200, answered.text
            assert (answered.json()["stage"], answered.json()["skipped"]) == (stage, True)
            # Asking again is the same answer, the time included.
            assert skip(client, stage).json() == answered.json()
        assert stored(catalogue) == before

    # Another sign-in to a new application, as after a restart or from another browser.
    with signed_in(catalogue) as client:
        found = journey(client)
        for stage in SKIPPABLE:
            assert (found[stage]["state"], found[stage]["figures"]) == ("skipped", []), stage

        for stage in SKIPPABLE:
            assert skip(client, stage, False).json()["skipped"] is False
        assert stored(catalogue) == before
    with signed_in(catalogue) as client:
        assert "skipped" not in {s["state"] for s in journey(client).values()}


@pytest.mark.parametrize(
    ("stage", "status", "code"),
    [
        ("nonsense", 404, None),
        *[
            (stage, 409, "cannot_skip")
            for stage in ("scan", "duplicates", "tidy", "naming", "approve", "batch")
        ],
    ],
)
def test_only_the_four_stages_can_be_skipped(
    catalogue: Catalogue, stage: str, status: int, code: str | None
) -> None:
    with signed_in(catalogue) as client:
        answered = skip(client, stage)

    assert answered.status_code == status, answered.text
    if code:
        assert answered.json()["code"] == code
    with catalogue.factory() as session:
        assert session.scalars(select(WorkspaceSkip)).all() == []


def test_no_request_is_refused_because_a_stage_is_skipped_or_waiting(
    catalogue: Catalogue,
) -> None:
    pair_of_copies(catalogue)
    untimed = catalogue.file("untimed.mp3", artist="A", title="Untimed")[0]

    with signed_in(catalogue) as client:

        def accepted_request(path: str, body: dict[str, Any] | None = None) -> None:
            response = client.post(f"{API}{path}", json=body)
            assert response.status_code in (201, 202), f"{path}: {response.text}"
            if "job_id" in response.json():
                client.post(f"{API}/jobs/{response.json()['job_id']}/cancel")

        # Never scanned: every later stage is waiting.
        assert {s["state"] for k, s in journey(client).items() if k != "scan"} == {"waiting"}
        accepted_request("/analysis/runs", {})
        accepted_request("/simulations")
        accepted_request("/naming/previews", {"template": default_template()})

        scanned(catalogue)
        for stage in SKIPPABLE:
            assert skip(client, stage).status_code == 200
        turn(client, MusicBrainz.key)
        accepted_request("/metadata/lookups", {"scope": "state", "state": "not_looked_up"})
        chosen(catalogue, untimed, str(uuid.uuid4()))
        turn(client, "coverartarchive")
        accepted_request(
            "/metadata/lookups", {"question": "cover", "scope": "state", "state": "to_find"}
        )
        accepted_request("/audio/measurements", {"what": "missing"})


def test_the_api_role_can_skip_and_the_worker_cannot(catalogue: Catalogue) -> None:
    secret = SecretStr("test-api-password")
    ensure_roles(
        catalogue.engine,
        catalogue.settings.model_copy(
            update={"db_api_password": secret, "db_worker_password": secret}
        ),
    )
    insert = text(
        "INSERT INTO workspace_skip (library_id, stage, skipped) VALUES (:library, :stage, true)"
    )
    for role, stage in (("trackledger_api", "covers"), ("trackledger_worker", "acoustid")):
        engine = create_engine(
            catalogue.engine.url.set(username=role, password=secret.get_secret_value())
        )
        try:
            values = {"library": catalogue.library_id, "stage": stage}
            if role == "trackledger_api":
                with engine.begin() as connection:
                    connection.execute(insert, values)
                    connection.execute(text("UPDATE workspace_skip SET skipped = false"))
            else:
                with engine.connect() as connection:
                    assert connection.execute(text("SELECT count(*) FROM workspace_skip")).scalar()
                with pytest.raises(ProgrammingError), engine.begin() as connection:
                    connection.execute(insert, values)
        finally:
            engine.dispose()
