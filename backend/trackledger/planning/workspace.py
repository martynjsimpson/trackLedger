"""The next step: the first rule that matches the facts, in a fixed order (ADR-0047).

Advice only. Nothing reads it back, and nothing is gated by it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from trackledger.planning.stages import Stage

__all__ = [
    "CHANGED_WORDS",
    "KEEPERS_TARGET",
    "PAIRS_TARGET",
    "Facts",
    "NextStep",
    "Target",
    "next_step",
    "stage_target",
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


@dataclass(frozen=True)
class Target:
    """A page and the filters it opens with."""

    page: str
    filters: dict[str, Any] = field(default_factory=dict)


def stage_target(stage: Stage) -> Target:
    return Target("proposals", {"stage": stage.value})


PAIRS_TARGET = Target("duplicates", {"tab": "candidates", "decision": "undecided"})
KEEPERS_TARGET = Target(
    "duplicates",
    {"tab": "groups", "decision_status": "undecided", "recommendation": "unresolved"},
)


@dataclass(frozen=True)
class Facts:
    #: "scan", "analysis" and "simulation": queued or running, with a live worker.
    busy: frozenset[str] = frozenset()
    scan_completed: bool = False
    eligible_files: int = 0
    analysed: bool = False
    not_compared: int = 0
    scan_changed_since_analysis: bool = False
    simulated: bool = False
    #: ``inputs_changed`` since the last completed simulation.
    changed: tuple[str, ...] = ()
    approved_conflicting: int = 0
    ready_to_approve: int = 0
    needs_choice: int = 0
    keepers: int = 0
    pairs: int = 0
    #: Measured values that are approved one at a time.
    to_check: int = 0
    lapsed: int = 0
    approved_ready: int = 0
    #: Moves are counted apart from the figures above (ADR-0095).
    moves_lapsed: int = 0
    moves_ready: int = 0
    moves_approved_ready: int = 0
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


def _n(count: int, one: str, many: str) -> str:
    """``one`` or ``many`` with ``{n}`` filled in."""
    return (one if count == 1 else many).format(n=f"{count:,}")


def _analyse(reason: str, count: int | None = None) -> NextStep:
    return NextStep("analyse", "Check for duplicates", reason, count, Target("duplicates"))


def _replan_moves(facts: Facts) -> NextStep | None:
    if count := facts.moves_lapsed:
        return NextStep(
            "replan_moves",
            _n(count, "Plan {n} move again", "Plan {n} moves again"),
            _n(
                count,
                "Something it rests on has changed.",
                "Something they rest on has changed.",
            ),
            count,
            Target("naming"),
        )
    return None


def _approve_moves(facts: Facts) -> NextStep | None:
    if count := facts.moves_ready:
        return NextStep(
            "approve_moves",
            _n(count, "Review {n} planned move", "Review {n} planned moves"),
            _n(count, "Nothing stands in its way.", "Nothing stands in their way."),
            count,
            Target("proposals", {"stage": Stage.READY_TO_APPROVE.value, "type": "move_file"}),
        )
    return None


def _batch(facts: Facts) -> NextStep | None:
    """Put a batch together, or deal with the one that is open."""
    if (count := facts.approved_ready + facts.moves_approved_ready) and facts.open_batch is None:
        return NextStep(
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
            Target("batch"),
        )
    size = facts.batch_operations
    if facts.open_batch == "draft":
        return NextStep(
            "confirm_batch",
            "Review your draft batch",
            _n(
                size,
                "You put together a batch of {n} change and have not confirmed it.",
                "You put together a batch of {n} changes and have not confirmed it.",
            ),
            size,
            Target("batch"),
        )
    if facts.open_batch == "confirmed":
        return NextStep(
            "nothing",
            "Nothing more to do for now",
            _n(
                size,
                "Your batch of {n} change is confirmed.",
                "Your batch of {n} changes is confirmed.",
            )
            + " TrackLedger cannot carry out changes yet.",
            size,
        )
    return None


def next_step(facts: Facts) -> NextStep:
    for kind, name in (
        ("scan", "scan"),
        ("analysis", "duplicate check"),
        ("simulation", "simulation"),
    ):
        if kind in facts.busy:
            return NextStep(
                "wait",
                f"Wait for the {name} to finish",
                "It is running or about to start, and may change what needs doing. "
                "You can carry on with anything else meanwhile.",
                opens=Target("jobs"),
            )
    if not facts.scan_completed:
        return NextStep(
            "scan",
            "Scan your library",
            "No scan has finished yet, so TrackLedger does not know what is in it.",
        )
    if not facts.eligible_files:
        return NextStep(
            "nothing",
            "Nothing to do yet",
            "The last scan found no music files this release can read.",
        )
    if not facts.analysed:
        count = facts.eligible_files
        return _analyse(
            _n(
                count,
                "{n} file has never been checked for duplicates.",
                "{n} files have never been checked for duplicates.",
            ),
            count,
        )
    if facts.not_compared:
        return _analyse(
            _n(
                facts.not_compared,
                "{n} file has not been checked for duplicates yet.",
                "{n} files have not been checked for duplicates yet.",
            ),
            facts.not_compared,
        )
    if facts.scan_changed_since_analysis:
        return _analyse("A scan has found added, changed or missing files since the last check.")

    def simulate(title: str, reason: str, count: int | None = None) -> NextStep:
        return NextStep("simulate", title, reason, count, Target("proposals"))

    if not facts.simulated:
        # Moves come from a preview, so there can be some before any simulation.
        if facts.moves_lapsed or facts.moves_ready or facts.moves_approved_ready:
            step = _replan_moves(facts) or _approve_moves(facts) or _batch(facts)
            if step is not None:
                return step
        return simulate(
            "Run a simulation",
            "The library has been checked, but no changes have been proposed yet. "
            "The standard rules are ready to use, so there is nothing to set up.",
        )
    #: These add to what there is to review rather than put it out of date.
    later = ("decisions", "measurements")
    behind = [key for key in facts.changed if key not in later]
    if behind:
        words = ", and ".join(CHANGED_WORDS[key] for key in facts.changed)
        return simulate(
            "Simulate again",
            f"Since the last simulation, {words}. Its proposals may be out of date.",
        )

    if count := facts.approved_conflicting:
        return NextStep(
            "settle",
            _n(count, "Settle {n} approved change", "Settle {n} approved changes"),
            _n(
                count,
                "Another proposal contradicts it.",
                "Other proposals contradict them.",
            )
            + " No batch can be put together until you choose.",
            count,
            Target("proposals", {"decision": "approved", "has_conflict": True}),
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
    if count := facts.keepers:
        return NextStep(
            "keepers",
            _n(
                count,
                "Choose which copy to keep in {n} group",
                "Choose which copy to keep in {n} groups",
            ),
            "The rules could not tell which copy is best.",
            count,
            KEEPERS_TARGET,
        )
    if count := facts.pairs:
        return NextStep(
            "compare",
            _n(count, "Compare {n} possible duplicate", "Compare {n} possible duplicates"),
            _n(
                count,
                "It may be the same recording, and only you can decide.",
                "They may be the same recording, and only you can decide.",
            ),
            count,
            PAIRS_TARGET,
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
        words = ", and ".join(CHANGED_WORDS[key] for key in facts.changed)
        return simulate(
            "Simulate again",
            f"Since the last simulation, {words}. The proposals do not reflect it yet.",
        )
    if "decisions" in facts.changed:
        return simulate(
            "Simulate again",
            "You have made review decisions since the last simulation, "
            "and the proposals do not reflect them yet.",
        )
    if count := facts.lapsed:
        return simulate(
            "Simulate again",
            _n(
                count,
                "{n} proposal rests on something that has changed.",
                "{n} proposals rest on something that has changed.",
            ),
            count,
        )
    if step := _replan_moves(facts) or _approve_moves(facts) or _batch(facts):
        return step
    return NextStep(
        "nothing",
        "Nothing more to do for now",
        "There is nothing further this release can recommend.",
    )
