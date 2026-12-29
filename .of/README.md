# OBS Flow Developer Workbench & Testbed (`.of/`)

> **[Manifesto I: The Right to Debug Outside the Container](MANIFESTO.md) • [Manifesto II: In Defense of Grounded Systems](MANIFESTO-2.md)**  
> Real wire protocols, PostgreSQL, OpenSSH, and Git hook IPC running 100% unprivileged in ~1 second.

`.of/` provides a native, zero-dependency developer workbench and multi-daemon integration testbed for OBS Flow. It provisions self-contained, unprivileged instances running real daemons (PostgreSQL, OpenSSH, Django-bolt, and Unix hook sockets) without root, containers, or third-party test libraries.

---

## 1. Quick Start

```bash
# 1. Create instance 1 from the local working tree (defaults to .of/i/1)
of=$(.of/create)

# 2. Start the daemons (Postgres on Unix socket, SSH on 8110, Server on 8010)
"$of/start"
"$of/status"

# 3. Interact via pre-authenticated personas
"$of/alice/flow" pr create openSUSE:Factory/bash --title "Update bash"
"$of/bob/git_ssh" clone "$("$of/print_ssh_address")/package/openSUSE:Factory/bash.git"

# 4. Inspect or query the live database directly
"$of/sql" -c "SELECT username FROM accounts_user;"

# 5. Inspect running instances and containers
.of/ps

# 6. Clean up instances (optional - prints copyable shell commands, or pass -f to execute)
.of/cleanup       # Previews copyable stop & rm commands
.of/cleanup -f    # Executes automatic cleanup
```

---

## 2. Invariant Contracts & Architecture

The workbench is governed by four strict invariants:

### A. Absolute Directory Isolation (`__workdir`)
An instance is strictly forbidden from writing to global paths (`/tmp`, `/var/run`, `$HOME`). Every socket (`hooks.sock`), database cluster (`pg/dt/`), PID file (`.pid`), log (`.cout`, `.cerr`), bare repository (`dt/git_repos/`), and configuration (`conf.env`) is rooted entirely inside `.of/instances/<id>/`.

Teardown or reset is isolated to that directory. There is zero host pollution.

### B. Deterministic Port Offset Math
Ports are never dynamically negotiated. They are calculated deterministically from `port_base.cnf` (default `8000`) and the instance ID (`wid`):
* **HTTP Port:** `port_base + wid * 10` (Instance 1 = `8010`, Instance 2 = `8020`)
* **SSH Port:** `HTTP Port + 100` (Instance 1 = `8110`, Instance 2 = `8120`)
* **PostgreSQL:** Unix domain socket at `.of/instances/<id>/pg/dt/`

This ensures multiple independent instances can run concurrently side-by-side on the same host without port collisions or service discovery machinery.

### C. Zero-Privilege Execution
Every daemon (`postgres`, `sshd`, server) executes as the unprivileged user. OpenSSH runs with `StrictModes no`, a generated local host key, and custom port configuration, allowing full wire-protocol testing without root or `sudo`.

### D. The Persistent Workbench ("Warm Workbench")
Unlike test runners that wipe state on failure, instances stay live after tests or commands finish. If a test fails at step 5:
* Sockets and logs remain open for inspection (`cat $of/.cerr`).
* The database remains running for live triage (`$of/pg/sql`).
* Calling `.of/create [id]` again cleanly terminates old daemons and resets the instance.

---

## 3. Directory Anatomy

```text
.of/
├── create               # Standalone orchestrator script (executable)
├── ps                   # List active and stopped workbench instances
├── cleanup              # Gracefully stop and remove instances
├── MANIFESTO.md         # Manifesto I: The Right to Debug Outside the Container
├── MANIFESTO-2.md       # Manifesto II: In Defense of Grounded Systems
├── README.md            # Technical specification & invariant contract
├── port_base.cnf        # Port base offset configuration (8000)
├── .user/               # Reusable persona templates (admin, alice, bob)
│   ├── add_ssh_key.sh.tmpl
│   ├── api.sh.tmpl
│   ├── create.sh.tmpl
│   ├── flow.sh.tmpl
│   ├── git.sh.tmpl
│   ├── git_ssh.sh.tmpl
│   ├── password.txt.tmpl
│   └── token.txt.tmpl
├── source/              # Service and daemon templates (*.tmpl)
│   ├── pg/              # Bundled unprivileged PostgreSQL templates
│   ├── sshd/            # Bundled unprivileged OpenSSH templates
│   ├── gen_env.sh.tmpl  # Environment configuration generator (conf.env)
│   ├── print_address.sh.tmpl
│   ├── print_ssh_address.sh.tmpl
│   ├── sql.sh.tmpl      # Database query client ($of/sql)
│   ├── start.sh.tmpl    # Monolithic daemon supervisor
│   ├── status.sh.tmpl   # Health check
│   └── stop.sh.tmpl     # Clean shutdown in safe order
├── t/                   # Executable verification scenarios
│   ├── 01-smoke.sh
│   ├── 02-ssh.sh
│   ├── 03-user-git.sh
│   ├── 04-user-git-ssh.sh
│   └── lib/             # Étalon baseline runner and Dockerfile
│
└── instances/           # Runtime instances (gitignored)
    └── 1/               # Stamped-out instance (also accessible via .of/i/1)
```

### The `.of/i -> instances` Symlink
`.of/i` is a tracked symlink pointing to `.of/instances`. This allows typing short, ergonomic paths in the terminal (`.of/i/1/start`) while keeping documentation descriptive (`.of/instances/1/start`).

---

## 4. Stamped-Out Instance Interface

Each stamped-out instance (`$of`) contains executable helper wrappers:

| Helper | Purpose |
|---|---|
| `$of/start` | Boots PostgreSQL, initializes database schema, and starts OpenSSH and the server. |
| `$of/stop` | Gracefully stops the server, OpenSSH daemon, and PostgreSQL cluster. |
| `$of/status` | Health check verifying HTTP responsiveness. |
| `$of/print_address` | Outputs the base HTTP URL (e.g. `http://127.0.0.1:8010`). |
| `$of/print_ssh_address` | Outputs the base SSH URL (e.g. `ssh://<user>@127.0.0.1:8110`). |
| `$of/flow` | Executes `flow` CLI pre-configured with instance token and URL. |
| `$of/manage` | Executes Django `manage.py` against instance settings and database. |
| `$of/sql` | Direct `psql` shortcut to the instance PostgreSQL database. |
| `$of/dump_keys` | Synchronizes database SSH keys to local OpenSSH `authorized_keys`. |
| `$of/admin/`, `alice/`, `bob/` | Pre-authenticated personas (`./flow`, `./git`, `./git_ssh`, `./api`). |
| `$of/pg/sql` | Connects directly to the instance PostgreSQL database. |
| `$of/dt/` | Live data directory: bare git repositories, SSH keys, sockets. |

---

## 5. Execution Modes

### Mode A: Working Tree (Default)
Builds and runs directly from the local repository checkout via `uv run`:
```bash
of=$(.of/create)      # Defaults to instance 1, current repo
of2=$(.of/create 2)   # Instance 2, current repo
```

### Mode B: External Source Checkout
Points to an external git branch or checkout:
```bash
of=$(.of/create 2 ~/obs-flow-feature-branch)
```

### Mode C: Installed System Package (Roadmap / Future Concept)
```bash
# Experimental concept for future packaging verification:
of=$(.of/create 3 system)
```
*Note: Wrapping installed system binaries (`/usr/bin/obs-flow-server`) is an experimental design concept reserved for future RPM/wheel verification. The active and supported mode for development is local source checkout execution.*

---

## 6. Running Scenarios & The Étalon Baseline

Verification scenarios reside in `.of/t/` and are plain executable shell scripts modeling real user workflows:
```bash
# Run on local workstation (~1.5s):
.of/t/01-smoke-01-instance.sh
.of/t/03-ssh-01-wire.sh

# Run against the certified openSUSE Leap reference baseline (étalon):
.of/run_in_etalon .of/t/03-ssh-01-wire.sh
```
*(Note: Additional rich persona scenarios—such as `02-http-01-user-git.sh.disabled` and `03-ssh-03-user-git.sh.disabled`—are included and will activate once the native Git Forge PR lands in `main`).*
If a scenario fails locally, running it via `.of/run_in_etalon` immediately disambiguates whether the failure is a real code bug or local host OS divergence (custom PAM, PostgreSQL version, locales).

The étalon ensures that all engineers share a common reference ground, allowing teams to reproduce and verify complex multi-daemon behaviors with identical results.

> **Platform Scope:** The workbench is built strictly for standard Linux distributions (openSUSE, SLE, and general Linux). macOS and BSD environments are not in focus or actively supported for direct host execution; contributors on those platforms should run scenarios through the certified Étalon container (`.of/run_in_etalon`) or inside a Linux container/VM.

---

## Philosophy & Core Principles

* **[MANIFESTO.md](MANIFESTO.md)** — *Manifesto I: The Right to Debug Outside the Container* (Friction-Free Debugging & Zero Sudo)
* **[MANIFESTO-2.md](MANIFESTO-2.md)** — *Manifesto II: In Defense of Grounded Systems* (Real Primitives over Drifting Test Libraries)
