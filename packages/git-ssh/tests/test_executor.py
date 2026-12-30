import io
import json
import os
import subprocess
import sys
from pathlib import Path

from obs_flow_git_ssh.executor import handle_git_ssh_command


def _create_working_repo_with_commit(work_dir: Path) -> str:
    """Helper to initialize a local git working directory with one commit."""
    subprocess.run(["git", "init", str(work_dir)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(work_dir), "config", "user.name", "Test"], check=True
    )
    subprocess.run(
        ["git", "-C", str(work_dir), "config", "user.email", "test@example.com"],
        check=True,
    )
    test_file = work_dir / "file.txt"
    test_file.write_text("hello payload")
    subprocess.run(["git", "-C", str(work_dir), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work_dir), "commit", "-m", "initial commit"], check=True
    )
    return (
        subprocess.check_output(["git", "-C", str(work_dir), "rev-parse", "HEAD"])
        .decode()
        .strip()
    )


def test_handle_invalid_command_returns_error():
    stderr = io.StringIO()
    ret = handle_git_ssh_command(
        command_str="bash -i",
        resolve_repo=lambda p, pkg: Path("/tmp"),
        stderr=stderr,
    )
    assert ret == 1
    assert "OBS Flow SSH Error: Command 'bash' not permitted" in stderr.getvalue()


def test_handle_resolver_exception_returns_error():
    stderr = io.StringIO()

    def failing_resolver(p, pkg):
        raise RuntimeError("Database connection failed")

    ret = handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/mypackage.git'",
        resolve_repo=failing_resolver,
        stderr=stderr,
    )
    assert ret == 1
    assert (
        "OBS Flow SSH Error: Repository not found or access denied."
        in stderr.getvalue()
    )


def test_handle_nonexistent_repo_path_returns_error(tmp_path):
    stderr = io.StringIO()
    missing_path = tmp_path / "nonexistent.git"

    ret = handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/mypackage.git'",
        resolve_repo=lambda p, pkg: missing_path,
        stderr=stderr,
    )
    assert ret == 1
    assert "OBS Flow SSH Error: Repository not found." in stderr.getvalue()


def test_handle_binary_stderr_stream():
    stderr = io.BytesIO()
    ret = handle_git_ssh_command(
        command_str="bash -i",
        resolve_repo=lambda p, pkg: Path("/tmp"),
        stderr=stderr,
    )
    assert ret == 1
    assert b"OBS Flow SSH Error: Command 'bash' not permitted" in stderr.getvalue()


def test_handle_missing_git_binary_returns_error(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )
    stderr = io.StringIO()

    ret = handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        git_binary="nonexistent-git-binary-cmd",
        stderr=stderr,
    )
    assert ret == 1
    assert "OBS Flow SSH Error executing git-upload-pack:" in stderr.getvalue()


def test_real_git_upload_pack_execution(tmp_path):
    # Initialize a bare repository
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    r_in, w_in = os.pipe()
    os.write(w_in, b"0000")  # Flush pkt-line simulating immediate client hangup
    os.close(w_in)

    r_out, w_out = os.pipe()

    ret = handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        stdin=r_in,
        stdout=w_out,
    )
    os.close(w_out)
    os.close(r_in)

    out_chunks = []
    while True:
        chunk = os.read(r_out, 4096)
        if not chunk:
            break
        out_chunks.append(chunk)
    os.close(r_out)
    out_data = b"".join(out_chunks)

    assert ret == 0
    # Git upload-pack advertises capabilities or empty ref list
    assert len(out_data) > 0


def test_real_git_receive_pack_execution(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    r_in, w_in = os.pipe()
    os.write(w_in, b"0000")
    os.close(w_in)

    r_out, w_out = os.pipe()

    ret = handle_git_ssh_command(
        command_str="git-receive-pack 'proj/pkg.git'",
        resolve_repo=lambda p, pkg: repo_path,
        stdin=r_in,
        stdout=w_out,
    )
    os.close(w_out)
    os.close(r_in)

    out_chunks = []
    while True:
        chunk = os.read(r_out, 4096)
        if not chunk:
            break
        out_chunks.append(chunk)
    os.close(r_out)
    out_data = b"".join(out_chunks)

    assert ret == 0
    assert len(out_data) > 0


def test_environment_variables_passed_to_hooks(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    work_dir = tmp_path / "work"
    _create_working_repo_with_commit(work_dir)

    # Install a pre-receive hook that checks for injected environment variable
    hooks_dir = tmp_path / "custom_hooks"
    hooks_dir.mkdir()
    hook_file = hooks_dir / "pre-receive"
    hook_marker = tmp_path / "hook_ran.marker"

    hook_file.write_text(
        "#!/bin/sh\n"
        f'if [ "$OBS_FLOW_USER" = "alice" ]; then touch \'{hook_marker}\'; fi\n'
        "exit 0\n"
    )
    hook_file.chmod(0o755)

    # Wrap handle_git_ssh_command as the receive-pack command for a real git push
    wrapper = tmp_path / "wrapper.py"
    wrapper.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path

sys.path[:] = {sys.path!r}
from obs_flow_git_ssh import handle_git_ssh_command

sys.exit(handle_git_ssh_command(
    command_str='git-receive-pack "myproject/myrepo.git"',
    resolve_repo=lambda p, pkg: Path({str(repo_path)!r}),
    hooks_path=Path({str(hooks_dir)!r}),
    env={{"OBS_FLOW_USER": "alice"}},
))
""")
    wrapper.chmod(0o755)

    res = subprocess.run(
        [
            "git",
            "-C",
            str(work_dir),
            "push",
            f"--receive-pack={wrapper}",
            str(repo_path),
            "HEAD:refs/heads/main",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0
    assert hook_marker.exists(), "pre-receive hook was not empirically executed"


def test_failing_hook_aborts_receive_pack(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    work_dir = tmp_path / "work"
    _create_working_repo_with_commit(work_dir)

    # Install failing pre-receive hook
    hooks_dir = tmp_path / "failing_hooks"
    hooks_dir.mkdir()
    hook_file = hooks_dir / "pre-receive"
    hook_file.write_text("#!/bin/sh\necho 'Hook rejected push' >&2\nexit 1\n")
    hook_file.chmod(0o755)

    wrapper = tmp_path / "failing_wrapper.py"
    wrapper.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path

sys.path[:] = {sys.path!r}
from obs_flow_git_ssh import handle_git_ssh_command

sys.exit(handle_git_ssh_command(
    command_str='git-receive-pack "myproject/myrepo.git"',
    resolve_repo=lambda p, pkg: Path({str(repo_path)!r}),
    hooks_path=Path({str(hooks_dir)!r}),
))
""")
    wrapper.chmod(0o755)

    res = subprocess.run(
        [
            "git",
            "-C",
            str(work_dir),
            "push",
            f"--receive-pack={wrapper}",
            str(repo_path),
            "HEAD:refs/heads/main",
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert res.returncode != 0
    assert "Hook rejected push" in res.stderr


def test_real_git_clone_upload_pack_end_to_end(tmp_path):
    # Initialize bare repository with a commit
    bare_path = tmp_path / "server_repo.git"
    subprocess.run(
        ["git", "init", "--bare", str(bare_path)], check=True, capture_output=True
    )

    seed_work = tmp_path / "seed_work"
    commit_sha = _create_working_repo_with_commit(seed_work)
    branch = (
        subprocess.check_output(
            ["git", "-C", str(seed_work), "rev-parse", "--abbrev-ref", "HEAD"]
        )
        .decode()
        .strip()
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(seed_work),
            "push",
            str(bare_path),
            f"HEAD:refs/heads/{branch}",
        ],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "git",
            "--git-dir",
            str(bare_path),
            "symbolic-ref",
            "HEAD",
            f"refs/heads/{branch}",
        ],
        check=True,
        capture_output=True,
    )

    # Wrap handle_git_ssh_command as the upload-pack command for real git clone
    wrapper = tmp_path / "upload_wrapper.py"
    wrapper.write_text(f"""#!{sys.executable}
import sys
from pathlib import Path

sys.path[:] = {sys.path!r}
from obs_flow_git_ssh import handle_git_ssh_command

sys.exit(handle_git_ssh_command(
    command_str='git-upload-pack "myproject/server_repo.git"',
    resolve_repo=lambda p, pkg: Path({str(bare_path)!r}),
))
""")
    wrapper.chmod(0o755)

    clone_dest = tmp_path / "cloned_repo"
    res = subprocess.run(
        [
            "git",
            "clone",
            f"--upload-pack={wrapper}",
            str(bare_path),
            str(clone_dest),
        ],
        check=False,
        capture_output=True,
        text=True,
    )

    assert res.returncode == 0
    cloned_head = (
        subprocess.check_output(["git", "-C", str(clone_dest), "rev-parse", "HEAD"])
        .decode()
        .strip()
    )
    assert cloned_head == commit_sha


def test_nonexistent_hooks_path_returns_error(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )
    missing_hooks = tmp_path / "nonexistent_hooks_dir"
    stderr = io.StringIO()

    ret = handle_git_ssh_command(
        command_str="git-receive-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        hooks_path=missing_hooks,
        stderr=stderr,
    )
    assert ret == 1
    assert "OBS Flow SSH Error: Hooks directory not found." in stderr.getvalue()


def test_git_config_env_vars_filtered(tmp_path, monkeypatch):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "'core.editor=malicious'")
    monkeypatch.setenv("GIT_EXEC_PATH", "/tmp/malicious")
    monkeypatch.setenv("GIT_NAMESPACE", "secret_namespace")
    monkeypatch.setenv("GIT_TRACE", "/tmp/trace.log")
    monkeypatch.setenv("GIT_PROTOCOL", "version=2")
    monkeypatch.setenv("LD_PRELOAD", "/tmp/malicious.so")
    monkeypatch.setenv("DATABASE_URL", "postgres://admin:secret@db:5432/db")
    monkeypatch.setenv("SECRET_KEY", "leaked-server-secret-key")
    monkeypatch.setenv("OBS_FLOW_CUSTOM", "preserved")

    captured_env = {}
    orig_popen = subprocess.Popen

    def mock_popen(args, **kwargs):
        captured_env.update(kwargs.get("env", {}))
        # Call true git version to exit cleanly
        return orig_popen(["git", "--version"], stdout=subprocess.DEVNULL)

    monkeypatch.setattr(subprocess, "Popen", mock_popen)

    handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        env={"OBS_FLOW_CUSTOM": "preserved"},
    )

    assert "GIT_CONFIG_PARAMETERS" not in captured_env
    assert "GIT_EXEC_PATH" not in captured_env
    assert "GIT_NAMESPACE" not in captured_env
    assert "GIT_TRACE" not in captured_env
    assert "LD_PRELOAD" not in captured_env
    # Server secrets must never leak to Git subprocesses or hooks
    assert "DATABASE_URL" not in captured_env
    assert "SECRET_KEY" not in captured_env
    # Safe Git Protocol v2 and caller environment must be preserved
    assert captured_env.get("GIT_PROTOCOL") == "version=2"
    assert captured_env.get("OBS_FLOW_CUSTOM") == "preserved"


def test_extra_safe_env_vars_and_custom_prefixes(tmp_path, monkeypatch):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    monkeypatch.setenv("CUSTOM_SYS_VAR", "system_value")
    monkeypatch.setenv("OTHER_SECRET", "secret_value")

    captured_env = {}
    orig_popen = subprocess.Popen

    def mock_popen(args, **kwargs):
        captured_env.update(kwargs.get("env", {}))
        return orig_popen(["git", "--version"], stdout=subprocess.DEVNULL)

    monkeypatch.setattr(subprocess, "Popen", mock_popen)

    handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        env={
            "MY_PREFIX_VAR": "custom_val",
            "OBS_FLOW_VAR": "default_prefix_val",
            "IGNORED_VAR": "ignored_val",
        },
        extra_safe_env_vars={"CUSTOM_SYS_VAR"},
        allowed_env_prefixes=("MY_PREFIX_",),
    )

    assert captured_env.get("CUSTOM_SYS_VAR") == "system_value"
    assert "OTHER_SECRET" not in captured_env
    assert captured_env.get("MY_PREFIX_VAR") == "custom_val"
    # Because allowed_env_prefixes was overridden to ("MY_PREFIX_",), OBS_FLOW_VAR is not allowed
    assert "OBS_FLOW_VAR" not in captured_env
    assert "IGNORED_VAR" not in captured_env


def test_immutable_banned_prefixes_cannot_be_overridden(tmp_path, monkeypatch):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    monkeypatch.setenv("GIT_CONFIG_SOMETHING", "danger")
    monkeypatch.setenv("LD_LIBRARY_PATH", "/danger/lib")

    captured_env = {}
    orig_popen = subprocess.Popen

    def mock_popen(args, **kwargs):
        captured_env.update(kwargs.get("env", {}))
        return orig_popen(["git", "--version"], stdout=subprocess.DEVNULL)

    monkeypatch.setattr(subprocess, "Popen", mock_popen)

    handle_git_ssh_command(
        command_str="git-upload-pack 'myproject/myrepo.git'",
        resolve_repo=lambda p, pkg: repo_path,
        env={
            "GIT_EXEC_PATH": "/malicious",
            "LD_PRELOAD": "/malicious.so",
        },
        extra_safe_env_vars={"GIT_CONFIG_SOMETHING", "LD_LIBRARY_PATH"},
        allowed_env_prefixes=("GIT_", "LD_"),
    )

    assert "GIT_CONFIG_SOMETHING" not in captured_env
    assert "LD_LIBRARY_PATH" not in captured_env
    assert "GIT_EXEC_PATH" not in captured_env
    assert "LD_PRELOAD" not in captured_env


def test_git_lfs_authenticate_download_success(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    expected_auth = {
        "header": {"Authorization": "Bearer lfs-download-token"},
        "href": "https://lfs.example.com/api/myproject/myrepo",
        "expires_in": 86400,
    }

    recorded_args = []

    def mock_authenticator(project: str, package: str | None, op: str):
        recorded_args.append((project, package, op))
        return expected_auth

    stdout = io.StringIO()
    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' download",
        resolve_repo=lambda p, pkg: repo_path,
        stdout=stdout,
        lfs_authenticator=mock_authenticator,
    )

    assert ret == 0
    assert recorded_args == [("myproject", "myrepo", "download")]
    parsed_output = json.loads(stdout.getvalue())
    assert parsed_output == expected_auth


def test_git_lfs_authenticate_upload_success(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    expected_auth = {
        "header": {"Authorization": "Bearer lfs-upload-token"},
        "href": "https://lfs.example.com/api/myproject/myrepo",
    }

    recorded_args = []

    def mock_authenticator(project: str, package: str | None, op: str):
        recorded_args.append((project, package, op))
        return expected_auth

    stdout = io.BytesIO()
    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' upload",
        resolve_repo=lambda p, pkg: repo_path,
        stdout=stdout,
        lfs_authenticator=mock_authenticator,
    )

    assert ret == 0
    assert recorded_args == [("myproject", "myrepo", "upload")]
    parsed_output = json.loads(stdout.getvalue().decode("utf-8"))
    assert parsed_output == expected_auth


def test_git_lfs_authenticate_with_os_pipe(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    expected_auth = {"href": "https://lfs.example.com/test", "header": {}}

    r_out, w_out = os.pipe()

    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' download",
        resolve_repo=lambda p, pkg: repo_path,
        stdout=w_out,
        lfs_authenticator=lambda proj, pkg, op: expected_auth,
    )
    os.close(w_out)

    raw_data = os.read(r_out, 4096)
    os.close(r_out)

    assert ret == 0
    assert json.loads(raw_data.decode("utf-8")) == expected_auth


def test_git_lfs_authenticate_disabled_returns_error(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    stderr = io.StringIO()
    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' download",
        resolve_repo=lambda p, pkg: repo_path,
        stderr=stderr,
        lfs_authenticator=None,
    )

    assert ret == 1
    assert "OBS Flow SSH Error: Git LFS authentication is not enabled" in stderr.getvalue()


def test_git_lfs_authenticate_callback_exception_returns_error(tmp_path):
    repo_path = tmp_path / "myrepo.git"
    subprocess.run(
        ["git", "init", "--bare", str(repo_path)], check=True, capture_output=True
    )

    def failing_auth(proj, pkg, op):
        raise PermissionError("User lacks LFS upload permission")

    stderr = io.StringIO()
    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' upload",
        resolve_repo=lambda p, pkg: repo_path,
        stderr=stderr,
        lfs_authenticator=failing_auth,
    )

    assert ret == 1
    assert (
        "OBS Flow SSH Error: LFS authentication failed or access denied"
        in stderr.getvalue()
    )


def test_git_lfs_authenticate_repo_not_found_returns_error(tmp_path):
    missing_path = tmp_path / "nonexistent.git"
    stderr = io.StringIO()

    ret = handle_git_ssh_command(
        command_str="git-lfs-authenticate 'myproject/myrepo.git' download",
        resolve_repo=lambda p, pkg: missing_path,
        stderr=stderr,
        lfs_authenticator=lambda proj, pkg, op: {},
    )

    assert ret == 1
    assert "OBS Flow SSH Error: Repository not found" in stderr.getvalue()
