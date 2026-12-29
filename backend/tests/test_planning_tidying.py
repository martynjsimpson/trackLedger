"""Credit tidying and tag problems through a whole simulation (ADR-0070, 0074, 0075)."""

from __future__ import annotations

import random
import shutil
import uuid
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mutagen.easyid3 import EasyID3
from sqlalchemy import select

from tests.test_metadata_answers import approve_all, proposals, standing
from tests.test_planning_decisions import signed_in
from trackledger.catalogue.scanner import Scanner
from trackledger.enrichment import answers
from trackledger.persistence.catalogue import File, Library, ScanMode
from trackledger.persistence.enrichment import MetadataDecision
from trackledger.persistence.planning import (
    Action,
    ActionDecision,
    MetadataProblem,
    PolicyKind,
    SimulationRun,
    SimulationStatus,
    Verdict,
)
from trackledger.planning import decisions
from trackledger.planning.credits import words
from trackledger.planning.policies import current_policies, save_template

if TYPE_CHECKING:
    from tests.planning_catalogue import Catalogue

pytestmark = pytest.mark.integration

_PROBLEMS = "/api/v1/metadata/problems"
_FORMAT = "/api/v1/metadata/credit-format"
_KINDS = ("placeholder", "malformed", "conflicting", "spelled", "credit")


def tidying(catalogue: Catalogue, on: bool) -> None:
    with catalogue.factory.begin() as session:
        current = current_policies(session, catalogue.library_id)[PolicyKind.CREDIT_FORMAT]
        mode = "feat_in_title" if on else "keep"
        save_template(
            session,
            catalogue.library_id,
            {"schema": 1, "mode": mode, "engine": 1},
            current.version,
            kind=PolicyKind.CREDIT_FORMAT,
        )


def accepted(
    catalogue: Catalogue,
    file: tuple[uuid.UUID, uuid.UUID],
    names: list[tuple[str, str]],
    **fields: str,
) -> None:
    """A match accepted with ``fields`` replacing what the file has."""
    with catalogue.factory.begin() as session:
        session.add(
            MetadataDecision(
                library_id=catalogue.library_id,
                file_id=file[0],
                revision_id=file[1],
                kind="match",
                provider="musicbrainz",
                recording_id=uuid.uuid4(),
                fields=[{"field": k, "value": v, "replace": True} for k, v in fields.items()],
                snapshot={
                    "title": fields.get("title", "T"),
                    "url": "u",
                    "artist_credit": [{"name": n, "joinphrase": j} for n, j in names],
                },
                source="owner",
            )
        )


def chosen_album(catalogue: Catalogue, file: tuple[uuid.UUID, uuid.UUID], album: str) -> None:
    """A release chosen, with the accepted match an album is always chosen for."""
    with catalogue.factory() as session:
        recording = session.scalar(
            select(MetadataDecision.recording_id).where(
                MetadataDecision.file_id == file[0], MetadataDecision.kind == "match"
            )
        )
    if recording is None:
        accepted(catalogue, file, [])
        with catalogue.factory() as session:
            recording = session.scalar(
                select(MetadataDecision.recording_id).where(
                    MetadataDecision.file_id == file[0], MetadataDecision.kind == "match"
                )
            )
    with catalogue.factory.begin() as session:
        session.add(
            MetadataDecision(
                library_id=catalogue.library_id,
                file_id=file[0],
                revision_id=file[1],
                kind="album",
                provider="musicbrainz",
                recording_id=recording,
                release_id=uuid.uuid4(),
                fields=[{"field": "album", "value": album, "replace": True}],
                snapshot={
                    "title": album,
                    "credit": "A",
                    "reason": None,
                    "recording": {"title": "T", "artist_credit": [], "url": "u"},
                },
                source="owner",
            )
        )


def typed(catalogue: Catalogue, file: tuple[uuid.UUID, uuid.UUID], name: str, value: str) -> None:
    with catalogue.factory.begin() as session:
        answers.type_value(session, catalogue.library_id, *file, name, value)


def _guest_words(tags: dict[str, str]) -> set[str]:
    """The featured artists of the random library, which are "B" and "C"."""
    found = words(f"{tags.get('artist', '')} {tags.get('title', '')}")
    return set(found) & {"b", "c"}


def decide(catalogue: Catalogue, action_id: uuid.UUID, verdict: Verdict = Verdict.APPROVED) -> None:
    with catalogue.factory.begin() as session:
        decisions.decide(session, catalogue.library_id, action_id, verdict)


def current(catalogue: Catalogue) -> list[Action]:
    with catalogue.factory() as session:
        return list(session.scalars(select(Action).where(Action.status == "proposed")))


def counted(catalogue: Catalogue) -> set[uuid.UUID]:
    """Approvals that are still in force."""
    return {action_id for action_id, code in standing(catalogue).items() if code is None}


def held(catalogue: Catalogue) -> dict[str, int]:
    with catalogue.factory() as session:
        run: SimulationRun = session.scalars(
            select(SimulationRun).order_by(SimulationRun.started_at.desc()).limit(1)
        ).one()
        return {code: entry["count"] for code, entry in run.held.items()}


def test_a_match_approved_before_tidying_stays_and_the_track_is_held(
    catalogue: Catalogue,
) -> None:
    file = catalogue.file("a.mp3", artist="Old feat. B", title="T")
    accepted(catalogue, file, [("New", "")], artist="New feat. B")
    tidying(catalogue, False)
    catalogue.run()
    approve_all(catalogue)
    approved = counted(catalogue)
    tidying(catalogue, True)

    for _ in range(2):
        catalogue.run()

        assert counted(catalogue) == approved
        assert [a.facet for a in current(catalogue)] == ["artist"]
        assert held(catalogue) == {"credit_approved_change_kept": 1}


def test_a_match_approved_while_a_run_is_going_is_not_tidied_over(catalogue: Catalogue) -> None:
    file = catalogue.file("a.mp3", artist="Old feat. B", title="T")
    accepted(catalogue, file, [("New", "")], artist="New feat. B")
    tidying(catalogue, False)
    catalogue.run()
    (match_id,) = proposals(catalogue).values()
    tidying(catalogue, True)
    asked: list[bool] = []

    def approve_before_publishing() -> bool:
        asked.append(True)
        # The second time of asking, every track has been read and nothing published.
        if len(asked) == 2:
            decide(catalogue, match_id)
        return False

    catalogue.run(should_stop=approve_before_publishing)

    assert counted(catalogue) == {match_id}
    assert [a.id for a in current(catalogue)] == [match_id]


@pytest.mark.parametrize(
    ("answer", "code"),
    [("typed", "credit_typed_value_kept"), ("locked", "field_locked")],
)
def test_a_typed_or_locked_field_holds_the_whole_credit(
    catalogue: Catalogue, answer: str, code: str
) -> None:
    file = catalogue.file("a.mp3", artist="A feat. B", title="T")
    if answer == "typed":
        typed(catalogue, file, "title", "Mine")
    else:
        with catalogue.factory.begin() as session:
            answers.lock(session, catalogue.library_id, *file, "title")

    catalogue.run()

    assert not [a for a in current(catalogue) if a.facet == "credit"]
    assert held(catalogue) == {code: 1}


def test_a_match_that_changes_nothing_keeps_the_tidying_approval(catalogue: Catalogue) -> None:
    file = catalogue.file("a.mp3", artist="A feat. B", title="T")
    catalogue.run()
    approve_all(catalogue)
    approved = counted(catalogue)
    accepted(catalogue, file, [("A", " feat. "), ("B", "")])

    catalogue.run()

    assert counted(catalogue) == approved != set()


def test_switching_off_ends_only_tidying_approvals_and_brings_the_match_back(
    catalogue: Catalogue,
) -> None:
    plain = catalogue.file("a.mp3", artist="A feat. B", title="T")
    matched = catalogue.file("b.mp3", artist="C feat. D", title="Old")
    accepted(catalogue, matched, [("C", " feat. "), ("D", "")], title="New")
    typed(catalogue, plain, "genre", "Dub")
    catalogue.run()
    approve_all(catalogue)
    genre = proposals(catalogue)[(plain[0], "genre")]

    with signed_in(catalogue) as client:
        before = client.get(_FORMAT).json()
        assert before == {"mode": "feat_in_title", "version": 1, "approvals_resting": 2}
        off = {"mode": "keep", "expected_version": 1}
        assert client.put(_FORMAT, json=off).json()["mode"] == "keep"
        stale = client.put(_FORMAT, json=off)
        assert stale.status_code == 409, stale.text
        assert stale.json()["code"] == "credit_format_changed"
    catalogue.run()

    assert counted(catalogue) == {genre}
    assert {(a.target_file_id, a.facet) for a in current(catalogue)} == {
        (plain[0], "genre"),
        (matched[0], "title"),
    }


@pytest.mark.parametrize("ended_by", ["answer_undone", "tidying_off"])
def test_an_approval_that_no_longer_counts_settles_nothing(
    catalogue: Catalogue, ended_by: str
) -> None:
    artist = "A" if ended_by == "answer_undone" else "A feat. B"
    file = catalogue.file("a.mp3", artist=artist, title="Untitled", album=None)
    if ended_by == "answer_undone":
        typed(catalogue, file, "title", "Real")
    catalogue.run()
    for action in current(catalogue):
        decide(catalogue, action.id)

    def once_approved() -> tuple[int, int]:
        with signed_in(catalogue) as client:
            kinds = client.get(f"{_PROBLEMS}/summary").json()["kinds"]
            params = {"kind": "placeholder", "view": "approved"}
            total = client.get(_PROBLEMS, params=params).json()["total"]
        return kinds["placeholder"]["once_approved"], total

    assert once_approved() == (0, 0)

    if ended_by == "answer_undone":
        with catalogue.factory.begin() as session:
            decision = session.scalars(select(MetadataDecision)).one()
            answers.undo(session, catalogue.library_id, file[0], decision.id)
    else:
        tidying(catalogue, False)

    assert once_approved() == (1, 1)


def test_every_count_equals_its_list_in_both_views(catalogue: Catalogue) -> None:
    catalogue.file("m/Daft Punk - One.mp3", artist="Daft Punk", title="One")
    catalogue.file("m/justice - Two.mp3", artist="Daft Punk", title="Two", year="99")
    stand_in = catalogue.file("m/3.mp3", artist="Unknown Artist", title="Three ()")
    catalogue.file("m/4.mp3", artist="DAFT PUNK", title="Four", track_number="0")
    catalogue.file("m/5.mp3", artist="Daft Punk & Sia", title="Five (feat. Sia)")
    removed = catalogue.file("c/copy.mp3", artist="Unknown Artist", title="Six")
    catalogue.group(catalogue.file("c/keeper.mp3", artist="K", title="Six", album="L"), removed)
    typed(catalogue, stand_in, "artist", "www.example.com")
    typed(catalogue, stand_in, "title", "Three")
    catalogue.run()

    with signed_in(catalogue) as client:

        def summary() -> dict[str, tuple[int, int]]:
            found = client.get(f"{_PROBLEMS}/summary").json()["kinds"]
            return {kind: (found[kind]["now"], found[kind]["once_approved"]) for kind in _KINDS}

        def listed() -> dict[str, tuple[int, int]]:
            totals: dict[str, tuple[int, int]] = {}
            for kind in _KINDS:
                pair = []
                for view in ("now", "approved"):
                    params = {"kind": kind, "view": view, "page_size": "200"}
                    body = client.get(_PROBLEMS, params=params).json()
                    assert body["total"] == len(body["files"])
                    pair.append(body["total"])
                totals[kind] = (pair[0], pair[1])
            return totals

        undecided = summary()
        assert listed() == undecided
        assert all(now == later for now, later in undecided.values()), undecided
        approve_all(catalogue)
        approved = summary()

        assert listed() == approved
        # The removed copy and the old stand-ins go; the typed web address arrives.
        assert approved["placeholder"][1] < approved["placeholder"][0]
        assert approved["malformed"] == (2, 2)
        web = client.get(_PROBLEMS, params={"kind": "malformed", "view": "approved"}).json()
        assert "web_address" in {p["reason"] for f in web["files"] for p in f["problems"]}

        narrowed = {"kind": "malformed", "field": "year"}
        assert client.get(_PROBLEMS, params=narrowed).json()["total"] == 1
        searched = {"kind": "malformed", "search": "justice"}
        assert client.get(_PROBLEMS, params=searched).json()["total"] == 1


def test_a_cancelled_run_keeps_the_rows_and_a_rescanned_file_drops_them(
    catalogue: Catalogue,
) -> None:
    file = catalogue.file("a.mp3", artist="Unknown Artist", title="T")
    catalogue.run()

    def rows() -> list[tuple[int, str]]:
        with catalogue.factory() as session:
            found = session.execute(select(MetadataProblem.id, MetadataProblem.reason))
            return [(row.id, row.reason) for row in found]

    before = rows()
    assert [reason for _id, reason in before] == ["stands_for_unknown"]
    calls = iter([False])
    assert catalogue.run(should_stop=lambda: next(calls, True)).status == "cancelled"
    assert rows() == before

    catalogue.retag(file[1], artist="Real")
    catalogue.run()
    assert rows() == []


@pytest.mark.parametrize(
    ("artist", "title", "replaced", "expected"),
    [
        ("A feat. B", "T (feat. B)", "T", {"artist": "A", "title": "T (feat. B)"}),
        ("A", "T (feat. B)", "T", {"title": "T (feat. B)"}),
        ("A", "T (feat. B)", "T2", {"title": "T2 (feat. B)"}),
    ],
)
def test_a_match_title_without_the_guest_cannot_lose_it(
    catalogue: Catalogue, artist: str, title: str, replaced: str, expected: dict[str, str]
) -> None:
    file = catalogue.file("a.mp3", artist=artist, title=title)
    accepted(catalogue, file, [("A", " feat. "), ("B", "")], title=replaced)

    catalogue.run()
    for action in current(catalogue):
        decide(catalogue, action.id)

    tags = {"artist": artist, "title": title}
    for action in current(catalogue):
        tags |= {change["field"]: change["after"] for change in action.changes}
    assert tags == {"artist": artist, "title": title} | expected


def test_no_field_has_two_proposals_beside_a_credit_whatever_the_answers(
    catalogue: Catalogue,
) -> None:
    rng = random.Random(53)  # noqa: S311
    artists = ["A", "A feat. B", "A ft. C", "A & B", "B", "Unknown Artist"]
    titles = ["T", "T (feat. B)", "T feat. C", "T - Radio Edit", "T [Extended Mix]"]
    credits = [[("A", "")], [("A", " feat. "), ("B", "")], [("A", " & "), ("B", "")]]
    files = []
    featured: dict[uuid.UUID, set[str]] = {}
    tagged: dict[uuid.UUID, dict[str, str]] = {}
    for n in range(48):
        tags = {"artist": rng.choice(artists), "title": rng.choice(titles)}
        file = catalogue.file(f"{n}/a.mp3", **tags)
        files.append(file)
        tagged[file[0]] = tags
        marked = {"feat", "ft"} & set(words(f"{tags['artist']} {tags['title']}"))
        featured[file[0]] = _guest_words(tags) if marked else set()
        if n % 3 == 0:
            other = {"artist": rng.choice(artists), "title": rng.choice(titles)}
            catalogue.group(file, catalogue.file(f"{n}/b.mp3", album="L", **other))
        if rng.random() < 0.3:
            name = rng.choice(["artist", "title"])
            typed(catalogue, file, name, rng.choice(artists if name == "artist" else titles))
        if rng.random() < 0.2:
            with catalogue.factory.begin() as session:
                name = rng.choice(["artist", "title"])
                # A typed value and a lock share a field's one slot.
                answers.lock(session, catalogue.library_id, *file, name)
        if rng.random() < 0.6:
            fields = {"artist": rng.choice(artists), "title": rng.choice(titles)}
            keep = rng.sample(sorted(fields), rng.randint(1, 2))
            accepted(catalogue, file, rng.choice(credits), **{k: fields[k] for k in keep})
        if rng.random() < 0.3:
            chosen_album(catalogue, file, "Chosen")

    def check() -> None:
        by_file: dict[uuid.UUID, list[Action]] = {}
        for action in current(catalogue):
            by_file.setdefault(action.target_file_id, []).append(action)
        with catalogue.factory() as session:
            mine = session.execute(
                select(
                    MetadataDecision.file_id,
                    MetadataDecision.subject,
                    MetadataDecision.value,
                    MetadataDecision.locked,
                ).where(MetadataDecision.kind == "field", MetadataDecision.revoked_at.is_(None))
            ).all()
        for actions in by_file.values():
            credit = [a for a in actions if a.facet == "credit"]
            if not credit:
                continue
            assert len(credit) == 1
            tidied = {change["field"] for change in credit[0].changes}
            for other in actions:
                if other is not credit[0] and other.type == "set_tag_fields":
                    assert not tidied & {change["field"] for change in other.changes}
            for row in mine:
                if row.file_id == credit[0].target_file_id:
                    assert row.subject not in tidied

    def keeps_every_guest(decided: set[uuid.UUID]) -> None:
        """Approving what is offered loses no guest the owner did not type away."""
        by_file: dict[uuid.UUID, list[Action]] = {}
        with catalogue.factory() as session:
            refused = set(
                session.scalars(
                    select(ActionDecision.action_id).where(
                        ActionDecision.verdict == Verdict.REJECTED.value,
                        ActionDecision.revoked_at.is_(None),
                    )
                )
            )
        for action in current(catalogue):
            if action.id not in refused:
                by_file.setdefault(action.target_file_id, []).append(action)
        with catalogue.factory() as session:
            typed_over = set(
                session.scalars(
                    select(MetadataDecision.file_id).where(
                        MetadataDecision.kind == "field",
                        MetadataDecision.locked.is_(False),
                        MetadataDecision.revoked_at.is_(None),
                    )
                )
            )
        for file_id, actions in by_file.items():
            if file_id not in featured or file_id in typed_over:
                continue
            # What the owner had already approved is their own choice.
            if any(a.id in decided and a.facet in ("artist", "title") for a in actions):
                continue
            if any(a.type == "quarantine_file" for a in actions):
                continue
            tags = dict(tagged[file_id])
            for action in actions:
                if action.type == "set_tag_fields":
                    tags |= {c["field"]: c["after"] for c in action.changes}
            assert featured[file_id] <= _guest_words(tags), (tagged[file_id], tags)

    tidying(catalogue, False)
    catalogue.run()
    with catalogue.factory() as session:
        order = dict(session.execute(select(File.id, File.relative_path)).all())
    for round_number in range(4):
        for action in sorted(current(catalogue), key=lambda a: (order[a.target_file_id], a.facet)):
            if action.type != "quarantine_file" and rng.random() < 0.4:
                verdict = Verdict.APPROVED if rng.random() < 0.7 else Verdict.REJECTED
                try:
                    decide(catalogue, action.id, verdict)
                except decisions.DecisionRefusedError:
                    continue
        approved = counted(catalogue)
        if round_number == 0:
            tidying(catalogue, True)

        catalogue.run()

        # Nothing changed under them, so the next run ends no approval.
        assert approved <= counted(catalogue)
        check()
        keeps_every_guest(approved)
    assert any(a.facet == "credit" for a in current(catalogue))
    with catalogue.factory() as session:
        assert session.scalars(select(ActionDecision)).first() is not None


def test_tidying_and_problems_change_nothing_on_a_read_only_mount(
    catalogue: Catalogue, tmp_path: Path
) -> None:
    music = tmp_path / "music"
    music.mkdir()
    fixtures = Path(__file__).resolve().parents[2] / "fixtures" / "music"
    source = next(p for p in sorted(fixtures.rglob("*.mp3")) if "malformed" not in p.name)
    shutil.copy(source, music / "song.mp3")
    tags = EasyID3(music / "song.mp3")  # type: ignore[no-untyped-call]
    tags.delete()
    tags["artist"], tags["title"], tags["date"] = "Solo feat. Guest", "Song - Radio Edit", "99"
    tags.save(music / "song.mp3")
    (music / "song.mp3").chmod(0o400)
    music.chmod(0o500)

    def on_disk() -> list[tuple[str, int, int, bytes]]:
        return [
            (str(p), p.stat().st_mode, p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else b"")
            for p in [music, *sorted(music.rglob("*"))]
        ]

    before = on_disk()
    catalogue = replace(
        catalogue, settings=catalogue.settings.model_copy(update={"music_dir": music})
    )
    with catalogue.factory.begin() as session:
        session.get_one(Library, catalogue.library_id).root_path = str(music)
    try:
        Scanner(catalogue.factory, assets_dir=tmp_path / "assets").scan(
            catalogue.library_id, mode=ScanMode.FULL
        )
        assert catalogue.run().status == SimulationStatus.COMPLETED
        approve_all(catalogue)

        (action,) = current(catalogue)
        assert {c["field"]: c["after"] for c in action.changes} == {
            "artist": "Solo",
            "title": "Song (feat. Guest) (Radio Edit)",
        }
        with signed_in(catalogue) as client:
            found = client.get(f"{_PROBLEMS}/summary").json()["kinds"]
        assert found["malformed"] == {"now": 1, "once_approved": 1}
        assert on_disk() == before
    finally:
        music.chmod(0o755)
