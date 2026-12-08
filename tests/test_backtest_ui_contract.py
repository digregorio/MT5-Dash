"""Pure comparison logic for backtest runs (F1 UI)."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path


def test_compare_module_and_node_tests_exist():
    root = Path(__file__).resolve().parents[1]
    module = root / "src" / "backtestCompare.js"
    assert module.exists(), "src/backtestCompare.js must exist"
    out = subprocess.run(
        ["node", "--test", "tests/backtest_compare.test.mjs"],
        cwd=root, capture_output=True, text=True,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    assert "pass" in out.stdout