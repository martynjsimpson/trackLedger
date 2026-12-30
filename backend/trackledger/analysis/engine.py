"""The duplicate-analysis run: evidence, grouping, pairs, keepers, suggestions.

Owner-initiated only. Nothing here starts on deployment, on startup, or at the
end of a scan — PRD §8.2's "no scan on deployment" discipline extended to the
first release that has something else expensive to start.

The run is a sequence of checkpointed stages, and the shape of it is the shape
of the brief's question: *which files may represent the same audio, what
evidence supports that, and which copy should I keep?*

1. **Reserve** the library, so a scan cannot rewrite revisions underneath it.
2. **Verify the mount** is the one the catalogue was built against.
3. **Compute or reuse evidence** per mechanism, per eligible revision.
4. **Group** the transitive equality relations, in SQL, without enumerating pairs.
5. **Pair** the non-transitive mechanisms, from bounded candidate blocks.
6. **Recommend** keepers for every reviewable group.
7. **Suggest** metadata and artwork a keeper is missing.

Four properties hold throughout, and each is a thing that would otherwise go
quietly wrong:

**Incremental is the normal path.** Evidence is reused when the revision, the
algorithm version and the configuration hash all match. On a settled library a
second run computes almost nothing, which is what makes analysis something the
owner can re-run after adding ten files rather than an afternoon's work.

**No transaction spans a file read.** Hashing, decoding and fingerprinting
happen outside any transaction; results are committed in bounded batches.
`TECHNICAL_ARCHITECTURE.md` §5 forbids the alternative, and on a NAS a single
file can take a long time.

**Caps are reported, never hidden.** An oversized candidate block, a pair limit
reached, a missing external program: each is counted on the run and surfaced, so
the interface can say "this is an incomplete picture and here is why" instead of
presenting a partial result as a clean one.

**Nothing is written to the library.** Every file is opened read-only. This
module contains no write, no rename and no `os.utime`, and the automated safety
tests assert the fixture bytes are unchanged after a full analysis.
"""

from __future__ import annotations

import hashlib
import itertools
import json
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, func, select

from trackledger.analysis import reservations
from trackledger.analysis.capabilities import Capability, capability_report
from trackledger.analysis.decoded import DecodeFailedError, DecodeUnsupportedError, decode_hash
from trackledger.analysis.fingerprint import (
    FingerprintFailedError,
    FingerprintTooShortError,
    decode_fingerprint,
    encode_fingerprint,
)
from trackledger.analysis.fingerprint import (
    block_keys as fingerprint_block_keys,
)
from trackledger.analysis.fingerprint import (
    compare as compare_fingerprints,
)
from trackledger.analysis.fingerprint import (
    generate as generate_fingerprint,
)
from trackledger.analysis.grouping import rebuild_groups
from trackledger.analysis.inheritance import suggest_inheritance
from trackledger.analysis.keeper import recommend_keeper
from trackledger.analysis.mount import MountIdentityChangedError, check_mount_identity
from trackledger.analysis.payload import (
    PayloadUncertainError,
    PayloadUnsupportedError,
    algorithm_for,
    extract_payload,
)
from trackledger.analysis.review import (
    audio_is_identical_for,
    candidates_for_group,
    store_recommendation,
)
from trackledger.analysis.text import (
    ALGORITHM as TEXT_ALGORITHM,
)
from trackledger.analysis.text import (
    VERSION as TEXT_VERSION,
)
from trackledger.analysis.text import (
    block_keys as text_block_keys,
)
from trackledger.analysis.text import (
    compare as compare_text,
)
from trackledger.analysis.text import (
    profile_for,
)
from trackledger.logging import get_logger
from trackledger.persistence.analysis import (
    AnalysisRun,
    AnalysisStatus,
    BlockKind,
    DuplicateEdge,
    DuplicateGroup,
    DuplicateGroupMember,
    EdgeClassification,
    EvidenceBlock,
    EvidenceMechanism,
    EvidenceStatus,
    FileEvidence,
    OperationKind,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import (
    File,
    FileKind,
    FileRevision,
    FileState,
    FileTags,
    Library,
    ParseStatus,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Sequence
    from uuid import UUID

    from sqlalchemy.orm import Session, sessionmaker

    from trackledger.config import Settings

__all__ = [
    "DEFAULT_MECHANISMS",
    "AnalysisEngine",
    "AnalysisProgress",
    "AnalysisResult",
    "ReservationLostError",
    "describe_progress",
    "run_analysis",
]


class ReservationLostError(Exception):
    """This run's exclusive hold on the library was reclaimed.

    Raised rather than carrying on, because the hold being gone means something
    else may already be scanning or analysing the same library — and two writers
    over one catalogue is the thing the reservation exists to prevent.
    """


_logger = get_logger(__name__)

#: Mechanisms a "run everything" request means. Byte equality is not in the
#: list because it is not computed: it reuses the catalogue's SHA-256 and so
#: always happens, for free, however the run was configured.
DEFAULT_MECHANISMS: tuple[EvidenceMechanism, ...] = (
    EvidenceMechanism.PAYLOAD,
    EvidenceMechanism.DECODED,
    EvidenceMechanism.FINGERPRINT,
    EvidenceMechanism.TEXT,
)

#: How many fingerprints to keep in memory while comparing. Each is a few
#: kilobytes, so this is a few megabytes — and it is bounded for the reason
#: everything here is bounded: a 50,000-file library must not become
#: 50,000 fingerprints resident.
_FINGERPRINT_CACHE_SIZE = 2048


@dataclass
class AnalysisProgress:
    """Live counts, reported through the job's checkpoint."""

    stage: str = "starting"
    files_considered: int = 0
    evidence_computed: int = 0
    evidence_reused: int = 0
    evidence_unsupported: int = 0
    evidence_unavailable: int = 0
    evidence_failed: int = 0
    groups_built: int = 0
    candidate_pairs_examined: int = 0
    pairs_recorded: int = 0
    blocks_capped: int = 0
    pairs_capped: bool = False
    recommendations: int = 0
    suggestions: int = 0
    #: Candidate pairs skipped per mechanism because the two files are already
    #: in the same equality group. Reported so the figure is visible rather
    #: than looking like candidates that were never generated.
    already_established: dict[str, int] = field(default_factory=dict)

    #: Total for the stage in progress, where one is known.
    total: int | None = None
    #: Position within the stage in progress.
    current: int = 0


@dataclass
class AnalysisResult:
    """Outcome of one analysis run."""

    analysis_run_id: UUID
    status: AnalysisStatus
    progress: AnalysisProgress
    mechanisms: tuple[EvidenceMechanism, ...]
    coverage_complete: bool
    duration_seconds: float = 0.0
    errors: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


def describe_progress(progress: AnalysisProgress) -> str:
    """One line of live progress for the Jobs page.

    Only non-zero counts appear, so an incremental run that finds nothing to do
    reads as a short line rather than a row of zeros — and the counts that
    matter on an upgrade are visible rather than buried, which is the mistake
    0.2.6 fixed on the scan's own progress line.
    """
    parts = [progress.stage]
    if progress.total:
        parts.append(f"{progress.current:,}/{progress.total:,}")
    # Short labels, and the counts that change most often first. The line is
    # truncated to the column's width when it has to be, so what comes first
    # is what survives.
    for attribute, label in (
        ("evidence_computed", "new"),
        ("evidence_reused", "reused"),
        ("evidence_failed", "failed"),
        ("evidence_unavailable", "unavailable"),
        ("evidence_unsupported", "n/a"),
        ("pairs_recorded", "pairs"),
        ("groups_built", "groups"),
        ("blocks_capped", "capped"),
    ):
        value = getattr(progress, attribute, 0)
        if value:
            parts.append(f"{value:,} {label}")
    return " · ".join(parts)


@dataclass(frozen=True, slots=True)
class _StoredEvidence:
    """The fields of a stored evidence row that decide whether it can be reused.

    Deliberately not the ORM row, and deliberately without ``value``: the value
    of a fingerprint is ~10 KB, and nothing deciding reuse reads it.
    """

    algorithm: str
    algorithm_version: str
    config_hash: str
    status: str


@dataclass(frozen=True, slots=True)
class _Subject:
    """One revision eligible for analysis, with what the mechanisms need."""

    file_id: UUID
    revision_id: UUID
    relative_path: str
    absolute_path: Path
    size_bytes: int
    parse_status: str
    container: str | None
    audio_codec: str | None
    duration_seconds: float | None
    artist: str | None
    title: str | None
    album: str | None


def _config_hash(payload: dict[str, Any]) -> str:
    """A stable hash of the configuration affecting one mechanism.

    Sorted keys and a compact separator, so the same configuration always
    hashes the same however the mapping was built. Stored with each piece of
    evidence: a threshold change has to invalidate the results it produced, and
    comparing whole configurations is what makes that true without anyone
    having to remember which settings mattered.
    """
    rendered = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(rendered.encode("utf-8")).hexdigest()[:32]


class AnalysisEngine:
    """Runs duplicate analysis for one library."""

    def __init__(
        self,
        factory: sessionmaker[Session],
        settings: Settings,
        *,
        should_stop: Callable[[], bool] | None = None,
        on_progress: Callable[[AnalysisProgress], None] | None = None,
    ) -> None:
        self._factory = factory
        self._settings = settings
        self._should_stop = should_stop or (lambda: False)
        self._next_checkpoint = 0.0
        self._on_progress = on_progress
        self._capabilities = capability_report(
            settings.ffmpeg_path, settings.fpcalc_path, settings.keyfinder_path
        )
        self._fingerprints: OrderedDict[UUID, tuple[int, ...]] = OrderedDict()
        #: The reservation this run holds, so progress reporting can renew its
        #: lease alongside the job's. A reservation that expired under a
        #: running analysis would let a scan start underneath it.
        self._reservation: reservations.ReservationHeld | None = None

    # -- the run --------------------------------------------------------------

    def run(
        self,
        library_id: UUID,
        *,
        mode: str = "incremental",
        mechanisms: Sequence[EvidenceMechanism] | None = None,
        job_id: UUID | None = None,
    ) -> AnalysisResult:
        """Analyse ``library_id``, returning what happened."""
        started = time.monotonic()
        wanted = tuple(mechanisms) if mechanisms else DEFAULT_MECHANISMS
        progress = AnalysisProgress()
        errors: list[str] = []
        detail: dict[str, Any] = {
            "capabilities": self._capabilities.as_dict(),
            "mode": mode,
        }

        with self._factory() as session, session.begin():
            library = session.get(Library, library_id)
            if library is None:
                raise ValueError(f"No such library: {library_id}")
            reservation = reservations.acquire(
                session,
                library_id,
                OperationKind.ANALYSIS,
                job_id=job_id,
                holder="analysis worker",
                lease_seconds=self._settings.job_lease_seconds,
            )
            mount = check_mount_identity(session, library_id, Path(self._settings.music_dir))
            detail["mount_identity"] = mount.as_dict()
            self._reservation = reservation
            run = AnalysisRun(
                library_id=library_id,
                job_id=job_id,
                mode=mode,
                status=AnalysisStatus.RUNNING.value,
                mechanisms=[mechanism.value for mechanism in wanted],
                detail=detail,
            )
            session.add(run)
            session.flush()
            run_id = run.id

        _logger.info(
            "analysis_started",
            analysis_run_id=str(run_id),
            mode=mode,
            mechanisms=[mechanism.value for mechanism in wanted],
        )

        status = AnalysisStatus.COMPLETED
        try:
            self._execute(library_id, run_id, mode, wanted, progress, errors, detail)
            if self._should_stop():
                status = AnalysisStatus.CANCELLED
        except MountIdentityChangedError as exc:
            _logger.error("analysis_mount_changed", analysis_run_id=str(run_id))
            errors.append(str(exc))
            status = AnalysisStatus.FAILED
        except Exception as exc:
            _logger.exception("analysis_failed", analysis_run_id=str(run_id))
            errors.append(f"{type(exc).__name__}: {exc}")
            status = AnalysisStatus.FAILED
        finally:
            with self._factory() as session, session.begin():
                reservations.release(
                    session,
                    reservation,
                    reason="released" if status is AnalysisStatus.COMPLETED else status.value,
                )
            self._reservation = None

        # Coverage is a claim about the whole library. A run that failed, was
        # cancelled, hit a cap or could not compute a mechanism it was asked
        # for cannot make that claim, and marking a review "complete" on its
        # evidence would be the dashboard lie the PRD forbids.
        coverage_complete = (
            status is AnalysisStatus.COMPLETED
            and progress.blocks_capped == 0
            and not progress.pairs_capped
            and progress.evidence_unavailable == 0
            and progress.evidence_failed == 0
        )

        duration = time.monotonic() - started
        self._finalise(run_id, status, progress, coverage_complete, errors, detail)

        _logger.info(
            "analysis_finished",
            analysis_run_id=str(run_id),
            status=status.value,
            computed=progress.evidence_computed,
            reused=progress.evidence_reused,
            groups=progress.groups_built,
            pairs=progress.pairs_recorded,
            coverage_complete=coverage_complete,
            duration_seconds=round(duration, 2),
        )

        return AnalysisResult(
            analysis_run_id=run_id,
            status=status,
            progress=progress,
            mechanisms=wanted,
            coverage_complete=coverage_complete,
            duration_seconds=duration,
            errors=errors,
            detail=detail,
        )

    def _execute(
        self,
        library_id: UUID,
        run_id: UUID,
        mode: str,
        wanted: tuple[EvidenceMechanism, ...],
        progress: AnalysisProgress,
        errors: list[str],
        detail: dict[str, Any],
    ) -> None:
        """The stages, in order, each cancellable at an item boundary."""
        subjects = self._eligible(library_id)
        progress.files_considered = len(subjects)
        detail["eligible_files"] = len(subjects)

        for mechanism in wanted:
            if self._should_stop():
                return
            self._evidence_stage(library_id, run_id, mode, mechanism, subjects, progress, errors)

        if self._should_stop():
            return

        progress.stage = "grouping identical files"
        progress.current = 0
        progress.total = None
        self._report(progress)
        with self._factory() as session, session.begin():
            built = rebuild_groups(session, library_id, run_id)
        progress.groups_built = sum(built.values())
        detail["groups_by_relation"] = built
        self._report(progress)

        if self._should_stop():
            return

        if EvidenceMechanism.FINGERPRINT in wanted:
            self._pair_stage(library_id, run_id, EvidenceMechanism.FINGERPRINT, progress, errors)
        if self._should_stop():
            return
        if EvidenceMechanism.TEXT in wanted:
            self._pair_stage(library_id, run_id, EvidenceMechanism.TEXT, progress, errors)

        if self._should_stop():
            return
        self._recommend_stage(library_id, run_id, progress, errors)

        if self._should_stop():
            return
        self._inheritance_stage(library_id, run_id, progress, errors)

    # -- eligibility ----------------------------------------------------------

    def _eligible(self, library_id: UUID) -> list[_Subject]:
        """Revisions that may participate in matching.

        Excluded, missing and quarantined files take no part, as the brief
        requires, and neither do files whose format this release does not read:
        there is nothing to compare. A file whose *parse* failed is still
        included, because its SHA-256 is real and byte equality is still a fact
        about it — what it cannot be is a keeper.

        A file that could not be opened at all is the one exception: its
        recorded hash is a placeholder, not an observation, so including it
        would group every unreadable file in the library together.
        """
        root = Path(self._settings.music_dir)
        with self._factory() as session:
            rows = session.execute(
                select(File, FileRevision, FileTags)
                .join(FileRevision, File.current_revision_id == FileRevision.id)
                .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
                .where(
                    File.library_id == library_id,
                    File.state == FileState.PRESENT.value,
                    File.kind == FileKind.AUDIO_SUPPORTED.value,
                    FileRevision.parse_status != ParseStatus.UNREADABLE.value,
                )
                .order_by(File.relative_path)
            ).all()

        return [
            _Subject(
                file_id=file.id,
                revision_id=revision.id,
                relative_path=file.relative_path,
                absolute_path=root / file.relative_path,
                size_bytes=revision.size_bytes,
                parse_status=revision.parse_status,
                container=revision.container,
                audio_codec=revision.audio_codec,
                duration_seconds=revision.duration_seconds,
                artist=tags.artist if tags else None,
                title=tags.title if tags else None,
                album=tags.album if tags else None,
            )
            for file, revision, tags in rows
        ]

    # -- evidence -------------------------------------------------------------

    def _mechanism_plan(
        self, mechanism: EvidenceMechanism, subject: _Subject
    ) -> tuple[str, str, str] | None:
        """``(algorithm, version, config hash)`` for one mechanism and file.

        ``None`` means the mechanism does not apply at all — a container with
        no payload rule, for instance — in which case no evidence row is
        written and nothing is counted. That is different from
        ``unsupported``, which records that it was considered and cannot work.
        """
        if mechanism is EvidenceMechanism.PAYLOAD:
            resolved = algorithm_for(subject.container)
            if resolved is None:
                return None
            algorithm, version = resolved
            return algorithm, version, _config_hash({})
        if mechanism is EvidenceMechanism.DECODED:
            from trackledger.analysis.decoded import ALGORITHM, SAMPLE_FORMAT, VERSION

            return (
                ALGORITHM,
                VERSION,
                _config_hash({"sample_format": SAMPLE_FORMAT}),
            )
        if mechanism is EvidenceMechanism.FINGERPRINT:
            from trackledger.analysis.fingerprint import (
                ALGORITHM,
                CHROMAPRINT_ALGORITHM,
                VERSION,
            )

            return (
                ALGORITHM,
                VERSION,
                _config_hash(
                    {
                        "length_seconds": self._settings.fingerprint_length_seconds,
                        "chromaprint_algorithm": CHROMAPRINT_ALGORITHM,
                    }
                ),
            )
        return TEXT_ALGORITHM, TEXT_VERSION, _config_hash({})

    def _evidence_stage(
        self,
        library_id: UUID,
        run_id: UUID,
        mode: str,
        mechanism: EvidenceMechanism,
        subjects: Sequence[_Subject],
        progress: AnalysisProgress,
        errors: list[str],
    ) -> None:
        """Compute or reuse one mechanism's evidence for every eligible file."""
        progress.stage = f"{mechanism.value} evidence"
        progress.current = 0
        progress.total = len(subjects)
        self._report(progress)

        existing = self._existing_evidence(library_id, mechanism)
        batch = self._settings.analysis_batch_size
        pending: list[dict[str, Any]] = []
        blocks: list[dict[str, Any]] = []

        for index, subject in enumerate(subjects, start=1):
            if self._should_stop():
                break
            progress.current = index
            self._report_if_due(progress)

            plan = self._mechanism_plan(mechanism, subject)
            if plan is None:
                continue
            algorithm, version, config_hash = plan

            previous = existing.get(subject.revision_id)
            if previous is not None and self._is_current(
                previous, algorithm, version, config_hash, mode=mode
            ):
                progress.evidence_reused += 1
                continue

            try:
                record, block_keys = self._compute(mechanism, subject, algorithm, version)
            except Exception as exc:
                # The same discipline the scanner applies per file: an awkward
                # file costs that file and nothing else.
                record = {
                    "status": EvidenceStatus.FAILED,
                    "value": None,
                    "comparison_domain": f"{algorithm}:{version}",
                    "detail": {"error": f"{type(exc).__name__}: {exc}"},
                    "duration_ms": None,
                }
                block_keys = []
                errors.append(f"{subject.relative_path}: {type(exc).__name__}: {exc}")
                _logger.warning(
                    "evidence_failed",
                    mechanism=mechanism.value,
                    path=subject.relative_path,
                    error=f"{type(exc).__name__}: {exc}",
                )

            status = record["status"]
            if status is EvidenceStatus.OK:
                progress.evidence_computed += 1
            elif status is EvidenceStatus.UNSUPPORTED:
                progress.evidence_unsupported += 1
            elif status is EvidenceStatus.UNAVAILABLE:
                progress.evidence_unavailable += 1
            else:
                progress.evidence_failed += 1

            pending.append(
                {
                    "library_id": library_id,
                    "file_id": subject.file_id,
                    "revision_id": subject.revision_id,
                    "analysis_run_id": run_id,
                    "mechanism": mechanism.value,
                    "algorithm": algorithm,
                    "algorithm_version": version,
                    "config_hash": config_hash,
                    **{
                        key: (value.value if isinstance(value, EvidenceStatus) else value)
                        for key, value in record.items()
                    },
                }
            )
            blocks.extend(
                {
                    "library_id": library_id,
                    "file_id": subject.file_id,
                    "revision_id": subject.revision_id,
                    "block_kind": (
                        BlockKind.FINGERPRINT.value
                        if mechanism is EvidenceMechanism.FINGERPRINT
                        else BlockKind.TEXT.value
                    ),
                    "block_key": key,
                }
                for key in block_keys
            )

            if len(pending) >= batch:
                self._flush(pending, blocks)
                pending, blocks = [], []
                self._report(progress)

        self._flush(pending, blocks)
        self._report(progress)

    def _existing_evidence(
        self, library_id: UUID, mechanism: EvidenceMechanism
    ) -> dict[UUID, _StoredEvidence]:
        """What is already stored for this mechanism, by revision, for reuse decisions.

        Loaded once per mechanism rather than queried per file: at 45,000 files
        that is one query instead of 45,000. Only the columns :meth:`_is_current`
        reads are selected. ``value`` is not one of them, and must stay that way:
        a fingerprint is ~10 KB, so loading it here would hold hundreds of
        megabytes of strings for the whole stage for a column nothing reads here.
        The fingerprint itself is fetched when needed by ``_fingerprint()``
        through a bounded cache.
        """
        with self._factory() as session:
            rows = session.execute(
                select(
                    FileEvidence.revision_id,
                    FileEvidence.algorithm,
                    FileEvidence.algorithm_version,
                    FileEvidence.config_hash,
                    FileEvidence.status,
                ).where(
                    FileEvidence.library_id == library_id,
                    FileEvidence.mechanism == mechanism.value,
                )
            )
            return {
                row.revision_id: _StoredEvidence(
                    algorithm=row.algorithm,
                    algorithm_version=row.algorithm_version,
                    config_hash=row.config_hash,
                    status=row.status,
                )
                for row in rows
            }

    def _is_current(
        self,
        previous: _StoredEvidence,
        algorithm: str,
        version: str,
        config_hash: str,
        *,
        mode: str,
    ) -> bool:
        """Whether stored evidence can be reused.

        **A full run reuses nothing.** That is what "full" means, and it is the
        same promise a full verification scan makes: re-read and re-hash
        everything rather than trusting a hint. The brief asks for "a
        deliberate full reanalysis option", and an option that skipped every
        piece of evidence that merely *looked* current would not be one — it
        would be an incremental run with a different name. It is the expensive
        path, deliberately, and it is the answer to "I do not trust what is
        stored".

        On an incremental run, the version and configuration must match — that
        is the whole mechanism — and then the status decides:

        - ``ok`` and ``unsupported`` are reused. Both are deterministic: the
          same bytes under the same algorithm give the same answer, and a lossy
          codec will not become losslessly comparable on a retry.
        - ``unavailable`` is retried, because it describes the *deployment* and
          not the file. Installing FFmpeg has to be enough to make decoded
          evidence appear on the next run, without a full reanalysis.
        - ``failed`` is reused. Retrying every run would mean re-decoding every
          broken file in the library for ever; a full reanalysis is how an
          owner says "try the broken ones again".
        """
        if mode == "full":
            return False
        if (
            previous.algorithm != algorithm
            or previous.algorithm_version != version
            or previous.config_hash != config_hash
        ):
            return False
        return previous.status != EvidenceStatus.UNAVAILABLE.value

    def _compute(
        self,
        mechanism: EvidenceMechanism,
        subject: _Subject,
        algorithm: str,
        version: str,
    ) -> tuple[dict[str, Any], list[str]]:
        """Obtain one piece of evidence, with its blocking keys.

        Returns the row values and any blocking keys. Never raises for an
        expected outcome — an unsupported codec, a missing program, a malformed
        file — because those are results to record rather than errors.
        """
        domain = f"{algorithm}:{version}"

        if mechanism is EvidenceMechanism.TEXT:
            profile = profile_for(
                artist=subject.artist,
                title=subject.title,
                album=subject.album,
                relative_path=subject.relative_path,
                duration_seconds=subject.duration_seconds,
            )
            if not profile.has_text:
                return (
                    {
                        "status": EvidenceStatus.UNSUPPORTED,
                        "value": None,
                        "comparison_domain": domain,
                        "detail": {
                            "reason": (
                                "no artist, title or usable filename, so there is nothing "
                                "to generate text candidates from. Its fingerprint is the "
                                "evidence for this file."
                            )
                        },
                        "duration_ms": None,
                    },
                    [],
                )
            fingerprint_of_text = hashlib.sha256(
                f"{profile.artist}|{profile.title}|{profile.stem}|"
                f"{sorted(profile.version_tokens)}".encode()
            ).hexdigest()
            return (
                {
                    "status": EvidenceStatus.OK,
                    "value": fingerprint_of_text,
                    "comparison_domain": domain,
                    "detail": {
                        "artist": profile.artist,
                        "title": profile.title,
                        "album": profile.album,
                        "stem": profile.stem,
                        "duration_seconds": profile.duration_seconds,
                        "version_tokens": sorted(profile.version_tokens),
                    },
                    "duration_ms": None,
                },
                text_block_keys(profile),
            )

        if subject.parse_status != ParseStatus.OK.value:
            return (
                {
                    "status": EvidenceStatus.UNSUPPORTED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {
                        "reason": (
                            f"this file's parse status is '{subject.parse_status}', so "
                            "nothing could be read from its audio. Byte equality still "
                            "applies to it."
                        )
                    },
                    "duration_ms": None,
                },
                [],
            )

        if mechanism is EvidenceMechanism.PAYLOAD:
            return self._compute_payload(subject, domain)
        if mechanism is EvidenceMechanism.DECODED:
            return self._compute_decoded(subject, domain)
        return self._compute_fingerprint(subject, domain)

    def _compute_payload(self, subject: _Subject, domain: str) -> tuple[dict[str, Any], list[str]]:
        started = time.monotonic()
        try:
            result = extract_payload(
                subject.absolute_path,
                subject.container or "",
                file_size=subject.size_bytes,
            )
        except PayloadUnsupportedError as exc:
            return (
                {
                    "status": EvidenceStatus.UNSUPPORTED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": int((time.monotonic() - started) * 1000),
                },
                [],
            )
        except (PayloadUncertainError, OSError) as exc:
            return (
                {
                    "status": EvidenceStatus.FAILED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": int((time.monotonic() - started) * 1000),
                },
                [],
            )
        return (
            {
                "status": EvidenceStatus.OK,
                "value": result.digest,
                "comparison_domain": result.comparison_domain,
                "detail": {"payload_bytes": result.payload_bytes, **result.detail},
                "duration_ms": int((time.monotonic() - started) * 1000),
            },
            [],
        )

    def _compute_decoded(self, subject: _Subject, domain: str) -> tuple[dict[str, Any], list[str]]:
        if not self._settings.decoded_comparison_enabled:
            return (
                {
                    "status": EvidenceStatus.UNAVAILABLE,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {
                        "reason": (
                            "decoded-audio comparison is switched off for this deployment "
                            "(TRACKLEDGER_DECODED_COMPARISON_ENABLED)"
                        )
                    },
                    "duration_ms": None,
                },
                [],
            )
        if not self._capabilities.available(Capability.DECODE_AUDIO):
            return (
                {
                    "status": EvidenceStatus.UNAVAILABLE,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {
                        "reason": self._capabilities.reason_unavailable(Capability.DECODE_AUDIO)
                    },
                    "duration_ms": None,
                },
                [],
            )

        try:
            result = decode_hash(
                subject.absolute_path,
                codec=subject.audio_codec,
                ffmpeg_path=self._settings.ffmpeg_path,
                timeout_seconds=self._settings.analysis_subprocess_timeout_seconds,
            )
        except DecodeUnsupportedError as exc:
            return (
                {
                    "status": EvidenceStatus.UNSUPPORTED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": None,
                },
                [],
            )
        except (DecodeFailedError, OSError) as exc:
            return (
                {
                    "status": EvidenceStatus.FAILED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": None,
                },
                [],
            )
        return (
            {
                "status": EvidenceStatus.OK,
                "value": result.digest,
                "comparison_domain": result.comparison_domain,
                "detail": {
                    "sample_rate_hz": result.sample_rate_hz,
                    "channels": result.channels,
                    "sample_count": result.sample_count,
                    "pcm_bytes": result.pcm_bytes,
                    **result.detail,
                },
                "duration_ms": result.duration_ms,
            },
            [],
        )

    def _compute_fingerprint(
        self, subject: _Subject, domain: str
    ) -> tuple[dict[str, Any], list[str]]:
        if not self._capabilities.available(Capability.FINGERPRINT):
            return (
                {
                    "status": EvidenceStatus.UNAVAILABLE,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {
                        "reason": self._capabilities.reason_unavailable(Capability.FINGERPRINT)
                    },
                    "duration_ms": None,
                },
                [],
            )
        try:
            result = generate_fingerprint(
                subject.absolute_path,
                fpcalc_path=self._settings.fpcalc_path,
                length_seconds=self._settings.fingerprint_length_seconds,
                timeout_seconds=self._settings.analysis_subprocess_timeout_seconds,
                duration_seconds=subject.duration_seconds,
            )
        except FingerprintTooShortError as exc:
            # A property of the file, not a failure: it will never become
            # describable, so recording it as failed would re-attempt it on
            # every full reanalysis and mark coverage incomplete over a file
            # that is perfectly fine.
            return (
                {
                    "status": EvidenceStatus.UNSUPPORTED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": None,
                },
                [],
            )
        except (FingerprintFailedError, OSError) as exc:
            return (
                {
                    "status": EvidenceStatus.FAILED,
                    "value": None,
                    "comparison_domain": domain,
                    "detail": {"reason": str(exc)},
                    "duration_ms": None,
                },
                [],
            )
        return (
            {
                "status": EvidenceStatus.OK,
                "value": encode_fingerprint(result.fingerprint),
                "comparison_domain": result.comparison_domain,
                "detail": {
                    "truncated": result.truncated,
                    **result.detail,
                },
                "duration_ms": result.duration_ms,
            },
            fingerprint_block_keys(result.fingerprint),
        )

    def _flush(self, pending: list[dict[str, Any]], blocks: list[dict[str, Any]]) -> None:
        """Commit a batch of evidence and its blocking keys.

        Replaces rather than merges: a new reading of a revision's evidence
        supersedes the old one entirely, and leaving stale blocking keys behind
        would keep generating candidates from a fingerprint that no longer
        exists.
        """
        if not pending and not blocks:
            return
        revision_ids = [row["revision_id"] for row in pending]
        with self._factory() as session, session.begin():
            if revision_ids:
                mechanisms = {row["mechanism"] for row in pending}
                session.execute(
                    delete(FileEvidence).where(
                        FileEvidence.revision_id.in_(revision_ids),
                        FileEvidence.mechanism.in_(mechanisms),
                    )
                )
                block_kinds = {row["block_kind"] for row in blocks}
                if block_kinds:
                    session.execute(
                        delete(EvidenceBlock).where(
                            EvidenceBlock.revision_id.in_(revision_ids),
                            EvidenceBlock.block_kind.in_(block_kinds),
                        )
                    )
                session.flush()
                session.bulk_insert_mappings(FileEvidence, pending)
            if blocks:
                session.bulk_insert_mappings(EvidenceBlock, blocks)

    # -- candidate pairs ------------------------------------------------------

    def _pair_stage(
        self,
        library_id: UUID,
        run_id: UUID,
        mechanism: EvidenceMechanism,
        progress: AnalysisProgress,
        errors: list[str],
    ) -> None:
        """Generate and compare candidate pairs for one non-transitive mechanism.

        Block by block, so only one block's evidence is ever resident. A block
        larger than the configured cap is **counted and skipped**, not
        truncated: expanding half of a 2,000-file block would produce an
        arbitrary subset of its pairs and present it as the answer.
        """
        kind = (
            BlockKind.FINGERPRINT if mechanism is EvidenceMechanism.FINGERPRINT else BlockKind.TEXT
        )
        progress.stage = f"{mechanism.value} candidates"
        progress.current = 0
        progress.total = None
        self._report(progress)

        config_hash = _config_hash(self._settings.analysis_thresholds)
        seen: set[tuple[UUID, UUID]] = set()
        recorded = 0
        already_established = 0
        max_pairs = self._settings.analysis_max_pairs_per_run
        batch: list[dict[str, Any]] = []

        existing = self._existing_edges(library_id, mechanism, config_hash)
        # Which revisions already share an equality group. A pair proven equal
        # by bytes, payload or decoded samples is not *also* an acoustic
        # candidate: it is one relationship with several kinds of evidence, and
        # listing it twice is exactly the "five unrelated duplicate lists"
        # and "overlapping evidence counted as multiple removable copies" the
        # brief rules out. The fingerprint is still recorded against each file
        # and shown on the group; it simply does not open a second question.
        membership = self._equality_membership(library_id)

        for block_key, revision_ids in self._blocks(library_id, kind):
            if self._should_stop():
                break
            self._report_if_due(progress)
            if len(revision_ids) > self._settings.analysis_max_block_size:
                progress.blocks_capped += 1
                _logger.info(
                    "candidate_block_capped",
                    mechanism=mechanism.value,
                    block_key=block_key,
                    members=len(revision_ids),
                    cap=self._settings.analysis_max_block_size,
                )
                continue

            pairs = [
                (a, b) if str(a) < str(b) else (b, a)
                for a, b in itertools.combinations(revision_ids, 2)
            ]
            per_file: dict[UUID, int] = {}
            for pair in pairs:
                progress.current = progress.candidate_pairs_examined
                self._report_if_due(progress)
                if pair in seen:
                    continue
                # Bound the contribution of any one file, so a popular title
                # cannot dominate the run's pair budget.
                if (
                    per_file.get(pair[0], 0) >= self._settings.analysis_max_candidates_per_file
                    or per_file.get(pair[1], 0) >= self._settings.analysis_max_candidates_per_file
                ):
                    continue
                seen.add(pair)
                per_file[pair[0]] = per_file.get(pair[0], 0) + 1
                per_file[pair[1]] = per_file.get(pair[1], 0) + 1

                if recorded >= max_pairs:
                    progress.pairs_capped = True
                    break
                if pair in existing:
                    progress.candidate_pairs_examined += 1
                    continue

                left = membership.get(pair[0])
                if left and left & membership.get(pair[1], frozenset()):
                    already_established += 1
                    progress.candidate_pairs_examined += 1
                    continue

                progress.candidate_pairs_examined += 1
                try:
                    edge = self._compare_pair(library_id, run_id, mechanism, config_hash, pair)
                except Exception as exc:
                    errors.append(f"pair {pair[0]}~{pair[1]}: {type(exc).__name__}: {exc}")
                    continue
                if edge is not None:
                    batch.append(edge)
                    recorded += 1
                    progress.pairs_recorded += 1

                if len(batch) >= self._settings.analysis_batch_size:
                    self._store_edges(batch)
                    batch = []
                    progress.current = progress.candidate_pairs_examined
                    self._report(progress)

            if progress.pairs_capped:
                _logger.warning(
                    "analysis_pair_cap_reached",
                    mechanism=mechanism.value,
                    cap=max_pairs,
                    detail="coverage is incomplete and is reported as such",
                )
                break

        self._store_edges(batch)
        progress.current = progress.candidate_pairs_examined
        progress.already_established[mechanism.value] = already_established
        if already_established:
            _logger.info(
                "candidate_pairs_already_established",
                mechanism=mechanism.value,
                count=already_established,
                detail=(
                    "these pairs are already in an equality group, so they were not "
                    "recorded again as candidates"
                ),
            )
        self._report(progress)

    def _equality_membership(self, library_id: UUID) -> dict[UUID, frozenset[UUID]]:
        """Revision to the equality groups it belongs to.

        Loaded once per pair stage rather than queried per pair. Memberships
        are linear in files — a group of 500 contributes 500 rows, not 124,750
        — so this is a few tens of thousands of entries at the owner's scale,
        and it turns a per-pair database round trip into a set intersection.
        """
        with self._factory() as session:
            rows = session.execute(
                select(DuplicateGroupMember.revision_id, DuplicateGroupMember.group_id)
                .join(DuplicateGroup, DuplicateGroup.id == DuplicateGroupMember.group_id)
                .where(DuplicateGroup.library_id == library_id)
            ).all()
        built: dict[UUID, set[UUID]] = {}
        for revision_id, group_id in rows:
            built.setdefault(revision_id, set()).add(group_id)
        return {revision_id: frozenset(groups) for revision_id, groups in built.items()}

    def _blocks(self, library_id: UUID, kind: BlockKind) -> Iterator[tuple[str, list[UUID]]]:
        """Candidate blocks with two or more members, one at a time.

        Grouped in the database rather than in Python: the whole point of
        blocking is to avoid materialising anything proportional to the library
        squared, and ``array_agg`` returns only the keys that actually have
        company.
        """
        with self._factory() as session:
            rows = session.execute(
                select(
                    EvidenceBlock.block_key,
                    func.array_agg(EvidenceBlock.revision_id),
                )
                .join(File, File.id == EvidenceBlock.file_id)
                .join(FileRevision, FileRevision.id == File.current_revision_id)
                .where(
                    File.library_id == library_id,
                    File.state == FileState.PRESENT.value,
                    File.kind == FileKind.AUDIO_SUPPORTED.value,
                    FileRevision.parse_status != ParseStatus.UNREADABLE.value,
                    EvidenceBlock.revision_id == File.current_revision_id,
                    EvidenceBlock.library_id == library_id,
                    EvidenceBlock.block_kind == kind.value,
                )
                .group_by(EvidenceBlock.block_key)
                .having(func.count() > 1)
                .order_by(func.count())
            ).all()
        for block_key, revision_ids in rows:
            yield block_key, list(revision_ids)

    def _existing_edges(
        self, library_id: UUID, mechanism: EvidenceMechanism, config_hash: str
    ) -> set[tuple[UUID, UUID]]:
        """Pairs already compared under the current version and configuration.

        A revision is immutable, so an edge computed from the same two
        revisions with the same method version and thresholds is still correct.
        Skipping those is what makes a rerun cheap — and is also what stops a
        rerun resurrecting a pair the owner has already rejected, because
        nothing about it is recomputed or reset.
        """
        from trackledger.analysis.fingerprint import VERSION as FINGERPRINT_VERSION

        version = (
            FINGERPRINT_VERSION if mechanism is EvidenceMechanism.FINGERPRINT else TEXT_VERSION
        )
        with self._factory() as session:
            rows = session.execute(
                select(DuplicateEdge.revision_a_id, DuplicateEdge.revision_b_id).where(
                    DuplicateEdge.library_id == library_id,
                    DuplicateEdge.method == mechanism.value,
                    DuplicateEdge.method_version == version,
                    DuplicateEdge.config_hash == config_hash,
                )
            ).all()
        return {(a, b) for a, b in rows}

    def _compare_pair(
        self,
        library_id: UUID,
        run_id: UUID,
        mechanism: EvidenceMechanism,
        config_hash: str,
        pair: tuple[UUID, UUID],
    ) -> dict[str, Any] | None:
        """Compare one candidate pair, or return ``None`` to record nothing.

        ``None`` is the common case and the important one: most candidates
        generated by blocking are not matches, and recording a row for every
        one of them would turn a recall mechanism into a million-row table
        nobody can review.
        """
        if mechanism is EvidenceMechanism.FINGERPRINT:
            return self._compare_fingerprint_pair(library_id, run_id, config_hash, pair)
        return self._compare_text_pair(library_id, run_id, config_hash, pair)

    def _compare_fingerprint_pair(
        self,
        library_id: UUID,
        run_id: UUID,
        config_hash: str,
        pair: tuple[UUID, UUID],
    ) -> dict[str, Any] | None:
        from trackledger.analysis.fingerprint import VERSION as FINGERPRINT_VERSION

        left = self._fingerprint(pair[0])
        right = self._fingerprint(pair[1])
        if left is None or right is None:
            return None

        comparison = compare_fingerprints(left, right)
        if comparison is None or comparison.score < self._settings.fingerprint_candidate_threshold:
            return None

        durations = self._durations(pair)
        longer = max((value for value in durations if value is not None), default=None)
        delta = (
            abs(durations[0] - durations[1])
            if durations[0] is not None and durations[1] is not None
            else None
        )
        duration_agrees = (
            delta is not None
            and longer is not None
            and longer > 0
            and delta <= max(2.0, longer * self._settings.fingerprint_duration_tolerance)
        )

        # Three conditions together, never one alone. A short prefix match is
        # exactly what a radio edit against an extended mix looks like, and
        # alternate mixes share introductions constantly.
        if (
            comparison.score >= self._settings.fingerprint_match_threshold
            and comparison.coverage >= self._settings.fingerprint_min_coverage
            and duration_agrees
        ):
            classification = EdgeClassification.PROBABLE_RECORDING
            verdict = "aligned similarity with corroborating coverage and duration"
        else:
            classification = EdgeClassification.RELATED_CANDIDATE
            missing = []
            if comparison.score < self._settings.fingerprint_match_threshold:
                missing.append("similarity below the match threshold")
            if comparison.coverage < self._settings.fingerprint_min_coverage:
                missing.append("the aligned region covers too little of the longer fingerprint")
            if not duration_agrees:
                missing.append("the durations do not corroborate")
            verdict = "related but not established: " + "; ".join(missing)

        files = self._files_for(pair)
        if files is None:
            return None
        return {
            "library_id": library_id,
            "revision_a_id": pair[0],
            "revision_b_id": pair[1],
            "file_a_id": files[0],
            "file_b_id": files[1],
            "method": EvidenceMechanism.FINGERPRINT.value,
            "method_version": FINGERPRINT_VERSION,
            "config_hash": config_hash,
            "classification": classification.value,
            "score": comparison.score,
            "analysis_run_id": run_id,
            "evidence": {
                **comparison.as_dict(),
                "durations": list(durations),
                "duration_delta_seconds": None if delta is None else round(delta, 2),
                "duration_corroborates": duration_agrees,
                "verdict": verdict,
                "thresholds": self._settings.analysis_thresholds,
                "limitations": [
                    "The score is the fraction of fingerprint bits that agree over the "
                    "best alignment found. It is evidence, not a probability, and it is "
                    "not calibrated.",
                    "Coverage is measured against the longer fingerprint, so a short "
                    "edit matching the opening of a long mix scores low coverage rather "
                    "than full coverage.",
                ],
            },
        }

    def _compare_text_pair(
        self,
        library_id: UUID,
        run_id: UUID,
        config_hash: str,
        pair: tuple[UUID, UUID],
    ) -> dict[str, Any] | None:
        profiles = self._text_profiles(pair)
        if profiles is None:
            return None
        left, right = profiles
        comparison = compare_text(left, right)
        if comparison.score < self._settings.text_match_threshold:
            return None

        files = self._files_for(pair)
        if files is None:
            return None
        return {
            "library_id": library_id,
            "revision_a_id": pair[0],
            "revision_b_id": pair[1],
            "file_a_id": files[0],
            "file_b_id": files[1],
            "method": EvidenceMechanism.TEXT.value,
            "method_version": TEXT_VERSION,
            "config_hash": config_hash,
            # Text can never say more than this, whatever it scores.
            "classification": EdgeClassification.TEXT_CANDIDATE.value,
            "score": comparison.score,
            "analysis_run_id": run_id,
            "evidence": {
                **comparison.as_dict(),
                "thresholds": {"text_match": self._settings.text_match_threshold},
            },
        }

    def _store_edges(self, batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        from sqlalchemy.dialects.postgresql import insert as pg_insert

        with self._factory() as session, session.begin():
            statement = pg_insert(DuplicateEdge).values(batch)
            session.execute(
                statement.on_conflict_do_update(
                    index_elements=["revision_a_id", "revision_b_id", "method"],
                    set_={
                        "classification": statement.excluded.classification,
                        "score": statement.excluded.score,
                        "evidence": statement.excluded.evidence,
                        "method_version": statement.excluded.method_version,
                        "config_hash": statement.excluded.config_hash,
                        "analysis_run_id": statement.excluded.analysis_run_id,
                        "updated_at": func.now(),
                    },
                )
            )

    # -- lookups used while comparing ----------------------------------------

    def _fingerprint(self, revision_id: UUID) -> tuple[int, ...] | None:
        """A revision's fingerprint, through a bounded cache."""
        cached = self._fingerprints.get(revision_id)
        if cached is not None:
            self._fingerprints.move_to_end(revision_id)
            return cached

        with self._factory() as session:
            value = session.execute(
                select(FileEvidence.value).where(
                    FileEvidence.revision_id == revision_id,
                    FileEvidence.mechanism == EvidenceMechanism.FINGERPRINT.value,
                    FileEvidence.status == EvidenceStatus.OK.value,
                )
            ).scalar_one_or_none()
        if not value:
            return None
        try:
            parsed = decode_fingerprint(value)
        except ValueError:
            return None

        self._fingerprints[revision_id] = parsed
        while len(self._fingerprints) > _FINGERPRINT_CACHE_SIZE:
            self._fingerprints.popitem(last=False)
        return parsed

    def _durations(self, pair: tuple[UUID, UUID]) -> tuple[float | None, float | None]:
        with self._factory() as session:
            rows = dict(
                session.execute(
                    select(FileRevision.id, FileRevision.duration_seconds).where(
                        FileRevision.id.in_(pair)
                    )
                ).all()
            )
        return rows.get(pair[0]), rows.get(pair[1])

    def _text_profiles(self, pair: tuple[UUID, UUID]) -> tuple[Any, Any] | None:
        with self._factory() as session:
            rows = session.execute(
                select(File.relative_path, FileRevision.id, FileRevision.duration_seconds, FileTags)
                .join(FileRevision, FileRevision.file_id == File.id)
                .join(FileTags, FileTags.revision_id == FileRevision.id, isouter=True)
                .where(FileRevision.id.in_(pair))
            ).all()
        built: dict[UUID, Any] = {}
        for relative_path, revision_id, duration, tags in rows:
            built[revision_id] = profile_for(
                artist=tags.artist if tags else None,
                title=tags.title if tags else None,
                album=tags.album if tags else None,
                relative_path=relative_path,
                duration_seconds=duration,
            )
        if pair[0] not in built or pair[1] not in built:
            return None
        return built[pair[0]], built[pair[1]]

    def _files_for(self, pair: tuple[UUID, UUID]) -> tuple[UUID, UUID] | None:
        with self._factory() as session:
            rows = dict(
                session.execute(
                    select(FileRevision.id, FileRevision.file_id).where(FileRevision.id.in_(pair))
                ).all()
            )
        if pair[0] not in rows or pair[1] not in rows:
            return None
        return rows[pair[0]], rows[pair[1]]

    # -- recommendations and suggestions --------------------------------------

    def _recommend_stage(
        self,
        library_id: UUID,
        run_id: UUID,
        progress: AnalysisProgress,
        errors: list[str],
    ) -> None:
        """Recommend a keeper for every reviewable group."""
        progress.stage = "keeper recommendations"
        progress.current = 0
        self._report(progress)

        group_keys = self._reviewable_group_keys(library_id)
        progress.total = len(group_keys)

        for index, group_key in enumerate(group_keys, start=1):
            if self._should_stop():
                break
            progress.current = index
            self._report_if_due(progress)
            try:
                with self._factory() as session, session.begin():
                    candidates = candidates_for_group(session, library_id, group_key)
                    if len(candidates) < 2:
                        continue
                    decision = recommend_keeper(
                        candidates,
                        lossy_floor_bps=self._settings.keeper_lossy_floor_bps,
                        path_preferences=self._settings.keeper_path_preference_list,
                        # An equality group's members hold the same audio by
                        # construction, so bitrate comparison has nothing to
                        # add and would wrongly report AAC pairs unresolved.
                        audio_is_identical=audio_is_identical_for(group_key),
                    )
                    store_recommendation(
                        session, library_id, group_key, decision, analysis_run_id=run_id
                    )
                progress.recommendations += 1
            except Exception as exc:
                errors.append(f"group {group_key}: {type(exc).__name__}: {exc}")
                _logger.warning(
                    "keeper_recommendation_failed",
                    group_key=group_key,
                    error=f"{type(exc).__name__}: {exc}",
                )
            if index % 100 == 0:
                self._report(progress)
        self._report(progress)

    def _inheritance_stage(
        self,
        library_id: UUID,
        run_id: UUID,
        progress: AnalysisProgress,
        errors: list[str],
    ) -> None:
        """Suggest metadata and artwork a recommended keeper is missing."""
        progress.stage = "metadata inheritance suggestions"
        progress.current = 0
        self._report(progress)

        group_keys = self._reviewable_group_keys(library_id)
        progress.total = len(group_keys)
        for index, group_key in enumerate(group_keys, start=1):
            if self._should_stop():
                break
            progress.current = index
            self._report_if_due(progress)
            try:
                with self._factory() as session, session.begin():
                    progress.suggestions += suggest_inheritance(
                        session, library_id, group_key, analysis_run_id=run_id
                    )
            except Exception as exc:
                errors.append(f"group {group_key}: {type(exc).__name__}: {exc}")
            if index % 100 == 0:
                self._report(progress)
        self._report(progress)

    def _reviewable_group_keys(self, library_id: UUID) -> list[str]:
        """Group keys a keeper may be recommended for.

        Equality groups, plus pairs the owner has confirmed equivalent. A pair
        nobody has judged is a *candidate*: recommending which half of an
        unconfirmed acoustic match to discard would be deciding the question
        the review exists to ask.
        """
        from trackledger.analysis.review import pair_group_key
        from trackledger.persistence.analysis import PairDecision, PairVerdict

        with self._factory() as session:
            groups = list(
                session.execute(
                    select(DuplicateGroup.group_key).where(DuplicateGroup.library_id == library_id)
                ).scalars()
            )
            confirmed = session.execute(
                select(PairDecision.revision_a_id, PairDecision.revision_b_id).where(
                    PairDecision.library_id == library_id,
                    PairDecision.verdict == PairVerdict.EQUIVALENT.value,
                    PairDecision.revoked_at.is_(None),
                )
            ).all()
        return groups + [pair_group_key(a, b) for a, b in confirmed]

    # -- completion -----------------------------------------------------------

    def _report_if_due(self, progress: AnalysisProgress) -> None:
        # Reused evidence and rejected pairs can fill an entire lease without a write.
        if time.monotonic() >= self._next_checkpoint:
            self._report(progress)

    def _report(self, progress: AnalysisProgress) -> None:
        """Report progress, and renew the library reservation with it.

        Renewed here rather than on a timer so the two leases move together:
        the job's checkpoint and the reservation's expiry are refreshed by the
        same event, and neither can quietly outlive the other.
        """
        if self._reservation is not None:
            with self._factory() as session, session.begin():
                still_held = reservations.renew(
                    session,
                    self._reservation,
                    lease_seconds=self._settings.job_lease_seconds,
                )
            if not still_held:
                # Somebody reclaimed it, which means something else may already
                # be working on this library. Stopping is the only safe answer.
                _logger.warning(
                    "analysis_reservation_lost",
                    detail="the library reservation was reclaimed; stopping this run",
                )
                raise ReservationLostError(
                    "this run's exclusive hold on the library was reclaimed, so it "
                    "stopped rather than analyse a library something else may be "
                    "changing"
                )
        if self._on_progress is not None:
            self._on_progress(progress)
        self._next_checkpoint = time.monotonic() + self._settings.job_lease_seconds / 3

    def _finalise(
        self,
        run_id: UUID,
        status: AnalysisStatus,
        progress: AnalysisProgress,
        coverage_complete: bool,
        errors: list[str],
        detail: dict[str, Any],
    ) -> None:
        with self._factory() as session, session.begin():
            run = session.get(AnalysisRun, run_id)
            if run is None:  # pragma: no cover - defensive
                return
            run.status = status.value
            run.coverage_complete = coverage_complete
            run.files_considered = progress.files_considered
            run.evidence_computed = progress.evidence_computed
            run.evidence_reused = progress.evidence_reused
            run.evidence_unsupported = progress.evidence_unsupported
            run.evidence_unavailable = progress.evidence_unavailable
            run.evidence_failed = progress.evidence_failed
            run.groups_built = progress.groups_built
            run.candidate_pairs_examined = progress.candidate_pairs_examined
            run.pairs_recorded = progress.pairs_recorded
            run.blocks_capped = progress.blocks_capped
            run.pairs_capped = progress.pairs_capped
            run.finished_at = utc_now()
            # Written into the caller's mapping as well as the row, so the
            # result a caller holds says the same thing the database does.
            # Returning less than was recorded is how a counter ends up
            # visible in one place and absent from the other.
            detail.update(
                {
                    "pairs_already_established": dict(progress.already_established),
                    "recommendations": progress.recommendations,
                    "inheritance_suggestions": progress.suggestions,
                    "errors_sample": errors[:10],
                }
            )
            run.detail = dict(detail)
            # Cleared too: a stalled worker may finish a run already closed as
            # interrupted.
            run.error = "; ".join(errors[:5]) if errors else None


def run_analysis(
    factory: sessionmaker[Session],
    settings: Settings,
    library_id: UUID,
    *,
    mode: str = "incremental",
    mechanisms: Iterable[EvidenceMechanism] | None = None,
    job_id: UUID | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_progress: Callable[[AnalysisProgress], None] | None = None,
) -> AnalysisResult:
    """Convenience wrapper around :class:`AnalysisEngine`."""
    engine = AnalysisEngine(factory, settings, should_stop=should_stop, on_progress=on_progress)
    return engine.run(
        library_id,
        mode=mode,
        mechanisms=tuple(mechanisms) if mechanisms is not None else None,
        job_id=job_id,
    )
