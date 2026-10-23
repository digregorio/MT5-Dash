"""Phase 7: options intelligence (Put-Call Ratio 5-day MA) contract tests.

Hermetic: no durable live store, no provider key, and no network side effects.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api.options_service as options_service
from api.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def isolate_live_pcr_rows(monkeypatch):
    """A workstation's live history must never change the golden fixture tests."""
    monkeypatch.setattr(options_service, "_adapter", lambda: None)
    monkeypatch.setattr(options_service.history_store, "load_pcr_series", lambda symbol: [])
    monkeypatch.setattr(options_service, "_live_rows", lambda symbol: [])


def test_pcr_service_shape_and_zones():
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["symbol"] == "XAUUSD"
    assert payload["status"] == "fixture"
    assert payload["thresholds"] == {"high_put_volume": 0.77, "high_call_volume": 0.42}
    series = payload["series"]
    assert series[0]["date"] == "2026-07-27"
    assert "2026-09-15" in {point["date"] for point in series}
    assert len(series) >= 36
    for point in series:
        assert set(point) == {"date", "put_volume", "call_volume", "pcr_raw", "pcr_5d_ma", "sentiment_zone"}
        assert point["pcr_5d_ma"] >= 0
        assert point["sentiment_zone"] in {"bearish", "bullish", "neutral"}
        assert point["put_volume"] is None and point["call_volume"] is None
        assert point["pcr_raw"] is None
    for point in series:
        if point["pcr_5d_ma"] >= 0.77:
            assert point["sentiment_zone"] == "bearish"
        if point["pcr_5d_ma"] <= 0.42:
            assert point["sentiment_zone"] == "bullish"


def test_pcr_gold_curve_reaches_reference_extremes():
    payload = options_service.get_put_call_ratio("XAUUSD")
    ma_values = [point["pcr_5d_ma"] for point in payload["series"] if point["pcr_5d_ma"] is not None]
    assert max(ma_values) > 0.95
    assert min(ma_values) < 0.35
    assert any(point["sentiment_zone"] == "bearish" for point in payload["series"])
    assert any(point["sentiment_zone"] == "bullish" for point in payload["series"])
    assert payload["current_sentiment"] == "bearish"
    assert payload["latest_pcr_5d_ma"] > 0.77
    assert payload["underlying_symbol"] == "GLD"
    assert payload["underlying_type"] == "etf_options"
    assert payload["console_symbol"] == "GOLD"


def test_pcr_date_window_filter():
    full = options_service.get_put_call_ratio("XAUUSD")
    windowed = options_service.get_put_call_ratio("XAUUSD", start_date="2026-08-01", end_date="2026-08-31")
    assert all("2026-08-01" <= point["date"] <= "2026-08-31" for point in windowed["series"])
    assert 0 < len(windowed["series"]) < len(full["series"])


def test_pcr_unknown_symbol_is_missing_not_invented():
    with pytest.raises(KeyError):
        options_service.get_put_call_ratio("NOPE")
    response = client.get("/api/options/NOPE/put-call-ratio")
    assert response.status_code == 404
    assert "NOPE" in response.json()["detail"]


def test_net_options_volume_contract():
    response = client.get("/api/options/XAUUSD/net-volume")
    assert response.status_code == 200
    payload = response.json()
    series = payload["series"]
    assert series[0]["date"] == "2026-06-18"
    assert len(series) >= 61
    for point in series:
        assert -1 <= point["net_volume_spread"] <= 1
        assert point["zone"] in {"bearish", "bullish", "neutral"}
        assert point["zone"] == ("bullish" if point["net_volume_spread"] > 0 else "bearish" if point["net_volume_spread"] < 0 else "neutral")
    values = [point["net_volume_spread"] for point in series]
    assert max(values) > 0.25 and min(values) < -0.28
    assert payload["note"].startswith("Note: Put-Call volume updates")
    assert payload["console_symbol"] == "GOLD"


def test_net_options_volume_unknown_symbol():
    assert client.get("/api/options/NOPE/net-volume").status_code == 404


def test_options_positioning_contract():
    response = client.get("/api/options/SPY/positioning")
    assert response.status_code == 200
    positioning = response.json()["positioning"]
    assert abs(positioning["put_share_pct"] + positioning["call_share_pct"] - 100) < 1e-6
    assert positioning["net_pcr"] > 0
    assert positioning["sentiment_zone"] in {"bearish", "bullish", "neutral"}


def test_options_coverage_endpoint():
    response = client.get("/api/options/coverage")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "fixture"
    assert "XAUUSD" in payload["covered_symbols"]
    assert "no licensed options feed" in payload["note"]


def test_pcr_endpoint_contract():
    response = client.get("/api/options/XAUUSD/put-call-ratio?start_date=2026-08-01")
    assert response.status_code == 200
    payload = response.json()
    assert payload["request_id"] and payload["generated_at"]
    assert "Reference dashboard calibration" in payload["source"]
    assert payload["console_symbol"] == "GOLD"


def test_scorecard_pack_endpoint_contract():
    response = client.get("/api/assets/XAUUSD/scorecard-pack")
    assert response.status_code == 200
    payload = response.json()
    assert payload["symbol"] == "XAUUSD"
    assert payload["symbol_selector"]["label"].startswith("Symbol: ")
    assert payload["date_widget"]["label"] == "Date"
    groups = payload["macro_groups"]
    assert groups["status"] == "fixture"
    labels = {row["label"] for row in groups["rows"]}
    assert "GDP Growth QoQ" in labels and "CPI YoY" in labels and "Non-Farm Payroll" in labels
    assert "Manufacturing PMIS" in labels
    split = payload["score_split"]
    assert split["neutral"] + split["bullish"] + split["bearish"] >= 4
    assert split["verdict"]["verdict"] in {"Very Bearish", "Bearish", "Neutral", "Bullish", "Very Bullish"}
    assert payload["total_score"]["scale"] == [-12, 12]
    assert len(payload["cot"]["buys_sells"]) <= 12
    assert payload["method_note"]


def test_scorecard_pack_reference_replica_structure():
    response = client.get("/api/assets/XAUUSD/scorecard-pack")
    assert response.status_code == 200
    payload = response.json()
    labels = {row["label"] for row in payload["macro_groups"]["rows"]}
    assert {"GDP Growth QoQ", "Manufacturing PMIS", "Services PMIS", "Retail Sales MoM", "Consumer Confidence", "Non-Farm Payroll", "Unemployment Rate %", "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings", "CPI YoY", "PPI YoY", "PCE YoY", "2 Yr Yield (21 day SMA)"} <= labels
    assert "Manufacturing PMI" not in labels
    assert "Interest Rates (Fed Funds)" not in labels
    assert len(payload["macro_groups"]["rows"]) == 14
    split = payload["score_split"]
    for component in ("technical", "sentiment", "eco"):
        assert split[component] is not None and -12 <= split[component] <= 12
    summary = payload["summary_verdict"]
    assert summary["scale"] == [-12, 12]
    assert [row["label"] for row in summary["rows"]] == ["Technicals", "Institutional activity", "Economic growth", "Inflation", "Jobs market", "Crowd sentiment signal"]
    for row in summary["rows"]:
        if row["value"] is None:
            assert row["status"] in {"missing", "partial", "live"}
        else:
            assert -12 <= row["value"] <= 12
            assert row["verdict"] in {"Very Bearish", "Bearish", "Neutral", "Bullish", "Very Bullish"}
    crowd = summary["rows"][-1]
    crowd_block = payload["crowd_sentiment"]
    if crowd["value"] is None:
        assert crowd["status"] == crowd_block["status"] == "missing"
    else:
        # GOLD is a Retail Sentiment row: the card reads that page's book (the
        # labelled 21/10 futures-book capture), never FXSSI's spot XAUUSD (D-01).
        assert crowd["status"] == crowd_block["status"] == "fixture"
        assert crowd_block["page_symbol"] == "GOLD"
        assert crowd_block["bias"] in {"Bullish", "Bearish", "Neutral"}
        assert round(crowd_block["long_pct"] + crowd_block["short_pct"], 6) == 100.0
        assert crowd_block["source"]
        edge = crowd_block["long_pct"] - crowd_block["short_pct"]
        assert crowd_block["bias"] == ("Bearish" if edge >= 10 else "Bullish" if edge <= -10 else "Neutral")
    assert summary["country_selector"]["value"] == "USD, EUR, JPY"
    assert payload["date_widget"]["data_last_updated"] == payload["quote"]["observed_at"]
    assert payload["date_widget"]["value"][:3] in {"Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"}


def test_scorecard_pack_live_mode_keeps_reference_structure(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "test-key-live")
    import api.scorecard_service as service
    monkeypatch.setattr(service.macro_service, "macro_provider_enabled", lambda: True)
    monkeypatch.setattr(service, "_calendar_events", lambda: [])
    monkeypatch.setattr(service.investing_releases, "consensus_for_label", lambda label, unit: None)
    # The detached worker publishes its own live table to the store; reading it
    # here would replace these faked rows with that table's release evidence
    # (the one-record rule) and pin the test to worker state instead of to the
    # live-mode row construction it exists to verify.
    monkeypatch.setattr(service, "_top_setups_persisted", lambda key: None)

    def fake_get_series(series_id, points=2):
        if series_id in {"UNRATE"}:
            raise KeyError(series_id)
        count = max(2, points)
        return {"records": [{"timestamp": f"2026-08-{day:02d}T00:00:00Z", "value": 4.0 + index * 0.005} for index, day in enumerate(range(21 - count + 1, 22))], "status": "live", "source": "FRED"}

    monkeypatch.setattr(service.macro_service, "get_series", fake_get_series)
    response = client.get("/api/assets/XAUUSD/scorecard-pack")
    assert response.status_code == 200
    groups = response.json()["macro_groups"]
    assert groups["status"] == "partial"
    labels = {row["label"] for row in groups["rows"]}
    assert "Manufacturing PMIS" in labels and "JOLTS Job Openings" in labels
    missing = {row["label"] for row in groups["rows"] if row["status"] == "missing"}
    assert missing == {"Manufacturing PMIS", "Services PMIS", "ADP Employment Change", "Unemployment Rate %"}
    filled = {row["label"] for row in groups["rows"] if row["status"] == "live"}
    assert filled == {"GDP Growth QoQ", "Retail Sales MoM", "Consumer Confidence", "Non-Farm Payroll", "Weekly Jobless Claims", "JOLTS Job Openings", "CPI YoY", "PPI YoY", "PCE YoY", "2 Yr Yield (21 day SMA)"}
    by_label = {row["label"]: row for row in groups["rows"]}
    assert by_label["CPI YoY"]["series_id"] == "CPIAUCSL"
    assert by_label["PPI YoY"]["series_id"] == "PPIFIS"
    assert by_label["Consumer Confidence"]["series_id"] == "UMCSENT"
    assert response.json()["summary_verdict"]["rows"][0]["label"] == "Technicals"


def test_fx_macro_scope_uses_base_and_quote_currencies():
    from api.catalog import ASSETS
    from api.scorecard_service import _asset_macro_context
    assets = {asset["symbol"]: asset for asset in ASSETS}
    scope = _asset_macro_context(assets["GBPAUD"])
    assert scope["base_currency"] == "GBP" and scope["quote_currency"] == "AUD"
    assert [leg["currency"] for leg in scope["legs"]] == ["GBP", "AUD"]
    assert scope["status"] == "available"


def test_fx_macro_marks_use_the_dollar_leg_only_when_the_pair_has_one(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service
    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {"currency": currency, "rows": {}, "status": "missing", "source": "test local source unavailable"})
    rows = [{"label": label, "group": "eco_growth" if label == "GDP Growth QoQ" else "inflation", "display": "numbers", "sentiment": "Bullish", "reference_mark": None} for label in ("GDP Growth QoQ", "CPI YoY")]
    directed, _ = service._apply_macro_direction(assets["AUDUSD"], rows)
    assert directed[0]["reference_mark"] == -1
    assert directed[0]["asset_macro_basis"] == "us_leg_surprise_usd_exposure"
    assert directed[0]["sentiment"] == "Bearish"
    directed, _ = service._apply_macro_direction(assets["AUDJPY"], [dict(row) for row in rows])
    assert directed[0]["reference_mark"] is None and directed[0]["asset_macro_basis"] == "local_series_unavailable"
    assert directed[1]["reference_mark"] is None and directed[1]["sentiment"] is None


def test_fx_rate_row_votes_by_dollar_exposure(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service
    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {"currency": currency, "rows": {}, "status": "missing", "source": "test"})
    row = {"label": "2 Yr Yield (21 day SMA)", "group": "inflation", "display": "statement", "statement_direction": "rising", "statement": "The 2yr yield is rising (hawkish)", "sentiment": None, "reference_mark": None}
    assert service._apply_macro_direction(assets["EURUSD"], [row])[0][0]["reference_mark"] == -1
    assert service._apply_macro_direction(assets["USDJPY"], [dict(row)])[0][0]["reference_mark"] == 1
    assert service._apply_macro_direction(assets["AUDJPY"], [dict(row)])[0][0]["reference_mark"] is None


def test_eurusd_total_matches_print(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service
    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {"currency": currency, "rows": {}, "status": "missing", "source": "test"})
    rows = [{"label": "GDP Growth QoQ", "group": "eco_growth", "display": "numbers", "sentiment": "Bullish", "reference_mark": None}, {"label": "2 Yr Yield (21 day SMA)", "group": "inflation", "display": "statement", "statement_direction": "rising", "sentiment": None, "reference_mark": None}]
    directed, _ = service._apply_macro_direction(assets["EURUSD"], rows)
    assert [row["reference_mark"] for row in directed] == [-1, -1]
    assert directed[1]["sentiment"] == "Bearish"


def test_gold_print_sections_sum_to_the_edgefinder_score(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service
    asset = next(item for item in ASSETS if item["symbol"] == "XAUUSD")
    monkeypatch.setattr(service, "_four_hour_trend", lambda a: {"signal": "Bearish", "source": "test"})
    rows = [{"label": label, "group": "eco_growth", "reference_mark": mark} for label, mark in (("GDP Growth QoQ", 0), ("Manufacturing PMIS", 1), ("Services PMIS", -1), ("Retail Sales MoM", 1), ("Consumer Confidence", 1), ("Non-Farm Payroll", -1), ("Unemployment Rate %", 0), ("Weekly Jobless Claims", 1), ("ADP Employment Change", 1), ("JOLTS Job Openings", 1), ("CPI YoY", 0), ("PPI YoY", -1), ("PCE YoY", 0), ("2 Yr Yield (21 day SMA)", -1))]
    marks = service._reference_marks(asset, {"rows": rows, "groups": []}, {"long_share_pct": 89.99, "short_share_pct": 10.01, "change_pct": 1.04}, {"bias": "Bullish", "long_pct": 58.0}, {"signal": "Bearish"}, {"seasonality_signal": "Bearish"})
    assert marks["technical"] == -3 and marks["sentiment"] == 3 and marks["macro"] == 2
    assert marks["total"] == 2 and marks["verdict"] == "Neutral"
    assert service._cot_change_mark(-0.03) == 0 and service._cot_change_mark(1.04) == 1


def test_top_setup_macro_mark_uses_local_differential(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service
    assets = {asset["symbol"]: asset for asset in ASSETS}
    contexts = {"GBP": {"rows": {"CPI YoY": {"sentiment": "Bullish"}}}, "AUD": {"rows": {"CPI YoY": {"sentiment": "Bearish"}}}}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: contexts[currency])
    assert service._top_setup_macro_mark(assets["GBPAUD"], "CPI YoY", {"label": "CPI YoY", "sentiment": "Bearish", "reference_mark": -1}) == 1
    assert client.get("/api/assets/NOPE/scorecard-pack").status_code == 404


def test_scorecard_pack_verdict_band_mapping():
    from api.scorecard_service import _verdict
    assert _verdict(-12)["verdict"] == "Very Bearish"
    assert _verdict(-7.5)["verdict"] == "Very Bearish"
    assert _verdict(-5)["verdict"] == "Bearish"
    assert _verdict(0)["verdict"] == "Neutral"
    assert _verdict(1.2)["verdict"] == "Neutral"
    assert _verdict(5)["verdict"] == "Bullish"
    assert _verdict(9)["verdict"] == "Very Bullish"
    assert _verdict(12)["verdict"] == "Very Bullish"


def test_data_health_lists_options_capability():
    response = client.get("/api/data-health")
    assert response.status_code == 200
    assert any("Options" in item["name"] for item in response.json()["items"])


def test_technical_marks_grade_the_seasonality_reading_not_the_trend(monkeypatch):
    from api import scorecard_service as service
    monkeypatch.setattr(service, "_four_hour_trend", lambda asset: {"signal": None})
    technical = {"signal": "Bullish", "normalized_value": 1.0, "status": "live", "source": "test"}
    seasonal = {"trend_reading": "Bullish", "trend_normalized": 1.0, "seasonality_signal": "Bearish", "seasonality_avg_return_pct": -0.82, "seasonality_years": 10, "seasonality_source": "test"}
    marks = service._reference_marks({"symbol": "TESTSYM"}, {"rows": [], "groups": []}, {}, {}, technical, seasonal)
    assert marks["marks"]["technical"]["Seasonality Trend"] == -1
    assert marks["marks"]["technical"]["4H / Daily Chart Trend"] == 1
    assert marks["marks"]["technical"]["4H chart trend"] is None
    assert marks["technical"] == 0


def test_put_call_walls_reads_the_book_only_from_a_chain():
    payload = options_service.get_put_call_walls("XAUUSD")
    assert payload["status"] == "disabled" and payload["symbol"] == "XAUUSD"
    assert payload["underlying_symbol"] == "GLD" and payload["strikes"] == []
    assert payload["put_wall"] is None and payload["call_wall"] is None and payload["put_call_oi_ratio"] is None
    assert payload["status_note"] and "estimated" in payload["status_note"]
    assert "open interest" in payload["method_note"].lower()


def test_put_call_walls_rejects_symbols_without_a_listed_book():
    with pytest.raises(KeyError):
        options_service.get_put_call_walls("EURUSD")


def test_put_call_walls_endpoint_contract():
    response = client.get("/api/options/XAUUSD/walls")
    assert response.status_code == 200
    body = response.json()
    assert body["symbol"] == "XAUUSD" and body["window_pct"] > 0
    assert body["request_id"] and body["generated_at"]
    assert client.get("/api/options/EURUSD/walls").status_code == 404
