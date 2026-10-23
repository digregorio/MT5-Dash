"""One datum, one record: the same close/score wherever a page shows it.

The project has one canonical daily store (``data/store/daily_bars``). Pages that
need a longer window keep an **archive of the sessions the central store does
not hold** — never a second copy of the same dates. These tests pin that rule,
because a duplicated series is invisible in any single page and only shows up as
two different closes for the same instrument on two pages.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest

from api import indicator_service, scenario_backtests_service, trade_plan_service
from data import history

ROOT = Path(__file__).resolve().parents[1]
# The gate tests the versioned snapshot the suite actually reads (conftest
# freezes every store seam onto ``fixtures/``), not the live worker store.
STORE = ROOT / "fixtures" / "store_reference" / "daily_bars"
HAS_STORE = STORE.exists()

needs_store = pytest.mark.skipif(not HAS_STORE, reason="the daily store is not present in this checkout")


def _central(symbol: str) -> list[tuple[str, float]]:
    sample = history.daily_sample(symbol, min_rows=30)
    assert sample is not None and sample["source"] != "fixture_seed"
    return [(stamp.date().isoformat(), float(close)) for stamp, close in sample["rows"]]


@needs_store
@pytest.mark.parametrize("symbol", ["XAUUSD", "AAPL", "EURUSD"])
def test_the_scenario_series_ends_on_the_central_close(symbol: str) -> None:
    central = _central(symbol)
    series = scenario_backtests_service.deep_series(symbol)
    assert series is not None
    assert (series.dates[-1], series.closes[-1]) == central[-1]


@needs_store
@pytest.mark.parametrize("symbol", ["XAUUSD", "AAPL"])
def test_the_scenario_series_never_repeats_a_session(symbol: str) -> None:
    series = scenario_backtests_service.deep_series(symbol)
    assert series is not None
    assert series.dates == sorted(series.dates)
    assert len(series.dates) == len(set(series.dates))


@needs_store
def test_indicator_and_trade_ideas_publish_the_same_last_close() -> None:
    for symbol in ("XAUUSD", "EURUSD", "AAPL"):
        central = _central(symbol)[-1][1]
        indicator = indicator_service.get_indicator(symbol, "1M")
        plan = trade_plan_service.get_trade_plan(symbol, sessions=30)
        assert indicator["latest_close"] == pytest.approx(central, abs=0.005)
        assert plan["latest_close"] == indicator["latest_close"]
        assert indicator["coverage"]["last_bar"] == plan["as_of"]


def test_the_archive_keeps_only_sessions_the_central_store_lacks(monkeypatch) -> None:
    central = [{"date": "2026-10-20", "close": 1.0}, {"date": "2026-10-21", "close": 2.0}]
    monkeypatch.setattr(scenario_backtests_service, "_central_closes", lambda symbol: central)
    bars = [
        {"date": "2026-01-02", "close": 0.5},
        {"date": "2026-10-20", "close": 9.9},  # central wins this date
        {"date": "2026-10-21", "close": 9.9},
    ]
    archived = scenario_backtests_service._archive_only("TEST", bars)
    assert archived == [{"date": "2026-01-02", "close": 0.5}]


def test_a_stale_deep_file_cannot_change_the_latest_close(monkeypatch) -> None:
    stale = {"symbol": "TEST", "source": "store", "updated_at": "2026-01-01T00:00:00+00:00",
             "bars": [{"date": "2026-01-02", "close": 0.5}, {"date": "2026-10-19", "close": 9.9}]}
    central = [{"date": "2026-10-20", "close": 1.0}, {"date": "2026-10-21", "close": 2.0}]
    monkeypatch.setattr(scenario_backtests_service, "_load_deep", lambda symbol: stale)
    monkeypatch.setattr(scenario_backtests_service, "_central_closes", lambda symbol: central)
    series = scenario_backtests_service.deep_series("TEST")
    assert series is not None
    # 2026-10-19 is older than the central store's first bar, so it is archive;
    # the overlapping dates are never taken from the stale file.
    assert series.dates == ["2026-01-02", "2026-10-19", "2026-10-20", "2026-10-21"]
    assert series.closes[-1] == 2.0


def test_saving_a_deep_fetch_writes_only_the_older_tail(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scenario_backtests_service, "_DEEP_DIR", tmp_path)
    central = [{"date": "2026-10-20", "close": 1.0}]
    monkeypatch.setattr(scenario_backtests_service, "_central_closes", lambda symbol: central)
    scenario_backtests_service._save_deep("TEST", [
        {"date": "2026-01-02", "close": 0.5},
        {"date": "2026-10-20", "close": 9.9},
    ], "provider")
    stored = json.loads((tmp_path / "TEST.json").read_text(encoding="utf-8"))
    assert stored["bars"] == [{"date": "2026-01-02", "close": 0.5}]


def test_a_fully_covered_deep_file_is_removed(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(scenario_backtests_service, "_DEEP_DIR", tmp_path)
    path = tmp_path / "TEST.json"
    path.write_text(json.dumps({"bars": [{"date": "2026-10-20", "close": 9.9}]}), encoding="utf-8")
    monkeypatch.setattr(scenario_backtests_service, "_central_closes",
                        lambda symbol: [{"date": "2026-10-20", "close": 1.0}])
    scenario_backtests_service._save_deep("TEST", [{"date": "2026-10-20", "close": 9.9}], "provider")
    assert not path.exists()


def test_the_scenario_capture_is_measured_on_its_recorded_window() -> None:
    capture = scenario_backtests_service._load_capture()
    assert capture is not None
    assert capture["as_of"] == "2026-10-19"
    payload = scenario_backtests_service.get_scenario_backtests("US500")
    assert payload["capture"]["as_of"] == "2026-10-19"
    # The window is part of the payload, so a reader can tell the matrix is not
    # silently recomputed on today's session.
    assert payload["capture"]["as_of_note"]
