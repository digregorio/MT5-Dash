"""Audit of the nine Economic Heatmaps snapshots (captured 21/10/2026).

The reference page is a release-impact table: 5–13 indicators per region with
surprise, actual, forecast and previous, a currency/Stocks impact per rank, two
gauges and (for the US) the asset/FX score tables.  These tests lock the decoded
artifact.  The recreated page is ``/api/economic-heatmap/{region}/releases``
(tested in ``test_economic_heatmaps_parity.py``); the clone-only FRED matrix
remains a separate model on the original endpoint, and this file proves the two
are not the same payload.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "economic_heatmap_reference"
REGIONS = ("us", "eu", "uk", "jp", "ca", "au", "nz", "ch", "cn")


def _fixture(region: str) -> dict:
    return json.loads((FIXTURES / f"{region}.json").read_text(encoding="utf-8"))


def _number(text: str) -> float | None:
    cleaned = str(text).replace("%", "").replace(",", "").strip()
    if not cleaned:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def test_every_snapshot_has_a_decoded_fixture():
    for region in REGIONS:
        payload = _fixture(region)
        assert payload["region"] == region.upper()
        assert payload["snapshot"]
        assert payload["indicators"], region
        assert payload["gauges"], region
        assert payload["raw_rows"], region


def test_the_release_table_is_ranked_and_starts_with_gdp():
    for region in REGIONS:
        indicators = _fixture(region)["indicators"]
        assert indicators[0]["rank"] == 1
        assert indicators[0]["indicator"] == "GDP Growth QoQ", region
        ranks = [item["rank"] for item in indicators]
        assert ranks == sorted(ranks), region
        assert len(ranks) == len(set(ranks)), region


def test_the_surprise_column_is_actual_minus_forecast():
    """The first numeric column is the gap, not another level."""
    for region in REGIONS:
        for item in _fixture(region)["indicators"]:
            actual = _number(item["actual"])
            forecast = _number(item["forecast"])
            surprise = _number(item["surprise"])
            if actual is None or forecast is None or surprise is None:
                continue
            assert surprise == pytest.approx(actual - forecast, abs=0.011), (region, item)


def test_the_us_page_is_the_full_thirteen_indicator_table():
    payload = _fixture("us")
    assert len(payload["indicators"]) == 13
    assert [item["indicator"] for item in payload["indicators"]] == [
        "GDP Growth QoQ", "Manufacturing PMIs", "Services PMIs", "Retail Sales MoM",
        "CPI YoY", "PPI YoY", "PCE YoY", "Wage Growth YoY", "Unemployment Rate",
        "Non-Farm Payroll", "ADP", "JOLTS Job Openings", "US Initial Jobless Claims",
    ]
    assert len(payload["impacts"]) == 12
    assert {item["symbol"] for item in payload["scores"]} == {
        "SILVER", "GOLD", "USOIL", "SPX500", "GBPUSD", "EURUSD", "USDJPY", "USDCHF",
    }


def test_the_gauges_carry_the_printed_percentages():
    us = _fixture("us")
    charts = {item["label"]: item["value"] for item in us["gauges"] if "value" in item}
    assert charts["USD"] == 46
    assert charts["US Stocks"] == 38
    grid = next(item for item in us["gauges"] if item["label"] == "gauge grid")
    assert grid["values"] == [46.15, 38.46]
    for region in REGIONS:
        grid = next(item for item in _fixture(region)["gauges"] if item["label"] == "gauge grid")
        assert len(grid["values"]) == 2
        assert all(0 <= value <= 100 for value in grid["values"])


def test_the_matrix_and_the_reference_release_table_are_separate_models():
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    matrix = client.get("/api/economic-heatmap/US").json()
    first = matrix["rows"][0]
    assert "series_id" in first and "cells" in first
    assert "actual" not in first and "forecast" not in first
    labels = " ".join(row["label"] for row in matrix["rows"])
    assert "GDP Growth QoQ" not in labels

    releases = client.get("/api/economic-heatmap/US/releases?as_of=2026-10-21").json()
    assert releases["rows"][0]["indicator"] == "GDP Growth QoQ"
    assert releases["rows"][0]["actual"] == "2.2%"
    # The reference payload is the page; the matrix is a different model and is
    # never presented as the same data (D-23/D-24).
    assert "series_id" not in releases["rows"][0]
    assert "cells" not in releases["rows"][0]
