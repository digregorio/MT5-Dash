"""N8: all-day events (payroll) must not be discarded by the parser."""
from __future__ import annotations

from services.economic_calendar_service import EconomicCalendarService


def test_all_day_event_gets_default_ny_time():
    """Payroll has no clock on Forex Factory; default to 08:30 NY."""
    result = EconomicCalendarService._forexfactory_datetime(
        dateline=1796338800, time_text="", site_offset=1.0,
    )
    assert result is not None
    assert result.hour == 2 and result.minute == 30  # 08:30 site = 02:30 NY


def test_clock_event_still_works():
    result = EconomicCalendarService._forexfactory_datetime(
        dateline=1796338800, time_text="8:30am", site_offset=1.0,
    )
    assert result is not None
    assert result.hour == 2 and result.minute == 30  # 08:30 site = 02:30 NY


def test_pm_clock_event():
    result = EconomicCalendarService._forexfactory_datetime(
        dateline=1796338800, time_text="2:00pm", site_offset=1.0,
    )
    assert result is not None
    assert result.hour == 8  # 14:00 site = 08:00 NY


def test_unparseable_non_empty_time_returns_none():
    result = EconomicCalendarService._forexfactory_datetime(
        dateline=1796338800, time_text="Tentative", site_offset=1.0,
    )
    assert result is None