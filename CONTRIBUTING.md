# Contributing to TrackLedger

Thanks for your interest. TrackLedger manages large, irreplaceable music collections, so this project
weights correctness and data safety above development speed. Please read [Safety rules](#safety-rules) before
writing code.

## Table of contents

- [Ground rules](#ground-rules)
- [Safety rules](#safety-rules)
- [Development environment](#development-environment)
- [Project layout](#project-layout)
- [Work management](#work-management)
- [Verification](#verification)
- [What earns a test](#what-earns-a-test)
- [Branches and commits](#branches-and-commits)
- [Pull requests](#pull-requests)
- [Architecture decision records](#architecture-decision-records)
- [Versioning and releases](#versioning-and-releases)
- [Definition of done](#definition-of-done)

## Ground rules

1. **One release at a time.** The roadmap in [`README.md`](README.md#roadmap) is deliberately sequential.
   Do not implement a later release's functionality because it looks convenient — including "just the
   model" or "just the abstraction for it".
2. **Do not silently change the specification.** [`docs/PRD.md`](docs/PRD.md) and
   [`docs/TECHNICAL_ARCHITECTURE.md`](docs/TECHNICAL_ARCHITECTURE.md) are the agreed baseline. A material deviation
   needs an [ADR](#architecture-decision-records) and maintainer agreement, not a quiet commit.
3. **Do not report unverified results.** "Tests pass" means you ran them and watched them pass. Distinguish
   verified results from assumptions, in commits, pull requests and documentation alike.
4. **No unjustified dependencies.** New infrastructure, external services and large dependencies need a
   stated requirement. Prefer the standard library and what is already here.
5. **Keep deterministic rules and heuristics apart.** Evidence, provenance and uncertainty are first-class.
   "Unknown" is a valid answer and must stay representable.

## Safety rules

These are not negotiable, and reviewers will reject changes that breach them.

- **Never commit real music library content.** Only synthetic or explicitly redistributable fixtures, in
  `fixtures/`. See [`fixtures/README.md`](fixtures/README.md). `.gitignore` refuses audio outside that tree,
  but do not rely on it.
- **Never test write permissions against a real library.** Tests use temporary directories and synthetic
  fixtures, always. If you need to prove a mount is read-only, read the kernel mount flags from
  `/proc/self/mountinfo`, or assert `EROFS` against a fixture.
- **Never grant a container write access to music.** Until release 0.7 no service mounts the library
  writable, and automated tests assert this by parsing the Compose files. From 0.7 a read/write deployment
  becomes an opt-in for the executor alone; read-only remains a permanently supported mode, so no feature may
  *require* write access to function.
- **Treat library access as detected, never assumed.** Report the effective access mode rather than encoding
  "the library is read-only" as an invariant. See
  [ADR-0007](docs/adr/0007-library-access-mode-detection.md).
- **Never log or expose a secret.** Not in logs, exceptions, health endpoints, API responses or the
  frontend. Tests assert the database password appears in none of them.
- **Never commit credentials.** `.env` is git-ignored; [`.env.example`](.env.example) carries placeholders
  only. No real NAS paths, hostnames or passwords in the repository.
- **No shell interpolation of untrusted input.** Use argument arrays with explicit timeouts and bounded
  output. Never pass a path through a shell.

## Development environment

| Tool | Version | How it is pinned |
|---|---|---|
| Python | 3.13 | [`.python-version`](.python-version) |
| Node.js | 24 LTS | [`.nvmrc`](.nvmrc) |
| Docker | Compose v2 | — |
| [uv](https://docs.astral.sh/uv/) | latest | Manages the Python toolchain and lockfile |

```bash
git clone https://github.com/martynjsimpson/trackLedger.git
cd trackLedger
cp .env.example .env     # adjust as needed; .env is git-ignored
```

Node 25 and later odd-numbered releases fall outside the test runner's supported range — use Node 24
(`nvm use` or `fnm use` reads `.nvmrc`).

Per-component setup is documented in `backend/` and `frontend/` as those land.

## Project layout

```text
trackledger/
  VERSION                     single source of truth for the release version
  docker-compose.yml          production stack: published images, Portainer Git deployment
  compose.dev.yaml            local development build overrides
  .env.example                environment variable template
  backend/                    Python: FastAPI API, workers, persistence, migrations
  frontend/                   React, TypeScript, Mantine, Vite
  fixtures/                   synthetic and redistributable test data only
  docs/PRD.md                 agreed product requirements
  docs/TECHNICAL_ARCHITECTURE.md  agreed implementation baseline
  docs/                       ADRs, runbooks, progress tracker
  docs/work/                  work-management manifest, intake, backlog, active release
  .github/workflows/          CI and release automation
```

Domain rules must be testable without HTTP or filesystem mutation. Do not reimplement business rules in the
frontend; the backend owns them.

## Work management

Delivery runs on the work-management model: requests are refined into work items, a selected group of work
items *is* the active release. Everything project-specific about it — paths, ownership, release mechanics,
version files — lives in one manifest at [`docs/work/project.yml`](docs/work/project.yml), and nowhere else.

| File | Holds |
|---|---|
| [`docs/work/project.yml`](docs/work/project.yml) | the manifest; every project fact the model needs |
| [`docs/work/requests.md`](docs/work/requests.md) | human intake — bugs, ideas, annoyances. Rough is fine |
| [`docs/work/backlog.yml`](docs/work/backlog.yml) | refined work items with testable acceptance criteria |
| [`docs/work/active-release.md`](docs/work/active-release.md) | the single current delivery scope |

Agent ownership is declared once in the manifest and generated into `.claude/agents/`. Do not hand-edit a
generated agent file: change the manifest and re-run `/work-init --repair`. If you are about to record a
project fact in a command or an agent file, it belongs in the manifest instead.

Do not add planning files, phase documents or side-car backlogs. The four files above are the whole system.
The per-release plans and the old progress tracker it replaces now live in
[`docs/archive/`](docs/archive/) — kept as the historical record of releases 0.1 to 0.3.1, and not read as
current intent.

## Verification

Run the full suite before opening a pull request. This is the same set of checks CI runs:

```bash
make verify
```

To run a single area while iterating:

```bash
make verify-backend
```

```bash
make verify-frontend
```

### The test database

Integration tests need a real PostgreSQL. `make dev-db` starts a disposable one in a container, and every
`make` target exports its URL as `TRACKLEDGER_TEST_DATABASE_URL`. Tests that need a database skip with an
explanatory message, rather than failing silently, when none is reachable — except in CI, which sets
`TRACKLEDGER_REQUIRE_TEST_DATABASE` so that an unreachable database fails the run instead of skipping.

**A direct `pytest` run resets whichever database is listening on the test database port.** With
`TRACKLEDGER_TEST_DATABASE_URL` unset or empty, the tests do not skip: they fall back to the same URL the
`Makefile` composes — `postgresql+psycopg://trackledger:devpass@127.0.0.1:55432/trackledger_test` — and the
fixtures that need an empty schema run `DROP SCHEMA public CASCADE` against it. The fallback is deliberate:
it is what makes a bare `pytest` and `make test` probe the same database instead of disagreeing about
whether one exists.

So anything listening on port **55432** that accepts the user `trackledger` with the password `devpass` and
has a database named `trackledger_test` is at risk from a direct `pytest` run. That port is deliberately
non-standard — 55432 rather than PostgreSQL's 5432 — precisely so it cannot collide with a PostgreSQL you
already run, and `make dev-db` publishes it on `127.0.0.1` only. The development stack in `compose.dev.yaml`
publishes its database on **55433** by default, so the fallback does not reach it. To move that port, set
`DEV_DB_PORT` in `.env`, and never to 55432. The test database's port has its own variable, `TEST_DB_PORT`, and
`make` refuses to run if the two are the same. If you do keep your own database on 55432 under those
credentials, set `TRACKLEDGER_TEST_DATABASE_URL` to the database you want used before running pytest.

## What earns a test

The suite is an asset and a liability at once. Every test is read on every failure, updated on every
refactor, and run on every release — so a test that cannot fail for a reason that matters is not
neutral. It is a standing cost with no return.

**The admission test, which settles most cases:** a plausible mistake in the behaviour this test
asserts would make it fail, and would not already make another test fail first.

If no such mistake exists, the test is asserting that the code is shaped the way it is shaped. Write
nothing. If such a mistake exists but another test already catches it, the behaviour is covered — a
second assertion of it buys nothing and bills you twice.

### Do not write a test for

- **Declarations.** A SQLAlchemy column, relationship or constraint, a Pydantic field type, a FastAPI
  dependency wired into a route. The declaration *is* the behaviour, and a test restating it fails only
  when someone edits it deliberately.
- **Library behaviour.** `mutagen` parsing a tag, SQLAlchemy emitting SQL, Pydantic rejecting a wrong
  type, FastAPI returning 422. Those are their maintainers' tests. Ours start where our logic starts.
- **Pure delegation.** A function whose whole body forwards to another, already-tested function. Test
  the destination.
- **Mistakes we do not make.** The suite earns its keep against the errors this codebase actually
  produces — transaction boundaries, stale decisions, scans that stop part way, identity across
  revisions. It does not need to prove that Python can add.

### One behaviour, one tier

An integration test is the expensive tier: it needs a real PostgreSQL and it is the slowest thing in
`make verify`. It earns its place when **the interaction is the behaviour** — a transaction boundary, a
commit boundary, a migration, a query's result shape, a concurrency outcome, a route's contract with
its client.

It does not earn its place as a second opinion on a domain rule that a unit test already holds. Where a
rule is reachable without a database, that is where it is asserted; the API test above it asserts only
what the API adds — the status code, the serialised shape, the authorisation.

Four rules in the duplicate-review code are currently asserted twice, once below and once through HTTP:
that a group cannot be emptied, that a decision is recorded, that a decision can be revoked, and that a
later decision supersedes an earlier one. Neither test in any of those pairs is badly written. There are
simply two of each, and the second one costs a database. `test_an_unknown_group_is_a_404` is the
counter-example that belongs exactly where it is: nothing below the API can assert it.

### Removing a test

Tests that fail the admission test are removed, by whoever owns the test tree, as ordinary work. The
suite is maintained, not accumulated.

Remove without asking:

- a test that duplicates another's coverage — the lower tier is the one kept,
- a test that asserts implementation shape rather than behaviour; the tell is that it fails under a
  refactoring that changes no behaviour,
- a test for behaviour that no longer exists.

**Never delete a failing test.** A failing test is a finding: either the code is wrong or the test's
premise is, and both of those are reported, not resolved by deletion. The same holds for a test whose
purpose cannot be determined — that is a question for whoever wrote it, and an unexplained test is
removed only once someone has established what it was protecting.

Every removal is reported with the path, what the test asserted, and which clause above it failed. A
deletion that goes unreported is indistinguishable from a regression in the safety net, which is the one
thing the suite exists to prevent.

### What is not a target

There is no coverage percentage to reach and no test count to hit. A work item whose tests substantially
exceed its implementation is a signal to re-read this section, not a bar cleared.

## Branches and commits

`main` is the default branch and is always expected to be deployable. Work happens on a branch, never directly
on `main`.

**Every change reaches `main` through a pull request, releases included.** The release coordinator cuts the
release branch, commits to it, pushes, opens a pull request, and tags only once that pull request has merged.
The release branch is kept rather than deleted.

A release therefore passes two gates rather than one. The pull request gates the change before `main` moves,
and the `vX.Y.Z` tag push then runs the full CI suite as a required job, builds both images, and smoke-tests
**those exact images** against a real production topology before anything is published. A failing gate stops
publication.

Releases used to be exempt, on the reasoning that the tag-push gate is the substantive one and a reviewer adds
little to it. That gate has not changed and the reasoning still holds — what changed is that the exemption was
never used: releases 0.3.5 through 0.3.9 all went in as pull requests, so the configuration described a route
nobody took. Tagging after the merge is not a preference either; it is required, because a tag created at
pull-request time points at a commit that may never reach `main`, or that a squash or rebase rewrites.

This is configured rather than conventional — it is the `vcs.stages` block in
[`docs/work/project.yml`](docs/work/project.yml), where `pull_request: agent` and `merge: none`. To let release
sessions merge directly instead, reverse those two and re-run `/work-init --repair`.

| Prefix | Use |
|---|---|
| `feat/` | new functionality |
| `fix/` | bug fixes |
| `docs/` | documentation only |
| `test/` | tests only |
| `ci/` | workflows and automation |
| `chore/` | tooling, dependencies, housekeeping |
| `refactor/` | behaviour-preserving restructuring |

Commits follow [Conventional Commits](https://www.conventionalcommits.org/):

```
<type>(<optional scope>): <imperative summary under ~72 characters>

Why the change is needed and what it actually does. Note anything verified by
execution, and anything deliberately left undone.
```

Write commits that explain **why**. "fix bug" tells a future maintainer nothing; the person reading it is
most often you, a year later, during an incident.

Never force-push a shared branch or rewrite published history. Never commit directly on `main`: the only thing
that advances it is a merged pull request, with no exemption for release sessions.

## Pull requests

Required for every change, releases included.

A pull request should state:

- What changed and why, referencing the work item or issue.
- **Which checks you actually ran, and their real results.** Say so plainly if something is unverified.
- Any specification deviation, with a link to its ADR.
- Any safety-relevant change — mounts, permissions, capabilities, logging, published ports.

Keep them focused. A reviewer who cannot hold the change in their head cannot assure its safety.

## Architecture decision records

Material decisions are recorded in [`docs/adr/`](docs/adr/) as `NNNN-short-title.md`.
[`docs/adr/TEMPLATE.md`](docs/adr/TEMPLATE.md) governs the fields and
[`docs/adr/README.md`](docs/adr/README.md) explains why each is required; one decision per record, no
implementation detail, and a line in the index carrying the decision itself.

Write an ADR when you deviate from the specifications, choose between materially different approaches, pin or
change a dependency for a compatibility reason, or make a decision whose rationale will not be obvious from
the code in six months.

## Versioning and releases

[Semantic Versioning](https://semver.org/). The root [`VERSION`](VERSION) file is the single source of truth.
[`backend/trackledger/__about__.py`](backend/trackledger/__about__.py) and
[`frontend/package.json`](frontend/package.json) mirror it, and CI asserts that all three agree with the pushed
`vX.Y.Z` tag. The manifest records which file is which, under `version.file` and `version.mirrors`.

The number is assigned at the **start** of a release, not at the end, and all three files are written before
any implementation begins — so everything built during the session already carries the version it will ship as.
A consequence worth knowing: an abandoned release has already bumped the version, and restoring it is part of
abandoning the release rather than optional tidying.

Pull requests run the full suite. On a push to main, the verification workflow checks for a successful
PR run that tested the merged source tree. If it cannot confirm that match, it runs the suite on main.
A release tag waits for successful verification of its exact main commit. The release workflow then builds
the images, smoke-tests those images, publishes them to GHCR and creates the GitHub release.

Pre-release tags are not supported until an explicit policy exists.

## Definition of done

A change is done when:

- [ ] Its acceptance criteria are met.
- [ ] `make verify` passes, and you ran it.
- [ ] The new behaviour and its failure paths are covered by tests that meet
      [What earns a test](#what-earns-a-test), and any test that no longer does has been removed and
      the removal reported.
- [ ] Migrations are reproducible: `upgrade head`, `downgrade base`, `upgrade head` again, with no model drift.
- [ ] Documentation and `.env.example` match the code.
- [ ] [`CHANGELOG.md`](CHANGELOG.md) records what shipped, and the verification bar in
      [`docs/work/active-release.md`](docs/work/active-release.md) records what was actually verified — executed
      results, not impressions. Material decisions go to [`docs/adr/`](docs/adr/); anything noticed and left
      undone goes to [`docs/work/requests.md`](docs/work/requests.md).
- [ ] [`CHANGELOG.md`](CHANGELOG.md) has an entry for the release, if this change is shipping in one.
- [ ] No secrets, credentials or real music committed.
- [ ] No scope from a later release crept in.

## Reporting security issues

Do not open a public issue. See [`SECURITY.md`](SECURITY.md).
