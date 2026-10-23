"""Economic Heatmaps: the capture, the store overlay and the impact rule.

The nine pages are a release-impact dashboard, not a series matrix.  These
tests lock the recreated model:

* every printed cell (rank, indicator, weight, date, surprise, actual,
  forecast, previous) equals the snapshot fixture, for all nine regions;
* the printed surprise is ``actual − forecast``;
* the impact direction is the sign of that surprise under the decoded polarity,
  and reproduces 55 of the 55 pairs whose rank has a visible indicator row;
* gauges and US asset/FX scores stay capture (the reference publishes no
  weights), with the table ratio recorded as evidence;
* the store overlay classifies a match, a revision and a missing vintage
  without ever replacing the printed value.

The store itself is not tracked (`data/` is gitignored), so the overlay test
injects readings; the live invariants are checked only when a store exists.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from api import economic_heatmap_service as service

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "economic_heatmap_reference"
REGIONS = service.REGIONS
AS_OF = "2026-10-21"


def _fixture(region: str) -> dict:
    return json.loads((FIXTURES / f"{region.lower()}.json").read_text(encoding="utf-8"))


def _payload(region: str) -> dict:
    return service.release_table(region, as_of=AS_OF)


def test_every_region_reproduces_the_printed_release_table():
    for region in REGIONS:
        payload = _payload(region)
        reference = _fixture(region)
        assert len(payload["rows"]) == len(reference["indicators"]), region
        for row, printed in zip(payload["rows"], reference["indicators"]):
            for field in ("rank", "indicator", "weight", "date", "surprise",
                          "actual", "forecast", "previous"):
                assert row[field] == printed[field], (region, field, row, printed)
        assert payload["snapshot"] == reference["snapshot"]
        assert payload["captured_at"] == reference["captured_at"]


def test_the_surprise_column_is_actual_minus_forecast():
    for region in REGIONS:
        for row in _payload(region)["rows"]:
            if None in (row["actual_value"], row["forecast_value"], row["surprise_value"]):
                continue
            assert row["surprise_value"] == pytest.approx(
                row["actual_value"] - row["forecast_value"], abs=0.011), (region, row["rank"])


def test_the_impact_rule_reproduces_every_pair_with_a_visible_rank():
    verified = pairs = 0
    for region in REGIONS:
        payload = _payload(region)
        pairs += payload["coverage"]["impact_pairs"]
        verified += payload["coverage"]["impact_pairs_verified"]
        for item in payload["impacts"]:
            assert item["usd"] == item["computed_usd"] or item["computed_usd"] is None
            assert item["stocks"] == item["computed_stocks"] or item["computed_stocks"] is None
            if item["computed_usd"] is not None:
                assert item["verified"] is True, (region, item)
    assert (verified, pairs) == (55, 61)


def test_the_reference_impact_polarity_is_the_decoded_one():
    assert service.impact_direction("GDP Growth QoQ", "0.7%", "usd") == "Bullish"
    assert service.impact_direction("CPI YoY", "0.1%", "usd") == "Bullish"
    assert service.impact_direction("CPI YoY", "0.1%", "stocks") == "Bearish"
    assert service.impact_direction("PPI YoY", "1.0%", "stocks") == "Bearish"
    assert service.impact_direction("Unemployment Rate", "0.1%", "usd") == "Bearish"
    assert service.impact_direction("US Initial Jobless Claims", "-1", "usd") == "Bullish"
    assert service.impact_direction("Manufacturing PMIs", "0", "usd") == "Neutral"


def test_the_gauges_are_capture_and_their_table_ratio_is_measured():
    us = _payload("US")
    gauges = {gauge["label"]: gauge for gauge in us["gauges"]}
    assert gauges["USD"]["value"] == 46.15
    assert gauges["USD"]["table_beats"] == 6
    assert gauges["USD"]["table_rows"] == 13
    assert gauges["USD"]["matches_table"] is True
    # Stock surprise is a different, weighted index: the table cannot derive it.
    assert gauges["US Stocks"]["value"] == 38.46
    assert gauges["US Stocks"]["matches_table"] is False
    reproduced = sum(p["coverage"]["gauges_reproduced"] for p in map(_payload, REGIONS))
    assert reproduced == 5  # US eco, both JP gauges, both AU gauges


def test_the_us_score_table_is_served_from_the_capture():
    scores = {item["symbol"]: item["value"] for item in _payload("US")["scores"]}
    assert scores == {"SILVER": 0, "GOLD": 0, "USOIL": -4, "SPX500": -4,
                      "GBPUSD": 7, "EURUSD": 3, "USDJPY": 0, "USDCHF": -1}
    assert all(item["source"] == "reference" for item in _payload("US")["scores"])
    assert _payload("EU")["scores"] == []


def test_a_store_revision_is_named_and_never_substituted(monkeypatch):
    printed = _fixture("US")["indicators"][0]  # GDP Growth QoQ: 2.2 / 1.5 / 2.1
    monkeypatch.setattr(service, "_live", lambda key, as_of: {
        "key": key, "date": "2026-09-30", "actual": 2.9, "forecast": 1.5,
        "previous": 2.1, "surprise": 1.4, "unit": "%", "reference_period": "Q2",
    })
    row = service._row("US", printed, date(2026, 10, 21))
    assert row["actual"] == "2.2%"         # the page keeps what it printed
    assert row["live"]["actual"] == 2.9
    assert row["status"] == "revised"
    assert row["source"] == "release store"
    assert [(item["field"], item["reference"], item["store"]) for item in row["divergences"]] == [
        ("actual", "2.2%", 2.9),
    ]


def test_a_missing_vintage_is_not_a_revision(monkeypatch):
    printed = _fixture("UK")["indicators"][4]  # CPI YoY, printed 21/10
    monkeypatch.setattr(service, "_live", lambda key, as_of: {
        "key": key, "date": "2026-09-16", "actual": 3.1, "forecast": 3.1,
        "previous": 2.9, "surprise": 0.0, "unit": "%", "reference_period": "Aug",
    })
    row = service._row("UK", printed, date(2026, 10, 21))
    assert row["status"] == "vintage"
    assert row["vintage_days"] == -35
    assert row["actual"] == "3.5%"


def test_a_row_without_a_store_series_is_labelled_unmapped(monkeypatch):
    monkeypatch.setattr(service, "_live", lambda key, as_of: None)
    printed = next(item for item in _fixture("US")["indicators"]
                   if item["indicator"] == "Wage Growth YoY")
    row = service._row("US", printed, date(2026, 10, 21))
    assert row["key"] is None
    assert row["status"] == "unmapped"
    assert row["source"] == "reference"
    assert row["actual"] == "3.0%"


def test_the_store_overlay_is_internally_consistent():
    """Invariants that hold whatever the store currently contains."""
    for region in REGIONS:
        payload = _payload(region)
        for row in payload["rows"]:
            assert row["source"] == ("release store" if row["live"] else "reference")
            if row["status"] == "revised":
                assert row["divergences"], (region, row["rank"])
            if row["status"] == "vintage":
                assert row["vintage_days"] is not None and row["vintage_days"] < -1
            if row["status"] == "unmapped":
                assert row["key"] is None
        assert payload["coverage"]["impact_pairs_verified"] <= payload["coverage"]["impact_pairs"]


def test_the_api_serves_the_release_table_for_every_region():
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    for region in REGIONS:
        response = client.get(f"/api/economic-heatmap/{region}/releases?as_of={AS_OF}")
        assert response.status_code == 200, (region, response.text[:300])
        body = response.json()
        assert body["region"] == region
        assert len(body["rows"]) == len(_fixture(region)["indicators"])
        assert body["gauges"] and body["method_note"]
    assert client.get("/api/economic-heatmap/XX/releases").status_code == 404
    assert client.get("/api/economic-heatmap/US/releases?as_of=nope").status_code == 400


def test_the_fred_matrix_is_separate_and_honest_about_unapproved_regions():
    from fastapi.testclient import TestClient

    from api.main import app

    client = TestClient(app)
    # CA/NZ/CH have no approved FRED series: the matrix must 404, not 500.
    for region in ("CA", "NZ", "CH"):
        response = client.get(f"/api/economic-heatmap/{region}")
        assert response.status_code == 404, (region, response.text[:300])
        assert "/releases" in response.json()["detail"]
