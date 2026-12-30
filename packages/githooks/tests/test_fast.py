#!/usr/bin/env python3
"""YaPOC Git Hooks functional fast integration tests using native Git CLI."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

# Ensure tests directory is in sys.path for direct execution
sys.path.insert(0, str(Path(__file__).resolve().parent))

from base import (
    GitHooksTestCaseBase,
    run_git,
    wgit_commit,
)


class TestFastGitHooksSha1(GitHooksTestCaseBase):
    """Functional test cases verifying server-side hook policies (SHA-1)."""

    object_format = "sha1"

    def test_01_reject_osc_directory(self) -> None:
        """Test that committing files inside .osc directory is rejected."""
        osc_dir = self.working_copy_path / ".osc"
        osc_dir.mkdir(parents=True, exist_ok=True)
        (osc_dir / ".keep").touch()

        tc_name = "initial commit containing the .osc file"
        # Push should be rejected by pre-receive hook; discard_prohibited=True
        # cleans the unpushed commit so subsequent test cases start clean.
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .osc, but push succeeded: {output}",
        )
        # Ensure working tree was cleaned after rejection
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_02_reject_obsinfo_file(self) -> None:
        """Test that committing a file with .obsinfo suffix is rejected."""
        (self.working_copy_path / "package.obsinfo").touch()

        tc_name = "add file with .obsinfo suffix"
        # Push should be rejected by pre-receive hook and discarded
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .obsinfo, but push succeeded: "
            f"{output}",
        )
        # Ensure working tree was cleaned after rejection
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_03_allow_obsinfo_in_allowlist_exception(self) -> None:
        """Test that file listed in _allow_files_commit is accepted."""
        # Create _allow_files_commit with allowlist entry
        allow_file = self.working_copy_path / "_allow_files_commit"
        allow_file.write_text(
            "# Exceptions from blocklist\n"
            "allowed/package.obsinfo\n",
            encoding="utf-8",
        )
        allowed_dir = self.working_copy_path / "allowed"
        allowed_dir.mkdir(parents=True, exist_ok=True)
        (allowed_dir / "package.obsinfo").touch()

        tc_name = "add _allow_files_commit and allowed/package.obsinfo"
        # Positive test case: should be accepted via _allow_files_commit
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed for allowed exception: {output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_04_reject_obscpio_file_in_subdir(self) -> None:
        """Test that committing a .obscpio file in a subdir is rejected."""
        subdir = self.working_copy_path / "subdir"
        subdir.mkdir(parents=True, exist_ok=True)
        (subdir / "archive.obscpio").touch()

        tc_name = "add file with .obscpio suffix in a subdir"
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .obscpio, but push succeeded: "
            f"{output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_05_allow_obsinfo_bak_file(self) -> None:
        """Test that a file ending in .obsinfo.bak is accepted."""
        (self.working_copy_path / "package.obsinfo.bak").touch()

        tc_name = "add file ending in .obsinfo.bak"
        # Positive test case: commit should succeed and remain in history
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_06_allow_obscpio_prefix_file(self) -> None:
        """Test that a file with obscpio prefix and .py suffix is accepted."""
        (self.working_copy_path / "obscpio_prefix.py").touch()

        tc_name = "add file with obscpio prefix and .py suffix"
        # Positive test case: should succeed and remain in history
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_07_allow_file_ending_with_dot_osc(self) -> None:
        """Test that a regular file named test.osc is accepted."""
        (self.working_copy_path / "test.osc").touch()

        tc_name = "add regular file named test.osc"
        # Positive test case: file test.osc is not a directory
        success, output = wgit_commit(
            self.working_copy_path,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")

    def test_08_reject_multicommit_first_forbidden_second_clean(
        self,
    ) -> None:
        """Test push of 2 commits: first forbidden, second clean."""
        # Query current HEAD commit hash via git CLI
        rev_res = run_git(
            ["rev-parse", "HEAD"],
            cwd=self.working_copy_path,
            check=False,
        )
        initial_commit = (
            rev_res.stdout.strip() if rev_res.returncode == 0 else None
        )

        # Prepare first commit containing a prohibited file (.obsinfo)
        forbidden_file = self.working_copy_path / "first_forbidden.obsinfo"
        forbidden_file.touch()
        run_git(["add", "-A"], cwd=self.working_copy_path)
        run_git(
            ["commit", "-m", "commit 1: add forbidden file"],
            cwd=self.working_copy_path,
        )

        # Prepare second commit containing clean changes only
        clean_file = self.working_copy_path / "second_clean.txt"
        clean_file.write_text("clean content\n", encoding="utf-8")
        run_git(["add", "-A"], cwd=self.working_copy_path)
        run_git(
            ["commit", "-m", "commit 2: clean commit"],
            cwd=self.working_copy_path,
        )

        # Attempt to push both commits in a single push operation
        push_res = run_git(["push"], cwd=self.working_copy_path, check=False)
        success = (push_res.returncode == 0)
        push_output = f"{push_res.stdout}\n{push_res.stderr}"

        # Revert local working tree and branch back to pre-test state
        if initial_commit:
            run_git(
                ["reset", "--hard", initial_commit],
                cwd=self.working_copy_path,
            )
        else:
            run_git(
                ["update-ref", "-d", "HEAD"],
                cwd=self.working_copy_path,
                check=False,
            )
            run_git(["rm", "-rf", "."], cwd=self.working_copy_path, check=False)
        run_git(["clean", "-fdx"], cwd=self.working_copy_path)

        self.assertFalse(
            success,
            f"Expected push rejection when first commit contains "
            f"forbidden file, but push succeeded: {push_output}",
        )
        status = run_git(["status", "--short"], cwd=self.working_copy_path)
        self.assertEqual(status.stdout.strip(), "")


class TestFastGitHooksSha256(TestFastGitHooksSha1):
    """Functional test cases verifying server-side hook policies (SHA-256)."""

    object_format = "sha256"


if __name__ == "__main__":
    unittest.main()
