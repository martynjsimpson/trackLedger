"""Traversal safety.

These are the tests worth having for release 0.2. A traversal bug does not
raise — it quietly produces a wrong catalogue, or reads something it should
never have touched. Quarantine containment in particular is a CAT-11
requirement that nothing else would catch.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from trackledger.catalogue.traversal import (
    DEFAULT_QUARANTINE_DIR,
    ExclusionRules,
    SkipReason,
    TraversalResult,
    normalise_path,
    walk_library,
)


def _library(tmp_path: Path) -> Path:
    root = tmp_path / "library"
    (root / "Artist").mkdir(parents=True)
    (root / "Artist" / "a.mp3").write_bytes(b"audio")
    (root / "Artist" / "cover.jpg").write_bytes(b"image")
    return root


def _walk(root: Path, rules: ExclusionRules) -> tuple[list[str], TraversalResult]:
    result = TraversalResult()
    found = [entry.relative_path for entry in walk_library(root, rules, result=result)]
    return sorted(found), result


class TestQuarantineContainment:
    """CAT-11. Quarantine is pruned during traversal, not filtered afterwards."""

    def test_quarantine_subtree_is_never_catalogued(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        (root / DEFAULT_QUARANTINE_DIR / "deep").mkdir(parents=True)
        (root / DEFAULT_QUARANTINE_DIR / "deep" / "hidden.mp3").write_bytes(b"x")

        found, result = _walk(root, ExclusionRules.build())

        assert not any(DEFAULT_QUARANTINE_DIR in path for path in found)
        assert (DEFAULT_QUARANTINE_DIR, SkipReason.QUARANTINED) in result.skipped

    def test_quarantine_is_reserved_before_it_exists(self, tmp_path: Path) -> None:
        """Reserved from the first scan, so a file placed there is never seen."""
        root = _library(tmp_path)
        rules = ExclusionRules.build()
        assert rules.reason_for(DEFAULT_QUARANTINE_DIR) is SkipReason.QUARANTINED
        _walk(root, rules)  # no quarantine directory on disk; must not error

    def test_previous_quarantine_locations_stay_excluded(self, tmp_path: Path) -> None:
        """Changing the path must not silently re-ingest what was quarantined."""
        root = _library(tmp_path)
        (root / "old_quarantine").mkdir()
        (root / "old_quarantine" / "was_quarantined.mp3").write_bytes(b"x")

        rules = ExclusionRules.build(
            quarantine_path="_quarantine", previous_quarantine_paths=["old_quarantine"]
        )
        found, _ = _walk(root, rules)
        assert not any("old_quarantine" in path for path in found)

    def test_nested_quarantine_is_excluded(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        (root / "Artist" / "_quarantine").mkdir()
        (root / "Artist" / "_quarantine" / "x.mp3").write_bytes(b"x")

        rules = ExclusionRules.build(quarantine_path="Artist/_quarantine")
        found, _ = _walk(root, rules)
        assert not any("_quarantine" in path for path in found)


class TestSymlinks:
    """Symlinks are never followed: they are how traversal escapes its root."""

    def test_symlink_to_an_outside_directory_is_refused(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "external.mp3").write_bytes(b"should never be seen")
        (root / "escape").symlink_to(outside)

        found, result = _walk(root, ExclusionRules.build())

        assert not any("escape" in path for path in found)
        assert not any("external" in path for path in found)
        assert ("escape", SkipReason.SYMLINK) in result.skipped

    def test_symlink_loop_terminates(self, tmp_path: Path) -> None:
        """A loop would hang traversal if links were followed."""
        root = _library(tmp_path)
        (root / "loop").symlink_to(root)
        found, _ = _walk(root, ExclusionRules.build())
        assert "Artist/a.mp3" in found

    def test_symlinked_file_is_refused(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        target = tmp_path / "elsewhere.mp3"
        target.write_bytes(b"x")
        (root / "Artist" / "linked.mp3").symlink_to(target)

        found, _ = _walk(root, ExclusionRules.build())
        assert "Artist/linked.mp3" not in found


class TestCoverage:
    """Partial coverage must never be mistaken for an empty library."""

    def test_unreadable_directory_makes_coverage_incomplete(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        locked = root / "locked"
        locked.mkdir()
        (locked / "x.mp3").write_bytes(b"x")
        locked.chmod(0o000)
        try:
            _, result = _walk(root, ExclusionRules.build())
            if os.geteuid() == 0:  # pragma: no cover - root ignores permissions
                pytest.skip("running as root; permissions are not enforced")
            assert result.coverage_complete is False
            assert result.inaccessible
        finally:
            locked.chmod(0o700)

    def test_clean_walk_reports_complete_coverage(self, tmp_path: Path) -> None:
        _, result = _walk(_library(tmp_path), ExclusionRules.build())
        assert result.coverage_complete is True

    def test_missing_root_raises_rather_than_reporting_empty(self, tmp_path: Path) -> None:
        """An empty result and an absent library must not look the same."""
        with pytest.raises(NotADirectoryError):
            list(walk_library(tmp_path / "absent", ExclusionRules.build()))


class TestClassification:
    def test_audio_and_ancillary_are_distinguished(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        entries = {e.relative_path: e for e in walk_library(root, ExclusionRules.build())}
        assert entries["Artist/a.mp3"].is_audio is True
        assert entries["Artist/cover.jpg"].is_ancillary is True
        assert entries["Artist/cover.jpg"].is_audio is False

    def test_exclusions_prune_whole_subtrees(self, tmp_path: Path) -> None:
        root = _library(tmp_path)
        (root / "skip" / "deep").mkdir(parents=True)
        (root / "skip" / "deep" / "x.mp3").write_bytes(b"x")

        found, _ = _walk(root, ExclusionRules.build(exclusions=["skip"]))
        assert not any(path.startswith("skip") for path in found)

    @pytest.mark.parametrize(
        ("excluded", "on_disk"),
        [("skip", "SKIP"), ("Bj\u00f6rk", "Bjo\u0308rk"), ("Bjo\u0308rk", "BJ\u00d6RK")],
    )
    def test_exclusions_ignore_capitals_and_accent_form(
        self, tmp_path: Path, excluded: str, on_disk: str
    ) -> None:
        root = _library(tmp_path)
        (root / on_disk).mkdir()
        (root / on_disk / "x.mp3").write_bytes(b"x")

        for rules in (
            ExclusionRules.build(exclusions=[excluded]),
            ExclusionRules.build(quarantine_path=excluded),
        ):
            found, _ = _walk(root, rules)
            assert not any(path.endswith("x.mp3") for path in found)


class TestNormalisation:
    def test_casefolds_and_normalises(self) -> None:
        assert normalise_path("Artist/Track.MP3") == "artist/track.mp3"

    def test_unicode_forms_collapse_to_one(self) -> None:
        """Two spellings of the same name are a collision worth detecting."""
        composed = "Björk/song.mp3"
        decomposed = "Björk/song.mp3"
        assert normalise_path(composed) == normalise_path(decomposed)
