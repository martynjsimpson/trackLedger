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
for pool in analysis metadata; do
  live=$(echo "$status" | json "[c['detail']['pools']['${pool}']['live'] for c in d['checks'] if c['name']=='workers'][0]")
  [ "$live" -ge 1 ] || fail "no live worker in pool '${pool}'"
done
pass "both worker pools are reporting heartbeats"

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

scan=$(curl -fsS "${auth[@]}" -X POST "${BASE_URL}/api/v1/catalogue/scans" \
  -H 'content-type: application/json' -H "Origin: ${BASE_URL}" -d '{"mode":"full"}')
pass "started a full verification scan"

deadline=$(( $(date +%s) + 180 ))
while true; do
  latest=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/scans" \
    | json 'd["scans"][0]["status"] if d["scans"] else "none"')
  case "$latest" in
    completed) break ;;
    failed|cancelled) fail "catalogue scan ended in state '${latest}'" ;;
  esac
  [ "$(date +%s)" -lt "$deadline" ] || fail "catalogue scan did not finish within 180s"
  sleep 2
done
pass "catalogue scan completed"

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
unmeasured=$(echo "$overview" | json 'repr(sorted(m["key"] for m in d["metrics"] if m["state"] not in ("ok", "unavailable")))')
[ "$unmeasured" = "[]" ] || fail "metrics still unmeasured after a completed scan: ${unmeasured}"
[ "$unsupported" -gt 0 ] || fail "no unsupported files counted, but the fixtures contain .txt and .wav: ${metrics}"
[ "$(( audio + unsupported ))" = "$catalogued" ] \
  || fail "audio (${audio}) + unsupported (${unsupported}) != catalogue total (${catalogued})"
pass "composition reconciles: ${audio} audio + ${unsupported} unsupported = ${catalogued}"

# The decisive assertion: no issue filter may return a file that is not audio.
for issue in missing_artist missing_title missing_album no_tags no_bitrate low_bitrate unreadable; do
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

# CAT-06: format and bitrate distribution, with unanalysed formats marked.
dist=$(curl -fsS "${auth[@]}" "${BASE_URL}/api/v1/catalogue/distribution")
mp3_analysed=$(echo "$dist" | json 'str(next((f["analysed"] for f in d["formats"] if f["extension"]=="mp3"), None))')
wav_analysed=$(echo "$dist" | json 'str(next((f["analysed"] for f in d["formats"] if f["extension"]=="wav"), None))')
[ "$mp3_analysed" = "True" ] || fail "mp3 is not reported as analysed: ${dist}"
[ "$wav_analysed" = "False" ] || fail "wav is not reported as unanalysed: ${dist}"
banded=$(echo "$dist" | json 'str(sum(b["files"] for b in d["bitrate"]))')
[ "$banded" = "$audio" ] || fail "bitrate bands total ${banded}, but there are ${audio} audio files"
pass "format and bitrate distribution reported; bands account for all ${audio} audio files"

# ---------------------------------------------------------------------------
info "9. Fixture integrity — the stack must not have touched the music mount"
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
info "10. No credentials exposed"
# ---------------------------------------------------------------------------
echo "$status" | grep -qiE '(password|secret)"\s*:\s*"[^*]' && \
  fail "a credential appears to be exposed in the status response"
pass "no credentials in the status response"

printf '\n\033[32mAll smoke tests passed.\033[0m\n'
