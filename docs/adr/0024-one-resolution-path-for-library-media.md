# 0024. One resolution path for library media, and the framework's range implementation

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — implements `TECHNICAL_ARCHITECTURE.md` §10's "Stream media only from
catalogued paths with authorization and range limits" and §4's "Prevent ID/path-based unauthorized reads",
and fixes the pattern before there are two of them.

**Decision:** One module in a new `media/` package answers the question "given a file ID, what absolute path
may this process read, and is it still the bytes the catalogue recorded?" for every consumer, raising a typed
unavailability reason rather than an HTTP exception so a worker can call it without importing FastAPI and
returning plain data that holds no ORM object and no session. The HTTP byte-range contract comes from
Starlette's `FileResponse` rather than from a hand-written streaming response.

**Forced-by:** WORK-001 adds the first streaming response in the codebase, and WORK-005's peak generator
reads the same files through what must be the same resolution and validation. So there are two consumers of
one question, and this is the moment at which it gets either one answer or two. Two answers is the
predictable outcome if nothing is written down, because the checks are a list — the ID resolves to a file in
this library; its kind is supported audio; its state is not missing, quarantined or unsupported; its path is
not under the quarantine subtree or a configured exclusion; the resolved real path is genuinely beneath the
library root; the final component is not a symlink; and the bytes still match the revision's size and mtime.
Seven checks in an order that matters, duplicated across an endpoint and a worker, where the copy that is
wrong is the copy nobody wrote a test for.

The codebase's one near-precedent is not a good model: the artwork route does an inline containment check and
then reads the whole file, which is fine for a 40 KB thumbnail and is a whole-file buffer in the API process
for a 60 MB FLAC — and it is the obvious thing to copy. Two further traps are specific to streaming under
this project's architecture and neither is visible from the code that contains them. **The database session
outlives the handler but not the response:** [ADR-0006](0006-synchronous-database-access.md) makes endpoints
synchronous with a request-scoped session and the pool defaults to five, while a streaming body runs *after*
the handler returns — so a body generator that touches an ORM object holds the session and its connection for
as long as the track plays, and five concurrent seeks exhaust the pool. And **Starlette's
`StreamingResponse` does not know about `HEAD`**, streaming the full body whatever the method, while FastAPI
separately does not add `HEAD` to a `GET` route.

**Rejected:**

- Each consumer does its own checks — no new module, and it is how the two divergent implementations happen.
  It also makes the quarantine and exclusion rules, which are a safety property rather than a convenience,
  something every new reader of library bytes has to remember in full.
- A hand-written range-aware streaming response — what the release plan and the acceptance criteria assume:
  perhaps 120 lines whose failure modes are off-by-one errors in byte arithmetic, when the project already
  depends on a tested implementation of exactly it. Writing it anyway would be choosing an untested parser
  over a maintained one for no stated reason.
- Re-hashing on each request to revalidate — §6's "verify file identity and size/mtime before and after
  reads" is the scanner's rule for a hashing read; re-hashing 60 MB on every range request would make
  seeking unusable, and the acceptance criterion is that a changed-on-disk file does not stream, which stat
  identity establishes. Recorded so that "a range request does not re-hash the file" is read as a requirement
  rather than an omission.

**The check order is part of the contract**, because the reason the client is told depends on it: identity
and kind first, being cheapest and the commonest honest "no", then catalogue state, then path policy, then
filesystem containment, then byte identity. **Catalogue state wins over path policy, with no exception** —
the recorded state is the catalogue's own finding about why a file cannot be served, while a path prefix is
an inference about the same question, and where they disagree the finding is the better answer. Quarantine is
therefore reached by two routes and only one is the path check. A quarantined state reports quarantined at
the state check, which is the deliberate, common case and needs no help from path policy. A *missing* state
under the quarantine subtree reports missing, which is the truthful answer, because the bytes are in neither
place and "quarantined" would send the owner looking somewhere the file has also left — and missing is the
stronger claim of the two, since CAT-02 permits it only after a scan achieved complete coverage, while a
quarantine path prefix proves nothing by itself. The path check is thus a second guard: what it catches is a
path under quarantine or an exclusion whose recorded state does *not* say so, which is a disagreement between
the catalogue and the tree, worth refusing and worth a log line, because it means a scan has not caught up
with the filesystem.

**Correction, 2026-12-02.** As first written, this record stated the order above and then added that "a file
that is both quarantined and missing reports `file_quarantined`, because that is the fact the owner needs" —
which the stated order does not produce, and which test-engineer correctly found by pinning the state-first
reading in a test and leaving the collision unasserted. The order was right and that sentence was wrong about
which check serves the case it had in mind: the deliberate-quarantine case it was reaching for is answered by
the state check, as set out above. No reason code, no check order and no implementation changed as a result;
the second case asserts missing. The sentence is replaced rather than quietly deleted, because a
contradiction that was acted on should be visible to whoever reads this next.

**Opening is part of resolving.** The file is opened with `O_RDONLY | O_NOFOLLOW` and the *descriptor* is
stat'd, comparing size and mtime with the revision before returning. Validating a path and then opening it
separately is a race; validating the thing you have already opened is not.

**Consequences:** One implementation of the quarantine, exclusion, containment and identity rules for library
bytes, with one set of tests behind it, and a third consumer — the deferred side-by-side comparison is the
obvious candidate — gets them by calling one function. The module lives in `media/` rather than under the API
because the peak generator is its second caller, and it reuses the existing exclusion rules and containment
comparison from traversal rather than restating them.

Five things must be passed to `FileResponse` explicitly, and each is a defect if left to the default: the
**media type** from the format registry's container-and-codec mapping, since it otherwise guesses from the
path and the requirement is that the MIME type come from the detected container and codec; the **stat result
from the validated descriptor**, or it stats the path again and the content length describes a file nobody
checked; a **strong ETag of the revision's content hash**, because its default is an MD5 of mtime and size
and the project already knows the better validator — its header assignment uses `setdefault`, so a passed
header wins; **no filename**, since that is the only thing that emits a content disposition, its default is
`attachment`, and omitting it sidesteps filename escaping for playback that is inline by definition; and
**both GET and HEAD on the route**, because FastAPI does not add HEAD and parity is required.

Three rules bind the handler. **Resolve inside the handler and respond with plain data** — the handler holds
the session, the response holds a path, a stat and headers, and nothing the response touches may require a
database connection; this is the rule that keeps a pool of five from being consumed by five seeks. **Close
the descriptor before returning**, because `FileResponse` opens the path itself and the validated
descriptor's job ends once its stat has been compared, so leaking it is an fd leak per seek. And **never log
the absolute path** — file and revision ids, status and the range, with no filesystem path and no credential
in any response body or log line. Where a hand-rolled streaming response is unavoidable in future it must
use a **synchronous** generator, which Starlette wraps in a threadpool and which is correct under ADR-0006,
since an `async def` body is the natural copy-paste and would put blocking reads on the event loop, and it
must close whatever it holds in a `finally`, because a client disconnect arrives as `GeneratorExit`.

The peak generator differs because FFmpeg opens by path and cannot be handed a descriptor: it resolves,
closes the descriptor, passes the path as an element of an argument array and never through a shell, and
**stats the path again after the decode**, discarding the result if the identity moved. Validate, read,
revalidate — §6 step 2's pattern, which is already how this project handles a read it cannot hold a lock
across.

Range handling becomes the framework's, so the tests assert behaviour rather than arithmetic, and
multi-range requests are supported for free — nothing in the player needs them and no browser sends them for
media, but they are correct rather than refused. One thing to know rather than rediscover: **a malformed
range header is a 400, not a 200**, which is Starlette's behaviour and permitted by RFC 9110, so a test
written against the other reading fails for the wrong reason. §2's repository layout gains the new package
and §10's endpoint table gains the peaks endpoint, both updated with this decision. The artwork route's
whole-file read is left alone — it is correct for a thumbnail and this is not a licence to rewrite it; what
matters is that it is not copied for audio.

**The residual race, stated rather than buried.** `FileResponse` opens the path after the handler has
returned, so there is a window between our stat and its open in which an external writer could replace the
file. That is accepted in exchange for a tested range implementation, and the consequences are bounded and
worth knowing: a file replaced in that window is served with a content length from the old stat, which a
client sees as a truncated or over-long response, and a file *deleted* in that window makes `FileResponse`
raise, surfacing as a 500. §9 already states that filesystem checks cannot eliminate races with uncontrolled
external writers, and the music mount is read-only to every service in this release, so the only writer is
something outside TrackLedger editing the library during playback. It also bounds what can be tested, which
is worth stating so the gap reads as a known limit rather than an oversight: the re-open goes through
`io.open`, so a test that patches `os.open` observes the resolver's flags and not the re-open's —
`O_NOFOLLOW` is asserted where this decision puts it, at the resolver, and cannot be asserted at the second
open at all. The re-open is both the thing we do not control and the thing we cannot observe. Nothing further
is owed; if the window ever has to be closed, the change is to serve from the validated descriptor instead,
which means giving up the framework's range implementation and should be weighed as that trade rather than
as a test fix.

A latent fault was noticed while establishing the pattern and is **not** fixed here, because the backend is
not this role's to edit: the decoded-digest stream reads the subprocess's stderr only after stdout reaches
EOF, which deadlocks if a decoder fills the 64 KB stderr pipe first. Quiet logging keeps stderr tiny, so it
has not bitten. The peak generator must not inherit it — hence the temporary file in
[ADR-0023](0023-peak-envelopes-are-a-per-revision-cached-artefact.md) — and the shared streaming helper the
two generators should come to share is the place to fix it once.

**Verification:** Read from the installed packages on 2026-12-02 — `starlette 1.10.0` and `fastapi 0.165.0`,
the versions this release ships — rather than from memory. `FileResponse` parses the range header and
dispatches to its simple, single-range and multiple-range handlers; returns 416 with `Content-Range: bytes
*/{size}` for an unsatisfiable range and 400 for a malformed one; evaluates `If-Range`, falling back to a
full 200; sets header-only sending for HEAD; reads in 64 KiB chunks; caps multipart ranges at 100; and emits
the correct `Content-Range` and `Content-Length` for a single range. Its stat-header assignment uses
`setdefault`, which is what makes the content-hash ETag substitution work. `StreamingResponse` sends its body
unconditionally with no HEAD handling, and wraps a synchronous iterator in a threadpool. FastAPI's route
construction sets the method set from the decorator with no HEAD added, while Starlette's own `Route` does
add it — so a FastAPI `get` route answers 405 to HEAD, and the endpoint must declare both methods.

**Not verified:** the behaviour of `O_NOFOLLOW` plus descriptor revalidation against the owner's actual NAS
filesystem, which §13 already lists as needing measurement. The traversal code's containment approach has
been in use since 0.2 on the same mount, so the risk is in the opening rather than in the containment.
