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
info "2. Readiness and migrations"
# ---------------------------------------------------------------------------
ready=$(curl -fsS "${BASE_URL}/api/v1/ready")
echo "$ready" | json 'd["ready"]' | grep -qi true || fail "API reports not ready: $ready"
revision=$(echo "$ready" | json 'd.get("revision")')
pass "API is ready; schema at revision ${revision}"

# ---------------------------------------------------------------------------
info "3. System status — every check must be genuine"
# ---------------------------------------------------------------------------
status=$(curl -fsS "${BASE_URL}/api/v1/system/status")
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
info "4. Music library safety"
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
info "5. Worker heartbeats"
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
info "6. Synthetic background job"
# ---------------------------------------------------------------------------
job_id=$(curl -fsS -X POST "${BASE_URL}/api/v1/system/jobs/synthetic" \
  -H 'content-type: application/json' \
  -d '{"steps":3,"step_seconds":0.2}' | json 'd["job_id"]')
pass "enqueued synthetic job ${job_id}"

deadline=$(( $(date +%s) + 60 ))
while true; do
  job=$(curl -fsS "${BASE_URL}/api/v1/jobs/${job_id}")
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
info "7. Fixture integrity — the stack must not have touched the music mount"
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
info "8. No credentials exposed"
# ---------------------------------------------------------------------------
echo "$status" | grep -qiE '(password|secret)"\s*:\s*"[^*]' && \
  fail "a credential appears to be exposed in the status response"
pass "no credentials in the status response"

printf '\n\033[32mAll smoke tests passed.\033[0m\n'
