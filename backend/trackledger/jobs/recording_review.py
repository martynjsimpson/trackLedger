"""Measure existing candidate pairs and reconcile decisions with the saved policy."""

from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import UUID

import numpy as np
from sqlalchemy import and_, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, aliased, sessionmaker

from trackledger.analysis.recording_match import (
    RecordingRules,
    VerificationError,
    decode,
    evaluate,
    measure,
)
from trackledger.analysis.review import (
    current_candidate_pair,
    decide_pair,
    lock_review,
    pair_group_key,
    recommend_for_pair,
)
from trackledger.config import Settings
from trackledger.jobs.handlers import JobAborted, JobContext
from trackledger.media.resolution import MediaUnavailable, resolve_library_file
from trackledger.persistence.analysis import (
    DuplicateEdge,
    PairDecision,
    PairVerdict,
    RecordingMeasurement,
    RecordingPolicy,
)
from trackledger.persistence.base import utc_now
from trackledger.persistence.catalogue import File, FileRevision, FileTags


def pair_rows(session: Session, library: UUID, pair: tuple[UUID, UUID] | None = None) -> Any:
    edge = DuplicateEdge
    a, b = aliased(FileTags), aliased(FileTags)
    audio = edge.classification == "probable_recording"
    tags = and_(
        edge.method == "text",
        a.artist_normalised != "",
        a.artist_normalised == b.artist_normalised,
        a.title_normalised != "",
        a.title_normalised == b.title_normalised,
    )
    q = (
        select(
            edge.revision_a_id.label("a"),
            edge.revision_b_id.label("b"),
            edge.file_a_id,
            edge.file_b_id,
            func.bool_or(audio).label("audio"),
            func.bool_or(edge.classification == "related_candidate").label("related"),
            func.bool_or(tags).label("tags"),
            func.bool_or(func.jsonb_array_length(edge.evidence["contradictions"]) > 0).label(
                "conflict"
            ),
            func.max(edge.score).filter(audio).label("fingerprint"),
            func.max(edge.evidence["coverage"].as_float())
            .filter(audio)
            .label("fingerprint_coverage"),
        )
        .outerjoin(a, a.revision_id == edge.revision_a_id)
        .outerjoin(b, b.revision_id == edge.revision_b_id)
        .where(current_candidate_pair(library))
    )
    if pair:
        q = q.where(edge.revision_a_id == pair[0], edge.revision_b_id == pair[1])
    grouped = q.group_by(
        edge.revision_a_id, edge.revision_b_id, edge.file_a_id, edge.file_b_id
    ).subquery()
    m, d = RecordingMeasurement, PairDecision
    return session.execute(
        select(grouped, m.evidence, d.id.label("decision_id"), d.automatic)
        .outerjoin(m, and_(m.revision_a_id == grouped.c.a, m.revision_b_id == grouped.c.b))
        .outerjoin(
            d,
            and_(
                d.revision_a_id == grouped.c.a,
                d.revision_b_id == grouped.c.b,
                d.revoked_at.is_(None),
            ),
        )
    ).mappings()


def rule_for(row: Any, rules: RecordingRules) -> tuple[str | None, str]:
    if row.related and not row.audio:
        return None, "Acoustic evidence only establishes a related recording"
    if row.conflict:
        return None, "Version markers disagree"
    if (
        row.audio
        and rules.audio
        and (
            (row.fingerprint or 0) < rules.similarity
            or (row.fingerprint_coverage or 0) < rules.coverage
        )
    ):
        return None, "Fingerprint similarity or coverage is below your threshold"
    return evaluate(rules, row.evidence or {}, audio=row.audio, tags=row.tags)


def rule_preview(session: Session, library: UUID, rules: RecordingRules) -> dict[str, Any]:
    counts = {"audio": 0, "tags": 0, "review": 0, "manual": 0, "pending": 0, "withdraw": 0}
    examples = []
    for row in pair_rows(session, library):
        if row.decision_id and not row.automatic:
            counts["manual"] += 1
            continue
        method, reason = rule_for(row, rules)
        counts["audio" if method == "Audio" else "tags" if method else "review"] += 1
        if not row.evidence:
            counts["pending"] += 1
        if row.automatic and not method:
            counts["withdraw"] += 1
        if method and row.evidence:
            examples.append((row.evidence["score"], str(row.file_a_id), str(row.file_b_id), reason))
    samples = sorted(examples)[:5]
    ids = {UUID(fid) for _, a, b, _ in samples for fid in (a, b)}
    paths = (
        {
            str(fid): path
            for fid, path in session.execute(
                select(File.id, File.relative_path).where(File.id.in_(ids))
            )
        }
        if ids
        else {}
    )
    return {
        **counts,
        "examples": [
            (score, paths.get(a, a), paths.get(b, b), reason) for score, a, b, reason in samples
        ],
    }


def make_review_handler(settings: Settings, factory: sessionmaker[Session]) -> Any:
    def run(context: JobContext) -> dict[str, Any]:
        library = UUID(str(context.payload["library_id"]))
        with factory() as session:
            policy = session.get(RecordingPolicy, library)
            rules = RecordingRules(**policy.rules) if policy else RecordingRules()
            pairs = []
            for row in pair_rows(session, library):
                if row.decision_id and not row.automatic:
                    continue
                # An explicit evidence pass may retry an unavailable file. A
                # policy-only update can usually reconcile from cached measurements.
                missing = row.evidence is None or (
                    "score" not in row.evidence and context.payload.get("verify")
                )
                needed = missing and (rules.audio or rules.tags or context.payload.get("verify"))
                method, _ = rule_for(row, rules)
                if needed or bool(method) != bool(row.automatic):
                    pairs.append((row.a, row.b, row.file_a_id, row.file_b_id, needed))
        for index, (a, b, fa, fb, needed) in enumerate(pairs):

            def checkpoint(index: int = index) -> None:
                context.checkpoint(
                    current=index, total=len(pairs), stage="Checking candidate audio"
                )
                if context.should_stop():
                    raise JobAborted("Stopped candidate verification")

            checkpoint()
            if needed:
                try:
                    with TemporaryDirectory() as tmp:
                        data = []
                        for fid, rev in ((fa, a), (fb, b)):
                            with factory() as session:
                                source = resolve_library_file(
                                    session, file_id=fid, settings=settings
                                )
                                channels = session.scalar(
                                    select(FileRevision.channels).where(FileRevision.id == rev)
                                )
                                if channels not in (1, 2):
                                    raise VerificationError("channel layout requires manual review")
                            if source.revision_id != rev:
                                raise MediaUnavailable("changed_on_disk")
                            path = Path(tmp) / str(fid)
                            decode(source, path, settings, checkpoint)
                            data.append(np.memmap(path, mode="r", dtype="<i2").reshape(-1, 2))
                        evidence = measure(*data)
                except (MediaUnavailable, VerificationError, OSError) as exc:
                    evidence = {
                        "reason": f"Full-track audio unavailable ({type(exc).__name__ if isinstance(exc, OSError) else str(exc)})"
                    }
                with factory.begin() as session:
                    insert_measurement = insert(RecordingMeasurement).values(
                        revision_a_id=a, revision_b_id=b, evidence=evidence
                    )
                    session.execute(
                        insert_measurement.on_conflict_do_update(
                            index_elements=["revision_a_id", "revision_b_id"],
                            set_={"evidence": evidence},
                            where=~RecordingMeasurement.evidence.has_key("score"),
                        )
                    )
            with factory.begin() as session:
                lock_review(session, library)
                row = pair_rows(session, library, (a, b)).first()
                policy = session.get(RecordingPolicy, library)
                if row is None or policy is None or (row.decision_id and not row.automatic):
                    continue
                method, reason = rule_for(row, RecordingRules(**policy.rules))
                if method and not row.decision_id:
                    decision = decide_pair(
                        session, library, a, b, PairVerdict.EQUIVALENT, rationale=reason
                    )
                    decision.automatic = True
                    decision.rationale = (
                        f"{reason}. Applied limits: similarity {policy.rules['similarity']:.2%}, "
                        f"coverage {policy.rules['coverage']:.2%}, duration {policy.rules['duration']:g} s, "
                        f"leading / trailing silence {policy.rules['leading']:g} / {policy.rules['trailing']:g} s."
                    )
                    recommend_for_pair(session, library, pair_group_key(a, b), settings)
                elif not method and row.automatic:
                    decision = session.get_one(PairDecision, row.decision_id)
                    decision.revoked_at = utc_now()
                    decision.revoke_reason = "Outside configured recording rules"
        context.checkpoint(
            current=len(pairs), total=len(pairs), stage="Candidate verification complete"
        )
        return {"checked": len(pairs)}

    return run
