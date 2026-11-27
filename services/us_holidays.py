"""US federal holidays observed by the markets (NYSE/NASDAQ full closures).

Pure rule-based calendar (no network, no third-party package): the fixed and
floating federal holidays on which US equity/index markets close the whole
session. Only *full* closures are listed — NYSE early closes (13:00 ET, e.g.
the day after Thanksgiving or Christmas Eve) are intraday events, not
market-closed days, and are purposely out of scope here.

Observed shifts follow the federal rule used by the NYSE: a fixed-date
holiday falling on Saturday is observed the Friday before; on Sunday, the
Monday after. Floating (nth-weekday) holidays never shift. Good Friday
(NYSE-closed, not a federal holiday) is included.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import List, Optional, Tuple

_MON, _THU, _FRI = 0, 3, 4


def _easter(year: int) -> date:
    """Gregorian computus (Anonymous, Eastern Christian)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    first_next_month = date(year + (month == 12), month % 12 + 1, 1)
    return first_next_month - timedelta(days=(first_next_month.weekday() - weekday) % 7 or 7)


def _observed_fixed(year: int, month: int, day: int) -> date:
    """Federal observed rule for fixed-date holidays (Sat->Fri, Sun->Mon)."""
    d = date(year, month, day)
    if d.weekday() == 5:      # Saturday -> Friday
        return d - timedelta(days=1)
    if d.weekday() == 6:      # Sunday -> Monday
        return d + timedelta(days=1)
    return d


def us_market_holidays(year: int) -> List[Tuple[date, str]]:
    """Every US market-full-closure holiday of ``year``, sorted, in pt-BR."""
    holidays = [
        (_observed_fixed(year, 1, 1), "Ano Novo"),
        (_nth_weekday(year, 1, _MON, 3), "Dia de Martin Luther King Jr."),
        (_nth_weekday(year, 2, _MON, 3), "Dia dos Presidentes"),
        (_easter(year) - timedelta(days=2), "Sexta-feira Santa"),
        (_last_weekday(year, 5, _MON), "Dia da Memória (Memorial Day)"),
        (_observed_fixed(year, 6, 19), "Dia de Juneteenth"),
        (_observed_fixed(year, 7, 4), "Dia da Independência"),
        (_nth_weekday(year, 9, _MON, 1), "Dia do Trabalho (Labor Day)"),
        (_nth_weekday(year, 11, _THU, 4), "Dia de Ação de Graças"),
        (_observed_fixed(year, 12, 25), "Dia de Natal"),
    ]
    return sorted(holidays)


def is_us_holiday(day: date) -> Optional[str]:
    """Holiday name (pt-BR) when ``day`` is a US market closure, else None."""
    for h, name in us_market_holidays(day.year):
        if h == day:
            return name
    return None


def next_us_holiday(after: date) -> Optional[Tuple[date, str]]:
    """The first US market holiday **on or after** ``after`` (None if none in
    the searched window, which never happens for the current rule set)."""
    for year in range(after.year, after.year + 2):
        for h, name in us_market_holidays(year):
            if h >= after:
                return h, name
    return None


def us_holidays_between(start: date, end: date) -> List[Tuple[date, str]]:
    """All US market holidays with ``start <= day <= end``."""
    out = []
    for year in range(start.year, end.year + 1):
        out.extend((h, name) for h, name in us_market_holidays(year) if start <= h <= end)
    return sorted(out)
