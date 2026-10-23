"""Datasource integration: consensus calendar, crowd sentiment, COT split, trend.

These lock the honesty rules that the Scorecard depends on:

* a forecast is only ever paired with an actual from the *same* release;
* the crowd bias is contrarian, exactly as the source page's own flag;
* the COT Long%/Short% is a split that sums to 100%;
* the trend reading is computed from stored bars, never from a symbol hash.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

UTC = timezone.utc


# --- consensus calendar -------------------------------------------------------

def test_parse_value_handles_feed_formatting():
    from providers.calendar import parse_value

    assert parse_value("0.8%") == 0.8
    assert parse_value("-0.1%") == -0.1
    assert parse_value("209K") == 209_000
    assert parse_value("1.2M") == 1_200_000
    assert parse_value("-16") == -16
    assert parse_value("") is None
    assert parse_value(None) is None
    # A sentence is not a number: it must not become one.
    assert parse_value("FOMC Statement") is None


def _event(title, when, forecast="", previous="", actual="", country="USD"):
    from providers.calendar import CalendarEvent

    return CalendarEvent(
        title=title,
        country=country,
        impact="High",
        when=when,
        forecast_raw=forecast,
        previous_raw=previous,
        actual_raw=actual,
    )


def test_match_event_prefers_exact_title_over_substring():
    """'Retail Sales m/m' must not be satisfied by 'Core Retail Sales m/m'."""
    from providers.calendar import match_event

    now = datetime(2026, 9, 13, tzinfo=UTC)
    core = _event("Core Retail Sales m/m", now + timedelta(days=3), forecast="0.5%")
    headline = _event("Retail Sales m/m", now + timedelta(days=3), forecast="0.8%")
    matched = match_event([core, headline], "Retail Sales MoM", now=now)
    assert matched is not None and matched.title == "Retail Sales m/m"
    # With only the core event present there is no match — never a near-miss.
    assert match_event([core], "Retail Sales MoM", now=now) is None


def test_match_event_ignores_other_currencies_and_distant_dates():
    from providers.calendar import match_event

    now = datetime(2026, 9, 13, tzinfo=UTC)
    gbp = _event("Unemployment Rate", now + timedelta(days=1), forecast="4.9%", country="GBP")
    ancient = _event("Unemployment Rate", now - timedelta(days=200), forecast="4.5%")
    assert match_event([gbp], "Unemployment Rate %", now=now) is None
    assert match_event([ancient], "Unemployment Rate %", now=now) is None


def test_consensus_surprise_requires_a_published_actual():
    """Surprise is actual − forecast of one event, and only once it is out."""
    from providers.calendar import consensus_for

    now = datetime(2026, 9, 13, tzinfo=UTC)
    pending = _event("Non-Farm Employment Change", now + timedelta(days=2), forecast="55K")
    block = consensus_for("Non-Farm Payroll", [pending], now=now)
    assert block["forecast"] == 55_000
    assert block["actual"] is None
    assert block["surprise"] is None
    assert "pending" in block["surprise_reason"]

    released = _event("Non-Farm Employment Change", now - timedelta(days=2), forecast="55K", actual="162K")
    block = consensus_for("Non-Farm Payroll", [released], now=now)
    assert block["surprise"] == pytest.approx(107_000)
    assert block["surprise_reason"] is None


def test_no_consensus_for_a_market_observed_row():
    """The 2Y yield is not a release, so there is no consensus to look up."""
    from providers.calendar import consensus_for

    now = datetime(2026, 9, 13, tzinfo=UTC)
    events = [_event("Federal Funds Rate", now + timedelta(days=3), forecast="4.00%")]
    assert consensus_for("2 Yr Yield (21 day SMA)", events, now=now) is None


# --- crowd sentiment ---------------------------------------------------------

FXSSI_SNIPPET = """
<div class="line" data-avg="30.7">
  <div class="symbol">XAUUSD</div>
  <div class="ratio">
    <div class="average-line">&nbsp;</div>
    <div class="ratio-bar-left"
         style="width: 69%;">69%
    </div>
    <div class="ratio-bar-divider" style="left: 69%;"></div>
    <div class="ratio-bar-right"
         style="width: 31%;">31%
    </div>
  </div>
  <div class="signal sell"></div>
</div>
<div class="line" data-avg="12.0">
  <div class="symbol">GBPUSD</div>
  <div class="ratio">
    <div class="ratio-bar-left"
         style="width: 49%;">49%
    </div>
    <div class="ratio-bar-right"
         style="width: 51%;">51%
    </div>
  </div>
  <div class="signal neutral"></div>
</div>
"""


def test_parse_fxssi_reads_real_markup_and_maps_symbols():
    from providers.sentiment import parse_fxssi

    readings = parse_fxssi(FXSSI_SNIPPET, "2026-09-13T00:00:00Z")
    assert set(readings) == {"XAUUSD", "GBPUSD"}
    gold = readings["XAUUSD"]
    assert (gold.long_pct, gold.short_pct) == (69.0, 31.0)
    # The bias is the contrarian signal (net-long book reads Bearish), matching
    # the source page's own flag and the 30/09 print (Sentiment −1 beside a
    # long book).
    assert gold.bias == "Bearish"
    # The source's own contrarian flag travels as provenance, agreeing here.
    assert gold.source_signal == "sell"
    # The shares are a complete split.
    assert round(gold.long_pct + gold.short_pct, 6) == 100.0
    assert readings["GBPUSD"].bias == "Neutral"


def test_parse_fxssi_returns_nothing_when_the_markup_changes():
    """A restructured page must yield no reading, never a wrong one."""
    from providers.sentiment import parse_fxssi

    assert parse_fxssi("<html><body>maintenance</body></html>", "t") == {}


def test_crowd_bias_is_contrarian_with_a_neutral_band():
    from providers.sentiment import CrowdSentiment

    def reading(long_pct, short_pct):
        return CrowdSentiment(
            symbol="XAUUSD",
            long_pct=long_pct,
            short_pct=short_pct,
            source_signal=None,
            source="test",
            observed_at="t",
        )

    # Fade the crowd: net-long reads Bearish, net-short Bullish.
    assert reading(80.0, 20.0).bias == "Bearish"
    assert reading(20.0, 80.0).bias == "Bullish"
    # One band for every page: the reference's Contrarian Signal stripe (60/40).
    # A 58/42 book is the stripe's grey ("Crowd is mixed"), not a faded crowd.
    assert reading(51.0, 49.0).bias == "Neutral"
    assert reading(54.0, 46.0).bias == "Neutral"
    assert reading(58.0, 42.0).bias == "Neutral"
    assert reading(60.0, 40.0).bias == "Bearish"
    assert reading(40.0, 60.0).bias == "Bullish"


# --- COT split ---------------------------------------------------------------

def test_cot_share_is_a_split_that_sums_to_100(monkeypatch):
    import api.scorecard_service as service

    monkeypatch.setattr(
        service.enrichment_service,
        "get_cot_history",
        lambda symbol, report_count=26: {
            "status": "live",
            "mapping_confirmed": True,
            "contract_name": "GOLD - COMMODITY EXCHANGE INC.",
            "source": "CFTC public reports",
            "reports": [
                {"report_date": "2026-09-08", "noncommercial_long": 261_007, "noncommercial_short": 29_047,
                 "net_noncommercial": 231_960, "open_interest": 411_227},
                {"report_date": "2026-09-01", "noncommercial_long": 250_000, "noncommercial_short": 30_000,
                 "net_noncommercial": 220_000, "open_interest": 400_000},
            ],
        },
    )
    cot = service._cot_pack("XAUUSD")
    assert round(cot["long_share_pct"] + cot["short_share_pct"], 6) == 100.0
    # The share of open interest is a different denominator, reported apart.
    assert cot["open_interest_share_pct"] == pytest.approx(70.53, abs=0.01)


# --- macro row honesty -------------------------------------------------------

def _row(**overrides):
    import api.scorecard_service as service

    kwargs = dict(
        label="Retail Sales MoM", series_id="RSAFSNA", unit="%", actual=0.9,
        forecast=None, previous=-0.6, period="2026-07-01", status="live",
        source="FRED", group="eco_growth", frequency="monthly",
    )
    kwargs.update(overrides)
    return service._macro_row(**kwargs)


def test_row_never_pairs_a_forecast_with_another_releases_actual():
    pending = {
        "title": "Retail Sales m/m", "event_date": "2026-09-16T08:30:00+00:00",
        "impact": "Medium", "forecast": 0.8, "previous": -0.6, "actual": None,
        "released": False, "raw_unit": "%", "source": "feed",
    }
    row = _row(consensus=pending)
    # The consensus is visible and marked as belonging to the next release...
    assert row["forecast"] == 0.8
    assert row["forecast_basis"] == "next_release"
    # ...and Surprise stays empty, because the actual is from the previous one.
    assert row["surprise"] is None
    assert row["mark_basis_kind"] == "change_vs_previous"
    assert "pending" in row["surprise_reason"]


def test_row_uses_one_release_for_actual_forecast_and_surprise():
    released = {
        "title": "Retail Sales m/m", "event_date": "2026-08-14T08:30:00+00:00",
        "impact": "Medium", "forecast": 0.3, "previous": -0.2, "actual": 0.9,
        "released": True, "raw_unit": "%", "source": "feed",
    }
    row = _row(consensus=released)
    assert row["forecast_basis"] == "same_release"
    assert row["actual"] == 0.9 and row["forecast"] == 0.3
    assert row["surprise"] == pytest.approx(0.6)
    assert row["mark_basis_kind"] == "surprise"
    # Actual/forecast/surprise and the period all describe the same event.
    assert row["period"].startswith("2026-08-14")


def test_consensus_value_converts_units_or_refuses():
    import api.scorecard_service as service

    # '209K' arrives as 209000 and the row quotes thousands.
    assert service._consensus_value(209_000, "k", "k") == 209.0
    # 7.27M against a thousands row.
    assert service._consensus_value(7_270_000, "M", "k") == 7270.0
    # Percentages stay percentages.
    assert service._consensus_value(0.8, "%", "%") == 0.8
    # A percent consensus cannot feed a thousands row.
    assert service._consensus_value(0.8, "%", "k") is None


# --- trend reading -----------------------------------------------------------

def test_trend_verdict_bands():
    import api.scorecard_service as service

    assert service._trend_verdict(0.9) == "Very Bullish"
    assert service._trend_verdict(0.2) == "Bullish"
    assert service._trend_verdict(0.0) == "Neutral"
    assert service._trend_verdict(-0.2) == "Bearish"
    assert service._trend_verdict(-0.9) == "Very Bearish"
    assert service._trend_verdict(None) is None


def test_trend_reading_is_the_daily_sma3_vs_sma14_crossover(monkeypatch):
    """"4H / Daily Chart Trend" = daily SMA(3) against SMA(14).

    The rule was verified against the reference snapshot: GOLD's trend cell is
    negative there, and its SMA3/SMA14 spread is −1.06% at the same date.
    """
    import api.scorecard_service as service

    rising = [(datetime(2026, 1, 1, tzinfo=UTC) + timedelta(days=i), 100.0 + i * 2) for i in range(60)]
    monkeypatch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=30: {"rows": rising, "source": "provider"},
    )
    reading = service._technical_signal({"symbol": "XAUUSD"})
    assert reading["status"] == "live"
    assert reading["signal"] == "Bullish"
    # Direction only: the reference grades a crossover, not a magnitude.
    assert reading["normalized_value"] == 1.0
    assert reading["sma_fast"] > reading["sma_slow"]
    assert reading["spread_pct"] > 0
    assert "SMA3 vs SMA14" in reading["source"]
    assert reading["bars"] == 60

    falling = [(stamp, 300.0 - i * 2) for i, (stamp, _) in enumerate(rising)]
    monkeypatch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=30: {"rows": falling, "source": "provider"},
    )
    assert service._technical_signal({"symbol": "XAUUSD"})["signal"] == "Bearish"

    # A flat series leaves the two averages equal: Neutral, not a coin flip.
    flat = [(stamp, 100.0) for stamp, _ in rising]
    monkeypatch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=30: {"rows": flat, "source": "provider"},
    )
    neutral = service._technical_signal({"symbol": "XAUUSD"})
    assert neutral["signal"] == "Neutral"
    assert neutral["normalized_value"] == 0.0


def test_trend_reading_is_missing_without_enough_bars(monkeypatch):
    import api.scorecard_service as service

    monkeypatch.setattr(service.history_store, "daily_sample", lambda symbol, min_rows=30: None)
    reading = service._technical_signal({"symbol": "XAUUSD"})
    assert reading["signal"] is None
    assert reading["status"] == "missing"
    assert reading["normalized_value"] is None


def test_seasonality_reports_the_shortfall_instead_of_a_verdict(monkeypatch):
    import api.scorecard_service as service

    # One year of bars: not enough for a calendar-month average.
    rows = [(datetime(2026, 8, 1, tzinfo=UTC) + timedelta(days=i), 100.0 + i) for i in range(40)]
    monkeypatch.setattr(
        service.history_store, "daily_sample",
        lambda symbol, min_rows=20: {"rows": rows, "source": "provider"},
    )
    signal = service._seasonality_signal({"symbol": "XAUUSD"}, {"signal": "Neutral", "normalized_value": 0.0, "status": "live", "source": "test"}, None)
    assert signal["seasonality_signal"] is None
    assert signal["seasonality_status"] == "missing"
    assert "needed" in signal["seasonality_source"]
