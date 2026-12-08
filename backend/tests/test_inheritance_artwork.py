"""Artwork inheritance: only into an empty keeper, and the largest image wins.

The path is exercised through the API elsewhere, against groups where the keeper
and its sibling each have one cover. This is the shape that was missing: a keeper
with no cover, and a sibling with two of different sizes.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

from trackledger.analysis.inheritance import ARTWORK_FIELD, _suggest_artwork


def _copy(path: str) -> Any:
    return SimpleNamespace(file_id=uuid4(), revision_id=uuid4(), relative_path=path)


def _image(sha: str, width: int | None, height: int | None) -> dict[str, Any]:
    return {"sha256": sha, "width": width, "height": height}


def _suggest(keeper: Any, others: list[Any], artwork: dict[UUID, list[dict[str, Any]]]) -> Any:
    return _suggest_artwork(keeper, others, artwork)


def test_the_larger_of_two_images_on_one_sibling_is_suggested() -> None:
    keeper, sibling = _copy("keeper.flac"), _copy("sibling.mp3")
    artwork = {sibling.revision_id: [_image("small", 100, 100), _image("large", 1000, 1000)]}

    suggestion = _suggest(keeper, [sibling], artwork)

    assert suggestion is not None
    assert suggestion.field == ARTWORK_FIELD
    assert suggestion.asset_sha256 == "large"
    assert suggestion.source_file_id == sibling.file_id
    assert suggestion.conflict is False
    assert "1000x1000" in suggestion.rationale


def test_the_larger_image_wins_across_siblings_too() -> None:
    keeper, first, second = _copy("k.flac"), _copy("a.mp3"), _copy("b.mp3")
    artwork = {
        first.revision_id: [_image("medium", 500, 500)],
        second.revision_id: [_image("big", 900, 900), _image("tiny", 50, 50)],
    }

    suggestion = _suggest(keeper, [first, second], artwork)

    assert suggestion is not None
    assert suggestion.asset_sha256 == "big"
    assert suggestion.source_file_id == second.file_id


def test_a_keeper_that_already_has_a_cover_is_never_offered_another() -> None:
    keeper, sibling = _copy("k.flac"), _copy("s.mp3")
    artwork = {
        keeper.revision_id: [_image("mine", 10, 10)],
        sibling.revision_id: [_image("huge", 5000, 5000)],
    }
    assert _suggest(keeper, [sibling], artwork) is None


def test_nothing_is_suggested_when_no_copy_has_a_cover() -> None:
    assert _suggest(_copy("k.flac"), [_copy("s.mp3")], {}) is None


def test_an_image_with_undeclared_dimensions_is_still_offered_and_says_so() -> None:
    keeper, sibling = _copy("k.flac"), _copy("s.mp3")
    suggestion = _suggest(keeper, [sibling], {sibling.revision_id: [_image("odd", None, None)]})
    assert suggestion is not None
    assert "undeclared dimensions" in suggestion.rationale


def test_a_declared_image_beats_one_with_undeclared_dimensions() -> None:
    keeper, sibling = _copy("k.flac"), _copy("s.mp3")
    artwork = {sibling.revision_id: [_image("odd", None, None), _image("known", 200, 200)]}
    suggestion = _suggest(keeper, [sibling], artwork)
    assert suggestion is not None
    assert suggestion.asset_sha256 == "known"
