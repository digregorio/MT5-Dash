"""Economic calendar / consensus adapter — free ForexFactory community feed.

Source: ``https://nfs.faireconomy.media/ff_calendar_thisweek.json`` — the
semi-official feed ForexFactory publishes for MT4/MT5 EAs and indicators. Free,
no key, but rate limited: fetch at most hourly and serve from cache.

What this provider exists for
-----------------------------
The Scorecard's Forecast and Surprise columns are *release* readings: a
release has a consensus (forecast) and, once published, an actual. Surprise is
``actual - forecast`` **of the same release**. No FRED series carries consensus,
so before this adapter the two columns could only be empty. This feed is the
free source of consensus the reference dashboard's own columns imply.

Honesty rules enforced here
---------------------------
- ``forecast`` is the feed's consensus for one specific event (title + date).
- A value is only exposed as ``actual`` when the feed itself published it, so
  ``surprise`` is never computed across two different releases.
- The feed is a one-week window. Events outside it are simply not matched, and
  the caller must report "no consensus in window" rather than substituting the
  previous release.
"""
from __future__ import annotations

import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from core.protocols import ProviderError
from providers.feed_cache import fetch_cached

logger = logging.getLogger(__name__)
UTC = timezone.utc

FEED_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
_USER_AGENT = "Mozilla/5.0 (compatible; edgefinder-research/0.1; personal use)"
_TIMEOUT_SECONDS = 15
_CACHE_TTL = timedelta(hours=1)
# The feed answers 429 when polled hard; keep polling hourly and tolerate a day
# old copy (clearly labelled) rather than showing no consensus at all.
_DISK_TTL_SECONDS = 3600.0
_DISK_STALE_GRACE_SECONDS = 86_400.0

# Scorecard row label -> calendar event titles, most specific first. Matching is
# exact-title (case-insensitive) in this order, so "Retail Sales m/m" can never
# be satisfied by "Core Retail Sales m/m".
EVENT_TITLES: dict[str, tuple[str, ...]] = {
    "GDP Growth QoQ": ("GDP Growth Rate q/q", "Prelim GDP q/q", "Final GDP q/q", "GDP q/q"),
    "Manufacturing PMIS": ("ISM Manufacturing PMI", "Manufacturing PMI"),
    "Services PMIS": ("ISM Services PMI", "Services PMI"),
    "Retail Sales MoM": ("Retail Sales m/m",),
    "Consumer Confidence": ("CB Consumer Confidence", "Consumer Confidence"),
    "Non-Farm Payroll": ("Non-Farm Employment Change", "Nonfarm Payrolls"),
    "Unemployment Rate %": ("Unemployment Rate",),
    "Weekly Jobless Claims": ("Unemployment Claims", "Jobless Claims"),
    "ADP Employment Change": ("ADP Non-Farm Employment Change", "ADP Employment Change"),
    "JOLTS Job Openings": ("JOLTS Job Openings",),
    "CPI YoY": ("CPI y/y",),
    "PPI YoY": ("PPI y/y",),
    "PCE YoY": ("Core PCE Price Index y/y", "PCE Price Index y/y"),
    "Interest Rates (Fed Funds)": ("Federal Funds Rate",),
    # "2 Yr Yield (21 day SMA)" is market-observed, not a release: no consensus.
}

# Currencies whose events can carry the US macro rows of the reference layout.
DEFAULT_CURRENCY = "USD"


@dataclass
class CalendarEvent:
    title: str
    country: str
    impact: str
    when: datetime
    forecast_raw: str
    previous_raw: str
    actual_raw: str = ""

    @property
    def forecast(self) -> float | None:
        return parse_value(self.forecast_raw)

    @property
    def previous(self) -> float | None:
        return parse_value(self.previous_raw)

    @property
    def actual(self) -> float | None:
        return parse_value(self.actual_raw)

    @property
    def unit(self) -> str:
        """Unit implied by the feed's own formatting ('0.8%' / '209K' / '12.0')."""
        for raw in (self.forecast_raw, self.actual_raw, self.previous_raw):
            text = (raw or "").strip()
            if text.endswith("%"):
                return "%"
            if text and text[-1].upper() == "K":
                return "k"
            if text and text[-1].upper() == "M":
                return "M"
        return ""

    @property
    def released(self) -> bool:
        return bool(str(self.actual_raw).strip())

    def as_dict(self) -> dict:
        return {
            "title": self.title,
            "country": self.country,
            "impact": self.impact,
            "event_date": self.when.isoformat(),
            "forecast": self.forecast,
            "previous": self.previous,
            "actual": self.actual,
            "unit": self.unit,
            "released": self.released,
        }


def parse_value(raw: str | None) -> float | None:
    """Parse the feed's human formatting into a number.

    Handles '0.8%', '-0.1%', '209K', '1.2M', '-16', ''. Returns None when the
    cell is empty or is a sentence rather than a number (e.g. '0.5%' vs
    boilerplate text some event rows carry).
    """
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    match = re.match(r"^([+-]?\d+(?:\.\d+)?)\s*([KMkm%]?)$", text)
    if not match:
        return None
    value = float(match.group(1))
    suffix = match.group(2).upper()
    if suffix == "K":
        value *= 1_000
    elif suffix == "M":
        value *= 1_000_000
    return value


def _parse_when(raw: str) -> datetime | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        stamp = datetime.fromisoformat(text)
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)


class CalendarAdapter:
    """Fetch and cache the community calendar feed."""

    name = "forexfactory_community_feed"

    def __init__(self, url: str = FEED_URL, timeout: float = _TIMEOUT_SECONDS) -> None:
        self._url = url
        self._timeout = timeout
        self._cached: tuple[datetime, list[CalendarEvent]] | None = None
        self._origin = "unknown"

    def events(self, *, force: bool = False) -> list[CalendarEvent]:
        now = datetime.now(tz=UTC)
        if not force and self._cached is not None:
            stamp, cached = self._cached
            if now - stamp < _CACHE_TTL:
                return cached
        def _download() -> str:
            request = urllib.request.Request(self._url, headers={"User-Agent": _USER_AGENT})
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return response.read().decode("utf-8", "replace")

        try:
            body, origin = fetch_cached(
                "calendar_thisweek", _download, _DISK_TTL_SECONDS, _DISK_STALE_GRACE_SECONDS
            )
            payload = json.loads(body)
        except urllib.error.HTTPError as exc:
            # 429 is the documented rate limit: do not retry in a loop, back off
            # until the next hourly window and keep serving the last copy.
            if exc.code == 429:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                raise ProviderError(
                    "rate_limited",
                    f"calendar feed rate limited (Retry-After={retry_after or 'unset'}); "
                    "serving the last cached window",
                ) from exc
            raise ProviderError("calendar_unavailable", f"calendar feed failed: {exc}") from exc
        except (urllib.error.URLError, ValueError, OSError) as exc:
            raise ProviderError("calendar_unavailable", f"calendar feed failed: {exc}") from exc
        self._origin = origin
        events: list[CalendarEvent] = []
        for item in payload if isinstance(payload, list) else []:
            when = _parse_when(item.get("date", ""))
            if when is None:
                continue
            events.append(
                CalendarEvent(
                    title=str(item.get("title", "")).strip(),
                    country=str(item.get("country", "")).strip().upper(),
                    impact=str(item.get("impact", "")).strip(),
                    when=when,
                    forecast_raw=str(item.get("forecast", "") or ""),
                    previous_raw=str(item.get("previous", "") or ""),
                    actual_raw=str(item.get("actual", "") or ""),
                )
            )
        self._cached = (now, events)
        return events

    def window(self) -> dict:
        """Describe the feed's own coverage so callers can label it."""
        try:
            events = self.events()
        except ProviderError as exc:
            return {"status": "unavailable", "reason": exc.code}
        if not events:
            return {"status": "empty"}
        return {
            "status": "live",
            "source": "ForexFactory community calendar feed (this week)",
            "origin": self._origin,
            "starts": min(e.when for e in events).isoformat(),
            "ends": max(e.when for e in events).isoformat(),
            "events": len(events),
        }


def match_event(
    events: list[CalendarEvent],
    label: str,
    currency: str = DEFAULT_CURRENCY,
    tolerance: timedelta = timedelta(days=45),
    now: datetime | None = None,
) -> CalendarEvent | None:
    """Best calendar event for a Scorecard row label.

    Exact title match in the alias order, restricted to ``currency`` and to
    events inside ``tolerance`` of now. Prefers the most recent past event (its
    actual is known), then the nearest upcoming one.
    """
    titles = EVENT_TITLES.get(label)
    if not titles:
        return None
    moment = now or datetime.now(tz=UTC)
    by_title: dict[str, list[CalendarEvent]] = {}
    for event in events:
        if currency and event.country != currency:
            continue
        if abs(event.when - moment) > tolerance:
            continue
        by_title.setdefault(event.title.lower(), []).append(event)
    for title in titles:
        candidates = by_title.get(title.lower())
        if not candidates:
            continue
        past = sorted((e for e in candidates if e.when <= moment), key=lambda e: e.when, reverse=True)
        future = sorted((e for e in candidates if e.when > moment), key=lambda e: e.when)
        # A released event answers actual+forecast for one release; prefer it.
        for group in (past, future):
            for event in group:
                if event.released:
                    return event
        if past:
            return past[0]
        if future:
            return future[0]
    return None


def consensus_for(
    label: str,
    events: list[CalendarEvent],
    currency: str = DEFAULT_CURRENCY,
    now: datetime | None = None,
) -> dict | None:
    """Consensus block for one Scorecard row, or None when the feed has no event."""
    event = match_event(events, label, currency=currency, now=now)
    if event is None:
        return None
    block = event.as_dict()
    block["source"] = "ForexFactory community calendar feed"
    block["surprise"] = (
        round(event.actual - event.forecast, 4)
        if event.released and event.actual is not None and event.forecast is not None
        else None
    )
    block["surprise_reason"] = (
        None
        if block["surprise"] is not None
        else ("release pending" if not event.released else "forecast missing in feed")
    )
    return block


if __name__ == "__main__":  # pragma: no cover - manual probe
    adapter = CalendarAdapter()
    print(json.dumps(adapter.window(), indent=2))
    for ev in adapter.events()[:5]:
        print(ev.as_dict())
