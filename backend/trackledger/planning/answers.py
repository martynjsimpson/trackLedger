"""Proposals from the owner's answers about one file, as a pure function.

Their identity comes from the file, the field, its present value and the answer,
never from what is known about other copies (ADR-0060).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import UUID, uuid5

from trackledger.enrichment.albums import REASON_WORDS, agrees, unchanged
from trackledger.persistence.planning import ActionBasis, ActionType, EvidenceClass
from trackledger.planning.canonical import digest
from trackledger.planning.proposal import ACTION_NAMESPACE, EVALUATOR_VERSION, ProposedAction

__all__ = ["Answers", "Match", "MatchField", "Release", "answer_proposals"]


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
class Release:
    """A chosen release, with the recording it was chosen for (ADR-0068)."""

    provider: str
    recording_id: str
    release_id: str
    title: str
    credit: str
    url: str
    recording_title: str
    recording_credit: str
    recording_url: str
    #: The policy's reason, when the owner took its suggestion.
    reason: str | None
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
    release: Release | None = None


def answer_proposals(
    answers: Answers,
    *,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[tuple[str, str]] = (),
    release_already: Collection[frozenset[tuple[str, str]]] = (),
    being_removed: bool = False,
) -> tuple[list[ProposedAction], list[str]]:
    """``(proposals, held reason codes)`` for one file.

    ``already`` holds ``(field, value)`` for changes to this file proposed from
    copies, and ``release_already`` the whole of each of their release changes;
    the same change is not made twice.
    """
    proposals = [
        _proposal(answers, name, value, library_id, policy_id)
        for name, value in sorted(answers.typed.items())
        if _present(answers, name) != value and (name, value) not in already
    ]
    held: list[str] = []
    matched = []
    match = answers.match
    if match is not None:
        for chosen in match.fields:
            name, present = chosen.field, _present(answers, chosen.field)
            if name in answers.typed or name in answers.locked or present == chosen.value:
                continue
            if (present is None or chosen.replace) and (name, chosen.value) not in already:
                matched.append(
                    _proposal(answers, name, chosen.value, library_id, policy_id, (match, chosen))
                )
    if matched and being_removed:
        held.append("match_on_copy_to_remove")
        matched = []
    if answers.release is not None:
        proposal, codes = _release_proposal(
            answers, answers.release, library_id, policy_id, release_already
        )
        if proposal is not None and being_removed:
            proposal, codes = None, ["match_on_copy_to_remove"]
        matched += [] if proposal is None else [proposal]
        held += [code for code in codes if code not in held]
    return proposals + matched, held


def _release_proposal(
    answers: Answers,
    release: Release,
    library_id: UUID,
    policy_id: UUID,
    already: Collection[frozenset[tuple[str, str]]],
) -> tuple[ProposedAction | None, list[str]]:
    """One change for every value a chosen release would alter: whole or not at all."""
    changes: list[dict[str, Any]] = []
    codes = []
    for chosen in release.fields:
        name, present = chosen.field, _present(answers, chosen.field)
        if name in answers.typed:
            # What was typed has its own proposal, if it agrees.
            if not agrees(name, answers.typed[name], chosen.value):
                codes.append("typed_value_disagrees")
            continue
        if unchanged(name, present, chosen.value) or not (present is None or chosen.replace):
            continue
        if name in answers.locked:
            codes.append("field_locked")
        changes.append({"field": name, "before": _before(answers, name), "after": chosen.value})
    if codes:
        return None, sorted(set(codes))
    if not changes or frozenset((c["field"], c["after"]) for c in changes) in already:
        return None, []

    values = {c["field"]: c["after"] for c in changes}
    before = {c["field"]: c["before"] for c in changes}
    which = {
        "provider": release.provider,
        "recording_id": release.recording_id,
        "release_id": release.release_id,
    }
    answer: dict[str, Any] = {"kind": "album", **which, "values": values}
    described = _described(answers)
    reasons = [
        {
            "code": "chosen_release",
            "message": f"You chose this release: {release.title} by {release.credit}.",
        }
    ]
    if release.reason is not None:
        reasons.append({"code": release.reason, "message": REASON_WORDS[release.reason]})
    reasons.append(
        {"code": "fills_blank", "message": "The file has no value here."}
        if all(value is None for value in before.values())
        else {
            "code": "replaces_by_choice",
            "message": "You chose to replace values in the file.",
        }
    )
    evidence = {
        "target": described,
        "counterpart": described,
        "match": {
            "provider": release.provider,
            "recording_id": release.recording_id,
            "title": release.recording_title,
            "credit": release.recording_credit,
            "url": release.recording_url,
            "release": {
                "release_id": release.release_id,
                "title": release.title,
                "url": release.url,
            },
        },
    }
    fingerprint = digest({"revision_id": answers.revision_id, "before": before, "answer": answer})
    return (
        _action(
            answers,
            library_id,
            policy_id,
            facet="release",
            parameters={"fields": values, **which},
            changes=changes,
            evidence_class=EvidenceClass.METADATA_MATCH,
            fingerprint=fingerprint,
            evidence=evidence,
            reasons=reasons,
        ),
        [],
    )


def _present(answers: Answers, name: str) -> str | None:
    return (answers.tags.get(name) or "").strip() or None


def _before(answers: Answers, name: str) -> str | None:
    """The value as the file has it, or None for a blank one."""
    return None if _present(answers, name) is None else answers.tags[name]


def _described(answers: Answers) -> dict[str, str]:
    return {
        "file_id": str(answers.file_id),
        "revision_id": str(answers.revision_id),
        "path": answers.relative_path,
    }


def _proposal(
    answers: Answers,
    name: str,
    value: str,
    library_id: UUID,
    policy_id: UUID,
    accepted: tuple[Match, MatchField] | None = None,
) -> ProposedAction:
    """A typed value's proposal, or with ``accepted`` a match's."""
    before = _before(answers, name)
    parameters: dict[str, Any] = {"fields": {name: value}}
    described = _described(answers)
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
            if before is None
            else {
                "code": "replaces_by_choice",
                "message": "You chose to replace the value in the file.",
            },
        ]
    fingerprint = digest(
        {"revision_id": answers.revision_id, "field": name, "before": before, "answer": answer}
    )
    return _action(
        answers,
        library_id,
        policy_id,
        facet=name,
        parameters=parameters,
        changes=[{"field": name, "before": before, "after": value}],
        evidence_class=evidence_class,
        fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
    )


def _action(
    answers: Answers,
    library_id: UUID,
    policy_id: UUID,
    *,
    facet: str,
    parameters: dict[str, Any],
    changes: list[dict[str, Any]],
    evidence_class: EvidenceClass,
    fingerprint: str,
    evidence: dict[str, Any],
    reasons: list[dict[str, str]],
) -> ProposedAction:
    action_key = digest(
        {
            "identity": 1,
            "evaluator_version": EVALUATOR_VERSION,
            "library_id": library_id,
            "type": ActionType.SET_TAG_FIELDS.value,
            "facet": facet,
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
        facet=facet,
        target_file_id=answers.file_id,
        target_revision_id=answers.revision_id,
        counterpart_file_id=answers.file_id,
        counterpart_revision_id=answers.revision_id,
        parameters=parameters,
        changes=changes,
        basis=ActionBasis.OWNER.value,
        evidence_class=evidence_class.value,
        evidence_fingerprint=fingerprint,
        evidence=evidence,
        reasons=reasons,
        policy_ids=(policy_id,),
    )
