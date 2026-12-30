#!/usr/bin/env python3
"""YaPOC Git Hooks stress tests using native Git CLI."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

# Ensure tests directory is in sys.path for direct execution
sys.path.insert(0, str(Path(__file__).resolve().parent))

from base import (
    GitHooksTestCaseBase,
    run_git,
)


class TestStressGitHooksSha1(GitHooksTestCaseBase):
    """Stress tests for server-side git hooks performance (SHA-1)."""

    object_format = "sha1"

    def test_00_push_multi_commit_batch(self) -> None:
        """Test pushing a large batch of commits into the bare repository."""
        # Create a dedicated stress branch to leave master untouched
        stress_branch = f"stress-test-{self.object_format}"
        run_git(["checkout", "-b", stress_branch], cwd=self.working_copy_path)

        # Create a batch of 50 synthetic commits to stress test hook
        # evaluation across multiple commit trees without external dependencies
        for idx in range(1, 51):
            test_file = self.working_copy_path / f"stress_file_{idx}.txt"
            test_file.write_text(f"Stress content {idx}\n", encoding="utf-8")
            run_git(["add", "-A"], cwd=self.working_copy_path)
            run_git(
                ["commit", "-m", f"Stress commit {idx}: add test file"],
                cwd=self.working_copy_path,
            )

        push_res = run_git(
            ["push", "origin", stress_branch],
            cwd=self.working_copy_path,
            check=False,
        )
        success = (push_res.returncode == 0)
        push_output = f"{push_res.stdout}\n{push_res.stderr}"

        self.assertTrue(
            success,
            f"Expected batch push of 50 commits to succeed, but failed: "
            f"{push_output}",
        )


class TestStressGitHooksSha256(TestStressGitHooksSha1):
    """Stress tests for server-side git hooks performance (SHA-256)."""

    object_format = "sha256"


if __name__ == "__main__":
    unittest.main()
