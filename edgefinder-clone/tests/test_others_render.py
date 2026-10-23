"""Render the five Others pages as the browser does.

The service tests check the payload; this one checks the markup a user sees:
all 54 cards and bars, the 38 day-cards with 44 events and today's border, the
18 metric rows and 12 quotes, the 28 decoded risk points, and the 24 + 6 printed
AI rows.  The live overlays are allowed to be empty (the stores are git-ignored),
so only the capture counts are asserted; the AI block is rendered twice — once
without a key and once with a stored run — to prove both states.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from api import others_service

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "render_others.mjs"


def _write(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    payloads = {
        "market-heatmap": others_service.market_heatmap(),
        "economic-calendar": others_service.economic_calendar(),
        "data-updates-log": others_service.data_updates_log(),
        "geopolitical-risk": others_service.geopolitical_risk(),
        "ai-news": others_service.ai_news(),
    }
    for name, payload in payloads.items():
        (directory / f"{name}.json").write_text(json.dumps(payload, default=str), encoding="utf-8")


def _render(directory: Path) -> dict:
    node = shutil.which("node")
    assert node, "node is required to render the React pages (frontend toolchain missing)"
    completed = subprocess.run(
        [node, str(SCRIPT), str(directory)],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=180,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(completed.stdout)


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> dict:
    directory = tmp_path_factory.mktemp("others_payloads")
    _write(directory)
    return _render(directory)


def test_the_market_heatmap_prints_all_cards_and_bars(rendered) -> None:
    page = rendered["market"]
    assert page["loading"] is False
    assert page["cards"] == 54
    assert page["bars"] == 54
    text = page["text"]
    assert "ETHEREUM" in text and "56.43" in text and "2.47%" in text
    assert "NATGAS" in text and "-5.05%" in text
    assert "captured 2026-10-22 05:05:26" in text
    assert "54 cards" in text
    assert "median |Δ|" in text
    assert "fills are the capture" in text


def test_the_calendar_prints_38_days_and_44_events(rendered) -> None:
    page = rendered["calendar"]
    assert page["loading"] is False
    assert page["days"] == 38
    assert page["events"] == 44
    assert page["today"] == 1
    assert page["tones"] == 3
    text = page["text"]
    assert "10/18" in text and "10/22" in text and "11/30" in text
    assert "CPI m/m" in text and "0.1%" in text and "-0.1%" in text
    assert "Official Cash Rate" in text
    assert "Oct 18, 2026 - Nov 30, 2026" in text
    assert "Sunday" in text and "Friday" in text


def test_the_updates_log_prints_18_metrics_and_12_quotes(rendered) -> None:
    page = rendered["updates"]
    assert page["loading"] is False
    assert page["metricRows"] == 18
    assert page["quoteRows"] == 12
    assert page["ages"] == 18
    text = page["text"]
    assert "US GDP growth QoQ" in text and "Oct 21, 2026, 8:00:21 AM" in text
    assert "AAII investor sentiment" in text
    assert "please contact our staff" in text
    assert "USOIL" in text and "98.3700" in text
    assert "12/54 quotes printed" in text


def test_the_risk_chart_redraws_the_twenty_eight_points(rendered) -> None:
    page = rendered["geopolitical"]
    assert page["loading"] is False
    assert page["points"] == 28
    assert page["thresholdLines"] == 2
    text = page["text"]
    assert "Geo Risk Score" in text
    assert "74.84" in text and "85.51" in text
    assert "Sep 22, 2026" in text and "Oct 20, 2026" in text
    assert "High risk (70 or more)" in text
    assert "28-point capture" in page["summary"]
    assert "no live series (declared)" in page["summary"]


def test_the_ai_feed_prints_the_captured_tables_and_reports_the_missing_key(rendered) -> None:
    page = rendered["ai"]
    assert page["loading"] is False
    assert page["assetRows"] == 24
    assert page["newsRows"] == 6
    text = page["text"]
    assert "GBPJPY" in text and "Oil Prices Rebound Above $109" in text
    assert "24/54 headlines printed" in text
    assert "VYCEAI_API_KEY" in text
    assert "no key" in text
    # A disabled provider must not offer a working generation.
    assert page["aiButtons"] == 1
    assert page["disabledButtons"] == 2


def test_a_stored_ai_run_is_shown_and_never_replaces_the_capture(tmp_path) -> None:
    directory = tmp_path / "payloads"
    _write(directory)
    payload = json.loads((directory / "ai-news.json").read_text(encoding="utf-8"))
    payload["ai"]["provider"]["enabled"] = True
    payload["ai"]["provider"]["status"] = "live"
    payload["ai"]["latest_run"] = {
        "status": "ai_generated",
        "provider": "vyceai",
        "model": "deepseek-v4.1",
        "generated_at": "2026-10-22T06:00:00+00:00",
        "summary": "Gold firmed while the yen slipped.",
        "items": [{"asset": "GOLD", "headline": "Gold advanced as the dollar softened through the session.", "score": 9}],
        "requested": 12,
    }
    (directory / "ai-news.json").write_text(json.dumps(payload), encoding="utf-8")
    page = _render(directory)["ai"]
    assert page["assetRows"] == 24
    assert "Gold advanced as the dollar softened" in page["text"]
    assert "generated 2026-10-22 06:00:00" in page["text"]
    assert "1 of 12 requested instruments survived validation" in page["text"]
    assert "24 asset rows · 6 news items" in page["summary"]
