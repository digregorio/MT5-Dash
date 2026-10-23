"""Render the Seasonality pages as the browser does.

The parity tests check the fixtures; this one checks the markup a user sees: the
printed monthly table, the two weekly curves, the redrawn bar chart, the
captured × store columns and the declared gaps.  It runs the real JSX through
Vite's SSR loader (``scripts/render_seasonality_scanner.mjs``).
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_seasonality_scanner.mjs"


def _daily_series():
    """A deterministic decade of weekday bars, so the render never depends on
    whatever ``data/store`` happens to hold on this machine."""
    rows = []
    value = 100.0
    day = datetime(2015, 12, 1)
    end = datetime(2025, 12, 31)
    while day <= end:
        if day.weekday() < 5:
            value *= 1.0004
            rows.append((day.replace(tzinfo=timezone.utc), value))
        day += timedelta(days=1)
    return rows


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React pages (frontend toolchain missing)"
    from api import seasonality_scanner_service as service

    directory = tmp_path_factory.mktemp("seasonality_payloads")
    sample = lambda symbol, min_rows=60: {"rows": _daily_series(), "source": "test"}
    with mock.patch.object(service.history_store, "daily_sample", sample):
        for slug in ("monthly-seasonality", "annual-seasonality"):
            (directory / f"{slug}.json").write_text(
                json.dumps(service.get_page(slug)), encoding="utf-8")
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_monthly_page_shows_the_printed_table_and_the_redrawn_chart(rendered):
    monthly = rendered["monthly-seasonality"]
    assert monthly["loading"] is False
    assert monthly["title"] == "Monthly Seasonality"
    assert monthly["tables"] == 3
    assert monthly["charts"] == 1
    for month in ("January", "February", "March", "October", "November", "December"):
        assert month in monthly["text"], month
    assert "1.37%" in monthly["text"] and "1.41%" in monthly["text"] and "0.82%" in monthly["text"]
    assert "10.51%" not in monthly["text"]
    # The printed null for the months the year has not reached is labelled.
    assert "null" in monthly["text"]
    assert "average returns by month" in monthly["text"].lower()


def test_the_monthly_page_names_the_label_mismatch_and_its_source(rendered):
    text = rendered["monthly-seasonality"]["text"]
    assert "D-30" in text
    assert "cumulative curve" in text
    # The captured × store panel reports which bars fed the overlay.
    assert "Store: US500 (printed as SPX500)" in text
    assert "window 2016–2025" in text
    assert "10 / 10" in text
    assert "Captured, not rebuilt." in text
    assert rendered["monthly-seasonality"]["declaresGap"] is True


def test_the_weekly_curve_renders_all_fifty_two_printed_weeks(rendered):
    monthly = rendered["monthly-seasonality"]
    # 12 monthly rows + 52 weekly rows + 12 overlay rows, plus three headers.
    assert monthly["rows"] == 12 + 52 + 12 + 3
    assert "Week" in monthly["text"]


def test_the_annual_page_serves_both_printed_curves(rendered):
    annual = rendered["annual-seasonality"]
    assert annual["loading"] is False
    assert annual["title"] == "Annual Seasonality"
    assert annual["tables"] == 2
    assert "Full Year Seasonality" in annual["text"]
    assert "0.16%" in annual["text"] and "0.55%" in annual["text"] and "12.67%" in annual["text"]
    assert "10 Year Avg Performance" in annual["text"]
    assert "no annual or monthly aggregate" in annual["text"]
    assert "Store: US500 (printed as SPX500)" in annual["text"]
    # Both 52-week curves are printed in full: two headers + two 52-row bodies.
    assert annual["rows"] == 2 + 52 + 52


def test_both_pages_state_that_the_capture_is_not_a_rebuild(rendered):
    for name, payload in rendered.items():
        assert payload["declaresGap"] is True, name
        assert "YTD" in payload["text"], name
        assert "SPX500" in payload["text"], name
