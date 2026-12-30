# Metadata providers

The outside services TrackLedger can contact, what it sends them, and the terms their data comes under. A provider
is listed here only once TrackLedger uses it.

Terms last checked: MusicBrainz 2026-12-28, AcoustID 2026-12-29, Cover Art Archive 2026-12-30. This is a reading of published pages, not legal advice.

## MusicBrainz

An open music encyclopaedia run by the MetaBrainz Foundation. TrackLedger asks it which
recording a track is, and which album that recording came from.

**Off until you turn it on.** Nothing is sent until you turn MusicBrainz on from the Metadata page. You can turn it
off again there; the next request is not made. What was already found is kept.

### What is sent

Only `musicbrainz.org` is contacted, over HTTPS, and only while a lookup you started is running or a
search by hand is waiting.

| Sent | When |
|---|---|
| A MusicBrainz recording ID | The file already contains one, or you accepted a match and asked for its album |
| A MusicBrainz release ID | A track number is needed from that release, and no answer already held gives it |
| An ISRC (a recording's industry code) | The file already contains one |
| Artist, title and approximate duration | There is no usable ID or code, or it did not settle the match |
| An artist and title you typed, with the track's approximate duration, or a recording ID you pasted | You search by hand for one track |
| TrackLedger's name, version and project address | Every request; MusicBrainz requires it |

The artist and title are the ones you have approved, where you have approved a change. In a
search by hand they are the words you typed. From a pasted link only the recording ID is used; the link is not opened.

Finding an album can make two more kinds of request: the list of releases a recording is on, asked for by its
recording ID and read in pages of up to 100, and one release with its track list, asked for by its release ID.

**Never sent:** audio, fingerprints, file names, folder names or paths, your name, your TrackLedger username or
password, or anything about your NAS.

MusicBrainz sees your internet address, as any website does. Its
[privacy policy](https://metabrainz.org/privacy) says how requests are logged.

### Limits

MusicBrainz allows one request a second from an internet address
([rules](https://musicbrainz.org/doc/MusicBrainz_API/Rate_Limiting)). TrackLedger stays just under that, however
many workers run, so 10,000 different tracks take about three hours. Finding albums mostly uses
answers already held; only some tracks need another request. Other programs on your network that use MusicBrainz
share the same allowance.

When MusicBrainz asks TrackLedger to wait, it waits at least that long. A question it is too
busy to answer is asked again for up to 30 minutes. On 2026-12-28 it turned away most of our test requests with
"currently busy". Answers are kept and reused: 90 days for a
match and 14 days for "nothing found", unless you change them. An old answer is asked for again only when a lookup
needs it.

### Licence

| Data | Licence | Used |
|---|---|---|
| Recordings, artists, releases, ISRCs, dates, durations | [CC0](https://musicbrainz.org/doc/About/Data_License): free to use and keep, no credit required | Yes |
| Tags, genres, ratings, annotations | [CC BY-NC-SA 3.0](https://musicbrainz.org/doc/About/Data_License): credit, non-commercial, share alike | Never requested |

TrackLedger names MusicBrainz beside what came from it and links to the entry, although CC0 does not require it.
No account or key is needed.

## AcoustID

A free service that recognises a recording by how it sounds. TrackLedger uses it for tracks whose tags are too poor to
search with. It answers with MusicBrainz recording IDs only; everything shown about them comes from MusicBrainz.

**Not set up until you add two keys, and then off until you turn it on.** It has its own switch on the Metadata page.
TrackLedger ships no key. AcoustID is used only while MusicBrainz is on too.

### Keys

| Key | Setting | Where it comes from |
|---|---|---|
| Application key | `TRACKLEDGER_ACOUSTID_APP_KEY` | Sign in at acoustid.org and [register an application](https://acoustid.org/new-application) |
| User key | `TRACKLEDGER_ACOUSTID_USER_KEY` | Sign in at acoustid.org and open [your API key](https://acoustid.org/api-key) |

They are different keys and both are needed: from 1 January 2027 AcoustID refuses lookups without a user key. They are
treated as passwords: never shown, never logged, and sent only in request headers, never in an address.

### What is sent

Only `api.acoustid.org` is contacted, over HTTPS, and only while a lookup you started is running or a search by hand is
waiting.

| Sent | When |
|---|---|
| A compressed fingerprint of at most the first two minutes | Identifiers and text did not leave exactly one match, or you asked for one track to be identified by sound |
| The track's whole duration, in seconds | With every fingerprint |
| Your two keys | Every request |
| TrackLedger's name, version and project address | Every request |

A fingerprint is a list of numbers describing the sound. It cannot be played. It is made from the one the analysis
already stored, so a track must have been analysed first.

**Never sent:** audio, tags, file names, folder names or paths, or anything about your NAS. TrackLedger never submits
anything to AcoustID's database.

**Lookups are tied to your AcoustID account**, because they carry your user key. AcoustID also sees your internet
address. When last checked, it kept daily counts for 90 days and server logs for 14
([privacy](https://acoustid.org/privacy)).

### Limits

AcoustID allows about three requests a second for each user ([rules](https://acoustid.org/webservice)). TrackLedger
makes at most two and a half, however many workers run. If AcoustID stays busy for five minutes, or refuses a key,
the lookup carries on without it and the tracks concerned say so. Answers are kept for as long as MusicBrainz's are.

### Licence

| Data | Licence | Used |
|---|---|---|
| Which MusicBrainz recordings a fingerprint belongs to | [CC0](https://acoustid.org/license): free to use and keep, no credit required | Yes |
| Other fingerprints and metadata in the database | [CC BY-SA 3.0](https://acoustid.org/license): credit, share alike | Never requested |

The free service is for **non-commercial use only**. Anyone using TrackLedger commercially needs their own arrangement
with AcoustID.

## Cover Art Archive

A collection of album covers run by MusicBrainz and the Internet Archive. TrackLedger asks it for the front cover of a
release you have settled.

**Off until you turn it on.** It has its own switch on the Metadata page. Turning it off stops the next request; covers
already found are kept.

### What is sent

Only `coverartarchive.org`, `archive.org` and names ending in `.archive.org` are contacted, over HTTPS, and only while
a search for covers you started is running. The archive passes each request on to one of its storage servers, so one
cover usually takes three requests. TrackLedger checks every address first and refuses any other.

| Sent | When |
|---|---|
| The MusicBrainz ID of a release you, or one of your rules, chose | Once for each release |
| TrackLedger's name, version and project address | Every request |

**Never sent:** audio, tags, file names, folder names or paths, or anything about your NAS.

Both organisations see your internet address, and can see which releases were asked about.

### Limits

No limit was in force when last checked ([API page](https://musicbrainz.org/doc/Cover_Art_Archive/API)). TrackLedger
asks about one release a second at most, so 3,000 releases take about an hour. A cover is asked for once. "Not found" is
remembered for 14 days unless you change it. Anything that failed is tried again the next time you search.

### Copyright

**Covers remain the copyright of their owners.** The archive gives no licence for them and says to use them at your own
risk. TrackLedger stores the covers it finds on your NAS for you alone. None is included with TrackLedger or shared by
it. Whether you may put one in your files is for you to decide.
