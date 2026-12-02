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


class TestProgressLinesCannotFailAJob:
    """A progress line is a display detail and must never cost a job.

    Release 0.3's analysis line is longer than release 0.2's scan line and
    overflowed ``job.progress_stage``, which is ``varchar(64)``. The checkpoint
    raised ``DataError`` — not an ``OSError``, so it escaped the handler — and
    failed an analysis run that had computed all its evidence correctly. It only
    showed up against the real stack, because the column limit is a property of
    PostgreSQL and not of the builder.

    Truncation lives in the queue rather than in each handler, so a future
    handler cannot reintroduce it.
    """

    def test_an_over_length_stage_is_truncated_to_the_column(self) -> None:
        from sqlalchemy import String

        from trackledger.jobs.queue import _fit_stage
        from trackledger.persistence.models import Job

        column_type = Job.__table__.columns["progress_stage"].type
        assert isinstance(column_type, String)
        limit = column_type.length
        assert limit is not None
        fitted = _fit_stage("x" * (limit * 3))
        assert len(fitted) <= limit

    def test_a_short_stage_is_left_alone(self) -> None:
        from trackledger.jobs.queue import _fit_stage

        assert _fit_stage("scanning") == "scanning"

    def test_truncation_is_visible_rather_than_silent(self) -> None:
        """So a reader knows the line was shortened, not cut off mid-thought."""
        from trackledger.jobs.queue import _fit_stage

        assert _fit_stage("y" * 500).endswith("…")

    def test_the_analysis_progress_line_fits_at_the_owners_scale(self) -> None:
        """50,140 files means six-digit counts in every position."""
        from trackledger.analysis.engine import AnalysisProgress, describe_progress
        from trackledger.jobs.queue import _fit_stage

        progress = AnalysisProgress(
            stage="fingerprint evidence",
            current=50_140,
            total=50_140,
            evidence_computed=43_502,
            evidence_reused=1_207,
            evidence_unsupported=495,
            evidence_unavailable=12,
            evidence_failed=38,
            pairs_recorded=204_311,
            groups_built=9_765,
            blocks_capped=4,
        )
        line = describe_progress(progress)
        # It is allowed to be truncated; it is not allowed to fail.
        assert _fit_stage(line)
        # And the stage name itself must survive, because that is the part a
        # person watching the Jobs page is actually reading.
        assert _fit_stage(line).startswith("fingerprint evidence")

    def test_every_analysis_counter_reaches_the_line(self) -> None:
        """The defect 0.2.6 fixed, guarded for the analysis line too.

        A counter added to ``AnalysisProgress`` and not to the line would go
        quiet exactly when it mattered — which is how a promotion scan came to
        report "0 new" while reading 1,702 files.
        """
        from trackledger.analysis.engine import AnalysisProgress, describe_progress

        counters = [
            name
            for name in AnalysisProgress().__dict__
            if name.startswith("evidence_")
            or name in {"pairs_recorded", "groups_built", "blocks_capped"}
        ]
        assert counters
        for name in counters:
            progress = AnalysisProgress(stage="probing")
            setattr(progress, name, 7)
            assert "7" in describe_progress(progress), f"{name} never reaches the line"
