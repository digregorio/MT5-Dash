"""Render the five Macro Scanners pages as the browser does.

The parity tests check the numbers; this one checks the *markup* that a user
sees: one gauge card per gauge, one table row per row, no loading placeholder
and no generic fallback panel.  It runs the real JSX through Vite's SSR loader
(``scripts/render_macro_scanners.mjs``), so a broken conditional, a missing
``AVG`` card or a stray ``ReportDataPage`` fails here even when the API payload
is correct.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_macro_scanners.mjs"
AS_OF = "2026-10-21"


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    node = shutil.which("node")
    assert node, "node is required to render the React pages (frontend toolchain missing)"
    from api import macro_scanners_service as service

    payloads = {
        "eco_strength": service.eco_strength(as_of=AS_OF),
        "eco_surprise": service.eco_surprise(as_of=AS_OF),
        "stock_surprise": service.stock_surprise(),
        "real_yield": service.real_yield_history(as_of=AS_OF),
        "carry": service.carry_trade(as_of=AS_OF),
    }
    directory = tmp_path_factory.mktemp("macro_payloads")
    for name, payload in payloads.items():
        (directory / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout.strip().splitlines()[-1])


def test_the_five_pages_render_without_loading_or_fallback_panels(rendered):
    assert set(rendered) == {"eco-strength", "eco-surprise", "stock-surprise", "real-yield", "carry"}
    for name, page in rendered.items():
        assert page["hasTitle"] is True, name
        assert page["loading"] is False, name
        assert page["genericReport"] is False, name
        assert page["bytes"] > 5000, name


def test_the_gauge_and_table_counts_are_the_reference_counts(rendered):
    assert rendered["eco-strength"]["gauges"] == 0
    assert rendered["eco-strength"]["tables"] == 4
    assert rendered["eco-strength"]["rows"] == 48  # 8 long-term + 20 fundamental + 8 latest + 8 relative + headers
    assert rendered["eco-surprise"]["gauges"] == 12  # 11 gauges + AVG
    assert rendered["eco-surprise"]["rows"] == 12  # 11 ranking rows + header
    assert rendered["stock-surprise"]["gauges"] == 9  # 8 markets + AVG
    assert rendered["real-yield"]["tables"] == 3
    assert rendered["real-yield"]["rows"] == 54  # 49 monthly rows + 3 headers + 2 summary rows
    assert rendered["real-yield"]["loading"] is False
    assert rendered["carry"]["tables"] == 2
    assert rendered["carry"]["rows"] == 32  # 20 pair rows + 10 policy rates + headers


def test_the_pages_print_their_headline_values(rendered):
    strength = rendered["eco-strength"]["text"]
    assert "CHF" in strength and "67" in strength
    assert "Long-term score" in strength
    assert "Fundamental strength" in strength
    assert "Snapshot reconciliation" in strength
    assert "Snapshot" in strength and "Δ snap" in strength

    surprise = rendered["eco-surprise"]["text"]
    assert "TRY" in surprise and "release store" in surprise and "snapshot" in surprise
    # The eight-major average; the 21/10 regional refresh moved it (47% -> 40%)
    # as the regional gauges entered the store window.
    assert "40%" in surprise
    # The gauge prints a percentage; the exact beats/prints ratio travels in
    # the footnote and in the ranking table (D-18 measured 6/12 for USD).
    assert "prints = " in surprise
    assert "Beats / prints" in surprise
    assert "6/12" in surprise

    stock = rendered["stock-surprise"]["text"]
    assert "SPX500" in stock and "NZX50" in stock and "49%" in stock

    real = rendered["real-yield"]["text"]
    assert "47 complete months" in real
    assert "Nov '25" in real and "carried" in real
    assert "3.70%" in real

    carry = rendered["carry"]["text"]
    assert "USDTRY" in carry and "+33.00%" in carry
    assert "Carry Trade Explained" in carry
