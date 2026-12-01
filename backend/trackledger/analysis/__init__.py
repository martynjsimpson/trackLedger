"""Duplicate discovery and review (release 0.3).

Answers one question: **which files may represent the same audio or recording,
what evidence supports that relationship, and which copies should be retained?**

The package is laid out along the answer:

======================== =======================================================
:mod:`capabilities`      Which external programs this deployment has.
:mod:`payload`           Encoded-audio payload hashing, one rule per container.
:mod:`decoded`           Decoded PCM hashing, for lossless codecs.
:mod:`fingerprint`       Chromaprint generation, indexing and alignment.
:mod:`text`              Normalisation, version tokens and text candidates.
:mod:`grouping`          Transitive equality relations, grouped not paired.
:mod:`keeper`            Which copy to keep, and why.
:mod:`review`            Groups, decisions and the protections around them.
:mod:`inheritance`       What the keeper is missing that a copy already has.
:mod:`mount`             Is this still the library we analysed?
:mod:`reservations`      One operation per library at a time.
:mod:`engine`            The run that ties the above together.
======================== =======================================================

**Nothing in this package writes to the music library.** Files are opened
read-only, external programs are given paths as arguments and write only to
their own stdout, and the automated safety tests assert the fixture bytes are
unchanged after a full analysis. Release 0.3 produces evidence and durable
review intent; it produces no proposals, no tag writes and no file movements.
Those are 0.4 and 0.7.
"""

from trackledger.analysis.capabilities import (
    Capability,
    CapabilityReport,
    ExternalProgram,
    ProgramStatus,
    capability_report,
)
from trackledger.analysis.engine import (
    DEFAULT_MECHANISMS,
    AnalysisEngine,
    AnalysisProgress,
    AnalysisResult,
    describe_progress,
    run_analysis,
)
from trackledger.analysis.keeper import (
    KeeperCandidate,
    KeeperDecision,
    QualityVerdict,
    compare_quality,
    recommend_keeper,
)
from trackledger.analysis.mount import MountIdentityChangedError, check_mount_identity
from trackledger.analysis.reservations import LibraryBusyError
from trackledger.analysis.review import DecisionRefusedError

__all__ = [
    "DEFAULT_MECHANISMS",
    "AnalysisEngine",
    "AnalysisProgress",
    "AnalysisResult",
    "Capability",
    "CapabilityReport",
    "DecisionRefusedError",
    "ExternalProgram",
    "KeeperCandidate",
    "KeeperDecision",
    "LibraryBusyError",
    "MountIdentityChangedError",
    "ProgramStatus",
    "QualityVerdict",
    "capability_report",
    "check_mount_identity",
    "compare_quality",
    "describe_progress",
    "recommend_keeper",
    "run_analysis",
]
