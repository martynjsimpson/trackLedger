"""The one line of live progress the Jobs page shows during a scan.

This exists because the line was wrong, in a way that only showed up on the
scan it mattered most for.

Before 0.2.5 it reported files seen, added and unchanged. That was complete
when it was written: every file a scan could do anything about was added or
unchanged, and the rest were inventoried in silence. 0.2.5 added promotion —
reading a file that was already catalogued, is unchanged on disk, and whose
format this release learned to read — and that file is neither added nor
unchanged. So the scan that reads 1,702 newly supported files reported
``0 new``, on the one screen the owner watches while waiting for exactly that
number.

The counters themselves were right throughout; the sentence describing them
was not. These tests pin the sentence.
"""

from __future__ import annotations

from trackledger.catalogue.scanner import ScanProgress
from trackledger.jobs.scan_handler import _OUTCOMES, describe_progress


class TestItReportsEveryOutcome:
    def test_a_promotion_is_not_reported_as_nothing(self) -> None:
        """The defect, pinned. 1,702 files were read; "0 new" said otherwise."""
        line = describe_progress(
            ScanProgress(
                files_seen=50_100,
                files_promoted=1_702,
                files_unchanged=43_462,
                files_unsupported=4_936,
            )
        )
        assert "1,702 newly readable" in line
        assert "0 new" not in line

    def test_added_and_promoted_are_worded_differently(self) -> None:
        """ "New" means it was not in the catalogue. "Newly readable" means it
        was, and nothing about the file changed — only what we can read."""
        added = describe_progress(ScanProgress(files_seen=1, files_added=1))
        promoted = describe_progress(ScanProgress(files_seen=1, files_promoted=1))
        assert added != promoted
        assert "new" in added
        assert "newly readable" in promoted

    def test_unsupported_files_are_visible(self) -> None:
        """6,638 of the owner's files were inventoried and never mentioned."""
        line = describe_progress(ScanProgress(files_seen=50_100, files_unsupported=6_638))
        assert "6,638 not analysed" in line

    def test_failures_are_visible(self) -> None:
        line = describe_progress(ScanProgress(files_seen=100, files_added=90, files_failed=10))
        assert "10 failed" in line

    def test_every_outcome_counter_is_reported(self) -> None:
        """A counter added to ScanProgress and not to _OUTCOMES would be
        invisible here — which is exactly how the original defect happened."""
        reported = {attribute for attribute, _ in _OUTCOMES}
        tracked = {
            name
            for name in vars(ScanProgress())
            if name.startswith("files_") and name != "files_seen"
        }
        assert tracked <= reported, f"not reported on the Jobs page: {tracked - reported}"


class TestItStaysReadable:
    def test_an_ordinary_rescan_is_short(self) -> None:
        """Zero-valued outcomes are omitted, so the common case stays legible."""
        line = describe_progress(ScanProgress(files_seen=50_100, files_unchanged=43_462))
        assert line == "50,100 files · 43,462 unchanged"

    def test_the_start_of_a_scan_claims_nothing(self) -> None:
        assert describe_progress(ScanProgress()) == "0 files"

    def test_counts_are_grouped_for_a_large_library(self) -> None:
        """50100 is harder to read at a glance than 50,100, and this line is
        read at a glance or not at all."""
        assert "50,100 files" in describe_progress(ScanProgress(files_seen=50_100))


class TestItReconciles:
    def test_the_reported_outcomes_sum_to_the_files_seen(self) -> None:
        """The whole point of listing them: a reader can add them up and get
        the number in front of "files"."""
        progress = ScanProgress(
            files_seen=50_100,
            files_added=10,
            files_updated=20,
            files_promoted=1_702,
            files_unchanged=43_452,
            files_unsupported=4_906,
            files_failed=10,
        )
        assert (
            progress.files_added
            + progress.files_updated
            + progress.files_promoted
            + progress.files_unchanged
            + progress.files_unsupported
            + progress.files_failed
            == progress.files_seen
        )
        line = describe_progress(progress)
        for value in (
            "10 new",
            "20 updated",
            "1,702 newly readable",
            "43,452 unchanged",
            "4,906 not analysed",
            "10 failed",
        ):
            assert value in line
