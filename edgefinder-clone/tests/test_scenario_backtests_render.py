"""Render the Scenario Backtests page as the browser does.

The parity test checks the payload; this one checks the markup a user sees: the
printed matrix with the captured values and fills, the live columns, the per-row
status chip and the parity summary.  It runs the real JSX through Vite's SSR
loader (``scripts/render_scenario_backtests.mjs``) with a deterministic series so
the suite passes with or without ``data/store``.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_scenario_backtests.mjs"
FIXTURE = json.loads((ROOT / "fixtures" / "scenario_backtests_reference" / "sp500.json").read_text(encoding="utf-8"))


def _series(bars: int = 620):
    from api import scenario_backtests_service as service

    start = datetime(2021, 1, 4)
    dates, closes = [], []
    value = 100.0
    for index in range(bars):
        dates.append((start + timedelta(days=index)).date().isoformat())
        value *= 0.985 if index % 11 == 0 else 1.0011
        closes.append(round(value, 2))
    return service.Series(symbol="SPY", dates=dates, closes=closes, source="Twelve Data (SPY)")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React page (frontend toolchain missing)"
    from _pytest.monkeypatch import MonkeyPatch

    from api import scenario_backtests_service as service

    patch = MonkeyPatch()
    series = _series()
    patch.setattr(service, "deep_series", lambda symbol, before=None: series)
    patch.setattr(service, "vix_series", lambda before=None: None)
    patch.setattr(service, "release_events", lambda feed, before=None: None)
    try:
        directory = tmp_path_factory.mktemp("scenario_payloads")
        for name, symbol in (("sp500", "US500"), ("gold", "XAUUSD")):
            (directory / f"{name}.json").write_text(
                json.dumps(service.get_scenario_backtests(symbol)), encoding="utf-8")
    finally:
        patch.undo()
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_printed_matrix_is_rendered_verbatim(rendered):
    page = rendered["sp500"]
    assert page["loading"] is False
    assert page["tables"] == 2  # the matrix and the parity table
    text = page["text"]
    for label in ("# Occurrences studied", "1 Day Avg Return", "12 Month Avg Return"):
        assert label in text, label
    # Printed strings survive untouched: commas, the "0%" cell and two decimals.
    assert "2,450" in text and "0%" in text and "-0.04%" in text and "24.59%" in text
    assert "15.23%" in text
    # One row per catalog entry, with the 18 captured rows first.
    assert page["matrixRows"] == 34


def test_the_rows_state_their_reference_status(rendered):
    page = rendered["sp500"]
    statuses = page["statuses"]
    assert statuses.count('class="sb-entry sb-entry-differs"') == 13
    assert statuses.count('class="sb-entry sb-entry-unavailable"') == 14  # VIX, Fed, NFP, CPI and AAII offline
    assert statuses.count('class="sb-entry sb-entry-not-printed"') == 7
    assert "not printed in the export" in page["text"]
    assert "0/13 captured rows reproduce exactly" in page["summary"]
    assert "7 row(s) not printed in the export" in page["summary"]
    assert "14 row(s) have no connected source" in page["summary"]


def test_the_captured_cell_fills_are_the_reference_ramp(rendered):
    """Every printed cell keeps the reference's own conditional colour.

    The export paints the same ramp this page derives: hue by sign and alpha by
    magnitude against the column ceiling (1, 1, 4, 5, 8).  The viewer computed
    the alpha from the unrounded value, so the third decimal may differ; the
    tolerance is far below one visible step.
    """
    page = rendered["sp500"]
    keys = ["1d", "1w", "1m", "6m", "12m"]
    for fixture_row, cells in zip(FIXTURE["rows"], page["printedCells"]):
        assert cells[0]["value"].startswith(fixture_row["scenario"])
        for key, cell in zip(keys, cells[2:7]):
            fill = fixture_row["fills"][key]
            assert cell["value"] == fixture_row["horizons_printed"][key]
            if fill is None:
                continue
            assert fill["rgb"] in cell["style"], (fixture_row["scenario"], key, cell["style"])
            if "rgba" in cell["style"]:
                rendered_alpha = float(re.search(r"rgba\(\s*\d+,\d+,\d+,([\d.]+)\)", cell["style"]).group(1))
                assert abs(rendered_alpha - fill["alpha"]) < 0.01, (fixture_row["scenario"], key)
            else:
                assert fill["alpha"] >= 0.99, (fixture_row["scenario"], key)


def test_a_symbol_without_a_capture_is_labelled_unverified(rendered):
    page = rendered["gold"]
    assert page["loading"] is False
    assert "unverified" in page["text"]
    assert "Gold" in page["text"]
    # The gold matrix has no captured export, so nothing is counted as parity.
    assert "0/0 captured rows reproduce exactly" in page["summary"]
