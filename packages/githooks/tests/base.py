#!/usr/bin/env python3
"""Shared test base class and utilities for YaPOC Git Hooks test suite."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from typing import Any
import unittest


def load_base_config(conf_path: Path) -> dict[str, str]:
    """Parse shell variable definitions from base.conf.

    Resolves referenced shell variables to stay in sync with
    setup-env.sh and base.conf configuration.
    """
    config: dict[str, str] = {}
    if not conf_path.is_file():
        return config

    with open(conf_path, "r", encoding="utf-8") as f:
        for line in f:
            stripped = line.strip()
            # Ignore empty lines and shell comments
            if not stripped or stripped.startswith("#"):
                continue
            if "=" in stripped:
                key, val = stripped.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                # Expand variable references (e.g. $GIT_REPO_BASE_PATH)
                for pk, pv in config.items():
                    val = val.replace(f"${pk}", pv)
                    val = val.replace(f"${{{pk}}}", pv)
                config[key] = val
    return config


# Locate base.conf from current directory or parent directory
TESTS_DIR = Path(__file__).resolve().parent
BASE_CONF = load_base_config(TESTS_DIR / "base.conf")

# Target bare repository and test working copy base paths
GIT_TEST_REPO_PATH = Path(
    os.environ.get(
        "GIT_TEST_REPO_PATH",
        BASE_CONF.get("GIT_TEST_REPO_PATH", "/srv/git/test-repo.git"),
    )
)
WORKING_COPY_PATH = Path(
    os.environ.get(
        "WORKING_COPY_PATH",
        Path.home() / "git" / BASE_CONF.get(
            "GIT_TEST_REPO_NAME", "test-repo.git"
        ),
    )
)


def get_bare_repo_path(object_format: str = "sha1") -> Path:
    """Return path to the bare git repository for the given hash format."""
    base_dir = GIT_TEST_REPO_PATH.parent
    repo_name = GIT_TEST_REPO_PATH.name
    clean_name = repo_name[:-4] if repo_name.endswith(".git") else repo_name
    return base_dir / f"{clean_name}-{object_format}.git"


def get_working_copy_path(object_format: str = "sha1") -> Path:
    """Return path to the local working copy for the given hash format."""
    base_dir = WORKING_COPY_PATH.parent
    repo_name = WORKING_COPY_PATH.name
    clean_name = repo_name[:-4] if repo_name.endswith(".git") else repo_name
    return base_dir / f"{clean_name}-{object_format}.git"


def run_git(
    args: list[str],
    cwd: Path,
    check: bool = True,
) -> subprocess.CompletedProcess[str]:
    """Execute a git command inside the specified working directory.

    Bypasses third-party library abstractions by invoking the system git
    binary directly via subprocess, ensuring full compatibility with
    any repository object format (SHA-1, SHA-256) and zero dependencies.
    """
    return subprocess.run(
        ["git", "-C", str(cwd)] + args,
        capture_output=True,
        text=True,
        check=check,
    )


def discard_current_commit(working_dir: Path) -> None:
    """Discard the most recent commit and restore a pristine working tree.

    If the commit has a parent, a hard reset to HEAD~1 restores the
    tree. If the commit is the root commit (no parent exists), the HEAD
    ref is deleted to restore the unborn branch state, and all tracked
    and untracked files are wiped.
    """
    # Check if HEAD~1 exists via git rev-parse; works for SHA-1 and SHA-256
    rev_check = run_git(
        ["rev-parse", "--verify", "HEAD~1"],
        cwd=working_dir,
        check=False,
    )
    has_parent = (rev_check.returncode == 0)

    if has_parent:
        # Hard reset back to parent commit
        run_git(["reset", "--hard", "HEAD~1"], cwd=working_dir)
    else:
        # Root commit on initial branch: delete ref to return to unborn state
        run_git(["update-ref", "-d", "HEAD"], cwd=working_dir, check=False)
        # Untrack files from index and clean working tree
        run_git(["rm", "-rf", "."], cwd=working_dir, check=False)

    # Clean any leftover untracked or ignored files
    run_git(["clean", "-fdx"], cwd=working_dir)


def wgit_commit(
    working_dir: Path,
    message: str,
    discard_prohibited: bool = False,
) -> tuple[bool, str]:
    """Stage changes, commit, and push to the remote repository.

    Parameters:
        working_dir: Path to the local working copy directory.
        message: Git commit message.
        discard_prohibited: If True and push is rejected, discards
            the local commit and cleans the working tree.

    Returns:
        tuple of (success: bool, output: str)
    """
    # Stage all changes (new, modified, deleted)
    run_git(["add", "-A"], cwd=working_dir)

    # Create the local commit
    run_git(["commit", "-m", message], cwd=working_dir)

    # Attempt to push commit to remote repository
    push_res = run_git(["push"], cwd=working_dir, check=False)
    if push_res.returncode != 0:
        # Push was rejected by server hook or remote
        if discard_prohibited:
            discard_current_commit(working_dir)
        return False, f"{push_res.stdout}\n{push_res.stderr}"

    return True, push_res.stdout


class GitHooksTestCaseBase(unittest.TestCase):
    """Base test fixture providing isolated bare and working git repos.

    Subclasses specify object_format ("sha1" or "sha256") to run in
    dedicated, isolated bare repositories and working copies.
    """

    object_format: str = "sha1"
    bare_repo_path: Path
    working_copy_path: Path

    @classmethod
    def setUpClass(cls) -> None:
        """Initialize isolated bare repository and clone local working copy."""
        cls.bare_repo_path = get_bare_repo_path(cls.object_format)
        cls.working_copy_path = get_working_copy_path(cls.object_format)

        # Re-initialize target bare repository if writable to reset commits
        if cls.bare_repo_path.exists():
            if os.access(cls.bare_repo_path, os.W_OK):
                for item in ("refs", "objects"):
                    target = cls.bare_repo_path / item
                    if target.exists():
                        shutil.rmtree(target)
            else:
                apath = cls.bare_repo_path.resolve()
                raise unittest.SkipTest(
                    f"Target repository {apath} exists but is not writeable"
                )
        else:
            cls.bare_repo_path.mkdir(parents=True, exist_ok=True)

        # Initialize bare repository with format specific to this test class
        subprocess.run(
            [
                "git",
                "-C",
                str(cls.bare_repo_path),
                "init",
                "--bare",
                f"--object-format={cls.object_format}",
            ],
            check=True,
            capture_output=True,
        )

        # Set default branch name to master to prevent warnings
        subprocess.run(
            [
                "git",
                "-C",
                str(cls.bare_repo_path),
                "config",
                "init.defaultBranch",
                "master",
            ],
            check=True,
            capture_output=True,
        )

        REPO_ROOT = Path(__file__).resolve().parent.parent

        # Install pre-receive hook into target bare repository
        hooks_dir = cls.bare_repo_path / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        hook_source = REPO_ROOT / "src" / "pre-receive"
        hook_target = hooks_dir / "pre-receive"
        shutil.copy2(hook_source, hook_target)
        hook_target.chmod(0o755)

        # Deploy oflow_git package alongside hook for local module resolution
        target_pkg = hooks_dir / "oflow_git"
        if target_pkg.exists():
            shutil.rmtree(target_pkg)
        shutil.copytree(REPO_ROOT / "src" / "oflow_git", target_pkg)

        # Remove existing working copy directory if it exists
        if cls.working_copy_path.exists():
            shutil.rmtree(cls.working_copy_path)

        # Clone target bare repository using native git CLI
        subprocess.run(
            [
                "git",
                "clone",
                str(cls.bare_repo_path),
                str(cls.working_copy_path),
            ],
            check=True,
            capture_output=True,
        )

        # Configure dummy committer credentials in the working copy
        run_git(
            ["config", "user.name", "Kanku Tester"],
            cwd=cls.working_copy_path,
        )
        run_git(
            ["config", "user.email", "kanku-tester@example.com"],
            cwd=cls.working_copy_path,
        )
