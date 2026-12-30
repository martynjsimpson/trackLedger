# 0098. A cover request follows redirects, but only inside the archive

**Status:** Accepted
**Date:** 2026-12-30
**Deviates from specification:** No — amends
[ADR-0053](0053-providers-are-called-with-the-standard-library.md) for the Cover Art Archive

**Decision:** A cover request may be redirected a few times, each time only to `coverartarchive.org`, `archive.org` or
a name ending in `.archive.org`, over verified HTTPS on the standard port. Every address is checked before anything is
sent to it. Any other address ends the request as a recorded failure. MusicBrainz and AcoustID still follow none.

**Forced-by:** The archive answers every image request with redirects to a storage host whose name changes, so the
one-fixed-host rule of 0053 cannot serve it.

**Rejected:**

- Following any redirect: a wrong or hostile answer could send the worker to an address on the home network.
- A fixed list of storage hosts: they change without notice.
- Checking the numeric address too: a host on the home network cannot present a certificate for these names, so the
  HTTPS check already refuses it.
- Accepting plain HTTP where the archive offers it: the same address is asked for over HTTPS instead.

**Consequences:** One limit on time and size covers the whole chain. A change of storage domain by the archive stops
covers until TrackLedger is updated, with a reason the owner can read.

**Verification:** Run on 2026-12-30 against a local stand-in: three hops succeeded with plain HTTP upgraded; an
outside host, look-alike names, a user name in the address, another port, a numeric address, other schemes, a loop and
a missing address were each refused, with nothing sent to them. **Not verified:** certificate checking in this path,
which the stand-in did not exercise, and the live service.
