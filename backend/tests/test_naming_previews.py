"""The saved template and the stored preview, through the API (ADR-0049, ADR-0051).

How a path is worked out is in ``test_naming``; what the database roles may do
is in ``test_roles_integration``.
"""

# mypy: disable-error-code="no-untyped-call"

from __future__ import annotations

import hashlib
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from mutagen.id3 import ID3, TIT2, TPE1
from sqlalchemy import func, select, update
from sqlalchemy.orm import sessionmaker

from tests.planning_catalogue import pair_of_copies
from tests.test_planning_decisions import _reread, signed_in
from tests.test_projected_state import (
    ARTWORK,
    GENRE,
    QUARANTINE_COPY,
    decide,
    decision_rows,
    get,
    names,
    proposals,
    revoke,
    seed,
)
from trackledger.catalogue.scanner import Scanner
from trackledger.jobs.worker import Worker
from trackledger.persistence.analysis import AnalysisRun, ReviewDecision
from trackledger.persistence.catalogue import File, Library, ScanRun
from trackledger.persistence.models import Job
from trackledger.persistence.planning import (
    PathPreview,
    PathPreviewClash,
    PathPreviewItem,
    Policy,
    PolicyKind,
)
from trackledger.planning import previews
from trackledger.planning.policies import TemplateChangedError, save_template
from trackledger.planning.rules import default_template

if TYPE_CHECKING:
    from collections.abc import Iterator

    from fastapi.testclient import TestClient

    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

API = "/api/v1"
STATUSES = ("moves", "unchanged", "clash", "no_title", "reserved")
FIXTURES = Path(__file__).resolve().parents[2] / "fixtures" / "music"


def custom(folder: str, filename: str) -> dict[str, Any]:
    return default_template() | {
        "folder": {"preset": "custom", "pattern": folder},
        "filename": {"preset": "custom", "pattern": filename},
    }


def save(client: TestClient, template: dict[str, Any], version: int) -> Any:
    body = {"template": template, "expected_version": version}
    return client.put(f"{API}/naming/template", json=body)


def request_preview(client: TestClient, template: dict[str, Any] | None = None) -> Any:
    body = {"template": template or default_template()}
    return client.post(f"{API}/naming/previews", json=body)


def preview(client: TestClient, template: dict[str, Any] | None = None) -> dict[str, Any]:
    response = request_preview(client, template)
    assert response.status_code == 201, response.text
    return dict(response.json())


def paths(client: TestClient, made: dict[str, Any], **params: Any) -> dict[str, tuple[Any, str]]:
    body = get(client, f"/naming/previews/{made['id']}/files", **params)
    return {f["current_path"]: (f["projected_path"], f["status"]) for f in body["files"]}


def count(catalogue: Catalogue, model: type[Any]) -> int:
    with catalogue.factory() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


@pytest.fixture
def client(catalogue: Catalogue) -> Iterator[TestClient]:
    with signed_in(catalogue) as signed:
        yield signed


class TestTemplate:
    def test_before_anything_is_saved_the_editor_gets_a_full_starting_template(
        self, client: TestClient
    ) -> None:
        shown = get(client, "/naming/template")

        assert (shown["version"], shown["saved_at"]) == (1, None)
        assert shown["template"] == default_template()
        assert shown["reserved_places"] == ["_quarantine"]
        assert client.get(f"{API}/naming/previews/latest").json() is None

    def test_checking_reports_problems_or_samples_and_saves_nothing(
        self, catalogue: Catalogue, client: TestClient
    ) -> None:
        def check(template: dict[str, Any]) -> dict[str, Any]:
            response = client.post(f"{API}/naming/check", json={"template": template})
            assert response.status_code == 200, response.text
            return dict(response.json())

        good = check(default_template())
        bad = check(custom("", "{nope} {title}"))
        misshapen = check(default_template() | {"track_digits": 9})

        assert good["valid"]
        assert good["problems"] == []
        assert good["examples"][0]["projected_path"] == (
            "Artist/Artist - Title (feat. Guest) (Version).mp3"
        )
        assert {e["status"] for e in good["examples"]} == {"moves", "no_title"}
        assert (bad["valid"], bad["examples"], bad["problems"][0]["position"]) == (False, [], 0)
        assert [p["code"] for p in misshapen["problems"]] == ["invalid_value"]
        assert count(catalogue, Policy) == len(PolicyKind)

    @pytest.mark.parametrize(
        ("method", "url"), [("put", "/naming/template"), ("post", "/naming/previews")]
    )
    def test_a_template_into_quarantine_is_refused_where_it_is_configured(
        self, catalogue: Catalogue, client: TestClient, method: str, url: str
    ) -> None:
        pair_of_copies(catalogue)
        body: dict[str, Any] = {"template": custom("_Quarantine/{artist}", "{title}")}
        if method == "put":
            body["expected_version"] = 1

        refused = client.request(method, f"{API}{url}", json=body)

        assert (refused.status_code, refused.json()["code"]) == (422, "invalid_template")
        assert [p["code"] for p in refused.json()["problems"]] == ["reserved_place"]
        assert (count(catalogue, Policy), count(catalogue, PathPreview)) == (len(PolicyKind), 0)

    def test_saving_over_a_version_you_did_not_see_is_refused(self, client: TestClient) -> None:
        first = save(client, custom("", "{title}"), 1)
        second = save(client, custom("{artist}", "{title}"), 1)

        assert (first.json()["version"], first.json()["saved_at"] is not None) == (2, True)
        assert (second.status_code, second.json()["code"]) == (409, "template_changed")
        assert get(client, "/naming/template")["template"] == first.json()["template"]

    def test_two_saves_at_once_cannot_both_succeed(self, catalogue: Catalogue) -> None:
        outcome: list[str] = []

        def rival() -> None:
            try:
                with catalogue.factory.begin() as session:
                    save_template(session, catalogue.library_id, custom("", "{title}"), 1)
                outcome.append("saved")
            except TemplateChangedError:
                outcome.append("changed")

        thread = threading.Thread(target=rival, daemon=True)
        with catalogue.factory.begin() as session:
            save_template(session, catalogue.library_id, default_template(), 1)
            # The rival still reads version 1, and waits on the unique version.
            thread.start()
            thread.join(timeout=1)
            waited = thread.is_alive()
        thread.join(timeout=30)

        assert waited
        assert outcome == ["changed"]

    def test_saving_leaves_every_approval_and_proposal_as_it_was(
        self, catalogue: Catalogue
    ) -> None:
        seed(catalogue)
        catalogue.run()

        with signed_in(catalogue) as client:
            for row in (GENRE, ARTWORK, QUARANTINE_COPY):
                decide(client, proposals(client)[row])

            def standing() -> tuple[Any, ...]:
                summary = get(client, "/actions/summary")
                rows = get(client, "/actions")["actions"]
                return (
                    decision_rows(catalogue),
                    catalogue.published(),
                    {r["id"]: (r["decision"], r["blocked"], r["needs_revalidation"]) for r in rows},
                    summary["inputs_changed"],
                    get(client, "/workspace")["next_step"],
                )

            before = standing()
            assert before[3] == []
            assert save(client, custom("{genre}", "{title}"), 1).status_code == 200
            after = standing()
            catalogue.run()
            simulated = standing()

        assert after == before
        assert simulated[:3] == before[:3]


class TestPreview:
    def test_counts_add_up_and_each_filter_finds_what_it_counted(
        self, catalogue: Catalogue, client: TestClient
    ) -> None:
        catalogue.file("A/A - Kept.mp3", artist="A", title="Kept")
        catalogue.file("in/move.mp3", artist="A", title="Moved")
        catalogue.file("in/bare.mp3", artist="A")
        catalogue.file("in/hidden.mp3", artist="_quarantine", title="T")
        catalogue.file("in/one.mp3", artist="B", title="Same")
        catalogue.file("in/two.mp3", artist="B", title="same")
        artwork, _ = catalogue.file("C/C - Held.mp3")
        with catalogue.factory.begin() as session:
            session.execute(update(File).where(File.id == artwork).values(kind="ancillary"))
        catalogue.file("in/held.mp3", artist="C", title="held")

        made = preview(client)

        assert made["counts"] == {
            "tracks": 7,
            "moves": 1,
            "unchanged": 1,
            "clash": 3,
            "no_title": 1,
            "reserved": 1,
        }
        assert (made["clash_groups"], made["other_files_staying"]) == (2, 1)
        for status in STATUSES:
            body = get(client, f"/naming/previews/{made['id']}/files", status=status)
            assert body["total"] == made["counts"][status], status
            assert {f["status"] for f in body["files"]} <= {status}
        assert paths(client, made, search="MOVED") == {"in/move.mp3": ("A/A - Moved.mp3", "moves")}
        second = get(client, f"/naming/previews/{made['id']}/files", page=2, page_size=3)
        assert (second["total"], second["pages"], len(second["files"])) == (7, 3, 3)

        clashes = get(client, f"/naming/previews/{made['id']}/clashes")["clashes"]
        assert [(c["kind"], c["differs_by"], c["member_count"]) for c in clashes] == [
            ("occupied", "case", 2),
            ("same_destination", "case", 2),
        ]
        assert [(m["current_path"], m["moves"]) for m in clashes[0]["members"]] == [
            ("C/C - Held.mp3", False),
            ("in/held.mp3", True),
        ]
        only = get(client, f"/naming/previews/{made['id']}/clashes", kind="occupied")
        assert only["total"] == 1

    def test_approvals_shape_the_preview_and_it_says_which_it_used(
        self, catalogue: Catalogue
    ) -> None:
        keeper = catalogue.file(
            "in/keeper.mp3", album="L", title="T", title_normalised="t", genre="G", year="1999"
        )
        copy = catalogue.file("in/copy.mp3", **names("A", "T"))
        catalogue.group(keeper, copy)
        catalogue.run()
        tags = custom("", "{artist} - {title}")

        with signed_in(catalogue) as client:
            artist = proposals(client)[("keeper.mp3", "artist")]
            before = preview(client, tags)
            assert paths(client, before)["in/keeper.mp3"][0] == "Unknown Artist - T.mp3"

            decide(client, artist)
            approved = preview(client, tags)
            assert paths(client, approved)["in/keeper.mp3"] == ("A - T.mp3", "clash")
            assert approved["used"] == {
                "state": "approved",
                "files_with_approved_changes": 1,
                "set_aside": 0,
                "approvals_not_counted": 0,
            }

            decide(client, proposals(client)[("copy.mp3", "state")])
            set_aside = preview(client, tags)
            # The copy is to be set aside, so its name is no longer taken.
            assert paths(client, set_aside) == {"in/keeper.mp3": ("A - T.mp3", "moves")}
            assert (set_aside["used"]["set_aside"], set_aside["other_files_staying"]) == (1, 0)
            assert set_aside["clash_groups"] == 0

            revoke(client, artist)
            _reread(catalogue)
            after = preview(client, tags)

        assert paths(client, after)["in/keeper.mp3"][0] == "Unknown Artist - T.mp3"
        assert after["used"]["approvals_not_counted"] == 1

    def test_an_older_preview_says_what_has_happened_since(
        self, catalogue: Catalogue, client: TestClient
    ) -> None:
        pair_of_copies(catalogue)
        catalogue.run()
        row = client.get(f"{API}/actions").json()["actions"][0]
        template = default_template()
        unsaved = preview(client, template)
        assert save(client, template, 1).status_code == 200
        saved = preview(client, template)
        assert (unsaved["saved_version"], saved["saved_version"]) == (None, 2)

        def changes() -> set[str]:
            shown = get(client, f"/naming/previews/{saved['id']}")
            return {change["code"] for change in shown["changed_since"]}

        assert changes() == set()

        def happens(row_to_add: Any) -> None:
            with catalogue.factory.begin() as session:
                session.add(row_to_add)

        finished: dict[str, Any] = {
            "library_id": catalogue.library_id,
            "mode": "full",
            "status": "completed",
            "finished_at": func.clock_timestamp(),
        }
        happens(ScanRun(**finished))
        assert changes() == set(), "a scan that changed nothing is not a change"
        happens(ScanRun(**finished, files_added=1))
        assert changes() == {"scan"}
        happens(AnalysisRun(**finished))
        assert changes() == {"scan", "analysis"}
        happens(
            ReviewDecision(
                library_id=catalogue.library_id,
                group_key="elsewhere",
                file_id=_file(catalogue, "a/keeper.mp3").id,
                revision_id=_file(catalogue, "a/keeper.mp3").current_revision_id,
                disposition="keeper",
                source="owner",
            )
        )
        assert changes() == {"scan", "analysis", "reviews"}
        catalogue.run()
        assert changes() == {"scan", "analysis", "reviews", "simulation"}
        fresh = client.get(f"{API}/actions").json()["actions"]
        decide(client, next((r for r in fresh if r["id"] == row["id"]), fresh[0]), "rejected")
        with catalogue.factory.begin() as session:
            session.execute(update(Library).values(exclusions=["elsewhere"]))
        assert changes() == {
            "scan",
            "analysis",
            "reviews",
            "simulation",
            "approvals",
            "reserved_places",
        }

    @pytest.mark.parametrize("code", ["nothing_to_preview", "too_many_files", "preview_running"])
    def test_a_preview_that_cannot_be_made_is_refused(
        self,
        catalogue: Catalogue,
        client: TestClient,
        monkeypatch: pytest.MonkeyPatch,
        code: str,
    ) -> None:
        if code != "nothing_to_preview":
            pair_of_copies(catalogue)
        if code == "too_many_files":
            monkeypatch.setattr(previews, "MAX_TRACKS", 1)

        with catalogue.factory.begin() as session:
            if code == "preview_running":
                key = func.hashtextextended(f"path_preview:{catalogue.library_id}", 0)
                session.execute(select(func.pg_advisory_xact_lock(key)))
            refused = request_preview(client)

        assert (refused.status_code, refused.json()["code"]) == (409, code)
        assert count(catalogue, PathPreview) == 0

    def test_the_worker_keeps_only_the_newest_and_the_old_one_is_gone(
        self, catalogue: Catalogue, client: TestClient
    ) -> None:
        pair_of_copies(catalogue)
        old, new = preview(client), preview(client)
        assert get(client, "/naming/previews/latest")["id"] == new["id"]

        Worker(catalogue.settings, "analysis", engine=catalogue.engine)._maintain()

        assert client.get(f"{API}/naming/previews/{old['id']}/files").status_code == 404
        assert get(client, "/naming/previews/latest")["id"] == new["id"]
        assert count(catalogue, PathPreview) == 1
        assert count(catalogue, PathPreviewItem) == 2
        assert count(catalogue, PathPreviewClash) == 1


def _file(catalogue: Catalogue, path: str) -> Any:
    with catalogue.factory() as session:
        return session.scalars(select(File).where(File.relative_path == path)).one()


def _snapshot(root: Path) -> dict[str, tuple[str, int]]:
    return {
        path.relative_to(root).as_posix(): (
            hashlib.sha256(path.read_bytes()).hexdigest(),
            path.stat().st_mtime_ns,
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_scanned_files_get_the_prd_path_and_not_a_byte_or_job_changes(
    catalogue: Catalogue, tmp_path: Path
) -> None:
    music = tmp_path / "music"
    shutil.copytree(FIXTURES / "Synthetic Artist", music / "in")
    tagged = sorted((music / "in").rglob("*.mp3"))[0]
    tags = ID3(tagged)
    tags.setall("TPE1", [TPE1(encoding=3, text="Artist feat. Guest")])
    tags.setall("TIT2", [TIT2(encoding=3, text="Title (Version)")])
    tags.save()
    (tmp_path / "assets").mkdir()
    with catalogue.factory.begin() as session:
        session.execute(update(Library).values(root_path=str(music)))
    scanner = Scanner(sessionmaker(catalogue.engine), assets_dir=tmp_path / "assets")
    scanner.scan(catalogue.library_id)
    before = _snapshot(music)
    jobs = count(catalogue, Job)

    with signed_in(catalogue) as client:
        assert save(client, default_template(), 1).status_code == 200
        made = preview(client)
        shown = paths(client, made)

    name = tagged.relative_to(music).as_posix()
    assert shown[name] == ("Artist/Artist - Title (feat. Guest) (Version).mp3", "moves")
    assert _snapshot(music) == before
    assert count(catalogue, Job) == jobs
