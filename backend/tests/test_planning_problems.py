"""The tag problem table: unusual real values are never called wrong (ADR-0071)."""

from __future__ import annotations

from collections import Counter

import pytest

from trackledger.planning.problems import filename_problem, spellings, value_problem

_TAGS: dict[str, str | None] = {
    "artist": "Daft Punk",
    "title": "One More Time",
    "album": "Discovery",
}
# field, value, reason or None, and tags that differ
VALUES: list[tuple[str, str, str | None, dict[str, str | None]]] = [
    ("artist", "Unknown Mortal Orchestra", None, {}),
    ("artist", "Various Production", None, {}),
    ("artist", "The The", None, {}),
    ("artist", "!!!", None, {}),
    ("artist", "MGMT", None, {}),
    ("artist", "Björk", None, {}),
    ("artist", "Sigur Rós", None, {}),
    ("artist", "Mötley Crüe", None, {}),
    ("artist", "Кино", None, {}),
    ("artist", "坂本龍一", None, {}),
    ("artist", "AC/DC", None, {}),
    ("artist", "deadmau5", None, {}),
    ("artist", "Artist Named Desire", None, {}),
    ("artist", "M83", None, {}),
    ("artist", "¥$", None, {}),
    ("artist", "Motörhead", None, {}),
    ("artist", "Ólafur Arnalds", None, {}),
    ("artist", "Møme", None, {}),
    ("artist", "Télépopmusik", None, {}),
    ("artist", "A$AP Rocky", None, {}),
    ("artist", "Unknown T", None, {}),
    ("artist", "will.i.am", None, {}),
    ("artist", "Tyler, the Creator", None, {}),
    ("artist", "Unknown Artist", "stands_for_unknown", {}),
    ("artist", "unknown", "stands_for_unknown", {}),
    ("artist", "[Unknown Artist]", "stands_for_unknown", {}),
    ("artist", "Various Artists", "stands_for_unknown", {}),
    ("artist", "VA", "stands_for_unknown", {}),
    ("artist", "BjÃ¶rk", "wrong_encoding", {}),
    ("artist", "Sigur RÃ³s", "wrong_encoding", {}),
    ("artist", "Êèíî Ãðóïïà", "wrong_encoding", {}),
    ("artist", "Bj\ufffdrk", "unreadable_characters", {}),
    ("artist", "www.djsite.com", "web_address", {}),
    ("artist", "MØ", None, {}),
    ("artist", "Die Ärzte", None, {}),
    ("artist", "[spunge]", None, {}),
    ("artist", "(hed) p.e.", None, {}),
    ("artist", "Sunn O)))", None, {}),
    ("title", "SÃO PAULO", None, {}),
    ("year", "2011-08-26T00:00:00Z", None, {}),
    ("title", "1999", None, {}),
    ("title", "22", None, {}),
    ("title", "Track 10", None, {}),
    ("title", "Untitled", None, {}),
    ("title", "Titled", None, {}),
    ("title", "7", None, {}),
    ("title", "Track of My Tears", None, {}),
    ("title", "Trackstar", None, {}),
    ("title", "99 Problems", None, {}),
    ("title", ":)", None, {}),
    ("title", "=(", None, {}),
    ("title", "Side to Side", None, {}),
    ("title", "Unknown Pleasures", None, {}),
    ("title", "Unknown Caller", None, {}),
    ("title", "(Part 2)", None, {}),
    ("title", "Smile :(", None, {}),
    ("title", "Café del Mar", None, {}),
    ("title", "T.N.T.", None, {}),
    ("title", "Track 01", "track_number_as_title", {}),
    ("title", "AudioTrack 07", "track_number_as_title", {}),
    ("title", "track_3x", None, {}),
    ("title", "Titanium (Extended Mi", "bracket_not_closed", {}),
    ("title", "Titanium ()", "empty_brackets", {}),
    ("title", "Daft Punk - One More Time", "artist_in_title", {}),
    ("title", "Unknown Title", "stands_for_unknown", {}),
    ("title", "Track 10", "track_number_as_title", {"album": None}),
    ("title", "Untitled", "not_a_real_title", {"artist": "Unknown Artist"}),
    ("title", "1999", None, {"album": None}),
    ("title", "01", "not_a_real_title", {"album": None}),
    ("genre", "House; Techno", None, {}),
    ("genre", "House/Techno", None, {}),
    ("genre", "(17)", "genre_code", {}),
    ("genre", "17", "genre_code", {}),
    ("genre", "2-Step", None, {}),
    ("genre", "Other", None, {}),
    ("genre", "Unknown", "stands_for_unknown", {}),
    ("year", "2011", None, {}),
    ("year", "2011-08-26", None, {}),
    ("year", "0", "not_a_year", {}),
    ("year", "98", "not_a_year", {}),
    ("year", "20111", "not_a_year", {}),
    ("track_number", "3", None, {}),
    ("track_number", "3/12", None, {}),
    ("track_number", "13/12", "past_the_total", {}),
    ("track_number", "0", "zero", {}),
    ("track_number", "A1", None, {}),
    ("track_number", "3 of 12", "not_a_number", {}),
    ("bpm", "128", None, {}),
    ("bpm", "127,98", None, {}),
    ("bpm", "0", "zero", {}),
    ("bpm", "fast", "not_a_number", {}),
    ("bpm", "1280", "impossible_tempo", {}),
    ("album", "Unknown Pleasures", None, {}),
    ("album", "1989", None, {}),
    ("album", "Unknown Album", "stands_for_unknown", {}),
    ("album", "( )", None, {}),
    ("title", "print()", None, {}),
    ("title", "Title ()", "empty_brackets", {}),
]

# path, artist, title, reason or None, the artists elsewhere in the library
FILES: list[tuple[str, str, str, str | None, tuple[str, ...]]] = [
    ("x/Daft Punk - One More Time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/Daft Punk - One More Time (Radio Edit).mp3", "Daft Punk", "One More Time", None, ()),
    ("x/03 - Daft Punk - One More Time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/03 - One More Time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/David Guetta feat. Sia - Titanium.mp3", "David Guetta", "Titanium (feat. Sia)", None, ()),
    ("x/One More Time - Daft Punk.mp3", "Daft Punk", "One More Time", None, ("daftpunk",)),
    (
        "x/Daft Punk - One More Time.mp3",
        "One More Time",
        "Daft Punk",
        "swapped_with_title",
        ("daftpunk",),
    ),
    ("x/Daft Punk - Aerodynamic.mp3", "Daft Punk", "One More Time", "filename_disagrees", ()),
    ("x/Justice - One More Time.mp3", "Daft Punk", "One More Time", "filename_disagrees", ()),
    ("x/Side A - Mix 3.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/Justice - Genesis.mp3", "Daft Punk", "One More Time", "filename_disagrees", ("justice",)),
    ("x/Artist - Album - Title.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/B2 - One More Time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/A - One More Time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/50 Cent - In Da Club.mp3", "50 Cent", "In Da Club", None, ()),
    ("x/10,000 Maniacs - Trouble Me.mp3", "10,000 Maniacs", "Trouble Me", None, ()),
    ("x/AC-DC - Thunderstruck.mp3", "AC/DC", "Thunderstruck", None, ()),
    ("x/daft_punk-one_more_time.mp3", "Daft Punk", "One More Time", None, ()),
    ("x/1-01 - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/1.01 - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/101 - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/CD1 - 03 - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/Disc 2 - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/1-01 Daft Punk - Intro.mp3", "Daft Punk", "Intro", None, ()),
    ("x/Utada Hikaru - First Love.mp3", "宇多田ヒカル", "First Love", None, ()),
    ("x/宇多田ヒカル - First Love.mp3", "Utada Hikaru", "First Love", None, ()),
    ("x/Sia - Title.mp3", "Guetta", "Title (feat. Sia)", None, ()),
    ("x/Sia - Title.mp3", "Guetta feat. Sia", "Title", None, ()),
    ("Greatest Hits/Greatest Hits - Title.mp3", "Daft Punk", "Title", None, ()),
]


@pytest.mark.parametrize(("field", "value", "reason", "changed"), VALUES)
def test_value(field: str, value: str, reason: str | None, changed: dict[str, str | None]) -> None:
    found = value_problem(field, value, _TAGS | {field: value} | changed, latest_year=2027)

    assert (None if found is None else found.reason) == reason


def test_a_folder_of_numbered_titles_makes_a_track_number_a_placeholder() -> None:
    found = value_problem("title", "Track 10", _TAGS, latest_year=2027, numbered=True)

    assert found is not None
    assert found.reason == "track_number_as_title"


@pytest.mark.parametrize(("path", "artist", "title", "reason", "known"), FILES)
def test_file_name(
    path: str, artist: str, title: str, reason: str | None, known: tuple[str, ...]
) -> None:
    found = filename_problem(path, artist, title, known.__contains__)

    assert (None if found is None else found[1].reason) == reason


def test_spellings() -> None:
    counts = Counter(
        {
            "David Guetta": 40,
            "DAVID GUETTA": 2,
            "David Guétta": 1,
            "Simon & Garfunkel": 3,
            "Simon and Garfunkel": 3,
            "AC/DC": 5,
            "ACDC": 1,
            "The The": 2,
            "!!!": 2,
            "Beatles": 1,
            "The Beatles": 9,
            "MGMT": 3,
            "ガ行組": 1,
            "カ行組": 1,
            "Pink": 3,
            "P!nk": 3,
        }
    )

    assert sorted(spellings(counts)) == sorted(
        ["DAVID GUETTA", "David Guétta", "Simon & Garfunkel", "Simon and Garfunkel", "ACDC"]
    )
