Answer: Release 0.5 can use MusicBrainz and AcoustID, and both allow META-01's caching model as far as their published pages say; AcoustID needs a project application key and, from 1 January 2027, a key from each user; Cover Art Archive is usable but belongs with artwork in 0.6; Discogs should be left out, because its six-hour freshness rule rules the model out.

## Findings

All pages were consulted on 2026-12-28. This is an engineering reading of published terms, not legal advice.

**How far to trust each fact.** Statements are read from the provider's own page unless marked:

- **Observed**: seen in a live response during this spike.
- **Inferred**: the provider says nothing on the point, and this is our conclusion.
- **Unverified**: the official page could not be read, so the fact comes from search-engine extracts of it.

### Summary

| | MusicBrainz | AcoustID | Cover Art Archive | Discogs |
|---|---|---|---|---|
| Credentials | None for reads | Application key, plus a user key from 2027-01-01 | None | Token or registered app (unverified) |
| Rate limit | 1 request/second | About 3 requests/second per user | None at present | 60/minute (unverified) |
| Cache positive results | Yes (inferred from CC0) | Yes (inferred) | Listing yes; images at own risk (inferred) | Not beyond six hours for display (unverified) |
| Cache negative results | Yes (inferred) | Yes (inferred) | Yes (inferred) | Not addressed in what we could read |
| Store indefinitely | Yes for core data | Yes for MusicBrainz IDs | No licence granted for images | No (unverified) |
| META-01 cache model | **Permitted** | **Permitted** | **Permitted for listings; images carry a rights risk** | **Ruled out** |

"Permitted" for the first three means that no published rule forbids it. None of them states a cache lifetime, for hits or for misses.

### MusicBrainz

Sources: [API](https://musicbrainz.org/doc/MusicBrainz_API), [rate limiting](https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting), [search](https://musicbrainz.org/doc/MusicBrainz_API/Search), [data licence](https://musicbrainz.org/doc/About/Data_License), [database contents](https://musicbrainz.org/doc/MusicBrainz_Database), [release group types](https://musicbrainz.org/doc/Release_Group/Type), [privacy](https://metabrainz.org/privacy).

- **Credentials:** none for lookup, browse or search.
- **Identification:** every request needs a User-Agent that lets MusicBrainz contact the application's *maintainers*. The suggested form is `Application/version ( contact-url-or-email )`. The contact is the project, so a project URL is enough and no deployer detail is needed. Blank and library-default agents share a throttled pool.
- **Rate limit:** at most one call per second. It is measured by source IP; exceeding it causes *all* requests to be refused until the rate falls. There is also a site-wide limit that can refuse a compliant client.
- **Scheduling:** applications must not wake at a fixed time to run bulk queries, and must not poll to see whether metadata has changed. An application that causes load this way will be blocked.
- **Positive caching and indefinite storage:** core data is CC0, so both are allowed without limit. The no-polling rule constrains *refresh*: an expired entry may be fetched again when needed, but not swept on a timer.
- **Negative caching:** not addressed. Nothing forbids it, and it reduces load (inferred).
- **Redistribution:** core data, none. Supplementary data is CC BY-NC-SA 3.0: credit, non-commercial use, and the same licence on derivatives.
- **Attribution:** none required for core data. Supplementary data requires credit to MusicBrainz; no wording or placement is prescribed.

| CC0 core | CC BY-NC-SA 3.0 supplementary |
|---|---|
| Artists and aliases, artist credits, recordings (title, duration, ISRC), release groups and types, releases (date, country, label, barcode, media, tracks), relationships, MBIDs, the list of genre names | Tags, **which genre is attached to which entity**, ratings, annotations, derived statistics, search indexes, edit history |

The trap is genre: the names are CC0, but an entity's genres are tags and are not.

### AcoustID

Sources: [web service](https://acoustid.org/webservice), [FAQ](https://acoustid.org/faq), [licence](https://acoustid.org/license), [database](https://acoustid.org/database), [privacy](https://acoustid.org/privacy).

- **Credentials, two keys:**
  - *Application key*: required on every request. It belongs to the developer, who registers once and ships it with the application. Deployers need not each register one. Open-source use is free.
  - *User key*: optional on lookups today and **required from 1 January 2027, four days after this spike**. Without it, a lookup fails with error code 21, `user_key_required`. It belongs to the user and must never be in our code.
  - A user key is either pasted from the user's AcoustID API key page, or obtained by a linking flow (`/v2/user/request_link`, then `/v2/user/link_status`). A linked key works only for the requesting application and lapses after a year unused.
- **Key transport:** headers `Acoustid-App-Key` and `Acoustid-User-Key` are preferred, because keys in URLs reach logs.
- **Identification:** no User-Agent rule was found. The application key identifies the client.
- **Rate limit:** about 3 requests/second for each user, with extra service-wide limiting at busy times. Refusal is HTTP 429 with error code 14. Clients must wait, and wait longer after each further refusal. No Retry-After header is documented (unverified, as no call was made). Applications expecting significant traffic are asked to say so in advance.
- **Positive and negative caching:** neither is addressed. Nothing forbids either (inferred).
- **Indefinite storage and redistribution:** the AcoustID-to-MusicBrainz mapping is CC0. The remaining fingerprints and metadata are CC BY-SA 3.0: storable, but redistribution needs credit and the same licence.
- **Attribution:** none for the mapping. CC BY-SA data needs credit; no wording or placement is prescribed.
- **Commercial use:** the free service is non-commercial only. Our Apache-2.0 licence allows commercial use of TrackLedger, so a commercial deployer needs their own arrangement with AcoustID.

The registration page requires sign-in, so any extra terms shown there are unverified.

### Cover Art Archive

Sources: [overview and policy](https://musicbrainz.org/doc/Cover_Art_Archive), [API](https://musicbrainz.org/doc/Cover_Art_Archive/API), [home page](https://coverartarchive.org/), [Internet Archive terms](https://archive.org/about/terms).

- **Credentials and identification:** none documented. Send the MusicBrainz User-Agent anyway.
- **Rate limit:** the API page says none is in place, though it documents 503 for exceeding one.
- **Licence:** none is granted for images. Copyright stays with the owners and use is at the user's own risk. Internet Archive terms also apply. That page returned no readable text; extracts describe non-commercial, scholarship and research use with the user responsible for non-infringement (unverified).
- **Positive caching and indefinite storage:** not addressed. The JSON listing is low risk. Keeping an image in a private catalogue is the owner's decision and risk (inferred).
- **Negative caching:** not addressed; a 404 means no such release or no chosen front image (inferred as cacheable).
- **Redistribution:** no permission. Images must not enter fixtures, documentation, screenshots or container images.
- **Attribution:** no wording is prescribed. Show the source and release.
- **Observed shape:** `/release/{mbid}` returned 307 to `archive.org`, then 302 to a numbered `*.ca.archive.org` host, then 200 with JSON. Image links inside use `http://`. A fixed host allowlist would fail.

### Discogs

Sources: [API terms of use](https://support.discogs.com/hc/en-us/articles/360009334593-API-Terms-of-Use), [developer documentation](https://www.discogs.com/developers), [authentication announcement](https://www.discogs.com/forum/thread/1189875), [data dumps](https://data.discogs.com/).

**The first two pages returned HTTP 403 to every automated request. Everything here except the dumps is unverified.** The extract of the terms carried a last-updated date of 27 May 2025.

- **Credentials:** a personal access token or registered application. Staff announced that unauthenticated calls stop working from 1 December; the year was not shown.
- **Identification:** a unique User-Agent.
- **Rate limit:** 60 requests/minute when authenticated.
- **Positive caching:** content more than six hours older than Discogs' own may not be displayed, and may not be kept longer than the service needs.
- **Negative caching:** nothing found.
- **Indefinite storage:** incompatible with those rules.
- **Redistribution:** "Restricted Data", which includes images, user data and marketplace data, may not be passed to third parties or used commercially. Other content is described as CC0, but the six-hour rule was worded to cover all API content.
- **Attribution:** the text "Data provided by Discogs" with a link. Exact placement could not be read.
- **Alternative (verified):** the monthly dumps are CC0. They avoid the API's freshness rule but mean importing a large XML dataset.

### Privacy: PRD section 7 against each API

No integration needs audio, and none of the endpoints considered here accepts it.

| Provider | What a request sends | Consequence |
|---|---|---|
| MusicBrainz | Artist, title, duration, or an MBID/ISRC; IP and User-Agent | Meets PRD section 7. Parameters are logged, so never send paths, raw filenames or library names |
| AcoustID | Fingerprint, whole-file duration, application key, user key; IP and User-Agent | Meets it, with disclosure. The user key ties lookups to a person: daily counts are kept 90 days and server logs 14 days |
| Cover Art Archive | Release MBID; IP and User-Agent | Meets it. Internet Archive also sees the request |
| Discogs | Search text or ID, plus the user's token | Meets it on content, but each search is tied to an account |

AcoustID's `submit` endpoint publishes fingerprints and metadata permanently. TrackLedger should never call it.

### MusicBrainz WS/2 reference for the implementation

Root `https://musicbrainz.org/ws/2/`; add `fmt=json`.

| Need | Request |
|---|---|
| Search | `/recording?query=recording:"T" AND artist:"A" AND dur:[lo TO hi]&limit=N` |
| Lookup by MBID | `/recording/{mbid}?inc=artist-credits+isrcs+releases+release-groups+media` |
| Lookup by ISRC | `/isrc/{isrc}?inc=artist-credits` |
| All releases of a recording | `/release?recording={mbid}&inc=release-groups+artist-credits+media&limit=100&offset=N` |

- **Search fields:** `dur` is milliseconds; `qdur` is milliseconds divided by 2000. Others include `isrc`, `arid`, `primarytype`, `secondarytype`, `status` and `video`. Limit is 1 to 100, default 25. Escape Lucene special characters in tag text, then URL-encode.
- **Score:** 0 to 100 text relevance from the search engine; the page does not define it further. It is not a probability of a match. Observed: a search for "Titanium" by David Guetta scored a Spanish version and a bachata version 100, and the ordinary recordings 99.
- **Lookups return at most 25 linked releases, ordered by ID and not by date.** The earliest album therefore cannot be chosen from a lookup that returns 25. Use the browse request and page until `release-count` is reached; pages can be short, because a browse response is also capped at 500 tracks.
- **ISRC lookup** returns a list, not one recording. Observed: one ISRC returned two recordings, and `inc=releases` returned no releases although the documentation says it is supported. Follow it with a lookup per MBID.
- **Not found** (observed): an unknown ISRC gives 404 with a JSON error.
- **503** (observed): JSON body with an `error` text saying the server is busy, `retry-after: 1`, and `x-ratelimit-zone: global`. Six of ten calls failed this way. Calls spaced about 4 seconds apart all failed; three of four spaced 15 seconds apart succeeded. One second is a minimum wait, not a sufficient one.
- **Release group:** `primary-type` is a string (Album, Single, EP, Broadcast, Other). `secondary-types` is a list, such as `["Compilation"]`; Live, Remix, DJ-mix, Soundtrack and Demo are other values. Observed: in search results the key is *absent* when there are none.
- **Dates:** release `date` and `first-release-date` are strings of varying precision. Observed: `2012`, `2011-08-24`, and missing. Keep the precision; do not turn `2012` into 1 January.
- **Artist credits:** an ordered list of `name` (as credited), `artist` (canonical name, ID) and `joinphrase`. The display string is each name followed by its join phrase. Observed: in search results the last `joinphrase` is absent; in lookups it is an empty string.
- **Join phrases are not reliable roles.** Observed: the same ISRC led to two "Titanium" recordings, one crediting Sia with ` & ` and the other with ` feat. `. META-10 must treat such disagreement as ambiguous.

The browse request failed with 503 both times, so its shape is from documentation only. No AcoustID or Discogs API call was made.

## Recommendations

**R1. Integrate MusicBrainz first, enabled by the owner.** Obligations:

- One shared limiter for the whole deployment, at no more than one request per second.
- User-Agent `TrackLedger/<version> ( https://github.com/martynjsimpson/trackLedger )`, built from the running version.
- No fixed-time bulk jobs, and no timed refresh of cached entries.

**R2. Integrate AcoustID second, with both keys supported from the first release.** Send both as headers. Use `meta=recordingids` only, so that what is stored is the CC0 mapping, and get metadata from MusicBrainz. Without both keys the adapter reports itself unavailable, and nothing else is affected. Map error 21 to an authentication failure, not to "no match". Never call `submit`.

**R3. Decide where the AcoustID application key comes from.** The project owner must register the application; no agent can.

- *Option A:* ship one project key as the default, as AcoustID's documentation describes, with an environment override.
- *Option B:* every deployer registers their own application.

Recommendation: **A as the destination, starting from the environment setting alone.** The setting works before a key exists and keeps credentials out of the repository. Adding the shipped default later is a small, separate change that needs the owner's approval.

**R4. Take the AcoustID user key from a deployment environment variable in 0.5.** Treat it as a secret and never log it. Consider the linking flow later; it suits a NAS application but adds key storage and states to manage.

**R5. Keep META-01's cache for MusicBrainz and AcoustID, with these rules.**

- Cache a negative result only from a successful empty response or a 404. Never from 429, 503, a timeout or an authentication failure.
- Suggested lifetimes are 90 days for hits and 14 days for misses. These are our judgement, not provider rules, so make them configurable.
- Expiry makes an entry eligible for refetch when next needed. It does not trigger a refetch.
- Metadata accepted into the catalogue is kept permanently with its provider, source ID and retrieval time. It does not expire with the cache.

**R6. Back off properly on refusal.** Treat Retry-After as a minimum, then back off exponentially with jitter within a retry budget. For AcoustID, stay below 3 requests/second and lengthen the wait after each 429. When the budget runs out, leave the item pending and resumable.

**R7. Do not request MusicBrainz tags, genres, ratings or annotations in 0.5.** This keeps all stored MusicBrainz data CC0. Keep genre in the model, filled from existing tags. If provider genres are wanted later, treat the credit, non-commercial and share-alike terms as a separate decision.

**R8. Choose albums from the full release list.** Browse and page all releases before applying META-09's earliest-album rule, and leave the album unresolved if the list is incomplete. Do not use search score as confidence; compare title, version, credit and duration separately.

**R9. Defer Cover Art Archive to 0.6 with ART-02.** Then: accept only `coverartarchive.org`, `archive.org` and subdomains of `archive.org` over HTTPS, re-checking every redirect; upgrade `http://` links; show source and release; tell the owner that images remain copyrighted; ship no retrieved image.

**R10. Do not integrate the Discogs API in 0.5.** Before reconsidering META-05, a person must read the live terms in a browser and confirm the six-hour rule. If Discogs data is wanted, assess the CC0 dumps first.

**R11. Create `docs/PROVIDERS.md` as the home for provider terms and attribution, and point NOTICE to it by name.** For each provider, record terms links, date checked, data sent, licence, keys and commercial limits. Show the provider name and a source link beside each candidate, and list MusicBrainz and AcoustID with their licences in the application's settings or about page. MusicBrainz core data and the AcoustID mapping do not require this credit; it is courtesy and provenance.

**R12. Disclose before enabling.** Each provider needs its own switch, with a statement of what is sent. For AcoustID, say that lookups are attributed to the user's account. Build queries from selected fields only, never from a path or raw filename.

**R13. Generate the AcoustID fingerprint in the form its API accepts.** TrackLedger stores raw Chromaprint values, while the API's examples use the compressed text form. Run `fpcalc` without `-raw` for lookups, and send the whole file's duration, not the analysed portion's. This keeps to ADR-0016's separate-program decision.

**R14. Test against synthetic provider responses.** Cover the observed cases: 503 with Retry-After, 404, absent `secondary-types`, partial dates, several recordings for one ISRC, conflicting join phrases, exactly 25 linked releases, and AcoustID errors 14 and 21. Automated tests must not call live providers.
