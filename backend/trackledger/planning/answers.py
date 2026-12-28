"""Proposals from the owner's answers about one file, as a pure function.

Their identity comes from the file, the field, its present value and the answer,
never from what is known about other copies (ADR-0060).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from trackledger.persistence.planning import ActionBasis, ActionType, EvidenceClass
from trackledger.planning.canonical import digest
from trackledger.planning.proposal import ACTION_NAMESPACE, EVALUATOR_VERSION, ProposedAction

__all__ = ["Answers", "Match", "MatchField", "answer_proposals"]


@dataclass(frozen=True, slots=True)
class MatchField:
    field: str
    value: str
    #: Whether the owner chose to replace a value that is already there.
    replace: bool


@dataclass(frozen=True, slots=True)
class Match:
    provider: str
    recording_id: str
    title: str
    credit: str
    url: str
    fields: tuple[MatchField, ...]


@dataclass(frozen=True, slots=True)
class Answers:
    """What counts now of the owner's answers about one file."""

    file_id: UUID
    revision_id: UUID
    relative_path: str
    #: The current revision's observed tags.
    tags: Mapping[str, str | None]
    typed: Mapping[str, str]
    locked: frozenset[str]
    match: Match | None


def answer_proposals(
    answers: Answers,
    *,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[tuple[str, str]] = (),
    being_removed: bool = False,
) -> tuple[list[ProposedAction], list[str]]:
    """``(proposals, held reason codes)`` for one file.

    ``already`` holds ``(field, value)`` for changes to this file proposed from
    copies; the same change is not made twice.
    """
    proposals = [
        _proposal(answers, name, value, library_id, policy_id)
        for name, value in sorted(answers.typed.items())
        if _present(answers, name) != value and (name, value) not in already
    ]
    held: list[str] = []
    match = answers.match
    if match is None:
        return proposals, held
    matched = []
    for chosen in match.fields:
        name, present = chosen.field, _present(answers, chosen.field)
        if name in answers.typed or name in answers.locked or present == chosen.value:
            continue
        if (present is None or chosen.replace) and (name, chosen.value) not in already:
            matched.append(
                _proposal(answers, name, chosen.value, library_id, policy_id, (match, chosen))
            )
    if matched and being_removed:
        return proposals, ["match_on_copy_to_remove"]
    return proposals + matched, held


def _present(answers: Answers, name: str) -> str | None:
    return (answers.tags.get(name) or "").strip() or None


def _proposal(
    answers: Answers,
    name: str,
    value: str,
    library_id: UUID,
    policy_id: UUID,
    accepted: tuple[Match, MatchField] | None = None,
) -> ProposedAction:
    """A typed value's proposal, or with ``accepted`` a match's."""
    blank = _present(answers, name) is None
    before = None if blank else answers.tags[name]
    parameters: dict[str, Any] = {"fields": {name: value}}
    described = {
        "file_id": str(answers.file_id),
        "revision_id": str(answers.revision_id),
        "path": answers.relative_path,
    }
    evidence: dict[str, Any] = {"target": described, "counterpart": described}
    if accepted is None:
        evidence_class = EvidenceClass.OWNER_TYPED
        answer: dict[str, Any] = {"kind": "value", "value": value}
        reasons = [{"code": "owner_typed", "message": "You typed this value."}]
    else:
        match, chosen = accepted
        evidence_class = EvidenceClass.METADATA_MATCH
        which = {"provider": match.provider, "recording_id": match.recording_id}
        answer = {"kind": "match", **which, "value": value, "replace": chosen.replace}
        parameters |= which
        evidence["match"] = which | {
            "title": match.title,
            "credit": match.credit,
            "url": match.url,
        }
        reasons = [
            {
                "code": "accepted_match",
                "message": (
                    f"You accepted this MusicBrainz recording: {match.title} by {match.credit}."
                ),
            },
            {"code": "fills_blank", "message": "The file has no value here."}
            if blank
            else {
                "code": "replaces_by_choice",
                "message": "You chose to replace the value in the file.",
            },
        ]
    fingerprint = digest(
        {"revision_id": answers.revision_id, "field": name, "before": before, "answer": answer}
    )
    action_key = digest(
        {
            "identity": 1,
            "evaluator_version": EVALUATOR_VERSION,
            "library_id": library_id,
            "type": ActionType.SET_TAG_FIELDS.value,
            "facet": name,
            "target_file_id": answers.file_id,
            "target_revision_id": answers.revision_id,
            "parameters": parameters,
            "policies": [str(policy_id)],
            "evidence_fingerprint": fingerprint,
        }
    )
    return ProposedAction(
        id=uuid5(ACTION_NAMESPACE, action_key),
        action_key=action_key,
        type=ActionType.SET_TAG_FIELDS.value,
        facet=name,
        target_file_id=answers.file_id,
        target_revision_id=answers.revision_id,
        counterpart_file_id=answers.file_id,
        counterpart_revision_id=answers.revision_id,
        parameters=parameters,
        changes=[{"field": name, "before": before, "after": value}],
        basis=ActionBasis.OWNER.value,
        evidence_class=evidence_class.value,
        evidence_fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
        policy_ids=(policy_id,),
    )
