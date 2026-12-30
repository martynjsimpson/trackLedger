# TrackLedger

Self-hosted, open-source music library reconciliation for large, imperfect collections.

TrackLedger helps the owner of a big, messy music library understand it, find duplicates, enrich its
metadata and organise it — without handing the files to a cloud service, and without a tool that quietly
rewrites them. The catalogue is the working source of truth; the filesystem stays the authority on what
physically exists.

Its core workflow is **discover → analyse → propose → review → approve → apply → verify**. Analysis never
modifies music files. You simulate the library you want, review it, and only then deliberately apply a frozen
change plan.

---

> ## Release 0.6 adds to what your tracks have
>
> TrackLedger **reads** your library: it scans it, records every file with its native tags, technical
> properties and embedded artwork, and gives you a searchable catalogue with an issue-driven overview.
> It works out which files are the same audio, suggests which copy to keep, and turns your decisions into a
> plan you can review and approve. From 0.5 it can also ask MusicBrainz what a track is, if you turn that on,
> and, with your own AcoustID keys, identify a track with poor tags by how it sounds. From 0.6 it can find front covers for the releases you have
> chosen, and measure the tempo and key of tracks that have none, and point out signs of poor audio.
>
> **Three formats are read natively:** MP3, FLAC, and M4A containing either AAC or ALAC. Each is read
> through its own metadata vocabulary — ID3 frames, Vorbis comments, MP4 atoms — and nothing is converted.
> Other audio formats, such as WAV and WMA, are inventoried and counted but not parsed.
>
> **Five kinds of evidence**, each recorded with its algorithm, version and limitations: identical bytes,
> identical encoded audio, identical decoded audio, acoustic fingerprint similarity, and text and duration
> candidates. They are presented as **one** review, not five lists.
>
> **It still changes nothing.** Your library is mounted read-only and no container in this release can write
> to it. **TrackLedger never transcodes or converts anything**, in this release or any planned one. Marking a
> copy "not wanted" records what you want — it moves nothing, changes nothing and deletes nothing. No release
> ever permanently deletes music.
>
> **Not implemented yet:** any ability to modify files (0.7). See [Roadmap](#roadmap).
>
> **Authentication is single-owner**, from credentials you set in the deployment's environment. There is no
> registration and no password recovery. Deploy on a trusted private network or behind an authenticating
> reverse proxy.

---

## Table of contents

- [Safety model](#safety-model)
- [Architecture](#architecture)
- [Deploying on a NAS with Portainer](#deploying-on-a-nas-with-portainer)
- [Environment variable reference](#environment-variable-reference)
- [System status page](#system-status-page)
- [Using TrackLedger](#using-trackledger)
- [Local development](#local-development)
- [Testing and verification](#testing-and-verification)
- [Building and publishing a release](#building-and-publishing-a-release)
- [Upgrading and rolling back](#upgrading-and-rolling-back)
- [Backup and restore](#backup-and-restore)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Licence](#licence)

---

## Safety model

TrackLedger is designed around the assumption that it will eventually be pointed at a library of 20,000+
irreplaceable files. Safety is architectural, not a setting.

- **The music library is mounted strictly read-only.** Every container mounts it `:ro`.
- **No container in this release can write to music.** There is no execution worker, and no code path that
  modifies, moves, renames or deletes a music file.
- **Effective access is detected and reported, not assumed.** The status page reads the kernel's own mount
  flags from `/proc/self/mountinfo` and reports the actual access mode. It never tests writability by
  attempting to write to your library — a probe that writes in order to prove it cannot write succeeds
  precisely when the mount is misconfigured, which is the one case that matters.
- **Tests never touch your library.** Automated tests use temporary directories and synthetic fixtures, and
  assert that writes to the fixture mount fail with `EROFS` and that fixture bytes are unchanged afterwards.
- **Analysis reads and nothing more.** From 0.3 the workers decode audio and run external programs over your
  files. Each is opened read-only and given to the program as an argument; the programs write only to their
  own output, which is consumed and discarded. The test suite hashes every fixture before and after a full
  analysis and asserts the bytes are identical, and the release gate does the same against the published
  images.
- **A decision is not an action.** Marking a copy "not wanted" records what you want. It moves nothing,
  changes nothing and deletes nothing, in this release or any other: TrackLedger has no code path that
  permanently deletes music, by design and for ever.
- **No secrets are exposed.** Credentials never appear in logs, health endpoints, the API or the frontend,
  and a test asserts this.
- **Least privilege.** Containers run as a non-root user with all Linux capabilities dropped,
  `no-new-privileges`, and a read-only root filesystem. Only the web port is published.

> **Read-only is a permanently supported mode, not a temporary limitation.** Discovery, analysis, metadata
> enrichment, reconciliation, planning and approval are all designed to work without write access, and will
> continue to. A read/write deployment becomes available as an _opt-in_ in release 0.7, behind a separate
> Compose profile, an in-app enable flag and explicit per-batch confirmation — after backup and restore have
> been tested. Choosing never to grant write access remains a fully supported way to run TrackLedger.

## Architecture

A modular monolith with durable PostgreSQL-backed background workers. No Redis, no message broker, no
external AI dependency.

```
browser ──▶ web (nginx, SPA + /api proxy)
                 │
                 ▼
            api (FastAPI) ───────────────▶ db (PostgreSQL)
                                              ▲   ▲
            analysis worker ──────────────────┘   │
            media worker ─────────────────────────┤
            metadata worker ──────────────────────┘

            migrate (one-shot, runs before the rest) ─▶ db
```

| Component | Technology                                                                     |
| --------- | ------------------------------------------------------------------------------ |
| Frontend  | React 19, TypeScript, Mantine, Vite                                            |
| Backend   | Python 3.13, FastAPI, SQLAlchemy 2, Alembic                                    |
| Database  | PostgreSQL 16                                                                  |
| Jobs      | PostgreSQL-backed durable queue (`FOR UPDATE SKIP LOCKED`, leases, heartbeats) |
| Delivery  | GitHub Actions → GitHub Container Registry → Portainer Git stack               |

All three worker pools run the **same backend image** with different commands. Only the web service publishes a host
port; the database, API and workers are reachable only on the stack's private network.

Detailed design lives in [`docs/PRD.md`](docs/PRD.md) and
[`docs/TECHNICAL_ARCHITECTURE.md`](docs/TECHNICAL_ARCHITECTURE.md).
Decisions that deviate from them are recorded in [`docs/adr/`](docs/adr/).

## Deploying on a NAS with Portainer

Verified on a Synology DS1621+ running Portainer CE 2.45.3 LTS.

### 1. Prepare the host directories

Over SSH on the NAS. Use your own volume name if it is not `volume1`.

```bash
mkdir -p /volume1/docker/trackledger/postgres /volume1/docker/trackledger/assets
```

Find the UID and GID the containers must run as — these are _your_ account's values, not root's:

```bash
id -u; id -g
```

On DSM this is typically something like `1029` and `100` (the `users` group). Make the assets directory
writable by them:

```bash
chown -R "$(id -u):$(id -g)" /volume1/docker/trackledger/assets
```

> **This is the single most common deployment failure.** If the assets directory is not writable by
> `PUID:PGID`, everything comes up green _except_ "Application storage", because the workers are the only
> containers that need write access there. See [ADR-0008](docs/adr/0008-configurable-container-uid-gid.md).

The PostgreSQL directory needs no `chown`: the database image manages its own ownership.

### 2. Create the stack in Portainer

**Stacks → Add stack → Git repository**

| Field                | Value                                           |
| -------------------- | ----------------------------------------------- |
| Name                 | `trackledger`                                   |
| Repository URL       | `https://github.com/martynjsimpson/trackLedger` |
| Repository reference | `refs/tags/v0.6.3`                              |
| Compose path         | `docker-compose.yml`                            |
| Automatic updates    | **Disabled**                                    |

Pin a release tag, not a branch. Upgrades should be a decision, not something that happens overnight.

### 3. Set the environment variables

In the stack's **Environment variables** section. Copy-and-paste-ready — adjust the marked values:

```
GHCR_OWNER=martynjsimpson
TRACKLEDGER_VERSION=0.6.3
BIND_ADDRESS=192.168.1.10
WEB_PORT=8080
MUSIC_PATH=/volume1/music
DB_DATA_PATH=/volume1/docker/trackledger/postgres
ASSETS_PATH=/volume1/docker/trackledger/assets
DB_PASSWORD=change-this-to-something-random
DB_API_PASSWORD=change-this-to-something-else
DB_WORKER_PASSWORD=change-this-to-a-third-value
TRACKLEDGER_OWNER_PASSWORD=choose-your-login-password
PUID=1029
PGID=100
```

| Change this                             | To                                                                              |
| --------------------------------------- | ------------------------------------------------------------------------------- |
| `BIND_ADDRESS`                          | Your NAS's LAN IP. There is no default: exposure is always an explicit decision |
| `MUSIC_PATH`                            | Where your music actually lives                                                 |
| `DB_PASSWORD`                           | A strong random value — `openssl rand -base64 24`                               |
| `DB_API_PASSWORD`, `DB_WORKER_PASSWORD` | Two more strong random values, different from each other                        |
| `TRACKLEDGER_OWNER_PASSWORD`            | Your login password. Over plain HTTP, also see the upgrade notes                |
| `PUID` / `PGID`                         | The values from `id -u` and `id -g` in step 1                                   |

`TRACKLEDGER_VERSION` must match the Git tag without the `v`. Tag `v0.6.3` → `TRACKLEDGER_VERSION=0.6.3`.

Then **Deploy the stack**.

### 4. Verify the deployment

Open `http://<BIND_ADDRESS>:<WEB_PORT>`. Every indicator on the status page should read **OK**:

| Indicator           | What green means                                                      |
| ------------------- | --------------------------------------------------------------------- |
| PostgreSQL          | The database answered a real query                                    |
| Database migrations | The schema is at the revision this build expects                      |
| Background workers  | All three pools wrote a heartbeat within the staleness threshold      |
| Persistent data     | The installation marker was found — your data directory is being used |
| Application storage | A worker wrote, fsynced, read back and deleted a probe file           |
| Music library mount | The kernel reports the mount as `ro`, and it is readable              |

Then press **Run a test job**. It should move `queued → running → succeeded` with visible progress. That
single action proves the whole chain: browser → web → API → PostgreSQL → worker → back.

Your library is created automatically by the migration task, from `TRACKLEDGER_LIBRARY_NAME`,
`TRACKLEDGER_QUARANTINE_DIR` and `TRACKLEDGER_SCAN_EXCLUSIONS`. **Settings** shows what it resolved to.
There is nothing to set up by hand; if Overview says no library is configured, the migration task did
not complete — check its log, which ends with `library_provisioned`.

Then press **Full verification scan** on Overview to inventory the library. It reads your files and
writes nothing to them.

> The music library check never writes to your library, in any configuration. It reads the kernel's own
> mount flags. See [ADR-0005](docs/adr/0005-read-only-mount-verification.md).

## Environment variable reference

Every setting comes from the environment, so one image serves development, CI and production with no rebuild.
[`.env.example`](.env.example) carries the same information with longer explanations.

### Required — the stack refuses to start without these

| Variable                     | Purpose                                                                     | Example                                |
| ---------------------------- | --------------------------------------------------------------------------- | -------------------------------------- |
| `GHCR_OWNER`                 | Registry namespace holding the published images                             | `martynjsimpson`                       |
| `TRACKLEDGER_VERSION`        | Image tag to deploy, without the leading `v`                                | `0.6.3`                                |
| `BIND_ADDRESS`               | Host address the web interface binds to. No default, deliberately           | `192.168.1.10`                         |
| `MUSIC_PATH`                 | Absolute host path to your music. **Mounted read-only**                     | `/volume1/music`                       |
| `DB_DATA_PATH`               | Absolute host path for PostgreSQL data                                      | `/volume1/docker/trackledger/postgres` |
| `ASSETS_PATH`                | Absolute host path for application storage. Must be writable by `PUID:PGID` | `/volume1/docker/trackledger/assets`   |
| `DB_PASSWORD`                | Owner role password; owns the schema and runs migrations                    | —                                      |
| `DB_API_PASSWORD`            | API role password. Reads the catalogue, enqueues jobs, no DDL               | —                                      |
| `DB_WORKER_PASSWORD`         | Worker role password. Reads and writes catalogue data, no DDL               | —                                      |
| `TRACKLEDGER_OWNER_PASSWORD` | Your login password. No default                                             | —                                      |

### Defaulted — override only if you need to

| Variable                                     | Default              | Purpose                                                                                                  |
| -------------------------------------------- | -------------------- | -------------------------------------------------------------------------------------------------------- |
| `WEB_PORT`                                   | `8080`               | Published host port. Change freely; no rebuild needed                                                    |
| `TRACKLEDGER_OWNER_USERNAME`                 | `owner`              | Your login username                                                                                      |
| `TRACKLEDGER_SESSION_LIFETIME_SECONDS`       | `604800`             | How long a login lasts. Seven days                                                                       |
| `TRACKLEDGER_ALLOW_INSECURE_COOKIES`         | `false`              | Set `true` for plain HTTP on a trusted LAN. See the upgrade notes                                        |
| `DB_API_USER`                                | `trackledger_api`    | API role name                                                                                            |
| `DB_WORKER_USER`                             | `trackledger_worker` | Worker role name                                                                                         |
| `PUID`                                       | `10001`              | UID the backend containers run as. Set to `id -u` on a NAS                                               |
| `PGID`                                       | `10001`              | GID the backend containers run as. Set to `id -g` on a NAS                                               |
| `DB_NAME`                                    | `trackledger`        | Database name                                                                                            |
| `DB_USER`                                    | `trackledger`        | Database role                                                                                            |
| `TRACKLEDGER_LOG_LEVEL`                      | `INFO`               | `DEBUG`, `INFO`, `WARNING` or `ERROR`                                                                    |
| `TRACKLEDGER_LOG_FORMAT`                     | `json`               | `json` for production, `console` for development                                                         |
| `TZ`                                         | `UTC`                | Affects log rendering only; timestamps are stored in UTC                                                 |
| `TRACKLEDGER_MEDIA_CONCURRENCY`              | `1`                  | Media worker replicas, 1–8                                                                               |
| `TRACKLEDGER_PEAKS_BUCKET_COUNT`             | `2000`               | Maximum display buckets, 100–8000                                                                        |
| `TRACKLEDGER_PEAKS_DECODE_TIMEOUT_SECONDS`   | `300`                | Wall-clock decode deadline, 1–3600 seconds                                                               |
| `TRACKLEDGER_PEAKS_MAX_DECODED_SECONDS`      | `7200`               | Longest audio to display, 1–43200 seconds                                                                |
| `TRACKLEDGER_METADATA_CACHE_DAYS`            | `90`                 | Days an answer from MusicBrainz is reused before TrackLedger may ask again                               |
| `TRACKLEDGER_METADATA_EMPTY_CACHE_DAYS`      | `14`                 | The same, for "nothing found"                                                                            |
| `TRACKLEDGER_WORKER_HEARTBEAT_SECONDS`       | `10`                 | Seconds between worker heartbeats                                                                        |
| `TRACKLEDGER_WORKER_HEARTBEAT_STALE_SECONDS` | `45`                 | Age at which a worker is reported stale. Must exceed the interval above                                  |
| `TRACKLEDGER_JOB_LEASE_SECONDS`              | `60`                 | Job lease duration. Must exceed the heartbeat interval                                                   |
| `TRACKLEDGER_JOB_POLL_INTERVAL_SECONDS`      | `2`                  | Idle polling interval                                                                                    |
| `TRACKLEDGER_JOB_MAX_ATTEMPTS`               | `3`                  | Attempts before a job is marked failed                                                                   |
| `TRACKLEDGER_LIBRARY_NAME`                   | `Music library`      | Display name for your library                                                                            |
| `TRACKLEDGER_QUARANTINE_DIR`                 | `_quarantine`        | Subtree reserved and never catalogued, relative to the library root. Changing it is not free — see below |
| `TRACKLEDGER_SCAN_EXCLUSIONS`                | _(empty)_            | Comma-separated directories to skip, relative to the library root. Capitals do not matter                |

### Optional

| Variable                        | Purpose                                                                                                                                                                      |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DATABASE_URL`                  | Full connection URL, overriding the discrete `DB_*` variables. Only for an external PostgreSQL; you own the percent-encoding. Leaving it blank is the same as not setting it |
| `TRACKLEDGER_ACOUSTID_APP_KEY`  | Your AcoustID application key. Needed, with the user key, to [identify tracks by sound](#identifying-tracks-by-how-they-sound)                                               |
| `TRACKLEDGER_ACOUSTID_USER_KEY` | Your AcoustID user key. A different key from the application key                                                                                                             |
| `VAULT_PATH`                    | Reserved for release 0.7. Unused until then                                                                                                                                  |

The stack validates these at startup and fails with a message naming the variable you would actually edit.
To check configuration without deploying, run `trackledger config-check` inside the API container — it prints
the effective settings with credentials redacted.

## Using TrackLedger

### Signing in

One owner, credentials from the deployment's environment. No registration, no password recovery; to change
the password, change `TRACKLEDGER_OWNER_PASSWORD` and redeploy — which also signs out every existing
session, by design.

### Scanning

**Nothing scans on deployment.** Start one yourself from the Overview:

| Scan                       | What it does                                                                                              |
| -------------------------- | --------------------------------------------------------------------------------------------------------- |
| **Scan for changes**       | Incremental. Skips files whose size and modification time are unchanged. Fast                             |
| **Full verification scan** | Re-reads and re-hashes every file. The only way to catch a change that did not move the modification time |

Scans run as background jobs, so you can close the browser. Progress, cancellation and history are on the
Jobs page.

A scan that could not read some directory reports **partial coverage**, and when that happens **no file is
marked missing** — an unreadable directory is not an absent one. The Overview names the directories it
could not read.

### What is excluded

| Excluded                                          | Why                                                                                                                                |
| ------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------- |
| The quarantine subtree (`_quarantine` by default) | Reserved from the first scan. Anything placed there is never catalogued, and changing the setting keeps excluding the old location |
| Directories you configure                         | Pruned during traversal, so they are never read                                                                                    |
| Symlinks                                          | Never followed. A symlink out of the library would let the catalogue escape its root                                               |

### The Overview

**Clean-up, step by step** lists the clean-up in order: scan, remove duplicates, identify tracks, tidy albums,
artist names and problems, covers, tempo and key, name and folder, approve proposals, confirm the batch. Each step
says whether it is done, has something left, is working, or is waiting, and what for. **Continue** opens the next
one. It is a guide, not a lock: every page and step stays open whatever it says.

MusicBrainz, AcoustID, covers, and tempo and key can be skipped and brought back. That is remembered with your
library, and skipping changes no answer, proposal or setting. The menu follows the same order.

Below that, the page is issue-driven: each count is a link that opens the catalogue filtered to exactly those files, using the same
definition the count came from. Counts distinguish four things:

| Shown                 | Means                                           |
| --------------------- | ----------------------------------------------- |
| A number              | Measured                                        |
| _Not analysed_        | No scan has completed. **Not the same as zero** |
| _Scanning…_           | A scan is running now                           |
| _Not in this release_ | Arrives later; the release is named             |

### The catalogue

Server-side search, filtering, sorting and pagination, so a 50,000-file library is never loaded into the
browser. Selecting all matching files freezes an exact list of ids rather than a filter re-evaluated later,
so a future bulk operation acts on what you reviewed.

Clicking a file shows its tags, its technical properties measured from the audio, its **raw ID3 frames**
exactly as read — including unknown and custom frames — and its embedded artwork.

## Listening while reviewing

Use ▶ in Catalogue, file detail, duplicate groups or candidate pairs to play that physical copy. Use ＋ to
append it without interrupting playback. Each activation adds one occurrence, including
a double click. The player stays mounted through navigation. Playback uses the original
file and requires browser support for its codec. A changed revision requires a fresh selection.

Open the numbered queue in the player, or in the header when idle. Play now takes one
occurrence out of the list. Move, remove and clear affect upcoming items only. Next and
natural completion take the first upcoming item. Previous always starts the preceding
copy from the beginning, even partway through a track, and puts the interrupted copy
first in the queue. History and the visible list of skips each retain up to 50 entries.
An unavailable copy is skipped with a reason. Playback stops when the queue runs out.

Dismissing the player stops audio and keeps upcoming items. Refreshing the page,
signing out or losing the session clears playback and queue state.

Click or drag to seek. With the slider focused, use the arrow keys for five-second
steps and Home or End for the endpoints. The seek bar works while a waveform is
pending or unavailable. Starting playback requests waveform generation for that copy. The media worker
uses FFmpeg to measure the extrema across all channels at the native sample rate,
including silence, without normalisation. PostgreSQL caches the result by revision and
algorithm settings. An over-limit track keeps the seek bar. After fixing a decode
problem, retry the failed job in Jobs and reopen the track.

The Candidates tab shows cached waveforms for the two current copies on a shared time
and amplitude scale. Opening a page of candidates only reads the cache. Press Play
on a copy to generate a missing waveform. The docked player stays accessible above
the review drawer while you compare copies.

### Finding duplicates

The check for duplicates is **separate from scanning** and you start it yourself. A scan records what is on disk;
the check works out which recordings are the same. Nothing is checked on deployment, and the two can never run at
the same time.

Open **Duplicates** and press _Check for duplicates_. The first run on a large library is slow — it reads every file twice
over, once to hash its encoded audio and once to fingerprint it. Every run after that is incremental: only
new and changed files are examined, so re-running after adding a few albums takes seconds. _Check everything again_
recomputes everything from scratch, and is the answer to not trusting what is stored.

#### What the evidence means

The page keeps these apart deliberately, because they support different conclusions.

| Evidence                        | What it establishes                                                                          | What it does **not**                                                                            |
| ------------------------------- | -------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| **Identical files**             | Byte-for-byte identical, tags and artwork included                                           | Permission to remove one. Two copies in different places can both be wanted                     |
| **Identical audio**             | The same encoded audio under a documented rule for that codec                                | That the album, artwork or context match                                                        |
| **Identical when decoded**      | The same samples, at the same rate and channel count. Finds a FLAC and an ALAC of one master | That either is the better master, or the same release                                           |
| **Probably the same recording** | Aligned acoustic similarity, with coverage and duration agreeing                             | Anything on its own. A score is evidence, not a probability, and nothing acts on it without you |
| **Similar tags**                | Artist, title, filename and duration agree closely                                           | Anything at all about the audio. A different recording of the same song looks exactly like this |

Under **Proven equality**, **Accept suggested keepers** previews all eligible groups in the selected
relation. Confirm once to start a background job. Its progress dialog shows committed decisions and
skipped groups. You can close the dialog, return to it, or resume unfinished work after a failure.

Under **Candidates → Automatic recording matches**, enable audio matches, matching tags with verified
audio, or both. Choose similarity, coverage, duration and leading/trailing silence limits. **Verify
candidate audio** measures the current backlog. **Preview rules** shows how many pairs qualify and how
many would return to review. **Apply rules to this library** records qualifying verdicts and enables
the same rules after future checks for duplicates. Manual verdicts take precedence.

**Needs review** shows unresolved pairs. A full-track check compares short audio windows through both
fades. Extra near-digital silence can qualify within the configured allowance. A changed mix ending
or an incomplete decode leaves the pair for review. The comparison currently checks mono and stereo recordings up to
20 minutes. Choose **Automatically matched** to inspect the evidence or override a verdict.

The **Jobs** page shows running work and a separate history of successes and failures. Each table has
its own filters, sortable columns and pages. Expand a waveform job’s filename for its library path,
file ID and revision ID.

#### Choosing what to keep

Each group suggests a keeper and **shows its reasoning**. The order is: valid playable audio, then the best
supported audio quality, then metadata completeness, then artwork, then where the file lives, then a stable
tie-breaker. Better tags never win for a worse-sounding file.

Where quality genuinely cannot be compared, TrackLedger says so instead of guessing. 256 kbps AAC and 320
kbps MP3 are not comparable numbers; nor is a lossless file against a good MP3, because a FLAC extension is
not evidence of a good source. Those groups are marked _held for you to decide_, with the differing
properties side by side. The one exception is configurable: a lossy copy below 192 kbps loses to a lossless
one.

Every bitrate is shown with **how it was obtained**, because an ALAC file's declared rate is the decoded
rate — about ten times what it stores.

#### Your decisions

Keeper, also keep, or not wanted — recorded against the exact version of the file you looked at. If a file
changes afterwards, the decision is flagged for another look rather than silently applied or silently
dropped. Withdrawn decisions are kept, not erased.

A file is often in several groups at once, because one group can hold copies that are the same byte for byte and
a wider one copies with the same audio. TrackLedger looks at them together:

- **A copy you keep covers every copy proven to have the same audio.** Accepting the wider group is enough; a
  smaller group inside it is then marked as settled. A pair you confirmed by ear does not count as proof.
- **Your newest answer replaces earlier ones** about the same files in those groups. The earlier ones stay in the
  history. A bulk accept never replaces an answer you gave by hand: it skips that group and names the file.
- **It refuses anything that would leave no playable copy,** names the files, and says which to keep. That includes
  withdrawing a Keep another group relies on.

#### Metadata the keeper is missing

Where another copy has a field or an image the keeper lacks, it is offered — with the source, the value and
any competing values. Release-specific fields such as album and track number are treated carefully: a
compilation copy's album is correct for the compilation and wrong for an album copy, so those are shown for
you to choose rather than filled in. Accepting records intent. **Nothing is written to any file.**

### Planning and approving changes

**Proposals** simulates your rules over the library and lists what would change, each with its reason. You
approve or reject them one at a time or in bulk, and can change your mind. **Batch** fixes what you approved
into one list and lets you confirm it. **Naming** previews how files would be named and foldered, and turns the preview into moves you can approve. None of this
changes a file: carrying a batch out arrives in 0.7.

### Looking tracks up

**Metadata** asks [MusicBrainz](https://musicbrainz.org) about your tracks. It is off until you turn it on in
**Settings**, which says exactly what is sent: artist, title and approximate duration, or an identifier already in the
file. Never audio, file names or folders. [`docs/PROVIDERS.md`](docs/PROVIDERS.md) has the terms.

MusicBrainz allows one question a second, so 20,000 different tracks take about six hours. A lookup carries on
after a restart, can be stopped, and does not hold up scans. Answers are kept, so asking again is quick.

Each track ends up in one of these lists, and shows what agreed and what did not:

- **Matched**: exactly one recording agrees on artist, title, version and duration.
- **Ambiguous**: several fit equally well, or something could not be confirmed. Popular songs often land here.
- **Unmatched**: nothing fits, or the file has no artist or title to ask about.
- **Out of date**: the file or an approved change is newer than the result.

You can then accept a match, reject it, type a value or lock a field, and undo any of it. Answers become
proposals at the next simulation. Accepting a match fills blanks, and replaces a value only if you say so.

The **Albums** tab finds the album for accepted tracks that have none: the earliest official album by the
artist, or the earliest single or EP. Unclear cases wait for you to choose. Album, album artist, year, track and
disc number are taken from one release and proposed together. An album already in the file is left alone.

### Identifying tracks by how they sound

For tracks whose tags are too poor to search with, TrackLedger can ask [AcoustID](https://acoustid.org) which
recording a file sounds like. It is used when MusicBrainz cannot settle a track, or when you choose **Identify
by sound** on one, and only while MusicBrainz is on too. Sound alone never makes a match: you decide.

TrackLedger ships no key, so you need your own. The free service is for **non-commercial use** only. You need
two **different** keys, both from acoustid.org once you have signed in:

1. [Register an application](https://acoustid.org/new-application) to get the **application key**.
2. Copy your **user key** from [your API key](https://acoustid.org/api-key).
3. In the Portainer stack environment, set `TRACKLEDGER_ACOUSTID_APP_KEY` to the application key and
   `TRACKLEDGER_ACOUSTID_USER_KEY` to the user key.
4. Redeploy the stack.
5. Turn AcoustID on in **Settings**.

Check for duplicates first: the fingerprints that stores are what is sent, so a track not yet checked
cannot be identified by sound. Each request carries a fingerprint of the sound, the track's length and your two
keys, never audio, tags, file names or folders. Lookups are tied to your AcoustID account.
[`docs/PROVIDERS.md`](docs/PROVIDERS.md#acoustid) has the details.

If AcoustID refuses a key, **Settings** and the **Metadata** page show a red notice saying what it refused and when, and the
affected tracks say they were not identified by sound. Check the setting, redeploy, then look the tracks up
again. MusicBrainz lookups still work, and so does everything else: nothing depends on AcoustID.

### Front covers

TrackLedger can ask the [Cover Art Archive](https://coverartarchive.org/) for the front cover of a release you have
chosen. Turn it on in **Settings**; it needs no key. It is asked only for that exact release, never
another edition, and only the release's MusicBrainz ID is sent. A track with no chosen release gets no cover, so
choose its album first.

The **Covers** tab shows what was found. **Add these covers** takes only tracks that have no picture at all. To
replace, keep or remove a cover a file already has, open the track. Each choice becomes a proposal for you to
approve.

Covers remain the copyright of their owners. They are stored on your NAS only.
[`docs/PROVIDERS.md`](docs/PROVIDERS.md#cover-art-archive) has the details.

### Problems in the tags you have

A simulation also checks your tags, without asking anyone. The **Problems** tab on **Metadata** lists stand-in
values such as "Track 01", damaged text, impossible numbers, values that disagree with the file name or a copy,
and names spelled several ways. An unusual value alone is not a problem.

It proposes featured artists as `(feat. Name)` in the title, then the version in parentheses. Anything unclear is
listed instead. You can turn this off in **Settings**, under Credit tidying. These proposals count towards
`TRACKLEDGER_SIMULATION_MAX_PROPOSALS`.

### One name for each artist

The **Artists** tab lists artists written more than one way in tracks with an accepted match. Choose the name to
use and which other spellings to change; a simulation then proposes it, also for tracks you add later. Artists
are told apart by their MusicBrainz identity, so two with the same name stay apart. A track without a match is
included only if you tick its spelling.

### Tempo and key

TrackLedger can work out the BPM and musical key of tracks that have none, by measuring the sound on your NAS.
Nothing is sent anywhere. Start it from the **Audio** tab on **Metadata**.

- **A large library can take days.** You can stop and carry on later. Scans and other work always go first.
- **It only fills blanks.** A value in your tags, one you typed, or one from a copy always comes first.
- **"Clear" or "To check".** Clear values can be approved many at once. Values to check are approved one at a
  time, because the tempo could be half or double, or the key a related one. The track shows the alternatives.
- **Run "Compare with my tags" first.** It measures up to 500 tracks you have already tagged and shows how often it
  agrees. It changes and proposes nothing.

Keys are written as `Am` or `F#`. Camelot or Open Key is only shown beside them.

### Signs of poor audio

The **Audio** tab can also look for signs that a file does not sound as good as it should. It starts only when you
ask, and shows three things with the measurement behind each:

- **Bandwidth:** the highest sound found in the file.
- **Clipping:** peaks that look cut off.
- **Where the high sound stops,** for lossless files only.

These are signs to check, not facts. An early stop can mean that a FLAC was made from an MP3, but some genuine
recordings and mixes look the same, so TrackLedger does not claim it. They never change which copy TrackLedger suggests, and there is no quality score.

### Many tracks at once

The **Matches** tab groups tracks by what they need from you. **Accept these matches** shows the exact number and a
sample before anything is recorded; unclear matches are never included. To cover tracks you add later, save a
**rule**, for the library or one folder. A rule never approves anything: the changes still wait for you, and
your own answer always wins.

If nothing fits, search MusicBrainz from the track, by artist and title or by a recording's link or ID.

A value is proposed only if the file's format has a standard place for it. An M4A file, for example, cannot hold
track "A1".

## Local development

### Prerequisites

| Tool    | Version         | Notes                                                                             |
| ------- | --------------- | --------------------------------------------------------------------------------- |
| Docker  | with Compose v2 | Docker Desktop, OrbStack or Colima all work                                       |
| Python  | 3.13            | Pinned in `.python-version`; [`uv`](https://docs.astral.sh/uv/) will provision it |
| Node.js | 24 LTS          | Pinned in `.nvmrc`; `nvm use` or `fnm use`                                        |
| uv      | latest          | `curl -LsSf https://astral.sh/uv/install.sh \| sh`                                |

> Node 25 and newer odd-numbered releases are outside the supported range of the test runner. Use Node 24.

### Running the stack

```bash
make stack
```

Builds both images and starts the full production topology locally at <http://localhost:8080>, with a
synthetic read-only music fixture. **Your real library is never used in development.**

| Command           | What it does                                     |
| ----------------- | ------------------------------------------------ |
| `make stack`      | Build and start the development stack            |
| `make smoke`      | Run the smoke test against it                    |
| `make stack-logs` | Follow the logs                                  |
| `make stack-down` | Stop it, keeping data                            |
| `make dev-db`     | Start only PostgreSQL, for running tests against |

To work on the frontend with hot reload, run the stack for its backend and Vite separately:

```bash
cd frontend && npm run dev
```

## Testing and verification

A single documented command runs every check that CI runs — lint, type checking, tests, migration validation,
production builds and Compose validation:

```bash
make verify
```

That runs backend lint, format check, type check and tests, frontend lint, type check and build, and
validates both Compose files — the same checks CI runs. Integration tests need PostgreSQL, so run
`make dev-db` first.

The container stack is verified separately, because it needs the images built:

```bash
make stack && make smoke
```

`scripts/smoke-test.sh` is the same script the release pipeline runs against the production images before
publishing them. It checks reachability through the web proxy, readiness and schema revision, every status
indicator, that the music mount reports `read_only` from the kernel's own flags, worker heartbeats, a real
synthetic job through to completion, that the fixture bytes are unchanged, and that no credentials appear in
responses.

**No test in this project ever reads or writes a real music library.**

## Building and publishing a release

1. Update the version in **three** places, which CI asserts agree: [`VERSION`](VERSION),
   `backend/trackledger/__about__.py` and `frontend/package.json`.
2. Merge to `main` and confirm CI is green.
3. Tag and push:

```bash
git tag v0.6.3 && git push origin v0.6.3
```

The release workflow then runs, in this order:

1. Validates the tag is a stable `vX.Y.Z` matching `VERSION`, and refuses to re-release an existing version.
2. Runs the full CI suite.
3. Builds both images for `linux/amd64` — loaded locally, **not pushed**.
4. Starts the real production topology against **those exact images**, on a non-default port.
5. Runs the smoke test; verifies persistence across container replacement; probes `api`, `analysis` and `media`
   directly to confirm neither can write to the music mount.
6. Confirms the image IDs have not changed since the smoke gate, then pushes with `X.Y.Z`, `X.Y`, `X` and
   `sha-<short>` tags.
7. Verifies both images are retrievable, generates SBOMs, and creates the GitHub release.

A successful `docker build` is not treated as evidence that the application deploys, and **images are never
rebuilt between passing the gate and being published**. A failing gate prevents publication.

## Upgrading and rolling back

Upgrades are always explicit. There is no automatic update mechanism and no Watchtower integration, by
design: a version-pinned stack managing irreplaceable data should not change underneath you.

### Upgrading from 0.1.x to 0.2.0

**0.2.0 needs four new environment variables.** The stack will refuse to start without them, with a message
naming the one that is missing.

```
DB_API_PASSWORD=<generate one>
DB_WORKER_PASSWORD=<generate one>
TRACKLEDGER_OWNER_USERNAME=owner
TRACKLEDGER_OWNER_PASSWORD=<generate one>
```

The first two create the least-privilege database roles that replace 0.1's single shared role. The
migration task creates them in place on first run; **your existing data is untouched**. The second two are
your login — 0.2 adds authentication, and there is no default password.

If TrackLedger is reached over plain HTTP on your LAN rather than through a TLS-terminating proxy, also set
`TRACKLEDGER_ALLOW_INSECURE_COOKIES=true`. Without it the session cookie is marked `Secure`, browsers
silently discard it over HTTP, and login appears to succeed while nothing is ever logged in.

After upgrading, open the web interface, sign in, and start a scan from the Overview. **Nothing scans
automatically** — that is deliberate.

> **0.2.5 adds FLAC and M4A.** Your FLAC and M4A files were previously inventoried as unsupported and
> never read. They are now first-class: native metadata, embedded artwork, and measured codec and audio
> properties. AAC and ALAC are distinguished from each other although both are `.m4a`, because one is lossy
> and the other is not.
>
> **After upgrading, run "Scan for changes".** The Overview shows an **Awaiting analysis** figure — your
> FLAC and M4A files, inventoried before this release could read them. Their size and timestamp have not
> changed, so one incremental scan reads them and the figure reaches zero. Your existing MP3s are **not**
> re-read: nothing about how MP3 is read has changed, so a full rehash of the library would cost hours and
> learn nothing. A full verification scan is not required.
>
> **Two numbers on the Overview change, and one is renamed.** "Below 192 kbps" is now **"MP3 below
> 192 kbps"** and counts MP3 only. That threshold is an MP3 threshold: it is meaningless for FLAC, and for
> ALAC it would be actively wrong, because the bitrate an ALAC file declares is its _decoded_ rate —
> roughly ten times what it actually stores. The bitrate chart is MP3's, labelled as such, with a separate
> one per other codec. There is deliberately no single quality score across formats.
>
> **"Unsupported files" is now "Not analysed", and it breaks down.** Previously a WAV master and a cover
> image were both just "unsupported". Now there are four figures underneath — awaiting analysis,
> unsupported audio, ancillary files and other files — and they add up to the total. **No embedded
> artwork** is also a measured count now, across all three formats.
>
> Migration `0003` runs on upgrade. It is additive: your file identities, scan history, existing
> observations, credentials and configuration are untouched, and no file is re-read to populate the new
> columns. Verified on a real upgrade from v0.2.4. No new variables.
>
> **0.2.4 closes the 0.2 milestone.** It fixes the counts: issue tiles such as "Missing artist" were
> counting every file the scan inventoried, including artwork, playlists and project files that cannot
> have an artist — on a real library that inflated "missing album" from 7,522 to 14,198. Issue counts are
> now audio only, and the files that are not audio have a tile and a filter of their own. It also adds the
> three things 0.2 specified and never shipped: **stopping a running scan** (the queue always supported it;
> nothing exposed it, so the only way to stop a scan was to restart the container), **artist and album
> browsing** with counts and drill-down, and **format and bitrate distribution**. Settings now shows the
> mount's device identity and free space, the Jobs page shows elapsed time and collapses long error
> output to one line, a failed job can be retried, and a worker no longer reports itself dead during a
> long scan. No new variables; no re-scan required.
>
> **Upgrade to 0.2.3 if you are on any earlier 0.2.x.** 0.2.3 is the first release to survive a real
> library. A `PRIV` frame carrying a UTF-16 payload — what Windows Media Player and Amazon write — gives
> mutagen a frame key containing NUL, which PostgreSQL refuses, and that failure stopped a 20,000-file scan
> at 50 catalogued files. Tag text is now cleaned and fitted to its column, and every file is written inside
> its own savepoint so one awkward file costs only itself. Job and scan failures are also shown in the
> interface now, instead of only in the container logs. No new variables; re-run the scan after upgrading.
>
> **Upgrade to 0.2.2 if you are on 0.2.0 or 0.2.1.** Those two releases never created the library row, so
> they come up with nothing to scan and no way to fix it from the interface. 0.2.2 creates it during
> migration; no new variables are required, and the three new ones all have working defaults.

### Upgrading generally

1. Read the release notes for anything about migrations or breaking changes.
2. **Back up the database** (see below). Migrations are forward-only.
3. In Portainer, edit the stack:
   - Change the **Repository reference** to the new tag, e.g. `refs/tags/v0.6.3`.
   - Change `TRACKLEDGER_VERSION` to match, e.g. `0.6.3`.
   - Both must change together. The status page warns if the images end up mismatched.
4. Tick **Re-pull image** and redeploy.
5. Verify the status page is green and the version shown is the one you deployed.

Persistent data survives this: the stack writes to absolute host paths, not to Portainer's Git checkout.
Never remove the persistent volumes during a routine upgrade.

### Rolling back

Only safe when the schema is compatible — that is, when no migration ran between the two versions.

- **Same schema:** point the reference and `TRACKLEDGER_VERSION` back at the previous tag and redeploy.
- **Schema changed:** restore the database backup taken before the upgrade, _then_ deploy the older version.

Do **not** downgrade a database to roll back an application version. The migration task detects this and
refuses to run, exiting with code 4 and a message saying so, rather than leaving the application querying a
schema it does not understand.

## Backup and restore

Back up two things: the database and the assets directory.

### Database

Use PostgreSQL's own tooling. **Do not copy the data directory while the container is running** — a live
file copy of a running database is not a consistent backup.

```bash
docker exec trackledger-db-1 pg_dump -U trackledger -Fc trackledger > trackledger-$(date +%F).dump
```

Restore into a running stack:

```bash
docker exec -i trackledger-db-1 pg_restore -U trackledger -d trackledger --clean --if-exists < trackledger-2026-12-01.dump
```

### Assets

A plain copy is fine; this directory holds generated application data.

```bash
tar czf trackledger-assets-$(date +%F).tar.gz -C /volume1/docker/trackledger assets
```

### What a good backup proves

After restoring, the status page's **Persistent data** indicator should show the _same_ installation ID as
before. If it shows a new one, you are looking at a fresh database, not your restored one.

> A DSM snapshot of the volume is useful additional protection, but it is not a substitute for a tested
> database backup. Test your restore at least once, before you need it.

## Troubleshooting

Start at the status page: it names the failing component rather than making you guess.

### "Application storage: workers cannot write"

Everything else green, this one red. **By far the most common deployment problem.**

The assets directory is not writable by the UID the containers run as. Fix the ownership:

```bash
chown -R "${PUID}:${PGID}" /volume1/docker/trackledger/assets
```

using the same values you set for `PUID` and `PGID`. If you did not set them, the containers run as
`10001:10001`. See [ADR-0008](docs/adr/0008-configurable-container-uid-gid.md).

### "Music library mount: not mounted" or "not readable"

`MUSIC_PATH` does not exist on the host, or is mistyped. The stack deliberately refuses to create missing
bind-mount paths, so a typo fails the deployment instead of silently giving you an empty library.

### "Music library mount: mounted READ-WRITE"

The volume lost its `:ro` flag. This release has no execution capability, so a writable mount is risk with no
benefit. Restore the stack from the unmodified `docker-compose.yml` and redeploy.

### "Music library mount: access mode could not be determined"

The kernel's mount flags were unreadable. Reported as unknown rather than as a pass — the check never
assumes. Expected on non-Linux hosts; on a NAS, report it as a bug.

### The stack will not start at all

Check the `migrate` container's logs first. It runs before everything else and its exit code says what
happened:

| Exit code | Meaning                                        | What to do                                                                      |
| --------- | ---------------------------------------------- | ------------------------------------------------------------------------------- |
| `2`       | Configuration invalid                          | The message names the variable. Check `DB_PASSWORD` is set                      |
| `3`       | Database unreachable                           | Check the `db` container is healthy                                             |
| `4`       | Database newer than this image                 | Deploy the matching version, or restore the matching backup. **Do not migrate** |
| `5`       | Migrations did not reach the expected revision | Capture the logs and open an issue                                              |

### "Background workers: no live worker"

The workers start but cannot reach the database, or they are waiting for migrations. Check their logs:
they log `worker_waiting_for_migrations` while waiting, rather than crash-looping.

### The page loads but says it cannot reach the API

The web container is serving, so the problem is behind it. Check the `api` container is healthy and that the
`migrate` container exited `0` — the API will not start until it has.

### Checking configuration without deploying

```bash
docker exec trackledger-api-1 trackledger config-check
```

Prints the effective configuration with credentials redacted.

## Roadmap

Releases are independently deployable.

| Release   | Scope                                                                                                                                                         | Status                                                    |
| --------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| 0.1       | Foundation: production stack, CI/CD, deployment proof                                                                                                         | ✅ Released — deployed and verified on a Synology DS1621+ |
| 0.2       | Catalogue: auth, read-only scanning, tags, artwork, issue-driven overview, search                                                                             | ✅ Released                                               |
| **0.2.5** | **Native FLAC and M4A support: native metadata and artwork, container and codec detection, format-aware statistics**                                          | ✅ **Released**                                           |
| 0.3       | **Duplicate discovery and review:** five kinds of evidence in one review, explainable keepers, durable decisions, metadata inheritance suggestions. No writes | ✅ Released                                               |
| 0.3.5     | Audition physical copies, queue upcoming tracks and seek through cached waveforms                                                                             | ✅ Released                                               |
| 0.3.6     | Duplicate analysis lease renewal, FFmpeg probe recovery and accurate coverage counts                                                                          | ✅ Released                                               |
| 0.3.7     | Current-file candidates, side-by-side waveforms and clearer keeper review                                                                                     | ✅ Released                                               |
| 0.3.8     | Release verification reuse, job history, recording rules and resumable keeper acceptance                                                                      | ✅ Released                                               |
| 0.3.9     | Waveforms for a whole page of candidates, and tidier Jobs and Catalogue tables                                                                                | ✅ Released                                               |
| 0.3.10    | Catalogue search by every word, column sorting and a choice of columns                                                                                        | ✅ Released                                               |
| 0.3.11    | Verification and one fix for simultaneous scans; otherwise no user-facing change                                                                              | ✅ Released                                               |
| 0.4       | Planning: policy simulation, action queue, projection, approvals                                                                                              | ✅ Released                                               |
| 0.5       | Metadata: provider adapters, candidates, per-field decisions                                                                                                  | ✅ Released                                               |
| 0.6       | Enrichment: artwork, BPM and key analysis, quality hints                                                                                                      | Done                                                      |
| 0.7       | Execution: backup, quarantine, tag writes, moves, recovery, rollback                                                                                          | Not started                                               |
| 0.8       | Maintenance: scheduled ingestion, exports, optional AI                                                                                                        | Not started                                               |

Every release up to 0.7 requires no write access to your library. Writes are enabled only in 0.7, only
after backup and recovery have been tested, and only with an explicit opt-in. **Transcoding and format
conversion are not on the roadmap at all**: converting a FLAC to MP3 would discard information, which
contradicts the one thing this project is for.

### Format support

| Format                                         | Today                                                                      | Planned                                                      |
| ---------------------------------------------- | -------------------------------------------------------------------------- | ------------------------------------------------------------ |
| MP3                                            | Read: ID3v1/v2 frames, embedded artwork, measured audio properties         | Reconciliation, then guarded native writes                   |
| FLAC (`.flac`)                                 | Read: Vorbis comments, `PICTURE` blocks, lossless properties and bit depth | Reconciliation, then guarded native writes                   |
| M4A (`.m4a`)                                   | Read: MP4/iTunes atoms, `covr` artwork, AAC and ALAC distinguished         | Reconciliation, then guarded native writes                   |
| WAV, WMA, and other audio                      | Inventoried and counted as unsupported audio; not parsed                   | Read-only support considered separately; no committed writer |
| Artwork, playlists, notes and other companions | Inventoried as ancillary, excluded from audio metrics                      | Unchanged                                                    |

Support is narrow on purpose. Each format needs its own verified reader, its own metadata mapping and —
before anything is ever written — its own writer and an independent readback check. A file is never
converted from one format to another.

What shipped and when: [`CHANGELOG.md`](CHANGELOG.md). Current work and known issues:
[`docs/work/`](docs/work/). Decisions: [`docs/adr/`](docs/adr/). Releases 0.1 to 0.3.1 predate this model and
are recorded in [`docs/archive/PROGRESS.md`](docs/archive/PROGRESS.md).

## Contributing

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for development setup, branch and commit conventions, and the
definition of done. Security issues: [`SECURITY.md`](SECURITY.md).

## Licence

[Apache-2.0](LICENSE). See [`NOTICE`](NOTICE).

From release 0.3 the **backend image contains programs TrackLedger runs as separate processes**:
FFmpeg (Debian's build, effectively GPL-3.0-or-later) for decoding audio, Chromaprint (Expat/MIT) for acoustic
fingerprinting and, from release 0.6.1, keyfinder-cli 1.2.0 with libKeyFinder 2.2.6 (GPL-3.0-or-later) for musical
key. TrackLedger does not link against any of them — it passes arguments and data and reads their output — so its own code remains Apache-2.0 and the image is an aggregate of independent
programs. `NOTICE` records the exact versions, their terms and where their source is obtained, and each
release carries an SBOM listing every installed package. keyfinder-cli and libKeyFinder are compiled by us from
unmodified source; that source and their licences are in the image under `/usr/share/doc/`.

All are **optional at runtime**: remove them from `backend/Dockerfile` and TrackLedger still runs, with
decoded-audio comparison and acoustic fingerprinting reported as unavailable, and key not measured. See
[ADR-0016](docs/adr/0016-ffmpeg-and-chromaprint-as-separate-programs.md) and
[ADR-0101](docs/adr/0101-key-comes-from-libkeyfinder-built-by-us-and-run-as-a-separate-program.md).

Metadata, artwork and other content retrieved from third-party providers is **not** covered by this licence
and remains subject to each provider's own terms.

TrackLedger is a working name. It has not been checked for trademark conflicts.
