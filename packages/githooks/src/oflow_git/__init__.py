"""OBS Flow Git server-side hooks package."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import TextIO

# Default fallback patterns blocking forbidden files or directories.
DEFAULT_BLOCK_PATTERNS: tuple[str, ...] = (
    r"(^|/)\.osc(/|$)",
    r"\.(?:obsinfo|obscpio)$",
)

# Canonical path to configuration file defining blocked patterns.
DEFAULT_CONFIG_PATH = Path(
    os.environ.get(
        "OBS_FLOW_GITHOOKS_PATTERNS",
        "/etc/obs-flow/githooks/pre-receive.patterns",
    )
)


class OflowGit:
    """Pre-receive hook evaluator for OBS Flow git repositories.

    Encapsulates repository object format detection (SHA-1 vs SHA-256),
    blocked regex pattern loading, allowlist checking, and commit validation.
    All runtime configuration is held as instance attributes.
    """

    def __init__(
        self,
        config_path: Path | str | None = None,
        repo_path: Path | str | None = None,
    ) -> None:
        """Initialize hook evaluator and detect repository settings.

        Parameters:
            config_path: Custom path to pattern blocklist configuration file.
            repo_path: Custom path to target git repository directory.
        """
        self.config_path: Path = (
            Path(config_path)
            if config_path is not None
            else DEFAULT_CONFIG_PATH
        )
        self.repo_path: Path = (
            Path(repo_path) if repo_path is not None else Path.cwd()
        )
        self.default_block_patterns: list[str] = list(DEFAULT_BLOCK_PATTERNS)

        # Detect hash algorithm format once for this repository
        self.hash_length, self.zero_commit = self.detect_object_format()

        # Load active block patterns and pre-compile regular expressions
        self.block_patterns: list[str] = self.load_block_patterns()
        self.compiled_patterns: list[re.Pattern[str]] = [
            re.compile(p) for p in self.block_patterns
        ]

    def detect_object_format(self) -> tuple[int, str]:
        """Detect repository hash format, returning (hash_len, zero_commit).

        A Git repository operates under exactly one object format (SHA-1
        or SHA-256) established at creation time, which remains invariant
        throughout all pushes.
        """
        try:
            res = subprocess.run(
                [
                    "git",
                    "-C",
                    str(self.repo_path),
                    "rev-parse",
                    "--show-object-format",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            obj_fmt = res.stdout.strip().lower()
        except (subprocess.CalledProcessError, FileNotFoundError):
            obj_fmt = "sha1"

        hash_len = 64 if obj_fmt == "sha256" else 40
        return hash_len, "0" * hash_len

    def is_zero_commit(self, rev: str) -> bool:
        """Return True if rev matches the repository-wide zero commit."""
        return rev == self.zero_commit

    def load_block_patterns(
        self,
        config_path: Path | str | None = None,
    ) -> list[str]:
        """Read forbidden regex patterns from configuration file or defaults.

        Parses the configuration file line by line, skipping empty lines
        and comments starting with '#'. If the file does not exist or has
        no valid patterns, falls back to default_block_patterns.
        """
        target_path = (
            Path(config_path) if config_path is not None else self.config_path
        )
        if not target_path.is_file():
            return list(self.default_block_patterns)

        patterns: list[str] = []
        try:
            with open(target_path, "r", encoding="utf-8") as f:
                for line in f:
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    patterns.append(stripped)
        except OSError as err:
            print(
                f"[HOOK WARNING] Could not read {target_path}: {err}, "
                "falling back to default block patterns.",
                file=sys.stderr,
            )

        return patterns if patterns else list(self.default_block_patterns)

    def load_allow_files_commit(self, rev: str) -> list[str]:
        """Read allowlist patterns from _allow_files_commit in commit tree.

        Parses the file line by line, ignoring blank lines and comments.
        """
        cmd = [
            "git",
            "-C",
            str(self.repo_path),
            "show",
            f"{rev}:_allow_files_commit",
        ]
        try:
            res = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            patterns: list[str] = []
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                patterns.append(line)
            return patterns
        except subprocess.CalledProcessError:
            return []

    def is_file_allowed(
        self,
        file_path: str,
        allow_patterns: list[str],
    ) -> bool:
        """Check if file matches an explicit exception in _allow_files_commit.

        Normalizes leading/trailing slashes and compares literal path
        or regex pattern against the file path.
        """
        norm_path = file_path.strip("/")
        for pattern in allow_patterns:
            norm_pattern = pattern.strip("/")
            if norm_path == norm_pattern:
                return True
            try:
                if re.search(pattern, file_path):
                    return True
            except re.error:
                continue
        return False

    def get_changed_files(self, oldrev: str, newrev: str) -> list[str]:
        """Retrieve all changed or added files within pushed commit range."""
        if self.is_zero_commit(newrev):
            return []  # Branch deleted

        if self.is_zero_commit(oldrev):
            # New branch: compare against all other existing branches
            cmd = [
                "git",
                "-C",
                str(self.repo_path),
                "log",
                newrev,
                "--name-only",
                "--pretty=format:",
                "--not",
                "--all",
                "--not",
                newrev,
            ]
        else:
            # Existing branch: normal diff range
            cmd = [
                "git",
                "-C",
                str(self.repo_path),
                "log",
                f"{oldrev}..{newrev}",
                "--name-only",
                "--pretty=format:",
            ]

        try:
            result = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                check=True,
            )
            files = {
                line.strip()
                for line in result.stdout.splitlines()
                if line.strip()
            }
            return list(files)
        except subprocess.CalledProcessError:
            return []

    def check_push(self, stdin_stream: TextIO | None = None) -> int:
        """Read pushed refs from stream and validate against block patterns.

        Returns:
            0 if all files in all pushed commits are permitted.
            1 if any file matches a blocked pattern without an allowlist exception.
        """
        stream = stdin_stream if stdin_stream is not None else sys.stdin
        exit_code = 0

        for line in stream:
            parts = line.strip().split()
            # Strictly enforce Git hook spec: <old-value> SP <new-value> SP <ref-name>
            if len(parts) != 3:
                continue
            oldrev, newrev, _refname = parts

            # Validate that hashes conform to repository hash width
            if (
                len(oldrev) != self.hash_length
                or len(newrev) != self.hash_length
            ):
                continue

            changed_files = self.get_changed_files(oldrev, newrev)
            allow_patterns = (
                self.load_allow_files_commit(newrev)
                if not self.is_zero_commit(newrev)
                else []
            )

            for file_path in changed_files:
                # Exceptions from _allow_files_commit take precedence
                if self.is_file_allowed(file_path, allow_patterns):
                    continue

                for pattern in self.compiled_patterns:
                    if pattern.search(file_path):
                        print(
                            f"[PUSH REJECTED] The file '{file_path}' matches "
                            f"blocked pattern: {pattern.pattern}",
                            file=sys.stderr,
                        )
                        exit_code = 1

        return exit_code


def do_prereceive_checks(
    config_path: Path | str | None = None,
    repo_path: Path | str | None = None,
    stdin_stream: TextIO | None = None,
) -> int:
    """Convenience function running pre-receive validation using OflowGit."""
    evaluator = OflowGit(config_path=config_path, repo_path=repo_path)
    return evaluator.check_push(stdin_stream=stdin_stream)
