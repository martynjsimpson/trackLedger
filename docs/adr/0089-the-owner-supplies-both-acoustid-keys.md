# 0089. The owner supplies both AcoustID keys as deployment settings, and TrackLedger ships none

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No. Chooses against option A of R3 in [the provider spike](../spikes/WORK-018.md)

**Decision:** The application key and the user key are two secret deployment settings, given only to the services that
need them and sent only as headers. Without both, identifying by sound is not set up and cannot be turned on.

**Forced-by:** AcoustID requires an application key, and from 1 January 2027 a user key, on every lookup.

**Rejected:**

- Shipping a project key, as AcoustID describes: nobody has registered one, and every installation would share its
  limit and its fate.
- Typing the keys into the page: secrets would then live in the database and its backups.
- AcoustID's linking flow for the user key: stored keys, expiry and polling, for one person who can copy a key once.
- Allowing one key: it works for three more days.

**Consequences:** Setting up takes two pages on acoustid.org and a redeployment. AcoustID's free service is for
non-commercial use, and each owner accepts its terms themselves. Shipping a key later needs a new decision.

**Verification:** AcoustID's documentation and its published server code were read on 2026-12-29: both headers exist, and
a missing user key gives error 21 from 1 January 2027. **Not verified:** registering, or any request with a real key.
