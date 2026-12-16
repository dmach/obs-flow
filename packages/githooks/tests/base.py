#!/usr/bin/env python3
"""Shared test base class and utilities for YaPOC Git Hooks test suite."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from typing import Any
import unittest

import git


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

# Target bare repository and test working copy paths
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
NODE_REPO_URL = os.environ.get(
    "NODE_REPO_URL",
    "https://github.com/nodejs/node",
)


def get_node_cache_path() -> Path:
    """Return local cache directory path for node stress testing."""
    if "NODE_CACHE_DIR" in os.environ:
        return Path(os.environ["NODE_CACHE_DIR"])
    # Prefer /var/tmp over /tmp to avoid tmpfs size constraints in test VMs
    var_tmp = Path("/var/tmp")
    if var_tmp.is_dir() and os.access(var_tmp, os.W_OK):
        return var_tmp / "node-stress-cache.git"
    return Path.home() / ".cache" / "yapoc" / "node-stress-cache.git"


def ensure_node_repository() -> git.Repo:
    """Ensure node repository is cloned locally and return git.Repo."""
    cache_path = get_node_cache_path()

    # Reuse existing cache if valid
    if cache_path.exists():
        try:
            repo = git.Repo(str(cache_path))
            if not repo.bare or repo.head.is_valid():
                return repo
        except Exception:
            # Recreate corrupt cache
            shutil.rmtree(cache_path, ignore_errors=True)

    cache_path.parent.mkdir(parents=True, exist_ok=True)
    depth_val = os.environ.get("NODE_CLONE_DEPTH")
    clone_kwargs: dict[str, Any] = {"bare": True}
    if depth_val and depth_val.isdigit():
        clone_kwargs["depth"] = int(depth_val)

    # Perform bare clone to preserve storage and memory
    return git.Repo.clone_from(
        url=NODE_REPO_URL,
        to_path=str(cache_path),
        **clone_kwargs,
    )


def discard_current_commit(repo: git.Repo) -> None:
    """Discard the most recent commit and restore a pristine working tree.

    If the commit has a parent, a hard reset to HEAD~1 restores the
    tree. If the commit is the root commit (no parent exists), the HEAD
    ref is deleted to restore the unborn branch state, and all tracked
    and untracked files are wiped.
    """
    try:
        # Check if HEAD has at least one parent commit
        has_parent = len(repo.head.commit.parents) > 0
    except (ValueError, git.exc.GitCommandError):
        # HEAD is unborn or invalid (e.g. root commit rejected)
        has_parent = False

    if has_parent:
        # Hard reset back to parent commit
        repo.git.reset("--hard", "HEAD~1")
    else:
        # Root commit on initial branch: delete ref to return to unborn state
        repo.git.update_ref("-d", "HEAD")
        # Untrack files from index and clean working tree
        try:
            repo.git.rm("-rf", ".", ignore_unmatch=True)
        except git.exc.GitCommandError:
            pass

    # Clean any leftover untracked or ignored files
    repo.git.clean("-fdx")


def wgit_commit(
    repo: git.Repo,
    message: str,
    discard_prohibited: bool = False,
) -> tuple[bool, str]:
    """Stage changes, commit, and push to the remote repository.

    Parameters:
        repo: git.Repo instance for the local working copy.
        message: Git commit message.
        discard_prohibited: If True and push is rejected, discards
            the local commit and cleans the working tree.

    Returns:
        tuple of (success: bool, output: str)
    """
    # Stage all changes (new, modified, deleted)
    repo.git.add(A=True)

    # Create the local commit
    repo.git.commit("-m", message)

    # Attempt to push commit to remote repository
    try:
        push_output = repo.git.push()
        return True, str(push_output)
    except git.exc.GitCommandError as exc:
        # Push was rejected by server hook or remote
        if discard_prohibited:
            discard_current_commit(repo)
        return False, f"{exc.stdout}\n{exc.stderr}"


class GitHooksTestCaseBase(unittest.TestCase):
    """Base test case setting up target bare repository and cloned workspace."""

    repo: git.Repo

    @classmethod
    def setUpClass(cls) -> None:
        """Prepare working copy and configure identity locally."""
        # Isolate Git executions from the user's global ~/.gitconfig
        os.environ["GIT_CONFIG_GLOBAL"] = "/dev/null"

        # Re-initialize target bare repository if writable to reset commits
        if GIT_TEST_REPO_PATH.exists():
            if os.access(GIT_TEST_REPO_PATH, os.W_OK):
                for item in ("refs", "objects"):
                    target = GIT_TEST_REPO_PATH / item
                    if target.exists():
                        shutil.rmtree(target)
            else:
                apath = GIT_TEST_REPO_PATH.resolve()
                raise unittest.SkipTest(
                    f"Target repository {apath} exists but is not writeable"
                )
        else:
            GIT_TEST_REPO_PATH.mkdir(parents=True, exist_ok=True)

        subprocess.run(
            ["git", "-C", str(GIT_TEST_REPO_PATH), "init", "--bare"],
            check=True,
            capture_output=True,
        )

        # Allow shallow updates if node cache was cloned with limited depth
        subprocess.run(
            [
                "git",
                "-C",
                str(GIT_TEST_REPO_PATH),
                "config",
                "receive.shallowUpdate",
                "true",
            ],
            check=True,
            capture_output=True,
        )

        # Install pre-receive hook into target bare repository
        hooks_dir = GIT_TEST_REPO_PATH / "hooks"
        hooks_dir.mkdir(parents=True, exist_ok=True)
        hook_target = hooks_dir / "pre-receive"
        hook_src = REPO_ROOT / "src" / "pre-receive"
        if not hook_src.is_file():
            hook_src = REPO_ROOT / "pre-receive"
        if hook_target.exists() or hook_target.is_symlink():
            hook_target.unlink()
        try:
            hook_target.symlink_to(hook_src.resolve())
        except OSError:
            shutil.copy2(hook_src, hook_target)
        hook_target.chmod(0o755)

        # Re-create fresh working copy directory to avoid stale state
        if WORKING_COPY_PATH.exists():
            shutil.rmtree(WORKING_COPY_PATH)
        WORKING_COPY_PATH.parent.mkdir(parents=True, exist_ok=True)

        # Clone target bare repository using GitPython
        cls.repo = git.Repo.clone_from(
            url=str(GIT_TEST_REPO_PATH),
            to_path=str(WORKING_COPY_PATH),
        )

        # Configure git identity locally inside the test repository only
        # Never mutate developer or environment global ~/.gitconfig
        cls.repo.git.config("user.name", "Kanku User")
        cls.repo.git.config("user.email", "nobody@kanku.info")
