# Contributing to TrackLedger

Thanks for your interest. TrackLedger manages large, irreplaceable music collections, so this project
weights correctness and data safety above development speed. Please read [Safety rules](#safety-rules) before
writing code.

## Table of contents

- [Ground rules](#ground-rules)
- [Safety rules](#safety-rules)
- [Development environment](#development-environment)
- [Project layout](#project-layout)
- [Verification](#verification)
- [Branches and commits](#branches-and-commits)
- [Pull requests](#pull-requests)
- [Architecture decision records](#architecture-decision-records)
- [Versioning and releases](#versioning-and-releases)
- [Definition of done](#definition-of-done)

## Ground rules

1. **One release at a time.** The roadmap in [`README.md`](README.md#roadmap) is deliberately sequential.
   Do not implement a later release's functionality because it looks convenient — including "just the
   model" or "just the abstraction for it".
2. **Do not silently change the specification.** [`PRD.md`](PRD.md) and
   [`TECHNICAL_ARCHITECTURE.md`](TECHNICAL_ARCHITECTURE.md) are the agreed baseline. A material deviation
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
  PRD.md                      agreed product requirements
  TECHNICAL_ARCHITECTURE.md   agreed implementation baseline
  VERSION                     single source of truth for the release version
  docker-compose.yml          production stack: published images, Portainer Git deployment
  compose.dev.yaml            local development build overrides
  .env.example                environment variable template
  backend/                    Python: FastAPI API, workers, persistence, migrations
  frontend/                   React, TypeScript, Mantine, Vite
  fixtures/                   synthetic and redistributable test data only
  docs/                       ADRs, runbooks, progress tracker
  .github/workflows/          CI and release automation
```

Domain rules must be testable without HTTP or filesystem mutation. Do not reimplement business rules in the
frontend; the backend owns them.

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

Integration tests need PostgreSQL, which the development Compose stack provides. Tests that require it skip
with an explanatory message rather than failing silently when it is unavailable.

## Branches and commits

`main` is the default branch and is always expected to be deployable. Work happens on a branch and merges via
pull request so that CI gates every change.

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

Never force-push a shared branch, rewrite published history, or push directly to `main`.

## Pull requests

A pull request should state:

- What changed and why, referencing the work item or issue.
- **Which checks you actually ran, and their real results.** Say so plainly if something is unverified.
- Any specification deviation, with a link to its ADR.
- Any safety-relevant change — mounts, permissions, capabilities, logging, published ports.

Keep them focused. A reviewer who cannot hold the change in their head cannot assure its safety.

## Architecture decision records

Material decisions are recorded in [`docs/adr/`](docs/adr/) as `NNNN-short-title.md`, following the existing
format: context, options considered, decision, consequences, and how it was verified.

Write an ADR when you deviate from the specifications, choose between materially different approaches, pin or
change a dependency for a compatibility reason, or make a decision whose rationale will not be obvious from
the code in six months.

## Versioning and releases

[Semantic Versioning](https://semver.org/). The root [`VERSION`](VERSION) file is the single source of truth;
CI asserts that a pushed `vX.Y.Z` tag matches it.

Releases are cut by pushing a tag on `main`, which triggers the release workflow: full verification, image
builds, a mandatory smoke test of **those exact images**, publication to GHCR, and a GitHub release. Images
are never rebuilt between passing the smoke gate and publication.

Pre-release tags are not supported until an explicit policy exists.

## Definition of done

A change is done when:

- [ ] Its acceptance criteria are met.
- [ ] `make verify` passes, and you ran it.
- [ ] Tests cover the new behaviour, including its failure paths.
- [ ] Migrations are reproducible: `upgrade head`, `downgrade base`, `upgrade head` again, with no model drift.
- [ ] Documentation and `.env.example` match the code.
- [ ] [`docs/PROGRESS.md`](docs/PROGRESS.md) records the work, decisions, known issues and actual test results.
- [ ] No secrets, credentials or real music committed.
- [ ] No scope from a later release crept in.

## Reporting security issues

Do not open a public issue. See [`SECURITY.md`](SECURITY.md).
