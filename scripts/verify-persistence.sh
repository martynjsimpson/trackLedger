#!/usr/bin/env bash
#
# Checks that the plan survives a restart and a stack recreation against the
# same bind paths, and that neither starts a job. Run after smoke-test.sh, which
# leaves the confirmed batch, saved template and preview this compares.
#
# Usage:  scripts/verify-persistence.sh base-url [docker compose options...]

set -euo pipefail

BASE_URL="$1"
shift
compose=(docker compose "$@")
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

fail() { printf '  \033[31mFAIL\033[0m  %s\n' "$1" >&2; exit 1; }
pass() { printf '  \033[32mPASS\033[0m  %s\n' "$1"; }

wait_for_stack() {
  for _ in $(seq 1 90); do
    curl -fsS "${BASE_URL}/api/v1/ready" >/dev/null 2>&1 && return
    sleep 2
  done
  fail "the stack did not become ready"
}

snapshot() {
  BASE_URL="$BASE_URL" python3 - >"$1" <<'PY'
import http.cookiejar, json, os, urllib.request

base = os.environ["BASE_URL"]
opener = urllib.request.build_opener(
    urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
)


def call(path, body=None):
    request = urllib.request.Request(
        base + "/api/v1" + path,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Origin": base},
    )
    with opener.open(request, timeout=60) as response:
        return json.load(response)


def every(path, key):
    found, page = [], 1
    while True:
        body = call(f"{path}{'&' if '?' in path else '?'}page={page}&page_size=100")
        found += body[key]
        if page >= body["pages"]:
            return found
        page += 1


# A fresh login each time: replaced containers need not honour the old session.
call(
    "/auth/login",
    {
        "username": os.environ.get("SMOKE_USERNAME", "owner"),
        "password": os.environ.get("SMOKE_PASSWORD", "devpassword"),
    },
)

checks = {c["name"]: c for c in call("/system/status")["checks"]}
batch = call("/batches/readiness")["open_batch"]
template = call("/naming/template")
snapshot = {
    "installation": checks["installation"]["detail"]["installation_id"],
    "proposals": every("/actions", "actions"),
    "approvals": call("/actions/summary"),
    "projection": call("/catalogue/projection"),
    "batch": batch,
    "operations": every(f"/batches/{batch['id']}/operations", "operations") if batch else None,
    "template": template,
    "preview": call("/naming/previews/latest"),
    "jobs": {
        pane: call(f"/job-activity?pane={pane}&size=1")["total"]
        for pane in ("queued", "running", "history")
    },
}

# Comparing two empty states would prove nothing.
missing = [
    name
    for name, present in {
        "installation": snapshot["installation"],
        "proposals": snapshot["proposals"],
        "approvals": snapshot["approvals"]["by_decision"]["approved"],
        "projected changes": snapshot["projection"]["approved"]["applied"],
        "confirmed batch": batch and batch["state"] == "confirmed",
        "saved template": template["saved_at"],
        "preview": snapshot["preview"],
    }.items()
    if not present
]
if missing:
    raise SystemExit("nothing to compare for: " + ", ".join(missing))
json.dump(snapshot, __import__("sys").stdout, indent=1, sort_keys=True)
PY
}

compare() {
  wait_for_stack
  snapshot "$work/after.json"
  diff -u "$work/before.json" "$work/after.json" || fail "state changed across $1"
  pass "unchanged across $1"
}

wait_for_stack
snapshot "$work/before.json"

"${compose[@]}" restart
compare "a container restart"

"${compose[@]}" down
"${compose[@]}" up -d --wait --wait-timeout 300
compare "a stack recreation"

pass "installation, proposals, approvals, projection, batch, template and preview persisted; no job started"
