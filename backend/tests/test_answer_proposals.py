"""When one of the owner's answers about a file becomes a proposal (ADR-0060)."""

from __future__ import annotations

import uuid

import pytest

from trackledger.planning.answers import Answers, Match, MatchField, answer_proposals

_FILE, _REVISION, _LIBRARY, _POLICY = (uuid.uuid4() for _ in range(4))


def answers(present: str | None, *, typed: bool = False, replace: bool | None = None) -> Answers:
    match = None
    if replace is not None:
        fields = (MatchField("title", "New", replace),)
        match = Match("musicbrainz", str(uuid.uuid4()), "New", "A", "https://x", fields)
    return Answers(
        _FILE,
        _REVISION,
        "a.mp3",
        {"title": present},
        {"title": "New"} if typed else {},
        frozenset(),
        match,
    )


def proposed(given: Answers, *, being_removed: bool = False) -> list[tuple[str | None, str]]:
    found, _held = answer_proposals(
        given, library_id=_LIBRARY, policy_id=_POLICY, being_removed=being_removed
    )
    return [(c["before"], c["after"]) for action in found for c in action.changes]


@pytest.mark.parametrize(
    ("present", "typed", "replace", "expected"),
    [
        (None, True, None, [(None, "New")]),
        ("  ", False, False, [(None, "New")]),
        ("New", True, None, []),
        ("New", False, True, []),
        ("Old", True, None, [("Old", "New")]),
        ("Old", False, False, []),
        ("Old", False, True, [("Old", "New")]),
    ],
)
def test_only_a_blank_or_a_chosen_replacement_is_proposed(
    present: str | None, typed: bool, replace: bool | None, expected: list[tuple[str | None, str]]
) -> None:
    assert proposed(answers(present, typed=typed, replace=replace)) == expected


def test_a_match_proposes_nothing_for_a_copy_being_removed_but_a_typed_value_does() -> None:
    assert proposed(answers(None, replace=False), being_removed=True) == []
    assert proposed(answers(None, typed=True), being_removed=True) == [(None, "New")]
