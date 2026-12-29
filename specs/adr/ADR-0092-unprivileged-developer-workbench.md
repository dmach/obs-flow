---
id: ADR-0092
date: 2026-12-21
status: proposed
agreed_by: []
note: Numbered in 0090+ block to prevent rebase/ID collisions with concurrent feature-branch ADRs.
---

# ADR-0092: Unprivileged Developer Workbench

## Context
OBS Flow coordinates multiple distinct operating system services: OpenSSH wire transport, PostgreSQL with strict transactional constraints, bare Git repositories, and Git pre-receive hook IPC over Unix domain sockets (`hooks.sock`).

In-memory unit tests (`pytest` with SQLite and mocks) are fast and authoritative for domain business logic, but physically cannot verify cross-process boundaries:
- Subprocess Git hooks forked by `git-receive-pack` cannot communicate with Python in-memory mock objects; they require live Unix domain sockets.
- SQLite ignores foreign key and check constraints that PostgreSQL strictly enforces.
- Mocks cannot validate binary `pkt-line` protocol framing during OpenSSH dispatches.

We need a lightweight, reproducible testbed to verify multi-daemon wire protocols and end-to-end scenarios.

## Decision
We adopt unprivileged, directory-isolated daemon orchestration (`.of/create`) as the scenario testbed and developer workbench:
1. **Unprivileged User-Space:** Services (`postgres`, `sshd`, server) execute as the unprivileged user on high offset ports and local Unix sockets without root or sudo.
2. **Strict Directory Invariants:** Every instance (`.of/i/<id>/`) is completely self-contained; teardown and reset are idempotent and state never pollutes the host or `$HOME`.
3. **Persistent Workbench:** Daemons remain running on failure so developers can inspect raw database and log state with native tools (`psql`, `curl`, `git`).
4. **Zero PyPI Footprint:** Orchestration is handled via minimal project scripts (`.of/`) without introducing test-library dependencies to `pyproject.toml`.

Fast in-memory unit tests (`make test`) remain the primary daily loop for domain business logic.

## Consequences

**Positive:**
- Verifies real wire protocols and socket IPC without root or sudo privileges.
- Provides a shared, reproducible medium for engineers to demonstrate and verify complex scenarios (~1.5s execution).
- Eliminates test-library drift and PyPI dependency churn.
- Leaves a live interactive environment for post-mortem debugging.

**Negative:**
- Local execution requires host system binaries (`postgres`, `sshd`). Mitigated by the single-container étalon runner (`.of/run_in_etalon`).

## Considered Options

- **In-Memory Mocks / Pytest Fixtures** - Rejected because external Git hook subprocesses cannot communicate with Python mock objects over Unix domain sockets.
- **Docker Compose / Testcontainers** - Rejected because rootless cross-container Unix socket sharing fails on subuid/SELinux permissions, and container orchestration adds heavy startup overhead.
- **Dedicated Systemd / VMs** - Rejected due to requiring root/sudo and heavy startup overhead.

## Assumptions
- PostgreSQL and OpenSSH continue to support unprivileged user-space execution via custom config flags.

Detailed harness invariants reside in `.of/README.md`; developer workflows reside in `docs/testing/workbench.md`.
