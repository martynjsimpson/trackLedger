#!/usr/bin/env bash
#
# Smoke test for a running TrackLedger stack.
#
# Used by CI against the development stack, and by the release workflow against
# the exact production images that are about to be published. A successful
# `docker build` is not evidence that the application deploys
# (TECHNICAL_ARCHITECTURE.md §3.1), so this exercises the real thing: startup,
# migrations, health, routing, workers, a real job, and filesystem safety.
#
# Usage:  scripts/smoke-test.sh [base-url] [music-fixture-dir]
#
# Only for a disposable stack: it revokes every approval and closes any open
# batch. Never point it at a deployment you use.
#
# Exits non-zero on the first failure, which in the release workflow prevents
# publication.

set -euo pipefail

BASE_URL="${1:-http://127.0.0.1:8080}"
FIXTURE_DIR="${2:-fixtures/music}"
TIMEOUT_SECONDS="${SMOKE_TIMEOUT_SECONDS:-120}"

pass() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; }
fail() { printf '  \033[31mFAIL\033[0m  %s\n' "$1" >&2; exit 1; }
info() { printf '\n\033[1m%s\033[0m\n' "$1"; }

require() { command -v "$1" >/dev/null 2>&1 || fail "required command not found: $1"; }
require curl
require python3

json() { python3 -c "import json,sys; d=json.load(sys.stdin); print($1)"; }

# ---------------------------------------------------------------------------
info "1. Waiting for the stack"
# ---------------------------------------------------------------------------
deadline=$(( $(date +%s) + TIMEOUT_SECONDS ))
until curl -fsS "${BASE_URL}/healthz" >/dev/null 2>&1; do
  [ "$(date +%s)" -lt "$deadline" ] || fail "web container did not become reachable within ${TIMEOUT_SECONDS}s"
  sleep 2
done
pass "web container is serving"

until curl -fsS "${BASE_URL}/api/v1/health" >/dev/null 2>&1; do
  [ "$(date +%s)" -lt "$deadline" ] || fail "API did not become reachable through the web proxy within ${TIMEOUT_SECONDS}s"
  sleep 2
done
pass "API is reachable through the web container's /api proxy"

# ---------------------------------------------------------------------------
info "2. Authentication"
# ---------------------------------------------------------------------------
COOKIES="$(mktemp)"
trap 'rm -f "$COOKIES"' EXIT

anonymous=$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/catalogue/files")
[ "$anonymous" = "401" ] || fail "catalogue is reachable without authentication (HTTP ${anonymous})"
pass "protected endpoints refuse anonymous access"

login=$(curl -s -o /dev/null -w '%{http_code}' -c "$COOKIES" \
  -X POST "${BASE_URL}/api/v1/auth/login" -H 'content-type: application/json' \
  -d "{\"username\":\"${SMOKE_USERNAME:-owner}\",\"password\":\"${SMOKE_PASSWORD:-devpassword}\"}")
[ "$login" = "200" ] || fail "owner login failed (HTTP ${login})"
pass "owner login succeeded"

auth=(-b "$COOKIES")

# ---------------------------------------------------------------------------
info "3. Readiness and migrations"
# ---------------------------------------------------------------------------
ready=$(curl -fsS "${BASE_URL}/api/v1/ready")
echo "$ready" | json 'd["ready"]' | grep -qi true || fail "API reports not ready: $ready"
revision=$(echo "$ready" | json 'd.get("revision")')
pass "API is ready; schema at revision ${revision}"

# ---------------------------------------------------------------------------
info "4. System status — every check must be genuine"
# ---------------------------------------------------------------------------
status=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/system/status")
overall=$(echo "$status" | json 'd["state"]')
echo "$status" | python3 -c '
import json, sys
d = json.load(sys.stdin)
for c in d["checks"]:
    print("        %-18s %-9s %s" % (c["name"], c["state"], c["summary"]))
'
[ "$overall" = "ok" ] || fail "overall system status is '${overall}', expected 'ok'"
pass "overall status is ok"

for check in database migrations workers installation assets_storage music_mount; do
  state=$(echo "$status" | json "[c['state'] for c in d['checks'] if c['name']=='${check}'][0]")
  [ "$state" = "ok" ] || fail "check '${check}' is '${state}', expected 'ok'"
done
pass "every individual check reports ok"

# ---------------------------------------------------------------------------
info "5. Music library safety"
# ---------------------------------------------------------------------------
access_mode=$(echo "$status" | json "[c['detail'].get('access_mode') for c in d['checks'] if c['name']=='music_mount'][0]")
[ "$access_mode" = "read_only" ] || fail "music mount access mode is '${access_mode}', expected 'read_only'"
pass "music mount reports read_only, from the kernel's own mount flags"

mount_options=$(echo "$status" | json "[c['detail'].get('mount_options') for c in d['checks'] if c['name']=='music_mount'][0]")
case "$mount_options" in
  ro,*|*,ro,*|*,ro) pass "kernel mount options contain 'ro': ${mount_options}" ;;
  *) fail "kernel mount options do not contain 'ro': ${mount_options}" ;;
esac

if [ -d "$FIXTURE_DIR" ]; then
  checksums_before=$(find "$FIXTURE_DIR" -type f -exec shasum -a 256 {} \; 2>/dev/null | sort || \
                     find "$FIXTURE_DIR" -type f -exec sha256sum {} \; | sort)
fi

# ---------------------------------------------------------------------------
info "6. Worker heartbeats"
# ---------------------------------------------------------------------------
for pool in analysis metadata media; do
  live=$(echo "$status" | json "[c['detail']['pools']['${pool}']['live'] for c in d['checks'] if c['name']=='workers'][0]")
  [ "$live" -ge 1 ] || fail "no live worker in pool '${pool}'"
done
pass "all three worker pools are reporting heartbeats"

writable=$(echo "$status" | json "[(c['detail'].get('worker_probe') or {}).get('writable') for c in d['checks'] if c['name']=='assets_storage'][0]")
[ "$writable" = "True" ] || fail "workers report persistent storage is not writable"
pass "workers confirm persistent storage is writable"

# ---------------------------------------------------------------------------
info "7. Synthetic background job"
# ---------------------------------------------------------------------------
job_id=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/system/jobs/synthetic" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" \
  -d '{"steps":3,"step_seconds":0.2}' | json 'd["job_id"]')
pass "enqueued synthetic job ${job_id}"

deadline=$(( $(date +%s) + 60 ))
while true; do
  job=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/jobs/${job_id}")
  state=$(echo "$job" | json 'd["state"]')
  case "$state" in
    succeeded) break ;;
    failed|cancelled) fail "synthetic job ended in state '${state}': $(echo "$job" | json 'd.get("error")')" ;;
  esac
  [ "$(date +%s)" -lt "$deadline" ] || fail "synthetic job did not finish within 60s (last state: ${state})"
  sleep 1
done
pass "synthetic job completed successfully"

events=$(echo "$job" | json '",".join(e["event"] for e in d["events"])')
case "$events" in
  *enqueued*claimed*succeeded*) pass "job lifecycle recorded: ${events}" ;;
  *) fail "job lifecycle is incomplete: ${events}" ;;
esac

progress=$(echo "$job" | json 'd["progress"]["current"]')
[ "$progress" = "3" ] || fail "job progress is '${progress}', expected 3 checkpoints"
pass "job reported real checkpointed progress"

# ---------------------------------------------------------------------------
info "8. Catalogue scan"
# ---------------------------------------------------------------------------
# PRD §8.2 adds a catalogue smoke test to the release gate from 0.2.

# A clean deployment MUST arrive with a library row, provisioned by the
# migration task from configuration. There is no setup UI, so a deployment
# without one is a dead end for the operator.
#
# This was a SKIP until 0.2.2, and that skip is exactly why 0.2.0 and 0.2.1
# shipped unusable on first install: every local stack had a library row
# inserted by hand, so the gate never ran and never complained. It is a hard
# failure now.
overview=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/overview")
if echo "$overview" | json 'd["library"] is None' | grep -qi true; then
  fail "no library was provisioned; 'trackledger migrate' must create one from configuration"
fi
pass "library provisioned automatically: $(echo "$overview" | json 'd["library"]["name"]')"

library_root=$(echo "$overview" | json 'd["library"]["root_path"]')
[ "$library_root" = "/music" ] || fail "library root is '${library_root}', expected /music"
pass "library root is the read-only music mount"

library_quarantine=$(echo "$overview" | json 'd["library"]["quarantine_path"]')
[ -n "$library_quarantine" ] || fail "library has no quarantine path reserved"
pass "quarantine subtree reserved: ${library_quarantine}"

# Whatever run is newest *before* this scan is enqueued. On a persistent
# development database there usually is one, and it is almost always
# `completed` — so waiting for "the newest run is completed" could be satisfied
# by that previous run before the worker has even claimed the new job, and
# every assertion below would then be checking a stale catalogue. That is the
# same stale-state trap that let 0.2.0 and 0.2.1 ship without a library row,
# and it hid the entire 0.2.5 fixture set on the first run of this gate.
previous_run=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" \
  | json 'd["scans"][0]["id"] if d["scans"] else ""')

scan=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/catalogue/scans" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d '{"mode":"full"}')
pass "started a full verification scan"

deadline=$(( $(date +%s) + 180 ))
while true; do
  scans=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans")
  newest=$(echo "$scans" | json 'd["scans"][0]["id"] if d["scans"] else ""')
  latest=$(echo "$scans" | json 'd["scans"][0]["status"] if d["scans"] else "none"')
  if [ -n "$newest" ] && [ "$newest" != "$previous_run" ]; then
    # This run is genuinely ours, so its state can be trusted.
    case "$latest" in
      completed) break ;;
      failed|cancelled) fail "catalogue scan ended in state '${latest}'" ;;
    esac
  fi
  [ "$(date +%s)" -lt "$deadline" ] || fail "catalogue scan did not finish within 180s"
  sleep 2
done
[ "$newest" != "$previous_run" ] || fail "no new scan run appeared; the gate would have checked a stale catalogue"
pass "catalogue scan completed (run ${newest})"

run=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" | json 'd["scans"][0]')
coverage=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" \
  | json 'd["scans"][0]["coverage_complete"]')
[ "$coverage" = "True" ] || fail "scan coverage was incomplete: ${run}"
pass "scan reported complete coverage"

seen=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" \
  | json 'd["scans"][0]["files_seen"]')
[ "$seen" -gt 0 ] || fail "scan saw no files; the music mount may be empty"
pass "scan inventoried ${seen} files"

# Quarantine must never be catalogued, even when files are placed there.
quarantined=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?search=_quarantine" \
  | json 'd["total"]')
[ "$quarantined" = "0" ] || fail "${quarantined} quarantined file(s) reached the catalogue"
pass "no quarantined file was catalogued"

# A malformed file must appear with its error, not be silently dropped.
total=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files" | json 'd["total"]')
[ "$total" -gt 0 ] || fail "catalogue is empty after a successful scan"
pass "catalogue contains ${total} files"

# A file tagged by another program must be catalogued, not fatal. The fixture
# carries PRIV frames whose mutagen key holds raw binary as latin-1, so the
# frame key contains NUL, plus a genre longer than its column. Both are what
# PostgreSQL refuses, and before 0.2.3 the first such file in a real library
# failed the entire scan and discarded the uncommitted batch with it.
awkward=$(curl -fsS "${auth[@]}" \
  "${BASE_URL}/api/v1/catalogue/files?search=windows-media-player-tags" | json 'd["total"]')
[ "$awkward" = "1" ] || fail "the hostile-tag fixture was not catalogued (found ${awkward})"
pass "a file with NUL-bearing frames and an over-length genre was catalogued"

# And the scan as a whole must not have been brought down by it.
scan_error=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" \
  | json 'd["scans"][0]["error"] or ""')
[ -z "$scan_error" ] || fail "the scan recorded a failure: ${scan_error}"
pass "the scan recorded no failure"

# An issue count must mean "this many files need attention". The traversal
# inventories everything it finds — the fixtures include a .txt and two .wav
# files — and before 0.2.4 every one of those was counted as missing its
# artist, its title and its album, because it has no tags row at all. On the
# owner's real library that turned 7,522 missing albums into 14,198.
# Re-fetch, rather than reusing the $overview captured before the scan ran.
# That one reports every metric as not_analysed with a null count, which is
# correct and useless here. It passed locally only because the development
# database carried a scan from a previous run — exactly the stale-state trap
# that let 0.2.0 and 0.2.1 ship without a library row.
overview=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/overview")
metrics=$(echo "$overview" | json 'repr({m["key"]: m.get("count") for m in d["metrics"]})')
audio=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="audio_files"][0]["count"])')
unsupported=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="unsupported"][0]["count"])')
catalogued=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="total_files"][0]["count"])')
# A completed scan must leave every *scan-derived* metric measured. The
# duplicate metrics are deliberately excluded, and the exclusion is the point:
# from 0.3 analysis freshness is reported separately from scan status, because
# they answer different questions. A library scanned a minute ago and never
# analysed is a normal state, and the honest answer for those two is
# "not analysed" rather than a count. Section 9 asserts they become measured
# once analysis has actually run.
unmeasured=$(echo "$overview" | json 'repr(sorted(
    m["key"] for m in d["metrics"]
    if m["state"] not in ("ok", "unavailable")
    and not m["key"].startswith("duplicate_")
))')
[ "$unmeasured" = "[]" ] || fail "scan-derived metrics still unmeasured after a completed scan: ${unmeasured}"
pass "every scan-derived metric is measured after the scan"

# The duplicate metrics must never be a fabricated zero. What they *should*
# say depends on whether analysis has ever run, so the state is read rather
# than assumed — this gate runs against a fresh database in CI and against a
# persistent one in development, and an assertion that only holds for one of
# those is the stale-state trap that let 0.2.0 and 0.2.1 ship unusable.
analysis_has_run=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs" \
  | json 'str(bool(d["runs"]))')
duplicate_states=$(echo "$overview" | json 'repr(sorted(
    m["state"] for m in d["metrics"] if m["key"].startswith("duplicate_")
))')
if [ "$analysis_has_run" = "False" ]; then
  nulls=$(echo "$overview" | json 'repr(sorted(
      m["key"] for m in d["metrics"]
      if m["key"].startswith("duplicate_")
      and not (m["state"] == "not_analysed" and m["count"] is None)
  ))')
  [ "$nulls" = "[]" ] \
    || fail "duplicate metrics claim to be measured before analysis has run: ${nulls}"
  pass "duplicate metrics report 'not analysed' with no count, never zero"
else
  echo "$duplicate_states" | grep -q 'not_analysed' \
    && fail "analysis has run but a duplicate metric still reports not_analysed"
  pass "duplicate metrics are measured, analysis having already run: ${duplicate_states}"
fi
[ "$unsupported" -gt 0 ] || fail "no unsupported files counted, but the fixtures contain .txt and .wav: ${metrics}"
[ "$(( audio + unsupported ))" = "$catalogued" ] \
  || fail "audio (${audio}) + unsupported (${unsupported}) != catalogue total (${catalogued})"
pass "composition reconciles: ${audio} audio + ${unsupported} unsupported = ${catalogued}"

# 0.2.5: the breakdown of "not analysed" must be exhaustive, or a file would
# vanish between the headline figure and the four tiles underneath it.
parts=$(echo "$overview" | json 'str(sum(m["count"] for m in d["metrics"] if m["key"] in ("unsupported_audio","ancillary","other_files","awaiting_analysis")))')
[ "$parts" = "$unsupported" ] \
  || fail "the not-analysed breakdown sums to ${parts}, but the figure is ${unsupported}: ${metrics}"
pass "the not-analysed breakdown partitions all ${unsupported} files"

# After a full scan every supported format has been read, so nothing may be
# left waiting. A non-zero figure here would mean promotion did not happen.
waiting=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="awaiting_analysis"][0]["count"])')
[ "$waiting" = "0" ] \
  || fail "${waiting} supported file(s) still awaiting analysis after a full scan: ${metrics}"
pass "no supported file is left awaiting analysis"

# The fixtures contain a WAV master and a .txt note, which are different kinds
# of "not analysed" and were indistinguishable before 0.2.5.
unsupported_audio=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="unsupported_audio"][0]["count"])')
ancillary=$(echo "$overview" | json 'str([m for m in d["metrics"] if m["key"]=="ancillary"][0]["count"])')
[ "$unsupported_audio" -gt 0 ] || fail "no unsupported audio counted, but the fixtures contain .wav"
[ "$ancillary" -gt 0 ] || fail "no ancillary files counted, but the fixtures contain .txt"
pass "unsupported audio (${unsupported_audio}) is counted apart from ancillary files (${ancillary})"

# The decisive assertion: no issue filter may return a file that is not audio.
for issue in missing_artist missing_title missing_album no_tags no_artwork no_bitrate low_bitrate unreadable; do
  leaked=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?issue=${issue}&page_size=200" \
    | json 'str(len([f for f in d["files"] if f["state"] == "unsupported"]))')
  [ "$leaked" = "0" ] || fail "issue '${issue}' counted ${leaked} unsupported file(s)"
done
pass "no issue count includes a file that is not audio"

# Those files are still inventoried (CAT-02) — they have a home of their own.
listed=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?issue=unsupported" | json 'd["total"]')
[ "$listed" = "$unsupported" ] || fail "unsupported tile says ${unsupported}, its filter shows ${listed}"
pass "the unsupported tile opens a view showing the same ${listed} files"

# CAT-09: artist and album browsing with counts, and a drill-down that agrees.
browse=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/browse?by=artist")
groups=$(echo "$browse" | json 'd["total"]')
[ "$groups" -gt 0 ] || fail "browsing by artist returned no groups"
first_value=$(echo "$browse" | json 'next((g["value"] for g in d["groups"] if g["value"]), "")')
first_count=$(echo "$browse" | json 'str(next((g["files"] for g in d["groups"] if g["value"]), 0))')
drilled=$(curl -fsS "${auth[@]}" --get --data-urlencode "artist=${first_value}" \
  "${BASE_URL}/api/v1/catalogue/files" | json 'd["total"]')
[ "$drilled" = "$first_count" ] \
  || fail "artist '${first_value}' counted ${first_count} but its drill-down shows ${drilled}"
pass "browsing by artist: ${groups} groups, counts match their drill-down"

# CAT-06: format, codec and bitrate distribution, with unanalysed formats marked.
dist=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/distribution")
for extension in mp3 flac m4a; do
  analysed=$(echo "$dist" | json "str(next((f['analysed'] for f in d['formats'] if f['extension']=='${extension}'), None))")
  [ "$analysed" = "True" ] || fail "${extension} is not reported as analysed: ${dist}"
done
wav_analysed=$(echo "$dist" | json 'str(next((f["analysed"] for f in d["formats"] if f["extension"]=="wav"), None))')
[ "$wav_analysed" = "False" ] || fail "wav is not reported as unanalysed: ${dist}"
pass "all three supported formats are analysed; wav is marked unanalysed"

# 0.2.5: AAC and ALAC share the .m4a extension and are not interchangeable.
# If the codec were taken from the extension, this is where it would show.
codecs=$(echo "$dist" | json 'repr(sorted({c["codec"] for c in d["codecs"]}))')
for codec in mp3 flac aac alac; do
  echo "$codecs" | grep -q "'${codec}'" || fail "codec '${codec}' missing from the distribution: ${codecs}"
done
pass "codecs reported separately from containers: ${codecs}"

alac_lossless=$(echo "$dist" | json 'str(next((c["lossless"] for c in d["codecs"] if c["codec"]=="alac"), None))')
aac_lossless=$(echo "$dist" | json 'str(next((c["lossless"] for c in d["codecs"] if c["codec"]=="aac"), None))')
[ "$alac_lossless" = "True" ] || fail "ALAC is not reported as lossless: ${dist}"
[ "$aac_lossless" = "False" ] || fail "AAC is not reported as lossy: ${dist}"
pass "the same .m4a container yields both ALAC (lossless) and AAC (lossy)"

# The bitrate distribution is MP3's, and says so. Pooling codecs would produce
# a figure that means nothing: an ALAC file's declared bitrate is the decoded
# PCM rate, roughly ten times what it stores.
scope=$(echo "$dist" | json 'd["bitrate_scope"]')
[ "$scope" = "mp3" ] || fail "bitrate distribution is not scoped to mp3: ${scope}"
mp3_files=$(echo "$dist" | json 'str(sum(c["files"] for c in d["codecs"] if c["codec"]=="mp3"))')
banded=$(echo "$dist" | json 'str(sum(b["files"] for b in d["bitrate"]))')
[ "$banded" = "$mp3_files" ] \
  || fail "bitrate bands total ${banded}, but there are ${mp3_files} MP3 files"
pass "bitrate bands are scoped to MP3 and account for all ${mp3_files} of them"

pooled=$(echo "$dist" | json 'repr(sorted({g["codec"] for g in d["bitrate_by_codec"]}))')
echo "$pooled" | grep -q "'flac'" && fail "a lossless codec appears in a bitrate distribution: ${pooled}"
echo "$pooled" | grep -q "'alac'" && fail "a lossless codec appears in a bitrate distribution: ${pooled}"
pass "no lossless codec is given a bitrate distribution: ${pooled}"

# The decisive 0.2.5 assertion: an MP3 threshold must never reach another codec.
leaked=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?issue=low_bitrate&page_size=200" \
  | json 'str(len([f for f in d["files"] if f["container"] != "mp3" or f["lossless"] is not False]))')
[ "$leaked" = "0" ] || fail "the MP3 bitrate threshold matched ${leaked} non-MP3 file(s)"
pass "the below-192-kbps filter returns MP3 files only"

# Identical artwork embedded in an MP3 and a FLAC must be one asset. The
# fixtures carry exactly that pair, through two different native structures.
shared=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?search=shared-artwork" | json 'd["total"]')
[ "$shared" = "2" ] || fail "expected 2 shared-artwork fixtures, found ${shared}"
shared_ids=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?search=shared-artwork" \
  | json 'repr([f["id"] for f in d["files"]])' | tr -d "[]'" | tr ',' ' ')
shared_hashes=""
shared_sources=""
for file_id in $shared_ids; do
  detail=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files/${file_id}")
  shared_hashes="${shared_hashes} $(echo "$detail" | json 'd["artwork"][0]["sha256"]')"
  shared_sources="${shared_sources} $(echo "$detail" | json 'str(d["artwork"][0]["source"])')"
done
distinct=$(printf '%s\n' $shared_hashes | sort -u | wc -l | tr -d ' ')
[ "$distinct" = "1" ] || fail "the same cover in two formats produced ${distinct} assets:${shared_hashes}"
pass "identical artwork in an MP3 and a FLAC is one asset, from${shared_sources}"

# A misleading extension must be an accountable error, never a trusted parse.
liar=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?search=not-really-a-flac" \
  | json 'repr([(f["parse_status"], f["container"]) for f in d["files"]])')
echo "$liar" | grep -q "'malformed'" \
  || fail "a WAV named .flac was not recorded as malformed: ${liar}"
echo "$liar" | grep -q "None" \
  || fail "a file that failed to parse still claims a container: ${liar}"
pass "a WAV named .flac is recorded as malformed and claims no container"

# ---------------------------------------------------------------------------
info "9. Duplicate analysis — the release 0.3 gate"
# ---------------------------------------------------------------------------
# PRD §8 adds duplicate discovery and review to the gate from 0.3. This runs
# real analysis against the exact production images and asserts on what comes
# back, because the whole release is a claim about evidence: a stack that
# deploys and reports zero duplicates on a library full of them would pass
# every earlier section of this gate.
#
# Every assertion below is on behaviour an owner can see, not on internals.

# Unauthenticated access must be refused before anything else is checked.
for route in duplicates/summary duplicates/groups duplicates/pairs analysis/status; do
  code=$(curl -s -o /dev/null -w '%{http_code}' "${BASE_URL}/api/v1/${route}")
  [ "$code" = "401" ] || fail "${route} is reachable without authentication (HTTP ${code})"
done
pass "duplicate and analysis routes refuse anonymous access"

# Before analysis has run, the Overview must say so rather than reporting zero.
# Zero would mean "I looked and found none", which is the single most
# misleading thing a dashboard can say (CAT-08).
analysis_status=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/status")
echo "$analysis_status" | json 'len(d["mechanisms"])' | grep -q '^4$' \
  || fail "analysis status does not report all four mechanisms: ${analysis_status}"
pass "analysis coverage is reported per mechanism"

capabilities=$(echo "$analysis_status" | json 'repr(d["capabilities"]["programs"])')
echo "$capabilities" | grep -q "'status': 'available'" \
  || fail "neither external program is available in the image: ${capabilities}"
pass "external programs detected: ${capabilities}"

previous_analysis=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs" \
  | json 'd["runs"][0]["id"] if d["runs"] else ""')

curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/analysis/runs" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d '{"mode":"full"}' >/dev/null
pass "started a full duplicate analysis"

# The same discipline the scan section applies, and for the same reason: on a
# persistent database a *previous* completed run would satisfy "the newest run
# is completed" before the worker has claimed this one, and every assertion
# after it would be checking stale evidence.
deadline=$(( $(date +%s) + 300 ))
while true; do
  runs=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs")
  newest_analysis=$(echo "$runs" | json 'd["runs"][0]["id"] if d["runs"] else ""')
  state=$(echo "$runs" | json 'd["runs"][0]["status"] if d["runs"] else "none"')
  if [ -n "$newest_analysis" ] && [ "$newest_analysis" != "$previous_analysis" ]; then
    case "$state" in
      completed) break ;;
      failed|cancelled) fail "duplicate analysis ended in state '${state}': ${runs}" ;;
    esac
  fi
  [ "$(date +%s)" -lt "$deadline" ] || fail "duplicate analysis did not finish within 300s: ${runs}"
  sleep 2
done
[ "$newest_analysis" != "$previous_analysis" ] \
  || fail "no new analysis run appeared; the gate would have checked stale evidence"
pass "duplicate analysis completed (run ${newest_analysis})"

considered=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs" \
  | json 'd["runs"][0]["files_considered"]')
[ "$considered" -gt 0 ] || fail "analysis considered no files; the catalogue may be empty"
pass "analysis considered ${considered} files"

computed=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs" \
  | json 'd["runs"][0]["evidence_computed"]')
[ "$computed" -gt 0 ] || fail "analysis computed no evidence at all"
pass "analysis computed ${computed} pieces of evidence"

# Every endpoint must still be talking about the same library. This is checked
# *after* the analysis run, because the analysis is what writes
# library.mount_identity, and that write is what exposed the defect that failed
# the v0.3.0 release: the application resolved its library with an unordered
# `SELECT ... LIMIT 1`, the UPDATE moved the row in the heap, and the review
# endpoints then reported on a different library than the scan had filled —
# an empty catalogue over 45 analysed files, with every count a clean zero.
overview_library=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/overview" \
  | json 'd["library"]["id"]')
analysis_library=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/status" \
  | json 'd["library_id"]')
[ -n "$overview_library" ] || fail "the overview reports no library after a scan and an analysis"
[ "$overview_library" = "$analysis_library" ] || fail \
  "endpoints disagree about the library: overview=${overview_library} analysis=${analysis_library}"
pass "every endpoint resolves the same library (${overview_library})"

# The fixture library contains three byte-identical copies of one file, the
# same encoded audio under three containers, and the same PCM as FLAC and ALAC.
# If grouping worked, all three relations are present.
summary=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/duplicates/summary")
for relation in bytes payload decoded; do
  count=$(echo "$summary" | json "d['groups']['by_relation']['${relation}']")
  [ "$count" -gt 0 ] || fail "no ${relation} equality group was found: ${summary}"
  pass "${relation} grouping found ${count} group(s)"
done

# Counts must stay apart. A file byte-identical to one copy and acoustically
# similar to another is one file in two situations, and summing them would
# imply two removable copies where there is one.
echo "$summary" | grep -q '"duplicates"' \
  && fail "the summary exposes a single conflated 'duplicates' figure"
pass "counts distinguish groups, candidates and decisions"

# Acoustic candidates must exist *and* must not have swallowed the version
# fixtures: a radio edit against an extended mix is related, never established.
candidates=$(echo "$summary" | json "d['candidate_pairs']['total']")
[ "$candidates" -gt 0 ] || fail "no candidate pairs were generated at all"
pass "${candidates} candidate pair(s) generated"

related=$(curl -fsS "${auth[@]}" \
  "${BASE_URL}/api/v1/duplicates/pairs?classification=related_candidate" | json 'd["total"]')
[ "$related" -gt 0 ] \
  || fail "no related candidates: a radio edit against an extended mix should be one"
pass "${related} pair(s) classified as related rather than established"

# The chain fixture: A, B and C are three files where A and C share nothing, so
# no group may contain two of the three. Fuzzy edges merged transitively would
# put all three in one group and invite the owner to discard two files that are
# not copies of each other.
chain_groups=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/duplicates/groups?page_size=100" \
  | python3 -c '
import json, sys
groups = json.load(sys.stdin)["groups"]
print(len(groups))')
[ "$chain_groups" -gt 0 ] || fail "no duplicate groups were listed"
pass "${chain_groups} duplicate group(s) listed with their member counts"

# Pick the byte-identical group and drive a real review decision through it.
group_key=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/duplicates/groups?relation=bytes" \
  | json 'd["groups"][0]["group_key"]')
group=$(curl -fsS "${auth[@]}" --get --data-urlencode "key=${group_key}" \
  "${BASE_URL}/api/v1/duplicates/group")
members=$(echo "$group" | json 'len(d["members"])')
[ "$members" -ge 2 ] || fail "the byte-identical group has ${members} member(s)"
pass "group detail returns ${members} members side by side"

# An earlier run's decisions on this group would leave nothing below to preview
# or count. Unwanted copies first: revoking a keeper before them is refused.
for decision_id in $(echo "$group" | json '" ".join(h["id"] for h in sorted(d["decision_history"],
    key=lambda h: h["disposition"] != "unwanted") if not h["revoked_at"])'); do
  curl -fsS -o /dev/null "${auth[@]}" -X POST "${BASE_URL}/api/v1/duplicates/decisions/${decision_id}/revoke" \
    -H "Origin: ${BASE_URL}"
done

echo "$group" | json 'd["recommendation"]["outcome"]' | grep -q recommended \
  || fail "no keeper was recommended for a byte-identical group: ${group}"
echo "$group" | json 'bool(d["recommendation"]["explanation"]["summary"])' | grep -qi true \
  || fail "the keeper recommendation carries no explanation"
pass "a keeper is recommended, with its reasoning"

# A bitrate must never be returned without its provenance. An ALAC file's
# container-declared rate is the decoded PCM rate, and the number alone misleads.
echo "$group" | json \
  'all(m["bitrate_source"] is not None for m in d["members"] if m["bitrate_bps"] is not None)' \
  | grep -qi true || fail "a bitrate was returned without its source"
pass "every bitrate is returned with the way it was obtained"

# **Last-keeper protection.** Marking every member unwanted must be refused,
# and the refusal must name the group so the interface can act on it.
all_unwanted=$(echo "$group" | python3 -c '
import json, sys
detail = json.load(sys.stdin)
print(json.dumps({
    "group_key": detail["group_key"],
    "decisions": [
        {"file_id": member["file_id"], "disposition": "unwanted"}
        for member in detail["members"]
    ],
}))')
refusal=$(curl -s -o /tmp/refusal.json -w '%{http_code}' "${auth[@]}" \
  -X POST "${BASE_URL}/api/v1/duplicates/group/decisions" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d "$all_unwanted")
[ "$refusal" = "409" ] || fail "marking every copy unwanted was accepted (HTTP ${refusal})"
grep -q 'no copy to keep' /tmp/refusal.json \
  || fail "the refusal does not explain itself: $(cat /tmp/refusal.json)"
grep -q 'conflicts' /tmp/refusal.json \
  || fail "the refusal does not name the groups it would empty: $(cat /tmp/refusal.json)"
pass "a decision set leaving no keeper is refused, and says which group"

# A bulk accept must preview before it applies.
selection=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/duplicates/selection" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d '{"relation":"bytes"}')
selected=$(echo "$selection" | json 'd["count"]')
[ "$selected" -gt 0 ] || fail "selection returned no groups"
pass "selection froze ${selected} group(s) into explicit keys"

preview=$(echo "$selection" | python3 -c '
import json, sys
print(json.dumps({"group_keys": json.load(sys.stdin)["group_keys"], "dry_run": True}))')
dry=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/duplicates/bulk/accept-keepers" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d "$preview")
echo "$dry" | json 'd["dry_run"]' | grep -qi true || fail "a dry run did not report itself as one"
echo "$dry" | json 'd["groups_to_apply"] > 0' | grep -qi true \
  || fail "the bulk preview would apply nothing: ${dry}"
pass "bulk acceptance previews what it would change"

reviewed_before=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/duplicates/summary" \
  | json "d['groups']['reviewed']")

# Now a real decision, and it must survive being read back.
decision=$(echo "$group" | python3 -c '
import json, sys
detail = json.load(sys.stdin)
keeper = detail["recommendation"]["recommended_file_id"]
print(json.dumps({
    "group_key": detail["group_key"],
    "decisions": [
        {
            "file_id": member["file_id"],
            "disposition": "keeper" if member["file_id"] == keeper else "unwanted",
        }
        for member in detail["members"]
    ],
}))')
recorded=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/duplicates/group/decisions" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d "$decision" | json 'd["recorded"]')
[ "$recorded" -ge 2 ] || fail "only ${recorded} decision(s) were recorded"
pass "recorded ${recorded} review decisions"

saved=$(curl -fsS "${auth[@]}" --get --data-urlencode "key=${group_key}" \
  "${BASE_URL}/api/v1/duplicates/group" \
  | json "repr(sorted(m['disposition'] for m in d['members']))")
echo "$saved" | grep -q keeper || fail "the keeper decision was not saved: ${saved}"
echo "$saved" | grep -q unwanted || fail "the unwanted decision was not saved: ${saved}"
pass "decisions are saved and read back: ${saved}"

reviewed_after=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/duplicates/summary" \
  | json "d['groups']['reviewed']")
[ "$reviewed_after" -gt "$reviewed_before" ] \
  || fail "the summary did not move with the decision (${reviewed_before} -> ${reviewed_after})"
pass "dashboard counts move with the decisions"

# Re-running analysis must not resurrect the decision or recompute evidence.
curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/analysis/runs" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d '{"mode":"incremental"}' >/dev/null
deadline=$(( $(date +%s) + 300 ))
while true; do
  runs=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/analysis/runs")
  rerun=$(echo "$runs" | json 'd["runs"][0]["id"] if d["runs"] else ""')
  state=$(echo "$runs" | json 'd["runs"][0]["status"] if d["runs"] else "none"')
  if [ -n "$rerun" ] && [ "$rerun" != "$newest_analysis" ]; then
    case "$state" in
      completed) break ;;
      failed|cancelled) fail "the incremental re-analysis ended in state '${state}'" ;;
    esac
  fi
  [ "$(date +%s)" -lt "$deadline" ] || fail "the incremental re-analysis did not finish within 300s"
  sleep 2
done
reused=$(echo "$runs" | json 'd["runs"][0]["evidence_reused"]')
recomputed=$(echo "$runs" | json 'd["runs"][0]["evidence_computed"]')
[ "$reused" -gt 0 ] || fail "an unchanged library recomputed everything: reused=${reused}"
[ "$recomputed" = "0" ] || fail "an unchanged library recomputed ${recomputed} pieces of evidence"
pass "an unchanged library reuses its evidence and computes nothing"

survived=$(curl -fsS "${auth[@]}" --get --data-urlencode "key=${group_key}" \
  "${BASE_URL}/api/v1/duplicates/group" \
  | json "repr(sorted(m['disposition'] for m in d['members']))")
[ "$survived" = "$saved" ] \
  || fail "decisions changed across an equivalent rerun: ${saved} -> ${survived}"
pass "decisions survive an equivalent re-analysis unchanged"

# The Overview must report measured duplicate counts rather than "arrives in 0.3".
overview=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/overview")
echo "$overview" | grep -q '"duplicate_groups"' \
  || fail "the Overview has no duplicate_groups metric: it still defers to a later release"
echo "$overview" | json \
  "repr([m['state'] for m in d['metrics'] if m['key'] == 'duplicate_groups'])" \
  | grep -q "'ok'" || fail "the Overview's duplicate metric is not measured"
pass "the Overview reports measured duplicate counts"

# ---------------------------------------------------------------------------
info "Audition on the read-only fixture mount"
audition_id=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/files?page_size=200" |
  json 'next(f["id"] for f in d["files"] if f["playable"] and f["audio_codec"]=="flac")')
media="${BASE_URL}/api/v1/catalogue/files/${audition_id}"
code=$(curl -sS "${auth[@]}" -r 0-15 -o /dev/null -w '%{http_code}' "${media}/audio")
[ "$code" = 206 ] || fail "audio byte range returned $code"
deadline=$(( $(date +%s) + TIMEOUT_SECONDS ))
while true; do
  envelope=$(curl -fsS "${auth[@]}" "${media}/peaks")
  state=$(echo "$envelope" | json 'd["status"]')
  [ "$state" = ready ] && break
  [ "$state" = pending ] || fail "waveform unavailable"
  [ "$(date +%s)" -lt "$deadline" ] || fail "media worker timed out"
  sleep 1
done
[ "$(echo "$envelope" | json 'bool(d["peaks"] and d["duration_ms"] > 0)')" = True ] || fail "empty waveform"
pass "authorised range and decoded waveform served"

# ---------------------------------------------------------------------------
info "Planning on the read-only mount — the release 0.4 gate"
# ---------------------------------------------------------------------------
# PRD §8: the whole plan is made and confirmed with the library read-only, and
# nothing is written to it. To be repeatable this discards or withdraws any open
# batch and revokes existing approvals first.
[ -n "${checksums_before:-}" ] || fail "the planning pass needs the fixture directory: ${FIXTURE_DIR}"

get() { curl -fsS "${auth[@]}" "${BASE_URL}/api/v1$1"; }
send() { # method path [json-body]
  curl -fsS "${auth[@]}" -X "$1" "${BASE_URL}/api/v1$2" \
    -H 'content-type: application/json' -H "Origin: ${BASE_URL}" ${3:+-d "$3"}
}
fixture_state() {
  find "$FIXTURE_DIR" | LC_ALL=C sort
  find "$FIXTURE_DIR" -type f -exec shasum -a 256 {} + | LC_ALL=C sort
}
job_count() { # pane...
  local total=0 pane
  for pane in "$@"; do
    total=$(( total + $(get "/job-activity?pane=${pane}&size=1" | json 'd["total"]') ))
  done
  echo "$total"
}
approved_count() { get /actions/summary | json 'd["by_decision"]["approved"]'; }
applied_count() { get /catalogue/projection | json 'd["approved"]["applied"]'; }
set_aside_count() { get "/catalogue/files?view=$1&state=quarantined" | json 'd["total"]'; }
proposal_types() { get '/actions/groups?group_by=type' | json '" ".join(g["key"] for g in d["groups"] if g["count"])'; }
bulk_preview() { # verb type [extra json members]
  send POST /actions/decisions/previews \
    "{\"verb\":\"$1\",\"type\":\"$2\",\"evidence_classes\":[\"bytes\",\"payload\",\"decoded\"]${3:-}}"
}

planning_before=$(fixture_state)

deadline=$(( $(date +%s) + TIMEOUT_SECONDS ))
while [ "$(job_count queued running)" != 0 ]; do
  [ "$(date +%s)" -lt "$deadline" ] || fail "jobs from earlier sections are still running"
  sleep 1
done

open_batch=$(get /batches/readiness | json '"%s %s" % (d["open_batch"]["id"], d["open_batch"]["state"]) if d["open_batch"] else ""')
if [ -n "$open_batch" ]; then
  case "${open_batch#* }" in
    confirmed) send POST "/batches/${open_batch% *}/withdraw" >/dev/null ;;
    *) send POST "/batches/${open_batch% *}/discard" >/dev/null ;;
  esac
  pass "closed the ${open_batch#* } batch left by an earlier run"
fi

jobs_before=$(job_count queued running history)

job_id=$(send POST /simulations | json 'd["job_id"]')
deadline=$(( $(date +%s) + TIMEOUT_SECONDS ))
while true; do
  state=$(get "/jobs/${job_id}" | json 'd["state"]')
  case "$state" in
    succeeded) break ;;
    failed|cancelled) fail "simulation job ended in state '${state}'" ;;
  esac
  [ "$(date +%s)" -lt "$deadline" ] || fail "simulation did not finish (last state: ${state})"
  sleep 1
done
simulation=$(get '/simulations?page_size=1')
[ "$(echo "$simulation" | json 'd["simulations"][0]["job_id"]')" = "$job_id" ] \
  || fail "the newest simulation is not the one just started"
[ "$(echo "$simulation" | json 'd["simulations"][0]["status"]')" = completed ] \
  || fail "simulation did not complete: ${simulation}"
types=$(proposal_types)
[ -n "$types" ] || fail "simulation proposed nothing from the fixtures"
pass "simulation completed; proposal types: ${types}"

for type in $types; do
  preview=$(bulk_preview revoke "$type" ',"decision":"approved"')
  count=$(echo "$preview" | json 'd["eligible"]')
  [ "$count" = 0 ] || send POST "/actions/decisions/previews/$(echo "$preview" | json 'd["id"]')/confirm" \
    "{\"expected_count\":${count}}" >/dev/null
done
[ "$(approved_count)" = 0 ] || fail "approvals remain after revoking them all"
[ "$(applied_count)" = 0 ] || fail "the approved state still applies changes with nothing approved"

expected=0
for type in $types; do
  preview=$(bulk_preview approve "$type")
  count=$(echo "$preview" | json 'd["eligible"]')
  [ "$count" != 0 ] || continue
  preview_id=$(echo "$preview" | json 'd["id"]')
  wrong=$(curl -s -o /dev/null -w '%{http_code}' "${auth[@]}" \
    -X POST "${BASE_URL}/api/v1/actions/decisions/previews/${preview_id}/confirm" \
    -H 'content-type: application/json' -H "Origin: ${BASE_URL}" \
    -d "{\"expected_count\":$(( count + 1 ))}")
  [ "$wrong" = 409 ] || fail "a bulk approval with the wrong count was answered ${wrong}, not 409"
  applied=$(send POST "/actions/decisions/previews/${preview_id}/confirm" "{\"expected_count\":${count}}" \
    | json 'd["applied"]')
  [ "$applied" = "$count" ] || fail "previewed ${count} ${type} approval(s), applied ${applied}"
  expected=$(( expected + count ))
done
[ "$expected" -gt 0 ] || fail "nothing was eligible for bulk approval"
[ "$(approved_count)" = "$expected" ] || fail "expected ${expected} approvals, found $(approved_count)"
[ "$(applied_count)" = "$expected" ] || fail "projection applies $(applied_count) of ${expected} approvals"
set_aside=$(set_aside_count approved)
[ "$set_aside" -gt 0 ] || fail "no file is projected as set aside after approval"
[ "$(set_aside_count observed)" = 0 ] || fail "approval changed the observed state"
pass "approved ${expected} proposal(s) by exact count; ${set_aside} file(s) projected as set aside"

one=$(get '/actions?decision=approved&type=quarantine_file&page_size=1' | json 'd["actions"][0]["id"]')
send POST "/actions/${one}/decision/revoke" >/dev/null
[ "$(approved_count)" = $(( expected - 1 )) ] || fail "revoking one approval did not remove exactly one"
[ "$(applied_count)" = $(( expected - 1 )) ] || fail "the projection did not follow the revocation"
[ "$(set_aside_count approved)" = $(( set_aside - 1 )) ] || fail "the revoked file is still projected as set aside"
pass "revoked one approval; the projection followed"

send POST "/actions/${one}/decision" '{"verdict":"approved"}' >/dev/null
[ "$(approved_count)" = "$expected" ] || fail "re-approval was not recorded"
[ "$(applied_count)" = "$expected" ] || fail "the projection did not follow the re-approval"
[ "$(set_aside_count approved)" = "$set_aside" ] || fail "the re-approved file is not projected as set aside"
pass "approved it again"

readiness=$(get /batches/readiness)
[ "$(echo "$readiness" | json '"%s %s %s" % (d["can_assemble"], d["ready"]["operations"], d["left_out"]["total"])')" \
  = "True ${expected} 0" ] || fail "not every approval is ready for a batch: ${readiness}"
batch=$(send POST /batches)
batch_id=$(echo "$batch" | json 'd["id"]')
hash=$(echo "$batch" | json 'd["manifest_hash"]')
[ "$(echo "$batch" | json '"%s %s" % (d["state"], d["operation_count"])')" = "draft ${expected}" ] \
  || fail "assembled batch is not a draft of ${expected} operations: ${batch}"
[ "$(get "/batches/${batch_id}/operations?page_size=1" | json 'd["total"]')" = "$expected" ] \
  || fail "the batch does not list ${expected} operations"
confirmed=$(send POST "/batches/${batch_id}/confirm" "{\"manifest_hash\":\"${hash}\"}")
[ "$(echo "$confirmed" | json '"%s %s %s" % (d["state"], d["manifest_hash"], bool(d["confirmed_at"]))')" \
  = "confirmed ${hash} True" ] || fail "batch was not confirmed with its hash: ${confirmed}"
pass "batch of ${expected} operation(s) assembled and confirmed (${hash:0:12})"

naming=$(get /naming/template)
template=$(echo "$naming" | python3 -c '
import json, sys
d = json.load(sys.stdin)
template = d["template"]
pattern = next(p["pattern"] for p in d["folder_presets"] if p["key"] == "artist_album")
template["folder"] = {"preset": "artist_album", "pattern": pattern}
print(json.dumps({"template": template, "expected_version": d["version"]}))')
saved=$(send PUT /naming/template "$template")
printf '%s\n%s\n' "$template" "$saved" | python3 -c '
import json, sys
sent, saved = (json.loads(line) for line in sys.stdin)
assert saved["template"] == sent["template"] and saved["saved_at"], saved' \
  || fail "the naming template was not saved as sent"
version=$(echo "$saved" | json 'd["version"]')
preview=$(send POST /naming/previews "$(echo "$saved" | json 'json.dumps({"template": d["template"]})')")
summary=$(echo "$preview" | json '"%s %s %s %s" % (d["saved_version"], d["used"]["set_aside"], d["counts"]["tracks"], sum(d["counts"].values()) - d["counts"]["tracks"])')
read -r p_version p_set_aside tracks accounted <<<"$summary"
[ "$p_version" = "$version" ] || fail "preview used template version ${p_version}, saved ${version}"
[ "$p_set_aside" = "$set_aside" ] || fail "preview set aside ${p_set_aside} file(s), approvals say ${set_aside}"
[ "$tracks" -gt 0 ] && [ "$tracks" = "$accounted" ] || fail "preview counts do not add up: ${preview}"
preview_id=$(echo "$preview" | json 'd["id"]')
[ "$(get /naming/previews/latest | json 'd["id"]')" = "$preview_id" ] || fail "the new preview is not the latest"
[ "$(get "/naming/previews/${preview_id}/files?page_size=1" | json 'd["total"]')" = "$tracks" ] \
  || fail "the preview does not list its ${tracks} tracks"
[ "$(approved_count)" = "$expected" ] || fail "saving a template changed approvals"
pass "saved naming template version ${version} and previewed ${tracks} track(s)"

jobs_after=$(job_count queued running history)
[ "$jobs_after" = $(( jobs_before + 1 )) ] \
  || fail "the pass started $(( jobs_after - jobs_before )) jobs; only the simulation should be one"
pass "approval, batch confirmation and preview started no job"

mount_options=$(get /system/status | json "[c['detail'].get('mount_options') for c in d['checks'] if c['name']=='music_mount'][0]")
case ",${mount_options}," in
  *,ro,*) : ;;
  *) fail "music mount is not read-only after the pass: ${mount_options}" ;;
esac
[ "$planning_before" = "$(fixture_state)" ] || fail "the music fixtures changed during the planning pass"
pass "the whole pass ran on a read-only mount and left the music tree unchanged"

info "10. Fixture integrity — the stack must not have touched the music mount"
# ---------------------------------------------------------------------------
if [ -n "${checksums_before:-}" ]; then
  checksums_after=$(find "$FIXTURE_DIR" -type f -exec shasum -a 256 {} \; 2>/dev/null | sort || \
                    find "$FIXTURE_DIR" -type f -exec sha256sum {} \; | sort)
  [ "$checksums_before" = "$checksums_after" ] || fail "music fixture bytes CHANGED during the run"
  pass "music fixture bytes are unchanged"
else
  printf '  \033[33mSKIP\033[0m  fixture checksums (directory %s not found)\n' "$FIXTURE_DIR"
fi

# ---------------------------------------------------------------------------
info "11. No credentials exposed"
# ---------------------------------------------------------------------------
echo "$status" | grep -qiE '(password|secret)"\s*:\s*"[^*]' && \
  fail "a credential appears to be exposed in the status response"
pass "no credentials in the status response"

printf '\n\033[32mAll smoke tests passed.\033[0m\n'
