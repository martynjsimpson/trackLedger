"""The clean-up stages and the next step read from them, with no database (ADR-0111)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from trackledger.planning.workspace import (
    KEEPERS_TARGET,
    PAIRS_TARGET,
    SKIPPABLE,
    STAGE_KEYS,
    Facts,
    JourneyStage,
    NextStep,
    StageState,
    Target,
    WaitingFor,
    next_step,
    stages,
)

#: Everything looked at and nothing left: each case changes only what its rule reads.
DONE = Facts(
    scan_completed=True,
    catalogue_files=10,
    eligible_files=10,
    analysed=True,
    musicbrainz_on=True,
    acoustid_on=True,
    covers_on=True,
    looked_up=True,
    covers={"answered": 10},
    previewed=True,
    simulated=True,
    open_batch="confirmed",
    batch_operations=2,
)

PROPOSALS = Target("proposals")
SETTINGS = Target("settings")

#: Where each stage leads, whatever its state.
OPENS = {
    "scan": Target("catalogue"),
    "duplicates": Target("duplicates"),
    "musicbrainz": Target("metadata", {"tab": "matches"}),
    "acoustid": Target("metadata", {"tab": "matches", "sound": "to_ask"}),
    "tidy": Target("metadata", {"tab": "albums"}),
    "covers": Target("metadata", {"tab": "covers"}),
    "tempo_key": Target("metadata", {"tab": "audio"}),
    "naming": Target("naming"),
    "approve": Target("proposals"),
    "batch": Target("batch"),
}


def listed(**changes: Any) -> dict[str, JourneyStage]:
    return {stage.key: stage for stage in stages(replace(DONE, **changes))}


def step(**changes: Any) -> NextStep:
    facts = replace(DONE, **changes)
    return next_step(stages(facts), facts)


def test_the_stages_come_in_the_decided_order_and_only_four_can_be_skipped() -> None:
    found = stages(DONE)

    assert [(s.key, s.step, s.can_skip) for s in found] == [
        ("scan", 1, False),
        ("duplicates", 2, False),
        ("musicbrainz", 3, True),
        ("acoustid", 3, True),
        ("tidy", 4, False),
        ("covers", 5, True),
        ("tempo_key", 5, True),
        ("naming", 6, False),
        ("approve", 7, False),
        ("batch", 8, False),
    ]
    assert frozenset({"musicbrainz", "acoustid", "covers", "tempo_key"}) == SKIPPABLE
    assert {s.state for s in found} == {StageState.DONE}
    assert step().key == "nothing"
    assert step().stage is None


#: One case for each figure that keeps a stage open: ``(stage, facts, step key)``.
LEFT: list[tuple[str, dict[str, Any], str]] = [
    ("scan", {"scan_completed": False}, "scan"),
    ("duplicates", {"analysed": False}, "analyse"),
    ("duplicates", {"not_compared": 1}, "analyse"),
    ("duplicates", {"scan_changed_since_analysis": True}, "analyse"),
    ("duplicates", {"keepers": 1}, "keepers"),
    ("duplicates", {"pairs": 1}, "compare"),
    ("musicbrainz", {"lookups": {"needs_another_look": 1}}, "review_matches"),
    ("musicbrainz", {"lookups": {"not_looked_up": 1}}, "look_up"),
    ("musicbrainz", {"lookups": {"out_of_date": 1}}, "look_up"),
    ("musicbrainz", {"lookups": {"matched": 1}}, "review_matches"),
    ("musicbrainz", {"lookups": {"ambiguous": 1}}, "review_matches"),
    ("acoustid", {"to_ask": 1}, "ask_by_sound"),
    ("tidy", {"albums": {"needs_another_look": 1}}, "tidy_albums"),
    ("tidy", {"albums": {"clear": 1}}, "tidy_albums"),
    ("tidy", {"albums": {"review": 1}}, "tidy_albums"),
    ("tidy", {"albums": {"to_find": 1}}, "tidy_albums"),
    ("tidy", {"albums": {"out_of_date": 1}}, "tidy_albums"),
    ("tidy", {"simulated": False}, "simulate"),
    ("tidy", {"artists": {"several_spellings": 1}}, "tidy_artists"),
    ("tidy", {"artists": {"new_spelling": 1}}, "tidy_artists"),
    ("tidy", {"problems": {"placeholder": 1}}, "tidy_problems"),
    ("tidy", {"problems": {"malformed": 1}}, "tidy_problems"),
    ("tidy", {"problems": {"conflicting": 1}}, "tidy_problems"),
    ("tidy", {"problems": {"credit": 1}}, "tidy_problems"),
    ("covers", {"covers": {"needs_another_look": 1}}, "covers"),
    ("covers", {"covers": {"to_find": 1}}, "covers"),
    ("covers", {"covers": {"ready": 1}}, "covers"),
    ("tempo_key", {"audio": {"not_measured": 1}}, "measure"),
    ("naming", {"previewed": False}, "preview_names"),
    ("naming", {"preview_behind": True}, "preview_names"),
    ("naming", {"moves_to_plan": 1}, "plan_moves"),
    ("approve", {"ready_to_approve": 1}, "approve"),
    ("batch", {"open_batch": None, "approved_ready": 1}, "batch"),
    ("batch", {"open_batch": None, "moves_approved_ready": 1}, "batch"),
    ("batch", {"open_batch": "draft"}, "confirm_batch"),
]


@pytest.mark.parametrize(("stage", "changes", "key"), LEFT)
def test_what_is_left_keeps_its_stage_open_and_is_the_next_step(
    stage: str, changes: dict[str, Any], key: str
) -> None:
    found = listed(**changes)[stage]

    assert found.state is StageState.LEFT
    assert found.waiting_for is None
    assert found.advice is not None
    assert (found.advice.key, found.advice.stage) == (key, stage)
    if stage != "scan":  # an unscanned library holds everything else back
        assert step(**changes) == found.advice


@pytest.mark.parametrize(
    ("stage", "changes"),
    [
        ("duplicates", {"suggested_keepers": 5}),
        ("musicbrainz", {"lookups": {"unmatched": 5, "accepted": 2, "none_right": 1}}),
        ("tidy", {"albums": {"unresolved": 5, "chosen": 2, "has_album": 1}}),
        ("tidy", {"problems": {"spelled": 5}}),
        ("covers", {"covers": {"failed": 2, "not_found": 2, "copy_offers": 2}}),
        ("tempo_key", {"audio": {"failed": 2, "unknown": 2}}),
        ("naming", {"clashes": 5}),
        ("approve", {"held_up": 5, "moves_held_up": 5}),
        ("batch", {"approved_ready": 5}),
    ],
)
def test_figures_shown_apart_do_not_keep_a_stage_open(stage: str, changes: dict[str, Any]) -> None:
    found = listed(**changes)[stage]

    assert found.state is StageState.DONE
    assert any(figure.count and not figure.keeps_open for figure in found.figures)
    assert step(**changes).key == "nothing"


@pytest.mark.parametrize("changes", [{"musicbrainz_on": False}, {"skipped": {"musicbrainz"}}])
def test_albums_that_cannot_be_looked_for_do_not_keep_tidying_open(
    changes: dict[str, Any],
) -> None:
    albums = {"to_find": 3, "out_of_date": 2}

    assert listed(albums=albums, **changes)["tidy"].state is StageState.DONE


def test_what_was_never_looked_at_is_null_and_not_done() -> None:
    found = listed(analysed=False, simulated=False, previewed=False, scan_completed=True)
    never = {
        "duplicates": ["not_compared", "keepers", "pairs", "suggested_keepers"],
        "tidy": [
            "several_spellings",
            "new_spelling",
            "problem_placeholder",
            "problem_malformed",
            "problem_conflicting",
            "problem_credit",
            "problem_spelled",
        ],
        "naming": ["moves_to_plan", "clashes"],
        "approve": ["approved_conflicting", "ready_to_approve", "needs_choice", "held_up"],
    }

    for stage, keys in never.items():
        figures = {figure.key: figure for figure in found[stage].figures}
        assert found[stage].state is StageState.LEFT, stage
        for key in keys:
            figure = figures[key]
            assert (figure.state, figure.count, figure.opens) == ("not_analysed", None, None), key

    (files,) = listed(scan_completed=False)["scan"].figures
    assert (files.state, files.count) == ("not_analysed", None)


@pytest.mark.parametrize(
    ("changes", "what"),
    [
        ({"scan_completed": False}, "the first scan"),
        ({"eligible_files": 0}, "music files this release can read"),
    ],
)
def test_nothing_after_the_scan_can_be_acted_on_until_there_is_music(
    changes: dict[str, Any], what: str
) -> None:
    found = listed(**changes)

    for key in STAGE_KEYS[1:]:
        assert found[key].state is StageState.WAITING, key
        assert found[key].waiting_for == WaitingFor("scan", what, False), key
        assert found[key].figures == (), key


@pytest.mark.parametrize(
    ("stage", "changes", "waiting"),
    [
        ("musicbrainz", {"musicbrainz_on": False}, (None, "you to turn on MusicBrainz", True)),
        (
            "covers",
            {"covers_on": False},
            (None, "you to turn on the Cover Art Archive", True),
        ),
        ("covers", {"covers": {}}, ("tidy", "an album to be chosen for a track", False)),
        ("tempo_key", {"decoder": False}, (None, "the program that reads audio", False)),
        ("batch", {"open_batch": None}, ("approve", "approved changes", False)),
    ],
)
def test_a_waiting_stage_names_what_it_waits_for_and_keeps_its_figures(
    stage: str, changes: dict[str, Any], waiting: tuple[str | None, str, bool]
) -> None:
    found = listed(**changes)[stage]

    assert found.state is StageState.WAITING
    assert found.waiting_for == WaitingFor(*waiting)
    assert found.figures


#: Every reason AcoustID waits, most fundamental first. Each case keeps all the later ones.
_ACOUSTID: list[tuple[dict[str, Any], str | None, str, bool]] = [
    ({"skipped": {"musicbrainz"}}, "musicbrainz", "MusicBrainz, which you have skipped", False),
    (
        {"acoustid_missing": ("ACOUSTID_API_KEY",)},
        None,
        "the setting ACOUSTID_API_KEY",
        True,
    ),
    ({"acoustid_on": False}, None, "you to turn on AcoustID", True),
    ({"acoustid_refused": True}, None, "AcoustID to accept your keys", True),
    ({"analysed": False}, "duplicates", "a check for duplicates", False),
    ({"looked_up": False}, "musicbrainz", "MusicBrainz to look your tracks up", False),
]


@pytest.mark.parametrize("position", range(len(_ACOUSTID)))
def test_acoustid_names_the_most_fundamental_thing_it_waits_for(position: int) -> None:
    changes: dict[str, Any] = {}
    for later, *_ in _ACOUSTID[position:]:
        changes |= later
    _first, stage, what, can_act = _ACOUSTID[position]

    found = listed(**changes)["acoustid"]

    assert found.state is StageState.WAITING
    assert found.waiting_for == WaitingFor(stage, what, can_act)


def test_acoustid_without_keys_names_each_missing_setting() -> None:
    found = listed(acoustid_missing=("ONE", "TWO"))["acoustid"]

    assert found.waiting_for is not None
    assert found.waiting_for.what == "the settings ONE and TWO"


def test_acoustid_needs_the_duplicate_check_but_no_chosen_keepers() -> None:
    found = listed(keepers=3, pairs=4, to_ask=2)["acoustid"]

    assert found.state is StageState.LEFT
    assert found.detail is not None
    assert "check for duplicates" in found.detail
    assert "Keepers need not" in found.detail


@pytest.mark.parametrize(
    "changes",
    [
        {"musicbrainz_on": False},
        {"covers_on": False},
        {"acoustid_on": False},
        {"acoustid_missing": ("ACOUSTID_API_KEY",)},
        {"acoustid_refused": True},
    ],
)
def test_what_the_owner_can_turn_on_is_the_next_step_and_leads_to_settings(
    changes: dict[str, Any],
) -> None:
    advised = step(**changes)

    assert (advised.key, advised.opens) == ("turn_on", SETTINGS)
    assert advised.stage is not None
    assert listed(**changes)[advised.stage].opens == OPENS[advised.stage]


@pytest.mark.parametrize(
    "changes",
    [
        {},
        {"scan_completed": False},
        {"analysed": False, "simulated": False, "previewed": False},
        {
            "musicbrainz_on": False,
            "acoustid_on": False,
            "covers_on": False,
            "decoder": False,
            "open_batch": None,
        },
        {"acoustid_missing": ("ACOUSTID_API_KEY",), "covers": {}},
        {"acoustid_refused": True, "open_batch": "draft"},
        {"working": frozenset(STAGE_KEYS)},
        {"skipped": SKIPPABLE},
    ],
)
def test_a_stage_opens_its_own_place_whatever_its_state(changes: dict[str, Any]) -> None:
    assert {key: stage.opens for key, stage in listed(**changes).items()} == OPENS


@pytest.mark.parametrize("key", sorted(SKIPPABLE))
def test_a_skipped_stage_counts_nothing_and_is_passed_over(key: str) -> None:
    changes: dict[str, Any] = {
        "skipped": frozenset({key}),
        "lookups": {"matched": 1},
        "to_ask": 1,
        "covers": {"ready": 1},
        "audio": {"not_measured": 1},
    }

    found = listed(**changes)[key]

    assert (found.state, found.figures, found.waiting_for) == (StageState.SKIPPED, (), None)
    assert found.advice is None
    assert step(**changes).stage != key


@pytest.mark.parametrize("key", [k for k in STAGE_KEYS if k != "scan"])
def test_a_stage_with_a_job_is_working_and_its_counts_are_not_offered_as_settled(key: str) -> None:
    facts: dict[str, Any] = {"working": frozenset({key}), "approved_ready": 1}

    found = listed(**facts)[key]

    assert found.state is StageState.WORKING
    assert found.figures
    assert {figure.state for figure in found.figures} == {"in_progress"}


def test_skipped_outranks_working() -> None:
    both = listed(skipped=frozenset({"covers"}), working=frozenset({"covers"}))

    assert both["covers"].state is StageState.SKIPPED


@pytest.mark.parametrize(
    ("operation", "stage"),
    [("scan", "scan"), ("analysis", "duplicates"), ("simulation", "approve")],
)
def test_a_busy_scan_check_or_simulation_means_wait_whatever_else_is_open(
    operation: str, stage: str
) -> None:
    changes: dict[str, Any] = {"busy": frozenset({operation}), "lookups": {"matched": 3}}

    advised = step(**changes)
    found = listed(**changes)

    assert (advised.key, advised.stage, advised.opens) == ("wait", stage, Target("jobs"))
    assert found[stage].state is StageState.WORKING
    assert found["musicbrainz"].state is StageState.LEFT


@pytest.mark.parametrize("working", ["musicbrainz", "tidy", "covers", "tempo_key", "naming"])
def test_a_long_run_is_waited_for_only_when_nothing_else_is_open(working: str) -> None:
    running: dict[str, Any] = {"working": frozenset({working})}

    assert (step(**running).key, step(**running).stage) == ("wait", working)

    other = step(**running, ready_to_approve=2)
    assert (other.key, other.stage) == ("approve", "approve")


def test_the_next_step_passes_over_what_the_owner_cannot_act_on() -> None:
    advised = step(decoder=False, covers={}, moves_to_plan=1)

    assert (advised.key, advised.stage) == ("plan_moves", "naming")


#: Something open at each stage after the scan, none of it hiding another stage.
_OPEN: list[tuple[str, dict[str, Any]]] = [
    ("duplicates", {"pairs": 1}),
    ("musicbrainz", {"lookups": {"matched": 1}}),
    ("acoustid", {"to_ask": 1}),
    ("tidy", {"albums": {"clear": 1}}),
    ("covers", {"covers": {"ready": 1}}),
    ("tempo_key", {"audio": {"not_measured": 1}}),
    ("naming", {"moves_to_plan": 1}),
    ("approve", {"ready_to_approve": 1}),
    ("batch", {"open_batch": None, "approved_ready": 1}),
]


@pytest.mark.parametrize("position", range(len(_OPEN)))
def test_the_first_open_stage_in_order_wins(position: int) -> None:
    changes: dict[str, Any] = {}
    for _stage, later in _OPEN[position:]:
        changes |= later

    assert step(**changes).stage == _OPEN[position][0]


@pytest.mark.parametrize(
    ("changes", "key", "count", "opens", "because"),
    [
        (
            {"changed": ("scan", "decisions"), "ready_to_approve": 3},
            "simulate",
            None,
            PROPOSALS,
            "a scan found changed files, and you made or withdrew review decisions",
        ),
        (
            {"approved_conflicting": 2, "ready_to_approve": 3},
            "settle",
            2,
            Target("proposals", {"decision": "approved", "has_conflict": True}),
            "contradict them",
        ),
        (
            {"ready_to_approve": 1, "needs_choice": 2},
            "approve",
            1,
            Target("proposals", {"stage": "ready_to_approve"}),
            "nothing contradicts it",
        ),
        (
            {"needs_choice": 2, "to_check": 3},
            "choose",
            2,
            Target("proposals", {"stage": "needs_choice"}),
            "cannot all be approved",
        ),
        (
            {"to_check": 3, "changed": ("measurements",)},
            "check_measured",
            3,
            Target("proposals", {"stage": "to_check"}),
            "less certain",
        ),
        ({"changed": ("measurements",), "lapsed": 1}, "simulate", None, PROPOSALS, "was measured"),
        ({"changed": ("decisions",), "lapsed": 1}, "simulate", None, PROPOSALS, "do not reflect"),
        ({"lapsed": 5, "moves_ready": 1}, "simulate", 5, PROPOSALS, "something that has changed"),
        (
            {"moves_lapsed": 1, "moves_ready": 2},
            "replan_moves",
            1,
            Target("naming"),
            "has changed",
        ),
        (
            {"moves_ready": 2000},
            "approve_moves",
            2000,
            Target("proposals", {"stage": "ready_to_approve", "type": "move_file"}),
            "Nothing stands in their way",
        ),
    ],
)
def test_the_approve_stage_takes_the_first_of_its_rules(
    changes: dict[str, Any], key: str, count: int | None, opens: Target, because: str
) -> None:
    advised = step(**changes)

    assert (advised.key, advised.stage) == (key, "approve")
    assert (advised.count, advised.opens) == (count, opens)
    assert because in advised.reason


@pytest.mark.parametrize(
    "changes",
    [{"changed": ("scan",)}, {"changed": ("decisions",)}, {"lapsed": 2}, {"moves_lapsed": 2}],
)
def test_a_stale_simulation_or_plan_is_said_on_the_approve_stage(
    changes: dict[str, Any],
) -> None:
    found = listed(**changes)

    assert found["approve"].state is StageState.LEFT
    assert found["approve"].detail
    assert found["naming"].state is StageState.DONE


def test_tag_problems_still_lead_when_the_simulation_is_behind_and_say_so() -> None:
    advised = step(problems={"credit": 2}, changed=("decisions",))

    assert (advised.key, advised.stage) == ("tidy_problems", "tidy")
    assert "from the last simulation" in advised.reason


def test_stages_that_read_a_simulation_say_that_none_has_run() -> None:
    found = listed(simulated=False)

    assert "No simulation" in (found["tidy"].detail or "")
    assert "none has been run" in (found["approve"].detail or "")


def test_a_batch_counts_both_kinds_of_change_and_each_duplicate_step_opens_its_list() -> None:
    batch = step(open_batch=None, approved_ready=1, moves_approved_ready=2)

    assert (batch.count, batch.opens) == (3, Target("batch"))
    assert step(keepers=1, pairs=1).opens == KEEPERS_TARGET
    assert step(pairs=1).opens == PAIRS_TARGET


def test_an_empty_library_has_nothing_to_advise() -> None:
    advised = step(eligible_files=0, catalogue_files=0)

    assert (advised.key, advised.stage) == ("nothing", None)
    assert "no music files" in advised.reason
