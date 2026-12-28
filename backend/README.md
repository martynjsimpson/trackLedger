# TrackLedger backend

FastAPI API, background workers and persistence for [TrackLedger](../README.md).

> **Nothing in this package can change a music file.** See [`../README.md`](../README.md) for what the
> application does.

## Layout

```text
backend/
  pyproject.toml          dependencies, lint, type-check and test configuration
  uv.lock                 exact pinned versions; committed
  trackledger/
    __about__.py          version — the one place it is written in the backend
    config.py             environment-based configuration, DSN assembly, validation
    logging.py            structured logging, with stdlib loggers routed through it
    redaction.py          secret redaction for logs, errors and responses
    cli.py                entry point; one image, several commands
    api/                  HTTP routes and authentication
    catalogue/            scanning, native tag readers, embedded artwork
    analysis/             duplicate evidence, grouping, keepers, review decisions
    planning/             rules, simulation, proposals, batches, naming
    providers/            outside metadata services; the only code that uses the network
    enrichment/           lookups and how a candidate is judged
    media/                playback paths and waveforms
    jobs/                 the queue, the workers and their handlers
    persistence/          models, sessions, database roles
    migrations/           Alembic revisions
  tests/
```

## Setup

Requires Python 3.13 (pinned in [`../.python-version`](../.python-version)) and
[uv](https://docs.astral.sh/uv/), which will provision the interpreter itself.

```bash
uv sync --all-groups
```

## Commands

```bash
uv run trackledger --help
```

| Command | Purpose | Added in |
|---|---|---|
| `config-check` | Validate configuration and print a redacted summary | W2 |
| `migrate` | Apply database migrations | W3 |
| `worker --pool analysis\|metadata\|media` | Run a background worker | W4 |
| `api` | Run the HTTP API | W5 |

`config-check` is the first diagnostic step when a deployment will not start. It validates configuration
without connecting to anything, then prints the effective settings with credentials redacted:

```bash
DB_PASSWORD=example uv run trackledger config-check
```

Exit codes are distinct so a restart loop can be diagnosed from the status alone: `0` success, `1` usage
error, `2` invalid configuration, `3` database unreachable, `4` database newer than this build (refused),
`5` migrations incomplete, `6` schema not current (`migrate --status`).

### Running a worker

```bash
uv run trackledger worker --pool analysis
```

Waits for the database and for the schema to reach the revision the build expects before claiming work, so
container start order does not matter. Shuts down co-operatively on `SIGTERM` — what `docker stop` sends —
finishing the item it is on, recording the job as interrupted, then removing its heartbeat row and exiting.
An interrupted job with more than one allowed attempt is queued again without spending one; a single-attempt
job fails.

## Checks

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

Or from the repository root, covering the frontend too:

```bash
make verify
```

Integration tests need PostgreSQL and are marked `integration`. They run against
`TRACKLEDGER_TEST_DATABASE_URL`, or against the `make dev-db` database (`127.0.0.1:55432`) when that is unset
or empty.

- **Skip:** nothing accepts a TCP connection at the target, as on a machine without `make dev-db`. The skip
  message names the target with the password masked.
- **Fail:** something accepts the connection and then refuses us (wrong password, missing database, a
  non-PostgreSQL listener), or the URL is unparseable, has no host, or is a Unix socket path. A database that
  was specified and does not work is never a skip.
- **`TRACKLEDGER_REQUIRE_TEST_DATABASE=1`** (also `true`, `yes`, `on`) turns an unreachable database into a
  failure. CI sets it. This is a test-harness variable, not deployment configuration.

Connecting is bounded at 3 seconds. See [`tests/database_probe.py`](tests/database_probe.py) for the reasoning.

## Conventions

- **Configuration comes from the environment only.** No config files, so one image serves development, CI and
  production without a rebuild. Validate at startup and fail fast with a message naming the environment
  variable an operator would actually edit.
- **Credentials live in `SecretStr`.** Reaching a raw value is always a deliberate `.get_secret_value()`.
  Register secrets with [`redaction.py`](trackledger/redaction.py) so they are scrubbed from logs however
  they arrive — including from a driver error that embeds the whole DSN.
- **Synchronous SQLAlchemy throughout**, including in the API. See
  [ADR-0006](../docs/adr/0006-synchronous-database-access.md).
- **Timestamps are UTC**, stored and logged. Ruff's `DTZ` rules enforce timezone-aware datetimes, because a
  naive datetime here is a data-integrity bug rather than a style preference.
- **No `print`.** Use the structured logger. The CLI writes to `sys.stdout`/`sys.stderr` deliberately, since
  its reader is an operator looking at container output.
