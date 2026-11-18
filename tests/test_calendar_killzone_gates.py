"""Weekend gate for killzone alerts and the rationalized economic-event ladder.

Two regressions in one file:

* Killzone toasts used to fire straight through the weekend — Saturday is a
  closed market and Friday's Asia window sits after the Friday close.
* The old calendar path alerted every feed "high" event equally, so Canadian
  employment beeped while US payroll (the release that actually moves the
  market) had no dedicated ladder and no console banner.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest

from core.time_service import NY_TZ
from services.economic_calendar_service import CALENDAR_COLUMNS, EconomicCalendarService
from services.trade_enrichment import killzone_alert_windows


# ------------------------------------------------------------ killzone gate
def test_killzone_alert_gate_by_weekday():
    monday = killzone_alert_windows(0)
    friday = killzone_alert_windows(4)
    saturday = killzone_alert_windows(5)
    sunday = killzone_alert_windows(6)
    assert "asia_kz" in monday and "ny_pm_kz" in monday
    # Friday Asia (18:00-21:00 NY) is after the market close.
    assert "asia_kz" not in friday
    assert {"london_kz", "ny_am_kz", "ny_pm_kz"} == set(friday)
    # Saturday: closed market, nothing.
    assert saturday == ()
    # Sunday: restart with the Asia open only.
    assert sunday == ("asia_kz",)
    # Legacy path without a NY date keeps the current behavior.
    assert set(killzone_alert_windows(None)) == {"asia_kz", "london_kz", "ny_am_kz", "ny_pm_kz"}


# ------------------------------------------------------- calendar ranking
def _service(tmp_path: Path, events: list[dict], now_ny: datetime) -> EconomicCalendarService:
    service = object.__new__(EconomicCalendarService)
    service._cache_file = tmp_path / "calendar_cache.json"   # non-existent: reload is a no-op
    service._cache_file_mtime = None
    service._lock = __import__("threading").RLock()
    service._now_ny = lambda: now_ny
    service._alerted_events = {}
    import pandas as pd
    service._cache = pd.DataFrame(events, columns=CALENDAR_COLUMNS)
    return service


def _event(name: str, currency: str, time_: str, importance: str = "high", day: str = "07/11/2026") -> dict:
    return {"id": name, "date": day, "time": time_, "currency": currency,
            "importance": importance, "event": name, "actual": "", "forecast": "", "previous": ""}


def test_event_priority_us_tier1_keywords():
    assert EconomicCalendarService.event_priority(_event("Nonfarm Payrolls", "USD", "09:30")) == "us_tier1"
    assert EconomicCalendarService.event_priority(_event("FOMC Statement", "USD", "15:00")) == "us_tier1"
    assert EconomicCalendarService.event_priority(_event("Core CPI m/m", "USD", "09:30")) == "us_tier1"


def test_event_priority_us_tier2_and_medium_events():
    # Routine US "high" data still alerts, but on the simple 1h ladder.
    assert EconomicCalendarService.event_priority(_event("Crude Oil Inventories", "USD", "11:30")) == "us_tier2"
    assert EconomicCalendarService.event_priority(_event("Retail Sales m/m", "USD", "09:30")) == "us_tier2"
    # Non-high importance is never worth a toast.
    assert EconomicCalendarService.event_priority(_event("Building Permits", "USD", "09:30", importance="medium")) is None


def test_event_priority_rejects_the_canadian_false_positive():
    assert EconomicCalendarService.event_priority(_event("Employment Change", "CAD", "09:00")) is None
    assert EconomicCalendarService.event_priority(_event("Retail Sales m/m", "CAD", "09:00")) is None


def test_event_priority_global_central_banks_and_cpi():
    assert EconomicCalendarService.event_priority(_event("BOJ Policy Rate", "JPY", "20:00")) == "global_tier1"
    assert EconomicCalendarService.event_priority(_event("ECB Press Conference", "EUR", "09:45")) == "global_tier1"
    assert EconomicCalendarService.event_priority(_event("CPI y/y", "AUD", "20:30")) == "global_tier1"


def test_non_us_events_are_suppressed_inside_the_us_window(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 6, 8, 0))   # Friday 08:00 NY
    events = [
        _event("Nonfarm Payrolls", "USD", "09:30"),
        _event("CPI y/y", "AUD", "20:30"),                       # far from the US window -> kept
        _event("Employment Change", "CAD", "08:15"),             # 1h15m from payroll -> suppressed
    ]
    ranked = _service(tmp_path, events, now)._ranked_day_events("07/11/2026")
    names = [r["event"]["event"] for r in ranked]
    assert "Employment Change" not in names
    assert "Nonfarm Payrolls" in names
    assert "CPI y/y" in names


def test_payroll_fires_the_full_ladder_once_each(tmp_path):
    import threading
    ladder_seen: dict[str, list[str]] = {}

    for minutes_before, expected_type in ((24 * 60 + 10, "economic_event_d1"),
                                          (60, "economic_event_1h"),
                                          (30, "economic_event_30m")):
        now = NY_TZ.localize(datetime(2026, 11, 6, 8, 0))
        event_dt = now + __import__("datetime").timedelta(minutes=minutes_before)
        events = [_event("Nonfarm Payrolls", "USD",
                         event_dt.strftime("%H:%M"), day=event_dt.strftime("%d/%m/%Y"))]
        service = _service(tmp_path, events, now)
        service._lock = threading.RLock()
        service._alerted_events = {}
        alerts = service.check_upcoming_events(has_open_positions=True)
        types = [a["type"] for a in alerts]
        assert types == [expected_type], (minutes_before, types)
        ladder_seen[expected_type] = types

    # Every rung fired exactly once, no cross-rung duplicates.
    assert sorted(ladder_seen) == ["economic_event_1h", "economic_event_30m", "economic_event_d1"]


def test_week_briefing_returns_only_relevant_weekday_events(tmp_path):
    # Friday 2026-11-06 08:00 NY. Week = Mon 02/11 .. Fri 06/11.
    now = NY_TZ.localize(datetime(2026, 11, 6, 8, 0))
    events = [
        _event("Nonfarm Payrolls", "USD", "09:30", day="06/11/2026"),        # us_tier1 Fri
        _event("CPI y/y", "AUD", "20:30", day="03/11/2026"),                # global_tier1 Tue
        _event("Retail Sales m/m", "USD", "09:30", day="04/11/2026"),        # us_tier2 Wed
        _event("Employment Change", "CAD", "09:00", day="05/11/2026"),       # not relevant (CAD)
        _event("Building Permits", "USD", "09:30", importance="medium", day="05/11/2026"),
        _event("CPI y/y", "AUD", "20:30", day="07/11/2026"),                # Saturday: outside Mon-Fri
    ]
    items = _service(tmp_path, events, now).week_briefing()
    names = [e["event"] for e in items]
    assert "Nonfarm Payrolls" in names
    assert "CPI y/y" in names and "Retail Sales m/m" in names
    assert "Employment Change" not in names
    assert "Building Permits" not in names
    # Chronological by minutes, and every item belongs to Mon-Fri.
    assert items == sorted(items, key=lambda e: (e["minutes"], e["time"]))
    assert all(e["date"] in {"02/11/2026", "03/11/2026", "04/11/2026", "05/11/2026", "06/11/2026"} for e in items)
    payroll = next(e for e in items if e["event"] == "Nonfarm Payrolls")
    assert payroll["tier"] == "us_tier1" and payroll["minutes"] == 90


def test_week_briefing_on_weekend_shows_next_week(tmp_path):
    saturday = NY_TZ.localize(datetime(2026, 11, 7, 10, 0))   # Sat 07/11
    events = [
        _event("Nonfarm Payrolls", "USD", "09:30", day="06/11/2026"),  # previous Friday
        _event("Nonfarm Payrolls", "USD", "09:30", day="13/11/2026"),  # next Friday
    ]
    items = _service(tmp_path, events, saturday).week_briefing()
    assert [e["date"] for e in items] == ["13/11/2026"]


def test_week_briefing_empty_cache(tmp_path):
    import pandas as pd
    service = _service(tmp_path, [], NY_TZ.localize(datetime(2026, 11, 6, 8, 0)))
    service._cache = pd.DataFrame(columns=CALENDAR_COLUMNS)
    assert service.week_briefing() == []


def test_alert_state_persists_across_restart(tmp_path):
    import threading
    now = NY_TZ.localize(datetime(2026, 11, 6, 8, 0))
    events = [_event("Nonfarm Payrolls", "USD", "09:00", day="06/11/2026")]
    service = _service(tmp_path, events, now)
    service._lock = threading.RLock()
    service._alerted_events = {}
    service._cache_file = tmp_path / "calendar_cache.json"
    first = service.check_upcoming_events(has_open_positions=False)
    assert [a["type"] for a in first] == ["economic_event_1h"]
    service._save_alert_state()

    # A restarted worker reloads the dedup and never replays the rung.
    replay = _service(tmp_path, events, now)
    replay._lock = threading.RLock()
    replay._alerted_events = {}
    replay._cache_file = tmp_path / "calendar_cache.json"
    replay._load_alert_state()
    assert replay.check_upcoming_events(has_open_positions=False) == []


def test_next_dashboard_event_prefers_us_tier1(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 6, 8, 0))
    events = [
        _event("CPI y/y", "AUD", "20:30"),
        _event("Nonfarm Payrolls", "USD", "09:30", day="07/11/2026"),
    ]
    result = _service(tmp_path, events, now).next_dashboard_event()
    assert result["tier"] == "us_tier1"
    assert result["event"] == "Nonfarm Payrolls"
    assert result["minutes"] > 0


def test_day_briefing_keeps_only_market_movers_and_sorts_chronologically(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 6, 9, 0))
    events = [
        _event("Nonfarm Payrolls", "USD", "10:30", day="06/11/2026"),      # ahead -> kept (US tier-1)
        _event("BOJ Policy Rate", "JPY", "21:00", day="06/11/2026"),       # ahead -> kept (global tier-1)
        _event("Employment Change", "CAD", "08:15", day="06/11/2026"),     # irrelevant -> dropped
        _event("Crude Oil Inventories", "USD", "11:30", day="06/11/2026"), # routine US -> dropped
        _event("Core CPI m/m", "USD", "07:40", day="06/11/2026"),          # 1h20m past -> kept (just dropped)
        _event("FOMC Statement", "USD", "05:00", day="06/11/2026"),        # 4h past -> filtered out
    ]
    items = _service(tmp_path, events, now).day_briefing()
    assert [e["event"] for e in items] == ["Core CPI m/m", "Nonfarm Payrolls", "BOJ Policy Rate"]
    assert all(e["minutes"] >= -90 for e in items)
    assert items[0]["minutes"] < 0 and items[0]["actual"] is not None


def test_day_briefing_empty_without_cache(tmp_path):
    assert _service(tmp_path, [], NY_TZ.localize(datetime(2026, 11, 6, 9, 0))).day_briefing() == []
