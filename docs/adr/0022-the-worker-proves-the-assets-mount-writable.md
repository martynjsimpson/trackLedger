# 0022. The worker proves the assets mount is writable, because the API cannot

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — it satisfies the 0.1 requirement that the status page report
persistent application storage accessibility, without weakening the least-privilege mounts
`TECHNICAL_ARCHITECTURE.md` §3 specifies.

## Context

This records a decision taken during release 0.1 planning and implemented in 0.1. It is written up now
because it lived only in `RELEASE_0.1_PLAN.md` §2.3, which is being archived, and three separate code
docstrings cite that section as the explanation for why the code is shaped the way it is. A rationale that
three modules point at belongs in a decision record, not in a superseded plan.

The constraint is a genuine conflict between two requirements rather than a preference. The production
Compose stack mounts `ASSETS_PATH` read-only on `api` and read-write on the workers, which is correct
least-privilege: the API serves thumbnails and has no reason to write. But release 0.1 also required the
status page to report whether persistent application storage is accessible — and "accessible" for a
storage mount means writable, not merely present.

The API therefore cannot answer the question it is being asked. It holds the mount read-only, so any write
it attempted would fail for reasons that say nothing about whether the storage works. A probe that reports
"not writable" because the prober was denied write access is worse than no probe: it reports a
configuration fact as a storage fault.

## Options considered

### Option A — mount assets read-write on the API so it can probe

Simple, and wrong. It grants the API process write access to persistent storage for the sole purpose of
proving it has write access, widening the blast radius of any API compromise to satisfy a status
indicator. It also makes the mount table lie about intent: a reader of the Compose file would reasonably
infer the API writes assets as part of its normal work.

### Option B — have the API report readability only, and say nothing about writability

Honest but unhelpful. The status page would show a green storage check on a filesystem that had become
read-only or full, which is precisely the failure the check exists to catch. "Unknown is a valid answer"
(`PRD.md` §4) justifies reporting an unknown, but not calling an unmeasured mount healthy.

### Option C — the worker probes, the API reports what the worker found

The worker already holds the mount read-write because it genuinely needs to. It can write, fsync, read
back and delete inside a dedicated subdirectory, and it already sends a heartbeat the API reads. The probe
result travels with that heartbeat.

The cost is indirection: the status page reports a measurement taken by another process at another time,
so the result carries the worker's timestamp rather than the moment of the request.

## Decision

Option C. The **worker** performs the assets write probe — create, fsync, read back, delete, inside a
dedicated `.trackledger/` subdirectory — and records the outcome with its heartbeat. The API performs its
own read probe and reports the worker's recorded write result alongside it.

The status page therefore shows a genuine writability result, measured by the process that actually needs
write access. Neither mount's permissions change to accommodate the check.

## Consequences

Least-privilege mounts are preserved exactly as `TECHNICAL_ARCHITECTURE.md` §3 specifies, and the status
page reports something true.

The reported result is as fresh as the last heartbeat, not as fresh as the request. Anything consuming it
must treat it as a recent observation rather than a live one, and must distinguish "the worker reported it
is not writable" from "no worker has reported" — the second is an unknown, and under `PRD.md` §4 must not
be rendered as either a pass or a failure.

It establishes a general pattern this project has since reused: where the process asked a question cannot
answer it without being given privileges it should not have, the privileged process answers and the
reporting process relays. `probes.py` applies the inverse reasoning to the music mount, where the
requirement is to prove the opposite — that nothing can write — and a probe that wrote in order to find
out would be self-defeating. There the answer comes from the kernel's own mount flags instead
([ADR-0005](0005-read-only-mount-verification.md), [ADR-0007](0007-library-access-mode-detection.md)).

## Verification

Observed, not assumed. `probe_assets_writable` is covered by
`backend/tests/test_jobs_integration.py`: `test_assets_probe_reports_writable` confirms a writable
directory is reported as such, `test_assets_probe_leaves_nothing_behind` confirms the probe deletes what it
created, and `test_assets_probe_reports_a_missing_mount` confirms an absent path is reported rather than
crashing. `test_music_probe_writes_nothing` holds the inverse property for the library mount.

Beyond the unit level, the release smoke gate in `.github/workflows/release.yml` starts the real production
topology and asserts that no container can write to the music library, and the 0.1 NAS deployment confirmed
the status page reported storage correctly against real Synology bind mounts.

What is not verified: behaviour when the assets filesystem fills mid-probe. The probe writes a small file,
so a full filesystem would surface as a write failure and be reported as not writable, which is the
defensible outcome — but it has not been induced and observed. Capacity handling as a first-class concern
arrives with EXEC-13 in release 0.7.
