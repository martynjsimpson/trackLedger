# 0001. Toolchain and runtime versions

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `TECHNICAL_ARCHITECTURE.md` §12 issue 1 requires
choosing supported Python and Node versions and recording an ADR, and §1 directs that versions be pinned
"after compatibility testing; do not assume current latest versions are compatible".

## Context

The specifications name the stack (Python, FastAPI, SQLAlchemy 2, Alembic, Pydantic, React, TypeScript,
Mantine, Vite, PostgreSQL) but deliberately leave versions to implementation, with an explicit instruction not
to assume the newest release of anything is compatible.

The development machine had Python 3.11, 3.14 and 3.15 available and Node v25.9.0, none of which is an
obvious choice. The newest releases of several frontend tools turned out to be mutually incompatible, so the
question needed evidence rather than a default.

## Options considered

### Option A — newest available everything

Python 3.15, Node 25, TypeScript 7. Longest support runway, and matches what a developer typing
`npm install typescript` gets today.

Rejected on measured evidence:

- **TypeScript 7.0.2 cannot be linted with type information.** The only stable `typescript-eslint` release
  (8.74.0) declares `typescript >=4.8.4 <6.1.0`. No stable release supports TypeScript 7. Choosing TypeScript
  7 means abandoning type-aware linting or running an unsupported peer combination.
- **Node 25 is outside the test runner's supported range.** `vitest@5.1.2` declares
  `node ^22.12.0 || ^24.0.0 || >=26.0.0`. Node 25 is an odd-numbered current release, excluded by design. It
  ran correctly in testing, but running CI on a configuration the tool declares unsupported invites failures
  that are nobody's bug.
- Python 3.15 is very new; wheel availability across the eventual audio-handling dependencies
  (Mutagen, Chromaprint bindings, possibly Essentia) is unproven, and those arrive in releases 0.2–0.6.

### Option B — conservative, verified versions

Pin to the newest versions that are fully supported by the whole toolchain, and revisit deliberately.

## Decision

| Component | Version | Reason |
|---|---|---|
| Python | **3.13** | Broadest wheel availability for the audio dependencies arriving in 0.2–0.6. Pinned in `.python-version`, provisioned by `uv`. |
| Node.js | **24 LTS** | Active LTS, inside every tool's supported range. Pinned in `.nvmrc`. |
| TypeScript | **6.0.3** | Newest version supporting type-aware linting with `typescript-eslint` 8.74. |
| PostgreSQL | **16** | As per the architecture's Compose skeleton. Supported upstream until November 2028. A major-version change needs its own migration plan. |
| Container base | `python:3.13-slim-trixie`, `node:24-alpine`, `nginx:1.29-alpine` | All publish `linux/amd64` and `linux/arm64` manifests. |

Dependency versions are pinned in `uv.lock` and `package-lock.json`, both committed.

## Consequences

- Type-aware linting works, and CI runs on configurations every tool supports.
- TypeScript 6 rather than 7 means missing newer language features. Revisit when `typescript-eslint` ships
  stable TypeScript 7 support.
- Python 3.13 rather than 3.14 or 3.15 forgoes recent interpreter improvements. 3.13 receives security
  support into 2029, so there is no urgency; revisit when the audio dependencies in 0.2–0.6 are known to have
  wheels for a newer version.
- Contributors need Node 24 specifically. `.nvmrc` makes this a one-line `nvm use`, and `CONTRIBUTING.md`
  says so explicitly, because Node 25 appearing to work is the trap here.
- PostgreSQL 16 will need a planned major upgrade during the project's life. Not before writes exist.

## Verification

Every version here was validated by execution on 2026-11-30, not by reading compatibility tables.

**Backend** — resolved and installed into a Python 3.13.1 virtual environment; all modules imported
successfully:

```
fastapi 0.165.0 · sqlalchemy 2.1.9 · alembic 1.20.1 · psycopg 3.3.9 (binary)
pydantic 2.14.4 · pydantic-settings 2.16.3 · structlog 26.1.0 · uvicorn 0.55.0
pytest 9.2.0 · pytest-asyncio 1.5.0 · ruff 0.17.6 · mypy 2.4.1
```

The same set also resolves cleanly for Python 3.14 and 3.15, so 3.13 is a conservatism choice, not a
necessity — relevant when revisiting.

**Frontend** — React 19.3.1, Mantine 9.8.3, Vite 8.4.0, TypeScript 6.0.3, vitest 5.1.2, eslint 10.16.0
installed together without peer conflict. `tsc --noEmit` exited 0, `vite build` produced a bundle, and
`vitest run` passed. The TypeScript 7 incompatibility was confirmed by reading the published peer range of
`typescript-eslint@8.74.0`, and the absence of a TypeScript 7–compatible release was confirmed from its
published dist-tags.

**Base images** — `docker buildx imagetools inspect` confirmed `linux/amd64` and `linux/arm64` manifests for
all four images.

**Not yet verified:** that the audio-handling dependencies of releases 0.2–0.6 support Python 3.13. They are
not installed and this has not been tested. Flagged for release 0.2 planning.
