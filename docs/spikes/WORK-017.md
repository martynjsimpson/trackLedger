Answer: Release 0.6 should use libKeyFinder for musical key, run through `keyfinder-cli` as a separate program, and measure tempo with a small NumPy estimator of our own; libKeyFinder is GPL-3.0-or-later, which fits the way we already ship FFmpeg, so the Apache-2.0 distribution model holds. Essentia's AGPL-3.0 would also permit it, but its packaging is not acceptable. The tempo estimator has been tested only on generated audio, so it must be checked against the owner's own tagged tracks before the release is accepted.

## Findings

Investigated on 2026-12-30. This is an engineering reading of licences, not legal advice.

**How far to trust each fact.**

- **Read**: from the licence file, package metadata or paper itself.
- **Measured**: run during this spike, on generated audio.
- **Estimated**: our arithmetic from a measurement and an assumption, which is stated.
- **Unverified**: not established. These are collected at the end.

### Summary

| Candidate | Licence (read) | Tempo | Key | Separate program? | Added to the amd64 image | Verdict |
|---|---|---|---|---|---|---|
| **libKeyFinder 2.2.6 + keyfinder-cli 1.2.0** | GPL-3.0-or-later; the CLI carries the GPL-3.0 text | No | Yes | Yes, ready made | 0.16 MB, plus under 1 MB of source | **Use for key** |
| **Our own estimator on NumPy** | Apache-2.0 (ours); NumPy is BSD-3-Clause and already installed | Yes | Weak | Not needed | 0 | **Use for tempo** |
| Essentia 2.1b6.dev1389 | AGPL-3.0-only; its trained models CC BY-NC-SA 4.0 | Yes | Yes | Only through a wrapper we would write | about 38 MB for the package itself | Reject on packaging |
| qm-dsp 1.7.1 (used by the QM Vamp plugins) | GPL-2.0-or-later | Yes | Yes | Only through a wrapper we would write | 1.6 MB | Reject on accuracy |
| aubio 0.4.9 | GPL-3.0-or-later | Yes | No | Yes, `aubio tempo` | 54 MB (a second Python and NumPy) | Reject on accuracy |
| BTrack 1.0.7 | GPL-3.0-or-later | Yes, built for live use | No | Only through a wrapper | Not measured | Not tested |
| bpm-tools 0.3 | GPL-2.0 | Yes | No | Yes, `bpm` | 13 MB | Reject on accuracy |
| SoundTouch 2.4.0 | LGPL-2.1-or-later | Yes | No | Yes, `soundstretch -bpm` | 0.3 MB | Reject on accuracy |
| librosa 1.1.0 | ISC | Yes | No ready-made estimator | Not needed | up to 407 MB unpacked, including 53 MB of NumPy | Reject on size |
| madmom 0.16.1 | Code BSD; **models CC BY-NC-SA 4.0** | Yes | Yes | Not relevant | Not measured | **Ruled out by licence** |

Mixxx is an application, not a library we can call. Its source has analysers built on qm-dsp for beats and key and on libKeyFinder for key, so it adds no further candidate.

### Licences, and what each means for the published images

ADR-0016's pattern is: an unmodified program, started with an argument list, exchanging plain data, optional at runtime. The [GNU FAQ](https://www.gnu.org/licenses/gpl-faq.html) says pipes and command-line arguments are normally used between separate programs, and that shipping separate programs together is permitted. It adds that the exact line is for a court.

| Candidate | Does the pattern apply? | Consequence for our Apache-2.0 images |
|---|---|---|
| libKeyFinder and its CLI | **Yes, fully** | The images already contain GPL-3 programs. This adds one more of the same kind. Our code stays Apache-2.0 |
| Our own estimator | Not needed | None |
| Essentia | Only if the wrapper is a separate program under AGPL-compatible terms | Shipping is permitted, but we would have to supply the full source for the exact build. Importing it into the worker is what must never happen |
| qm-dsp, BTrack | Only through a separate wrapper, whose binary carries the GPL | Permitted, with source |
| aubio, bpm-tools | Yes | Permitted, as unmodified Debian packages |
| SoundTouch | Yes | Permitted. LGPL is lighter still |
| librosa | Not needed | Permitted. Notice only |
| madmom | Does not help | The models forbid commercial use. Apache-2.0 allows it, so we could not pass on the same freedom. Separation does not remove this |

**The AGPL question, settled.** Section 13 of the AGPL, the network clause, begins "if you modify the Program". An unmodified copy run as a separate program does not trigger it. What remains is the same source obligation as the GPL. So the AGPL is not what rules Essentia out.

**One real difference from FFmpeg.** FFmpeg and Chromaprint are Debian packages, so Debian's archive holds their exact source. **Neither libKeyFinder nor its CLI is in Debian trixie.** We would compile them, so we must supply the source ourselves. Both source trees are under 1 MB, so the simplest answer is to put them in the image.

### Published accuracy, on real music

These are other people's figures. None was reproduced here.

**Tempo**, GiantSteps set, 664 electronic tracks. "Exact" is within 4%. "Allowing half or double" also accepts a third or triple. The tracks are mainly ones Beatport's own detector got wrong, so they are harder than average.

| Method | Exact | Allowing half or double | Source |
|---|---|---|---|
| Queen Mary (Davies and Plumbley) | 29.4% | 48.0% | [Knees and others 2015](https://archives.ismir.net/ismir2015/paper/000246.pdf) |
| Percival and Tzanetakis 2014 (one of Essentia's methods) | 51.4% | 88.4% | same |
| Böck and others 2015, over 50–240 BPM (madmom) | 56.3% | 88.3% | same |
| Traktor, limited to 88–175 BPM | 77.0% | 88.7% | same |
| Rekordbox | 74.5% | 89.2% | same |
| Best neural network listed | 80.4% | 91.0% | [tempo_eval](https://tempoeval.github.io/tempo_eval_report/giantsteps_tempo.html) |

Two lessons. Commercial DJ software gets about one track in four wrong here. And most of a good method's errors are half or double, so showing both matters more than a better detector.

**Key**, GiantSteps set, 604 electronic tracks. "Weighted" gives part credit for related keys.

| Method | Exact | Weighted | Source |
|---|---|---|---|
| KeyFinder | 45.4% | 59.3 | Knees and others 2015 |
| KeyFinder 2.3 | 60.5% | 69.2 | [Faraldo 2018](https://zenodo.org/records/1154586), table 4.12 |
| Queen Mary | 39.4% / 39.0% | 52.9 / 50.2 | both |
| Essentia, older default profile | 30.5% / 31.8% | 44.9 / 44.6 | both |
| Faraldo's dance-music profile, built on Essentia | 62.1% | 68.3 | MIREX 2016, quoted in Faraldo, table 4.5 |
| Mixed In Key | 67.2% / 68.0% | 74.6 / 74.6 | both |
| Rekordbox | 71.9% | 79.6 | Knees and others 2015 |

- On pop and rock, KeyFinder was exact on 47% to 55% (Faraldo, table 4.11). **Expect roughly half the keys to be exactly right.**
- The two studies disagree on KeyFinder by 15 points on the same set. Treat any single figure as approximate.
- KeyFinder scored 66.6% on its author's own set, which Faraldo warns is probably flattered by having been trained on it.
- Whole tracks gave the best results. The first 60 seconds alone cost up to 4 points on dance music (table 4.9).
- No published GiantSteps figure was found for aubio, bpm-tools, SoundTouch, BTrack or librosa, and none can exist for our own estimator.

### Measured accuracy, on generated audio

**This is not real-music accuracy.** Generated audio has steady tempo, clean notes and no vocals or mastering. It shows whether a method works at all, how precise it is and how it fails.

The set was 283 files: 28 tempos from 60 to 180 BPM, including 87.5, 95.3, 123.45, 127.98 and 174.5, as clicks and four drum patterns with chords; all 24 keys as chords, scales, chords over drums, a sparse bass line over drums, and chords 30 cents sharp; silence, noise, speech-like sound, random clicks and sustained chords; and files from 0.05 to 20 seconds. Most files were 40 seconds long.

**Tempo**, 189 files with a known tempo. Right means within 2%.

| Method | Right | Half or double | Otherwise wrong | Within 0.05 BPM when right |
|---|---|---|---|---|
| **Our estimator** | **152** | 37 | **0** | **152 of 152** |
| Essentia, Percival | 144 | 45 | 0 | 77 of 144 |
| Essentia, RhythmExtractor2013 | 142 | 46 | 1 | 103 of 142 |
| qm-dsp | 138 | 38 | 13 | 138 of 138 |
| SoundTouch | 86 | 10 | 93 | 44 of 86 |
| bpm-tools | 58 | 66 | 65 | 22 of 58 |
| aubio (130 files only) | 66 | 2 | 62 | 0 of 66 |

- On a 5-minute track at 127.98 BPM, our estimator read 127.98, qm-dsp 127.98, Essentia 128.00 and 127.99, bpm-tools 127.97, SoundTouch 127.9 and aubio 127.57.
- All of its half and double errors were at true tempos of 60, 70, 150, 160, 170.2, 174, 174.5, 176 and 180.
- **Every tool that gives a tempo invented one for noise or speech.** Our strength figure separated them: at least 0.53 for every file with a beat, at most 0.37 for every file without.

**Key**, 124 files with a known key.

| Method | Exact | Relative major or minor | Same note, wrong mode | Other |
|---|---|---|---|---|
| **libKeyFinder**, fed 11 kHz mono | **86** | 34 | 4 | 0 |
| libKeyFinder, original file | 85 | 35 | 4 | 0 |
| Essentia, bgate profile | 86 | 36 | 2 | 0 |
| Essentia, edma profile | 85 | 36 | 3 | 0 |
| qm-dsp | 64 | 19 | 1 | 40 |
| Our own, Krumhansl profile | 62 | 33 | 7 | 22 |
| Our own, Temperley profile | 58 | 53 | 7 | 6 |

- libKeyFinder and Essentia are level. Our own key method is clearly worse, which is why key needs a library.
- 33 of libKeyFinder's 34 relative errors are on chord loops that fit both keys equally well. That is a limit of the test set, and also a real ambiguity in music.
- qm-dsp failed all 24 keys when tuned 30 cents sharp.
- **libKeyFinder gives a key for everything except silence**, including noise, speech and drums alone, with no measure of certainty. Our own clarity figure separated them: at least 0.60 with a key, at most 0.48 without.
- Very short audio is unreliable: a 5-second A minor file was called C major.

The two separating figures were chosen and tested on the same generated files, so they are starting points and not proven limits.

### Time and memory

A 5-minute 320 kbps MP3, one process, on an Apple M1 Pro.

| Step | CPU time | Peak memory |
|---|---|---|
| **Recommended pair: one FFmpeg decode, our tempo and clarity check, then libKeyFinder** | **2.3 to 3.0 s** | **135 MB** |
| Same, on 2 minutes of the track | 1.2 s | 82 MB |
| Same, on 10 minutes | 6.6 s | 402 MB |
| `keyfinder-cli` given the MP3 directly | 1.4 s | **564 MB** |
| Same, on a one-hour file | **killed at the 3 GB limit** | |
| Essentia, two tempo and two key methods, under emulation | 12.1 s (not comparable) | 380 MB |

**`keyfinder-cli` must never be given a library file directly.** It loads the whole decoded track into memory. Feeding it a bounded, low-rate stream from FFmpeg fixes that, gave the same accuracy, and means only FFmpeg ever reads the untrusted file.

**NAS cost, estimated.** The DS1621+ was not available. Assuming one of its cores is 3 to 4 times slower than the test machine, a track takes about 7 to 12 seconds. **50,000 tracks would take about 4 to 7 days at one at a time.** Analysing only 2 minutes would take about 2 to 3 days, at some cost in accuracy. Only tracks missing a value are analysed, so the real figure falls with every tag already present.

### Packaging

Base: `python:3.13-slim-trixie` with `ffmpeg` and `libchromaprint-tools`, as in `backend/Dockerfile`. Sizes come from Debian package metadata or unpacked files, not from finished images.

| | libKeyFinder and CLI | Essentia |
|---|---|---|
| amd64 size | 158 KB of stripped programs. Its FFT library is already installed for Chromaprint | 38 MB, plus a second NumPy unless shared |
| Build | Two small CMake projects in a builder stage. 5 s to compile natively on arm64, plus 22 s for tools. 69 s and 138 s for amd64 under emulation | None: a prebuilt wheel |
| Runtime packages added | None | PyYAML and six |
| ARM64 | **Builds and runs.** All arm64 figures here used it | **No Linux wheel.** We would build it ourselves |
| Upkeep | Release 2.2.6 is from January 2022, so it is stable but quiet. The CLI was released in March 2026 | The newest wheels are for Python 3.14 only. **One old wheel fits our Python 3.13** |

Two further problems with Essentia's wheel. It has **FFmpeg 2.8.12 built in**, a branch from 2015, which would be a second and unpatched decoder for untrusted files. And PyPI carries no source archive beside it, so meeting the source obligation would mean reconstructing the source of everything bundled inside.

### Tags

- **ID3** defines `TBPM` as a whole number and `TKEY` as at most three characters, such as `Dbm`, with `o` for off key ([ID3v2.4 frames](https://mutagen-specs.readthedocs.io/en/latest/id3/id3v2.4.0-frames.html)). ADR-0084 already allows decimals such as 127.98 in MP3.
- **FLAC** uses `BPM` and `INITIALKEY`, which take any text.
- **M4A** `tmpo` holds whole numbers only. Key goes in the `initialkey` freeform atom.

`planning/portable.py` already holds this mapping. No change to it is needed.

### Not verified

- Any accuracy on real music, for any candidate.
- Speed, memory or behaviour on the NAS. The 3 to 4 times factor is an assumption.
- Running the amd64 build of `keyfinder-cli`. It compiled and linked; only the arm64 build was run.
- Finished image sizes. Image builds were stopped because Docker's disk filled.
- BTrack, librosa and madmom, which were assessed on paper only.
- Real MP3s with damage, unusual sample rates or variable tempo.

## Recommendations

**R1. Use libKeyFinder 2.2.6 for key, through `keyfinder-cli` 1.2.0.** Compile both in a builder stage from pinned commits with checked archives, and copy in only the stripped program and library:

- libKeyFinder `a409c7447e9f440a12627ff4a540a43e41b48a55`
- keyfinder-cli `3546595255ce7f4b80d52cb7a5e4e9cc342705a5`

**R2. Measure tempo with our own NumPy code.** It was the most precise on generated audio and adds no dependency. The method: 11,025 Hz mono; rises in log energy across 40 bands, every 128 samples; correlation over 12-second windows, scoring 60 to 200 BPM; then a fine search over the whole excerpt. If R9's check fails, the fallback is Essentia's Percival method as a separate program, which needs its own decision because of the packaging problems above.

**R3. Do not ship Essentia, madmom, aubio, qm-dsp, bpm-tools, SoundTouch or librosa.** Record that Essentia was rejected for its packaging and not its licence, so nobody repeats the question.

**R4. Meet the GPL source obligation inside the image.** Put both source archives and licence texts under `/usr/share/doc/`. Add both programs to `NOTICE` and the README's third-party section, with licence, version and commit. Make sure the SBOM lists them, because a tool that reads Debian packages will miss them.

**R5. Write three decision records, one decision each.**

1. *Key comes from libKeyFinder, built from pinned source and run as a separate program.* Extends ADR-0016, closes known issue K4, and records why Essentia was rejected.
2. *Tempo is measured by our own code, and half and double are always shown.*
3. *A measured value only fills a blank, and gives way to every other source.*

Also update section 13 of `TECHNICAL_ARCHITECTURE.md` and section 9 of `PRD.md`.

**R6. Give measured values the lowest priority.** For each of BPM and key separately:

- A track with any existing value gets no proposal, even if the measurement disagrees. A disagreement is not shown as a tag problem.
- A typed value, a lock or a duplicate copy's value comes first (ADR-0061).
- A declined value is not offered again for the same audio (ADR-0091). A later algorithm version that gives a different value may ask once more.

**R7. Use three levels of certainty, in words and not percentages.** The limits are settings of the algorithm version, not of the owner.

| Level | Tempo | Key |
|---|---|---|
| **Clear** | Strength at least 0.5, at least 60% of windows agree, and 95 to 135 BPM | Clarity at least 0.55, and our own estimate names the same key |
| **Check** | Same strength and agreement, but outside 95 to 135 BPM | Clarity at least 0.55, but our own estimate differs |
| **Unknown** | Anything else | Anything else, or silence |

On the generated set, "clear" tempo was right 181 times and wrong 4 times, all of them 60 BPM read as 120. No file without a beat or key passed. *Owner's choice:* only "clear" values may be approved in bulk. This is the cautious default.

**R8. Always show half and double.** Beside every tempo, show both alternatives and let the owner pick one, for example "87, or 174". Picking one is a typed value under ADR-0061. For key, show the relative key as "could also be". *Owner's choice:* a preferred range, such as 88 to 175, would settle most drum and bass. Leave it out at first; add it if the "check" list proves tedious.

**R9. Check against the owner's own tags before accepting the release.** On the NAS, measure up to 500 tracks that already have a BPM or key, write nothing, and report agreement. Suggested pass marks, based on the published figures: at least 85% of tempos within 4% allowing half or double, and at least 45% of keys exact. The tags may be wrong too, so a miss calls for a look, not an automatic failure.

**R10. Acceptance criteria for "Work out BPM and key from the audio".** These can be used as written.

*Running*

1. Analysis starts only when the owner asks, never after a scan. It takes the library reservation (ADR-0019), can be cancelled, and resumes without repeating finished tracks.
2. It covers only tracks with no BPM or no key, plus the optional check in R9. Before starting, it shows how many tracks that is, and an estimated time once 20 have been measured.
3. One FFmpeg process decodes to 11,025 Hz mono 16-bit. No other program opens the music file. The decoded audio reaches `keyfinder-cli` on standard input.
4. At most 6 minutes are analysed, taken from the middle of a longer track. Tracks under 30 seconds or over 20 minutes are "unknown", with the reason.
5. Each program call uses the existing time limit, 120 seconds by default. One track is analysed at a time by default, through the existing concurrency setting. Peak memory stays under 250 MB for one track, including a one-hour file. The prototype used 135 MB for 5 minutes and 402 MB for 10, so this limit needs checking at 6.

*Results*

6. Each result stores BPM to two decimals, half, double, strength, key, relative key, clarity, level, the part analysed, algorithm name and version, and the `keyfinder-cli` version. There is one current result per file revision.
7. A changed file or a new algorithm version makes a result out of date. Out-of-date results are measured again only when the owner next runs analysis.
8. Existing tags are never changed, replaced or marked wrong by a measurement.
9. A proposal is made only for a blank field, from a "clear" or "check" result, and shows the level and "measured from the audio".
10. No "check" value can be approved in bulk.

*Values*

11. Keys are shown in standard notation, with Camelot or Open Key beside them if the owner chooses. *Owner's choice:* Camelot shown, Open Key available.
12. **The tag always holds standard notation**, never Camelot or Open Key. The spellings are C, Db, D, Eb, E, F, F#, G, Ab, A, Bb, B and Cm, C#m, Dm, Ebm, Em, Fm, F#m, Gm, G#m, Am, Bbm, Bm.
13. A tempo within 0.05 of a whole number is proposed as that whole number. Otherwise MP3 and FLAC are offered two decimals. M4A is offered nothing, with ADR-0084's reason shown. *Owner's choice:* rounding for M4A is possible, but the cautious default is not to.

*States and failure*

14. The page tells apart: not measured, in progress, measured, unknown, failed and unavailable. An unknown result is never shown as zero or blank without a reason.
15. Without `keyfinder-cli`, tempo still works and key is "unavailable", with the reason. Without FFmpeg, both are unavailable. The rest of TrackLedger is unaffected, and a test proves it.
16. A file that cannot be decoded, runs out of time or gives unreadable output is "failed" with a reason, and the run continues. It is tried again only when the file or algorithm changes, or the owner asks.
17. The Overview's "Missing BPM or key" figure becomes a real count that opens the matching list.

*Release*

18. Every published image contains the programs, their source and licences, and `NOTICE` and the README name them. The release gate runs `keyfinder-cli` in the amd64 image on a generated file and checks the key.

**R11. Build outline.**

1. *DevOps and backend:* builder stage, source archives, `NOTICE`, and a `TRACKLEDGER_KEYFINDER_PATH` setting. The CLI has no version option and prints its usage for `-h`, so probe with `-h` and take the version from the build.
2. *Backend:* a pure module for tempo, clarity and levels, taking samples and returning a result.
3. *Backend:* one migration for a new `audio_analysis` table, already named in the architecture document. Keep it apart from `file_evidence`, which exists for duplicate matching. The architect reviews the schema.
4. *Backend:* an analysis job following the current engine's reservation, checkpoint and batching pattern.
5. *Backend:* proposals through the simulation, using `portable.py`, with the result and algorithm version in the evidence fingerprint (ADR-0029).
6. *Frontend:* the start control and progress, the values with level and alternatives, the notation preference, and the Overview count.
7. *Release:* R9 on the NAS, recording real time and memory per track in the decision record.

**R12. Tests use generated audio only, made in the test run.** Cover:

- tempos 60, 87.5, 127.98, 128, 140 and 174.5, checking that half or double is offered and that whole and decimal values are kept apart;
- all 24 keys, exactly, using scales, plus one detuned set;
- silence, noise, speech-like sound, random clicks, drums alone and sustained chords, each giving the right "unknown";
- files too short, too long, truncated and not audio;
- a missing program, a program that hangs, and one that prints nonsense;
- existing, typed, locked, declined and copied values each preventing a measured proposal;
- Camelot and Open Key for all 24 keys.

Skip the real `keyfinder-cli` tests with a clear message where it is not installed, but never in the release gate.
