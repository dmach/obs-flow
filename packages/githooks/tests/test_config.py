#!/usr/bin/env python3
"""Unit tests for configuration loading in obs-flow pre-receive hook."""

from __future__ import annotations

from importlib.machinery import SourceFileLoader
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest

# Locate src directory and dynamically load pre-receive hook script
HOOKS_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = HOOKS_DIR / "src"
HOOK_SCRIPT = SRC_DIR / "pre-receive"

loader = SourceFileLoader("pre_receive", str(HOOK_SCRIPT))
spec = importlib.util.spec_from_loader("pre_receive", loader)
if spec is None:
    raise ImportError(f"Cannot create module spec for {HOOK_SCRIPT}")
pre_receive = importlib.util.module_from_spec(spec)
loader.exec_module(pre_receive)


class TestConfigLoading(unittest.TestCase):
    """Test suite verifying BLOCK_PATTERNS configuration loading."""

    def test_missing_config_falls_back_to_defaults(self) -> None:
        """Verify missing config file returns DEFAULT_BLOCK_PATTERNS."""
        non_existent = Path("/non/existent/path/to/patterns.conf")
        patterns = pre_receive.load_block_patterns(config_path=non_existent)
        self.assertEqual(patterns, pre_receive.DEFAULT_BLOCK_PATTERNS)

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
            patterns = pre_receive.load_block_patterns(config_path=tmp_path)
            self.assertEqual(patterns, [r"(^|/)custom_dir(/|$)", r"\.secret$"])
        finally:
            tmp_path.unlink()

    def test_empty_config_falls_back_to_defaults(self) -> None:
        """Verify empty config file (or only comments) returns defaults."""
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            delete=False,
        ) as tmp:
            tmp.write("# Only comments\n\n   \n# and blanks\n")
            tmp_path = Path(tmp.name)

        try:
            patterns = pre_receive.load_block_patterns(config_path=tmp_path)
            self.assertEqual(patterns, pre_receive.DEFAULT_BLOCK_PATTERNS)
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
            test_path = Path(os.environ["OBS_FLOW_GITHOOKS_PATTERNS"])
            patterns = pre_receive.load_block_patterns(config_path=test_path)
            self.assertEqual(patterns, [r"\.env$"])
        finally:
            if old_env is not None:
                os.environ["OBS_FLOW_GITHOOKS_PATTERNS"] = old_env
            else:
                os.environ.pop("OBS_FLOW_GITHOOKS_PATTERNS", None)
            tmp_path.unlink()


if __name__ == "__main__":
    unittest.main()
