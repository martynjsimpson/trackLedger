# 0024. One resolution path for library media, and the framework's range implementation

**Status:** Accepted
**Date:** 2026-12-02
**Deviates from specification:** No — it implements `TECHNICAL_ARCHITECTURE.md` §10's "Stream media only
from catalogued paths with authorization and range limits" and §4's "Prevent ID/path-based unauthorized
reads", and fixes the pattern before there are two of them.

## Context

WORK-001 adds the first streaming response in the codebase: a catalogue file's bytes, by internal file
ID, with HTTP byte ranges. WORK-005's peak generator reads the same files through what must be the same
resolution and validation. So there are two consumers of one question — *given a file ID, what absolute
path may this process read, and is it still the bytes the catalogue recorded?* — and this is the moment
at which that question gets either one answer or two.

Two answers is the predictable outcome if nothing is written down. The checks involved are a list:
the ID resolves to a file in this library; the file's kind is supported audio; its state is not missing,
quarantined or unsupported; its path is not under the quarantine subtree or a configured exclusion; the
resolved real path is genuinely beneath the configured library root; the final component is not a
symlink; and the bytes on disk still match the revision's size and mtime. Seven checks, in an order that
matters, duplicated across an endpoint and a worker, where the copy that is wrong is the copy nobody
wrote a test for.

The codebase has one near-precedent and it is not a good model for this. `get_artwork` in
`catalogue_routes.py` does its own inline containment check against the assets directory and then
`path.read_bytes()`. For a 40 KB thumbnail that is fine. For a 60 MB FLAC it is a whole-file buffer in
the API process, and it is the obvious thing to copy.

Two further traps are specific to streaming under this project's architecture, and neither is visible
from the code that contains them:

- **The database session outlives the handler but not the response.** [ADR-0006](0006-synchronous-database-access.md)
  makes endpoints synchronous `def` functions with a request-scoped session, and `TRACKLEDGER_DB_POOL_SIZE`
  defaults to 5. A streaming body runs *after* the handler returns. If the body generator touches an ORM
  object, the session and its connection are held for as long as the track plays — and five concurrent
  seeks exhaust the pool.
- **Starlette's `StreamingResponse` does not know about `HEAD`.** It streams the full body whatever the
  method. FastAPI, separately, does not add `HEAD` to a `GET` route. Both are verified below, and the
  acceptance criteria require HEAD parity.

## Options considered

### Option A — each consumer does its own checks

No new module, and each caller validates what it cares about. This is how the two implementations happen.
It also makes the quarantine and exclusion rules — which are a safety property, not a convenience —
something each new reader of library bytes has to remember in full.

### Option B — a hand-written range-aware `StreamingResponse`

The assumption the release plan starts from, and what the acceptance criteria describe: parse `Range`,
emit 206 with `Content-Range`, 416 with `Content-Range: bytes */size`, stream in bounded chunks.

It is perhaps 120 lines of code whose failure modes are off-by-one errors in byte arithmetic, and the
project already depends on a tested implementation of exactly it. Writing it anyway would be choosing an
untested parser over a maintained one for no stated reason — which is the sort of thing an architecture
review exists to stop.

### Option C — a shared resolver, plus Starlette's `FileResponse`

One module answers the resolution question for both consumers. The HTTP range contract comes from
`FileResponse`, which the installed Starlette already implements completely.

## Decision

**Option C.**

### Resolution lives in one place

A new package `backend/trackledger/media/`, with `media/resolution.py` exposing one function:

```python
def resolve_library_file(session, *, file_id, settings) -> ResolvedFile
```

It raises a typed `MediaUnavailable(reason)` rather than an `HTTPException`, so the worker can import it
without importing FastAPI. `reason` is one of `not_audio`, `unsupported_format`, `file_missing`,
`file_quarantined`, `path_excluded`, `path_escaped`, `symlink_refused`, `changed_on_disk`,
`no_revision`. `ResolvedFile` is a frozen dataclass — absolute path, `file_id`, `revision_id`, content
SHA-256, size, `mtime_ns`, container, codec, media type — and **holds no ORM object and no session**.

It lives in `media/` rather than `api/` because the peak generator is its second caller, and it reuses
`ExclusionRules` and the containment comparison from `catalogue/traversal.py` rather than restating them;
`_is_contained` there should be promoted to a public helper rather than copied.

The check order is part of the contract, because the reason the client is told depends on it: identity
and kind first (cheapest, and the commonest honest "no"), then catalogue state, then path policy
(exclusions and quarantine), then filesystem containment, then byte identity. **Catalogue state wins
over path policy, with no exception.** The recorded state is the catalogue's own finding about why a file
cannot be served, and a path prefix is an inference about the same question; where they disagree, the
finding is the better answer.

In particular, quarantine is reached by two different routes and only one of them is the path check:

- **`state = 'quarantined'` reports `file_quarantined` at the state check.** This is the deliberate,
  common case — the owner set this file aside — and it needs no help from path policy to be answered
  correctly.
- **`state = 'missing'` under the quarantine subtree reports `file_missing`.** This usually means a file
  was quarantined and then removed from quarantine, and `file_missing` is the truthful answer: the bytes
  are not in the library and are not in quarantine either, so "quarantined" would send the owner looking
  in a place the file has also left. `MISSING` is additionally the stronger claim of the two, because
  CAT-02 permits it only after a scan achieved complete coverage of the subtree, while a quarantine path
  prefix proves nothing by itself.
- **The path check is therefore a second guard, not the primary route to `file_quarantined`.** What it
  catches is a path under the quarantine subtree, or under a configured exclusion, whose recorded state
  does *not* say so — a disagreement between the catalogue and the tree. It refuses, reporting
  `file_quarantined` or `path_excluded` respectively, and the disagreement is worth a log line because it
  means a scan has not caught up with the filesystem.

**Correction, 2026-12-02.** As first written, this section stated the order above and then added that "a
file that is both quarantined and missing reports `file_quarantined`, because that is the fact the owner
needs" — which the stated order does not produce, and which test-engineer correctly found by pinning the
state-first reading in a test and leaving the collision unasserted. The order was right and that sentence
was wrong about which check serves the case it had in mind: the deliberate-quarantine case it was
reaching for is answered by the state check, as set out above. No reason code, no check order and no
implementation changes as a result; the second case asserts `file_missing`. The sentence is replaced
rather than quietly deleted, because a contradiction that was acted on should be visible to whoever reads
this next.

**Opening is part of resolving.** The function opens the file with `O_RDONLY | O_NOFOLLOW` and `fstat`s
the descriptor, comparing `st_size` and `st_mtime_ns` with the revision before returning. Validating a
path and then opening it separately is a race; validating the thing you have already opened is not.

Revalidation is **stat identity only, never a re-hash**. §6's "verify file identity and size/mtime
before and after reads" is the scanner's rule for a hashing read; re-hashing 60 MB on every range request
would make seeking unusable, and the acceptance criterion is that a changed-on-disk file does not stream,
which stat identity establishes. This is the chosen reading, recorded so that "a range request does not
re-hash the file" is understood as a requirement rather than an omission.

### The streaming response

**Use `starlette.responses.FileResponse`.** It already provides, in the installed version: `Accept-Ranges:
bytes`; a single range as 206 with correct `Content-Range` and `Content-Length`; multiple ranges as
`multipart/byteranges` (capped at `max_ranges = 100`); 416 with `Content-Range: bytes */size` for an
unsatisfiable range; 400 for a malformed `Range` header; `If-Range` evaluation falling back to a full
200; 64 KiB chunked reads; `HEAD` served as headers only; and cancellation on client disconnect.

Five things must be passed explicitly, and each of them is a defect if it is left to the default:

1. **`media_type`** from the format registry's container-and-codec mapping. `FileResponse` otherwise
   guesses from the path, and the release plan requires the MIME type to come from the detected container
   and codec rather than the extension. The mapping belongs in `catalogue/formats.py`, because §4
   requires that which formats are supported is declared in exactly one place.
2. **`stat_result`**, the one from the validated descriptor. Otherwise `FileResponse` stats the path
   again and `Content-Length` describes a file nobody checked.
3. **A strong `ETag` header**, the revision's content SHA-256. `FileResponse`'s default is an MD5 of
   mtime and size; the project already knows the content hash, and it is the better validator for
   `If-Range`. `set_stat_headers` uses `setdefault`, so a header passed in wins.
4. **No `filename`.** `FileResponse` only emits `Content-Disposition` when given one, its default type is
   `attachment`, and nothing here needs either. Omitting it also sidesteps filename escaping for
   playback that is inline by definition.
5. **`methods=["GET", "HEAD"]`** on the route. FastAPI does not add `HEAD` to a `GET` route, so HEAD
   parity requires declaring it; with it declared, `FileResponse` handles the rest.

And three rules about the handler:

- **Resolve inside the handler, respond with plain data.** The handler holds the session; the response
  holds a path, a stat and headers. Nothing the response touches may require a database connection. This
  is the rule that keeps a pool of five from being consumed by five seeks.
- **Close the descriptor before returning.** `FileResponse` opens the path itself. The validated
  descriptor's job is finished once `fstat` has been compared, and leaking it per request is an fd leak
  per seek.
- **Never log the absolute path.** `redaction.py` exists for this. Log `file_id`, `revision_id`, status
  and the range; no filesystem path, no credential, in any response body or log line.

Where a hand-rolled `StreamingResponse` is unavoidable in future, it must use a **synchronous** generator
(Starlette wraps one in `iterate_in_threadpool`, which is correct under ADR-0006; an `async def` body
would be the natural copy-paste and would put blocking reads on the event loop), and it must close
whatever it holds in a `finally`, because a client disconnect arrives as `GeneratorExit`.

### What the peak generator does differently, and why

FFmpeg opens by path, so the generator cannot be handed a descriptor. It calls `resolve_library_file`,
closes the descriptor, passes the path to FFmpeg as an element of an argument array — never through a
shell, per CONTRIBUTING.md — and **stats the path again after the decode**, discarding the result if the
identity moved. Validate, read, revalidate: §6 step 2's pattern, which is already how this project
handles a read it cannot hold a lock across.

### The residual race, stated rather than buried

`FileResponse` opens the path after the handler has returned, so there is a window between our `fstat`
and its open in which an external writer could replace the file. We accept it, in exchange for a tested
range implementation. The consequences are bounded and worth knowing: a file replaced in that window is
served with a `Content-Length` from the old stat, which a client sees as a truncated or over-long
response; a file *deleted* in that window makes `FileResponse` raise, which surfaces as a 500. §9 already
states that filesystem checks cannot eliminate races with uncontrolled external writers, and the music
mount is read-only to every service in this release, so the only writer is something outside TrackLedger
editing the library during playback.

It also bounds what can be tested, which is worth stating so that the gap is read as a known limit rather
than an oversight. `FileResponse` re-opens through `io.open`, so a test that patches `os.open` observes
the resolver's flags and not the re-open's: `O_NOFOLLOW` on the serving path is asserted where this
decision puts it, at the resolver, and cannot be asserted at the second open at all. That is the same
residual window described above seen from the other side — the re-open is both the thing we do not
control and the thing we cannot observe. Nothing further is owed here; if the window ever has to be
closed, the change is to serve from the validated descriptor instead, which means giving up the
framework's range implementation and should be weighed as that trade rather than as a test fix.

## Consequences

- One implementation of the quarantine, exclusion, containment and identity rules for library bytes, with
  one set of tests behind it. A third consumer — REQ-006's side-by-side comparison is the obvious
  candidate — gets them by calling one function.
- The range contract is the framework's, so the WORK-001 tests assert behaviour rather than arithmetic.
  **Test-engineer should know that a malformed `Range` is a 400 and not a 200**: that is Starlette's
  behaviour, it is permitted by RFC 9110, and a test written against the other reading would fail for the
  wrong reason.
- Multi-range requests are supported for free. Nothing in the player needs them, and no browser sends
  them for media, but they are correct rather than refused.
- §2's repository layout gains `media/`, and §10's endpoint table gains the peaks endpoint. Both updated
  with this decision.
- `get_artwork`'s `read_bytes()` is left alone. It is correct for a thumbnail and this decision is not a
  licence to rewrite it; what matters is that it is not copied for audio.
- A latent fault was noticed while establishing the pattern and is **not** fixed here, because
  `backend/` is not this role's to edit: `_stream_digest` in `analysis/decoded.py` reads the subprocess's
  stderr only after stdout reaches EOF, which deadlocks if a decoder fills the 64 KB stderr pipe first.
  `-v error` keeps stderr tiny, so it has not bitten. The peak generator must not inherit it — hence the
  temporary file in [ADR-0023](0023-peak-envelopes-are-a-per-revision-cached-artefact.md) — and the
  shared streaming helper the two generators should come to share is the place to fix it once.

## Verification

Read from the installed packages on 2026-12-02 — `starlette 1.10.0`, `fastapi 0.165.0`, the versions this
release ships — rather than from memory:

- `FileResponse.__call__` parses `Range`, dispatches to `_handle_simple`, `_handle_single_range` or
  `_handle_multiple_ranges`, returns `416` with `Content-Range: bytes */{size}` on
  `RangeNotSatisfiable` and `400` on `MalformedRangeHeader`, evaluates `If-Range` through
  `_should_use_range`, and sets `send_header_only` for `HEAD`. `chunk_size` is 64 KiB and `max_ranges`
  is 100. `_handle_single_range` emits `Content-Range: bytes {start}-{end-1}/{file_size}` and
  `Content-Length: {end-start}`.
- `set_stat_headers` assigns `content-length`, `last-modified` and `etag` with `setdefault`, so headers
  passed to the constructor are preserved — which is what makes the SHA-256 ETag substitution work.
- `StreamingResponse.stream_response` sends the body unconditionally; there is no `HEAD` handling in it.
  Its constructor wraps a synchronous iterator in `iterate_in_threadpool`.
- `fastapi.routing.get_route_handler`'s route construction sets
  `route.methods = {method.upper() for method in methods}` with no `HEAD` added, while
  `starlette.routing.Route.__init__` does add it. A FastAPI `@router.get` route therefore answers `405`
  to `HEAD` — so the endpoint must be declared with both methods.

**Not verified here:** the behaviour of `O_NOFOLLOW` plus `fstat` revalidation against the owner's actual
NAS filesystem, which `TECHNICAL_ARCHITECTURE.md` §13 already lists as needing measurement. The traversal
code's containment approach is in use since 0.2 on the same mount, so the risk is in the opening, not in
the containment.
