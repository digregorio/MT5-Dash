"""Relogio UTC<->America/New_York do laboratorio ORB (plano G1-G3, Task 2).

Somente ``zoneinfo`` (mais o pacote ``tzdata`` declarado em
``requirements.txt``): sem database de fusos, o erro e explicito
``ResearchError('tzdata_missing')`` -- **nunca** fallback silencioso para
``pytz`` (plano, Global Constraints / Review Focus item 1).
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from importlib.metadata import PackageNotFoundError, version
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from services.research.contracts import ResearchError

__all__ = [
    "tzdata_version",
    "ny_datetime",
    "ny_minute_of_day",
    "ny_session_epoch",
    "ny_week_monday",
]

NY_ZONE_NAME = "America/New_York"
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _ny_zone() -> ZoneInfo:
    try:
        return ZoneInfo(NY_ZONE_NAME)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ResearchError(
            "tzdata_missing",
            "zoneinfo database for America/New_York unavailable; "
            "install the tzdata package (no pytz fallback)",
        ) from exc


def tzdata_version() -> str:
    """Versao do pacote ``tzdata``; exige o fuso NY carregavel via zoneinfo."""
    _ny_zone()
    try:
        return version("tzdata")
    except PackageNotFoundError as exc:
        raise ResearchError(
            "tzdata_missing",
            "tzdata package metadata unavailable; install the tzdata package",
        ) from exc


def _validate_epoch(epoch_utc: object) -> int:
    if type(epoch_utc) is not int:
        raise ResearchError(
            "invalid_epoch_utc", f"epoch_utc must be int, got {type(epoch_utc).__name__}"
        )
    return epoch_utc


def ny_datetime(epoch_utc: int) -> datetime:
    """Instante UTC ``epoch_utc`` convertido para America/New_York."""
    return datetime.fromtimestamp(_validate_epoch(epoch_utc), tz=_ny_zone())


def ny_minute_of_day(epoch_utc: int) -> int:
    """Minuto do dia em NY (``hour*60+minute``; segundos nao entram)."""
    moment = ny_datetime(epoch_utc)
    return moment.hour * 60 + moment.minute


def ny_session_epoch(day: date, time_hhmm: str) -> int:
    """Epoch UTC da hora NY ``"HH:MM"`` de ``day`` (sem arredondamento).

    Horarios ambiguos/inexistentes nas transicoes DST usam o ``fold``
    padrao do ``zoneinfo``; as sessoes do ORB (08:12-15:59) nao caem nas
    janelas de transicao (01:00-03:00).
    """
    if isinstance(day, datetime) or not isinstance(day, date):
        raise ResearchError(
            "invalid_session_time", f"day must be a datetime.date, got {day!r}"
        )
    if not isinstance(time_hhmm, str) or not _TIME_RE.match(time_hhmm):
        raise ResearchError(
            "invalid_session_time", f'time must be "HH:MM", got {time_hhmm!r}'
        )
    hour_s, minute_s = time_hhmm.split(":")
    moment = datetime(
        day.year, day.month, day.day, int(hour_s), int(minute_s), tzinfo=_ny_zone()
    )
    return int(moment.timestamp())


def ny_week_monday(day: date) -> date:
    """Segunda-feira da semana-calendario NY de ``day`` (data plana)."""
    if isinstance(day, datetime) or not isinstance(day, date):
        raise ResearchError(
            "invalid_session_time", f"day must be a datetime.date, got {day!r}"
        )
    monday = day - timedelta(days=day.weekday())
    return date(monday.year, monday.month, monday.day)
