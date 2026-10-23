"""AAII Investor Sentiment Survey — the weekly retail survey, keyless.

The reference dashboard's *AAII Sentiment* page plots the survey's three shares
(Bullish / Neutral / Bearish) per week. AAII publishes the same numbers on its
public pages, so no licence is involved:

* ``https://www.aaii.com/sentimentsurvey`` — this week's reading plus the
  long-run averages (37.5 / 31.0 / 31.5).
* ``https://www.aaii.com/sentimentsurvey/sent_results`` — the last ~21 weeks as
  a plain table (``Reported Date | Bullish | Neutral | Bearish``).

The survey is taken Wednesday to Wednesday and AAII reports the Wednesday, so
each report is attributed to the **Monday of its week** — the bucket the
reference page labels (``Jun 29, 2026 to Jul 5, 2026``), which its own chart
confirms: the week of Jun 29 carries 31.4 %, the value AAII reported on Jul 1.

Parsing fails loudly (``ProviderError``) instead of returning a blank series; a
page that shows "no survey" is better than one that shows invented sentiment.
"""
from __future__ import annotations

import logging
import re
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

from core.protocols import ProviderError
from providers.feed_cache import fetch_cached

logger = logging.getLogger(__name__)
UTC = timezone.utc

SURVEY_URL = "https://www.aaii.com/sentimentsurvey"
RESULTS_URL = "https://www.aaii.com/sentimentsurvey/sent_results"
SOURCE = "AAII Investor Sentiment Survey"
# AAII fronts its pages with a bot challenge (Imperva) that rejects a bare
# request even with a browser UA string; the Accept/Referer set below is what
# makes it answer with the real page.
_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.aaii.com/",
    "Upgrade-Insecure-Requests": "1",
}
_TIMEOUT_SECONDS = 25
# The survey changes once a week (Wednesday night): a six-hour disk copy is
# plenty and keeps AAII's public site out of every page render.
_DISK_TTL_SECONDS = 21_600.0
_DISK_STALE_GRACE_SECONDS = 7 * 86_400.0

_ROW_RE = re.compile(
    r'<td align="left" class="tableTxt">([A-Z][a-z]{2}\s+\d{1,2})</td>\s*'
    r'<td align="right" class="tableTxt">([\d.]+)%\s*</td>\s*'
    r'<td align="right" class="tableTxt">([\d.]+)%\s*</td>\s*'
    r'<td align="right" class="tableTxt">([\d.]+)%\s*</td>',
    re.S,
)
_WEEK_RE = re.compile(r"Week ending\s+([A-Z][a-z]+ \d{1,2}, \d{4})")
# The gauge prints each share as label / number / average, one block per row.
_GAUGE_RE = re.compile(
    r'class="ssv2-slabel [\w-]+">(Bullish|Neutral|Bearish)</div>\s*'
    r'<div class="ssv2-snum [\w-]+">([\d.]+)%</div>\s*'
    r'<div class="ssv2-savg">Avg ([\d.]+)%</div>',
    re.S,
)


def _fetch(url: str, marker: str, timeout: float = _TIMEOUT_SECONDS) -> str:
    """Fetch a page and refuse the bot-challenge body.

    AAII answers a blocked request with HTTP 200 and a ~6 KB "Pardon Our
    Interruption" page, so the status code is not evidence of success; the body
    is checked for a marker the real page always carries before it is cached.
    """
    request = urllib.request.Request(url, headers=_HEADERS)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
    except (urllib.error.URLError, urllib.error.HTTPError, OSError) as exc:
        raise ProviderError("aaii_unavailable", f"AAII fetch failed: {exc}") from exc
    if marker not in body:
        raise ProviderError("aaii_challenge", f"AAII served a challenge page for {url}")
    return body


def week_start(reported: date) -> date:
    """Monday of the survey week the report belongs to."""
    return reported - timedelta(days=reported.weekday())


def parse_results(html: str, today: date | None = None) -> list[dict]:
    """Weekly survey rows, newest first, as ``{reported, week_start, ...}``.

    The table prints no year; a month that is ahead of the current month is
    last year's (the series never spans more than a few months).
    """
    current = today or datetime.now(tz=UTC).date()
    rows = []
    for month_day, bullish, neutral, bearish in _ROW_RE.findall(html):
        month, day = month_day.split()
        try:
            reported = datetime.strptime(f"{month} {day} {current.year}", "%b %d %Y").date()
        except ValueError:
            continue
        if reported > current + timedelta(days=1):
            reported = reported.replace(year=current.year - 1)
        rows.append({
            "reported": reported.isoformat(),
            "week_start": week_start(reported).isoformat(),
            "bullish": float(bullish),
            "neutral": float(neutral),
            "bearish": float(bearish),
        })
    if not rows:
        raise ProviderError("aaii_schema_error", "AAII results table could not be parsed")
    rows.sort(key=lambda row: row["reported"], reverse=True)
    return rows


def parse_current(html: str) -> dict | None:
    """This week's reading and the survey's long-run averages, when present."""
    week = _WEEK_RE.search(html)
    gauge = {label.lower(): (float(value), float(average))
             for label, value, average in _GAUGE_RE.findall(html)}
    if not week or set(gauge) != {"bullish", "neutral", "bearish"}:
        return None
    try:
        reported = datetime.strptime(week.group(1).strip(), "%B %d, %Y").date()
    except ValueError:
        return None
    return {
        "week_ending": reported.isoformat(),
        "week_start": week_start(reported).isoformat(),
        "bullish": gauge["bullish"][0],
        "neutral": gauge["neutral"][0],
        "bearish": gauge["bearish"][0],
        "averages": {key: value[1] for key, value in gauge.items()},
    }


class AaiiAdapter:
    """AAII public survey pages, cached on disk; never fabricates a week."""

    name = "aaii"
    source = SOURCE

    def __init__(self, timeout: float = _TIMEOUT_SECONDS) -> None:
        self._timeout = timeout
        self._cached: dict | None = None

    def survey(self, *, force: bool = False) -> dict:
        if self._cached is not None and not force:
            return self._cached
        body, origin = fetch_cached(
            "aaii_sent_results",
            lambda: _fetch(RESULTS_URL, 'class="tableTxt"', self._timeout),
            _DISK_TTL_SECONDS,
            _DISK_STALE_GRACE_SECONDS,
        )
        rows = parse_results(body)
        current = None
        try:
            survey_body, _ = fetch_cached(
                "aaii_sentimentsurvey",
                lambda: _fetch(SURVEY_URL, "Week ending", self._timeout),
                _DISK_TTL_SECONDS,
                _DISK_STALE_GRACE_SECONDS,
            )
            current = parse_current(survey_body)
        except ProviderError as exc:  # the historical table is the page's core
            logger.warning("AAII current week unavailable: %s", exc)
        payload = {
            "status": "live",
            "source": SOURCE,
            "origin": origin,
            "retrieved_at": datetime.now(tz=UTC).isoformat(),
            "weeks": rows,
            "current": current,
            "method_note": (
                "AAII surveys individual investors every week; each report lands on the "
                "Wednesday and is plotted in the Monday-to-Sunday week it belongs to. "
                "Shares are percentages of the respondents."
            ),
        }
        self._cached = payload
        return payload


if __name__ == "__main__":  # pragma: no cover - manual probe
    payload = AaiiAdapter().survey(force=True)
    print(payload["origin"], len(payload["weeks"]), payload["weeks"][:2])
    print(payload["current"])
