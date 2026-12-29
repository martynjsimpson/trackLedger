"""Appending and loading rule-set versions.

The migration task writes here, and the API appends what the owner saves: the naming
template and the credit format (ADR-0049, ADR-0075). The worker cannot write.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import IntegrityError

from trackledger.logging import get_logger
from trackledger.persistence.planning import Policy, PolicyKind
from trackledger.planning.canonical import digest
from trackledger.planning.rules import default_rules, validate_rules

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.orm import Session

    from trackledger.config import Settings
    from trackledger.persistence.catalogue import Library

__all__ = [
    "PolicyError",
    "TemplateChangedError",
    "append_policy_version",
    "current_policies",
    "ensure_policies",
    "load_current",
    "save_template",
]

_logger = get_logger(__name__)


class PolicyError(RuntimeError):
    """A rule set is missing or does not match its stored hash."""


class TemplateChangedError(RuntimeError):
    """The saved template or other rule set is not the version the owner was editing."""


@dataclass(frozen=True, slots=True)
class LoadedPolicy:
    id: UUID
    kind: PolicyKind
    version: int
    rules_hash: str
    rules: dict[str, Any]


def current_policies(session: Session, library_id: UUID) -> dict[PolicyKind, Policy]:
    """The highest version of each kind that has one."""
    rows = session.execute(
        select(Policy)
        .where(Policy.library_id == library_id)
        .ext(distinct_on(Policy.kind))
        .order_by(Policy.kind, Policy.version.desc())
    ).scalars()
    return {PolicyKind(row.kind): row for row in rows}


def append_policy_version(
    session: Session, library_id: UUID, kind: PolicyKind, rules: dict[str, Any], *, source: str
) -> Policy:
    """Append a version, or return the current one if the rules are unchanged."""
    validate_rules(kind, rules)
    rules_hash = digest(rules)
    current = current_policies(session, library_id).get(kind)
    if current is not None and current.rules_hash == rules_hash:
        return current
    row = Policy(
        library_id=library_id,
        kind=kind.value,
        version=current.version + 1 if current is not None else 1,
        rules=rules,
        rules_hash=rules_hash,
        source=source,
    )
    session.add(row)
    session.flush()
    _logger.info("policy_version_appended", kind=kind.value, version=row.version, source=source)
    return row


def save_template(
    session: Session,
    library_id: UUID,
    rules: dict[str, Any],
    expected_version: int,
    *,
    kind: PolicyKind = PolicyKind.PATH_NAMING,
) -> Policy:
    """Append a version the owner saved: the naming template, or with ``kind`` another.

    Raises:
        TemplateChangedError: Another version has been saved since ``expected_version``.
    """
    current = current_policies(session, library_id).get(kind)
    if current is None or current.version != expected_version:
        raise TemplateChangedError
    try:
        return append_policy_version(session, library_id, kind, rules, source="owner")
    except IntegrityError as exc:
        # The unique version: someone else appended between the read and the insert.
        raise TemplateChangedError from exc


def ensure_policies(session: Session, library: Library, settings: Settings) -> None:
    """Seed version 1, and follow configuration for the keeper values it owns.

    A release that ships different defaults appends nothing: that would
    invalidate proposals on upgrade (PLAN-09).
    """
    current = current_policies(session, library.id)
    for kind in PolicyKind:
        existing = current.get(kind)
        if existing is None:
            append_policy_version(
                session, library.id, kind, default_rules(kind, settings), source="default"
            )
        elif kind is PolicyKind.KEEPER_RANKING:
            configured = {
                "lossy_floor_bps": settings.keeper_lossy_floor_bps,
                "path_preferences": settings.keeper_path_preference_list,
            }
            if any(existing.rules.get(key) != value for key, value in configured.items()):
                append_policy_version(
                    session,
                    library.id,
                    kind,
                    {**existing.rules, **configured},
                    source="configuration",
                )


def load_current(session: Session, library_id: UUID) -> dict[PolicyKind, LoadedPolicy]:
    """Every kind's current version, verified.

    The hash check is what protects a single-role deployment, where nothing in
    the database stops a row being edited.
    """
    current = current_policies(session, library_id)
    loaded: dict[PolicyKind, LoadedPolicy] = {}
    for kind in PolicyKind:
        row = current.get(kind)
        if row is None:
            raise PolicyError(
                f"No {kind.value} rule set exists. Run 'trackledger migrate' to seed it."
            )
        if digest(row.rules) != row.rules_hash:
            raise PolicyError(
                f"The {kind.value} rule set version {row.version} does not match its stored "
                "hash, so it has been altered and cannot be trusted."
            )
        validate_rules(kind, row.rules)
        loaded[kind] = LoadedPolicy(row.id, kind, row.version, row.rules_hash, row.rules)
    return loaded
