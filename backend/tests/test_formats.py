"""The format registry, and the two places that must not disagree with it.

Support for a format used to be asserted twice — a suffix set in the traversal
and an ``!= ".mp3"`` test in the observer — and there is now a third interested
party, migration ``0003``, which classifies existing files by extension and
cannot import the registry because a migration is history and must keep working
against code that has moved on.

So the registry is the single declaration, and these tests are what stop the
copies drifting from it.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trackledger.catalogue import traversal
from trackledger.catalogue.formats import (
    ANCILLARY_SUFFIXES,
    SUPPORTED_FORMATS,
    SUPPORTED_SUFFIXES,
    UNSUPPORTED_AUDIO_SUFFIXES,
    AudioCodec,
    Container,
    classify_suffix,
    reader_version_for,
    support_for,
)
from trackledger.persistence.catalogue import FileKind

_MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "trackledger"
    / "migrations"
    / "versions"
    / "0003_native_format_support.py"
)


class TestScope:
    """Release 0.2.5 reads three formats, and deliberately not a fourth."""

    def test_exactly_three_formats_are_supported(self) -> None:
        assert {".mp3", ".flac", ".m4a"} == SUPPORTED_SUFFIXES

    @pytest.mark.parametrize(
        "suffix",
        [".wav", ".wma", ".aac", ".mp4", ".ogg", ".opus", ".m4b", ".ape", ".m4p"],
    )
    def test_other_audio_is_not_quietly_included(self, suffix: str) -> None:
        """Each of these would need its own verified reader and, later, writer."""
        assert support_for(suffix) is None
        assert classify_suffix(suffix) is FileKind.AUDIO_UNSUPPORTED

    @pytest.mark.parametrize("suffix", [".MP3", ".Flac", ".M4A", ".fLaC"])
    def test_extensions_are_case_insensitive(self, suffix: str) -> None:
        """A library assembled over twenty years has all of these spellings."""
        assert support_for(suffix) is not None
        assert classify_suffix(suffix) is FileKind.AUDIO_SUPPORTED

    def test_containers_and_codecs_are_distinct_concepts(self) -> None:
        """One container holds two codecs, which is why they are separate columns."""
        m4a = support_for(".m4a")
        assert m4a is not None
        assert m4a.container is Container.MP4
        assert AudioCodec.AAC.is_lossless is False
        assert AudioCodec.ALAC.is_lossless is True
        # Same container, opposite quality story.
        assert AudioCodec.AAC.is_lossless != AudioCodec.ALAC.is_lossless


class TestReaderVersions:
    """Per format, which is what keeps the upgrade cheap."""

    def test_mp3_stays_on_its_release_0_2_version(self) -> None:
        """Bumping this re-reads every MP3 in the library. It is a decision.

        The owner has 43,502 MP3 observations. Nothing about how MP3 is read
        changed in 0.2.5, and migration 0003 backfills the new columns from
        evidence already in the database, so a migrated revision and a freshly
        read one are identical. Re-reading them would cost a full rehash of a
        50,000-file library on a NAS to learn nothing.
        """
        assert reader_version_for(".mp3") == "0.2.0"

    def test_the_new_formats_start_at_this_release(self) -> None:
        assert reader_version_for(".flac") == "0.2.5"
        assert reader_version_for(".m4a") == "0.2.5"

    def test_an_unsupported_format_has_no_reader_version(self) -> None:
        assert reader_version_for(".wav") is None


class TestClassification:
    """The breakdown that made "you have 132 WAVs" reportable."""

    @pytest.mark.parametrize(
        ("suffix", "expected"),
        [
            (".mp3", FileKind.AUDIO_SUPPORTED),
            (".flac", FileKind.AUDIO_SUPPORTED),
            (".wav", FileKind.AUDIO_UNSUPPORTED),
            (".wma", FileKind.AUDIO_UNSUPPORTED),
            (".jpg", FileKind.ANCILLARY),
            (".m3u", FileKind.ANCILLARY),
            (".utpart", FileKind.OTHER),
            (".cpr", FileKind.OTHER),
            ("", FileKind.OTHER),
        ],
    )
    def test_classification(self, suffix: str, expected: FileKind) -> None:
        assert classify_suffix(suffix) is expected

    def test_the_four_kinds_partition_every_extension(self) -> None:
        """No extension may fall into two buckets, or the composition figures
        would double-count and stop reconciling to the catalogue total."""
        groups = [SUPPORTED_SUFFIXES, UNSUPPORTED_AUDIO_SUFFIXES, ANCILLARY_SUFFIXES]
        for index, first in enumerate(groups):
            for second in groups[index + 1 :]:
                assert not (first & second), f"overlapping suffixes: {first & second}"


class TestMigrationAgreesWithTheRegistry:
    """Migration 0003 duplicates the extension lists; a test is what keeps them true.

    The duplication is deliberate — a migration that imported the application
    would break the moment the application moved on — so the safeguard has to be
    here rather than in the migration.
    """

    def _literal(self, name: str) -> set[str]:
        source = _MIGRATION.read_text()
        match = re.search(rf"^{name} = \(\n?(.*?)\)$", source, re.MULTILINE | re.DOTALL)
        assert match, f"{name} not found in {_MIGRATION.name}"
        return set(re.findall(r'"([^"]+)"', match.group(1)))

    def test_supported_list_matches(self) -> None:
        assert self._literal("_SUPPORTED") == {s.lstrip(".") for s in SUPPORTED_SUFFIXES}

    def test_unsupported_audio_list_matches(self) -> None:
        assert self._literal("_UNSUPPORTED_AUDIO") == {
            s.lstrip(".") for s in UNSUPPORTED_AUDIO_SUFFIXES
        }

    def test_ancillary_list_matches(self) -> None:
        assert self._literal("_ANCILLARY") == {s.lstrip(".") for s in ANCILLARY_SUFFIXES}


class TestSingleDeclaration:
    """Support is declared once. These are the consumers of that declaration."""

    def test_traversal_uses_the_registry(self) -> None:
        assert traversal.SUPPORTED_SUFFIXES is SUPPORTED_SUFFIXES

    def test_every_format_names_a_container_with_a_reader(self) -> None:
        from trackledger.catalogue.observer import _READERS

        for support in SUPPORTED_FORMATS.values():
            assert support.container in _READERS, f"no reader for {support.label}"
