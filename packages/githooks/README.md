# OBS Flow - Git Server Hooks (`githooks`)

This package provides server-side Git hooks for repositories managed by or
integrated with OBS Flow. Its primary component is a Python-based `pre-receive`
hook that enforces file-level policy constraints on pushed commits.

## Features

- **Pattern Blocklist**: Prevents pushing forbidden files and directories
  (e.g., local `.osc/` working directories, raw `.obsinfo`, or `.obscpio`
  metadata archives).
- **Configurable Patterns**: Regex patterns are defined in an external
  configuration file rather than being hardcoded into the script.
- **Dynamic Allowlist**: Individual repositories or packages can exempt
  specific files by committing an `_allow_files_commit` file in the root of
  the commit tree.
- **Zero Third-Party Dependencies**: The hook uses only the Python 3 standard
  library (`sys`, `re`, `subprocess`, `pathlib`) and native `git` commands.
- **Fast Execution**: Traverses incoming commit ranges using native `git log`
  subprocess calls for minimal latency on push operations.

## File Layout

```text
packages/githooks/
├── KankuFile                 # VM environment for development and benchmarks
├── Makefile                  # Build, install, and test targets
├── README.md                 # Package documentation
├── obs-flow-githooks.spec    # RPM package specification
├── pre-receive.patterns      # Default blocklist regex pattern definitions
├── src/
│   └── pre-receive           # Executable Python 3 pre-receive hook script
└── tests/
    ├── base.conf             # Shared path configuration for test execution
    ├── base.py               # Test fixtures and bare repo setup helpers
    ├── test_config.py        # Isolated unit tests for configuration loading
    ├── test_fast.py          # Functional policy enforcement integration tests
    └── test_stress.py        # High-volume stress tests (Node.js history push)
```

## Configuration

### Blocklist (`pre-receive.patterns`)

The hook reads blocked regular expressions from:

```text
/etc/obs-flow/githooks/pre-receive.patterns
```

- Each non-empty line is compiled as a regular expression.
- Lines beginning with `#` are treated as comments and ignored.
- Blank lines are ignored.
- For development or testing, the path can be overridden via the
  `OBS_FLOW_GITHOOKS_PATTERNS` environment variable.
- If the configuration file is missing or unreadable, the hook falls back
  to safe internal defaults (`(^|/)\.osc(/|$)` and `\.(?:obsinfo|obscpio)$`).

### Dynamic Commit Allowlist (`_allow_files_commit`)

If a repository legitimately requires files that match a blocked pattern,
create an `_allow_files_commit` file in the repository root containing exact
relative paths or regex patterns (one per line):

```text
# Exempt specific metadata file
allowed/package.obsinfo
```

The hook reads `_allow_files_commit` directly from the incoming commit tree
(`git show <rev>:_allow_files_commit`) and evaluates exemptions before checking
against `BLOCK_PATTERNS`.

## Installation

### Standard Makefile Installation

Install files into the target hierarchy using standard GNU `DESTDIR`:

```bash
make install DESTDIR=/tmp/staging PREFIX=/usr SYSCONFDIR=/etc
```

This installs:

- **Hook Binary**: `/usr/lib/obs-flow/githooks/pre-receive` (mode `0755`)
- **Configuration**: `/etc/obs-flow/githooks/pre-receive.patterns` (mode `0644`)

### RPM Package

An RPM spec file (`obs-flow-githooks.spec`) is provided:

```bash
rpmbuild -ba obs-flow-githooks.spec
```

The RPM registers the configuration file under `%config(noreplace)` so local
customizations are preserved during package upgrades.

### Server / Forge Deployment

To activate the hook on your Git server or forge:

1. **System-wide (all repos)**:
   ```bash
   git config --system core.hooksPath /usr/lib/obs-flow/githooks
   ```
2. **Per-Repository**:
   Symlink into the target bare repository's `hooks/` directory:
   ```bash
   ln -s /usr/lib/obs-flow/githooks/pre-receive \
       /srv/git/my-repo.git/hooks/pre-receive
   ```
3. **Gitea Custom Hooks**:
   Link the hook into the repository's `custom_hooks/pre-receive.d/` directory.

## Testing

The test suite provides unit and integration coverage:

```bash
# Run unit tests (configuration loading, no external dependencies)
make test_unit

# Run fast functional integration tests (requires python3-GitPython)
make test_fast

# Run full test suite (including Node.js clone stress test)
make test_full
```
