"""Finding a credited artist in the tags and writing its chosen name."""

from __future__ import annotations

import pytest

from trackledger.planning.artists import (
    Book,
    Chosen,
    Credited,
    apply_names,
    locate,
    name_key,
)


def _artist(name: str, ident: str, own: str | None = None) -> Credited:
    return Credited(ident, name, own or name)


DG = _artist("David Guetta", "g")
SIA = _artist("Sia", "s")
SG = _artist("Simon & Garfunkel", "sg")
TIESTO = _artist("DJ Tiësto", "t", "Tiësto")
SNOOP = _artist("Snoop Lion", "sn", "Snoop Dogg")

BOOK = Book.of(
    {
        ("mb", "g"): Chosen("David Guetta"),
        ("mb", "s"): Chosen("Sia"),
        ("mb", "t"): Chosen("Tiësto", change=frozenset({"DJ Tiësto"})),
        ("mb", "sg"): Chosen("Simon & Garfunkel"),
        ("mb", "sn"): Chosen("Snoop Dogg", keep=frozenset({"Snoop Lion"})),
    }
)


def _apply(
    artist: str | None, title: str, credit: list[Credited], book: Book = BOOK
) -> tuple[str | None, str | None]:
    named = apply_names({"artist": artist, "title": title}, credit, "mb", book)
    return named.values["artist"], named.values["title"]


@pytest.mark.parametrize(
    ("artist", "title", "credit", "wanted", "wanted_title"),
    [
        ("DAVID GUETTA", "T", [DG], "David Guetta", "T"),
        ("david guetta feat. SIA", "T", [DG, SIA], "David Guetta feat. Sia", "T"),
        ("DAVID GUETTA", "T (ft. SIA)", [DG, SIA], "David Guetta", "T (ft. Sia)"),
        ("DAVID GUETTA & SIA", "T", [DG, SIA], "David Guetta & Sia", "T"),
        ("David Guetta", "T", [DG], "David Guetta", "T"),
        ("Sia Furler & DAVID GUETTA", "T", [DG, SIA], "Sia Furler & David Guetta", "T"),
        ("DJ Tiësto", "T", [TIESTO], "Tiësto", "T"),
        ("TIESTO", "T", [TIESTO], "Tiësto", "T"),
        ("Tijs", "T", [_artist("Tiësto", "t")], "Tijs", "T"),
        ("Simon and Garfunkel", "T", [SG], "Simon & Garfunkel", "T"),
        (
            "SIMON & GARFUNKEL feat. X",
            "T",
            [SG, _artist("X", "x")],
            "Simon & Garfunkel feat. X",
            "T",
        ),
        ("Snoop Lion", "T", [SNOOP], "Snoop Lion", "T"),
        ("SNOOP DOGG", "T", [_artist("Snoop Dogg", "sn")], "Snoop Dogg", "T"),
        ("SIA", "T", [_artist("Sia", "other")], "SIA", "T"),
        ("SIA & SIA", "T", [SIA, _artist("Sia", "other")], "SIA & SIA", "T"),
        ("Siamese", "T", [SIA, DG], "Siamese", "T"),
        ("SIA", "(SIA) Song", [SIA], "Sia", "(SIA) Song"),
        ("DAVID GUETTA & Friends", "T", [DG], "David Guetta & Friends", "T"),
        ("DAVID GUETTA x SIA vs. B", "T", [DG, SIA], "David Guetta x Sia vs. B", "T"),
        (None, "T", [DG], None, "T"),
    ],
)
def test_a_name_is_written_only_where_the_artist_certainly_stands(
    artist: str | None, title: str, credit: list[Credited], wanted: str | None, wanted_title: str
) -> None:
    assert _apply(artist, title, credit) == (wanted, wanted_title)


@pytest.mark.parametrize(
    "name",
    [
        "Earth, Wind & Fire",
        "AC/DC",
        "Tyler, The Creator",
        "(G)I-dle",
        "!!!",
        "Florence + The Machine",
        "Little Feat",
        "Lil Nas X",
        "Above & Beyond",
        "The The",
        "Sigur Rós",
        "米津玄師",
        "Кино",
    ],
)
def test_a_name_holding_separators_is_found_whole(name: str) -> None:
    book = Book.of({("mb", "a"): Chosen(name)})
    credit = [_artist(name, "a"), SIA]

    assert _apply(f"{name.upper()} & Sia", "T", credit, book)[0] == f"{name} & Sia"
    assert _apply("Sia", f"T (feat. {name.upper()})", credit, book)[1] == f"T (feat. {name})"


def test_accents_are_letters_outside_latin_script() -> None:
    assert name_key("Beyoncé") == name_key("BEYONCE")
    assert name_key("カ") != name_key("ガ")


def test_two_artists_of_one_name_on_a_track_are_both_left() -> None:
    credit = [_artist("Nirvana", "a"), _artist("Nirvana", "b")]
    book = Book.of({("mb", "a"): Chosen("NIRVANA UK")})

    assert _apply("Nirvana", "T", credit, book)[0] == "Nirvana"
    assert _apply("Nirvana & Nirvana", "T", credit, book)[0] == "Nirvana & Nirvana"


def test_an_album_artist_is_named_only_when_it_is_one_of_the_tracks_artists() -> None:
    values = {"artist": "DAVID GUETTA", "title": "T", "album_artist": "David guetta"}
    named = apply_names(values, [DG], "mb", BOOK)
    other = apply_names(values | {"album_artist": "Various Artists"}, [DG], "mb", BOOK)

    assert named.values["album_artist"] == "David Guetta"
    assert other.values["album_artist"] == "Various Artists"


def test_a_name_not_found_has_no_place() -> None:
    assert locate("Somebody & Another", "T", None, [DG, SIA], "mb") == []


@pytest.mark.parametrize(
    ("artist", "wanted"),
    [
        ("DAVID GUETTA", "David Guetta"),
        ("DAVID GUETTA feat. Somebody", "David Guetta feat. Somebody"),
        ("David guetta", "David guetta"),
        ("DAVID GUETTA & Sia", "DAVID GUETTA & Sia"),
    ],
)
def test_an_unmatched_track_is_named_only_by_its_exact_ticked_spelling(
    artist: str, wanted: str
) -> None:
    book = Book.of({("mb", "g"): Chosen("David Guetta", unmatched=frozenset({"DAVID GUETTA"}))})

    named = apply_names({"artist": artist, "title": "T"}, None, "", book)

    assert named.values["artist"] == wanted and not named.shared


def test_an_unmatched_spelling_another_artist_has_too_is_left() -> None:
    book = Book.of(
        {("mb", "a"): Chosen("Nirvana", unmatched=frozenset({"NIRVANA"}))},
        {name_key("Nirvana"): {("mb", "a"), ("mb", "b")}},
    )

    named = apply_names({"artist": "NIRVANA"}, None, "", book)

    assert named.values["artist"] == "NIRVANA" and named.shared


@pytest.mark.parametrize(
    ("name", "artist", "title", "wanted"),
    [
        ("Sunn O)))", "Sunn O)))", "T", ("Sunn O)))", "T")),
        ("Sunn O)))", "SUNN O)))", "T", ("Sunn O)))", "T")),
        ("Sunn O)))", "SUNN O))) & Sia", "T", ("Sunn O))) & Sia", "T")),
        ("Sunn O)))", "SUNN O ))) & Sia", "T", ("SUNN O ))) & Sia", "T")),
        ("Sunn O)))", "Sia", "T (feat. SUNN O))))", ("Sia", "T (feat. Sunn O))))")),
        ("Sunn O)))", "Sia", "T (feat. Sunn O))))", ("Sia", "T (feat. Sunn O))))")),
        ("Sunn O)))", "Sia", "T feat. SUNN O)))", ("Sia", "T feat. Sunn O)))")),
    ],
)
def test_a_name_ending_in_brackets_stays_whole(
    name: str, artist: str, title: str, wanted: tuple[str, str]
) -> None:
    book = Book.of({("mb", "a"): Chosen(name)})

    assert _apply(artist, title, [_artist(name, "a"), SIA], book) == wanted


@pytest.mark.parametrize(
    ("artist", "wanted"),
    [
        ("Nirvana (UK) & SIA", "Nirvana (UK) & Sia"),
        ("Boris, SIA, and DAVID GUETTA", "Boris, Sia, and DAVID GUETTA"),
        ("DAVID GUETTA, feat. SIA", "DAVID GUETTA, feat. Sia"),
        ("Boris, and SIA", "Boris, and Sia"),
        ("(SIA) & Boris", "(Sia) & Boris"),
    ],
)
def test_no_joiner_or_bracket_goes_with_a_name(artist: str, wanted: str) -> None:
    book = Book.of({("mb", "s"): Chosen("Sia")})

    assert _apply(artist, "T", [DG, SIA], book)[0] == wanted


def test_a_listed_spelling_never_starts_with_a_joiner() -> None:
    artist = "Boris, Sia, and DAVID GUETTA"

    places = locate(artist, "T", None, [SIA, DG], "mb")

    assert sorted(artist[p.start : p.end] for p in places) == ["DAVID GUETTA", "Sia"]


@pytest.mark.parametrize("artist", ["Kaskade & Sia", "Kaskade (UK) & Sia"])
def test_a_name_that_holds_the_old_one_does_not_grow(artist: str) -> None:
    book = Book.of({("mb", "k"): Chosen("Kaskade (UK)", change=frozenset({"Kaskade"}))})
    credit = [_artist("Kaskade", "k"), SIA]

    assert _apply(artist, "T", credit, book)[0] == "Kaskade (UK) & Sia"
    assert _apply("Sia", "T (feat. Kaskade (UK))", credit, book)[1] == "T (feat. Kaskade (UK))"
