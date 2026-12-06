"""Catalogue search: every word must match, wherever each one appears (WORK-033).

The query used to become one ``LIKE`` pattern matched separately against artist,
title, album and path, so "Prince purple" returned nothing although each word
alone found the files. It is now split on whitespace; every term must match, and
each term may match any of the four normalised columns.

The cross-field cases are SQL, so they run against a real PostgreSQL through the
HTTP API rather than against a mocked query builder. They skip, with the
explanatory message from ``conftest.test_database_url``, when no database is
reachable. The pure helpers (``split_search_terms``, ``escape_like``,
``like_contains_pattern``) need no database and always run.

The data is synthetic. Rows are seeded with the production normalisers
(``normalise_text`` for tags, ``normalise_path`` for paths) rather than a bare
``casefold()``, so the Unicode behaviour pinned here is the behaviour the scanner
actually stores.
"""

from __future__ import annotations

import unicodedata
from typing import TYPE_CHECKING, Any, ClassVar
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import or_, select

from trackledger.api.app import API_PREFIX, create_app
from trackledger.api.catalogue_routes import (
    LIKE_ESCAPE,
    MAX_SEARCH_TERMS,
    escape_like,
    like_contains_pattern,
    split_search_terms,
)
from trackledger.catalogue.formats import AudioCodec, Container, classify_suffix
from trackledger.catalogue.observer import normalise_text
from trackledger.catalogue.traversal import normalise_path
from trackledger.config import load_settings
from trackledger.persistence.catalogue import (
    File,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
    ScanMode,
    ScanRun,
    ScanStatus,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session

OWNER = "test-owner"
PASSWORD = "a-sufficiently-long-test-password"
FILES = f"{API_PREFIX}/catalogue/files"
SELECTION = f"{API_PREFIX}/catalogue/selection"

#: Decomposed (NFD) and precomposed (NFC) spellings of the same text.
BEYONCE_NFC = "Beyoncé"
BEYONCE_NFD = unicodedata.normalize("NFD", BEYONCE_NFC)

# (path, artist, album, title). Paths and tags are chosen so that specific tokens
# live in exactly one place:
#   * "batch7" is only in a path, "orbital" only an artist, "snivilisation" only
#     an album and "forever" only a title, all on one file whose path contains
#     none of the tag words.
#   * "100%" / "1000" separate a literal percent from a prefix; "snake_case" /
#     "snakexcase" separate a literal underscore from the one-character wildcard;
#     "ac/dc" / "acxdc" separate the escape character from an ordinary one.
SEED: list[tuple[str, str | None, str | None, str | None]] = [
    ("Prince/Purple Rain/01 Lets Go Crazy.mp3", "Prince", "Purple Rain", "Lets Go Crazy"),
    ("Prince/Purple Rain/02 Take Me With U.mp3", "Prince", "Purple Rain", "Take Me With U"),
    ("Prince/1999/01 1999.mp3", "Prince", "1999", "1999"),
    ("Rips/Batch7/track01.mp3", "Orbital", "Snivilisation", "Forever"),
    ("Leftfield/Leftism/01 Original.mp3", "Leftfield", "Leftism", "Original"),
    ("Various/Hits/100% Hits/01 Opener.mp3", "Various", "100% Hits", "Opener"),
    ("Various/Hits/1000 Hits/01 Closer.mp3", "Various", "1000 Hits", "Closer"),
    ("Wild/Snake_Case/01 A_B.mp3", "Snake_Case", "Wild", "A_B"),
    ("Wild/SnakeXCase/01 AXB.mp3", "SnakeXCase", "Wild", "AXB"),
    ("AC/DC/Back In Black/01 Hells Bells.mp3", "AC/DC", "Back In Black", "Hells Bells"),
    ("ACxDC/Other/01 Thing.mp3", "ACxDC", "Other", "Thing"),
    # Tags given in decomposed form; the scanner stores them NFC-normalised.
    (f"{BEYONCE_NFD}/Lemonade/01 Formation.mp3", BEYONCE_NFD, "Lemonade", "Formation"),
    ("Strasse/Songs/01 Street.mp3", "Street Band", "Straße Songs", "Street"),
    ("Unsorted/track02.mp3", None, None, None),
]

#: The path of a file the traversal inventoried but did not analyse: no revision,
#: no tags, so only its path can match.
UNSUPPORTED_PATH = "Prince/Purple Rain/cover.jpg"


def _settings(url: str) -> Any:
    return load_settings(
        _env_file=None,
        DATABASE_URL=url,
        TRACKLEDGER_OWNER_USERNAME=OWNER,
        TRACKLEDGER_OWNER_PASSWORD=PASSWORD,
        TRACKLEDGER_ALLOW_INSECURE_COOKIES="true",
    )


def _add_file(
    session: Session,
    library: Library,
    run: ScanRun,
    path: str,
    artist: str | None,
    album: str | None,
    title: str | None,
) -> None:
    record = File(
        library_id=library.id,
        relative_path=path,
        normalised_path=normalise_path(path),
        state=FileState.PRESENT.value,
        kind=classify_suffix(path[path.rfind(".") :]).value,
        last_seen_run_id=run.id,
    )
    session.add(record)
    session.flush()
    revision = FileRevision(
        file_id=record.id,
        scan_run_id=run.id,
        size_bytes=1_000,
        mtime_ns=0,
        sha256=uuid4().hex * 2,
        parse_status=ParseStatus.OK.value,
        bitrate_bps=320_000,
        container=Container.MP3.value,
        audio_codec=AudioCodec.MP3.value,
        lossless=False,
        observer_version="test",
    )
    session.add(revision)
    session.flush()
    session.add(
        FileTags(
            revision_id=revision.id,
            artist=artist,
            title=title,
            album=album,
            artist_normalised=normalise_text(artist),
            title_normalised=normalise_text(title),
            album_normalised=normalise_text(album),
            has_tags=any((artist, title, album)),
        )
    )
    record.current_revision_id = revision.id
    session.flush()


@pytest.fixture
def search_catalogue(db_session: Session) -> Session:
    library = Library(
        name="Search library",
        root_path="/music",
        quarantine_path="_quarantine",
        previous_quarantine_paths=[],
        exclusions=[],
    )
    db_session.add(library)
    db_session.flush()
    run = ScanRun(
        library_id=library.id,
        mode=ScanMode.FULL.value,
        status=ScanStatus.COMPLETED.value,
        coverage_complete=True,
        files_seen=len(SEED) + 1,
    )
    db_session.add(run)
    db_session.flush()

    for path, artist, album, title in SEED:
        _add_file(db_session, library, run, path, artist, album, title)

    unsupported = File(
        library_id=library.id,
        relative_path=UNSUPPORTED_PATH,
        normalised_path=normalise_path(UNSUPPORTED_PATH),
        state=FileState.UNSUPPORTED.value,
        kind=classify_suffix(".jpg").value,
        last_seen_run_id=run.id,
    )
    db_session.add(unsupported)
    db_session.commit()
    return db_session


@pytest.fixture
def client(
    migrated_engine: Engine, test_database_url: str, search_catalogue: Session
) -> Iterator[Any]:
    app = create_app(_settings(test_database_url), engine=migrated_engine)
    with TestClient(app) as test_client:
        response = test_client.post(
            f"{API_PREFIX}/auth/login", json={"username": OWNER, "password": PASSWORD}
        )
        assert response.status_code == 200
        yield test_client


def _search(client: Any, search: str, **extra: str) -> set[str]:
    """Paths the listing returns for ``search``, asserting a 200 and one page."""
    response = client.get(FILES, params={"search": search, "page_size": 200, **extra})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["pages"] <= 1
    return {row["path"] for row in body["files"]}


def _selected(client: Any, search: str, **extra: str) -> set[str]:
    """Ids the selection endpoint freezes for ``search``."""
    response = client.post(SELECTION, json={"search": search, **extra})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["count"] == len(body["file_ids"])
    return set(body["file_ids"])


def _ids_to_paths(client: Any, ids: set[str]) -> set[str]:
    listed = client.get(FILES, params={"page_size": 200}).json()["files"]
    return {row["path"] for row in listed if row["id"] in ids}


# ---------------------------------------------------------------------------
# Pure helpers: no database
# ---------------------------------------------------------------------------


class TestSplitSearchTerms:
    def test_splits_on_whitespace_and_keeps_order(self) -> None:
        assert split_search_terms("prince purple rain") == ["prince", "purple", "rain"]

    def test_repeated_and_mixed_whitespace_changes_nothing(self) -> None:
        assert split_search_terms("  prince \t\t purple\n rain  ") == ["prince", "purple", "rain"]

    def test_casefolds_each_term(self) -> None:
        assert split_search_terms("PrInCe STRASSE Straße") == ["prince", "strasse", "strasse"]

    @pytest.mark.parametrize("blank", ["", " ", "   \t\n "])
    def test_a_blank_query_has_no_terms(self, blank: str) -> None:
        assert split_search_terms(blank) == []

    def test_exactly_the_limit_is_accepted(self) -> None:
        assert MAX_SEARCH_TERMS == 8
        assert len(split_search_terms(" ".join(["a"] * MAX_SEARCH_TERMS))) == MAX_SEARCH_TERMS

    def test_one_past_the_limit_is_refused(self) -> None:
        with pytest.raises(ValueError, match=str(MAX_SEARCH_TERMS)):
            split_search_terms(" ".join(["a"] * (MAX_SEARCH_TERMS + 1)))

    def test_the_limit_counts_terms_not_whitespace(self) -> None:
        padded = "   ".join(["a"] * MAX_SEARCH_TERMS)
        assert len(split_search_terms(padded)) == MAX_SEARCH_TERMS


class TestLikeEscaping:
    def test_the_escape_character_is_a_slash(self) -> None:
        assert LIKE_ESCAPE == "/"

    @pytest.mark.parametrize(
        ("term", "escaped"),
        [
            ("plain", "plain"),
            ("100%", "100/%"),
            ("a_b", "a/_b"),
            ("ac/dc", "ac//dc"),
            ("//", "////"),
            ("/%", "//" + "/%"),
            ("%_/", "/%/_//"),
        ],
    )
    def test_escapes_the_escape_character_first(self, term: str, escaped: str) -> None:
        """Escaping ``/`` after ``%`` would double-escape the escapes just added."""
        assert escape_like(term) == escaped

    def test_the_contains_pattern_wraps_the_escaped_term(self) -> None:
        assert like_contains_pattern("100%") == "%100/%%"
        assert like_contains_pattern("plain") == "%plain%"


# ---------------------------------------------------------------------------
# Against PostgreSQL
# ---------------------------------------------------------------------------


class TestMatchesAcrossFields:
    """Each term may match any field; every term must match, on the same file."""

    TARGET: ClassVar[set[str]] = {"Rips/Batch7/track01.mp3"}

    def test_the_reported_failure_now_finds_the_files(self, client: Any) -> None:
        """ "Prince purple" was empty although each word alone found them."""
        assert _search(client, "prince") != set()
        assert _search(client, "prince purple") == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3",
            "Prince/Purple Rain/02 Take Me With U.mp3",
            UNSUPPORTED_PATH,
        }

    def test_artist_term_plus_title_term(self, client: Any) -> None:
        assert _search(client, "orbital forever") == self.TARGET

    def test_artist_term_plus_album_term(self, client: Any) -> None:
        assert _search(client, "orbital snivilisation") == self.TARGET

    def test_title_term_plus_album_term(self, client: Any) -> None:
        assert _search(client, "forever snivilisation") == self.TARGET

    def test_path_only_term_plus_tag_only_term(self, client: Any) -> None:
        assert _search(client, "batch7 orbital") == self.TARGET
        assert _search(client, "batch7 forever") == self.TARGET
        assert _search(client, "batch7 snivilisation") == self.TARGET

    def test_all_four_fields_in_one_query(self, client: Any) -> None:
        assert _search(client, "batch7 orbital forever snivilisation") == self.TARGET

    def test_a_path_only_file_is_found_by_path_terms(self, client: Any) -> None:
        """The unsupported file has no revision or tags; the outer joins keep it."""
        assert _search(client, "prince cover") == {UNSUPPORTED_PATH}

    def test_one_matching_and_one_missing_term_returns_nothing(self, client: Any) -> None:
        assert _search(client, "orbital nosuchword") == set()
        assert _search(client, "nosuchword orbital") == set()
        assert _search(client, "batch7 nosuchword") == set()

    def test_terms_must_match_the_same_file_not_the_same_library(self, client: Any) -> None:
        """ "orbital" and "leftism" each exist, on different files; ANDed, none."""
        assert _search(client, "orbital") != set()
        assert _search(client, "leftism") != set()
        assert _search(client, "orbital leftism") == set()

    def test_the_selection_endpoint_matches_the_same_way(self, client: Any) -> None:
        for query in ("orbital forever", "batch7 snivilisation", "orbital leftism", "prince cover"):
            assert _ids_to_paths(client, _selected(client, query)) == _search(client, query), query


class TestTermOrderAndWhitespace:
    def test_term_order_changes_nothing(self, client: Any) -> None:
        expected = _search(client, "prince purple")
        assert expected
        assert _search(client, "purple prince") == expected
        assert _search(client, "orbital batch7 forever") == _search(
            client, "forever orbital batch7"
        )

    @pytest.mark.parametrize(
        "variant",
        ["  prince   purple  ", "prince\tpurple", "prince\npurple", "\tprince \t purple\n "],
    )
    def test_repeated_and_unusual_whitespace_changes_nothing(
        self, client: Any, variant: str
    ) -> None:
        assert _search(client, variant) == _search(client, "prince purple")
        assert _selected(client, variant) == _selected(client, "prince purple")

    def test_a_repeated_term_is_the_same_as_one(self, client: Any) -> None:
        assert _search(client, "prince prince") == _search(client, "prince")

    def test_a_whitespace_only_search_adds_no_filter(self, client: Any) -> None:
        everything = _search(client, "   ")
        assert everything == {row[0] for row in SEED} | {UNSUPPORTED_PATH}


class TestSingleTermEquivalence:
    """A single plain term returns exactly what it returned before WORK-033.

    Pinned two independent ways, so the equivalence is checked rather than
    trusted: against literal expected sets, and against the retired query
    rebuilt verbatim and run on the same database.
    """

    PLAIN_TERMS: ClassVar[list[str]] = [
        "prince",
        "PRINCE",
        "  Prince  ",
        "purple",
        "rain",
        "orbital",
        "hits",
        "1999",
        "track",
        "snake",
        "cover",
        "jpg",
        "mp3",
        "unsorted",
        "beyoncé",
        "strasse",
        "nosuchword",
        "a",
    ]

    def test_literal_expectations(self, client: Any) -> None:
        assert _search(client, "orbital") == {"Rips/Batch7/track01.mp3"}
        assert _search(client, "Purple") == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3",
            "Prince/Purple Rain/02 Take Me With U.mp3",
            UNSUPPORTED_PATH,
        }
        assert _search(client, "1999") == {"Prince/1999/01 1999.mp3"}
        assert _search(client, "hits") == {
            "Various/Hits/100% Hits/01 Opener.mp3",
            "Various/Hits/1000 Hits/01 Closer.mp3",
        }
        assert _search(client, "JPG") == {UNSUPPORTED_PATH}
        assert _search(client, "nosuchword") == set()

    @pytest.mark.parametrize("term", PLAIN_TERMS)
    def test_matches_the_retired_query(
        self, client: Any, search_catalogue: Session, term: str
    ) -> None:
        # The query this release replaced, verbatim.
        pattern = f"%{term.strip().casefold()}%"
        retired = (
            select(File.relative_path)
            .join(FileRevision, File.current_revision_id == FileRevision.id, isouter=True)
            .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
            .where(
                or_(
                    FileTags.artist_normalised.like(pattern),
                    FileTags.title_normalised.like(pattern),
                    FileTags.album_normalised.like(pattern),
                    File.normalised_path.like(pattern),
                )
            )
        )
        expected = set(search_catalogue.execute(retired).scalars())
        assert _search(client, term) == expected
        assert _ids_to_paths(client, _selected(client, term)) == expected


class TestLiteralMetacharacters:
    """``%``, ``_`` and ``/`` search for themselves, not for what they mean in LIKE."""

    def test_a_percent_is_a_literal_percent(self, client: Any) -> None:
        """ "100%" must not match every row beginning "100"."""
        assert _search(client, "100%") == {"Various/Hits/100% Hits/01 Opener.mp3"}
        assert "Various/Hits/1000 Hits/01 Closer.mp3" not in _search(client, "100%")

    def test_a_lone_percent_matches_only_rows_containing_one(self, client: Any) -> None:
        assert _search(client, "%") == {"Various/Hits/100% Hits/01 Opener.mp3"}

    def test_an_underscore_is_a_literal_underscore(self, client: Any) -> None:
        """Unescaped, "snake_case" also matches "SnakeXCase"."""
        assert _search(client, "snake_case") == {"Wild/Snake_Case/01 A_B.mp3"}
        assert _search(client, "a_b") == {"Wild/Snake_Case/01 A_B.mp3"}

    def test_a_lone_underscore_matches_only_rows_containing_one(self, client: Any) -> None:
        assert _search(client, "_") == {"Wild/Snake_Case/01 A_B.mp3"}

    def test_a_slash_matches_a_slash_in_a_path_and_in_a_tag(self, client: Any) -> None:
        """The escape character itself: tag "AC/DC", path "AC/DC/..."."""
        assert _search(client, "ac/dc") == {"AC/DC/Back In Black/01 Hells Bells.mp3"}
        assert "ACxDC/Other/01 Thing.mp3" not in _search(client, "ac/dc")

    def test_a_slash_spanning_a_path_separator(self, client: Any) -> None:
        assert _search(client, "dc/back") == {"AC/DC/Back In Black/01 Hells Bells.mp3"}

    def test_a_trailing_slash(self, client: Any) -> None:
        assert _search(client, "black/") == {"AC/DC/Back In Black/01 Hells Bells.mp3"}

    def test_a_doubled_slash_matches_nothing(self, client: Any) -> None:
        """No path holds "//". Wrongly escaped, it would behave as one slash."""
        assert _search(client, "//") == set()

    def test_metacharacters_combine_with_other_terms(self, client: Any) -> None:
        assert _search(client, "100% opener") == {"Various/Hits/100% Hits/01 Opener.mp3"}
        assert _search(client, "100% closer") == set()

    def test_the_selection_endpoint_escapes_identically(self, client: Any) -> None:
        for query in ("100%", "snake_case", "ac/dc", "//"):
            assert _ids_to_paths(client, _selected(client, query)) == _search(client, query), query

    def test_a_percent_does_not_error_or_match_all(self, client: Any) -> None:
        everything = len(SEED) + 1
        assert 0 < len(_search(client, "%")) < everything


class TestCaseAndUnicodeForm:
    """What the normalised columns actually store, and what a query can reach.

    The scanner stores NFC then casefold (whitespace collapsed for tags). The
    query is casefolded per term but is NOT NFC-normalised: that was true before
    WORK-033 and was left unchanged. So a precomposed query reaches decomposed
    data, and a decomposed query does not.
    """

    def test_the_stored_columns_are_nfc(self, search_catalogue: Session) -> None:
        tags = search_catalogue.execute(
            select(FileTags.artist_normalised).where(FileTags.artist == BEYONCE_NFD)
        ).scalar_one()
        assert tags == unicodedata.normalize("NFC", BEYONCE_NFC).casefold()
        assert tags != BEYONCE_NFD.casefold()
        path = search_catalogue.execute(
            select(File.normalised_path).where(File.relative_path.like(f"{BEYONCE_NFD}%"))
        ).scalar_one()
        assert path.startswith(BEYONCE_NFC.casefold())

    @pytest.mark.parametrize("query", ["ORBITAL", "OrBiTaL", "orbital", "oRBITAL FOREVER"])
    def test_case_is_ignored(self, client: Any, query: str) -> None:
        assert _search(client, query) == {"Rips/Batch7/track01.mp3"}

    def test_case_is_ignored_per_term(self, client: Any) -> None:
        assert _search(client, "ORBITAL Forever") == _search(client, "orbital FOREVER")
        assert _search(client, "ORBITAL Forever") == {"Rips/Batch7/track01.mp3"}

    def test_a_precomposed_query_finds_decomposed_data(self, client: Any) -> None:
        found = _search(client, BEYONCE_NFC)
        assert found == {f"{BEYONCE_NFD}/Lemonade/01 Formation.mp3"}
        assert _search(client, BEYONCE_NFC.upper()) == found
        assert _search(client, f"{BEYONCE_NFC} lemonade") == found

    def test_a_decomposed_query_does_not_reach_normalised_data(self, client: Any) -> None:
        """Pinned current behaviour, unchanged by WORK-033; see the report."""
        assert _search(client, BEYONCE_NFD) == set()

    def test_casefold_expands_eszett(self, client: Any) -> None:
        found = _search(client, "straße")
        assert "Strasse/Songs/01 Street.mp3" in found
        assert _search(client, "STRASSE") == found
        assert _search(client, "STRAẞE") == found

    def test_the_selection_endpoint_agrees(self, client: Any) -> None:
        for query in (BEYONCE_NFC, BEYONCE_NFD, "ORBITAL Forever", "straße"):
            assert _ids_to_paths(client, _selected(client, query)) == _search(client, query), query


class TestTermBound:
    """Eight terms are accepted, nine refused, on every endpoint using the builder."""

    @staticmethod
    def _terms(count: int) -> str:
        return " ".join(["prince"] * count)

    def test_exactly_the_limit_is_accepted_by_the_listing(self, client: Any) -> None:
        assert _search(client, self._terms(MAX_SEARCH_TERMS)) == _search(client, "prince")

    def test_one_past_the_limit_is_a_422_on_the_listing(self, client: Any) -> None:
        response = client.get(FILES, params={"search": self._terms(MAX_SEARCH_TERMS + 1)})
        assert response.status_code == 422
        assert str(MAX_SEARCH_TERMS) in response.json()["message"]

    def test_exactly_the_limit_is_accepted_by_the_selection(self, client: Any) -> None:
        response = client.post(SELECTION, json={"search": self._terms(MAX_SEARCH_TERMS)})
        assert response.status_code == 200
        assert response.json()["count"] == len(_search(client, "prince"))

    def test_one_past_the_limit_is_a_422_on_the_selection(self, client: Any) -> None:
        response = client.post(SELECTION, json={"search": self._terms(MAX_SEARCH_TERMS + 1)})
        assert response.status_code == 422
        assert str(MAX_SEARCH_TERMS) in response.json()["message"]

    def test_extra_whitespace_does_not_count_towards_the_limit(self, client: Any) -> None:
        padded = "    ".join(["prince"] * MAX_SEARCH_TERMS)
        assert _search(client, padded) == _search(client, "prince")

    def test_the_bound_is_not_a_truncation(self, client: Any) -> None:
        """A ninth term that would exclude everything must refuse, not be dropped."""
        response = client.get(
            FILES, params={"search": self._terms(MAX_SEARCH_TERMS) + " nosuchword"}
        )
        assert response.status_code == 422

    def test_a_refused_query_is_refused_alongside_a_browse_filter(self, client: Any) -> None:
        response = client.get(
            FILES, params={"artist": "prince", "search": self._terms(MAX_SEARCH_TERMS + 1)}
        )
        assert response.status_code == 422


class TestQueryLengthLimit:
    """256 characters on both endpoints; the selection limit is new in 0.3.10."""

    def test_the_limit_itself_is_accepted_by_the_listing(self, client: Any) -> None:
        assert _search(client, "a" * 256) == set()

    def test_one_past_the_limit_is_a_422_on_the_listing(self, client: Any) -> None:
        assert client.get(FILES, params={"search": "a" * 257}).status_code == 422

    def test_the_limit_itself_is_accepted_by_the_selection(self, client: Any) -> None:
        response = client.post(SELECTION, json={"search": "a" * 256})
        assert response.status_code == 200
        assert response.json()["count"] == 0

    def test_one_past_the_limit_is_a_422_on_the_selection(self, client: Any) -> None:
        response = client.post(SELECTION, json={"search": "a" * 257})
        assert response.status_code == 422

    def test_a_long_query_of_few_terms_within_the_limit_is_accepted(self, client: Any) -> None:
        query = " ".join(["b" * 31] * 8)
        assert len(query) <= 256
        assert _search(client, query) == set()

    def test_many_short_terms_within_the_length_limit_hit_the_term_bound(self, client: Any) -> None:
        """256 characters would allow ~128 terms; the term bound is what stops that."""
        query = " ".join(["a"] * 100)
        assert len(query) <= 256
        assert client.get(FILES, params={"search": query}).status_code == 422
        assert client.post(SELECTION, json={"search": query}).status_code == 422


class TestDrillDownCombinedWithSearch:
    """Artist and album browse are exact matches; search is a multi-term condition."""

    def test_artist_drill_down_with_a_multi_term_search(self, client: Any) -> None:
        assert _search(client, "purple crazy", artist="prince") == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3"
        }

    def test_artist_drill_down_excludes_a_search_hit_by_another_artist(self, client: Any) -> None:
        """ "orbital" matches an Orbital file, but the drill-down is Prince."""
        assert _search(client, "batch7 orbital", artist="prince") == set()
        assert _search(client, "batch7 orbital", artist="orbital") == {"Rips/Batch7/track01.mp3"}

    def test_the_artist_filter_is_exact_not_a_substring(self, client: Any) -> None:
        assert _search(client, "hits", artist="various") != set()
        assert _search(client, "hits", artist="vari") == set()

    def test_album_drill_down_with_a_multi_term_search(self, client: Any) -> None:
        assert _search(client, "prince take", album="purple rain") == {
            "Prince/Purple Rain/02 Take Me With U.mp3"
        }

    def test_album_drill_down_with_a_term_matching_a_different_album(self, client: Any) -> None:
        assert _search(client, "prince 1999 purple", album="purple rain") == set()
        assert _search(client, "prince 1999", album="1999") == {"Prince/1999/01 1999.mp3"}

    def test_artist_and_album_together_with_a_multi_term_search(self, client: Any) -> None:
        assert _search(client, "prince crazy", artist="prince", album="purple rain") == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3"
        }
        assert _search(client, "prince crazy", artist="prince", album="1999") == set()

    def test_a_drill_down_value_is_matched_case_insensitively(self, client: Any) -> None:
        assert _search(client, "prince crazy", artist="PRINCE") == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3"
        }

    def test_a_search_term_with_a_metacharacter_inside_a_drill_down(self, client: Any) -> None:
        assert _search(client, "100% opener", album="100% hits") == {
            "Various/Hits/100% Hits/01 Opener.mp3"
        }
        assert _search(client, "100%", album="1000 hits") == set()

    def test_the_selection_freezes_a_drill_down_plus_search(self, client: Any) -> None:
        response = client.post(
            SELECTION, json={"artist": "prince", "album": "purple rain", "search": "prince crazy"}
        )
        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        assert body["filter"]["search"] == "prince crazy"
        assert _ids_to_paths(client, set(body["file_ids"])) == {
            "Prince/Purple Rain/01 Lets Go Crazy.mp3"
        }

    def test_the_browse_count_matches_the_drill_down_listing(self, client: Any) -> None:
        """The number on the row is the number the row opens, search or not."""
        groups = client.get(f"{API_PREFIX}/catalogue/browse", params={"by": "artist"}).json()
        prince = next(g for g in groups["groups"] if g["value"] == "prince")
        assert len(_search(client, "", artist=prince["value"])) == prince["files"]
