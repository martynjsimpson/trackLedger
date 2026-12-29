"""The shape of each rule set. Strict: an unknown key is an error (ADR-0030)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from trackledger.persistence.planning import PolicyKind
from trackledger.planning.naming import ENGINE, FILENAME_PRESETS, FOLDER_PRESETS, Problem

if TYPE_CHECKING:
    from trackledger.config import Settings

__all__ = [
    "RECORDING_FIELDS",
    "RELEASE_FIELDS",
    "RULE_MODELS",
    "CreditFormat",
    "DuplicateEligibility",
    "KeeperRanking",
    "MetadataPreference",
    "PathNaming",
    "PathTemplateRules",
    "default_rules",
    "default_template",
    "template_rules",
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


class CreditFormat(_Rules):
    """Whether featured artists and versions are tidied (ADR-0075)."""

    mode: Literal["feat_in_title", "keep"]
    engine: Literal[1] = 1


class PathNaming(_Rules):
    mode: Literal["preserve"]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    pattern: str = Field(default="", max_length=500)


class _Folder(_Part):
    preset: Literal["flat", "artist", "alphabetical_artist", "artist_album", "custom"]


class _Filename(_Part):
    preset: Literal["artist_title", "number_title", "number_artist_title", "custom"]


_Fallback = Annotated[str, StringConstraints(max_length=100)]


class _Fallbacks(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    artist: _Fallback = "Unknown Artist"
    album: _Fallback = "Unknown Album"
    year: _Fallback = "Unknown Year"
    genre: _Fallback = "Unknown Genre"


class PathTemplateRules(_Rules):
    """A naming template. What its patterns may say is checked by ``naming.Template``."""

    mode: Literal["template"]
    engine: Literal[1] = ENGINE
    folder: _Folder
    filename: _Filename
    track_digits: int = Field(default=2, ge=1, le=4)
    replacement: Literal["_", "-", " ", ""] = "_"
    articles: list[Annotated[str, StringConstraints(min_length=1, max_length=20)]] = Field(
        default_factory=lambda: ["The"], max_length=10
    )
    article_style: Literal["keep", "move_to_end"] = "keep"
    max_name_bytes: int = Field(default=255, ge=64, le=255)
    fallbacks: _Fallbacks = Field(default_factory=_Fallbacks)


RULE_MODELS: dict[PolicyKind, type[_Rules]] = {
    PolicyKind.DUPLICATE_ELIGIBILITY: DuplicateEligibility,
    PolicyKind.KEEPER_RANKING: KeeperRanking,
    PolicyKind.METADATA_PREFERENCE: MetadataPreference,
    PolicyKind.PATH_NAMING: PathNaming,
    PolicyKind.CREDIT_FORMAT: CreditFormat,
}


def validate_rules(kind: PolicyKind, rules: dict[str, Any]) -> _Rules:
    if kind is PolicyKind.PATH_NAMING and rules.get("mode") == "template":
        return PathTemplateRules.model_validate(rules)
    return RULE_MODELS[kind].model_validate(rules)


def template_rules(raw: dict[str, Any]) -> tuple[dict[str, Any] | None, list[Problem]]:
    """A template as it would be stored, with preset patterns filled in, or its problems."""
    try:
        parsed = PathTemplateRules.model_validate(raw)
    except ValidationError as exc:
        return None, [
            Problem(
                ".".join(str(part) for part in error["loc"]) or "template",
                "invalid_value",
                f"{error['msg']}.",
            )
            for error in exc.errors()
        ]
    rules = parsed.model_dump(by_alias=True)
    for part, presets in (("folder", FOLDER_PRESETS), ("filename", FILENAME_PRESETS)):
        chosen = rules[part]["preset"]
        if chosen != "custom":
            rules[part]["pattern"] = presets[chosen][1]
    return rules, []


def default_template() -> dict[str, Any]:
    """What the editor starts from before a template has been saved."""
    rules, _ = template_rules(
        {
            "schema": 1,
            "mode": "template",
            "folder": {"preset": "artist"},
            "filename": {"preset": "artist_title"},
        }
    )
    assert rules is not None  # noqa: S101
    return rules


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
        case PolicyKind.CREDIT_FORMAT:
            return {"schema": 1, "mode": "feat_in_title", "engine": 1}
