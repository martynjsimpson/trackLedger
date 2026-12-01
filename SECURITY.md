# Security policy

## Scope and current status

TrackLedger is in early development. **Release 0.1 is a deployment proof and has no authentication.**

Treat it as a trusted-network application only:

- Deploy it on a private LAN, or behind a reverse proxy that performs authentication.
- **Do not expose it to the internet.**
- Only the web port is published. The database, API and workers are reachable only on the stack's private
  Compose network, and must stay that way.

Authentication arrives in release 0.2. Until then, the absence of authentication is a known and documented
limitation, not a vulnerability — though anything that *widens* exposure beyond this is.

## Supported versions

Only the latest released version receives security fixes. There are no long-term support branches during the
0.x series, and the 0.x series carries no backwards-compatibility guarantee.

| Version | Supported |
|---|---|
| 0.1.x | ✅ Latest release |
| < 0.1 | ❌ Pre-release |

## Reporting a vulnerability

**Please do not open a public issue, pull request or discussion for a security problem.**

Report it privately through GitHub:

1. Go to the [Security tab](https://github.com/martynjsimpson/trackLedger/security) of the repository.
2. Choose **Report a vulnerability**.
3. Describe the issue.

This creates a private advisory visible only to the maintainers. If private reporting is unavailable, open a
public issue containing **no technical detail** — just asking for a private contact channel — and wait to be
contacted.

### What to include

- What the issue is, and the impact you believe it has.
- Affected version, and the component (backend, frontend, worker, Compose stack, CI/CD).
- Reproduction steps, ideally minimal.
- Any proof-of-concept, and the configuration it needed.
- Whether it is already public anywhere.

### What to expect

This is a single-maintainer hobby project, not a funded product; please calibrate accordingly.

| | Target |
|---|---|
| Acknowledgement | Within 7 days |
| Initial assessment | Within 14 days |
| Fix or mitigation plan for a confirmed issue | Discussed and agreed with you |

Credit will be given in the release notes unless you prefer otherwise. There is no bug bounty.

Please give a reasonable opportunity to fix the issue before publishing details.

## Areas of particular concern

Given what TrackLedger is for, these carry more weight than their usual severity suggests:

1. **Any unapproved or unintended modification of a music library.** A path by which a music file could be
   modified, moved, renamed or deleted without having been explicitly approved and confirmed by the owner is
   the most serious class of bug this project can have. In release 0.1 that means *any* write at all: the
   library is mounted read-only and no container can write to it. From release 0.7, a read/write deployment
   becomes an opt-in, and the concern becomes any write that bypasses approval, batch confirmation, the
   journal or the backup requirement. Read-only deployment remains permanently supported, and a bug that
   produces a write in a read-only deployment is in the same most-serious class.
2. **Path traversal or containment escape.** Anything escaping the configured library root, or the assets or
   vault directories.
3. **Credential exposure.** Database passwords or provider credentials appearing in logs, API responses,
   health endpoints, the frontend, images, or error output.
4. **Unintended network exposure.** Anything publishing a host port that should be internal, or widening the
   bind address.
5. **Container privilege escalation.** Anything requiring root, additional capabilities, a writable root
   filesystem, or access to the Docker socket.
6. **Unsafe parsing.** Memory exhaustion or code execution when handling untrusted audio files, tags,
   embedded artwork or provider responses. Tags and provider data are **untrusted input**, never instructions.
7. **Supply chain.** Compromised dependencies, unpinned GitHub Actions, or anything letting an untrusted pull
   request obtain publishing credentials.

## Hardening already in place

Verified as part of release 0.1:

- Music library mounted strictly read-only, with the effective access mode read from the kernel's own
  mount flags at runtime and reported rather than assumed.
- No execution worker exists; no code path mutates the filesystem.
- Containers run as a non-root user, with all capabilities dropped, `no-new-privileges`, and a read-only root
  filesystem.
- Only the web port is published, to an explicitly configured bind address with no default.
- The database port is never published.
- Secret redaction in structured logging, with tests asserting the database password never appears in any
  response or log line.
- GitHub Actions use least-privilege permissions, with third-party actions pinned to commit SHAs. Pull
  requests never receive publishing credentials.
- No telemetry. No outbound network calls in release 0.1 beyond image pulls.

## Out of scope

- Missing authentication in release 0.1 — documented above.
- Vulnerabilities requiring an attacker to already have root on the Docker host or administrator access to
  Portainer.
- Issues affecting only a deliberately insecure deployment, such as exposing the stack to the internet or
  binding to `0.0.0.0` on a WAN-facing interface, where the documentation advises otherwise.
- Denial of service from resource limits the operator themselves configured.
- Vulnerabilities in third-party dependencies with no exploitable path in TrackLedger — report them upstream,
  though please do flag them so the pin can be updated.
