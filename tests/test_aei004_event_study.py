from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from tools.aei004_event_study import DayState, _asset_for_path, finalize_day, utc_to_ny


def _bar(local_date: str, hour: int, minute: int, high: float, low: float):
    # The fixture timestamps are deliberately expressed in UTC, as the export is.
    local = datetime.fromisoformat(f"{local_date} {hour:02d}:00:00") + timedelta(minutes=minute)
    # 2022-01-03 is UTC-5 in New York.
    return local.replace(tzinfo=timezone(timedelta(hours=-5))).astimezone(timezone.utc), high, low


def _complete_range(state: DayState) -> None:
    for minute in range(60):
        state.add(*_bar("2022-01-03", 8, 12 + minute, 100.0, 90.0))


def test_first_up_break_then_opposite_extreme_is_reached():
    state = DayState(asset="TEST", source_file="fixture.csv", session_date="2022-01-03")
    _complete_range(state)
    state.add(*_bar("2022-01-03", 9, 30, 101.0, 100.0))
    state.add(*_bar("2022-01-03", 9, 31, 100.5, 89.9))

    result = finalize_day(state)

    assert result["range_complete"] is True
    assert result["trigger"] == "up"
    assert result["opposite_reached"] is True
    assert result["opposite_time_ny"] == "2022-01-03 09:31:00"


def test_same_bar_breaking_both_extremes_is_ambiguous():
    state = DayState(asset="TEST", source_file="fixture.csv", session_date="2022-01-03")
    _complete_range(state)
    state.add(*_bar("2022-01-03", 9, 30, 101.0, 89.0))

    result = finalize_day(state)

    assert result["trigger"] == "ambiguous"
    assert result["opposite_reached"] is False


def test_utc_conversion_tracks_new_york_dst_without_changing_input_clock():
    winter = datetime(2022, 1, 3, 14, 30, tzinfo=timezone.utc)
    summer = datetime(2022, 7, 1, 13, 30, tzinfo=timezone.utc)

    assert utc_to_ny(winter).strftime("%Y-%m-%d %H:%M:%S") == "2022-01-03 09:30:00"
    assert utc_to_ny(summer).strftime("%Y-%m-%d %H:%M:%S") == "2022-07-01 09:30:00"


def test_btcusd_export_is_kept_as_its_own_asset():
    assert _asset_for_path(Path("BTCUSD_M1_2021-12-12_2026-12-12_MT5.csv")) == "BTCUSD"
