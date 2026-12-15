"""Task 2 (plano G1-G3): relogio NY/DST via zoneinfo -- so sintetico.

Epochs fixos calculados (nao copiados de plano antigo): inverno
2024-01-02 09:30 EST=1704205800, 16:00 EST=1704229200; verao
2024-07-15 09:30 EDT=1721050200. Transicoes DST 2024 asseveradas via
``ny_datetime(...).utcoffset()``.
"""
from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfoNotFoundError

import pytest

from services.orb_research.clock import (
    ny_datetime,
    ny_minute_of_day,
    ny_session_epoch,
    ny_week_monday,
    tzdata_version,
)
from services.research.contracts import ResearchError

# 2024-01-02 09:30 EST (UTC-5) / 16:00 EST; 2024-07-15 09:30 EDT (UTC-4).
_WINTER_0930 = 1704205800
_WINTER_1600 = 1704229200
_SUMMER_0930 = 1721050200

# Transicoes DST 2024 em UTC: primavera 2024-03-10 06:59/07:00;
# outono 2024-11-03 05:59/06:00.
_SPRING_BEFORE = 1710053940  # 2024-03-10 06:59 UTC -> 01:59 EST (-5)
_SPRING_AFTER = 1710054000  # 2024-03-10 07:00 UTC -> 03:00 EDT (-4)
_FALL_BEFORE = 1730613540  # 2024-11-03 05:59 UTC -> 01:59 EDT (-4)
_FALL_AFTER = 1730613600  # 2024-11-03 06:00 UTC -> 01:00 EST (-5)


def test_winter_epoch_0930_is_est():
    moment = ny_datetime(_WINTER_0930)
    assert (moment.year, moment.month, moment.day, moment.hour, moment.minute) == (
        2024,
        1,
        2,
        9,
        30,
    )
    assert moment.utcoffset() == timedelta(hours=-5)


def test_winter_epoch_1600_is_est():
    moment = ny_datetime(_WINTER_1600)
    assert (moment.hour, moment.minute) == (16, 0)
    assert moment.utcoffset() == timedelta(hours=-5)


def test_summer_epoch_0930_is_edt():
    moment = ny_datetime(_SUMMER_0930)
    assert (moment.year, moment.month, moment.day, moment.hour, moment.minute) == (
        2024,
        7,
        15,
        9,
        30,
    )
    assert moment.utcoffset() == timedelta(hours=-4)


def test_dst_spring_forward_offsets_2024():
    assert ny_datetime(_SPRING_BEFORE).utcoffset() == timedelta(hours=-5)
    assert ny_datetime(_SPRING_AFTER).utcoffset() == timedelta(hours=-4)
    before = ny_datetime(_SPRING_BEFORE)
    after = ny_datetime(_SPRING_AFTER)
    assert (before.hour, before.minute) == (1, 59)
    assert (after.hour, after.minute) == (3, 0)


def test_dst_fall_back_offsets_2024():
    assert ny_datetime(_FALL_BEFORE).utcoffset() == timedelta(hours=-4)
    assert ny_datetime(_FALL_AFTER).utcoffset() == timedelta(hours=-5)
    before = ny_datetime(_FALL_BEFORE)
    after = ny_datetime(_FALL_AFTER)
    assert (before.hour, before.minute) == (1, 59)
    assert (after.hour, after.minute) == (1, 0)


def test_ny_minute_of_day():
    assert ny_minute_of_day(_WINTER_0930) == 9 * 60 + 30
    assert ny_minute_of_day(_WINTER_1600) == 16 * 60
    assert ny_minute_of_day(_SUMMER_0930) == 9 * 60 + 30


def test_ny_session_epoch_winter_and_summer():
    assert ny_session_epoch(date(2024, 1, 2), "09:30") == _WINTER_0930
    assert ny_session_epoch(date(2024, 1, 2), "16:00") == _WINTER_1600
    assert ny_session_epoch(date(2024, 7, 15), "09:30") == _SUMMER_0930


def test_ny_session_epoch_rejects_malformed_time():
    with pytest.raises(ResearchError):
        ny_session_epoch(date(2024, 1, 2), "25:00")
    with pytest.raises(ResearchError):
        ny_session_epoch(date(2024, 1, 2), "9:30")


def test_ny_week_monday():
    # 2024-01-01 e segunda; 2024-01-02 terca; 2024-01-07 domingo.
    assert ny_week_monday(date(2024, 1, 1)) == date(2024, 1, 1)
    assert ny_week_monday(date(2024, 1, 2)) == date(2024, 1, 1)
    assert ny_week_monday(date(2024, 1, 7)) == date(2024, 1, 1)
    # 2024-07-15 e segunda; 2024-03-10 (domingo DST) -> segunda 2024-03-04.
    assert ny_week_monday(date(2024, 7, 15)) == date(2024, 7, 15)
    assert ny_week_monday(date(2024, 3, 10)) == date(2024, 3, 4)
    assert type(ny_week_monday(date(2024, 1, 2))) is date


def test_tzdata_version_returns_nonempty_str():
    version = tzdata_version()
    assert isinstance(version, str)
    assert version.strip()


def test_tzdata_missing_raises(monkeypatch):
    def _missing_zone(key: str):
        raise ZoneInfoNotFoundError(key)

    monkeypatch.setattr("services.orb_research.clock.ZoneInfo", _missing_zone)
    with pytest.raises(ResearchError) as excinfo:
        ny_datetime(_WINTER_0930)
    assert excinfo.value.code == "tzdata_missing"
    # Nunca fallback pytz: a outra porta publica segue o mesmo erro explicito.
    with pytest.raises(ResearchError) as excinfo_version:
        tzdata_version()
    assert excinfo_version.value.code == "tzdata_missing"
