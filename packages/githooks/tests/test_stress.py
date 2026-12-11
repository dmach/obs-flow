#!/usr/bin/env python3
"""YaPOC Git Hooks stress tests using GitPython."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

import git

# Ensure tests directory is in sys.path for direct execution
sys.path.insert(0, str(Path(__file__).resolve().parent))

from base import (
    GIT_TEST_REPO_PATH,
    GitHooksTestCaseBase,
    ensure_node_repository,
)


class TestStressGitHooks(GitHooksTestCaseBase):
    """Stress tests for server-side git hooks performance."""

    def test_00_clone_and_push_node(self) -> None:
        """Test cloning nodejs/node and pushing into the bare repository."""
        # Ensure node repository is cloned locally to stress test hooks
        node_repo = ensure_node_repository()
        target_path = str(GIT_TEST_REPO_PATH.resolve())

        # Push to target bare repository; pre-receive hook inspects commits
        # We push to refs/heads/main so refs/heads/master remains clean
        # for subsequent functional test cases.
        ref_spec = "HEAD:refs/heads/main"

        try:
            push_output = node_repo.git.push(
                target_path,
                ref_spec,
            )
            success = True
        except git.exc.GitCommandError as exc:
            push_output = f"{exc.stdout}\n{exc.stderr}"
            success = False

        self.assertTrue(
            success,
            f"Expected push of nodejs/node to succeed, but failed: "
            f"{push_output}",
        )


if __name__ == "__main__":
    unittest.main()
