"""The credit rewriting table: every name kept, unclear ones for review (ADR-0073)."""

from __future__ import annotations

from typing import Any

import pytest

from trackledger.planning.credits import rewrite, words

R = "review"
N = "nothing"
# artist, title, keyword arguments, expected
CASES: list[tuple[str | None, str | None, dict[str, Any], Any]] = [
    ("David Guetta feat. Sia", "Titanium", {}, ("David Guetta", "Titanium (feat. Sia)")),
    ("David Guetta ft Sia", "Titanium", {}, ("David Guetta", "Titanium (feat. Sia)")),
    (
        "David Guetta Ft. Sia",
        "Titanium (Extended Mix)",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Extended Mix)"),
    ),
    ("David Guetta", "Titanium (ft. Sia)", {}, ("David Guetta", "Titanium (feat. Sia)")),
    (
        "David Guetta",
        "Titanium [Featuring Sia] [Extended Mix]",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Extended Mix)"),
    ),
    (
        "David Guetta",
        "Titanium (Extended Mix) feat. Sia",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Extended Mix)"),
    ),
    (
        "David Guetta",
        "Titanium feat. Sia - Radio Edit",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Radio Edit)"),
    ),
    (
        "David Guetta",
        "Titanium (feat. Sia - Extended Mix)",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Extended Mix)"),
    ),
    ("David Guetta", "Titanium (feat. Sia) (Extended Mix)", {}, N),
    ("David Guetta", "Titanium (feat. Sia)", {}, N),
    (
        "David Guetta feat. Sia",
        "Titanium (feat. Sia)",
        {},
        ("David Guetta", "Titanium (feat. Sia)"),
    ),
    ("David Guetta feat. SIA", "Titanium (ft. Sia)", {}, ("David Guetta", "Titanium (feat. SIA)")),
    ("A feat. Beyoncé", "T (feat. Beyonce)", {}, ("A", "T (feat. Beyoncé)")),
    ("A feat. Ne-Yo", "T (ft Neyo)", {}, ("A", "T (feat. Ne-Yo)")),
    ("A feat. Rihana", "T (feat. Rihanna)", {}, R),
    ("A feat. B & C", "T (feat. B)", {}, ("A", "T (feat. B & C)")),
    ("A feat. B", "T (feat. C)", {}, ("A", "T (feat. B & C)")),
    ("A feat. B & C", "T (feat. D)", {}, R),
    ("A feat. B, C & D", "T", {}, ("A", "T (feat. B, C & D)")),
    ("A feat. B feat. C", "T", {}, ("A", "T (feat. B & C)")),
    (
        "A feat. Earth, Wind & Fire",
        "T (feat. Earth, Wind and Fire)",
        {},
        ("A", "T (feat. Earth, Wind & Fire)"),
    ),
    ("A & B feat. C", "T", {}, ("A & B", "T (feat. C)")),
    ("A vs. B ft. C", "T", {}, ("A vs. B", "T (feat. C)")),
    ("A feat. B vs. C", "T", {}, R),
    ("A pres. B", "T", {}, N),
    ("A presents B feat. C", "T", {}, ("A presents B", "T (feat. C)")),
    ("A feat. B presents C", "T", {}, R),
    ("A x B", "T", {}, N),
    ("A; B", "T", {}, N),
    ("Simon & Garfunkel", "The Boxer", {}, N),
    ("Jay-Z", "Empire State of Mind (feat. Alicia Keys) [Explicit]", {}, N),
    ("A", "T (Radio Edit) (feat. B)", {}, ("A", "T (feat. B) (Radio Edit)")),
    ("Earth, Wind & Fire", "September", {}, N),
    ("AC/DC", "T.N.T.", {}, N),
    ("AC/DC feat. X", "T", {}, ("AC/DC", "T (feat. X)")),
    ("Sleeping with Sirens", "Iris", {}, N),
    ("Sting with Shaggy", "T", {"known": lambda k: k in ("sting", "shaggy")}, R),
    ("Sting w/ Shaggy", "T", {}, R),
    ("David Guetta & Sia", "Titanium", {}, N),
    (
        "David Guetta & Sia",
        "Titanium",
        {"credit": [("David Guetta", " feat. "), ("Sia", "")]},
        ("David Guetta", "Titanium (feat. Sia)"),
    ),
    (
        "David Guetta with Sia",
        "Titanium",
        {"credit": [("David Guetta", " feat. "), ("Sia", "")]},
        ("David Guetta", "Titanium (feat. Sia)"),
    ),
    ("David Guetta & Sia", "Titanium", {"credit": [("David Guetta", " & "), ("Sia", "")]}, N),
    ("David Guetta feat. Sia", "Titanium", {"credit": [("David Guetta", " & "), ("Sia", "")]}, R),
    ("David Guetta", "Titanium", {"credit": [("David Guetta", " feat. "), ("Sia", "")]}, N),
    ("Simon & Garfunkel", "T", {"credit": [("Simon & Garfunkel", "")]}, N),
    ("David Guetta & Sia", "Titanium (feat. Sia)", {}, R),
    ("Sia", "Titanium (feat. Sia)", {}, R),
    ("David Guetta", "Titanium (Alesso Remix)", {}, N),
    (
        "David Guetta feat. Sia",
        "Titanium (Alesso Remix)",
        {},
        ("David Guetta", "Titanium (feat. Sia) (Alesso Remix)"),
    ),
    ("David Guetta", "Titanium (Alesso Remix feat. Sia)", {}, R),
    ("David Guetta", "Titanium feat. Sia Extended Mix", {}, R),
    ("A", "T - Radio Edit", {}, ("A", "T (Radio Edit)")),
    ("A", "T - Alesso Remix - Radio Edit", {}, ("A", "T (Alesso Remix) (Radio Edit)")),
    ("A", "T - Original Mix", {}, ("A", "T (Original Mix)")),
    ("A", "T (Original Mix)", {}, N),
    ("A", "T [Extended]", {}, ("A", "T (Extended)")),
    ("A", "T (Extended)", {}, N),
    ("A", "T (Extended)", {"provider_version": "Extended Mix"}, ("A", "T (Extended Mix)")),
    ("A", "T - Live at Wembley", {}, ("A", "T (Live at Wembley)")),
    ("A", "T - 2011 Remaster", {}, ("A", "T (2011 Remaster)")),
    ("A", "T [Explicit]", {}, N),
    ("A", "T - Part 2", {}, N),
    ("A", "Love - Hate", {}, N),
    ("A", "Titanium Radio Edit", {}, N),
    ("R. Kelly", "Ignition (Remix)", {}, N),
    (
        "A feat. B",
        "(I Can't Get No) Satisfaction",
        {},
        ("A", "(I Can't Get No) Satisfaction (feat. B)"),
    ),
    ("A feat. B", "T (Part 2) [Live]", {}, ("A", "T (Part 2) (feat. B) (Live)")),
    ("10 Ft. Ganja Plant", "T", {}, N),
    ("6 Ft Under", "T", {}, N),
    ("A", "40 Ft", {}, N),
    ("A", "Swim 20 ft Deep", {}, R),
    (
        "Maroon 5 ft. Christina Aguilera",
        "Moves Like Jagger",
        {},
        ("Maroon 5", "Moves Like Jagger (feat. Christina Aguilera)"),
    ),
    ("A", "What a Feat Indeed", {}, N),
    ("A", "Feat of Strength", {}, N),
    ("A", "Defeat", {}, N),
    ("Little Feat", "Willin'", {}, N),
    ("A feat. The Weeknd", "T", {}, ("A", "T (feat. The Weeknd)")),
    ("A feat. B", None, {}, R),
    (None, "T (ft. B)", {}, R),
    (None, None, {}, N),
    ("feat. B", "T", {}, R),
    ("A feat.", "T", {}, R),
    ("A (feat. B)", "T", {}, ("A", "T (feat. B)")),
    ("A (feat. B) & C", "T", {}, R),
    ("A [ft. B", "T", {}, R),
    ("A", "T (feat. B", {}, R),
    ("A", "T (Extended Mi", {}, N),
    ("A", "T (Live [feat. B])", {}, R),
    ("!!!", "T (ft. B)", {}, ("!!!", "T (feat. B)")),
    ("A feat. !!!", "T", {}, ("A", "T (feat. !!!)")),
    ("A FEAT. B", "T", {}, ("A", "T (feat. B)")),
    ("A featuring B", "T", {}, ("A", "T (feat. B)")),
    ("Кино feat. Б", "Группа", {}, ("Кино", "Группа (feat. Б)")),
    ("A", "T (with Strings)", {}, N),
    ("A", "T (With You)", {}, N),
    ("A feat. B / C", "T", {}, R),
    ("A, feat. B", "T", {}, R),
    ("A & feat. B", "T", {}, R),
    ("A", "T - feat. B", {}, R),
    ("A", "T (feat. B), Pt. 2", {}, R),
    ("A", "T ft. B, Pt. 1", {}, R),
    ("A", "Song ft. B - Part 2", {}, R),
    ("A", "Song feat. B: The Return", {}, R),
    ("A feat. B &", "T", {}, R),
    ("A feat. Sammy Davis Jr.", "T", {}, ("A", "T (feat. Sammy Davis Jr.)")),
    ("Malcolm X feat. B", "T", {}, ("Malcolm X", "T (feat. B)")),
    ("A", "T (feat. B) (feat. C)", {}, ("A", "T (feat. B & C)")),
    ("Chase & Status ft. Plan B", "T", {}, ("Chase & Status", "T (feat. Plan B)")),
    ("米津玄師", "打上花火(feat.DAOKO)", {}, ("米津玄師", "打上花火 (feat. DAOKO)")),
    ("米津玄師", "打上花火 ft.DAOKO", {}, R),
    ("IU", "에잇 (Prod. & Feat. SUGA of BTS)", {}, R),
    ("Shakira con Maluma", "T", {}, N),
    ("A", "A Feat for Crows", {}, N),
    ("A", "T ft. B Radio Version", {}, R),
    ("A", "T1 feat. B / T2", {}, R),
    # "Ft" meaning Fort or feet.
    ("A", "Road to Ft. Lauderdale", {}, N),
    ("A", "Leaving Ft. Worth", {}, N),
    ("A", "Theme from Ft. Apache", {}, N),
    ("A", "T (Ft. Collins Mix)", {}, N),
    ("The Ft. Worth Band", "T", {}, N),
    ("A", "Six Ft. Under", {}, N),
    ("A", "Six Ft Deep", {}, N),
    ("A", "Leaving Ft. Worth Tonight", {}, R),
    ("A", "Back to ft. B", {}, R),
    ("A", "Number One ft. B", {}, R),
    (
        "A feat. B",
        "Leaving Ft. Worth",
        {},
        ("A", "Leaving Ft. Worth (feat. B)"),
    ),
    # More than a name after the marker.
    ("A", "T ft. B prod. C", {}, R),
    ("A", "T ft. B Clean", {}, R),
    ("A", "T ft. B Explicit", {}, R),
    ("A", "T ft. B Reprise", {}, R),
    ("A", "T ft. B II", {}, R),
    ("A", "T ft. B 1999", {}, R),
    ("A", "T ft. B | T2", {}, R),
    ("A", "T ft. B, T2", {}, R),
    ("A", "T ft. B \u2013 T2", {}, R),
    ("A", "T ft. B \u2014 T2", {}, R),
    ("A", "T ft. B, C", {}, ("A", "T (feat. B, C)")),
    ("A", "T ft. B, C & D", {}, ("A", "T (feat. B, C & D)")),
    *(
        (f"A feat. B {word} C", "T (feat. C)", {}, R)
        for word in ["y", "e", "und", "et", "con", "with", "\u00d7"]
    ),
    ("A feat. B", "T (ft. B Remix)", {}, R),
    ("A", "T ft. Wayne", {}, R),
    ("A", "Song - Extended Dub Mix", {}, ("A", "Song (Extended Dub Mix)")),
    ("A feat. DJ B", "T (feat. B)", {}, R),
    # A subtitle is not a version.
    ("A", "Love - Let Me Live", {}, N),
    ("A", "Love - Live", {}, ("A", "Love (Live)")),
    ("A", "Love - Radio Edit", {}, ("A", "Love (Radio Edit)")),
    ("A", "Love - 2011 Mix", {}, ("A", "Love (2011 Mix)")),
    ("A", "Incredible Feat Ever", {}, R),
    ("David Guetta", "Titanium feat. Sia", {}, ("David Guetta", "Titanium (feat. Sia)")),
    ("David Guetta", "Titanium Feat. Sia", {}, ("David Guetta", "Titanium (feat. Sia)")),
]


@pytest.mark.parametrize(("artist", "title", "options", "expected"), CASES)
def test_rewrite(
    artist: str | None, title: str | None, options: dict[str, Any], expected: Any
) -> None:
    result = rewrite(artist, title, **options)

    got = (result.artist, result.title) if result.status == "rewrite" else result.status
    assert got == expected
    if result.status == "rewrite":
        assert rewrite(result.artist, result.title, **options).status == "nothing"


def test_no_word_is_lost_or_invented() -> None:
    names = ["Sia", "AC/DC", "Earth, Wind & Fire", "B & C", "Ne-Yo", "X"]
    titles = ["T", "T (Extended Mix)", "T - Radio Edit", "T [Live]", "T (Part 2)"]
    for main in ["A", "Simon & Garfunkel", "A vs. B"]:
        for guest in names:
            for title in titles:
                for artist, written in (
                    (f"{main} ft. {guest}", title),
                    (main, f"{title} feat. {guest}"),
                ):
                    result = rewrite(artist, written)
                    if result.status != "rewrite":
                        continue
                    before = set(words(f"{artist} {written}")) - {"ft", "feat", "and"}
                    after = set(words(f"{result.artist} {result.title}")) - {"ft", "feat", "and"}
                    assert before == after, (artist, written, result)
