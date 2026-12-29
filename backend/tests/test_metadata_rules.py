"""What a rule may say, and what the owner may paste to search by hand."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from trackledger.enrichment import manual, rules
from trackledger.enrichment.answers import AnswerRefusedError

_ID = "4447a8b7-439c-434e-9937-34231d4eb7cd"


@pytest.mark.parametrize(
    "text",
    [
        _ID,
        f"  {_ID.upper()}  ",
        f"https://musicbrainz.org/recording/{_ID}",
        f"http://beta.musicbrainz.org/recording/{_ID}/fingerprints?x=1",
        f"https://MusicBrainz.org/recording/{_ID} (live)",
        f"musicbrainz.org/recording/{_ID}.",
    ],
)
def test_only_the_id_is_taken_from_what_is_pasted(text: str) -> None:
    assert manual.read_recording(text) == _ID


@pytest.mark.parametrize(
    ("text", "code"),
    [
        (f"https://musicbrainz.org/release/{_ID}", "not_a_recording"),
        (f"https://musicbrainz.org/release-group/{_ID}", "not_a_recording"),
        (f"https://example.org/recording/{_ID}", "invalid_recording"),
        ("Titanium", "invalid_recording"),
        ("", "invalid_recording"),
    ],
)
def test_anything_else_pasted_is_refused(text: str, code: str) -> None:
    with pytest.raises(AnswerRefusedError) as refused:
        manual.read_recording(text)
    assert refused.value.code == code


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("artist", "That link is for an artist."),
        ("work", "That link is for a work."),
        ("ws", "That is not a recording link."),
    ],
)
def test_a_link_to_something_else_says_what(path: str, message: str) -> None:
    with pytest.raises(AnswerRefusedError) as refused:
        manual.read_recording(f"https://musicbrainz.org/{path}/{_ID}")
    assert str(refused.value).startswith(message)


@pytest.mark.parametrize(
    ("kind", "settings"),
    [
        ("accept_match", {"strengths": ["partly"], "respell": []}),
        ("accept_match", {"strengths": [], "respell": []}),
        ("accept_match", {"strengths": ["agrees"], "respell": ["album"]}),
        ("accept_album", {"strengths": ["agrees"]}),
        ("keep_value", {"field": "nothing"}),
    ],
)
def test_a_rule_that_says_too_much_is_refused(kind: str, settings: dict[str, Any]) -> None:
    with pytest.raises(rules.RuleRefusedError):
        rules.checked_spec(kind, None, settings)


def test_a_kept_field_is_kept_inside_its_folder_only() -> None:
    spec = rules.checked_spec("keep_value", "House/Deep", {"field": "genre"})
    kept = [rules.Rule(uuid.uuid4(), uuid.uuid4(), "Keep", spec, None)]  # type: ignore[arg-type]

    assert rules.kept_fields(kept, "house/deep/a.mp3") == {"genre"}
    assert rules.kept_fields(kept, "House/Deeper/a.mp3") == set()
    assert rules.kept_fields(kept, "House/a.mp3") == set()
