"""Synthetic NY session bars for ORB tests (assinatura congelada na Task 1).

``make_session_bars`` gera minutos completos 08:12-15:59 (horario de Nova
York) como barras flat no ponto medio do range vigente -- PRE antes das
09:30, OR15 a partir das 09:30 -- exceto os minutos presentes em
``overrides`` (chave: minuto do dia em NY; valor: ``(open, high, low,
close)``). Os epochs UTC sao construidos apenas com ``zoneinfo``
(America/New_York); se ``zoneinfo``/``tzdata`` estiver indisponivel, um erro
explicito e levantado -- nunca fallback para ``pytz`` (plano G1-G3, Review
Focus item 1).
"""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from services.orb_research.contracts import OrbBar
from services.research.contracts import ResearchError

_NY = "America/New_York"
_START_MINUTE = 8 * 60 + 12  # 08:12
_END_MINUTE = 15 * 60 + 59  # 15:59, inclusivo
_OR15_START_MINUTE = 9 * 60 + 30  # 09:30


def _ny_zone() -> ZoneInfo:
    try:
        return ZoneInfo(_NY)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ResearchError(
            "tzdata_missing",
            "zoneinfo database for America/New_York unavailable; "
            "install the tzdata package (no pytz fallback)",
        ) from exc


def make_session_bars(
    ny_date: date,
    overrides: dict[int, tuple[float, float, float, float]] | None = None,
    *,
    pre: tuple[float, float] = (100.0, 110.0),
    or15: tuple[float, float] = (105.0, 115.0),
) -> list[OrbBar]:
    """Minutos NY 08:12-15:59 de ``ny_date`` como barras sinteticas planas."""
    overrides = overrides or {}
    tz = _ny_zone()
    pre_mid = (pre[0] + pre[1]) / 2.0
    or15_mid = (or15[0] + or15[1]) / 2.0
    bars: list[OrbBar] = []
    for minute_of_day in range(_START_MINUTE, _END_MINUTE + 1):
        hour, minute = divmod(minute_of_day, 60)
        moment = datetime(
            ny_date.year, ny_date.month, ny_date.day, hour, minute, tzinfo=tz
        )
        epoch_utc = int(moment.timestamp())
        if minute_of_day in overrides:
            open_, high, low, close = overrides[minute_of_day]
        else:
            mid = pre_mid if minute_of_day < _OR15_START_MINUTE else or15_mid
            open_ = high = low = close = mid
        bars.append(
            OrbBar(
                epoch_utc=epoch_utc,
                open=open_,
                high=high,
                low=low,
                close=close,
                tick_volume=0,
                real_volume=0,
                spread_points=None,
            )
        )
    return bars
