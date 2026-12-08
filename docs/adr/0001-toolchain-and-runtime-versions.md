# 0001. Toolchain and runtime versions

**Status:** Accepted
**Date:** 2026-11-30
**Deviates from specification:** No — resolves an open item. `TECHNICAL_ARCHITECTURE.md` §12 issue 1 requires
choosing supported Python and Node versions and recording an ADR, and §1 directs that versions be pinned
"after compatibility testing; do not assume current latest versions are compatible".

**Decision:** Python 3.13, Node 24 LTS, TypeScript 6.0.3 and PostgreSQL 16 — the newest versions the whole
toolchain supports, not the newest available. Each is pinned in a file rather than a document, and the
dependency sets are locked.

**Forced-by:** The specifications name the stack but deliberately leave versions to implementation, with an
explicit instruction not to assume the newest release of anything is compatible. The development machine
offered Python 3.11, 3.14 and 3.15 and Node 25, none an obvious choice, and the newest releases of several
frontend tools turned out to be mutually incompatible — so the question needed evidence rather than a default.

**Rejected:**

- Newest available everything (Python 3.15, Node 25, TypeScript 7) — TypeScript 7 cannot be linted with type
  information, because the only stable `typescript-eslint` release declares `typescript >=4.8.4 <6.1.0`;
  Node 25 is an odd-numbered current release that the test runner's declared range excludes by design; and
  Python 3.15's wheel availability for the audio dependencies arriving in 0.2–0.6 is unproven.

**Consequences:** Type-aware linting works and CI runs on configurations every tool supports. TypeScript 6
rather than 7 forgoes newer language features — revisit when `typescript-eslint` ships stable TypeScript 7
support. Python 3.13 has security support into 2029, so there is no urgency, but revisit once the audio
dependencies of 0.2–0.6 are known to have wheels for a newer version. Contributors need Node 24
specifically, which `CONTRIBUTING.md` states explicitly because Node 25 appearing to work is the trap here.
PostgreSQL 16 will need a planned major upgrade during the project's life, though not before writes exist.
Where each version lives — `.python-version`, `.nvmrc`, `uv.lock`, `package-lock.json`, the container base
images in the Dockerfiles — is deliberately not restated here; those files are the pins.

**Verification:** Every version was validated by execution on 2026-11-30, not by reading compatibility
tables.

Backend — resolved and installed into a Python 3.13.1 virtual environment, all modules importing:

```
fastapi 0.165.0 · sqlalchemy 2.1.9 · alembic 1.20.1 · psycopg 3.3.9 (binary)
pydantic 2.14.4 · pydantic-settings 2.16.3 · structlog 26.1.0 · uvicorn 0.55.0
pytest 9.2.0 · pytest-asyncio 1.5.0 · ruff 0.17.6 · mypy 2.4.1
```

The same set also resolves cleanly for Python 3.14 and 3.15, so 3.13 is a conservatism choice rather than a
necessity — which is the fact that matters when revisiting.

Frontend — React 19.3.1, Mantine 9.8.3, Vite 8.4.0, TypeScript 6.0.3, vitest 5.1.2 and eslint 10.16.0
installed together without peer conflict; `tsc --noEmit` exited 0, `vite build` produced a bundle, and
`vitest run` passed. The TypeScript 7 incompatibility was confirmed from the published peer range of
`typescript-eslint@8.74.0` and the absence of a TypeScript 7–compatible release from its published
dist-tags. `docker buildx imagetools inspect` confirmed `linux/amd64` and `linux/arm64` manifests for all
four base images.

**Not verified:** that the audio-handling dependencies of releases 0.2–0.6 support Python 3.13. They are not
installed and this has not been tested. Flagged for release 0.2 planning.
