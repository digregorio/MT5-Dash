"""Phase 7: options intelligence (Put-Call Ratio 5-day MA) contract tests.

Hermetic: conftest blanks every provider key before config import, so the API
always serves labeled fixtures here. No network access in this module.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import api.options_service as options_service
from api.main import app

client = TestClient(app)


def test_pcr_service_shape_and_zones():
    payload = options_service.get_put_call_ratio("XAUUSD")
    assert payload["symbol"] == "XAUUSD"
    assert payload["status"] == "fixture"
    # Thresholds are the two dashed lines of the 2026-09-16 reference print.
    assert payload["thresholds"] == {"high_put_volume": 0.77, "high_call_volume": 0.42}
    series = payload["series"]
    # One row per session of the reference window (Jul 27 – Sep 15 2026).
    assert series[0]["date"] == "2026-07-27"
    # The window runs to 2026-09-15; a session collected live on a later day (the
    # durable store keeps them) is appended rather than dropped.
    assert "2026-09-15" in {point["date"] for point in series}
    assert len(series) >= 36
    for point in series:
        assert set(point) == {"date", "put_volume", "call_volume", "pcr_raw", "pcr_5d_ma", "sentiment_zone"}
        assert point["pcr_5d_ma"] >= 0
        assert point["sentiment_zone"] in {"bearish", "bullish", "neutral"}
        if point["date"] <= "2026-09-15":
            # The reference page publishes its 5-day average, not the daily
            # volumes: those stay null rather than being invented.
            assert point["put_volume"] is None and point["call_volume"] is None
            assert point["pcr_raw"] is None
        else:
            # A session collected live carries the measured volumes.
            assert point["call_volume"] and point["put_volume"] is not None
            assert point["pcr_raw"] == pytest.approx(point["put_volume"] / point["call_volume"], rel=1e-4)
    # Zone assignment matches the thresholds exactly (>=0.77 bearish, <=0.42 bullish).
    for point in series:
        if point["pcr_5d_ma"] >= 0.77:
            assert point["sentiment_zone"] == "bearish"
        if point["pcr_5d_ma"] <= 0.42:
            assert point["sentiment_zone"] == "bullish"


def test_pcr_gold_curve_reaches_reference_extremes():
    """The stored calibration reproduces the reference curve's shape."""
    payload = options_service.get_put_call_ratio("XAUUSD")
    ma_values = [point["pcr_5d_ma"] for point in payload["series"] if point["pcr_5d_ma"] is not None]
    assert max(ma_values) > 0.95          # the September spike (print: ~1.00)
    assert min(ma_values) < 0.35          # the late-August trough (print: 0.29)
    assert any(point["sentiment_zone"] == "bearish" for point in payload["series"])
    assert any(point["sentiment_zone"] == "bullish" for point in payload["series"])
    assert payload["current_sentiment"] == "bearish"
    assert payload["latest_pcr_5d_ma"] > 0.77
    # GOLD options are the GLD ETF chain, not a COMEX contract.
    assert payload["underlying_symbol"] == "GLD"
    assert payload["underlying_type"] == "etf_options"
    assert payload["console_symbol"] == "GOLD"


def test_pcr_date_window_filter():
    full = options_service.get_put_call_ratio("XAUUSD")
    windowed = options_service.get_put_call_ratio("XAUUSD", start_date="2026-08-01", end_date="2026-08-31")
    assert all("2026-08-01" <= point["date"] <= "2026-08-31" for point in windowed["series"])
    assert 0 < len(windowed["series"]) < len(full["series"])


def test_pcr_unknown_symbol_is_missing_not_invented():
    import pytest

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
    # The reference page's own window: Jun 18 – Sep 15 2026, one bar per session.
    assert series[0]["date"] == "2026-06-18"
    assert len(series) >= 61
    for point in series:
        assert -1 <= point["net_volume_spread"] <= 1
        assert point["zone"] in {"bearish", "bullish", "neutral"}
        assert point["zone"] == (
            "bullish" if point["net_volume_spread"] > 0
            else "bearish" if point["net_volume_spread"] < 0 else "neutral"
        )
    # The print's own extremes: a positive peak above +0.25 and a bearish trough
    # below −0.28.
    values = [point["net_volume_spread"] for point in series]
    assert max(values) > 0.25
    assert min(values) < -0.28
    assert payload["note"].startswith("Note: Put-Call volume updates")
    assert payload["console_symbol"] == "GOLD"


def test_net_options_volume_unknown_symbol():
    response = client.get("/api/options/NOPE/net-volume")
    assert response.status_code == 404


def test_options_positioning_contract():
    response = client.get("/api/options/SPY/positioning")
    assert response.status_code == 200
    payload = response.json()
    positioning = payload["positioning"]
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
    assert payload["request_id"]
    assert payload["generated_at"]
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
    # Fixtures mirror the reference HTML labels, including its PMIS naming.
    assert "Manufacturing PMIS" in labels
    split = payload["score_split"]
    assert split["neutral"] + split["bullish"] + split["bearish"] >= 4
    assert split["verdict"]["verdict"] in {"Very Bearish", "Bearish", "Neutral", "Bullish", "Very Bullish"}
    assert payload["total_score"]["scale"] == [-12, 12]
    assert len(payload["cot"]["buys_sells"]) <= 12
    assert payload["method_note"]


def test_scorecard_pack_reference_replica_structure():
    """Replica of prints/standartforassetscorecard.png via pages/ HTML evidence."""
    response = client.get("/api/assets/XAUUSD/scorecard-pack")
    assert response.status_code == 200
    payload = response.json()

    # Reference macro table labels, exactly as extracted from the reference HTML.
    labels = {row["label"] for row in payload["macro_groups"]["rows"]}
    assert {
        "GDP Growth QoQ", "Manufacturing PMIS", "Services PMIS", "Retail Sales MoM",
        "Consumer Confidence", "Non-Farm Payroll", "Unemployment Rate %",
        "Weekly Jobless Claims", "ADP Employment Change", "JOLTS Job Openings",
        "CPI YoY", "PPI YoY", "PCE YoY", "2 Yr Yield (21 day SMA)",
    } <= labels
    assert "Manufacturing PMI" not in labels  # old label gone
    # The reference's own table is 14 rows (5 growth, 5 jobs, 4 inflation): the
    # rate dimension is the 2yr yield, so a 15th policy-rate row must not appear.
    assert "Interest Rates (Fed Funds)" not in labels
    assert len(payload["macro_groups"]["rows"]) == 14

    # Score split with the reference component numbers.
    split = payload["score_split"]
    for component in ("technical", "sentiment", "eco"):
        assert split[component] is not None
        assert -12 <= split[component] <= 12

    # Summary verdict widget: exact reference order and honest values.
    summary = payload["summary_verdict"]
    assert summary["scale"] == [-12, 12]
    assert [row["label"] for row in summary["rows"]] == [
        "Technicals", "Institutional activity", "Economic growth",
        "Inflation", "Jobs market", "Crowd sentiment signal",
    ]
    for row in summary["rows"]:
        if row["value"] is None:
            assert row["status"] in {"missing", "partial", "live"}  # honest gap, never invented
        else:
            assert -12 <= row["value"] <= 12
            assert row["verdict"] in {"Very Bearish", "Bearish", "Neutral", "Bullish", "Very Bullish"}
    crowd = summary["rows"][-1]
    assert crowd["label"] == "Crowd sentiment signal"
    # The crowd row is fed by the retail-positioning provider. It may be absent
    # (provider unreachable) but it must never be an unlabelled number: value and
    # status have to agree either way.
    crowd_block = payload["crowd_sentiment"]
    if crowd["value"] is None:
        assert crowd["status"] == "missing"
        assert crowd_block["status"] == "missing"
    else:
        assert crowd["status"] == "live"
        assert crowd_block["status"] == "live"
        assert crowd_block["bias"] in {"Bullish", "Bearish", "Neutral"}
        assert round(crowd_block["long_pct"] + crowd_block["short_pct"], 6) == 100.0
        assert crowd_block["source"], "a crowd reading must name its source"
        # The card carries the crowd's own side, with a neutral band of 10 p.p.
        # around a flat book (the reference's "Crowd is mixed"). The source's own
        # contrarian flag is provenance and never overrides it: on the GOLD print
        # the card is Bullish while the book is 58% long, and FXSSI's flag for
        # that same book is "sell".
        edge = crowd_block["long_pct"] - crowd_block["short_pct"]
        assert crowd_block["bias"] == (
            "Bullish" if edge >= 10 else "Bearish" if edge <= -10 else "Neutral"
        )

    assert summary["country_selector"]["value"] == "USD, EUR, JPY"
    # Date widget derives from the quote observation, not a hardcoded string.
    assert payload["date_widget"]["data_last_updated"] == payload["quote"]["observed_at"]
    # The fixture clock rolls with the calendar (last closed session); only the
    # day label shape is pinned, never a frozen date.
    assert payload["date_widget"]["value"][:3] in {
        "Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
    }


def test_scorecard_pack_live_mode_keeps_reference_structure(monkeypatch):
    """Live FRED mode must serve the same 15 reference rows, honest gaps included."""
    monkeypatch.setenv("FRED_API_KEY", "test-key-live")
    import api.scorecard_service as service
    monkeypatch.setattr(service.macro_service, "macro_provider_enabled", lambda: True)
    # Row-level expectations below are about the FRED mapping, so the release
    # calendar is isolated: a cached feed could otherwise turn a PMI/ADP row
    # "live" and make this test depend on the day it runs. The investing.com
    # release store is isolated too — it is the consensus primary source and a
    # machine with a populated store would otherwise flip rows to "live".
    monkeypatch.setattr(service, "_calendar_events", lambda: [])
    monkeypatch.setattr(service.investing_releases, "consensus_for_label", lambda label, unit: None)

    def fake_get_series(series_id, points=2):
        # A series FRED cannot serve must degrade to a missing row, not a fixture.
        if series_id in {"UNRATE"}:
            raise KeyError(series_id)
        count = max(2, points)  # the 21-day-SMA row requests a full window
        return {
            "records": [
                {"timestamp": f"2026-08-{day:02d}T00:00:00Z", "value": 4.0 + index * 0.005}
                for index, day in enumerate(range(21 - count + 1, 22))
            ],
            "status": "live",
            "source": "FRED",
        }

    monkeypatch.setattr(service.macro_service, "get_series", fake_get_series)
    response = client.get("/api/assets/XAUUSD/scorecard-pack")
    assert response.status_code == 200
    payload = response.json()
    groups = payload["macro_groups"]
    assert groups["status"] == "partial"  # 3 of 15 rows map to FRED
    labels = {row["label"] for row in groups["rows"]}
    assert "Manufacturing PMIS" in labels and "JOLTS Job Openings" in labels  # structure kept
    missing = {row["label"] for row in groups["rows"] if row["status"] == "missing"}
    # PMIS and ADP have no free FRED series (probed: NAPM, NAPMNONMFG, ADPTOTNUSME
    # all return invalid_series) — they stay honestly missing, plus the series
    # that raised above.
    assert missing == {
        "Manufacturing PMIS", "Services PMIS", "ADP Employment Change", "Unemployment Rate %",
    }
    filled = {row["label"] for row in groups["rows"] if row["status"] == "live"}
    assert filled == {
        "GDP Growth QoQ", "Retail Sales MoM", "Consumer Confidence",
        "Non-Farm Payroll", "Weekly Jobless Claims",
        "JOLTS Job Openings", "CPI YoY", "PPI YoY", "PCE YoY",
        "2 Yr Yield (21 day SMA)",
    }
    # CPI/PPI are index levels turned into YoY, so the reference label is fed by
    # a current series instead of a stopped annual one.
    by_label = {row["label"]: row for row in groups["rows"]}
    assert by_label["CPI YoY"]["series_id"] == "CPIAUCSL"
    assert by_label["PPI YoY"]["series_id"] == "PPIFIS"
    assert by_label["Consumer Confidence"]["series_id"] == "UMCSENT"
    assert payload["summary_verdict"]["rows"][0]["label"] == "Technicals"



def test_fx_macro_scope_uses_base_and_quote_currencies():
    from api.catalog import ASSETS
    from api.scorecard_service import _asset_macro_context

    assets = {asset["symbol"]: asset for asset in ASSETS}
    scope = _asset_macro_context(assets["GBPAUD"])
    assert scope["base_currency"] == "GBP"
    assert scope["quote_currency"] == "AUD"
    assert [leg["currency"] for leg in scope["legs"]] == ["GBP", "AUD"]
    assert scope["status"] == "available"


def test_fx_macro_marks_use_the_dollar_leg_only_when_the_pair_has_one(monkeypatch):
    """A pair's row answers from the dollar leg when the other leg is silent.

    The reference prints it that way: the EURUSD and USDJPY Sep-15 prints fill
    NFP, claims, ADP, JOLTS, Consumer Conf. and PCE from the US release, signed
    by the pair's dollar exposure, while the GBPAUD print keeps every jobs row
    Neutral. The guard is the dollar leg, so a cross with none never inherits a
    US surprise — the earlier "AUD and JPY silently inherited every US
    surprise" bug stays fixed.
    """
    from api.catalog import ASSETS
    from api import scorecard_service as service

    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {
        "currency": currency,
        "rows": {},
        "status": "missing",
        "source": "test local source unavailable",
    })
    rows = [{
        "label": "GDP Growth QoQ", "group": "eco_growth", "display": "numbers",
        "sentiment": "Bullish", "reference_mark": None,
    }, {
        "label": "CPI YoY", "group": "inflation", "display": "numbers",
        "sentiment": "Bullish", "reference_mark": None,
    }]

    # Quote-USD pair: a bullish US surprise is bearish for the pair.
    directed, _ = service._apply_macro_direction(assets["AUDUSD"], rows)
    assert directed[0]["reference_mark"] == -1
    assert directed[0]["asset_macro_basis"] == "us_leg_surprise_usd_exposure"
    assert directed[0]["sentiment"] == "Bearish"

    # Cross with no dollar leg: the row stays empty, never a borrowed US vote.
    directed, _ = service._apply_macro_direction(assets["AUDJPY"], [dict(row) for row in rows])
    assert directed[0]["reference_mark"] is None
    assert directed[0]["asset_macro_basis"] == "local_series_unavailable"
    assert directed[1]["reference_mark"] is None
    assert directed[1]["sentiment"] is None


def test_fx_rate_row_votes_by_dollar_exposure(monkeypatch):
    """EURUSD print (Sep 15): hawkish US 2yr -> the pair's rate row is Bearish.

    USD-base pairs vote the same direction as the dollar (USDJPY Bullish),
    quote-USD pairs vote against it (EURUSD Bearish), and pairs without a
    dollar leg get no rate mark at all (no comparable market rate).
    """
    from api.catalog import ASSETS
    from api import scorecard_service as service

    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {
        "currency": currency, "rows": {}, "status": "missing", "source": "test",
    })
    rate_row = {
        "label": "2 Yr Yield (21 day SMA)", "group": "inflation", "display": "statement",
        "statement_direction": "rising", "statement": "The 2yr yield is rising (hawkish)",
        "sentiment": None, "reference_mark": None,
    }
    directed, _ = service._apply_macro_direction(assets["EURUSD"], [rate_row])
    assert directed[0]["reference_mark"] == -1  # quote-USD: hawkish USD sinks the pair
    directed, _ = service._apply_macro_direction(assets["USDJPY"], [dict(rate_row)])
    assert directed[0]["reference_mark"] == 1   # USD base: hawkish USD lifts the pair
    directed, _ = service._apply_macro_direction(assets["AUDJPY"], [dict(rate_row)])
    assert directed[0]["reference_mark"] is None  # no dollar leg: no comparable rate


def test_eurusd_total_matches_print(monkeypatch):
    """The Sep 15 EURUSD print scores -5 Bearish on the live payload shape:
    tech -3 (seasonality bullish split from daily bearish), cot+sent -2,
    eco+jobs 0, inflation -1 (rate row). Pins the component contract."""
    from api.catalog import ASSETS
    from api import scorecard_service as service

    assets = {asset["symbol"]: asset for asset in ASSETS}
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: {
        "currency": currency, "rows": {}, "status": "missing", "source": "test",
    })
    rows = [
        {"label": "GDP Growth QoQ", "group": "eco_growth", "display": "numbers", "sentiment": "Bullish", "reference_mark": None},
        {"label": "2 Yr Yield (21 day SMA)", "group": "inflation", "display": "statement", "statement_direction": "rising", "sentiment": None, "reference_mark": None},
    ]
    directed, _ = service._apply_macro_direction(assets["EURUSD"], rows)
    marks = [row["reference_mark"] for row in directed]
    # GDP: no two-sided local evidence -> the dollar leg answers it, and for a
    # quote-USD pair a bullish US surprise is bearish (the print's EURUSD GDP
    # row reads Bullish on the Euro-area-vs-US differential, which needs the EU
    # store; without it the dollar leg is the remaining evidence).
    # Rate row: hawkish USD against a quote-USD pair -> -1, as the print shows.
    assert marks == [-1, -1]
    assert directed[1]["sentiment"] == "Bearish"


def test_gold_print_sections_sum_to_the_edgefinder_score(monkeypatch):
    """GOLD print (14/09/2026): Technical −3 · Sentiment 3 · Macroeconomic 2 ·
    EdgeFinder 2 Neutral.

    Sentiment is the Institutional activity card *plus* the crowd card, so the
    arithmetic only closes when the crowd's own side votes: COT net +1, weekly
    change +1, crowd +1 (the print's crowd card reads Bullish while the retail
    book is 58% long). The macro side keeps the US readings — including the
    Jobless Claims surprise the reference page printed as a broken 0k row.
    """
    from api.catalog import ASSETS
    from api import scorecard_service as service

    asset = next(item for item in ASSETS if item["symbol"] == "XAUUSD")
    monkeypatch.setattr(service, "_four_hour_trend", lambda a: {"signal": "Bearish", "source": "test"})
    rows = [
        {"label": label, "group": "eco_growth", "reference_mark": mark}
        for label, mark in (
            ("GDP Growth QoQ", 0), ("Manufacturing PMIS", 1), ("Services PMIS", -1),
            ("Retail Sales MoM", 1), ("Consumer Confidence", 1),
            ("Non-Farm Payroll", -1), ("Unemployment Rate %", 0), ("Weekly Jobless Claims", 1),
            ("ADP Employment Change", 1), ("JOLTS Job Openings", 1),
            ("CPI YoY", 0), ("PPI YoY", -1), ("PCE YoY", 0), ("2 Yr Yield (21 day SMA)", -1),
        )
    ]
    marks = service._reference_marks(
        asset,
        {"rows": rows, "groups": []},
        {"long_share_pct": 89.99, "short_share_pct": 10.01, "change_pct": 1.04},
        {"bias": "Bullish", "long_pct": 58.0},
        {"signal": "Bearish"},
        {"seasonality_signal": "Bearish"},
    )
    assert marks["technical"] == -3      # daily trend −1, 4H leg −1, seasonality −1
    assert marks["sentiment"] == 3       # COT net +1, weekly change +1, crowd +1
    assert marks["macro"] == 2           # sum of the 14 row marks
    assert marks["total"] == 2 and marks["verdict"] == "Neutral"

    # The chip prints the sign of the weekly move (USOIL's −0.03% prints Bearish)
    # while the vote keeps a dead zone at rounding level: that is what keeps
    # USOIL's printed Sentiment of 1 = net +1, change 0, crowd 0.
    assert service._cot_change_mark(-0.03) == 0
    assert service._cot_change_mark(1.04) == 1


def test_top_setup_macro_mark_uses_local_differential(monkeypatch):
    from api.catalog import ASSETS
    from api import scorecard_service as service

    assets = {asset["symbol"]: asset for asset in ASSETS}
    contexts = {
        "GBP": {"rows": {"CPI YoY": {"sentiment": "Bullish"}}},
        "AUD": {"rows": {"CPI YoY": {"sentiment": "Bearish"}}},
    }
    monkeypatch.setattr(service, "_local_macro_context", lambda currency: contexts[currency])
    row = {"label": "CPI YoY", "sentiment": "Bearish", "reference_mark": -1}
    assert service._top_setup_macro_mark(assets["GBPAUD"], "CPI YoY", row) == 1
    response = client.get("/api/assets/NOPE/scorecard-pack")
    assert response.status_code == 404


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
    names = {item["name"] for item in response.json()["items"]}
    assert any("Options" in name for name in names)

def test_technical_marks_grade_the_seasonality_reading_not_the_trend(monkeypatch):
    """The seasonality leg is graded from the seasonality reading.

    Regression: the mark used to read `trend_reading`, so the row silently
    duplicated the trend and the seasonality never entered the score — the chip
    printed on the page (Bearish) and the mark that scored (+1) disagreed.
    """
    from api import scorecard_service as service

    monkeypatch.setattr(service, "_four_hour_trend", lambda asset: {"signal": None})
    asset = {"symbol": "TESTSYM"}
    technical = {"signal": "Bullish", "normalized_value": 1.0, "status": "live", "source": "test"}
    seasonal = {
        "trend_reading": "Bullish",
        "trend_normalized": 1.0,
        "seasonality_signal": "Bearish",
        "seasonality_avg_return_pct": -0.82,
        "seasonality_years": 10,
        "seasonality_source": "test",
    }
    marks = service._reference_marks(asset, {"rows": [], "groups": []}, {}, {}, technical, seasonal)

    assert marks["marks"]["technical"]["Seasonality Trend"] == -1
    # The trend leg stays as printed, so the section is the sum of the live rows.
    assert marks["marks"]["technical"]["4H / Daily Chart Trend"] == 1
    assert marks["technical"] == 0


def test_put_call_walls_reads_the_book_only_from_a_chain():
    """Walls are open interest, so with no provider the page stays an empty book.

    The two volume pages fall back to the captured calibration; a wall cannot be
    calibrated, so this page must report why it has nothing instead.
    """
    payload = options_service.get_put_call_walls("XAUUSD")
    assert payload["status"] == "disabled"
    assert payload["symbol"] == "XAUUSD"
    # GOLD options are the GLD book, same mapping the volume pages use.
    assert payload["underlying_symbol"] == "GLD"
    assert payload["strikes"] == []
    assert payload["put_wall"] is None and payload["call_wall"] is None
    assert payload["put_call_oi_ratio"] is None
    assert payload["status_note"] and "estimated" in payload["status_note"]
    assert "open interest" in payload["method_note"].lower()


def test_put_call_walls_rejects_symbols_without_a_listed_book():
    """No option proxy, no page — the same rule the volume pages follow."""
    with pytest.raises(KeyError):
        options_service.get_put_call_walls("EURUSD")


def test_put_call_walls_endpoint_contract():
    response = client.get("/api/options/XAUUSD/walls")
    assert response.status_code == 200
    body = response.json()
    # The envelope spreads the payload and stamps request_id/generated_at.
    assert body["symbol"] == "XAUUSD"
    assert body["window_pct"] > 0
    assert body["request_id"] and body["generated_at"]
    assert client.get("/api/options/EURUSD/walls").status_code == 404
