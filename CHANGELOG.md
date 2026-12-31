# Changelog

Notable changes to TrackLedger, newest first.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions
follow [Semantic Versioning](https://semver.org/). The root [`VERSION`](VERSION) file is the
source of truth for the current number; see
[CONTRIBUTING.md](CONTRIBUTING.md#versioning-and-releases).

This file starts at the adoption of the work-management model. Releases 0.1.0 through 0.3.1
shipped before it and are recorded in the
[GitHub releases](https://github.com/martynjsimpson/trackLedger/releases), the `v*` tags, and
[`docs/archive/PROGRESS.md`](docs/archive/PROGRESS.md). They are deliberately not reconstructed here — an
invented history reads exactly like a real one.

## Unreleased

## 0.6.3 — A clean-up you can follow from start to finish

The Overview now shows the whole clean-up as steps in order, says what is left in each, and has one button to continue.
Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.6.2 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- You can remove `TRACKLEDGER_ANALYSIS_CONCURRENCY` from your stack if you set it. It never did anything, and is now
  ignored.

### Added

- **Clean-up steps on the Overview,** from the first scan to a confirmed batch. **Continue** takes you to the next one.
  They are a guide: you can still open any page and do things in any order.
- **Skip** for MusicBrainz, AcoustID, Covers, and Tempo and key. TrackLedger remembers it, and you can bring a step
  back at any time.
- Each page says what it is for, what it is waiting for and what comes next.

### Changed

- **The menu follows the clean-up order,** in four groups: Library, Clean up, Approve and System.
- **MusicBrainz, AcoustID, the Cover Art Archive and Credit tidying are switched on and off in Settings,** beside the
  text about what each service is sent.
- "Analyse" on the Duplicates page is now **Check for duplicates**, and "Full reanalysis" is **Check everything again**.
- Your newest choice by hand about a copy replaces your earlier ones in overlapping identical-audio groups. Accepting
  many groups at once never replaces a choice you made by hand.

### Fixed

- **Some duplicate groups could not be accepted.** TrackLedger looked at each overlapping group alone and refused
  removals that a wider group made safe. A refusal now names the files and says which copy to keep.
- A copy you kept in a smaller group is no longer held back after you mark it Not wanted in the wider one.

### Good to know

- The Overview takes a little longer to load, because it works out every step. With 50,000 made-up files on a Mac it
  took about 2.6 seconds, against 1.9 before. This was not measured on a NAS.
- The Duplicates page does not show new results when a check finishes. Reopen or reload it.

## 0.6.2 — Signs of poor audio

TrackLedger can now look for signs that a file does not sound as good as it should. They are signs to check, not
facts, and nothing here changes a file. This completes the 0.6 phase.

### Check before upgrading

- **Back up the database first.** 0.6.1 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.

### Added

- **Signs of poor audio** on the Audio tab. It starts only when you ask, and can run together with tempo and key.
- **Clipping:** files with peaks that look cut off.
- **Where the high sound stops,** for lossless files.
- **Bandwidth:** the highest sound found in each file.
- **Signs to check** on the Overview, a catalogue filter for each result, and the same signs beside the copies in
  duplicate review.

### Fixed

- File details no longer scroll sideways on a phone.

### Good to know

- **TrackLedger does not say that a file was made from an MP3.** An early stop is typical of one, but some genuine
  recordings and mixes look the same. In tests, every rule we tried accused some of them.
- Clipping signs can be wrong or missed. This was tested only on generated sound.
- They never change which copy is suggested, and there is no quality score.
- Checking 50,000 files may take 1 to 2 days on a NAS. That is an estimate.

## 0.6.1 — Tempo and key, measured on your NAS

TrackLedger can now work out the BPM and musical key of tracks that have none, and offer them for you to approve.
Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.6.0 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.

### Added

- **An Audio tab** on the Metadata page that measures tempo and key. It starts only when you ask, can be stopped and
  carried on, and lets scans and other work go first. Nothing is sent anywhere.
- **How sure it is.** Each value is "Clear" or "To check". Clear values can be approved many at once. Values to check
  are approved one at a time.
- **Half and double tempo, and the related key,** beside each value on the track, to choose with one press.
- **Compare with my tags.** Measures up to 500 tracks you have already tagged and shows how often it agrees.
- **Camelot or Open Key** beside each key, if you want it. Tags always hold the standard key.
- **Missing BPM or key** on the Overview is now a real count that opens the list.

### Changed

- A simulation can hold 250,000 proposals instead of 100,000, unless you have set your own limit.
- The backend image now contains keyfinder-cli and libKeyFinder, with their source and licences. See `NOTICE`.

### Good to know

- **Compare with your own tags before approving many values.** This was tested only on generated sound.
- Measuring 50,000 tracks may take 4 to 7 days on a NAS. That is an estimate.
- Tracks under 30 seconds or over 20 minutes are not measured.
- An M4A file can hold only a whole number, so a tempo such as 87.5 is not offered for it.
- Approving a tempo or key means any planned move for that file has to be planned again.

## 0.6.0 — Front covers for your chosen releases

TrackLedger can now find the front cover of a release you have chosen, and lets you use it, keep what a file has, or
remove it. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.8 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.

### Added

- **Covers from the Cover Art Archive**, off until you turn it on from the Metadata page. No key is needed. Only the
  MusicBrainz ID of a release you have chosen is sent. Covers remain the copyright of their owners.
- **A Covers tab** showing which tracks have a cover ready, which have none, and what went wrong.
- **Add covers to many tracks at once**, from an exact count. Only tracks with no picture at all are included.
- **Use, keep or remove a cover** from the track itself. Each choice becomes a proposal for you to approve.

### Security

- A picture embedded in a music file is shown only if it is a real picture type. Anything else downloads and is not
  opened by the browser.

### Good to know

- **Try one album first.** This was tested against a stand-in, not the live archive.
- A track with no chosen release gets no cover. Choose its album first.
- If you change or withdraw the chosen release, its cover stops counting until you look again.

## 0.5.8 — Plan where files should go

Turn a naming preview into moves you can review, approve and put in a batch. No file is moved: that comes in 0.7.

### Check before upgrading

- **Back up the database first.** 0.5.7 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.

### Added

- **"Plan moves" on the Naming page.** Check what can move, then plan an exact number, for the whole library or only
  the tracks your search matches. Planning approves nothing.
- **Clashes are named before you plan.** Files that cannot move stay where they are, and only if you agree. That
  includes tracks that would swap names.
- **Moves on the Proposals page**, listed and counted apart from other proposals, and approved with the same bulk
  preview.
- **Moves in a batch** come after tag changes and removals, each after whatever has to clear its place first.

### Good to know

- A move stops counting if its file, its approved tag changes, your saved template or its new place changes, and says
  why. Plan it again: if the result is the same, your approval counts again.
- A file that may be removed is not moved. Settle the removal first.
- When only the spelling of a folder changes, such as its capitals, its moves wait until all of them are approved.
- Artwork and lyrics files beside a track stay where they are, and emptied folders are left in place. 0.7 decides
  what happens to them.

## 0.5.7 — A no covers every copy

When you decline a tag or artwork that another copy offers, TrackLedger now remembers it for the track, not only for
those two files. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.6 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **A few approvals may end at the next simulation**: those that would write a value you had already declined from
  another copy of the same track. If you do want the value, take the decline back on the Duplicates page.

### Changed

- **Declining a value covers every copy of the track.** It is not suggested or proposed again if a copy is
  retagged or moved, or if another copy becomes the keeper. A different value is still suggested.
- **Values you declined before upgrading are included.**
- A MusicBrainz match you accept, or a value you type, still works even if you declined the same value from a copy.

### Added

- **"What you declined"** on a set of duplicates lists those values. **Take back** lets one be suggested again.

### Fixed

- If accepting or declining a suggestion fails, the page now says why.
- The Overview no longer says that missing tags cannot be looked up, and the README is up to date. Its example
  settings now include three passwords that a new installation needs to start.
- The development database and the test database can run at the same time.

## 0.5.6 — Identify tracks by how they sound

When a track's tags are too poor to search with, TrackLedger can ask AcoustID which recording it sounds like. This
completes 0.5. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.5 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **It stays off until you add two free keys.** Without them nothing else changes. The README says how to get them:
  [Identifying tracks by how they sound](README.md#identifying-tracks-by-how-they-sound).

### Added

- **Identify tracks by how they sound**, with its own switch on the Metadata page. It is used only when the file's
  own IDs and tags did not settle the track.
- **"Identify by sound"** on a track asks for that one track.
- **"Its sound matches too"** marks a match that the sound also supports.

### Good to know

- A track must have been analysed first. The fingerprint that analysis made is what is sent, with the track's
  length. Your audio, tags and file names are not.
- Sound alone never settles a match. Without tags that agree, it waits for you and is never accepted in bulk or by a
  rule.
- If AcoustID refuses a key, the page says which one. It never reports that as "no match".

### Changed

- A keeper batch or recording check that is running while you upgrade is still followed afterwards.

## 0.5.5 — Settle metadata in bulk

Accept many matches at once, make a rule for tracks you add later, and search MusicBrainz yourself. Nothing here
changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.4 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **A few approvals may end at the next simulation**, where the kept file's format has no place for a value. An M4A
  file cannot hold track "05", "A1" or a tempo of 127.98. "05" is proposed again as "5" for you to approve.
- **Redeploy the whole stack**, not only the image: the database container now gets more shared memory.

### Added

- **Review on the Metadata page.** Tracks are grouped by what they need from you, and can be filtered by strength,
  source, problem, folder and recording.
- **Accept many matches at once.** You see the exact number and a sample first, and can leave tracks out. Unclear
  matches are never included.
- **Rules, if you ask for one.** A named rule accepts certain matches or clear albums, or keeps a field as it is,
  for the library or one folder. It also covers tracks added later. You can edit or stop it at any time.
- **Search MusicBrainz yourself** for a track, by artist and title or by a recording's link or ID.
- **"Will be written as"** on a proposal shows the tag each value will use.

### Good to know

- A rule never approves anything. The changes that follow still wait for your approval.
- Your own answer always wins over a rule.
- TrackLedger no longer proposes a value that the file's format has no standard place for. It says so instead.
- A copy is no longer set aside when it alone holds a value that the kept file cannot take.

## 0.5.4 — One name for each artist

Choose how an artist's name is written, once, and TrackLedger proposes it for every track. Artists are told apart
by who they are on MusicBrainz, not by how they are spelled. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.3 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **Simulate once after upgrading.** The new list is filled in by a simulation.

### Added

- **An Artists tab on Metadata.** It lists artists written more than one way, with every spelling and its tracks.
- **Choose the name to use**, and which other spellings to change or keep. You see how many tracks get a proposal
  and how many approvals are replaced before you confirm. You can undo it.
- **It covers tracks you add later**, always as a proposal. A spelling not seen before waits for you.
- Tracks without an accepted match are included only if you tick them.
- "Also spelled another way" on the Problems tab links to the artist, or says that they are different people.

### Good to know

- **Two artists with the same name stay apart.** Similar spelling alone never joins anyone.
- Artists are recognised from matches you accepted, so accept some first.
- A chosen name also applies to the album artist, unless a release you chose already sets it.

### Fixed

- Pages load faster: each page's code is fetched when you first open it.
- A page that fails says so and offers a reload. Before, the whole screen went blank.

## 0.5.3 — Find what is wrong with your tags

A simulation now also checks the tags you already have, and proposes one tidy form for featured artists and
versions. It asks nobody, so it works with MusicBrainz off. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.2 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **Expect many new proposals** if your library has featured artists or versions written in different ways. They
  wait for your approval. To have none, turn **Credit tidying** off on the Problems tab before you simulate.
- Simulations read every track now, so they take about twice as long.

### Added

- **A Problems tab on Metadata.** It counts and lists stand-in values such as "Track 01", damaged text,
  impossible numbers, values that disagree with the file name or a copy, and names spelled several ways. Each
  gives its reason, and the counts show what your approved changes would leave.
- **Tidy credits.** "David Guetta Ft. Sia" with "Titanium - Radio Edit" becomes "David Guetta" with "Titanium
  (feat. Sia) (Radio Edit)". Both changes are one proposal. Filter by **Tidied credit** to approve them together.
- **Featured artist unclear**: a credit that cannot be read safely is listed for you, never proposed.

### Good to know

- Joint credits are left alone: "Simon & Garfunkel" and "Earth, Wind & Fire" stay as they are. Someone is moved
  to the title only if the tag says "feat." or a match you accepted does.
- An unusual name is not called wrong, and different spellings are listed but never merged.
- What you typed or locked is never tidied.

## 0.5.2 — Find the missing albums

For a track whose match you accepted and which has no album, TrackLedger now finds the earliest real release:
the first official album by the artist, or failing that the first single or EP. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** 0.5.1 will not start on it afterwards. Your answers, approvals, proposals and
  batch are kept.
- **Check your excluded folders.** Exclusions now ignore capitals and accent form, so `incoming` also excludes
  `Incoming`. Files newly excluded are marked missing at the next complete scan.
- **Run a full scan after upgrading.** It records which music folder was scanned.

### Added

- **An Albums tab on Metadata.** It lists the tracks with no album, says how many need a new question to
  MusicBrainz, and sorts the results into clear and to review, each with its reason.
- **One choice, five values.** Album, album artist, year, track and disc number come from the same release and
  become one proposal, approved whole. A value already in the file is replaced only if you choose to.
- **Accept every clear album at once**, from an exact list you can look through first.
- **Pick another release** or **leave the album blank**, with Undo.

### Good to know

- **An album already in the file is never questioned**, compilations included. Only a blank or "Unknown Album"
  is looked for.
- If the dates do not settle which release came first, or not every release could be read, the track goes to
  review. It is never guessed.
- MusicBrainz is often too busy to answer. Tracks that need no new question are done first, and the rest wait.

### Fixed

- **A batch cannot be confirmed against a different music folder** from the one that was scanned.
- The Batch page always says when the library was last scanned.
- A scan that was interrupted now counts as a change, so an older analysis is shown as behind.
- On a phone, the menu closes when you choose a page.

## 0.5.1 — Choose what is right, and propose it

You can now answer what MusicBrainz found: accept a match, reject it, or type the value yourself. Your answers
become proposals at the next simulation, to approve like any other. Nothing here changes a file.

### Check before upgrading

- **Back up the database first.** It gains three tables, and 0.5.0 will not start on it afterwards. Your
  approvals, proposals, batch and lookup results are kept.
- Results looked up with 0.5.0 show as out of date, because matching now tells apart letters such as カ and ガ.
  Looking them up again mostly uses the saved answers.

### Added

- **Accept, Not this one and None of these** on each track, all with Undo. Accepting fills a blank artist or
  title. It replaces a value only if you choose to.
- **Type a value** for any of eleven fields, or **lock** a field so no change is ever proposed to it. What you
  type beats a match and a copy.
- **Accept many matches at once**, from an exact list you can look through first. Ambiguous tracks are never
  included. You can also take MusicBrainz's spelling where only capitals, accents or punctuation differ.
- **Needs another look**: if a file changes after you answered, your answer is not used until you confirm it.
- Proposals say when they come from a match you accepted or a value you typed.

### Good to know

- **Accepting a match often proposes nothing.** A track found by searching already has an artist and title. It
  records which recording the track is, which the coming album and artist releases build on.
- Album, year and track number are not filled in from a match yet.
- An answer pauses approved tag changes for that file until you simulate again.

### Fixed

- The counts on Overview and Metadata can be opened from the keyboard.
- A simulation now counts accepted transfers it could not use because the files are no longer copies.

## 0.5.0 — Find out what your tracks are

TrackLedger can now ask MusicBrainz about your tracks and show you what it found, with the reasons for and
against each match. **These are findings only.** Choosing a match and turning it into a change comes next.

### Check before upgrading

- **Back up the database first.** It gains six tables, and 0.4.5 will not start on it afterwards. Your
  approvals, proposals and batch are kept.
- **Nothing is sent anywhere until you turn it on**, on the new Metadata page. The page says what is sent:
  artist, title and approximate duration, or an identifier already in the file. Never audio, file names or
  folders.
- The metadata service now needs to reach musicbrainz.org if you want lookups. Everything else works without.

### Added

- **A Metadata page.** Start a lookup for one track, a catalogue filter or everything not looked up yet. It
  says how many tracks and roughly how long first, and you can stop it.
- **Matched, ambiguous, unmatched, out of date or not looked up**, each with its own list. A track is matched
  only when exactly one recording agrees on artist, title, version and duration.
- **Every candidate beside your file**, showing what agrees, what differs, its releases and a link to
  MusicBrainz. MusicBrainz's own search score is never used or shown.
- The file panel in the Catalogue shows the same result.
- Two optional settings for how long answers are reused, in `.env.example`.

### Good to know

- MusicBrainz allows one question a second, so 20,000 different tracks take about six hours. A lookup carries
  on after a restart, and copies of a track share a question.
- **MusicBrainz is often busy** and turns questions away. TrackLedger waits and asks again, for up to 30
  minutes a question, so a large lookup can take much longer than the estimate.
- **Expect many ambiguous results.** Popular songs often have several recordings that fit equally well, and
  TrackLedger says so rather than picking one.

### Fixed

- A scan, analysis or simulation cut short by a restart or an upgrade is no longer recorded as succeeded. It
  says it was interrupted.
- A stopped or failed scan no longer counts files it did not save.
- A library that was scanned and found empty says so, instead of "No scan has finished yet".
- Error text no longer shows part of a path outside your library when the path has a space in it.

## 0.4.5 — See how your library would be named

Choose a folder and filename pattern and see where every track would end up, using the tags you have
approved. **Nothing is renamed or moved**, and TrackLedger cannot do that yet. This completes the
Planning milestone: the whole plan can be made and confirmed on a read-only library.

### Check before upgrading

- **Back up the database first, as you always should. Going back needs that backup this time.** 0.4.4
  refuses to start on a database 0.4.5 has upgraded. Reversing the upgrade by hand is not enough once
  you have saved a template: every simulation would then fail.
- The database gains three tables. Your approvals, proposals and batch are kept.

### Added

- **A Naming page.** Pick from ready-made folder shapes and filename styles, or write your own pattern.
  Sample names update as you type, and a pattern with a mistake says what is wrong.
- **A preview of the whole library**: each track's place now, where it would be, and which would not
  change. It says which approved changes it used and what has changed since.
- **Clashes are named, never settled for you.** Tracks that would get the same name, or names differing
  only in capitals or accents, are listed with the files involved. Nothing is numbered or overwritten.
- Saving a pattern ends no approval, and no simulation is needed afterwards.

### Good to know

- A track with no title is left where it is, because its filename may be all that names it.
- Folders that differ only in capitals, such as "DJ Shadow" and "Dj Shadow", count as a clash.
- Turning a preview into moves you can approve comes later, once missing tags can be filled in.

### Changed

- A slow request now has three minutes, not one, before the page gives up on it.
- Settings no longer lists features that have already arrived as still to come.

## 0.4.4 — Where the cleanup stands

The Overview now says how far the cleanup has got and suggests what to do next. A failed job tells you
what went wrong, in words you can copy.

### Check before upgrading

- Nothing to change, and the database is not altered.
- A request that takes the database longer than 30 seconds is now really stopped, with a message. That
  limit was always intended but wore off after a connection's first use. Scans, analyses and
  simulations have no limit, as before in practice.

### Added

- **Six counts on the Overview**, from files not yet checked to approved changes, each opening the list
  behind it.
- **A suggested next step, with its reason.** It only opens the right page. You can still do anything in
  any order, and there is nothing to set up.
- **What is left**, now and once approved changes are made. Verified results are kept apart and read
  "Not available yet", because nothing can be carried out yet.
- **"What went wrong" on a failed job**: what it was working on, how far it got, the error and when. A
  Copy button works over plain http too.
- Proposals can be filtered by where they stand, and the Catalogue by files not yet checked for
  duplicates.

### Fixed

- Error text no longer shows database addresses, passwords or paths outside your library. Job, scan,
  analysis and simulation errors could.
- A scan or analysis you cancelled no longer ends up recorded as failed.
- A first duplicate check that was cancelled or failed no longer reads as "0 identical copies".
- The list of possible duplicates opens quickly straight after a first analysis of a large library.
- Several pages now show an error they used to hide.
- Proposals no longer shows two warnings with the same button.

## 0.4.3 — Confirming a batch

You can now gather everything you have approved into one fixed list, review it, and confirm it.
**Confirming records your decision and changes no files.** Nothing can carry a batch out yet, and a
confirmed batch does not start by itself.

### Check before upgrading

- The database gains two tables. Your approvals and proposals are kept.
- Only if you run TrackLedger from source with `compose.dev.yaml`: its database now defaults to port
  55433. Set `DEV_DB_PORT` in `.env` to choose another. `DEV_MUSIC_PATH`, `DEV_DB_DATA_PATH` and
  `DEV_ASSETS_PATH` are gone from `.env.example`, because they never did anything.

### Added

- **A Batch page.** It shows what is ready, what is left out and why, and then the full list in the
  order it would be carried out: how many changes of each kind, which files, and what depends on what.
- **The list is fixed when you put it together.** Later approvals are not added, and you are told how
  many there are. If a file, rule or decision behind it changes, the page says which, and the batch
  cannot be confirmed until you put together a new one.
- If a proposal you approved contradicts another, you are asked to settle that first. Contradictions
  you have not approved either side of do not hold anything up.
- **You can always back out.** Discard a draft or withdraw a confirmation at any time. Your approvals
  are kept.

### Fixed

- A scan cut short because its worker stopped, for example during a restart, no longer shows as
  running for ever and blocks the scan buttons. It is marked as interrupted within about two minutes,
  and you can start another. The same goes for analyses and simulations.
- A job whose worker stopped while cancelling now finishes as cancelled.

### Measured

- On a development Mac, a batch of 50,000 changes takes about 8 s to put together and 5 s to confirm.
  Not measured on a NAS, where it will be slower.

## 0.4.2 — What your approvals add up to

You can now see the library as it is, as it would be with what you have approved, and with every
proposal applied. Still nothing carries a plan out, and no music file is changed. Your approvals
from 0.4.1 are kept.

### Check before upgrading

- **Settings you have already set may start to work.** Thirteen documented analysis settings never
  reached the containers. If you set any of them, they now take effect. A value outside the allowed
  range was ignored before and now stops the service starting, with a message naming it. Changing a
  fingerprint or text threshold means earlier results are worked out again. If you never set them,
  nothing changes.
- Some approvals may show **Needs revalidation** straight away, where copies have changed since your
  last simulation. Simulate again to clear it.

### Added

- **Three views of the catalogue:** as it is now, with approved changes, and with every proposal.
  Search, filters, sorting and "Select all matching" follow the view you are in. Projected views say
  so, and mark what would differ.
- **A comparison on the Proposals page** of files set aside and details still missing in each view.
  Each number opens the files behind it.
- **Planned changes for one file**, side by side, including any proposal left out and why.
- **Approvals lapse when their basis changes.** If a file, the rules or the set of copies has changed,
  the approval stops counting at once and is listed for you. Simulating again restores it if the same
  change is still proposed. If not, the approval ends and the new proposal waits for you.
- Withdrawing an approval lists the approved changes that depended on it.

### Fixed

- Pressing Retry twice on a cancelled scan no longer queues two scans. The second is refused.
- A scan requested while an analysis or simulation is running is refused with the reason, rather than
  accepted and then failing.
- A refused analysis on the Duplicates page now says why.
- Reviewing in bulk with filters, and opening a proposal's details, could take from 16 seconds to over
  30 on a library of about 50,000 files. Both now take a few seconds.

### Measured

- On a development Mac with 50,000 synthetic files and 100,000 proposals, a page of a projected view
  takes about 4 s and the ordinary catalogue 0.1 s. Not measured on a NAS, where it will be slower.

## 0.4.1 — Reviewing proposals

The plan now has a screen. **Simulate once after upgrading**: proposals made by 0.4.0 cannot be
approved until you do, and the page prompts you. Approving records your decision and nothing
else. Nothing can carry a plan out yet, and no music file is changed.

### Added

- **A Proposals page.** Start a simulation, follow its progress, and see what it suggests, what
  it held back and why, and what conflicts. Filter or group by kind of change, evidence,
  confidence and status.
- **Review one proposal** with its before and after values, reasons, both files (playable), what
  it depends on, and every earlier decision about it.
- **Approve, reject or revoke in bulk.** Choose one kind of change and the evidence you trust,
  then see the exact list, with its files, groups and exceptions, before confirming. Only what
  was on that list can be affected. Anything that changed in the meantime is skipped and
  reported.
- **Settle a conflict** by choosing one proposal. The ones it would reject are listed first. Two
  contradictory proposals can never both be approved.
- Revoking keeps the history. Re-running a simulation keeps your decisions wherever the evidence
  has not changed, and an approval ends when it has.

### Changed

- Missing album details can now come from several copies when they share the same album title.
  Details from unrelated releases are never combined, and you are asked to choose.
- A removal's reason now names the condition that applied, for example that the copy you chose
  to keep cannot be played.

### Fixed

- Your accepted and declined answers to metadata suggestions are no longer lost when a duplicate
  group is analysed again. An answer that no longer applies is kept and marked as such.

### Measured

- On a development Mac, with synthetic proposals: approving 12,000 in bulk takes about 1.8 s to
  preview and 1.8 s to confirm, and 70,000 about 4 s for each. Not measured on a NAS.

## 0.4.0 — Proposal simulation

The first release of the Planning milestone. TrackLedger can now turn the evidence it holds into
a plan. **There is no screen for it yet**: proposals are reachable through the API only, and
nothing can approve one. Your music is not touched, and neither is anything already recorded
about it.

### Added

- **Simulation.** A background job applies a set of rules to the duplicate and metadata evidence
  already gathered, and produces proposals: which copies to quarantine, and which blank tags or
  missing cover art the kept copy could take from the others. Each proposal carries its reasons,
  the class of evidence behind it, its before and after values, and what it depends on.
- **Versioned rules** for duplicate eligibility, keeper ranking, metadata preference and path
  naming. A changed rule set becomes a new version; an old one is never edited. Path naming
  currently means "keep every path", so no moves are proposed, and the results say so.
- **Repeatable results.** Running the same rules over unchanged evidence adds nothing and keeps
  the same proposal IDs. When evidence changes, the affected proposals are replaced and the old
  ones kept as history. A run that fails or is cancelled leaves the previous result in place.
- **Conflicts are named, not settled.** Where proposals disagree, every competing one is listed.
- Your own decisions outrank the rules. A file you chose to keep is never proposed for removal,
  and anything the evidence cannot settle is held and counted, with the reason.
- `TRACKLEDGER_SIMULATION_BATCH_SIZE` and `TRACKLEDGER_SIMULATION_MAX_PROPOSALS` bound its cost.

### Fixed

- At phone width the catalogue table scrolls, so its later columns, the state badge among them,
  can be reached. They were previously cut off.
- The buttons on a candidate pair wrap on a narrow screen rather than being cut off.
- The Overview says how many unreadable directories it is not listing, rather than stopping at
  five in silence.
- `TRACKLEDGER_KEEPER_LOSSY_FLOOR_BPS`, `TRACKLEDGER_KEEPER_PATH_PREFERENCES` and
  `TRACKLEDGER_ANALYSIS_BATCH_SIZE` now reach the containers. They were documented, but setting
  them had no effect. **If you have set any of them, they take effect from this release.**

### Measured

- Simulation over a synthetic 50,000-file catalogue (5,759 duplicate sets, 1,000 confirmed pairs,
  11,956 proposals): 9.9 s for a first run and 7.9 s for a rerun, on a development Mac with
  PostgreSQL in Docker. Not measured on a NAS.
- Badges at 1440, 1024, 768 and 390 pixels: none overflows, and none is cut by an ancestor that
  does not scroll. Badge sizes match 0.3.11's table. At 390 the catalogue table is 700 px wide in
  a 348 px box that scrolls. Measured as in 0.3.11 but with stubbed API data, so row heights are
  not strictly comparable.

## 0.3.11 — Verification

**One fix aside, no user-facing change, deliberately.** This release is about the project's
own verification rather than the product: apart from the concurrency fix recorded below,
nothing it contains alters what the application does, and there is accordingly little in it to
try out. It was taken before the 0.4 work because the 0.3.10 release found two gaps in its own
verification. The fix is here because a test written for this release found a real defect,
which is what the release was for.

- The standing list of tests deliberately not written is retired. All 148 of its entries were
  judged once, on whether each would catch something the suite would otherwise miss: 81 tests
  written, 37 confirmed already covered by a test that exists, 28 dropped with the reason
  recorded, 2 closed by this release's frontend work. Two entries marked resolved turned out
  not to be, and are now actually covered. The judged file is preserved in git history at its
  deletion commit; no copy is kept in the repository.
- The test suite grew from 1090 to 1382 backend tests, and from 240 frontend tests in 21 files
  to 267 in 25.
- The central theme's Drawer and Modal footer-offset overrides are under test for the first
  time. They shipped untested because the test harness mounted the provider without the
  theme; 0.3.10 made them testable and added no tests for them.
- Four badge states the fixture library could not produce — an automatically matched pair, a
  recorded owner verdict, a review gone stale, and a degraded system status — are now
  reachable by tests that establish them, so the longest labels REQ-033 named can be asserted
  rather than assumed.
- `CONTRIBUTING.md` now records that running `pytest` directly, with the test-database URL
  unset, resets whichever database is listening on the development port. It names the port,
  the credentials and the database, so a reader can tell whether their own is at risk. The
  behaviour arrived in 0.3.5 and was documented only in a module docstring until now.

### Fixed

- Two simultaneous requests to scan or analyse the same library no longer give one of them an
  internal error. Which caller wins is settled by a database constraint, and the loser was
  told so properly only when it owned no transaction of its own — but every real caller owns
  one, so in practice the loser received the raw constraint violation and found its
  transaction already discarded. The losing caller now gets the ordinary "library is busy"
  refusal, with its transaction intact. Found by a race test written for this release, which
  failed on CI after passing on macOS, where the threads did not collide.

### Measured badge geometry

Recorded here because it is a hand measurement that no test reproduces. Method, stated so it
is comparable with 0.3.10's: the application was driven at each width with the backend and a
seeded throwaway database, and per badge the root and label `scrollWidth` were compared
against `clientWidth` — the same overflow test 0.3.10 used — plus the text range's rectangle
against the badge's own box, the label's `text-overflow`, and whether any non-scrolling
`overflow: hidden` ancestor cuts the text. That last check is new in this release and is
stronger than 0.3.10's, which compared each badge only against its own box. Row heights are
`getBoundingClientRect().height`.

No badge clips at 1440, 1024, 768 or 390 pixels, on the duplicate group list, the group
drawer, candidate pairs or Settings. Label sizes are constant across widths, the badges not
being shrinkable:

| Label | Width × height (px) |
| --- | --- |
| Automatically matched | 149.2 × 16 |
| you judged: equivalent | 147.7 × 16 |
| you judged: distinct | 132.1 × 16 |
| changed since reviewed | 150.5 × 16 |
| 1 changed | 71.1 × 16 |
| ! Degraded | 94.3 × 20 |

Maximum row height in pixels by viewport width:

| Table | 1440 | 1024 | 768 | 390 |
| --- | --- | --- | --- | --- |
| Duplicate group row | 55.6 | 75.9 | 75.9 | 75.9 |
| Catalogue rows | 43 | 43 | 55.6 | 55.6 |
| Settings rows | 43 | 61.6 | 81.9 | 142.8 |

Settings rows grow as columns narrow, which is the layout working rather than failing. These
are absolute figures; unlike 0.3.10's they have no before-and-after pair, because this release
changed no layout — it only made states reachable that could not previously be rendered.

### Known and deliberate

- A second Retry of a cancelled scan returns 200 and leaves two queued scans. Found by this
  release's audit and not fixed by it, because the item that found it writes tests rather than
  backend code. It is pinned by a strict expected-failure test, so the test fails the moment
  the endpoint is corrected and the marker cannot outlive the defect.
- One test cannot run on macOS, needing a filename the filesystem refuses to create. It skips
  with that reason stated and runs on Linux CI, so a local run on a Mac is one test short of a
  CI run.

## 0.3.10 — Catalogue search, sorting and columns

- Catalogue search now matches every word wherever each one appears, so a search combining an artist word and an album word finds the track even though the words come from different fields. A search accepts up to eight words, and `%` and `_` are searched for as characters rather than as wildcards.
- Sort the catalogue by clicking a column heading. Clicking the active column reverses the direction, and a heading the server cannot sort on is not clickable.
- The catalogue's Sort by dropdown now follows the same rule as the headings: a newly chosen column starts descending and the listing returns to page 1. Previously the dropdown changed the column while leaving you on the page and direction you were already on.
- Choose which catalogue columns to show, and their order. Twenty-seven columns are offerable, your choice is kept between visits, and Title cannot be removed so a row is always identifiable.
- Playback controls read last in a catalogue row instead of first, so titles line up down the table, and they sit inline in the file detail and duplicate review drawers.
- One Reset filters control returns a filter row to unfiltered, on the catalogue, the duplicate groups and candidate pairs tables, and Jobs in both its modes. It leaves your sort and your selection alone, and does nothing when nothing is filtered.
- Badges show their whole label at every window width. Labels including `unsupported`, `lossless`, `malformed` and `succeeded` were being cut off, and on a narrow window the squeezed badge pushed the text beside it onto an extra line.

## 0.3.9 — Jobs, Catalogue and duplicate review (Released)

- Generate waveforms for both tracks in each pair on the current Candidates page. Tracks with existing or pending waveforms are skipped.
- Catalogue keeps Play and Add to queue side by side in a Playback column so track titles fit on the same row. Add to queue now uses a plus icon.
- Catalogue now shows FLAC on its own in the Format column, without the redundant lossless badge.
- Job History includes cancelled jobs and can filter by cancelled status.
- Running Jobs and Job History use Catalogue-style tables and filters. Durations show minutes and seconds below one hour, then hours and minutes.

## 0.3.8 — Job visibility and duplicate review (Released)

- Release builds reuse verification of the tagged main commit. Main reuses CI for a matching tested PR tree.
- Running Jobs and Job History support sorting, filters and pagination. Waveform jobs identify the file and revision.
- Library-specific recording rules can accept verified pairs automatically. Full-track checks account for silence and differing album transitions.
- Bulk keeper acceptance previews the library selection and saves progress per group. Interrupted batches resume from their committed decisions.

## 0.3.7 — Duplicate review (Released)

### Added

- Candidate pairs show cached waveforms on a shared time and volume scale. Playing a copy generates its waveform on demand.

### Changed

- The proven equality table separates the reason for the recommendation from the keeper’s filename and folder. Long paths wrap within the keeper column. Review opens the full comparison.

### Fixed

- The docked player stays above review drawers and dialogs. Their content scrolls within the space above the player.

- Duplicate analysis compares current revisions of distinct, present files. The Candidates page and counts exclude historical matches, including two versions of the same file at one path.

## 0.3.6 — Duplicate analysis fixes (Released)

### Fixed

- Duplicate analysis renews its lease during long stretches of evidence reuse and fingerprint comparison, so it can reach keeper selection even when few new matches are found.
- The FFmpeg version check allows 15 seconds for startup. After an unsuccessful launch, the next capability check after one minute retries the probe. The dashboard now describes unavailable evidence checks accurately.
- Duplicate coverage counts only the current revisions of eligible files. Evidence from earlier revisions could push coverage above 100%.

## 0.3.5 — Audition (Released)

### Added

- Authenticated byte-range playback of original catalogue files and a persistent player in the signed-in shell.
- Play and queue controls in the catalogue, file detail, duplicate groups and candidate pairs. Upcoming items stay in the current browser session.
- Full-track waveform seeking with a conventional seek bar during generation or failure. Migration 0006 adds a revision cache and the media worker pool.

### Fixed

- Migration 0005 removes full acoustic fingerprints from the equality index. Analysis preserves the full value and can store evidence for long tracks.
- Local integration tests check database reachability. CI requires its PostgreSQL tests to run.

### Upgrade

Back up PostgreSQL before redeploying. To roll back, restore that backup. The old index cannot hold large fingerprints recorded after the upgrade. Include the new media service and keep the music mount read-only. Waveforms are generated on demand. Rerun any analysis that previously failed on fingerprint storage.
