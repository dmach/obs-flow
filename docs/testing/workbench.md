# Developer Guide: Executable Scenarios & Local Workbench

> **Core Invariant: No mandatory containers. No mandatory sudo.**  
> Functional systems integration across OpenSSH, PostgreSQL, and Git wire transports executed directly as your standard unprivileged user in ~1.5s.

This guide explains how to run, write, and debug multi-user scenarios and workflows in OBS Flow using the `.of/` workbench.

---

## 1. Overview

OBS Flow coordinates multiple operating system services across real boundaries:
* An unprivileged **PostgreSQL** relational database cluster.
* A live **OpenSSH daemon** (`sshd`) listening on an unprivileged high port.
* Bare **Git repositories** served with Smart HTTP and SSH wire transports.
* An authorization **hook server** (`hooks.sock`) communicating over Unix domain sockets during `git receive-pack`.
* Pre-authenticated CLI, Git, and REST API personas (`admin`, `alice`, `bob`).

The workbench provisions an isolated, fully functional local cluster in ~1 second with zero root/sudo privileges.

---

## 2. Quick Workflow: Testing OpenSSH Locally

```bash
# 1. Provision an isolated instance (defaults to .of/i/1)
of=$(.of/create)

# 2. Boot all daemons (Postgres, SSH on port 8110, Server on 8010)
"$of/start"
"$of/status"

# 3. Create user alice and register an SSH key
"$of/alice/create"
"$of/alice/add_ssh_key"

# 4. Clone repository over OpenSSH using alice's pre-configured SSH key
CLONE_DIR="$of/dt/alice_clone"
"$of/alice/git_ssh" clone "$("$of/print_ssh_address")/package/openSUSE:Factory/osc.git" "$CLONE_DIR"

# 5. Commit and push over SSH
cd "$CLONE_DIR"
git checkout -b private/alice/feature
echo "hello from alice" > feature.txt
git add feature.txt && git commit -m "Add feature over SSH"
"$of/alice/git_ssh" push origin private/alice/feature
```

---

## 3. Running Automated Verification Scenarios

Verification scenarios are plain, executable POSIX shell scripts located in `.of/t/`. They model real user and operator journeys across network boundaries.

```bash
# Run verification scenarios locally:
.of/t/01-smoke-01-instance.sh
.of/t/03-ssh-01-wire.sh
```
*(Note: Full Git Forge scenarios such as `02-http-01-user-git.sh.disabled` and `03-ssh-03-user-git.sh.disabled` will activate once the native Git Forge PR lands in `main`).*

### The Reference Baseline ("Étalon") Environment

If a scenario fails on your machine, you might wonder: **"Is something broken in my `obs-flow` code, or is my host OS environment divergent (experimental PostgreSQL version, custom SSH PAM configs, modified locales)?"**

To resolve this ambiguity, `.of/` provides a certified **reference baseline (étalon)** container running on clean openSUSE Leap:

```bash
.of/run_in_etalon .of/t/03-ssh-01-wire.sh
```

* **Disambiguation / Triage:** If the scenario passes in the reference container but fails on your host, your host's local configuration is the outlier. If it fails in the reference container, you have a genuine defect in `obs-flow`.
* **Zero Host Dependencies:** Also allows contributors on macOS or stripped-down laptops to run verification scenarios without needing local PostgreSQL or OpenSSH server packages installed.
* **Shared Lingua Franca:** Provides an identical reference baseline so engineers can easily speak the same language, reproduce issues, and share automated scenarios without environment discrepancies.

> **Platform Scope:** The workbench is designed and tested strictly for standard Linux environments (openSUSE, SUSE Linux Enterprise, and general Linux distributions). While scripts use standard POSIX primitives, **macOS and BSD hosts are not in focus or actively supported for direct host execution** (due to daemon path divergences, BSD user-space flags, and keychain differences). Contributors on macOS or BSD should run scenarios through the certified Étalon container (`.of/run_in_etalon`) or inside a Linux container/VM.

---

## 4. Triage & Post-Mortem Debugging ("The Warm Workbench")

Traditional test runners immediately invoke `tearDown()` when an assertion fails, wiping the database and leaving only a stack trace.

The workbench preserves running state on failure so you can inspect what went wrong:
* **Query the Database:** Run `"$of/sql"` to inspect database rows with `psql`.
* **Inspect Daemons:** View raw stdout/stderr logs with `cat "$of/.cout"` and `cat "$of/.cerr"`.
* **Inspect Wire Repositories:** Check bare git repository branches in `"$of/dt/git_repos/"`.
* **Check Authorized Keys:** Review OpenSSH key mappings in `cat "$of/dt/authorized_keys"`.
* **List All Instances & Containers:** Run `.of/ps` to view all active/stopped local sandboxes and Étalon containers.
* **Optional Cleanup:** Running cleanup is completely optional because idle instances consume 0% CPU. Run `.of/cleanup` to preview copyable shell commands to stop instances, or `.of/cleanup -f` to execute automatic teardown.

When you are ready to reset, simply invoke `of=$(.of/create)` again—it cleanly stops lingering daemons and resets the instance in one second.

---

## 5. Frequently Asked Questions (FAQ)

### Why not use Podman-Compose or Docker-Compose?
1. **Unix Domain Socket IPC:** Git pre-receive hooks communicate with OBS Flow over a Unix domain socket (`hooks.sock`). In rootless multi-container stacks, volume socket sharing across containers fails due to `subuid`/`subgid` ownership mapping mismatches and SELinux volume labels (`:z`).
2. **Container Overhead & Nesting:** Running multi-container compose stacks inside locked-down developer shells requires complex virtualization permissions and introduces volume/network friction.
3. **Sub-Second Speed:** Booting unprivileged local Unix processes takes ~1 second and uses standard host debuggers (`strace`, `psql`, `gdb`), avoiding container image rebuild overhead.

### Do I need root or sudo privileges?
**No.** Every service—including `/usr/sbin/sshd` and PostgreSQL—executes as your standard unprivileged user. OpenSSH runs with `StrictModes no`, an ephemeral user-owned host key, and custom port configuration (`8110`).

### Does this replace in-memory Pytest?
**No.** In-memory unit tests (`make test` with SQLite and mocks) remain the authoritative, daily feedback loop for domain business logic, data models, and API validation. The `.of/` workbench is strictly reserved for verifying multi-daemon wire protocols and socket IPC that unit tests cannot execute.

### What is the overhead of keeping an instance running?
**Virtually zero.** Idle Unix processes waiting on sockets consume 0.0% CPU and negligible memory. Leaving the instance running allows sub-millisecond CLI calls (`$of/alice/flow`) and removes the need for constant teardown rituals.
