"""The suggested next step: one case per rule, and the order between them (ADR-0047)."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from trackledger.planning.workspace import KEEPERS_TARGET, PAIRS_TARGET, Facts, Target, next_step

#: Everything measured and nothing left to do: each case changes only what its rule reads.
DONE = Facts(scan_completed=True, eligible_files=10, analysed=True, simulated=True)

PROPOSALS = Target("proposals")


@pytest.mark.parametrize(
    ("changes", "key", "count", "opens", "because"),
    [
        ({"busy": frozenset({"scan"})}, "wait", None, Target("jobs"), "running or about to"),
        ({"busy": frozenset({"analysis"})}, "wait", None, Target("jobs"), "running or about to"),
        ({"busy": frozenset({"simulation"})}, "wait", None, Target("jobs"), "running or about to"),
        ({"scan_completed": False}, "scan", None, None, "No scan has finished"),
        ({"eligible_files": 0}, "nothing", None, None, "no music files"),
        ({"analysed": False}, "analyse", 10, Target("duplicates"), "10 files have never"),
        ({"not_compared": 1}, "analyse", 1, Target("duplicates"), "1 file has not been"),
        (
            {"scan_changed_since_analysis": True},
            "analyse",
            None,
            Target("duplicates"),
            "since the last check",
        ),
        ({"simulated": False}, "simulate", None, PROPOSALS, "no changes have been proposed"),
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
            {"needs_choice": 2, "keepers": 3},
            "choose",
            2,
            Target("proposals", {"stage": "needs_choice"}),
            "cannot all be approved",
        ),
        ({"keepers": 3, "pairs": 4}, "keepers", 3, KEEPERS_TARGET, "which copy is best"),
        # Review comes before simulating again for decisions alone.
        (
            {"pairs": 4, "changed": ("decisions",), "lapsed": 1, "approved_ready": 1},
            "compare",
            4,
            PAIRS_TARGET,
            "only you can decide",
        ),
        ({"changed": ("decisions",), "lapsed": 1}, "simulate", None, PROPOSALS, "do not reflect"),
        (
            {"lapsed": 5, "approved_ready": 1},
            "simulate",
            5,
            PROPOSALS,
            "something that has changed",
        ),
        ({"approved_ready": 6}, "batch", 6, Target("batch"), "nothing is holding them up"),
        (
            {"approved_ready": 6, "open_batch": "draft", "batch_operations": 6},
            "confirm_batch",
            6,
            Target("batch"),
            "have not confirmed it",
        ),
        (
            {"approved_ready": 6, "open_batch": "confirmed", "batch_operations": 6},
            "nothing",
            6,
            None,
            "cannot carry out changes yet",
        ),
        ({}, "nothing", None, None, "nothing further"),
    ],
)
def test_the_first_matching_rule_wins_and_says_why(
    changes: dict[str, Any], key: str, count: int | None, opens: Target | None, because: str
) -> None:
    step = next_step(replace(DONE, **changes))

    assert (step.key, step.count, step.opens) == (key, count, opens)
    assert because in step.reason
