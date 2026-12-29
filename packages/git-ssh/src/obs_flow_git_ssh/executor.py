import io
import json
import logging
import os
import re
import signal
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

from .parser import parse_ssh_command

logger = logging.getLogger(__name__)

RepoResolver = Callable[[str, str | None], Path | str]
LfsAuthenticator = Callable[[str, str | None, str], dict[str, Any]]

# Regex for safe Git Wire Protocol v2 negotiation
GIT_PROTOCOL_REGEX = re.compile(r"^version=[12](?::[a-zA-Z0-9_\-]+=[a-zA-Z0-9_\-]+)*$")

IMMUTABLE_BANNED_ENV_PREFIXES = ("GIT_", "LD_")

SAFE_SYSTEM_ENV_VARS = {
    "PATH",
    "HOME",
    "USER",
    "LOGNAME",
    "TMPDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "LC_MESSAGES",
    "SSH_CONNECTION",
    "SSH_CLIENT",
    "SSH_TTY",
    "TZ",
}


def _write_error(stream: Any, msg: bytes | str) -> None:
    """Safely write an error message to a text or binary output stream."""
    if stream is None:
        return
    try:
        if isinstance(stream, int):
            encoded = msg if isinstance(msg, bytes) else msg.encode("utf-8", errors="replace")
            os.write(stream, encoded)
            return

        if isinstance(msg, bytes):
            try:
                stream.write(msg)
            except TypeError:
                stream.write(msg.decode("utf-8", errors="replace"))
        else:
            try:
                stream.write(msg)
            except TypeError:
                stream.write(msg.encode("utf-8", errors="replace"))
        if hasattr(stream, "flush"):
            stream.flush()
    except OSError:
        pass


def _cleanup_process(proc: subprocess.Popen) -> None:
    """Ensure child process and its process group are cleanly terminated and reaped."""
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(timeout=1)
        except (subprocess.TimeoutExpired, ProcessLookupError, OSError):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait(timeout=1)
            except (subprocess.TimeoutExpired, ProcessLookupError, OSError):
                pass


def handle_git_ssh_command(
    command_str: str,
    resolve_repo: RepoResolver,
    env: dict[str, str] | None = None,
    hooks_path: Path | str | None = None,
    git_binary: str = "git",
    stdin: IO[bytes] | Any | None = None,
    stdout: IO[bytes] | Any | None = None,
    stderr: IO[str] | Any | None = None,
    extra_safe_env_vars: set[str] | None = None,
    allowed_env_prefixes: tuple[str, ...] = ("OBS_FLOW_",),
    lfs_authenticator: LfsAuthenticator | None = None,
) -> int:
    """Execute git-upload-pack, git-receive-pack, or git-lfs-authenticate for an SSH session.

    Args:
        command_str: Original SSH command (typically from SSH_ORIGINAL_COMMAND).
        resolve_repo: Callable mapping (project_param, package_param) to local Path or str.
        env: Optional dictionary of environment variables to pass to the Git subprocess.
        hooks_path: Optional path to Git hooks directory to enforce with core.hooksPath on receive-pack.
        git_binary: Path or name of the git executable (defaults to "git").
        stdin: Optional OS stream or file descriptor for stdin (defaults to sys.stdin.buffer or sys.stdin).
            Must have a valid OS file descriptor (fileno) for subprocess kernel streaming.
        stdout: Optional OS stream or file descriptor for stdout (defaults to sys.stdout.buffer or sys.stdout).
            Must have a valid OS file descriptor (fileno) for subprocess kernel streaming.
        stderr: Optional stream or OS fd for stderr (defaults to sys.stderr).
        extra_safe_env_vars: Optional set of additional system environment variable names to inherit.
        allowed_env_prefixes: Allowed prefixes for environment variables passed via `env`.
        lfs_authenticator: Optional callback for git-lfs-authenticate requests.

    Returns:
        Process exit code (0 for success, non-zero for errors).
    """
    err_out = stderr or sys.stderr

    try:
        cmd, project_param, package_param, operation = parse_ssh_command(command_str)
    except ValueError as e:
        _write_error(err_out, f"OBS Flow SSH Error: {e}\n")
        return 1

    try:
        repo_path = resolve_repo(project_param, package_param)
    except Exception:
        logger.exception(
            "Error resolving repository for %s/%s", project_param, package_param
        )
        _write_error(
            err_out, "OBS Flow SSH Error: Repository not found or access denied.\n"
        )
        return 1

    if not isinstance(repo_path, Path):
        repo_path = Path(repo_path)
    repo_path = repo_path.resolve()

    if not repo_path.is_dir():
        logger.error(
            "Repository path '%s' does not exist or is not a directory on disk",
            repo_path,
        )
        _write_error(err_out, "OBS Flow SSH Error: Repository not found.\n")
        return 1

    # Handle Git LFS authentication requests without invoking Git subprocess
    if cmd == "git-lfs-authenticate":
        if lfs_authenticator is None:
            _write_error(
                err_out, "OBS Flow SSH Error: Git LFS authentication is not enabled.\n"
            )
            return 1

        assert operation is not None
        try:
            auth_result = lfs_authenticator(project_param, package_param, operation)
        except Exception:
            logger.exception(
                "LFS authentication error for %s/%s (%s)",
                project_param,
                package_param,
                operation,
            )
            _write_error(
                err_out,
                "OBS Flow SSH Error: LFS authentication failed or access denied.\n",
            )
            return 1

        out_stream = (
            stdout if stdout is not None else getattr(sys.stdout, "buffer", sys.stdout)
        )
        json_payload = json.dumps(auth_result) + "\n"
        json_bytes = json_payload.encode("utf-8")

        if isinstance(out_stream, int):
            os.write(out_stream, json_bytes)
        else:
            try:
                out_stream.write(json_bytes)
            except TypeError:
                out_stream.write(json_payload)
            if hasattr(out_stream, "flush"):
                out_stream.flush()

        return 0

    # Build a minimal, sanitized environment using an extensible allowlist model.
    # Never inherit arbitrary server secrets (e.g. DATABASE_URL, SECRET_KEY) from os.environ.
    safe_system_vars = SAFE_SYSTEM_ENV_VARS | (extra_safe_env_vars or set())
    prefixes = (
        allowed_env_prefixes
        if allowed_env_prefixes is not None
        else ("OBS_FLOW_",)
    )

    run_env: dict[str, str] = {}

    # Allow safe system environment variables, strictly enforcing the immutable ban on GIT_ and LD_
    for k, v in os.environ.items():
        if k in safe_system_vars and not k.startswith(IMMUTABLE_BANNED_ENV_PREFIXES):
            run_env[k] = v

    # Preserve validated Git Wire Protocol v2 negotiation from os.environ
    git_proto = os.environ.get("GIT_PROTOCOL")
    if git_proto and GIT_PROTOCOL_REGEX.match(git_proto):
        run_env["GIT_PROTOCOL"] = git_proto

    # Add caller-provided environment variables matching allowed prefixes or safe vars,
    # strictly enforcing the immutable ban on GIT_ and LD_ prefixes.
    if env:
        for k, v in env.items():
            if k.startswith(IMMUTABLE_BANNED_ENV_PREFIXES):
                continue
            if any(k.startswith(p) for p in prefixes) or k in safe_system_vars:
                run_env[k] = str(v)

    resolved_hooks_path: Path | None = None
    if hooks_path:
        resolved_hooks_path = Path(hooks_path).resolve()
        if not resolved_hooks_path.is_dir():
            logger.error(
                "Hooks directory '%s' does not exist or is not a directory",
                resolved_hooks_path,
            )
            _write_error(err_out, "OBS Flow SSH Error: Hooks directory not found.\n")
            return 1

    subcmd = "upload-pack" if cmd == "git-upload-pack" else "receive-pack"
    exec_args = [git_binary]
    if resolved_hooks_path:
        exec_args.extend(["-c", f"core.hooksPath={resolved_hooks_path}"])
    exec_args.extend([subcmd, "--", str(repo_path)])

    in_stream = stdin if stdin is not None else getattr(sys.stdin, "buffer", sys.stdin)
    out_stream = (
        stdout if stdout is not None else getattr(sys.stdout, "buffer", sys.stdout)
    )

    active_proc: subprocess.Popen | None = None

    def _sig_handler(signum: int, _frame: Any) -> None:
        if active_proc is not None:
            _cleanup_process(active_proc)
        sys.exit(128 + signum)

    old_handlers: dict[signal.Signals, Any] = {}
    for sig in (signal.SIGTERM, signal.SIGHUP):
        try:
            old_handlers[sig] = signal.signal(sig, _sig_handler)
        except (ValueError, OSError):
            pass

    try:
        err_stream: Any = err_out
        try:
            if hasattr(err_out, "fileno"):
                err_out.fileno()
        except (io.UnsupportedOperation, OSError, AttributeError):
            err_stream = None

        proc = subprocess.Popen(
            exec_args,
            stdin=in_stream,
            stdout=out_stream,
            stderr=err_stream,
            env=run_env,
            start_new_session=True,
        )
        active_proc = proc
        return proc.wait()
    except OSError as e:
        _write_error(err_out, f"OBS Flow SSH Error executing {cmd}: {e}\n")
        return 1
    finally:
        for sig, handler in old_handlers.items():
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass
        if active_proc is not None:
            _cleanup_process(active_proc)
