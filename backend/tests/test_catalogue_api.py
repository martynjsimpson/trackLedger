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

from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from trackledger.api.app import API_PREFIX, create_app
from trackledger.config import load_settings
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
) -> File:
    """A catalogued audio file with a current revision and tags."""
    record = File(
        library_id=library.id,
        relative_path=path,
        normalised_path=path.casefold(),
        state=FileState.PRESENT.value,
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
        observer_version="test",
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
    made it match every ``IS NULL`` issue predicate before 0.2.4.
    """
    record = File(
        library_id=library.id,
        relative_path=path,
        normalised_path=path.casefold(),
        state=FileState.UNSUPPORTED.value,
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
