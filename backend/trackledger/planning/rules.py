"""The shape of each rule set. Strict: an unknown key is an error (ADR-0030)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from trackledger.persistence.planning import PolicyKind

if TYPE_CHECKING:
    from trackledger.config import Settings

__all__ = [
    "RECORDING_FIELDS",
    "RELEASE_FIELDS",
    "RULE_MODELS",
    "DuplicateEligibility",
    "KeeperRanking",
    "MetadataPreference",
    "PathNaming",
    "default_rules",
    "validate_rules",
]

RECORDING_FIELDS = ("artist", "title", "genre", "bpm", "musical_key", "comment")
RELEASE_FIELDS = ("album", "album_artist", "year", "track_number", "disc_number")


class _Rules(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)

    schema_: Literal[1] = Field(default=1, alias="schema")


class DuplicateEligibility(_Rules):
    relations: list[Literal["bytes", "payload", "decoded"]]
    owner_confirmed_pairs: bool
    rule_accepted_pairs: bool


class KeeperRanking(_Rules):
    #: Names the order implemented by ``recommend_keeper``; it is not configurable.
    ranking: Literal["quality-first-v1"]
    lossy_floor_bps: int = Field(ge=0)
    path_preferences: list[str]


class MetadataPreference(_Rules):
    mode: Literal["fill_blanks"]
    recording_fields: list[Literal["artist", "title", "genre", "bpm", "musical_key", "comment"]]
    release_fields: list[Literal["album", "album_artist", "year", "track_number", "disc_number"]]
    artwork: Literal["fill_when_absent"]
    artwork_choice: Literal["front-cover-then-largest-v1"]
    max_competing_values: int = Field(ge=1)


class PathNaming(_Rules):
    mode: Literal["preserve"]


RULE_MODELS: dict[PolicyKind, type[_Rules]] = {
    PolicyKind.DUPLICATE_ELIGIBILITY: DuplicateEligibility,
    PolicyKind.KEEPER_RANKING: KeeperRanking,
    PolicyKind.METADATA_PREFERENCE: MetadataPreference,
    PolicyKind.PATH_NAMING: PathNaming,
}


def validate_rules(kind: PolicyKind, rules: dict[str, Any]) -> _Rules:
    return RULE_MODELS[kind].model_validate(rules)


def default_rules(kind: PolicyKind, settings: Settings) -> dict[str, Any]:
    """Version 1. Keeper ranking carries the two deployment-configured values."""
    match kind:
        case PolicyKind.DUPLICATE_ELIGIBILITY:
            return {
                "schema": 1,
                "relations": ["bytes", "payload", "decoded"],
                "owner_confirmed_pairs": True,
                "rule_accepted_pairs": False,
            }
        case PolicyKind.KEEPER_RANKING:
            return {
                "schema": 1,
                "ranking": "quality-first-v1",
                "lossy_floor_bps": settings.keeper_lossy_floor_bps,
                "path_preferences": settings.keeper_path_preference_list,
            }
        case PolicyKind.METADATA_PREFERENCE:
            return {
                "schema": 1,
                "mode": "fill_blanks",
                "recording_fields": list(RECORDING_FIELDS),
                "release_fields": list(RELEASE_FIELDS),
                "artwork": "fill_when_absent",
                "artwork_choice": "front-cover-then-largest-v1",
                "max_competing_values": 5,
            }
        case PolicyKind.PATH_NAMING:
            return {"schema": 1, "mode": "preserve"}
