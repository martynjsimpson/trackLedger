# 0076. An artist is the provider's ID on an accepted match, never a name

**Status:** Accepted
**Date:** 2026-12-28
**Deviates from specification:** No. Applies META-08

**Decision:** An artist identity is a provider's artist ID, taken from the credit of a match the owner has
accepted. Tracks belong to the same artist when their credits carry the same ID. The credit also decides how many
artists a joined name holds. Only what is already stored is used; nothing new is asked of a provider.

**Forced-by:** Two artists can share a name, and one artist can have several. "Simon & Garfunkel" is one artist
and "David Guetta & Sia" are two, and the text cannot say which.

**Rejected:**

- Grouping by spelling and letting the owner separate them: joins strangers until somebody notices.
- Matches not yet accepted: the owner has not said the track is that recording.
- An identity the owner makes up for an artist with no match: needs its own rules for telling artists apart. A
  value can be typed for the track instead.
- Fetching aliases: the spellings that matter are those in the files and on the credits.

**Consequences:** An artist appears only once one of its tracks has an accepted match. Two artists with one name
are listed separately. When MusicBrainz joins or splits artists, stored matches keep the ID they were accepted
with until the owner accepts a new match. Undoing a match removes that track's evidence.

**Verification:** Observed on 2026-12-28 in one lookup and one search: each credited name carries the artist's ID,
its credited form and its own name. **Not verified:** a joined name credited as one artist.
