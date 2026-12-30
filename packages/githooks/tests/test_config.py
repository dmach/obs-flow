#!/usr/bin/env python3
"""Unit tests for configuration loading in obs-flow pre-receive hook."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest

# Ensure src directory is on sys.path to import oflow_git
SRC_DIR = Path(__file__).resolve().parent.parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from oflow_git import DEFAULT_BLOCK_PATTERNS, OflowGit


class TestConfigLoading(unittest.TestCase):
    """Test suite verifying BLOCK_PATTERNS configuration loading."""

    def test_missing_config_falls_back_to_defaults(self) -> None:
        """Verify missing config file returns DEFAULT_BLOCK_PATTERNS."""
        non_existent = Path("/non/existent/path/to/patterns.conf")
        evaluator = OflowGit(config_path=non_existent)
        self.assertEqual(
            evaluator.block_patterns,
            list(DEFAULT_BLOCK_PATTERNS),
        )

    def test_custom_config_file_parsing(self) -> None:
        """Verify parsing strips blank lines and comments."""
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write(
                "# Header comment\n"
                "\n"
                "(^|/)custom_dir(/|$)\n"
                "# Another comment\n"
                "\\.secret$\n"
            )
            tmp_path = Path(tmp.name)

        try:
            evaluator = OflowGit(config_path=tmp_path)
            self.assertEqual(
                evaluator.block_patterns,
                [r"(^|/)custom_dir(/|$)", r"\.secret$"],
            )
        finally:
            tmp_path.unlink()

    def test_empty_config_falls_back_to_defaults(self) -> None:
        """Verify empty config file (or only comments) returns defaults."""
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write("# Only comments\n\n   \n")
            tmp_path = Path(tmp.name)

        try:
            evaluator = OflowGit(config_path=tmp_path)
            self.assertEqual(
                evaluator.block_patterns,
                list(DEFAULT_BLOCK_PATTERNS),
            )
        finally:
            tmp_path.unlink()

    def test_env_var_override(self) -> None:
        """Verify OBS_FLOW_GITHOOKS_PATTERNS env var overrides default."""
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write("\\.env$\n")
            tmp_path = Path(tmp.name)

        old_env = os.environ.get("OBS_FLOW_GITHOOKS_PATTERNS")
        try:
            os.environ["OBS_FLOW_GITHOOKS_PATTERNS"] = str(tmp_path)
            evaluator = OflowGit(config_path=tmp_path)
            self.assertEqual(evaluator.block_patterns, [r"\.env$"])
        finally:
            if old_env is not None:
                os.environ["OBS_FLOW_GITHOOKS_PATTERNS"] = old_env
            else:
                os.environ.pop("OBS_FLOW_GITHOOKS_PATTERNS", None)
            tmp_path.unlink()


if __name__ == "__main__":
    unittest.main()
