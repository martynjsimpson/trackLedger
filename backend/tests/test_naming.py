"""The naming engine: what a template does to a file's tags (ADR-0050). No database."""

from __future__ import annotations

import os
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pytest

from trackledger.planning import naming
from trackledger.planning.rules import default_template, template_rules


def build(folder: str | None = None, filename: str | None = None, **options: Any) -> dict[str, Any]:
    """A complete rule set. A preset key, or a custom pattern when it is not one."""
    raw = default_template()
    for part, chosen, presets in (
        ("folder", folder, naming.FOLDER_PRESETS),
        ("filename", filename, naming.FILENAME_PRESETS),
    ):
        if chosen is not None:
            raw[part] = (
                {"preset": chosen} if chosen in presets else {"preset": "custom", "pattern": chosen}
            )
    rules, problems = template_rules({**raw, **options})
    assert rules is not None, problems
    return rules


def template(
    folder: str | None = None,
    filename: str | None = None,
    reserved: tuple[str, ...] = (),
    **options: Any,
) -> naming.Template:
    return naming.Template(build(folder, filename, **options), reserved)


@pytest.mark.parametrize(
    "tags",
    [
        {"artist": "Artist feat. Guest", "title": "Title (Version)"},
        {"artist": "Artist (ft. Guest)", "title": "Title (Version)"},
        {"artist": "Artist", "title": "Title (feat. Guest) (Version)"},
        {"artist": "Artist", "title": "Title feat. Guest (Version)"},
        {"artist": "Artist featuring Guest", "title": "Title [feat. Guest] [Version]"},
    ],
    ids=["artist", "bracketed-artist", "title", "unbracketed-title", "both"],
)
def test_the_prd_example_comes_out_the_same_however_the_guest_is_tagged(
    tags: dict[str, str],
) -> None:
    rendered = template().render("in/a.mp3", tags)

    assert rendered.path == "Artist/Artist - Title (feat. Guest) (Version).mp3"


FULL = {
    "artist": "The Band feat. Guest",
    "album_artist": "The Band",
    "title": "Song (Live)",
    "album": "Record",
    "track_number": "3/12",
    "disc_number": "2/2",
}


@pytest.mark.parametrize(
    ("folder", "filename", "expected"),
    [
        ("flat", "artist_title", "The Band - Song (feat. Guest) (Live).mp3"),
        ("artist", "number_title", "The Band/2-03 - Song (feat. Guest) (Live).mp3"),
        (
            "alphabetical_artist",
            "number_artist_title",
            "B/The Band/2-03 - The Band - Song (feat. Guest) (Live).mp3",
        ),
        ("artist_album", "number_title", "The Band/Record/2-03 - Song (feat. Guest) (Live).mp3"),
    ],
)
def test_each_preset_renders_its_shape(folder: str, filename: str, expected: str) -> None:
    assert template(folder, filename).render("in/a.mp3", FULL).path == expected


@pytest.mark.parametrize(
    ("folder", "filename", "tags", "path", "fallbacks"),
    [
        ("artist", None, {}, "Unknown Artist/Unknown Artist - T.mp3", ("artist",)),
        (
            "artist_album",
            "{title}",
            {"artist": "A"},
            "A/Unknown Album/T.mp3",
            ("album",),
        ),
        ("{year}/{genre}", "{title}", {}, "Unknown Year/Unknown Genre/T.mp3", ("year", "genre")),
        (
            "{initial}",
            "{title}",
            {},
            "U/T.mp3",
            ("artist",),
        ),
    ],
    ids=["artist", "album", "year-and-genre", "initial"],
)
def test_a_missing_value_uses_its_fallback_and_says_so(
    folder: str,
    filename: str | None,
    tags: dict[str, str],
    path: str,
    fallbacks: tuple[str, ...],
) -> None:
    rendered = template(folder, filename).render("in/a.mp3", {"title": "T", **tags})

    assert (rendered.path, rendered.fallbacks) == (path, fallbacks)


def test_the_configured_fallback_is_the_one_used() -> None:
    fallbacks = {"artist": "Nobody", "album": "Loose", "year": "0000", "genre": "Other"}
    rendered = template("{artist}/{album}/{year}/{genre}", "{title}", fallbacks=fallbacks).render(
        "a.mp3", {"title": "T"}
    )

    assert rendered.path == "Nobody/Loose/0000/Other/T.mp3"


@pytest.mark.parametrize("title", [None, "", "  "])
def test_a_file_without_a_title_stays_where_it_is(title: str | None) -> None:
    rendered = template().render("in/a.mp3", {"artist": "A", "title": title})

    assert (rendered.status, rendered.path) == ("no_title", None)


@pytest.mark.parametrize(
    ("tags", "options", "path", "left_out"),
    [
        ({"title": "A Feat of Strength"}, {}, "A Feat of Strength", ("number",)),
        ({"title": "Song Ft. Bob"}, {}, "Song Ft. Bob", ("number",)),
        ({"title": "T", "track_number": "3/12", "disc_number": "2"}, {}, "2-03 - T", ()),
        ({"title": "T", "track_number": "3", "disc_number": "1/1"}, {}, "03 - T", ()),
        ({"title": "T", "track_number": "A1"}, {}, "A1 - T", ()),
        ({"title": "T", "track_number": "0"}, {}, "T", ("number",)),
        ({"title": "T", "track_number": "7"}, {"track_digits": 4}, "0007 - T", ()),
    ],
    ids=["feat-word", "ft-word", "disc", "only-disc", "vinyl", "zero", "digits"],
)
def test_numbers_and_ordinary_words_in_a_title(
    tags: dict[str, str], options: dict[str, Any], path: str, left_out: tuple[str, ...]
) -> None:
    rendered = template("flat", "number_title", **options).render("a.mp3", tags)

    assert (rendered.path, rendered.left_out) == (f"{path}.mp3", left_out)


@pytest.mark.parametrize(
    ("folder", "tags", "expected"),
    [
        # A tag value can never add a folder or climb out of one.
        ("{artist}", {"artist": "AC/DC"}, "AC_DC/T"),
        ("{artist}", {"artist": "..\\.."}, "_/T"),
        ("{artist}", {"artist": ".."}, "_/T"),
        ("{artist}", {"artist": "a/../../b"}, "a_.._.._b/T"),
        ("{artist}", {"artist": "A\x00B\nC"}, "A_B C/T"),
        ("{artist}", {"artist": 'a<b>c:d"e|f?g*h'}, "a_b_c_d_e_f_g_h/T"),
        ("{artist}", {"artist": "A\u200eB\u202e"}, "AB/T"),
        ("{artist}", {"artist": "...And You Will Know Us."}, "And You Will Know Us/T"),
        ("{artist}", {"artist": "CON"}, "CON_/T"),
        ("{artist}", {"artist": "aux.foo"}, "aux_.foo/T"),
        # Without a tag, a compilation's tracks go by its album artist, else scatter.
        ("{album_artist}", {"artist": "A", "album_artist": "Various"}, "Various/T"),
        ("{album_artist}", {"artist": "A feat. B"}, "A/T"),
        ("{initial}", {"artist": "Björk"}, "B/T"),
        ("{initial}", {"artist": "The Beatles"}, "B/T"),
        ("{initial}", {"artist": "2Pac"}, "0-9/T"),
        ("{initial}", {"artist": "!!!"}, "0-9/T"),
    ],
)
def test_awkward_tags_make_safe_folder_names(
    folder: str, tags: dict[str, str], expected: str
) -> None:
    rendered = template(folder, "{title}").render("a.mp3", {"title": "T", **tags})

    assert rendered.path == f"{expected}.mp3"


@pytest.mark.parametrize(("replacement", "name"), [("-", "AC-DC"), (" ", "AC DC"), ("", "ACDC")])
def test_the_replacement_for_refused_characters_is_the_owners(replacement: str, name: str) -> None:
    rendered = template("{artist}", "{title}", replacement=replacement).render(
        "a.mp3", {"artist": "AC/DC", "title": "T"}
    )

    assert rendered.path == f"{name}/T.mp3"


def test_an_article_moves_to_the_end_of_folder_names_only() -> None:
    rendered = template(article_style="move_to_end").render(
        "a.mp3", {"artist": "The Beatles", "title": "T"}
    )

    assert rendered.path == "Beatles, The/The Beatles - T.mp3"


@pytest.mark.parametrize(
    ("current", "name"),
    [("in/x.MP3", "T.MP3"), ("in/x.m4a", "T.m4a"), ("in/x.tar.Flac", "T.Flac")],
)
def test_the_extension_is_kept_exactly(current: str, name: str) -> None:
    assert template("flat", "{title}").render(current, {"title": "T"}).path == name


def test_output_is_composed_however_the_tag_was_stored() -> None:
    decomposed = unicodedata.normalize("NFD", "Beyoncé")

    rendered = template().render("a.mp3", {"artist": decomposed, "title": "T"})

    assert rendered.path == "Beyoncé/Beyoncé - T.mp3"


@pytest.mark.parametrize(
    "title",
    [
        "é" * 200,
        "x" + "\U0001f469\u200d\U0001f467" * 40,
        # Shortening must count the "_" that a Windows device name gains.
        "con." + "x" * 200,
    ],
    ids=["accents", "joined-emoji", "windows-name"],
)
def test_a_long_name_is_cut_to_the_byte_limit_without_splitting_a_character(title: str) -> None:
    rendered = template("flat", "{title}", max_name_bytes=64).render("a.flac", {"title": title})

    assert rendered.path is not None
    stem = rendered.path.removesuffix(".flac")
    assert rendered.shortened
    assert rendered.path.endswith(".flac")
    assert 55 <= len(rendered.path.encode()) <= 64
    assert not stem.endswith("\u200d")
    if not title.startswith("con"):
        assert title.startswith(stem)


def test_a_file_already_in_its_place_is_unchanged() -> None:
    current = "Artist/Artist - T.mp3"

    assert template().render(current, {"artist": "Artist", "title": "T"}).status == "unchanged"


@pytest.mark.parametrize(
    ("folder", "filename", "where", "code", "position"),
    [
        ("{artist", "{title}", "folder", "unclosed_field", 0),
        ("", "{artist!r} {title}", "filename", "unknown_field", 0),
        ("", "{artist.__class__} {title}", "filename", "unknown_field", 0),
        ("", "{title}}x", "filename", "stray_brace", 7),
        ("", "{title}[ [ {track}]", "filename", "nested", 9),
        ("", "{title}]", "filename", "stray_bracket", 7),
        ("", "{title}[ x]", "filename", "empty_optional", 7),
        ("", "a/{title}", "filename", "slash_in_filename", 1),
        ("[{track}/x]", "{title}", "folder", "slash_in_optional", 8),
        ("a:b", "{title}", "folder", "forbidden_character", 1),
        ("", "{title}[ {track}", "filename", "unclosed_bracket", 7),
        ("/{artist}", "{title}", "folder", "empty_name", 0),
        ("{artist}/", "{title}", "folder", "empty_name", 0),
        ("../{artist}", "{title}", "folder", "empty_name", 0),
        ("{artist}/./x", "{title}", "folder", "empty_name", 0),
        ("a/b/c/d/e/f/g/h/i", "{title}", "folder", "too_deep", 0),
        ("", "{track} {title}", "filename", "needs_brackets", 0),
        ("{main_artist}", "{title}", "folder", "would_lose", None),
        ("", "{song}[ ({guests})]", "filename", "would_lose", None),
        ("flat", "{artist}", "filename", "no_title_field", None),
    ],
)
def test_a_template_that_cannot_be_used_says_what_and_where(
    folder: str, filename: str, where: str, code: str, position: int | None
) -> None:
    with pytest.raises(naming.TemplateError) as refused:
        template(folder, filename)

    assert [(p.where, p.code, p.position) for p in refused.value.problems] == [
        (where, code, position)
    ]


def test_doubled_brackets_and_braces_are_literal() -> None:
    rendered = template("flat", "{{{title}}} [[x]]").render("a.mp3", {"title": "T"})

    assert rendered.path == "{T} [x].mp3"


@pytest.mark.parametrize("fallback", ["", "..", "a/b", "a\u200eb"])
def test_a_fallback_that_is_not_a_name_is_refused(fallback: str) -> None:
    with pytest.raises(naming.TemplateError) as refused:
        template(fallbacks={"album": fallback})

    assert [(p.where, p.code) for p in refused.value.problems] == [
        ("fallbacks.album", "bad_fallback")
    ]


@pytest.mark.parametrize(
    ("change", "where"),
    [
        ({"track_digits": 5}, "track_digits"),
        ({"replacement": "/"}, "replacement"),
        ({"max_name_bytes": 63}, "max_name_bytes"),
        ({"articles": ["a"] * 11}, "articles"),
        ({"filename": {"preset": "custom", "pattern": "x" * 501}}, "filename.pattern"),
        ({"surprise": 1}, "surprise"),
    ],
)
def test_a_badly_shaped_template_is_reported_as_problems(
    change: dict[str, Any], where: str
) -> None:
    rules, problems = template_rules({**default_template(), **change})

    assert rules is None
    assert [(p.where, p.code) for p in problems] == [(where, "invalid_value")]


RESERVED = ("_quarantine", "Old Quarantine", "Music/Incoming")


@pytest.mark.parametrize(
    ("folder", "options", "where"),
    [
        ("_Quarantine/{artist}", {}, "folder"),
        ("old quarantine", {}, "folder"),
        ("MUSIC/incoming/{artist}", {}, "folder"),
        ("{artist}/@eaDir", {}, "folder"),
        ("{artist}", {"fallbacks": {"artist": "_QUARANTINE"}}, "fallbacks"),
        ("Music/{genre}", {"fallbacks": {"genre": "Incoming"}}, "fallbacks"),
    ],
    ids=["quarantine", "previous", "exclusion", "always-skipped", "fallback", "nested-fallback"],
)
def test_a_template_that_points_into_a_reserved_place_is_refused(
    folder: str, options: dict[str, Any], where: str
) -> None:
    with pytest.raises(naming.TemplateError) as refused:
        template(folder, "{title}", RESERVED, **options)

    assert [(p.where, p.code) for p in refused.value.problems] == [(where, "reserved_place")]


@pytest.mark.parametrize("artist", ["_quarantine", "OLD QUARANTINE", "#recycle"])
def test_a_tag_that_names_a_reserved_place_leaves_that_track_where_it_is(artist: str) -> None:
    built = template("{artist}", "{title}", RESERVED)

    assert built.render("a.mp3", {"artist": artist, "title": "T"}).status == "reserved"


@pytest.mark.parametrize(
    ("moving", "staying", "expected"),
    [
        (["A/x.mp3", "A/x.mp3"], [], [("same_destination", "nothing")]),
        (["A/x.mp3", "A/x.MP3"], [], [("same_destination", "case")]),
        (["A/é.mp3", "A/e\u0301.mp3"], [], [("same_destination", "unicode")]),
        (["A/cover.jpg"], ["A/Cover.jpg"], [("occupied", "case")]),
        (["DJ/x.mp3", "Dj/y.mp3"], [], [("folder_spelling", "case")]),
        (["é/x.mp3"], ["e\u0301/y.mp3"], [("folder_spelling", "unicode")]),
        (["A/b"], ["A/b/c.mp3"], [("file_and_folder", "nothing")]),
        (["A/x.mp3", "B/x.mp3"], ["C/x.mp3", "c/x.mp3"], []),
    ],
    ids=["same", "case", "accents", "artwork", "folders", "folder-accents", "file-folder", "none"],
)
def test_names_that_cannot_coexist_are_reported(
    moving: list[str], staying: list[str], expected: list[tuple[str, str]]
) -> None:
    found = naming.clashes(
        [(f"m{i}", path) for i, path in enumerate(moving)],
        [(f"s{i}", path) for i, path in enumerate(staying)],
    )

    assert [(c.kind, c.differs_by) for c in found] == expected
    # Every file involved is named, not only the first.
    if found:
        assert len(found[0].members) == len(moving) + len(staying)


_DIGEST = """
import hashlib, json
from trackledger.planning import naming
from trackledger.planning.rules import default_template

template = naming.Template(default_template(), ["_quarantine"])
out = []
for n in range(40):
    tags = {"artist": f"A{n % 3} feat. B & C x D, E", "title": f"T (feat. C and B) (V{n % 2})"}
    result = template.render(f"in/{n}.mp3", tags)
    out.append((result.path, result.notes()))
moving = [(n, f"{'Dir' if n % 2 else 'dir'}{n % 5}/{out[n][0]}") for n in range(40)]
found = [(c.kind, c.place, c.differs_by, c.members) for c in naming.clashes(moving, [])]
print(hashlib.sha256(json.dumps([out, found]).encode()).hexdigest())
"""


def test_the_same_inputs_give_the_same_paths_in_another_process() -> None:
    def digest(seed: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed argv, no shell
            [sys.executable, "-c", _DIGEST],
            cwd=Path(__file__).resolve().parents[1],
            env={**os.environ, "PYTHONHASHSEED": seed},
            check=True,
            capture_output=True,
            text=True,
        ).stdout

    assert digest("1") == digest("2") == digest("3")
