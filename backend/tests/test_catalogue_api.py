"""Catalogue API behaviour that a real library exposed.

Every test here exists because of something the owner's own 50,140-file scan
showed, or because the requirement it covers was specified and never built.

**Issue counts must mean something.** The first full scan reported 14,198 files
"missing album", of which 6,676 were ``.bmp``, ``.m3u``, ``.cpr`` and ``.bak``
files that cannot have one. A count that includes files the question does not
apply to is not a smaller problem than a wrong count; it is a wrong count. The
tests below pin the predicates to audio.

**Browse, distribution and cancellation were specified for 0.2 and missing.**
CAT-06, CAT-09 and PRD §8.2 respectively. They are tested here against a real
PostgreSQL, because the grouping and the extension expression are SQL that
cannot be verified by reading it.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from trackledger.analysis import reservations
from trackledger.api.app import API_PREFIX, create_app
from trackledger.catalogue.formats import AudioCodec, Container, classify_suffix
from trackledger.config import load_settings
from trackledger.jobs import queue
from trackledger.persistence.analysis import OperationKind
from trackledger.persistence.catalogue import (
    File,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)
from trackledger.persistence.models import Job, JobState

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

    from trackledger.config import Settings

OWNER = "test-owner"
PASSWORD = "a-sufficiently-long-test-password"


def _settings(url: str) -> Settings:
    return load_settings(
        _env_file=None,
        DATABASE_URL=url,
        TRACKLEDGER_OWNER_USERNAME=OWNER,
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )


def _audio(
    session: Session,
    library: Library,
    run: ScanRun,
    path: str,
    *,
    artist: str | None = None,
    album: str | None = None,
    title: str | None = None,
    bitrate: int | None = 320_000,
    container: Container = Container.MP3,
    codec: AudioCodec = AudioCodec.MP3,
    bit_depth: int | None = None,
    reader_version: str = "test",
) -> File:
    """A catalogued audio file with a current revision and tags.

    Defaults to MP3 because that is what the owner's library mostly is, and
    because the issue predicates that matter most are the MP3 ones.
    """
    record = File(
        library_id=library.id,
        relative_path=path,
        normalised_path=path.casefold(),
        state=FileState.PRESENT.value,
        kind=classify_suffix(path[path.rfind(".") :]).value,
        last_seen_run_id=run.id,
    )
    session.add(record)
    session.flush()

    revision = FileRevision(
        file_id=record.id,
        scan_run_id=run.id,
        size_bytes=5_000_000,
        mtime_ns=0,
        sha256=uuid4().hex * 2,
        parse_status=ParseStatus.OK.value,
        bitrate_bps=bitrate,
        container=container.value,
        audio_codec=codec.value,
        lossless=codec.is_lossless,
        bit_depth=bit_depth,
        observer_version=reader_version,
    )
    session.add(revision)
    session.flush()

    session.add(
        FileTags(
            revision_id=revision.id,
            artist=artist,
            title=title,
            album=album,
            artist_normalised=artist.casefold() if artist else None,
            title_normalised=title.casefold() if title else None,
            album_normalised=album.casefold() if album else None,
            has_tags=any((artist, title, album)),
        )
    )
    record.current_revision_id = revision.id
    session.flush()
    return record


def _unsupported(session: Session, library: Library, run: ScanRun, path: str) -> File:
    """A file the traversal inventoried but did not analyse.

    No revision and no tags, exactly as the scanner records it — which is what
    made it match every ``IS NULL`` issue predicate before 0.2.4. ``kind`` comes
    from the extension, as the scanner derives it, so a WAV master and a cover
    image are distinguishable (0.2.5).
    """
    record = File(
        library_id=library.id,
        relative_path=path,
        normalised_path=path.casefold(),
        state=FileState.UNSUPPORTED.value,
        kind=classify_suffix(path[path.rfind(".") :]).value,
        last_seen_run_id=run.id,
    )
    session.add(record)
    session.flush()
    return record


@pytest.fixture
def catalogue(db_session: Session) -> Session:
    """A small library with the shape the owner's real one has."""
    library = Library(
        name="Test library",
        root_path="/music",
        quarantine_path="_quarantine",
        previous_quarantine_paths=[],
        exclusions=[],
    )
    db_session.add(library)
    db_session.flush()

    run = ScanRun(
        library_id=library.id,
        mode=ScanMode.FULL.value,
        status=ScanStatus.COMPLETED.value,
        coverage_complete=True,
        files_seen=6,
    )
    db_session.add(run)
    db_session.flush()

    # Three complete tracks by two artists, one of them a two-track album.
    _audio(
        db_session,
        library,
        run,
        "Orbital/In Sides/Spare Parts.mp3",
        artist="Orbital",
        album="In Sides",
        title="Spare Parts",
    )
    _audio(
        db_session,
        library,
        run,
        "Orbital/In Sides/The Girl With.mp3",
        artist="Orbital",
        album="In Sides",
        title="The Girl With",
    )
    _audio(
        db_session,
        library,
        run,
        "Leftfield/Leftism/Original.mp3",
        artist="Leftfield",
        album="Leftism",
        title="Original",
    )
    # One audio file with nothing: a genuine issue.
    _audio(db_session, library, run, "Unsorted/track01.mp3", bitrate=None)
    # Two files that are not audio at all. These are the ones that were being
    # counted as "missing artist" on the owner's library.
    _unsupported(db_session, library, run, "Orbital/In Sides/cover.jpg")
    _unsupported(db_session, library, run, "Playlists/set.m3u")

    db_session.commit()
    return db_session


@pytest.fixture
def client(migrated_engine: Engine, test_database_url: str, catalogue: Session) -> Iterator[Any]:
    """An authenticated client against the seeded catalogue."""
    app = create_app(_settings(test_database_url), engine=migrated_engine)
    with TestClient(app) as test_client:
        response = test_client.post(
            f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
        )
        assert response.status_code == 200
        yield test_client


def _metrics(client: Any) -> dict[str, dict[str, Any]]:
    response = client.get(f"{API_PREFIX}/catalogue/overview")
    assert response.status_code == 200
    return {metric["key"]: metric for metric in response.json()["metrics"]}


class TestIssueCountsExcludeUnsupportedFiles:
    """The defect the owner found: a .bmp reported as missing its artist."""

    def test_missing_artist_counts_only_audio(self, client: Any) -> None:
        # One audio file has no artist. Two unsupported files also have no
        # artist column at all — and must not be counted.
        assert _metrics(client)["missing_artist"]["count"] == 1

    def test_missing_album_counts_only_audio(self, client: Any) -> None:
        assert _metrics(client)["missing_album"]["count"] == 1

    def test_no_bitrate_counts_only_audio(self, client: Any) -> None:
        """The predicate is ``bitrate IS NULL``, which every unsupported file
        matched: they have no revision, so the outer join yields NULL."""
        assert _metrics(client)["no_bitrate"]["count"] == 1

    def test_the_composition_reconciles(self, client: Any) -> None:
        """Audio plus unsupported equals the catalogue total.

        Stated on the Overview so the issue counts have a visible denominator.
        """
        metrics = _metrics(client)
        assert metrics["audio_files"]["count"] == 4
        assert metrics["unsupported"]["count"] == 2
        assert metrics["total_files"]["count"] == 6

    def test_the_count_and_its_filter_agree(self, client: Any) -> None:
        """Every Overview count must open a view showing the same number."""
        for key in ("missing_artist", "missing_album", "no_bitrate", "unsupported"):
            expected = _metrics(client)[key]["count"]
            listed = client.get(f"{API_PREFIX}/catalogue/files", params={"issue": key})
            assert listed.status_code == 200
            assert listed.json()["total"] == expected, key

    def test_unsupported_files_are_reachable(self, client: Any) -> None:
        """They are still inventoried (CAT-02) — just somewhere of their own."""
        listed = client.get(f"{API_PREFIX}/catalogue/files", params={"issue": "unsupported"})
        paths = {row["path"] for row in listed.json()["files"]}
        assert paths == {"Orbital/In Sides/cover.jpg", "Playlists/set.m3u"}


class TestBrowse:
    """CAT-09: artist and album browsing with counts and drill-down."""

    def test_groups_artists_with_counts(self, client: Any) -> None:
        response = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "artist"})
        assert response.status_code == 200
        groups = {row["label"]: row["files"] for row in response.json()["groups"]}
        assert groups["Orbital"] == 2
        assert groups["Leftfield"] == 1

    def test_untagged_files_are_grouped_not_dropped(self, client: Any) -> None:
        """Omitting them would hide the files that most need attention."""
        response = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "artist"})
        assert any(row["value"] is None and row["files"] == 1 for row in response.json()["groups"])

    def test_unsupported_files_are_not_browsable(self, client: Any) -> None:
        """They have no artist, so they would all land under the null group."""
        response = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "artist"})
        assert sum(row["files"] for row in response.json()["groups"]) == 4

    def test_drill_down_matches_the_count(self, client: Any) -> None:
        """The number on the row is the number the row opens."""
        groups = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "album"}).json()[
            "groups"
        ]
        for group in groups:
            if group["value"] is None:
                continue
            listed = client.get(f"{API_PREFIX}/catalogue/files", params={"album": group["value"]})
            assert listed.json()["total"] == group["files"], group["label"]

    def test_selection_can_freeze_a_browse_drill_down(self, client: Any) -> None:
        response = client.post(f"{API_PREFIX}/catalogue/selection", json={"artist": "orbital"})
        assert response.status_code == 200
        assert response.json()["count"] == 2

    def test_an_unknown_grouping_is_refused(self, client: Any) -> None:
        response = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "comment"})
        assert response.status_code == 422


class TestUserSuppliedNamesAreAllowlisted:
    """Sort, state, issue and format name SQL columns or predicates; none may be free text."""

    @pytest.mark.parametrize(
        "params",
        [
            {"sort": "evil"},
            {"sort": "path; DROP TABLE file"},
            {"sort": "PATH"},
            {"state": "evil"},
            {"issue": "evil"},
            {"format": "evil"},
        ],
    )
    def test_an_unlisted_name_is_refused_not_interpreted(
        self, client: Any, params: dict[str, str]
    ) -> None:
        for path in ("files", "selection"):
            if path == "files":
                response = client.get(f"{API_PREFIX}/catalogue/files", params=params)
            else:
                body = {k: v for k, v in params.items() if k != "sort"}
                if not body:
                    continue
                response = client.post(f"{API_PREFIX}/catalogue/selection", json=body)
            assert response.status_code == 422, (path, params, response.text)

    def test_the_file_table_survives_the_attempt(self, client: Any) -> None:
        client.get(f"{API_PREFIX}/catalogue/files", params={"sort": "path; DROP TABLE file"})
        assert client.get(f"{API_PREFIX}/catalogue/files").json()["total"] == 6

    def test_every_listed_sort_is_accepted_in_both_directions(self, client: Any) -> None:
        from trackledger.api.catalogue_routes import SORTABLE

        for sort in SORTABLE:
            for direction in ("asc", "desc"):
                response = client.get(
                    f"{API_PREFIX}/catalogue/files", params={"sort": sort, "direction": direction}
                )
                assert response.status_code == 200, (sort, direction, response.text)

    def test_a_direction_other_than_asc_or_desc_is_refused(self, client: Any) -> None:
        response = client.get(f"{API_PREFIX}/catalogue/files", params={"direction": "sideways"})
        assert response.status_code == 422


class TestPagingBeyondOnePage:
    """The fixture library fits on one page; a real one has thousands of artists."""

    @pytest.fixture
    def many_artists(self, catalogue: Session) -> Session:
        from sqlalchemy import select

        library = catalogue.execute(select(Library)).scalars().one()
        run = catalogue.execute(select(ScanRun)).scalars().one()
        for number in range(1, 8):
            _audio(
                catalogue,
                library,
                run,
                f"Artist {number}/Album/track.mp3",
                artist=f"Artist {number}",
                album="Album",
                title=f"Track {number}",
            )
        catalogue.commit()
        return catalogue

    def test_walking_every_browse_page_shows_each_group_exactly_once(
        self, client: Any, many_artists: Session
    ) -> None:
        del many_artists
        seen: list[Any] = []
        page = 1
        while True:
            body = client.get(
                f"{API_PREFIX}/catalogue/browse",
                params={"by": "artist", "page": page, "page_size": 3},
            ).json()
            assert len(body["groups"]) <= 3
            seen.extend(group["value"] for group in body["groups"])
            if page >= body["pages"]:
                break
            page += 1

        # 2 original named artists, 7 added, and the untagged file's null group.
        assert body["total"] == 10
        assert body["pages"] == 4
        assert len(seen) == 10
        assert len(set(seen)) == 10

    def test_a_page_past_the_end_is_empty_not_an_error(
        self, client: Any, many_artists: Session
    ) -> None:
        del many_artists
        response = client.get(
            f"{API_PREFIX}/catalogue/browse", params={"by": "artist", "page": 9, "page_size": 3}
        )
        assert response.status_code == 200
        assert response.json()["groups"] == []
        assert response.json()["total"] == 10

    def test_walking_every_file_page_shows_each_file_exactly_once(
        self, client: Any, many_artists: Session
    ) -> None:
        del many_artists
        paths: list[str] = []
        page = 1
        while True:
            body = client.get(
                f"{API_PREFIX}/catalogue/files", params={"page": page, "page_size": 4}
            ).json()
            paths.extend(row["path"] for row in body["files"])
            if page >= body["pages"]:
                break
            page += 1
        assert len(paths) == body["total"] == len(set(paths))

    def test_a_frozen_selection_holds_the_ids_a_listing_shows(
        self, client: Any, many_artists: Session
    ) -> None:
        """What the owner is told will be acted on is what the listing displayed."""
        del many_artists
        for params in ({"artist": "orbital"}, {"album": "album"}, {"search": "artist"}, {}):
            selection = client.post(f"{API_PREFIX}/catalogue/selection", json=params).json()
            listed: set[str] = set()
            page = 1
            while True:
                body = client.get(
                    f"{API_PREFIX}/catalogue/files", params={**params, "page": page, "page_size": 4}
                ).json()
                listed.update(row["id"] for row in body["files"])
                if page >= body["pages"]:
                    break
                page += 1
            assert set(selection["file_ids"]) == listed, params
            assert selection["count"] == len(listed), params


class TestDistribution:
    """CAT-06: format and bitrate distribution."""

    def test_formats_count_every_inventoried_file(self, client: Any) -> None:
        response = client.get(f"{API_PREFIX}/catalogue/distribution")
        assert response.status_code == 200
        formats = {row["extension"]: row for row in response.json()["formats"]}
        assert formats["mp3"]["files"] == 4
        assert formats["jpg"]["files"] == 1
        assert formats["m3u"]["files"] == 1

    def test_unanalysed_formats_are_marked(self, client: Any) -> None:
        """So the page can grey them out rather than implying they were read."""
        formats = {
            row["extension"]: row
            for row in client.get(f"{API_PREFIX}/catalogue/distribution").json()["formats"]
        }
        assert formats["mp3"]["analysed"] is True
        assert formats["jpg"]["analysed"] is False

    def test_bitrate_bands_cover_the_audio(self, client: Any) -> None:
        bands = {
            row["label"]: row["files"]
            for row in client.get(f"{API_PREFIX}/catalogue/distribution").json()["bitrate"]
        }
        assert bands["320 kbps and above"] == 3
        assert bands["Not recorded"] == 1
        assert sum(bands.values()) == 4


def _live_scans(client: Any) -> list[dict[str, Any]]:
    return [
        job
        for job in client.get(f"{API_PREFIX}/jobs").json()["jobs"]
        if job["state"] in {"queued", "running"} and job["kind"] == "library_scan"
    ]


class TestJobControl:
    """PRD §8.2 requires cancellation in this release. Nothing exposed it."""

    def _enqueue(self, client: Any) -> str:
        response = client.post(f"{API_PREFIX}/catalogue/scans", json={"mode": "full"})
        assert response.status_code == 202
        return str(response.json()["job_id"])

    def test_a_queued_scan_can_be_cancelled(self, client: Any) -> None:
        job_id = self._enqueue(client)
        response = client.post(f"{API_PREFIX}/jobs/{job_id}/cancel")
        assert response.status_code == 200
        assert response.json()["state"] == "cancelled"

    def test_a_cancelled_job_can_be_retried(self, client: Any) -> None:
        """Retry enqueues a new job; the failed attempt stays in the history."""
        job_id = self._enqueue(client)
        client.post(f"{API_PREFIX}/jobs/{job_id}/cancel")

        response = client.post(f"{API_PREFIX}/jobs/{job_id}/retry")
        assert response.status_code == 200
        assert response.json()["retry_of"] == job_id
        assert response.json()["job_id"] != job_id

        states = {
            job["job_id"]: job["state"] for job in client.get(f"{API_PREFIX}/jobs").json()["jobs"]
        }
        assert states[job_id] == "cancelled"

    def test_retrying_a_cancelled_scan_twice_never_leaves_two_scans_live(self, client: Any) -> None:
        """A double click on Retry must not start the same scan twice."""
        job_id = self._enqueue(client)
        client.post(f"{API_PREFIX}/jobs/{job_id}/cancel")

        first = client.post(f"{API_PREFIX}/jobs/{job_id}/retry")
        second = client.post(f"{API_PREFIX}/jobs/{job_id}/retry")

        assert (first.status_code, second.status_code) == (200, 409)
        assert len(_live_scans(client)) == 1

    def test_two_racing_retries_queue_only_one_scan(
        self, client: Any, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        job_id = self._enqueue(client)
        client.post(f"{API_PREFIX}/jobs/{job_id}/cancel")
        enqueue = queue.enqueue
        barrier = threading.Barrier(2)

        def slow_enqueue(*args: Any, **kwargs: Any) -> Any:
            # Holds the gap between the check and the insert open, so both
            # requests are inside it unless something makes one wait.
            time.sleep(0.1)
            return enqueue(*args, **kwargs)

        def retry(_: int) -> int:
            barrier.wait(timeout=10)
            return int(client.post(f"{API_PREFIX}/jobs/{job_id}/retry").status_code)

        monkeypatch.setattr(queue, "enqueue", slow_enqueue)
        with ThreadPoolExecutor(max_workers=2) as pool:
            statuses = sorted(pool.map(retry, range(2)))

        assert statuses == [200, 409]
        assert len(_live_scans(client)) == 1

    @pytest.mark.parametrize(
        ("state", "lease_seconds", "expected"),
        [
            (JobState.QUEUED, None, 409),
            (JobState.RUNNING, 300, 409),
            # A killed worker leaves these behind; they must not block for ever.
            (JobState.RUNNING, -60, 202),
            (JobState.CANCEL_REQUESTED, -60, 202),
        ],
    )
    def test_a_second_scan_is_refused_only_while_the_first_is_live(
        self,
        client: Any,
        db_session: Session,
        state: JobState,
        lease_seconds: int | None,
        expected: int,
    ) -> None:
        job_id = self._enqueue(client)
        lease = None if lease_seconds is None else func.now() + timedelta(seconds=lease_seconds)
        db_session.execute(
            update(Job)
            .where(Job.id == UUID(job_id))
            .values(
                state=state.value,
                lease_token=None if lease is None else uuid4(),
                lease_expires_at=lease,
            )
        )
        db_session.commit()

        response = client.post(f"{API_PREFIX}/catalogue/scans", json={"mode": "full"})

        assert response.status_code == expected, response.text
        if expected == 409:
            assert response.json()["message"].startswith("A scan is already queued or running.")

    @pytest.mark.parametrize(("lease_seconds", "expected"), [(300, 409), (-60, 202)])
    def test_a_reservation_blocks_a_scan_until_it_expires(
        self, client: Any, db_session: Session, lease_seconds: int, expected: int
    ) -> None:
        library_id = db_session.execute(select(Library.id)).scalar_one()
        reservations.acquire(
            db_session, library_id, OperationKind.ANALYSIS, lease_seconds=lease_seconds
        )
        db_session.commit()

        response = client.post(f"{API_PREFIX}/catalogue/scans", json={"mode": "full"})

        assert response.status_code == expected, response.text
        if expected == 409:
            assert response.json()["message"].startswith("An analysis is already running")
            assert client.get(f"{API_PREFIX}/jobs").json()["jobs"] == []

    def test_a_queued_job_cannot_be_retried(self, client: Any) -> None:
        """Retrying something that has not finished would duplicate the work."""
        job_id = self._enqueue(client)
        assert client.post(f"{API_PREFIX}/jobs/{job_id}/retry").status_code == 409

    def test_cancelling_an_unknown_job_is_a_404(self, client: Any) -> None:
        assert client.post(f"{API_PREFIX}/jobs/{uuid4()}/cancel").status_code == 404

    def test_the_listing_reports_started_at(self, client: Any) -> None:
        """JOB-01 requires elapsed time, which the client derives from this."""
        self._enqueue(client)
        job = client.get(f"{API_PREFIX}/jobs").json()["jobs"][0]
        assert "started_at" in job


# ---------------------------------------------------------------------------
# Release 0.2.5: format-aware metrics, filters and distributions
# ---------------------------------------------------------------------------


@pytest.fixture
def mixed_catalogue(db_session: Session) -> Session:
    """A library of all three formats, plus what cannot be analysed.

    Kept separate from the ``catalogue`` fixture so the 0.2.4 counts those tests
    pin stay exactly as they were. The shape mirrors the owner's real library:
    mostly MP3, a little FLAC and M4A, some unsupported audio and a pile of
    files that are not audio at all.
    """
    library = Library(
        name="Mixed library",
        root_path="/music",
        quarantine_path="_quarantine",
        previous_quarantine_paths=[],
        exclusions=[],
    )
    db_session.add(library)
    db_session.flush()

    run = ScanRun(
        library_id=library.id,
        mode=ScanMode.FULL.value,
        status=ScanStatus.COMPLETED.value,
        coverage_complete=True,
        files_seen=9,
    )
    db_session.add(run)
    db_session.flush()

    # MP3: one good, one below the 192 kbps threshold.
    _audio(db_session, library, run, "MP3/good.mp3", artist="A", title="T", album="Al")
    _audio(
        db_session, library, run, "MP3/poor.mp3", artist="A", title="T2", album="Al", bitrate=96_000
    )
    # FLAC: lossless, and with a bitrate far below 192 kbps that must never be
    # read as a quality problem.
    _audio(
        db_session,
        library,
        run,
        "FLAC/lossless.flac",
        artist="B",
        title="T3",
        album="Lossless",
        bitrate=120_000,
        container=Container.FLAC,
        codec=AudioCodec.FLAC,
        bit_depth=16,
    )
    # M4A: the same container, opposite codecs.
    _audio(
        db_session,
        library,
        run,
        "M4A/lossy.m4a",
        artist="C",
        title="T4",
        album="MP4",
        bitrate=128_000,
        container=Container.MP4,
        codec=AudioCodec.AAC,
    )
    _audio(
        db_session,
        library,
        run,
        "M4A/lossless.m4a",
        artist="C",
        title="T5",
        album="MP4",
        # The ALAC trap: a container-declared PCM rate that would sail past
        # any "320 and above" test while meaning nothing.
        bitrate=1_411_200,
        container=Container.MP4,
        codec=AudioCodec.ALAC,
        bit_depth=16,
    )
    # Not analysed, in each of the four ways that can happen.
    _unsupported(db_session, library, run, "Masters/original.wav")
    _unsupported(db_session, library, run, "Masters/old.wma")
    _unsupported(db_session, library, run, "Art/cover.jpg")
    _unsupported(db_session, library, run, "Downloads/partial.utpart")
    # Supported, inventoried before this release could read it: the state the
    # owner's 1,702 FLAC and M4A files are in between upgrading and rescanning.
    _unsupported(db_session, library, run, "Pending/waiting.flac")

    db_session.commit()
    return db_session


@pytest.fixture
def mixed_client(
    migrated_engine: Engine, test_database_url: str, mixed_catalogue: Session
) -> Iterator[Any]:
    app = create_app(_settings(test_database_url), engine=migrated_engine)
    with TestClient(app) as test_client:
        response = test_client.post(
            f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
        )
        assert response.status_code == 200
        yield test_client


def _overview_metrics(client: Any) -> dict[str, Any]:
    return {m["key"]: m for m in client.get(f"{API_PREFIX}/catalogue/overview").json()["metrics"]}


class TestInterruptedScan:
    def test_a_scan_that_recorded_no_counts_does_not_unmeasure_the_library(
        self, client: Any, catalogue: Session
    ) -> None:
        library_id = catalogue.scalars(select(Library.id)).one()
        catalogue.add(
            ScanRun(
                library_id=library_id,
                mode="incremental",
                status="failed",
                error="Interrupted: the worker stopped before this finished.",
            )
        )
        catalogue.commit()

        overview = client.get(f"{API_PREFIX}/catalogue/overview").json()
        metrics = {metric["key"]: metric for metric in overview["metrics"]}

        assert metrics["missing_artist"]["state"] == "ok"
        assert overview["last_scan"]["error"].startswith("Interrupted")


class TestCompositionReconciles:
    """ADR-0013's rule, extended to the breakdown 0.2.5 adds.

    A count that does not add up is worse than no count, and the breakdown is
    only useful if it is exhaustive.
    """

    def test_audio_plus_not_analysed_equals_the_total(self, mixed_client: Any) -> None:
        metrics = _overview_metrics(mixed_client)
        assert (
            metrics["audio_files"]["count"] + metrics["unsupported"]["count"]
            == metrics["total_files"]["count"]
        )

    def test_the_breakdown_partitions_the_not_analysed_bucket(self, mixed_client: Any) -> None:
        """Every file counted as not analysed lands in exactly one sub-figure."""
        metrics = _overview_metrics(mixed_client)
        parts = (
            metrics["unsupported_audio"]["count"]
            + metrics["ancillary"]["count"]
            + metrics["other_files"]["count"]
            + metrics["awaiting_analysis"]["count"]
        )
        assert parts == metrics["unsupported"]["count"]

    def test_unsupported_audio_is_distinguished_from_ancillary(self, mixed_client: Any) -> None:
        """ "You have two WAV/WMA masters" was a fact the catalogue held and
        could not report before 0.2.5."""
        metrics = _overview_metrics(mixed_client)
        assert metrics["unsupported_audio"]["count"] == 2
        assert metrics["ancillary"]["count"] == 1
        assert metrics["other_files"]["count"] == 1

    def test_files_awaiting_analysis_are_reported(self, mixed_client: Any) -> None:
        """So the owner can watch 1,702 reach zero instead of wondering."""
        metrics = _overview_metrics(mixed_client)
        assert metrics["awaiting_analysis"]["count"] == 1
        assert metrics["awaiting_analysis"]["filter"] == "awaiting_analysis"

    def test_every_composition_figure_opens_a_matching_view(self, mixed_client: Any) -> None:
        for key in (
            "unsupported",
            "unsupported_audio",
            "ancillary",
            "other_files",
            "awaiting_analysis",
        ):
            metric = _overview_metrics(mixed_client)[key]
            listed = mixed_client.get(
                f"{API_PREFIX}/catalogue/files", params={"issue": key}
            ).json()["total"]
            assert listed == metric["count"], key


class TestMp3ThresholdsStayWithMp3:
    """The single most important correctness property in this release.

    A lossless file has no business being measured against an MP3 bitrate
    threshold, and an ALAC file's declared bitrate is the decoded PCM rate — so
    a cross-codec threshold would be both meaningless and wrong.
    """

    def test_low_bitrate_counts_only_mp3(self, mixed_client: Any) -> None:
        assert _overview_metrics(mixed_client)["low_bitrate"]["count"] == 1

    def test_low_bitrate_returns_no_lossless_file(self, mixed_client: Any) -> None:
        """The FLAC in this fixture sits at 120 kbps, well under the threshold,
        and is not a quality problem."""
        rows = mixed_client.get(
            f"{API_PREFIX}/catalogue/files", params={"issue": "low_bitrate"}
        ).json()["files"]
        assert rows
        assert all(row["container"] == "mp3" for row in rows)
        assert all(row["lossless"] is False for row in rows)

    def test_the_label_says_mp3(self, mixed_client: Any) -> None:
        """A number that needs a footnote to be read correctly is a number
        people will read incorrectly (ADR-0013)."""
        assert "MP3" in _overview_metrics(mixed_client)["low_bitrate"]["label"]

    def test_bitrate_bands_are_scoped_and_say_so(self, mixed_client: Any) -> None:
        body = mixed_client.get(f"{API_PREFIX}/catalogue/distribution").json()
        assert body["bitrate_scope"] == "mp3"
        bands = {row["label"]: row["files"] for row in body["bitrate"]}
        # Two MP3s, and nothing else.
        assert sum(bands.values()) == 2

    def test_there_is_no_pooled_cross_codec_distribution(self, mixed_client: Any) -> None:
        body = mixed_client.get(f"{API_PREFIX}/catalogue/distribution").json()
        codecs = {row["codec"] for row in body["bitrate_by_codec"]}
        # Lossy codecs only, each on its own. No lossless, no overall figure.
        assert codecs == {"mp3", "aac"}


class TestCodecDistribution:
    """An extension is not a codec, which is the point of supporting M4A."""

    def test_aac_and_alac_are_counted_separately(self, mixed_client: Any) -> None:
        rows = mixed_client.get(f"{API_PREFIX}/catalogue/distribution").json()["codecs"]
        by_codec = {row["codec"]: row for row in rows}
        assert by_codec["aac"]["container"] == "mp4"
        assert by_codec["alac"]["container"] == "mp4"
        assert by_codec["aac"]["lossless"] is False
        assert by_codec["alac"]["lossless"] is True

    def test_lossless_codecs_report_bit_depth(self, mixed_client: Any) -> None:
        rows = mixed_client.get(f"{API_PREFIX}/catalogue/distribution").json()["codecs"]
        by_codec = {row["codec"]: row for row in rows}
        assert by_codec["flac"]["bit_depth_range"] == [16, 16]
        # A lossy codec has none, and none is recorded.
        assert by_codec["aac"]["bit_depth_range"] is None

    def test_a_supported_extension_awaiting_analysis_is_marked(self, mixed_client: Any) -> None:
        """ "Supported but not read yet" and "cannot be read" need different
        answers: one means run a scan, the other means nothing to be done."""
        rows = {
            row["extension"]: row
            for row in mixed_client.get(f"{API_PREFIX}/catalogue/distribution").json()["formats"]
        }
        assert rows["wav"]["supported"] is False
        assert rows["mp3"]["supported"] is True
        assert rows["flac"]["supported"] is True


class TestFormatFilters:
    """Allowlisted, exactly as sorting is."""

    def test_filter_by_container(self, mixed_client: Any) -> None:
        body = mixed_client.get(f"{API_PREFIX}/catalogue/files", params={"format": "mp4"}).json()
        assert body["total"] == 2
        assert all(row["container"] == "mp4" for row in body["files"])

    def test_filter_by_codec_separates_one_container(self, mixed_client: Any) -> None:
        body = mixed_client.get(f"{API_PREFIX}/catalogue/files", params={"codec": "alac"}).json()
        assert body["total"] == 1
        assert body["files"][0]["lossless"] is True

    def test_an_unknown_format_is_refused(self, mixed_client: Any) -> None:
        response = mixed_client.get(
            f"{API_PREFIX}/catalogue/files", params={"format": "flac; DROP TABLE file"}
        )
        assert response.status_code == 422

    def test_an_unknown_codec_is_refused(self, mixed_client: Any) -> None:
        response = mixed_client.get(f"{API_PREFIX}/catalogue/files", params={"codec": "vorbis"})
        assert response.status_code == 422

    def test_a_frozen_selection_honours_the_format_filter(self, mixed_client: Any) -> None:
        """CAT-09: the count shown must be the count acted on."""
        response = mixed_client.post(f"{API_PREFIX}/catalogue/selection", json={"codec": "alac"})
        assert response.status_code == 200
        assert response.json()["count"] == 1


class TestArtworkCoverageIsMeasured:
    """ART-01 coverage is something this release genuinely reads, for all three
    formats, so it is measured rather than deferred to 0.6."""

    def test_no_artwork_is_a_measured_metric(self, mixed_client: Any) -> None:
        metric = _overview_metrics(mixed_client)["no_artwork"]
        assert metric["state"] == "ok"
        assert metric["count"] == 5

    def test_it_counts_audio_only(self, mixed_client: Any) -> None:
        """A playlist has no embedded artwork, and saying so in a tile headed
        "No embedded artwork" turns a real figure into noise."""
        rows = mixed_client.get(
            f"{API_PREFIX}/catalogue/files", params={"issue": "no_artwork"}
        ).json()["files"]
        assert all(row["state"] != FileState.UNSUPPORTED.value for row in rows)

    def test_retrieving_artwork_is_still_a_later_release(self, mixed_client: Any) -> None:
        """The new metric must not be mistaken for the 0.6 enrichment stage."""
        assert "0.6" in (_overview_metrics(mixed_client)["no_artwork"]["detail"] or "")
        assert "missing_artwork" not in _overview_metrics(mixed_client)
