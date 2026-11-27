"""US market holidays (NYSE/NASDAQ full closures) and their calendar alerts.

The operator asked to be notified *in advance* about US market-closed days
(e.g. Thanksgiving): holidays live in the week briefing and fire a D-7 / D-1 /
day-of alert ladder — independent of the economic feed, since the holiday is
always known.
"""
from __future__ import annotations

import threading
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from core.time_service import NY_TZ
from services.economic_calendar_service import CALENDAR_COLUMNS, EconomicCalendarService
from services.us_holidays import is_us_holiday, next_us_holiday, us_market_holidays


# ------------------------------------------------------------------ rules
def test_thanksgiving_and_christmas_2026():
    dates = dict(us_market_holidays(2026))
    assert dates[date(2026, 11, 26)] == "Dia de Ação de Graças"
    assert dates[date(2026, 12, 25)] == "Dia de Natal"


def test_floating_and_weekday_rules_2026():
    dates = dict(us_market_holidays(2026))
    assert dates[date(2026, 1, 19)] == "Dia de Martin Luther King Jr."   # 3rd Mon Jan
    assert dates[date(2026, 2, 16)] == "Dia dos Presidentes"             # 3rd Mon Feb
    assert dates[date(2026, 4, 3)] == "Sexta-feira Santa"               # Good Friday
    assert dates[date(2026, 5, 25)] == "Dia da Memória (Memorial Day)"  # last Mon May
    assert dates[date(2026, 9, 7)] == "Dia do Trabalho (Labor Day)"     # 1st Mon Sep
    assert len(dates) == 10


def test_observed_shift_saturday_july_4th():
    # 2026-07-04 is a Saturday -> observed Friday 2026-07-03 (NYSE rule).
    dates = dict(us_market_holidays(2026))
    assert dates[date(2026, 7, 3)] == "Dia da Independência"
    assert date(2026, 7, 4) not in dates
    # 2025-07-04 is a Friday -> no shift.
    assert is_us_holiday(date(2025, 7, 4)) == "Dia da Independência"


def test_is_us_holiday_and_next():
    assert is_us_holiday(date(2026, 11, 26)) == "Dia de Ação de Graças"
    assert is_us_holiday(date(2026, 11, 25)) is None
    h, name = next_us_holiday(date(2026, 11, 20))
    assert (h, name) == (date(2026, 11, 26), "Dia de Ação de Graças")
    # On the day itself the next holiday is today.
    h, _ = next_us_holiday(date(2026, 11, 26))
    assert h == date(2026, 11, 26)


# --------------------------------------------------------- calendar wiring
def _service(tmp_path: Path, events: list[dict], now_ny: datetime) -> EconomicCalendarService:
    service = object.__new__(EconomicCalendarService)
    service._cache_file = tmp_path / "calendar_cache.json"
    service._cache_file_mtime = None
    service._lock = threading.RLock()
    service._now_ny = lambda: now_ny
    service._alerted_events = {}
    service._cache = pd.DataFrame(events, columns=CALENDAR_COLUMNS)
    return service


def test_week_briefing_lists_the_holiday_even_without_feed_events(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 23, 10, 0))  # Monday 23/11
    items = _service(tmp_path, [], now).week_briefing()
    holidays = [i for i in items if i["tier"] == "us_holiday"]
    assert len(holidays) == 1
    assert holidays[0]["date"] == "26/11/2026"
    assert holidays[0]["minutes"] > 0  # still ahead -> advance notice


def test_week_briefing_without_holiday_is_empty(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 16, 10, 0))  # plain week
    assert _service(tmp_path, [], now).week_briefing() == []


def test_day_briefing_shows_the_closed_day_all_day(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 26, 15, 0))  # Thanksgiving afternoon
    items = _service(tmp_path, [], now).day_briefing()
    assert len(items) == 1
    assert items[0]["tier"] == "us_holiday"
    assert items[0]["minutes"] < 0  # the day began at midnight, still shown


def test_holiday_alert_ladder_d7_d1_today_once_each(tmp_path):
    cases = [
        (datetime(2026, 11, 19, 10, 0), "us_holiday_d7"),   # exactly D-7
        (datetime(2026, 11, 25, 10, 0), "us_holiday_d1"),   # D-1
        (datetime(2026, 11, 26, 9, 0), "us_holiday_today"), # day-of
    ]
    for when, expected in cases:
        service = _service(tmp_path, [], NY_TZ.localize(when))
        alerts = service.check_upcoming_events(has_open_positions=False)
        assert len(alerts) == 1, (when, alerts)
        assert alerts[0]["type"] == expected
        assert alerts[0]["tier"] == "us_holiday"
        assert "Ação de Graças" in alerts[0]["message"]
        # Deduped: a replay in the same window never re-fires.
        assert service.check_upcoming_events(has_open_positions=False) == []


def test_no_holiday_alert_outside_the_ladder(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 16, 10, 0))  # 10 days before
    assert _service(tmp_path, [], now).check_upcoming_events(has_open_positions=False) == []


def test_next_dashboard_event_surfaces_the_holiday(tmp_path):
    now = NY_TZ.localize(datetime(2026, 11, 25, 10, 0))  # D-1 morning
    nxt = _service(tmp_path, [], now).next_dashboard_event()
    assert nxt is not None and nxt["tier"] == "us_holiday"
    assert 0 <= nxt["minutes"] <= 26 * 60
