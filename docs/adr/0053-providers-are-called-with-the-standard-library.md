# 0053. Metadata providers are called with the standard library's HTTP client

**Status:** Accepted — amended by [0098](0098-a-cover-request-follows-redirects-only-inside-the-archive.md) for the Cover Art Archive
**Date:** 2026-12-28
**Deviates from specification:** No

**Decision:** Provider requests use Python's `http.client` over verified HTTPS, to one fixed host per provider,
with no redirect followed, a bounded answer and an overall deadline. No HTTP package is added to the runtime.

**Forced-by:** 0.5.0 makes the application's first outbound calls. It needs one small GET a second, and must
refuse other hosts, redirects and oversized answers.

**Rejected:**

- `httpx`, already used by the tests — pooling, HTTP/2 and async are of no use at one request a second, and it
  brings several packages into the image to be audited and updated.
- `requests` or `urllib3` — the same cost for the same unused features.
- `urllib.request` — follows redirects and obeys proxy variables unless told not to, so the safe behaviour is
  the one that has to be remembered.

**Consequences:** Any redirect is an error, so a provider that moves its address needs a release. A deployment
that can reach the internet only through a proxy cannot use lookups. The deadline is checked between reads and
does not cover the name lookup, which the system resolver bounds. Revisit if a provider needs uploads, sign-in
flows or many requests at once.

**Verification:** Run on 2026-12-28 with Python 3.13 against a local plain-HTTP server: a 301 came back as a 301 and
was not followed, proxy variables were ignored, an answer dripping ten bytes at a time was cut off at 1.6 s
against a 1.5 s deadline, and an oversized one was refused. The published 0.2.0 backend image holds 148
certificate authorities and verifies names by default. **Not verified:** a call to MusicBrainz through this
client, or from inside the container.
