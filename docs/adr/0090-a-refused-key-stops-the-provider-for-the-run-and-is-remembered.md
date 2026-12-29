# 0090. A refused key stops that provider for the rest of the run, and is remembered until an answer arrives

**Status:** Accepted
**Date:** 2026-12-29
**Deviates from specification:** No

**Decision:** When a provider refuses the credentials, nothing more is asked of it in that run and the refusal is stored
beside its request limit. The page shows it until the provider next answers. A later run tries once again.

**Forced-by:** A refused key must never look like "no match", and repeating it for thousands of tracks is abuse. The
worker finds out, but the owner has to be told, possibly after the run has ended.

**Rejected:**

- Turning the provider off: only the owner changes that ([0055](0055-provider-consent-is-stored-and-only-the-owner-writes-it.md)).
- Blocking until the owner clears it: a second switch to forget after the key is put right.
- Remembering which key was refused, to resume when it changes: keeps something derived from a secret, to save one
  request a run.
- The job's error alone: the lookup itself succeeds, so there is none.

**Consequences:** One refused request each run while a key stays wrong. The notice can outlast a corrected key until the
next lookup, so it says when the refusal happened. Tracks passed over say so themselves.

**Verification:** AcoustID's published server code, read on 2026-12-29, gives HTTP 400 for a bad key as well as for a bad
fingerprint, so the error code must be read and the status is not enough. **Not verified:** a live refusal.
