"""Render the recreated Economic Heatmap pages as the browser does.

The parity test checks the numbers; this one checks the markup a user sees:
one main row per printed release, two gauges, the impact/status columns, the
reconciliation note and no loading/fallback panel.  It runs the real JSX
through Vite's SSR loader (``scripts/render_economic_heatmaps.mjs``), so a
broken conditional — a page that renders nothing because the FRED matrix
404'd, for instance — fails here even when the payload is correct.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_economic_heatmaps.mjs"
AS_OF = "2026-10-21"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React pages (frontend toolchain missing)"
    from api import economic_heatmap_service as service

    directory = tmp_path_factory.mktemp("heatmap_payloads")
    for region in ("US", "UK", "CN", "CA"):
        payload = service.release_table(region, as_of=AS_OF)
        (directory / f"{region.lower()}.json").write_text(
            json.dumps(payload), encoding="utf-8")
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_every_region_renders_without_loading_or_fallback_panels(rendered):
    assert set(rendered) == {"us", "uk", "cn", "ca"}
    for name, page in rendered.items():
        assert page["hasTitle"] is True, name
        assert page["loading"] is False, name
        assert page["genericReport"] is False, name
        assert page["gauges"] == 2, name
        assert page["tables"] >= 3, name
        assert page["bytes"] > 4000, name


def test_the_main_table_has_one_row_per_printed_release(rendered):
    assert rendered["us"]["heatRows"] == 13
    assert rendered["uk"]["heatRows"] == 7
    assert rendered["cn"]["heatRows"] == 6
    assert rendered["ca"]["heatRows"] == 8


def test_the_pages_print_the_reference_columns_and_impacts(rendered):
    us = rendered["us"]["text"]
    assert "United States Economic Heatmap" in us
    assert "GDP Growth QoQ" in us and "Wage Growth YoY" in us
    assert "Surprise" in us and "Actual" in us and "Forecast" in us and "Previous" in us
    assert "USD Impact" in us and "Stocks Impact" in us
    assert "Bullish" in us and "Bearish" in us
    assert "46%" in us and "6/13 table beats" in us
    assert "revised in store" in us
    assert "SILVER" in us and "USDCHF" in us

    uk = rendered["uk"]["text"]
    assert "United Kingdom Economic Heatmap" in uk
    # The regional sweep of 21/10 brought the UK store up to the printed
    # capture, so the only store-state badge left is the Services PMIs
    # revision ("store behind" was the stale-badge of the pre-sweep store).
    assert "revised in store" in uk
    assert "Store vintage 0" in uk

    cn = rendered["cn"]["text"]
    assert "CNH Impact" in cn
    assert "Neutral" in cn

    ca = rendered["ca"]["text"]
    assert "Canada Economic Heatmap" in ca
    assert "no store series" in ca


def test_the_reconciliation_is_visible_and_says_what_diverged(rendered):
    us = rendered["us"]["text"]
    assert "Snapshot × release store" in us
    assert "revised at" not in us  # never claims an unmeasured comparison
    assert "Non-Farm Payroll" in us
    assert "previous" in us and "162" in us and "133" in us
    assert "Impact pairs served from the capture" not in us

    jp = rendered["ca"]["text"]
    assert "Employment Change" in jp
