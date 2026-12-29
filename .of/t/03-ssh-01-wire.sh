#!/bin/bash
# 03-ssh-01-wire.sh - Unprivileged OpenSSH wire transport test for obs_flow_git_ssh
set -euo pipefail

thisdir="$(cd "$(dirname "${BASH_SOURCE[0]}")" >/dev/null 2>&1 && pwd -P)"
repo_root="$(cd "$thisdir/../.." >/dev/null 2>&1 && pwd -P)"

SSHD_BIN=$(command -v sshd 2>/dev/null || command -v /usr/sbin/sshd 2>/dev/null || true)
if [ -z "$SSHD_BIN" ]; then
    echo "Warning: OpenSSH daemon (sshd) binary not found; skipping ssh smoke test"
    exit 0
fi

# 1. Initialize instance via .of/create (using strict instance directory isolation)
of=$(.of/create 1)

echo "--- 1. Initialized workbench instance at $of ---"

# 2. Generate client test key inside instance's dt/ directory
if [ ! -f "$of/dt/client_key" ]; then
    ssh-keygen -t ed25519 -f "$of/dt/client_key" -N "" -q
    chmod 0600 "$of/dt/client_key"
fi
client_pub=$(cat "$of/dt/client_key.pub")

# 3. Create standalone wrapper script inside instance's dt/ directory
cat > "$of/dt/git_shell_wrapper.py" <<EOF
#!/usr/bin/env python3
import os
import sys
from pathlib import Path

sys.path.insert(0, "$repo_root/packages/git-ssh/src")
from obs_flow_git_ssh import handle_git_ssh_command

def resolve_repo(project: str, package: str | None) -> Path:
    repos_base = Path("$of/dt/repos")
    if package:
        target = repos_base / project / f"{package}.git"
    else:
        target = repos_base / f"{project}.git"

    if not target.exists():
        raise FileNotFoundError(f"Repository '{target}' not found")
    return target

cmd_str = os.environ.get("SSH_ORIGINAL_COMMAND", "")
sys.exit(handle_git_ssh_command(
    command_str=cmd_str,
    resolve_repo=resolve_repo,
    env={"OBS_FLOW_USER": sys.argv[1] if len(sys.argv) > 1 else "unknown"},
))
EOF
chmod +x "$of/dt/git_shell_wrapper.py"

# 4. Generate authorized_keys entry via obs_flow_git_ssh formatting
python3 -c "
import sys
sys.path.insert(0, '$repo_root/packages/git-ssh/src')
from obs_flow_git_ssh import format_authorized_keys_entry
entry = format_authorized_keys_entry(
    '''$client_pub''',
    '''$of/dt/git_shell_wrapper.py testuser'''
)
print(entry)
" > "$of/dt/authorized_keys"
chmod 0600 "$of/dt/authorized_keys"

# 5. Initialize bare test repository in $of/dt/repos
bare_repo="$of/dt/repos/testprj/package.git"
mkdir -p "$of/dt/repos/testprj"
rm -rf "$bare_repo"
git init --bare "$bare_repo" >/dev/null

# 6. Start unprivileged OpenSSH daemon using instance's sshd subsystem
"$of/sshd/start"

ssh_addr=$("$of/print_ssh_address")
echo "--- 2. OpenSSH daemon running at $ssh_addr ---"

export GIT_SSH_COMMAND="ssh -i $of/dt/client_key -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o BatchMode=yes"

# 7. Execute real git clone over SSH
clone_dir="$of/dt/clone"
rm -rf "$clone_dir"
echo "--- 3. Testing git clone over OpenSSH ---"
git clone "$ssh_addr/testprj/package.git" "$clone_dir"

# 8. Create a commit and push over SSH
echo "--- 4. Testing git push over OpenSSH ---"
cd "$clone_dir"
git config user.name "Test User"
git config user.email "test@example.com"
echo "Commit payload created at $(date)" > testfile.txt
git add testfile.txt
git commit -m "First commit over OpenSSH transport"

# Push to bare repo over SSH
git push origin master 2>&1 || git push origin main 2>&1

# 9. Verify commit arrived in the bare repository
commit_count=$(git --git-dir="$bare_repo" rev-list --count HEAD)
if [ "$commit_count" -ne 1 ]; then
    echo "Error: Expected 1 commit in bare repository, found $commit_count" >&2
    exit 1
fi

echo "--- 5. Commit verified in bare repository ---"
git --git-dir="$bare_repo" log -1 --oneline

echo "OpenSSH wire transport test (03-ssh-01-wire.sh) passed successfully!"
