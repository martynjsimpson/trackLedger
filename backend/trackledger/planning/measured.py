"""Proposals from what was measured in the audio: only for a field nothing else answers
(ADR-0103). Pure.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from trackledger.analysis.declines import same
from trackledger.measurement.states import FIELDS
from trackledger.measurement.tempo_key import tempo_value
from trackledger.persistence.planning import ActionBasis, EvidenceClass
from trackledger.planning import portable
from trackledger.planning.answers import action_for, describe_file, present_value
from trackledger.planning.canonical import digest

if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence
    from uuid import UUID

    from trackledger.persistence.measurement import AudioAnalysis
    from trackledger.planning.answers import Answers
    from trackledger.planning.proposal import ProposedAction

__all__ = ["measured_proposals"]

_TO_CHECK = {
    "tempo": "It could also be half or double this.",
    "key": "TrackLedger's two readings of the key differ.",
}


def measured_proposals(
    answers: Answers,
    proposals: Sequence[ProposedAction],
    readings: Mapping[str, AudioAnalysis],
    *,
    library_id: UUID,
    policy_id: UUID,
    fields: Collection[str],
    declined: Collection[tuple[str, str]] = (),
) -> tuple[list[ProposedAction], list[str]]:
    """``(proposals, held reason codes)`` for one file.

    ``readings`` holds current-method ``measured`` rows by measure, ``proposals``
    everything else this run proposes for the file, and ``fields`` those the
    metadata preference lets a blank be filled in.
    """
    filled = {change["field"] for proposal in proposals for change in proposal.changes}
    made: list[ProposedAction] = []
    held: list[str] = []
    for measure, field in FIELDS.items():
        row = readings.get(measure)
        if (
            row is None
            or row.value is None
            or field not in fields
            or field in filled
            or field in answers.typed
            or field in answers.locked
            or present_value(answers, field) is not None
        ):
            continue
        value = tempo_value(float(row.value)) if measure == "tempo" else row.value
        if (field, same(field, value)) in declined:
            continue
        if not portable.fits(answers.relative_path, field, value, answers.versions):
            held.append("does_not_fit_format")
            continue
        sure = row.level == "clear"
        reasons = [
            {"code": "measured", "message": "Measured from the audio."},
            {"code": "fills_blank", "message": "The file has no value here."},
        ]
        if not sure:
            reasons.append({"code": f"{measure}_to_check", "message": _TO_CHECK[measure]})
        about = describe_file(answers)
        measurement: dict[str, Any] = {
            "measure": measure,
            "level": row.level,
            "algorithm": row.algorithm,
            "version": row.version,
            **row.detail,
        }
        made.append(
            action_for(
                answers,
                library_id,
                policy_id,
                facet=field,
                parameters={"fields": {field: value}},
                changes=[{"field": field, "before": None, "after": value}],
                evidence_class=EvidenceClass.MEASURED if sure else EvidenceClass.MEASURED_CHECK,
                # The method's version is left out: a new one that finds the same
                # value ends no approval.
                fingerprint=digest(
                    {
                        "revision_id": answers.revision_id,
                        "field": field,
                        "before": None,
                        "answer": {"kind": "measured", "value": value, "level": row.level},
                    }
                ),
                evidence={"target": about, "counterpart": about, "measured": measurement},
                reasons=reasons,
                basis=ActionBasis.POLICY,
            )
        )
    return made, held
