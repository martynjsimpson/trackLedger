"""Text that a real music library contains and PostgreSQL will not accept.

These are regression tests for the failure that stopped the owner's first real
scan at 50 files of ~20,000: an ID3 frame containing a NUL byte reached the
``raw_frames`` JSONB column and PostgreSQL refused it with

    UntranslatableCharacter: \\u0000 cannot be converted to text

That is a ``DataError``, not an ``OSError``, so it escaped the scanner's
per-file handler, failed the entire scan, and discarded the uncommitted batch.
"""

from __future__ import annotations

from trackledger.catalogue.text import clean, clean_json, column_limit, fit
from trackledger.persistence.catalogue import FileTags


class TestClean:
    def test_removes_nul_characters(self) -> None:
        """The actual cause of the failed scan on a 20,000-file library."""
        assert clean("P\x00ayCount\x00") == "P ayCount"

    def test_an_all_nul_value_reads_as_absent(self) -> None:
        assert clean("\x00\x00") is None

    def test_repairs_lone_surrogates(self) -> None:
        """Filenames and frames that are not valid UTF-8 arrive like this."""
        cleaned = clean("caf\udce9")
        assert cleaned is not None
        assert "\udce9" not in cleaned
        cleaned.encode("utf-8")  # must not raise

    def test_leaves_ordinary_text_alone(self) -> None:
        assert clean("Beyoncé & JAY Z") == "Beyoncé & JAY Z"
        assert clean("Ed Sheeran ÷") == "Ed Sheeran ÷"

    def test_none_stays_none(self) -> None:
        assert clean(None) is None


class TestFit:
    def test_truncates_to_the_column(self) -> None:
        """Sixty genre values joined for display exceed varchar(256)."""
        genre = "; ".join(f"Genre {n}" for n in range(60))
        assert len(genre) > 256
        fitted = fit(genre, 256)
        assert fitted is not None
        assert len(fitted) <= 256

    def test_short_values_are_untouched(self) -> None:
        assert fit("Funk/Pop", 256) == "Funk/Pop"

    def test_no_limit_means_no_truncation(self) -> None:
        long = "x" * 10_000
        assert fit(long, None) == long


class TestCleanJson:
    def test_strips_nuls_throughout_a_frame_list(self) -> None:
        frames = [
            {"id": "TXXX", "key": "TXXX:P\x00opm", "value": "a\x00b"},
            {"id": "COMM", "value": ["one\x00", {"nested": "two\x00"}]},
        ]
        assert "\x00" not in str(clean_json(frames))

    def test_keeps_empty_strings_inside_json(self) -> None:
        """An empty value in a frame is a fact; it must not become null."""
        assert clean_json({"desc": ""}) == {"desc": ""}

    def test_leaves_non_text_alone(self) -> None:
        assert clean_json({"size_bytes": 1234, "ok": True, "missing": None}) == {
            "size_bytes": 1234,
            "ok": True,
            "missing": None,
        }


class TestColumnLimit:
    def test_reads_the_limit_from_the_model(self) -> None:
        """Derived, not repeated, so widening a column cannot leave this stale."""
        assert column_limit(FileTags, "genre") == 256
        assert column_limit(FileTags, "artist") == 512

    def test_unbounded_text_has_no_limit(self) -> None:
        assert column_limit(FileTags, "comment") is None
