"""The path preview renderer: tag values must never shape the folders it names."""

from __future__ import annotations

import pytest

from trackledger.planning.paths import PathTemplate, preview_path

TEMPLATE = PathTemplate("{artist}/{title}")


@pytest.mark.parametrize(
    ("artist", "folder"),
    [("AC/DC", "AC_DC"), ("..\\..", ".._.."), ("A\x00B\nC", "A_B_C")],
)
def test_a_tag_value_cannot_add_a_folder_or_a_control_character(artist: str, folder: str) -> None:
    preview = preview_path(TEMPLATE, "x/y.flac", {"artist": artist, "title": "T"})

    assert preview.path == f"{folder}/T.flac"


@pytest.mark.parametrize(
    ("pattern", "artist"),
    [
        ("{artist}/{title}", ".."),
        ("{artist}/{title}", "."),
        ("/{title}", "A"),
        ("{artist.__class__}", "A"),
        ("{artist!r}", "A"),
        ("{artist", "A"),
    ],
)
def test_a_path_that_could_escape_or_a_field_that_is_not_allowed_is_refused(
    pattern: str, artist: str
) -> None:
    with pytest.raises(ValueError, match=r"path|field"):
        preview_path(PathTemplate(pattern), "y.mp3", {"artist": artist, "title": "T"})


@pytest.mark.parametrize("artist", [None, "", "  "])
def test_a_missing_value_gives_no_path_and_is_named(artist: str | None) -> None:
    preview = preview_path(TEMPLATE, "y.mp3", {"artist": artist, "title": "T"})

    assert (preview.path, preview.missing) == (None, ("artist",))
