#!/usr/bin/env python3
"""YaPOC Git Hooks functional fast integration tests using GitPython."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

import git

# Ensure tests directory is in sys.path for direct execution
sys.path.insert(0, str(Path(__file__).resolve().parent))

from base import (
    GitHooksTestCaseBase,
    WORKING_COPY_PATH,
    wgit_commit,
)


class TestFastGitHooks(GitHooksTestCaseBase):
    """Functional test cases verifying server-side hook policies."""

    def test_01_reject_osc_directory(self) -> None:
        """Test that committing files inside .osc directory is rejected."""
        osc_dir = WORKING_COPY_PATH / ".osc"
        osc_dir.mkdir(parents=True, exist_ok=True)
        (osc_dir / ".keep").touch()

        tc_name = "initial commit containing the .osc file"
        # Push should be rejected by pre-receive hook; discard_prohibited=True
        # cleans the unpushed commit so subsequent test cases start clean.
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .osc, but push succeeded: {output}",
        )
        # Ensure working tree was cleaned after rejection
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_02_reject_obsinfo_file(self) -> None:
        """Test that committing a file with .obsinfo suffix is rejected."""
        (WORKING_COPY_PATH / "package.obsinfo").touch()

        tc_name = "add file with .obsinfo suffix"
        # Push should be rejected by pre-receive hook and discarded
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .obsinfo, but push succeeded: "
            f"{output}",
        )
        # Ensure working tree was cleaned after rejection
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_03_allow_obsinfo_in_allowlist_exception(self) -> None:
        """Test that file listed in _allow_files_commit is accepted."""
        # Create _allow_files_commit with allowlist entry
        allow_file = WORKING_COPY_PATH / "_allow_files_commit"
        allow_file.write_text(
            "# Exceptions from blocklist\n"
            "allowed/package.obsinfo\n",
            encoding="utf-8",
        )

        allowed_dir = WORKING_COPY_PATH / "allowed"
        allowed_dir.mkdir(parents=True, exist_ok=True)
        (allowed_dir / "package.obsinfo").touch()

        tc_name = "add _allow_files_commit and allowed/package.obsinfo"
        # Positive test case: should be accepted via _allow_files_commit
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed for allowed exception: {output}",
        )
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_04_reject_obscpio_file_in_subdir(self) -> None:
        """Test that committing a .obscpio file in a subdir is rejected."""
        subdir = WORKING_COPY_PATH / "subdir"
        subdir.mkdir(parents=True, exist_ok=True)
        (subdir / "archive.obscpio").touch()

        tc_name = "add file with .obscpio suffix in a subdir"
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=True,
        )
        self.assertFalse(
            success,
            f"Expected push rejection for .obscpio, but push succeeded: "
            f"{output}",
        )
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_05_allow_obsinfo_bak_file(self) -> None:
        """Test that a file ending in .obsinfo.bak is accepted."""
        (WORKING_COPY_PATH / "package.obsinfo.bak").touch()

        tc_name = "add file ending in .obsinfo.bak"
        # Positive test case: commit should succeed and remain in history
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_06_allow_obscpio_prefix_file(self) -> None:
        """Test that a file with obscpio prefix and .py suffix is accepted."""
        (WORKING_COPY_PATH / "obscpio_generator.py").touch()

        tc_name = "add file with obscpio prefix"
        # Positive test case: commit should succeed and remain in history
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_07_allow_file_ending_with_dot_osc(self) -> None:
        """Test that a regular file named test.osc is accepted."""
        (WORKING_COPY_PATH / "test.osc").touch()

        tc_name = "add file which ends with .osc"
        # Positive test case: commit should succeed and remain in history
        success, output = wgit_commit(
            self.repo,
            tc_name,
            discard_prohibited=False,
        )
        self.assertTrue(
            success,
            f"Expected push to succeed, but push failed: {output}",
        )
        self.assertEqual(self.repo.git.status("--short").strip(), "")

    def test_08_reject_multicommit_first_forbidden_second_clean(
        self,
    ) -> None:
        """Test push of 2 commits: first forbidden, second clean."""
        # Capture current commit hash so we can cleanly revert both
        # local commits if push is rejected, preventing state leakage.
        try:
            initial_commit: str | None = self.repo.head.commit.hexsha
        except (ValueError, git.exc.GitCommandError):
            initial_commit = None

        # Prepare first commit containing a prohibited file (.obsinfo)
        forbidden_file = WORKING_COPY_PATH / "first_forbidden.obsinfo"
        forbidden_file.touch()
        self.repo.git.add(A=True)
        self.repo.git.commit("-m", "commit 1: add forbidden file")

        # Prepare second commit containing clean changes only
        clean_file = WORKING_COPY_PATH / "second_clean.txt"
        clean_file.write_text("clean content\n", encoding="utf-8")
        self.repo.git.add(A=True)
        self.repo.git.commit("-m", "commit 2: clean commit")

        # Attempt to push both commits in a single push operation.
        # The hook must inspect all commits in the push range and reject
        # the push because the first commit introduced a blocked file.
        try:
            push_output = self.repo.git.push()
            success = True
        except git.exc.GitCommandError as exc:
            push_output = f"{exc.stdout}\n{exc.stderr}"
            success = False
        finally:
            # Revert local working tree and branch back to pre-test state
            if initial_commit is not None:
                self.repo.git.reset("--hard", initial_commit)
            else:
                self.repo.git.update_ref("-d", "HEAD")
                try:
                    self.repo.git.rm("-rf", ".", ignore_unmatch=True)
                except git.exc.GitCommandError:
                    pass
            self.repo.git.clean("-fdx")

        self.assertFalse(
            success,
            f"Expected push rejection when first commit contains a "
            f"forbidden file, but push succeeded: {push_output}",
        )
        # Ensure working tree was cleaned after rejection
        self.assertEqual(self.repo.git.status("--short").strip(), "")


if __name__ == "__main__":
    unittest.main()
