"""Render the two Technical Scanners pages as the browser does.

The parity test checks the payload; this one checks the markup a user sees: the
24-row momentum matrix with the captured filters and fills, the live SMA chips,
the 50-bar volatility chart with its thinned labels, and both review panels.
It runs the real JSX through Vite's SSR loader with one deterministic series for
every instrument, so it passes with or without ``data/store``.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_technical_scanners.mjs"


def _rows(bars: int = 300) -> list[tuple[datetime, float]]:
    start = datetime(2025, 1, 1)
    rows, value = [], 100.0
    for index in range(bars):
        value *= 0.99 if index % 13 == 0 else 1.0012
        rows.append((start + timedelta(days=index), round(value, 4)))
    return rows


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React page (frontend toolchain missing)"
    from _pytest.monkeypatch import MonkeyPatch

    from api import technical_scanners_service as service

    patch = MonkeyPatch()
    patch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=30, before=None: {"rows": _rows(), "source": "test"},
    )
    try:
        directory = tmp_path_factory.mktemp("technical_payloads")
        for name, payload in (("momentum", service.momentum_heatmap()),
                              ("volatility", service.volatility_heatmap())):
            (directory / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    finally:
        patch.undo()
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    payload = json.loads(completed.stdout)
    payload["_api"] = {
        "momentum": json.loads((directory / "momentum.json").read_text(encoding="utf-8")),
        "volatility": json.loads((directory / "volatility.json").read_text(encoding="utf-8")),
    }
    return payload


def test_the_momentum_matrix_prints_the_captured_values(rendered) -> None:
    page = rendered["momentum"]
    assert page["loading"] is False
    assert page["tables"] == 1
    assert page["rows"] == 24
    first = page["printedRows"][0]
    assert [cell["value"] for cell in first[:3]] == ["NZ-DOLLAR NZDUSD", "Normal", "0.35%"]
    # The capture's own conditional fills survive the render.
    assert first[3]["style"] == "background-color:rgb(63,72,204);color:#fff"
    assert first[4]["style"] == "background-color:rgb(239,98,97);color:#fff"
    # Captured as "transparent" in the export (AU-DOLLAR's 200-day): no fill invented.
    assert "background-color" not in page["printedRows"][2][6]["style"]


def test_the_momentum_live_overlay_and_entry_are_visible(rendered) -> None:
    page = rendered["momentum"]
    assert page["liveSma"] == 24 * 4
    assert len(page["statuses"]) == 24
    assert any("sb-entry-unavailable" in item for item in page["statuses"])
    assert "no source" in page["text"]
    text = page["text"]
    assert "captured 2026-10-22 03:18:39" in text
    assert "0.35%" in text
    assert "24 rows · 23 live" in text
    assert "US10T" in text and "no live overlay" in text
    assert "cells reproduce" in page["summary"]
    assert "1 row without a source" in page["summary"]
    assert "20-day" in text and "average move" in text


def test_the_volatility_chart_redraws_all_fifty_bars(rendered) -> None:
    page = rendered["volatility"]
    assert page["loading"] is False
    assert page["bars"] == 50
    assert page["labels"] == 25
    assert page["ticks"] == 9
    assert page["band"] is True
    assert page["tables"] == 1
    assert page["rows"] == 25
    text = page["text"]
    assert "7 day avg volatility / 90 day avg volatility" in text
    assert "39.79%" in text and "148.26%" in text
    assert "captured 2026-10-22 03:21:52" in text
    assert "25 within 0.5 p.p." in text
    assert "rank correlation" in text
    assert "50 bars · 25 labelled" in text


def test_the_volatility_unlabelled_bars_are_stated_not_guessed(rendered) -> None:
    page = rendered["volatility"]
    assert "the other 25 keep their value without a symbol" in page["text"]
    assert len(page["statuses"]) == 25
    assert "median" in page["summary"]
    api = rendered["_api"]["volatility"]
    assert api["parity"]["unlabelled"] == 25
    assert all(bar["live"] is None for bar in api["bars"] if not bar["label"])
