# 0056. A provider's answer is cached by request and expires; a file's result is kept separately and does not

**Status:** Accepted — extended by [0099](0099-a-covers-outcome-is-kept-once-per-release.md)
**Date:** 2026-12-28
**Deviates from specification:** Yes — §4 of the baseline gave each candidate an expiry

**Decision:** What a provider answered is stored once per request, with a lifetime. What that means for a file is
a separate record holding its own copy of the candidates, and is replaced only by looking the file up again.

**Forced-by:** Copies of one recording ask the same question, and at one request a second each repeat is expensive.
The answer is about the question; the match is about the file.

**Rejected:**

- Caching per file — each copy asks again, and a changed file loses an answer that is still good.
- Results that point into the cache — expiry would remove the reasons behind a match the owner has already
  seen.
- Refreshing answers when they expire — sends requests nobody asked for.
- Storing the provider's reply as received — much larger, mostly unused, and able to hold fields whose licence
  TrackLedger avoids.

**Consequences:** Copies share an answer because they ask the same thing, with no grouping step to keep right.
Candidates are stored once per file. A result can be older than the cache lifetime, so it shows when its answer
was fetched. Only answers are cached: a refusal, timeout or failure is never stored. A field not extracted now
needs a new request later.

**Verification:** Real MusicBrainz answers for one well-known recording were captured on 2026-12-28 for
[the provider spike](../spikes/WORK-018.md), and hold every field the results need. **Not verified:** how often a
real library shares an answer, or the stored size at 50,000 files.
