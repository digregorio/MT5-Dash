"""Parity with the original Crowd Sentiment pages, without the network.

The fixtures in ``fixtures/crowd_reference`` are decoded from the snapshots in
``pages/Crowd Sentiment`` by ``scripts/extract_crowd_reference.py``:

* ``retail_sentiment.json`` — the 20 rows of the Retail Sentiment page (shares
  printed next to each bar) plus the Contrarian Signal stripe colour per row.
* ``retail_history.json`` — the 43 sessions of the Retail Sent. History page
  (stacked Long/Short bars, price line, net positioning bars).
* ``aaii.json`` — the 16 weekly AAII values the snapshot plots.
* ``aaii_source.json`` — AAII's own published table, the witness that those 16
  weeks are the survey's numbers and not a transcription.
* ``put_call_ratio.json`` / ``net_options_volume.json`` / ``walls.json`` — the
  three options pages' captured values (SPX500 chain, SPY open interest).

These tests re-derive the pages from those numbers and assert cell by cell, so a
failure means a *derivation* bug rather than "the source moved".
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from api import crowd_service
from providers.cot import ProviderError
from providers.sentiment import CrowdSentiment

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "crowd_reference"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


REFERENCE_BOARD = _fixture("retail_sentiment")
REFERENCE_HISTORY = _fixture("retail_history")
REFERENCE_AAII = _fixture("aaii")
AAII_SOURCE = _fixture("aaii_source")
REFERENCE_PCR = _fixture("put_call_ratio")


class _Adapter:
    """Stand-in for the FXSSI adapter (the page never reaches the network)."""

    def __init__(self, readings: dict[str, CrowdSentiment] | None = None, error: str | None = None):
        self._readings = readings or {}
        self._error = error

    def readings(self, *, force: bool = False):
        if self._error:
            raise ProviderError(self._error, "offline in tests")
        return self._readings


def _reading(symbol: str, long_pct: float) -> CrowdSentiment:
    return CrowdSentiment(
        symbol=symbol,
        long_pct=long_pct,
        short_pct=round(100 - long_pct, 2),
        source_signal="sell" if long_pct > 50 else "buy",
        source="FXSSI Current Ratio",
        observed_at="2026-10-21T16:03:00+00:00",
    )


@pytest.fixture()
def offline(monkeypatch):
    """No live feed and no price store: the capture alone drives the pages."""
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: ({}, "sentiment_unavailable"))
    monkeypatch.setattr(crowd_service, "_price_series", lambda symbol, dates: {})
    crowd_service.reset_crowd_state()
    yield crowd_service
    crowd_service.reset_crowd_state()


@pytest.fixture()
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(crowd_service, "_STORE_DIR", tmp_path)
    yield tmp_path


# --- Retail Sentiment ---------------------------------------------------------

def test_the_board_reproduces_every_reference_cell(offline):
    payload = offline.retail_sentiment()
    rows = {row["symbol"]: row for row in payload["rows"]}
    assert set(rows) == {row["symbol"] for row in REFERENCE_BOARD["rows"]}
    for reference in REFERENCE_BOARD["rows"]:
        row = rows[reference["symbol"]]
        assert row["long_pct"] == pytest.approx(reference["long_pct"], abs=0.01)
        assert row["short_pct"] == pytest.approx(reference["short_pct"], abs=0.01)


def test_the_stripe_is_the_snapshot_stripe(offline):
    """The 60/40 band reproduces all twenty stripes of the original."""
    rows = {row["symbol"]: row for row in offline.retail_sentiment()["rows"]}
    for reference in REFERENCE_BOARD["rows"]:
        assert rows[reference["symbol"]]["signal"] == reference["signal"], reference["symbol"]


def test_the_board_is_sorted_by_long_share(offline):
    long_shares = [row["long_pct"] for row in offline.retail_sentiment()["rows"]]
    assert long_shares == sorted(long_shares, reverse=True)


def test_live_fx_rows_replace_the_snapshot_on_their_own_symbol(monkeypatch):
    """FXSSI is the reference's own FX source: its reading wins, and only there."""
    readings = {"EURUSD": _reading("EURUSD", 82.0)}
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: (readings, None))
    payload = crowd_service.retail_sentiment()
    rows = {row["symbol"]: row for row in payload["rows"]}
    assert rows["EURUSD"]["long_pct"] == 82.0
    assert rows["EURUSD"]["source"] == crowd_service.RETAIL_SOURCE
    # A metal row keeps the capture: the snapshot's GOLD is a futures book, not
    # FXSSI's spot XAUUSD, so substituting it would change the instrument.
    assert rows["GOLD"]["source"] == crowd_service.REFERENCE_SOURCE
    assert rows["GOLD"]["long_pct"] == pytest.approx(8.91, abs=0.01)
    assert payload["coverage"]["live"] == 1
    assert payload["coverage"]["reference"] == 19


def test_the_reference_fx_rows_are_the_fxssi_values():
    """The capture's FX rows are FXSSI to the integer — that identifies the source.

    The live page reported these shares on 21/10/2026 (NZDUSD 74, EURUSD 69,
    USDCHF 62, USDJPY 54, GBPUSD 44, USDCAD 36, AUDUSD 45): the snapshot prints
    the same numbers, which is why the clone serves FXSSI live on those rows.
    """
    published = {"NZDUSD": 74, "EURUSD": 69, "USDCHF": 62, "USDJPY": 54,
                 "GBPUSD": 44, "USDCAD": 36, "AUDUSD": 45}
    rows = {row["symbol"]: row for row in REFERENCE_BOARD["rows"]}
    for symbol, share in published.items():
        assert rows[symbol]["long_pct"] == pytest.approx(share, abs=0.01)


def test_the_signal_band_boundaries(offline):
    assert offline.signal_for(60) == "red"
    assert offline.signal_for(59.9) == "grey"
    assert offline.signal_for(40.1) == "grey"
    assert offline.signal_for(40) == "blue"
    assert offline.contrarian_bias(80) == "Bearish"
    assert offline.contrarian_bias(20) == "Bullish"
    assert offline.contrarian_bias(50) == "Neutral"


def test_an_offline_page_says_so(offline):
    payload = offline.retail_sentiment()
    assert payload["status"] == "reference"
    assert payload["warnings"] == ["sentiment_unavailable"]
    assert payload["coverage"]["live"] == 0


# --- Retail Sent. History -----------------------------------------------------

def test_the_history_is_seeded_with_the_reference_sessions(offline, store):
    payload = offline.retail_history("EURUSD")
    reference = REFERENCE_HISTORY["points"]
    assert payload["sessions"] == len(reference) == 43
    for got, want in zip(payload["points"], reference):
        assert got["date"] == want["date"]
        assert got["long_pct"] == pytest.approx(want["long_pct"], abs=0.05)
        assert got["short_pct"] == pytest.approx(want["short_pct"], abs=0.05)
        assert got["net_pct"] == pytest.approx(want["net_pct"], abs=0.25)
        assert got["price"] == pytest.approx(want["price"], abs=0.0006)


def test_the_history_never_interpolates_a_missing_session(offline, store):
    """43 weekday sessions between 24/08 and 21/10 — no weekend is invented."""
    payload = offline.retail_history("EURUSD")
    dates = [datetime.strptime(point["date"], "%Y-%m-%d") for point in payload["points"]]
    assert all(day.weekday() < 5 for day in dates)
    gaps = {(b - a).days for a, b in zip(dates, dates[1:])}
    assert gaps <= {1, 3}  # a weekend, never a fabricated mid-week session


def test_a_live_reading_appends_only_its_own_session(monkeypatch, store):
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: ({}, None))
    seeded = crowd_service.retail_history("EURUSD")
    readings = {"EURUSD": _reading("EURUSD", 88.0)}
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: (readings, None))
    payload = crowd_service.retail_history(
        "EURUSD", sessions=60,
    )
    assert len(payload["points"]) == len(seeded["points"])
    latest = payload["points"][-1]
    assert latest["date"] == "2026-10-21"
    assert latest["long_pct"] == 88.0
    assert latest["source"] == crowd_service.RETAIL_SOURCE
    assert payload["coverage"]["live_sessions"] == 1


def test_a_reading_is_dated_by_its_own_observation_not_the_wall_clock(monkeypatch, store):
    """A feed stamp from an earlier session lands there, not on today's date."""
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: ({}, None))
    crowd_service.retail_history("EURUSD")
    stale = _reading("EURUSD", 41.0)
    stale.observed_at = "2026-10-19T18:00:00+00:00"
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: ({"EURUSD": stale}, None))
    payload = crowd_service.retail_history("EURUSD", sessions=60)
    by_date = {point["date"]: point for point in payload["points"]}
    assert by_date["2026-10-19"]["long_pct"] == 41.0
    assert by_date["2026-10-21"]["source"] == crowd_service.REFERENCE_SOURCE


def test_a_stored_close_overrides_the_capture_price(monkeypatch, store):
    """A measured close beats the captured one; the point keeps its own label."""
    monkeypatch.setattr(crowd_service, "_live_readings", lambda: ({}, None))
    monkeypatch.setattr(
        crowd_service, "_price_series",
        lambda symbol, dates: {day: 1.1111 for day in dates},
    )
    payload = crowd_service.retail_history("EURUSD")
    assert payload["coverage"]["price_sessions"] == payload["sessions"]
    assert {point["price_source"] for point in payload["points"]} == {"stored daily bars"}
    assert {point["price"] for point in payload["points"]} == {1.1111}


def test_history_is_scoped_to_its_own_symbol(offline, store):
    """A pair with no capture starts empty instead of borrowing EURUSD's book."""
    with pytest.raises(KeyError):
        offline.retail_history("GBPUSD")
    assert not (store / "GBPUSD.json").exists()


def test_an_unknown_symbol_is_a_miss(offline, store):
    with pytest.raises(KeyError):
        offline.retail_history("NIKKEI")


# --- AAII Sentiment -----------------------------------------------------------

def test_every_reference_week_is_the_published_survey_row():
    source = {row["week_start"]: row for row in AAII_SOURCE["weeks"]}
    for week in REFERENCE_AAII["weeks"]:
        row = source[week["week_start"]]
        assert row["bullish"] == pytest.approx(week["bullish"], abs=0.01)
        assert row["bearish"] == pytest.approx(week["bearish"], abs=0.01)
        # The reference computes Neutral as the remainder of its two lines.
        assert row["neutral"] == pytest.approx(week["neutral"], abs=0.11)


def test_the_reference_window_ends_on_the_latest_report():
    assert REFERENCE_AAII["weeks"][-1]["week_start"] == "2026-10-12"
    assert AAII_SOURCE["current"]["week_ending"] == "2026-10-14"
    assert AAII_SOURCE["current"]["week_start"] == "2026-10-12"


def test_the_current_week_matches_the_table():
    latest = AAII_SOURCE["weeks"][0]
    current = AAII_SOURCE["current"]
    assert latest["reported"] == current["week_ending"]
    assert latest["bullish"] == current["bullish"]
    assert latest["bearish"] == current["bearish"]


def test_the_aaii_page_serves_the_reference_window(monkeypatch):
    payload = {
        "status": "live",
        "source": "AAII Investor Sentiment Survey",
        "origin": "cache",
        "retrieved_at": "2026-10-21T16:10:00+00:00",
        "weeks": AAII_SOURCE["weeks"],
        "current": AAII_SOURCE["current"],
        "method_note": "survey",
    }

    class _Adapter:
        def survey(self, *, force: bool = False):
            return payload

    monkeypatch.setattr(crowd_service, "_aaii_adapter", lambda: _Adapter())
    page = crowd_service.aaii_sentiment(weeks=16)
    assert len(page["weeks"]) == 16
    assert page["weeks"][0]["week_start"] == REFERENCE_AAII["weeks"][0]["week_start"]
    assert page["weeks"][-1]["week_start"] == REFERENCE_AAII["weeks"][-1]["week_start"]
    assert page["averages"] == {"bullish": 37.5, "neutral": 31.0, "bearish": 31.5}


# --- options pages of the same folder -----------------------------------------

def test_the_pcr_capture_belongs_to_spx500():
    assert REFERENCE_PCR["symbol"] == "SPX500"
    thresholds = REFERENCE_PCR["thresholds"]
    assert thresholds["high_put_volume"] > thresholds["high_call_volume"]


def test_the_pcr_calibration_serves_the_snapshot_curve():
    from api import options_service

    options_service.reset_options_state()
    payload = options_service.get_put_call_ratio("SPX500")
    assert payload["underlying_symbol"] == "^SPX"
    assert len(payload["series"]) == len(REFERENCE_PCR["series"])
    by_date = {point["date"]: point["pcr_5d_ma"] for point in payload["series"]}
    for point in REFERENCE_PCR["series"]:
        assert by_date[point["date"]] == pytest.approx(point["pcr_5d_ma"], abs=1e-6)
    assert payload["thresholds"]["high_put_volume"] == pytest.approx(
        REFERENCE_PCR["thresholds"]["high_put_volume"], abs=1e-4)
    assert payload["thresholds"]["high_call_volume"] == pytest.approx(
        REFERENCE_PCR["thresholds"]["high_call_volume"], abs=1e-4)


def test_spx500_is_covered_by_the_options_pages():
    from api import options_service

    assert "SPX500" in options_service.OPTIONS_COVERAGE
    coverage = options_service.get_options_coverage()
    assert "SPX500" in coverage["covered_symbols"]


def test_net_volume_never_invents_a_spx500_session():
    """SPX500 has no captured net-volume history; an empty book is a miss."""
    from api import options_service

    options_service.reset_options_state()
    with pytest.raises(KeyError):
        options_service.get_net_options_volume("SPX500")


# --- HTTP contracts ------------------------------------------------------------

def test_the_three_pages_answer_the_contracts(offline, store):
    """Response models are strict (`extra="forbid"`), so this pins the payloads."""
    from fastapi.testclient import TestClient

    from api.main import app

    monkeypatch_client = TestClient(app)
    retail = monkeypatch_client.get("/api/crowd/retail-sentiment")
    assert retail.status_code == 200
    body = retail.json()
    assert len(body["rows"]) == 20
    assert body["coverage"]["rows"] == 20
    assert body["signal_thresholds"] == {"red": 60.0, "blue": 40.0}

    history = monkeypatch_client.get("/api/crowd/retail-history", params={"symbol": "EURUSD"})
    assert history.status_code == 200
    assert history.json()["sessions"] == 43

    assert monkeypatch_client.get(
        "/api/crowd/retail-history", params={"symbol": "NIKKEI"}
    ).status_code == 404
