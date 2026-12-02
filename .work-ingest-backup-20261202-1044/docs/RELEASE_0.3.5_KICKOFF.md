# TrackLedger — Release 0.3.5: persistent mini-player and playback queue

**Assignment:** plan and implement v0.3.5 after release 0.3 is complete and accepted.

**Status:** owner-approved product direction; implementation details delegated to the development agent.

## 1. Starting the assignment

You are a fresh development agent working on TrackLedger, an open-source, self-hosted music library reconciliation application. Its owner uses a Synology NAS and Portainer to manage a large former DJ collection (roughly 50,000 inventoried files, including roughly 45,000 supported audio files). TrackLedger is not a streaming service or a general music player: playback is a supporting capability for inspecting files and reviewing reconciliation evidence.

The existing architecture is React/TypeScript/Mantine, FastAPI/Python, PostgreSQL/Alembic, durable background workers, Docker Compose, GitHub Actions and versioned GHCR images. Supported catalogue formats are MP3, FLAC and M4A (AAC and ALAC). The music mount remains strictly read-only; the application assets mount is separate and writable by appropriate workers. The app is single-owner authenticated, dark mode only, and deployed on an amd64 NAS. Preserve configurable PUID/PGID, host paths, ports and existing deployment conventions.

Before changing anything:

1. Synchronise with the current repository, inspect branch/tag/release state and read `PRD.md`, `TECHNICAL_ARCHITECTURE.md`, `docs/PROGRESS.md`, the release plans, ADRs, test-debt register, README and contribution/security guidance. Inspect actual code rather than assuming the progress document is accurate.
2. Verify that 0.3 is complete and accepted; reconcile stale progress entries with actual evidence and owner confirmations. Do not claim unverified acceptance or interrupt ongoing 0.3 work. This assignment starts after 0.3 closeout.
3. Create `docs/RELEASE_0.3.5_PLAN.md` with work items, scope, acceptance criteria, architecture decisions and upgrade considerations. Update the authoritative specifications to incorporate this feature (including the existing CAT-07 audio-preview requirement) and milestone sequence, incrementing document versions appropriately. Keep the deferred A/B feature separate (see `FEAT_AB-Player.md` if supplied).
4. Proceed directly with the plan without another approval gate for routine engineering or UI decisions. Escalate only material product, safety, licensing, data integrity or architectural issues. Maintain `docs/PROGRESS.md` throughout development so the next agent can resume. Do not start 0.4 or the deferred comparison workstation.

## 2. Purpose and product rationale

A user reviewing a catalogue or a duplicate group often wants to answer simple questions: “What is this song again?”, “How does it start?”, or “Is this the particular version I remember?”. A file-level play control should make that immediate, without navigating to a dedicated player page. Playback should continue while moving between application pages.

The owner's visual reference is the Beatport web player: a slim persistent bar along the bottom of the viewport, artwork and track information on the left, a wide real audio waveform in the middle that acts as a seek control, and compact transport, volume and queue controls on the right. Adopt the interaction and spatial arrangement, not Beatport branding, commerce controls or visual identity. Use TrackLedger's existing dark styling and accent colours. In the existing catalogue, rows already contain Artist, Title, Album, Format, Time, Rate, Size and State. Add compact playback actions after State without redesigning the table or sacrificing useful catalogue fields.

## 3. Required user-facing functionality

### PLAY-01 — Row-level playback actions

- Add a play/pause icon and a separate `+` (add to queue) icon to playable physical-file rows in the catalogue, immediately after State where practical.
- Provide equivalent actions in duplicate review, file details and other existing views that expose playable individual files. Artist/album aggregate views need not gain bulk playback.
- Play on a different file starts that file immediately at the beginning, without clearing the existing upcoming queue. Play on the same paused file resumes it; pause on the current playing row pauses it. Explicit Play is distinct from Add to queue.
- Identify the current file and its actual playback state wherever it appears, using stable file identity rather than matching title, artist or recording/group identity. Do not show every copy of a recording as playing.
- Controls must not trigger row navigation or selection as an unintended side effect. Unsupported, unavailable, excluded or non-audio entries must not offer misleading playable controls. Handle browser codec limitations honestly.

### PLAY-02 — Persistent mini-player

- Mount the player and its state at the authenticated application-shell level. It must survive client-side navigation, changes of catalogue page/filter, duplicate group selection and detail views without restarting the underlying audio element.
- Dock the player across the bottom of the viewport, ideally spanning the entire app width including the navigation column. Reserve layout space so it does not obscure rows, paging controls, dialogs or other content. Keep it compact, approximately one horizontal bar at normal desktop sizes; adapt sensibly for narrower screens.
- Show embedded artwork thumbnail when available, fallback artwork otherwise, title and artist (fall back to filename if needed), elapsed time and duration. Include format/codec and bitrate or lossless indicator where useful to identify which physical copy is being auditioned. Existing BPM/key tags may be displayed if space allows but are not required; do not calculate them here.
- Include play/pause, previous/next, volume/mute, current position, waveform seeking and a queue toggle. Show loading/buffering, paused, ended and error states accurately.
- Hide the bar until first playback is requested. Provide a clear dismiss/stop action; dismissal stops audio and clears the current item, while preserving the upcoming queue for the session. Pausing alone must not hide the bar or lose position. Signing out or losing authentication stops playback and clears playback state, including queue.
- Continuous playback across SPA routes is required; persistence across refresh, closing the browser, different devices or accounts is not required.

### PLAY-03 — Real clickable waveform seek control

This is a core 0.3.5 requirement, not a decorative enhancement or a task deferred to A/B comparison. The waveform should represent the actual audio for the whole selected file, not an animation of the currently playing sound, a placeholder pattern or an invented waveform.

- Display a compact full-track amplitude envelope across most of the player width. Visually distinguish played and unplayed portions and show the current playback position. Display elapsed and total duration nearby.
- Clicking anywhere on the waveform seeks to the corresponding time in that physical file. Support repeated seeking and preferably dragging/scrubbing, without resetting the queue. Seek to the actual duration, not a fixed preview segment. Synchronise display with media events and actual currentTime; do not use a timer as a substitute for playback state.
- Generate waveform data from real decoded audio. A versioned min/max peak envelope (optionally accompanied by RMS) over time buckets is a reasonable implementation. Use bounded sample decoding and compact summaries, not full PCM in the API or browser. Preserve meaningful timing, including leading/trailing silence, and document any channel reduction or scaling. Choose a sensible resolution that remains useful at desktop widths.
- Prefer lazy generation for requested tracks, using a bounded worker or equivalent resource-limited mechanism. Reuse suitable data from 0.3 if available and verified; do not assume fingerprints themselves are waveforms. Cache waveform results by file content/revision plus algorithm version, not artist/title or path alone. Invalidate stale results when audio inputs change; prevent repeated work for concurrent requests for the same revision.
- Do not require precomputing waveforms for the entire library to deploy or use the player. No automatic full-library waveform job. Playback must be usable while waveform data is pending; display a functional conventional seek bar as fallback until the waveform arrives or if generation fails. An available, valid waveform is the normal experience for supported tracks, not an optional feature.
- Store bounded waveform data in application-managed storage or PostgreSQL as appropriate; never create sidecars or cache files inside the music tree. Consider reuse in a future A/B comparison feature without implementing that feature now.

### PLAY-04 — Mini queue

- Client-side, session-scoped upcoming queue accessible from the player via an icon and count. Use a compact popover/drawer/panel consistent with the current UI, not a permanent extra column or a dedicated queue page.
- `+` appends a physical file without interrupting playback. An idle queue may remain idle until an explicit play request. Show current track separately from upcoming tracks; allow selecting an item to play, removing items, reordering, and clearing upcoming items.
- Natural end-of-track advances to the next queued file if present; otherwise stop at end. Previous/next controls navigate playback history and upcoming queue consistently. Document chosen semantics for restarting the current track and history. Keep history bounded. Deliberate repeat entries are allowed but accidental double-click behaviour should not surprise the user.
- Handle unavailable/stale/unsupported items and failures visibly; skip only with a clear indication, never loop indefinitely or silently substitute a different physical copy. No saved playlists, database-backed queue, shuffle, repeat, crossfade or gapless requirement.
- Adding a whole duplicate group to the queue is optional, if inexpensive and unambiguous; it must not lead to unbounded queue expansion or distract from the required scope.

## 4. Technical and security requirements

Prefer native HTML5 audio with shared React state and authenticated same-origin streaming, rather than introducing a new player service or loading complete files in JavaScript. Keep dependencies minimal and review licences. Browser support varies for FLAC and M4A/AAC/ALAC; test actual codec/container combinations in the target browsers where feasible, document limitations and show clear unsupported playback messages. Do not infer support from extension alone or implement server-side transcoding as a workaround. Direct original-file playback remains the default and only media delivery path in this release. Local decoding for waveform generation is analysis, not format conversion or creation of a replacement music file.

- Serve files by authorised catalogue file ID (and expected current revision where appropriate), never arbitrary browser-supplied filesystem paths. Resolve and validate against the configured library root and active catalogue state, reject symlink escapes and excluded/quarantine paths, and handle missing or externally replaced files safely. A stale record must not silently stream unrelated replacement bytes. Use safe open/stat checks and existing containment primitives; don't rehash a full file on every range request simply to serve a small byte range.
- Support ordinary HTTP byte range requests, correct 206/416 responses, Content-Range/Length, media MIME types and seeking. Stream bounded chunks and avoid buffering full tracks in application memory. HEAD behaviour, cancellation and range parsing should be tested as applicable. Reject or bound pathological range requests; do not expose local path or credential information in errors.
- Apply authentication to audio and waveform endpoints as well as normal API calls. Preserve existing session and CSRF rules; use authenticated same-origin cookies where appropriate. No publicly accessible music mount, permanent public media URLs, arbitrary URL fetches or token leakage in URLs/logs. Prevent sensitive audio from being served from an unauthorised shared cache. Session expiry/logout must not start new unauthorised streams; stop client playback on known session termination.
- Keep existing backend and worker privilege boundaries. API and analysis access the library read-only; no new executor, write mount, ownership changes or music-tree writes. Reuse approved decoder tooling from 0.3 where possible; bound CPU, memory, time, output and concurrent waveform tasks, and handle malformed files without blocking normal catalogue use. Do not make playback wait behind a full-library analysis queue when direct streaming is possible.
- Preserve the current database and existing analysis/duplicate decisions during upgrade. Add migrations only where necessary and use versioned cache entries; old cache data is not authoritative. Maintain immutable released image versions and exact-image production smoke gates.

## 5. Explicitly deferred

- Dedicated two-file A/B comparison modal, paired waveforms, common timeline, alignment, comparison-specific switching and visual analysis (separate `FEAT_AB-Player.md`; release not committed).
- Music file modifications, tagging, quarantine execution, transcoding, format conversion, playback downloads/exports, external music services and remote streaming integration.
- Music-service features: saved playlists, recommendations, shuffle/repeat, equaliser, effects, loudness processing, crossfade, gapless playback, multi-device playback sync and library playback history analytics.
- Automatic generation of a waveform for every file, calculated key/BPM, new duplicate matching algorithms or planning/policy functionality. Do not advance the 0.4 scope.

## 6. Acceptance and release gate

Use representative synthetic/redistributable fixtures and actual executed verification, not invented results. Prioritise functional and safety tests, not arbitrary coverage targets. Record deferred tests explicitly.

1. Play a known MP3 from catalogue, pause/resume it via its row and player, switch files, and confirm correct identity/metadata and queue behaviour. Test duplicate copies with the same title but distinct file IDs. Exercise file detail and duplicate review entry points.
2. Navigate between existing SPA routes while playing; audio position and queue continue. Filter/paginate the catalogue, dismiss/reopen the player, test logout and session expiry. Verify the bar doesn't obscure UI at typical desktop dimensions.
3. Generate waveform data from a fixture containing known silence and varying amplitude. Confirm it corresponds to actual audio and duration, played portion and playhead update, clicking known positions seeks correctly, and fallback seek works while waveform generation is pending or unavailable. Test cache reuse, stale revisions, duplicate concurrent requests and bounded generation. No fabricated waveform.
4. Verify queue append, reorder, remove, clear, direct play, previous/next and automatic advancement. Test missing files, invalid/malformed audio and browser playback failures without hangs or silent substitutions.
5. Test MP3, FLAC, AAC/M4A and ALAC/M4A delivery and browser playback where supported. Record tested browser/codec combinations and honest limitations. Test HTTP range semantics and bounded streaming against actual server behaviour.
6. Verify unauthenticated audio/waveform requests fail, path escapes, symlinks and reserved/excluded paths are refused, stale revisions do not play wrong files, and source fixture hashes remain unchanged. Keep source mount read-only and existing safety gates intact.
7. Verify existing 0.3 catalogue and duplicate-review behaviour, migrations and data persistence across upgrade. Add authenticated audio/range and waveform checks to the exact-image release smoke gate where practical; use browser testing for interaction/navigation. Build/test/publish matching v0.3.5 images only after required gates pass; document upgrade and rollback.
8. Deploy to the real NAS only via the existing owner-controlled Portainer workflow. Request owner validation of playback, waveform seeking, navigation, queue and representative codecs. Do not mark NAS acceptance complete before owner confirmation. Update release notes, specifications, progress and test debt with actual outcomes.

Deliver a usable, compact playback feature first. The player is a tool within TrackLedger, not the beginning of a separate media application.
