"""The clean-up stages, their state, and the next step read from them (ADR-0111).

Advice only. Nothing reads it back, and nothing is gated by it. No database access.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Any, Final

from trackledger.planning.stages import Stage

if TYPE_CHECKING:
    from collections.abc import Mapping

__all__ = [
    "CHANGED_WORDS",
    "KEEPERS_TARGET",
    "PAIRS_TARGET",
    "SKIPPABLE",
    "STAGE_KEYS",
    "Facts",
    "Figure",
    "JourneyStage",
    "NextStep",
    "StageState",
    "Target",
    "WaitingFor",
    "next_step",
    "stage_target",
    "stages",
]

#: Why proposals may be behind, by ``inputs_changed`` key.
CHANGED_WORDS: dict[str, str] = {
    "scan": "a scan found changed files",
    "analysis": "the library was analysed again",
    "decisions": "you made or withdrew review decisions",
    "policy": "the rules changed",
    "evaluator": "an upgrade changed how proposals are worked out",
    "measurements": "tempo or key was measured",
}

#: ``(key, step, label)`` in order.
_STAGES: Final = (
    ("scan", 1, "Scan your library"),
    ("duplicates", 2, "Remove duplicates"),
    ("musicbrainz", 3, "Identify tracks with MusicBrainz"),
    ("acoustid", 3, "Identify tracks with AcoustID"),
    ("tidy", 4, "Tidy albums, artists and problems"),
    ("covers", 5, "Covers"),
    ("tempo_key", 5, "Tempo and key"),
    ("naming", 6, "Name and folder"),
    ("approve", 7, "Approve proposals"),
    ("batch", 8, "Confirm the batch"),
)
STAGE_KEYS: Final = tuple(key for key, _step_number, _label in _STAGES)
SKIPPABLE: Final = frozenset({"musicbrainz", "acoustid", "covers", "tempo_key"})

#: ``(operation, the stage it works on, its name)``: the next step waits for these.
_BUSY: Final = (
    ("scan", "scan", "scan"),
    ("analysis", "duplicates", "duplicate check"),
    ("simulation", "approve", "simulation"),
)
#: Jobs that can take hours, so other work is offered first.
_WORKING_NAMES: Final = {
    "musicbrainz": "lookup",
    "acoustid": "lookup",
    "tidy": "lookup",
    "covers": "lookup",
    "tempo_key": "measuring run",
    "naming": "move planning",
}


class StageState(StrEnum):
    DONE = "done"
    LEFT = "left"
    WORKING = "working"
    WAITING = "waiting"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class Target:
    """A page and the filters it opens with."""

    page: str
    filters: dict[str, Any] = field(default_factory=dict)


def stage_target(stage: Stage) -> Target:
    return Target("proposals", {"stage": stage.value})


def _metadata(tab: str, **filters: str) -> Target:
    return Target("metadata", {"tab": tab, **filters})


def _groups(recommendation: str) -> Target:
    return Target(
        "duplicates",
        {"tab": "groups", "decision_status": "undecided", "recommendation": recommendation},
    )


PAIRS_TARGET = Target("duplicates", {"tab": "candidates", "decision": "undecided"})
KEEPERS_TARGET = _groups("unresolved")


@dataclass(frozen=True)
class Facts:
    """What the stages are worked out from. A count not given is nought."""

    #: "scan", "analysis" and "simulation": queued or running, with a live worker.
    busy: frozenset[str] = frozenset()
    #: Stage keys with a lookup, measuring run or move planning queued or running.
    working: frozenset[str] = frozenset()
    skipped: frozenset[str] = frozenset()

    scan_completed: bool = False
    #: What the catalogue lists, and how many of those a duplicate check can read.
    catalogue_files: int = 0
    eligible_files: int = 0

    analysed: bool = False
    not_compared: int = 0
    scan_changed_since_analysis: bool = False
    #: Undecided pairs, and groups waiting for a decision without and with a
    #: suggested keeper.
    pairs: int = 0
    keepers: int = 0
    suggested_keepers: int = 0

    musicbrainz_on: bool = False
    acoustid_on: bool = False
    #: Names of the settings AcoustID still needs.
    acoustid_missing: tuple[str, ...] = ()
    acoustid_refused: bool = False
    covers_on: bool = False
    #: Whether the program that reads audio is installed.
    decoder: bool = True

    #: Whether MusicBrainz has ever looked a track up.
    looked_up: bool = False
    #: Tracks in each lookup, album and cover state.
    lookups: Mapping[str, int] = field(default_factory=dict)
    albums: Mapping[str, int] = field(default_factory=dict)
    covers: Mapping[str, int] = field(default_factory=dict)
    #: ``unmatched`` or ``ambiguous`` tracks not yet asked about by sound.
    to_ask: int = 0
    #: Artists by ``several_spellings`` and ``new_spelling``, and tracks by
    #: problem kind, as the last simulation found them.
    artists: Mapping[str, int] = field(default_factory=dict)
    problems: Mapping[str, int] = field(default_factory=dict)
    #: Tracks by ``not_measured``, ``failed`` and ``unknown``.
    audio: Mapping[str, int] = field(default_factory=dict)

    previewed: bool = False
    #: A scan, the saved template or the reserved places changed since the preview.
    preview_behind: bool = False
    moves_to_plan: int = 0
    clashes: int = 0

    simulated: bool = False
    #: ``inputs_changed`` since the last completed simulation.
    changed: tuple[str, ...] = ()
    approved_conflicting: int = 0
    ready_to_approve: int = 0
    needs_choice: int = 0
    #: Measured values that are approved one at a time.
    to_check: int = 0
    lapsed: int = 0
    approved_ready: int = 0
    held_up: int = 0
    #: Moves are counted apart from the figures above (ADR-0095).
    moves_lapsed: int = 0
    moves_ready: int = 0
    moves_approved_ready: int = 0
    moves_held_up: int = 0
    #: ``draft``, ``confirmed`` or none, and its size.
    open_batch: str | None = None
    batch_operations: int = 0


@dataclass(frozen=True)
class NextStep:
    key: str
    title: str
    reason: str
    count: int | None = None
    opens: Target | None = None
    stage: str | None = None


@dataclass(frozen=True)
class Figure:
    key: str
    label: str
    unit: str
    #: ``ok``, ``not_analysed``, ``in_progress`` or ``unavailable``.
    state: str
    count: int | None
    detail: str | None
    #: Whether this figure, above nought or never counted, leaves its stage open.
    keeps_open: bool
    opens: Target | None


@dataclass(frozen=True)
class WaitingFor:
    #: The stage that provides it, if one does.
    stage: str | None
    what: str
    owner_can_act: bool


@dataclass(frozen=True)
class JourneyStage:
    key: str
    step: int
    label: str
    state: StageState
    can_skip: bool
    waiting_for: WaitingFor | None
    detail: str | None
    opens: Target
    figures: tuple[Figure, ...]
    #: What the next step says if it is this stage.
    advice: NextStep | None


@dataclass(frozen=True)
class _Body:
    """A stage before its state is settled. It has something left if ``advice``."""

    opens: Target
    figures: tuple[Figure, ...] = ()
    advice: NextStep | None = None
    detail: str | None = None


#: ``{figure key: (step key, title, reason for one, reason for many)}``.
_Advice = dict[str, tuple[str, str, str, str]]


def _n(count: int, one: str, many: str) -> str:
    """``one`` or ``many`` with ``{n}`` filled in."""
    return (one if count == 1 else many).format(n=f"{count:,}")


def _figure(
    key: str,
    label: str,
    unit: str,
    count: int | None,
    opens: Target,
    *,
    keeps_open: bool = True,
    never: str | None = None,
) -> Figure:
    """``count`` is None where nothing has looked; ``never`` then says so."""
    if count is None:
        return Figure(key, label, unit, "not_analysed", None, never, keeps_open, None)
    return Figure(key, label, unit, "ok", count, None, keeps_open, opens)


def _first(figures: tuple[Figure, ...], advice: _Advice) -> NextStep | None:
    """The advice of the first figure that keeps the stage open and has something."""
    for figure in figures:
        if figure.keeps_open and figure.count and figure.key in advice:
            key, title, one, many = advice[figure.key]
            reason = _n(figure.count, one, many)
            return NextStep(key, title, reason, figure.count, figure.opens)
    return None


# -- each stage ------------------------------------------------------------


def _scan(facts: Facts) -> _Body:
    opens = Target("catalogue")
    count = facts.catalogue_files if facts.scan_completed else None
    figure = _figure(
        "files", "Files in your library", "file", count, opens, never="No scan has finished yet."
    )
    if facts.scan_completed:
        return _Body(opens, (replace(figure, keeps_open=False),))
    advice = NextStep(
        "scan",
        "Scan your library",
        "No scan has finished yet, so TrackLedger does not know what is in it.",
    )
    return _Body(opens, (figure,), advice)


def _duplicates(facts: Facts) -> _Body:
    opens = Target("duplicates")
    never = "The library has not been checked for duplicates yet."

    def counted(key: str, label: str, unit: str, value: int, target: Target) -> Figure:
        count = value if facts.analysed else None
        keeps_open = key != "suggested_keepers"
        return _figure(key, label, unit, count, target, keeps_open=keeps_open, never=never)

    figures = (
        counted(
            "not_compared",
            "Not yet checked for duplicates",
            "file",
            facts.not_compared,
            Target("catalogue", {"issue": "not_compared"}),
        ),
        counted("keepers", "Copies with no clear best one", "group", facts.keepers, KEEPERS_TARGET),
        counted("pairs", "Possible duplicates to compare", "pair", facts.pairs, PAIRS_TARGET),
        counted(
            "suggested_keepers",
            "Groups with a suggested keeper",
            "group",
            facts.suggested_keepers,
            _groups("recommended"),
        ),
    )

    def analyse(reason: str, count: int | None = None) -> NextStep:
        return NextStep("analyse", "Check for duplicates", reason, count, opens)

    advice = detail = None
    if not facts.analysed:
        detail = never
        advice = analyse(
            _n(
                facts.eligible_files,
                "{n} file has never been checked for duplicates.",
                "{n} files have never been checked for duplicates.",
            ),
            facts.eligible_files,
        )
    elif facts.not_compared:
        advice = analyse(
            _n(
                facts.not_compared,
                "{n} file has not been checked for duplicates yet.",
                "{n} files have not been checked for duplicates yet.",
            ),
            facts.not_compared,
        )
    elif facts.scan_changed_since_analysis:
        detail = "A scan has found added, changed or missing files since the last check."
        advice = analyse(detail)
    else:
        advice = _first(
            figures,
            {
                "keepers": (
                    "keepers",
                    "Choose which copy to keep",
                    "The rules could not tell which copy is best in {n} group.",
                    "The rules could not tell which copy is best in {n} groups.",
                ),
                "pairs": (
                    "compare",
                    "Compare possible duplicates",
                    "{n} pair may be the same recording, and only you can decide.",
                    "{n} pairs may be the same recording, and only you can decide.",
                ),
            },
        )
    return _Body(opens, figures, advice, detail)


_LOOKUPS: Final = (
    ("needs_another_look", "Answers to look at again"),
    ("not_looked_up", "Not yet looked up"),
    ("out_of_date", "Lookups out of date"),
    ("matched", "Matches to check"),
    ("ambiguous", "More than one possible match"),
    ("unmatched", "No match found"),
)
_CHECK: Final = ("review_matches", "Check your matches")
_LOOK_UP: Final = ("look_up", "Look up your tracks")


def _musicbrainz(facts: Facts) -> _Body:
    figures = tuple(
        _figure(
            key,
            label,
            "track",
            facts.lookups.get(key, 0),
            _metadata("matches", state=key),
            keeps_open=key != "unmatched",
        )
        for key, label in _LOOKUPS
    )
    advice = _first(
        figures,
        {
            "needs_another_look": (
                *_CHECK,
                "{n} track has changed since you answered.",
                "{n} tracks have changed since you answered.",
            ),
            "not_looked_up": (
                *_LOOK_UP,
                "{n} track has not been looked up.",
                "{n} tracks have not been looked up.",
            ),
            "out_of_date": (
                *_LOOK_UP,
                "The lookup of {n} track is out of date.",
                "The lookups of {n} tracks are out of date.",
            ),
            "matched": (
                *_CHECK,
                "{n} match is waiting for you to check it.",
                "{n} matches are waiting for you to check them.",
            ),
            "ambiguous": (
                *_CHECK,
                "{n} track has more than one possible match.",
                "{n} tracks have more than one possible match.",
            ),
        },
    )
    return _Body(_metadata("matches"), figures, advice)


def _acoustid(facts: Facts) -> _Body:
    opens = _metadata("matches", sound="to_ask")
    figures = (_figure("to_ask", "Not yet asked about by sound", "track", facts.to_ask, opens),)
    advice = _first(
        figures,
        {
            "to_ask": (
                "ask_by_sound",
                "Identify tracks by their sound",
                "{n} track has no settled match and has not been asked about by sound.",
                "{n} tracks have no settled match and have not been asked about by sound.",
            )
        },
    )
    detail = "Needs the duplicate check to have run. Keepers need not have been chosen."
    return _Body(opens, figures, advice, detail)


_ALBUMS: Final = (
    ("needs_another_look", "Albums to look at again"),
    ("clear", "Albums with one clear answer"),
    ("review", "Albums to choose between"),
    ("to_find", "Albums not yet looked for"),
    ("out_of_date", "Album lookups out of date"),
    ("unresolved", "Albums that could not be settled"),
)
_ARTISTS: Final = (
    ("several_spellings", "Artists written more than one way"),
    ("new_spelling", "Artists with a new spelling"),
)
_PROBLEMS: Final = (
    ("placeholder", "Tracks with a placeholder value"),
    ("malformed", "Tracks with a malformed value"),
    ("conflicting", "Tracks with conflicting values"),
    ("credit", "Tracks with a credit to tidy"),
    ("spelled", "Tracks with a differing spelling"),
)
_CHOOSE_ALBUMS: Final = ("tidy_albums", "Choose albums")
_FIND_ALBUMS: Final = ("tidy_albums", "Look for albums")
_CHOOSE_ARTISTS: Final = ("tidy_artists", "Choose artist names")


def _tidy(facts: Facts) -> _Body:
    lookups = facts.musicbrainz_on and "musicbrainz" not in facts.skipped
    never = "No simulation has been run yet."

    def album(key: str, label: str) -> Figure:
        # Albums not yet asked for cannot be, with no MusicBrainz to ask.
        asked = key in ("to_find", "out_of_date")
        return _figure(
            f"album_{key}",
            label,
            "track",
            facts.albums.get(key, 0),
            _metadata("albums", state=key),
            keeps_open=lookups if asked else key != "unresolved",
        )

    def simulated(counts: Mapping[str, int], key: str) -> int | None:
        return counts.get(key, 0) if facts.simulated else None

    albums = tuple(album(key, label) for key, label in _ALBUMS)
    artists = tuple(
        _figure(
            key,
            label,
            "artist",
            simulated(facts.artists, key),
            _metadata("artists", state=key),
            never=never,
        )
        for key, label in _ARTISTS
    )
    problems = tuple(
        _figure(
            f"problem_{key}",
            label,
            "track",
            simulated(facts.problems, key),
            _metadata("problems", kind=key),
            keeps_open=key != "spelled",
            never=never,
        )
        for key, label in _PROBLEMS
    )

    detail = None
    if not facts.simulated:
        detail = "No simulation has been run yet, so artist names and tag problems are not known."
    elif facts.changed:
        detail = (
            "Artist and problem counts are from the last simulation. Simulate again to update them."
        )

    advice = _first(
        albums,
        {
            "album_needs_another_look": (
                *_CHOOSE_ALBUMS,
                "{n} track has changed since you chose its album.",
                "{n} tracks have changed since you chose their albums.",
            ),
            "album_clear": (
                *_CHOOSE_ALBUMS,
                "{n} track has one clear album to accept.",
                "{n} tracks have one clear album to accept.",
            ),
            "album_review": (
                *_CHOOSE_ALBUMS,
                "{n} track needs you to choose its album.",
                "{n} tracks need you to choose their albums.",
            ),
            "album_to_find": (
                *_FIND_ALBUMS,
                "{n} track has not had its album looked for.",
                "{n} tracks have not had their albums looked for.",
            ),
            "album_out_of_date": (
                *_FIND_ALBUMS,
                "The album lookup of {n} track is out of date.",
                "The album lookups of {n} tracks are out of date.",
            ),
        },
    )
    if advice is None and not facts.simulated:
        advice = NextStep(
            "simulate",
            "Run a simulation",
            "Artist names and tag problems are not known until one has run.",
            opens=Target("proposals"),
        )
    again = " The count is from the last simulation: run it again." if facts.changed else ""
    advice = (
        advice
        or _first(
            artists,
            {
                "several_spellings": (
                    *_CHOOSE_ARTISTS,
                    "{n} artist is written more than one way.",
                    "{n} artists are written more than one way.",
                ),
                "new_spelling": (
                    *_CHOOSE_ARTISTS,
                    "{n} artist has a spelling you have not decided on.",
                    "{n} artists have spellings you have not decided on.",
                ),
            },
        )
        or _first(
            problems,
            {
                f"problem_{kind}": (
                    "tidy_problems",
                    "Sort out tag problems",
                    "{n} track has a tag problem." + again,
                    "{n} tracks have a tag problem." + again,
                )
                for kind, _label in _PROBLEMS
            },
        )
    )
    return _Body(_metadata("albums"), albums + artists + problems, advice, detail)


_COVERS: Final = (
    ("needs_another_look", "Covers to look at again"),
    ("to_find", "Covers not yet looked for"),
    ("ready", "Covers ready to accept"),
    ("failed", "Covers that could not be fetched"),
    ("not_found", "No cover found"),
    ("copy_offers", "Covers offered by another copy"),
)


def _covers(facts: Facts) -> _Body:
    figures = tuple(
        _figure(
            key,
            label,
            "track",
            facts.covers.get(key, 0),
            _metadata("covers", state=key),
            keeps_open=key in ("needs_another_look", "to_find", "ready"),
        )
        for key, label in _COVERS
    )
    advice = _first(
        figures,
        {
            "needs_another_look": (
                "covers",
                "Check your covers",
                "{n} track has changed since you chose its cover.",
                "{n} tracks have changed since you chose their covers.",
            ),
            "to_find": (
                "covers",
                "Look for covers",
                "{n} track has not had a cover looked for.",
                "{n} tracks have not had covers looked for.",
            ),
            "ready": (
                "covers",
                "Check your covers",
                "{n} track has a cover ready to accept.",
                "{n} tracks have a cover ready to accept.",
            ),
        },
    )
    return _Body(_metadata("covers"), figures, advice)


def _tempo_key(facts: Facts) -> _Body:
    figures = tuple(
        _figure(
            key,
            label,
            "track",
            facts.audio.get(key, 0),
            _metadata("audio", state=key),
            keeps_open=key == "not_measured",
        )
        for key, label in (
            ("not_measured", "Not yet measured"),
            ("failed", "Could not be measured"),
            ("unknown", "No clear answer"),
        )
    )
    advice = _first(
        figures,
        {
            "not_measured": (
                "measure",
                "Measure tempo and key",
                "{n} track with a blank BPM or key has not been measured.",
                "{n} tracks with a blank BPM or key have not been measured.",
            )
        },
    )
    return _Body(_metadata("audio"), figures, advice)


def _naming(facts: Facts) -> _Body:
    opens = Target("naming")
    never = "No preview of names and folders has been made yet."

    def previewed(value: int) -> int | None:
        return value if facts.previewed else None

    figures = (
        _figure(
            "moves_to_plan",
            "Tracks to plan a move for",
            "track",
            previewed(facts.moves_to_plan),
            Target("naming", {"status": "moves", "planned": "no"}),
            never=never,
        ),
        _figure(
            "clashes",
            "Tracks whose new names clash",
            "track",
            previewed(facts.clashes),
            Target("naming", {"status": "clash"}),
            keeps_open=False,
            never=never,
        ),
    )
    detail = advice = None
    if not facts.previewed:
        detail = never
        advice = NextStep("preview_names", "Preview names and folders", never, opens=opens)
    elif facts.preview_behind:
        detail = (
            "A scan, your saved template or a reserved folder has changed since this preview, "
            "or it is not for your saved template."
        )
        advice = NextStep("preview_names", "Preview names again", detail, opens=opens)
    else:
        advice = _first(
            figures,
            {
                "moves_to_plan": (
                    "plan_moves",
                    "Plan your moves",
                    "{n} track would move and has no move planned.",
                    "{n} tracks would move and have no move planned.",
                )
            },
        )
    return _Body(opens, figures, advice, detail)


def _moves_target(stage: Stage) -> Target:
    return Target("proposals", {"stage": stage.value, "type": "move_file"})


_CONTRADICTING = Target("proposals", {"decision": "approved", "has_conflict": True})


def _approve_figures(facts: Facts) -> tuple[Figure, ...]:
    never = "No simulation has been run yet."

    def proposals(
        key: str, label: str, value: int, target: Target, *, keeps_open: bool = True
    ) -> Figure:
        count = value if facts.simulated else None
        return _figure(key, label, "proposal", count, target, keeps_open=keeps_open, never=never)

    # Moves come from a preview, so they are known with no simulation.
    def moves(key: str, label: str, value: int, stage: Stage, *, keeps_open: bool = True) -> Figure:
        target = _moves_target(stage)
        return _figure(key, label, "proposal", value, target, keeps_open=keeps_open)

    return (
        proposals(
            "approved_conflicting",
            "Approved changes that contradict others",
            facts.approved_conflicting,
            _CONTRADICTING,
        ),
        proposals(
            Stage.READY_TO_APPROVE.value,
            "Proposals nothing stands in the way of",
            facts.ready_to_approve,
            stage_target(Stage.READY_TO_APPROVE),
        ),
        proposals(
            Stage.NEEDS_CHOICE.value,
            "Proposals that contradict each other",
            facts.needs_choice,
            stage_target(Stage.NEEDS_CHOICE),
        ),
        proposals(
            Stage.TO_CHECK.value,
            "Measured values to check",
            facts.to_check,
            stage_target(Stage.TO_CHECK),
        ),
        moves("moves_ready", "Moves you can approve", facts.moves_ready, Stage.READY_TO_APPROVE),
        proposals(
            Stage.HELD_UP.value,
            "Cannot go ahead yet",
            facts.held_up,
            stage_target(Stage.HELD_UP),
            keeps_open=False,
        ),
        moves(
            "moves_held_up",
            "Moves that cannot go ahead yet",
            facts.moves_held_up,
            Stage.HELD_UP,
            keeps_open=False,
        ),
    )


def _simulate(title: str, reason: str, count: int | None = None) -> NextStep:
    return NextStep("simulate", title, reason, count, Target("proposals"))


def _replan_moves(facts: Facts) -> NextStep | None:
    if not (count := facts.moves_lapsed):
        return None
    return NextStep(
        "replan_moves",
        _n(count, "Plan {n} move again", "Plan {n} moves again"),
        _n(count, "Something it rests on has changed.", "Something they rest on has changed."),
        count,
        Target("naming"),
    )


def _approve_moves(facts: Facts) -> NextStep | None:
    if not (count := facts.moves_ready):
        return None
    return NextStep(
        "approve_moves",
        _n(count, "Review {n} planned move", "Review {n} planned moves"),
        _n(count, "Nothing stands in its way.", "Nothing stands in their way."),
        count,
        _moves_target(Stage.READY_TO_APPROVE),
    )


def _since(facts: Facts) -> str:
    return ", and ".join(CHANGED_WORDS[key] for key in facts.changed)


def _approve_advice(facts: Facts) -> NextStep | None:
    """The rules of this stage; the first that matches."""
    if not facts.simulated:
        return (
            _replan_moves(facts)
            or _approve_moves(facts)
            or _simulate(
                "Run a simulation",
                "No changes have been proposed yet. "
                "The standard rules are ready to use, so there is nothing to set up.",
            )
        )
    #: These add to what there is to review rather than put it out of date.
    later = ("decisions", "measurements")
    if any(key not in later for key in facts.changed):
        return _simulate(
            "Simulate again",
            f"Since the last simulation, {_since(facts)}. Its proposals may be out of date.",
        )
    if count := facts.approved_conflicting:
        return NextStep(
            "settle",
            _n(count, "Settle {n} approved change", "Settle {n} approved changes"),
            _n(count, "Another proposal contradicts it.", "Other proposals contradict them.")
            + " No batch can be put together until you choose.",
            count,
            _CONTRADICTING,
        )
    if count := facts.ready_to_approve:
        return NextStep(
            "approve",
            _n(
                count,
                "Review {n} proposal you can approve",
                "Review {n} proposals you can approve together",
            ),
            _n(
                count,
                "What it rests on still holds, and nothing contradicts it.",
                "What they rest on still holds, and nothing contradicts them.",
            ),
            count,
            stage_target(Stage.READY_TO_APPROVE),
        )
    if count := facts.needs_choice:
        return NextStep(
            "choose",
            _n(
                count,
                "Decide on {n} contradicting proposal",
                "Choose between {n} contradicting proposals",
            ),
            _n(count, "It contradicts another proposal.", "They cannot all be approved."),
            count,
            stage_target(Stage.NEEDS_CHOICE),
        )
    if count := facts.to_check:
        return NextStep(
            "check_measured",
            _n(count, "Check {n} measured value", "Check {n} measured values"),
            "The tempo or key is less certain. Listen, then approve it or choose another.",
            count,
            stage_target(Stage.TO_CHECK),
        )
    if "measurements" in facts.changed:
        return _simulate(
            "Simulate again",
            f"Since the last simulation, {_since(facts)}. The proposals do not reflect it yet.",
        )
    if "decisions" in facts.changed:
        return _simulate(
            "Simulate again",
            "You have made review decisions since the last simulation, "
            "and the proposals do not reflect them yet.",
        )
    if count := facts.lapsed:
        return _simulate(
            "Simulate again",
            _n(
                count,
                "{n} proposal rests on something that has changed.",
                "{n} proposals rest on something that has changed.",
            ),
            count,
        )
    return _replan_moves(facts) or _approve_moves(facts)


def _approve(facts: Facts) -> _Body:
    advice = _approve_advice(facts)
    detail = None
    if not facts.simulated:
        detail = "A simulation is needed first: none has been run yet."
    elif facts.changed:
        detail = f"A simulation is needed first: since the last one, {_since(facts)}."
    elif advice is not None and advice.key in ("simulate", "replan_moves"):
        # No figure carries these, so the stage has to say how much is left.
        detail = f"{advice.title}. {advice.reason}"
    return _Body(Target("proposals"), _approve_figures(facts), advice, detail)


def _batch(facts: Facts) -> _Body:
    opens = Target("batch")
    free = facts.open_batch is None
    figures = [
        _figure(
            Stage.APPROVED_READY.value,
            "Approved changes",
            "proposal",
            facts.approved_ready,
            stage_target(Stage.APPROVED_READY),
            keeps_open=free,
        ),
        _figure(
            "moves_approved_ready",
            "Approved moves",
            "proposal",
            facts.moves_approved_ready,
            _moves_target(Stage.APPROVED_READY),
            keeps_open=free,
        ),
    ]
    size = facts.batch_operations
    advice = None
    if facts.open_batch == "draft":
        figures.append(_figure("draft_batch", "In your draft batch", "change", size, opens))
        advice = NextStep(
            "confirm_batch",
            "Review your draft batch",
            _n(
                size,
                "You put together a batch of {n} change and have not confirmed it.",
                "You put together a batch of {n} changes and have not confirmed it.",
            ),
            size,
            opens,
        )
    elif facts.open_batch == "confirmed":
        label = "In your confirmed batch"
        figure = _figure("confirmed_batch", label, "change", size, opens, keeps_open=False)
        figures.append(figure)
    elif count := facts.approved_ready + facts.moves_approved_ready:
        advice = NextStep(
            "batch",
            _n(
                count,
                "Put together a batch of {n} approved change",
                "Put together a batch of {n} approved changes",
            ),
            _n(
                count,
                "It is approved, and nothing is holding it up.",
                "They are approved, and nothing is holding them up.",
            ),
            count,
            opens,
        )
    return _Body(opens, tuple(figures), advice)


_BODIES: Final = {
    "scan": _scan,
    "duplicates": _duplicates,
    "musicbrainz": _musicbrainz,
    "acoustid": _acoustid,
    "tidy": _tidy,
    "covers": _covers,
    "tempo_key": _tempo_key,
    "naming": _naming,
    "approve": _approve,
    "batch": _batch,
}


# -- what a stage waits for ------------------------------------------------

#: What a stage waits for, and the advice where the owner can see to it.
_Held = tuple[WaitingFor, NextStep | None]
_SETTINGS = Target("settings")


def _turn_on(name: str) -> _Held:
    advice = NextStep(
        "turn_on",
        f"Turn on {name}",
        f"{name[0].upper()}{name[1:]} is off. Turn it on in Settings, or skip this stage.",
        opens=_SETTINGS,
    )
    return WaitingFor(None, f"you to turn on {name}", True), advice


def _set_up(what: str, reason: str) -> _Held:
    advice = NextStep("turn_on", "Set up AcoustID", reason, opens=_SETTINGS)
    return WaitingFor(None, what, True), advice


def _cannot_act(stage: str | None, what: str) -> _Held:
    return WaitingFor(stage, what, False), None


def _waiting(key: str, facts: Facts) -> _Held | None:
    if key == "scan":
        return None
    if not facts.scan_completed:
        return _cannot_act("scan", "the first scan")
    if not facts.eligible_files:
        return _cannot_act("scan", "music files this release can read")
    if key == "musicbrainz" and not facts.musicbrainz_on:
        return _turn_on("MusicBrainz")
    if key == "acoustid":
        return _acoustid_waiting(facts)
    if key == "covers":
        if not facts.covers_on:
            return _turn_on("the Cover Art Archive")
        if not sum(facts.covers.values()):
            return _cannot_act("tidy", "an album to be chosen for a track")
    if key == "tempo_key" and not facts.decoder:
        return _cannot_act(None, "the program that reads audio")
    if (
        key == "batch"
        and facts.open_batch is None
        and not facts.approved_ready + facts.moves_approved_ready
    ):
        return _cannot_act("approve", "approved changes")
    return None


def _acoustid_waiting(facts: Facts) -> _Held | None:
    # Nothing done about AcoustID helps while MusicBrainz is skipped.
    if "musicbrainz" in facts.skipped:
        return _cannot_act("musicbrainz", "MusicBrainz, which you have skipped")
    if missing := facts.acoustid_missing:
        names = " and ".join(missing)
        word = "setting" if len(missing) == 1 else "settings"
        return _set_up(
            f"the {word} {names}", f"AcoustID needs the {word} {names}. Or skip this stage."
        )
    if not facts.acoustid_on:
        return _turn_on("AcoustID")
    if facts.acoustid_refused:
        return _set_up(
            "AcoustID to accept your keys",
            "AcoustID refused your keys. Check them, or skip this stage.",
        )
    if not facts.analysed:
        return _cannot_act("duplicates", "the duplicate check")
    if not facts.musicbrainz_on or not facts.looked_up:
        return _cannot_act("musicbrainz", "MusicBrainz to look your tracks up")
    return None


# -- the list, and the step read from it -----------------------------------


def stages(facts: Facts) -> list[JourneyStage]:
    """Every stage in order, each in exactly one state."""
    busy = {stage for kind, stage, _name in _BUSY if kind in facts.busy}
    found = []
    for key, number, label in _STAGES:
        body = _BODIES[key](facts)
        held = _waiting(key, facts)
        waiting = advice = None
        opens = body.opens
        if key in facts.skipped:
            state = StageState.SKIPPED
        elif key in busy or key in facts.working:
            state = StageState.WORKING
        elif held is not None:
            state = StageState.WAITING
            waiting, advice = held
            if advice is not None and advice.opens is not None:
                opens = advice.opens
        elif body.advice is not None:
            state = StageState.LEFT
            advice = body.advice
        else:
            state = StageState.DONE

        # A skipped stage, or one the scan holds back, has nothing counted for it.
        unscanned = key != "scan" and not (facts.scan_completed and facts.eligible_files)
        figures: tuple[Figure, ...] = ()
        detail = None
        if state is not StageState.SKIPPED and not unscanned:
            figures, detail = body.figures, body.detail
            if state is StageState.WORKING:
                figures = tuple(_in_progress(figure) for figure in figures)
        found.append(
            JourneyStage(
                key=key,
                step=number,
                label=label,
                state=state,
                can_skip=key in SKIPPABLE,
                waiting_for=waiting,
                detail=detail,
                opens=opens,
                figures=figures,
                advice=None if advice is None else replace(advice, stage=key),
            )
        )
    return found


def _in_progress(figure: Figure) -> Figure:
    return replace(figure, state="in_progress", detail="This is being worked out now.")


def _wait(name: str, stage: str) -> NextStep:
    return NextStep(
        "wait",
        f"Wait for the {name} to finish",
        "It is running or about to start, and may change what needs doing. "
        "You can carry on with anything else meanwhile.",
        opens=Target("jobs"),
        stage=stage,
    )


def next_step(listed: list[JourneyStage], facts: Facts) -> NextStep:
    """The one step ``listed``, which is ``stages(facts)``, points at."""
    for kind, stage, name in _BUSY:
        if kind in facts.busy:
            return _wait(name, stage)
    for entry in listed:
        if entry.advice is not None:
            return entry.advice
    for entry in listed:
        if entry.state is StageState.WORKING:
            return _wait(_WORKING_NAMES.get(entry.key, "job"), entry.key)
    if facts.scan_completed and not facts.eligible_files:
        return NextStep(
            "nothing",
            "Nothing to do yet",
            "The last scan found no music files this release can read.",
        )
    if facts.open_batch == "confirmed":
        size = facts.batch_operations
        confirmed = _n(
            size,
            "Your batch of {n} change is confirmed.",
            "Your batch of {n} changes is confirmed.",
        )
        return NextStep(
            "nothing",
            "Nothing more to do for now",
            f"{confirmed} TrackLedger cannot carry out changes yet.",
            size,
        )
    return NextStep(
        "nothing",
        "Nothing more to do for now",
        "There is nothing further this release can recommend.",
    )
