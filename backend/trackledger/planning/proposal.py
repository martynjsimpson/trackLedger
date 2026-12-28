"""What a proposal is, whether it was drawn from copies or from the owner's answers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Final
from uuid import UUID

__all__ = ["ACTION_NAMESPACE", "EVALUATOR_VERSION", "ProposedAction"]

#: Bump whenever code changes a conclusion without a rule change (ADR-0029).
EVALUATOR_VERSION: Final = "2"

#: Never change: every proposal id is derived under it.
ACTION_NAMESPACE: Final = UUID("5b0e6f1a-8c3d-4f7e-9a52-1d6c4e2b7a90")


@dataclass(frozen=True, slots=True)
class ProposedAction:
    id: UUID
    action_key: str
    type: str
    facet: str
    target_file_id: UUID
    target_revision_id: UUID
    counterpart_file_id: UUID
    counterpart_revision_id: UUID
    parameters: dict[str, Any]
    changes: list[dict[str, Any]]
    basis: str
    evidence_class: str
    evidence_fingerprint: str
    evidence: dict[str, Any]
    reasons: list[dict[str, str]]
    #: The rule-set versions that governed it.
    policy_ids: tuple[UUID, ...]
    #: Ids of proposals that must be decided, and completed, before this one.
    depends_on: tuple[UUID, ...] = ()
