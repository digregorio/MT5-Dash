"""Native MetaTrader 5 economic calendar service.

The calendar is deliberately non-critical: a missing calendar feed must never
stop trade safety, goal/SL/TP monitoring, or signal processing.  The MT5 Python
package/terminal does not expose calendar functions in every build, so this
adapter detects availability and keeps the last known cache when unavailable.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import pandas as pd

from config import CALENDAR_REFRESH_HOURS
from core.time_service import NY_TZ, TimeService
from services.us_holidays import is_us_holiday, next_us_holiday

logger = logging.getLogger(__name__)

DEFAULT_COUNTRIES = [
    "AU", "CA", "CN", "FR", "DE", "JP", "CH", "GB", "US"
]
# investpy (legacy provider) uses full country names
_INVESTPY_COUNTRIES = {
    "AU": "australia", "CA": "canada", "CN": "china", "FR": "france",
    "DE": "germany", "JP": "japan", "CH": "switzerland",
    "GB": "united kingdom", "US": "united states",
}
CACHE_DIR = Path(__file__).parent.parent / "data"
CACHE_FILE = CACHE_DIR / "economic_calendar_cache.json"
CALENDAR_COLUMNS = [
    "id", "date", "time", "currency", "importance", "event",
    "actual", "forecast", "previous",
]


def _seven_days_ago_iso() -> str:
    """ISO timestamp 7 days in the past (alert-state pruning cutoff)."""
    from datetime import timedelta as _td
    return (datetime.now() - _td(days=7)).isoformat(timespec="seconds")


class EconomicCalendarService:
    """Fetch and cache economic events exposed by the connected MT5 terminal."""

    def __init__(
        self,
        countries: Optional[List[str]] = None,
        now_provider: Optional[Callable[[], datetime]] = None,
        mt5_service: Any = None,
        cache_file: Optional[Path] = None,
    ):
        self.countries = countries or DEFAULT_COUNTRIES
        self._cache_file = Path(cache_file) if cache_file is not None else CACHE_FILE
        self._cache: Optional[pd.DataFrame] = None
        self._cache_time: Optional[datetime] = None
        self._lock = threading.RLock()
        # Dedup of already-fired alerts (key -> ISO timestamp).  Persisted to
        # disk so a worker restart cannot replay the payroll ladder as new.
        self._alerted_events: Dict[str, str] = {}
        self._now_provider = now_provider or TimeService.get_ny_time_from_mt5
        self._mt5_service = mt5_service
        # How old the cache may be before a refresh is attempted. The calendar
        # only needs a weekly fetch (CALENDAR_REFRESH_HOURS, default 168h).
        self._max_cache_age = CALENDAR_REFRESH_HOURS * 3600.0
        # Last provider that produced data (MetaTrader5 or investpy)
        self._provider: str = "MetaTrader5"
        self._last_refresh_attempt: float = 0.0
        self._cache_file_mtime: Optional[float] = None
        self._refresh_in_progress: bool = False
        self._last_error: Optional[str] = None
        # D1-final: exponential backoff across consecutive failures so a dead
        # feed degrades to 1h -> 6h -> 24h instead of retrying every 60s.
        self._consecutive_failures: int = 0
        self._next_retry_at: float = 0.0
        self._last_success_at: Optional[float] = None
        # Dedicated lock for network fetches so reads (get_events) never block
        # on slow calendar feeds. Only the final cache swap holds _lock.
        self._refresh_lock = threading.Lock()

        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        self._load_cache()
        self._load_alert_state()

    def _now_ny(self) -> datetime:
        now = self._now_provider()
        if now.tzinfo is None:
            return NY_TZ.localize(now)
        return now.astimezone(NY_TZ)

    @staticmethod
    def _importance(value: Any) -> str:
        if isinstance(value, str):
            normalized = value.strip().lower()
            return {"3": "high", "2": "medium", "1": "low"}.get(
                normalized, normalized or "unknown"
            )
        # MT5 calendar importance enums are commonly 0..3; retain a safe
        # mapping while accepting named values from mocks/future package builds.
        return {3: "high", 2: "medium", 1: "low"}.get(value, "unknown")

    @staticmethod
    def _as_record(item: Any) -> Dict[str, Any]:
        if hasattr(item, "_asdict"):
            return dict(item._asdict())
        if isinstance(item, dict):
            return dict(item)
        try:
            return dict(vars(item))
        except TypeError:
            return {}

    @staticmethod
    def _event_datetime(record: Dict[str, Any]) -> Optional[datetime]:
        raw_time = record.get("time") or record.get("timestamp")
        if isinstance(raw_time, (int, float)):
            # MT5 timestamps are Unix seconds. Convert from UTC and then to NY.
            return datetime.fromtimestamp(raw_time, tz=TimeService.get_current_utc().tzinfo).astimezone(NY_TZ)

        raw_date = record.get("date") or record.get("event_date")
        raw_clock = record.get("clock") or record.get("event_time") or record.get("time")
        if raw_date is None:
            return None
        if isinstance(raw_date, datetime):
            dt = raw_date
        else:
            text = f"{raw_date} {raw_clock}" if raw_clock and raw_clock != raw_date else str(raw_date)
            dt = pd.to_datetime(text, dayfirst=True, errors="coerce")
            if pd.isna(dt):
                return None
            dt = dt.to_pydatetime()
        if dt.tzinfo is None:
            return NY_TZ.localize(dt)
        return dt.astimezone(NY_TZ)

    @classmethod
    def _normalize_events(cls, raw_events: Any, now_ny: datetime) -> pd.DataFrame:
        rows: List[Dict[str, Any]] = []
        if raw_events is None:
            return pd.DataFrame(columns=CALENDAR_COLUMNS)

        for item in raw_events:
            record = cls._as_record(item)
            event_dt = cls._event_datetime(record)
            if event_dt is None:
                continue
            if not now_ny.date() <= event_dt.date() <= (now_ny + timedelta(days=14)).date():
                continue
            rows.append({
                "id": record.get("id", record.get("event_id", "")),
                "date": event_dt.strftime("%d/%m/%Y"),
                "time": event_dt.strftime("%H:%M"),
                "currency": str(record.get("currency", "") or "").upper(),
                "importance": cls._importance(record.get("importance", record.get("priority"))),
                "event": record.get("name", record.get("event", "Unknown event")),
                "actual": record.get("actual", record.get("actual_value", "")),
                "forecast": record.get("forecast", record.get("forecast_value", "")),
                "previous": record.get("previous", record.get("prev", "")),
            })

        result = pd.DataFrame(rows, columns=CALENDAR_COLUMNS)
        if not result.empty:
            result = result.drop_duplicates(subset=["id", "date", "time", "event"])
            result = result.sort_values(["date", "time"], kind="stable").reset_index(drop=True)
        return result

    def get_events(self, date_filter: str = "today") -> pd.DataFrame:
        """Return a copy of cached events filtered by NY date."""
        self.reload_cache_if_newer()
        with self._lock:
            if self._cache is None or self._cache.empty:
                return pd.DataFrame(columns=CALENDAR_COLUMNS)
            result = self._cache.copy()
            now = self._now_ny()
            if date_filter == "today":
                result = result[result["date"] == now.strftime("%d/%m/%Y")]
            elif date_filter == "week":
                dates = pd.to_datetime(result["date"], format="%d/%m/%Y", errors="coerce")
                week_end = now.date() + timedelta(days=7)
                result = result[(dates.dt.date >= now.date()) & (dates.dt.date <= week_end)]
            return result.reset_index(drop=True)

    def _fetch_native_events(self) -> Any:
        """Call the native MT5 calendar function when the installed build has it."""
        try:
            import MetaTrader5 as mt5
        except ImportError:
            logger.error("MetaTrader5 package is unavailable; calendar disabled")
            return None

        events_fn = getattr(mt5, "calendar_events", None)
        if events_fn is None:
            logger.warning("This MetaTrader5 Python build does not expose calendar_events")
            return None

        # Package builds differ: some accept filters, others accept no args.
        try:
            return events_fn()
        except TypeError:
            events = []
            for country in self.countries:
                try:
                    events.extend(events_fn(country_code=country) or [])
                except (TypeError, RuntimeError):
                    continue
            return events
        except Exception as exc:
            logger.warning("Native MT5 calendar request failed: %s", exc)
            return None

    def _fetch_forexfactory_events(self) -> Any:
        """Keyless fallback provider: Forex Factory public calendar page.

        Forex Factory exposes a public, server-rendered calendar that does not
        require an API key. This is the most reliable source when the MT5 build
        lacks a native calendar feed and the legacy investpy provider is broken
        (Investing.com changed its API). Parsed conservatively: any malformed
        row is skipped rather than failing the whole refresh.
        """
        import re as _re
        try:
            import requests
        except ImportError:
            logger.error("requests unavailable; forexfactory fallback disabled")
            return None
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
        try:
            now_ny = self._now_ny()
        except Exception:
            now_ny = datetime.now()
        rows: List[Dict[str, Any]] = []
        seen_ids = set()
        try:
            # Fetch a rolling window of weekdays (up to ~14 calendar days).
            day = now_ny.date()
            fetched = 0
            while fetched < 10:
                day = day + timedelta(days=1)
                if day.weekday() >= 5:  # skip weekends
                    continue
                fetched += 1
                slug = day.strftime("%b%d.%Y").lower()
                url = f"https://www.forexfactory.com/calendar?day={slug}"
                try:
                    response = requests.get(url, headers=headers, timeout=20)
                except Exception as exc:
                    logger.warning("forexfactory day %s failed: %s", slug, exc)
                    continue
                if response.status_code != 200:
                    logger.warning("forexfactory day %s status %s", slug, response.status_code)
                    continue
                parsed = self._parse_forexfactory_html(response.text)
                for event in parsed:
                    event_id = event.get("id")
                    if event_id and event_id in seen_ids:
                        continue
                    if event_id:
                        seen_ids.add(event_id)
                    rows.append(event)
        except Exception as exc:
            logger.warning("forexfactory calendar request failed: %s", exc)
        return rows or None

    @classmethod
    def _parse_forexfactory_html(cls, html: str) -> List[Dict[str, Any]]:
        """Parse the server-rendered Forex Factory calendar HTML.

        Rows carry ``data-event-id``, ``data-day-dateline`` (epoch do meio-dia
        do dia no fuso do site) and cells for time, currency, impact, event,
        actual, forecast and previous. Returns records already in NY time.
        """
        import re as _re
        from datetime import timezone as _tz

        # The page renders the site timezone in a header line such as
        # "Calendar Time Zone: Europe/Berlin (GMT +2)"; parse its offset.
        site_offset: Optional[float] = None
        tz_match = _re.search(r"\(GMT\s*([+-]?\d{1,2})(?::(\d{2}))?\)", html)
        if tz_match:
            hours = int(tz_match.group(1))
            minutes = int(tz_match.group(2) or 0)
            if hours < 0:
                minutes = -minutes
            site_offset = hours + minutes / 60.0

        rows: List[Dict[str, Any]] = []
        impact_map = {"red": "high", "ora": "medium", "yel": "low", "gra": "low"}
        # A row always has data-event-id; data-day-dateline appears only on the
        # first row of each day, so we inherit the last seen dateline.
        pattern = _re.compile(
            r'<tr[^>]*data-event-id="(\d+)"[^>]*>(.*?)</tr>',
            _re.S,
        )
        last_dateline: Optional[int] = None
        for match in pattern.finditer(html):
            event_id, body = match.groups()
            header = match.group(0)[:match.start(2)]
            dateline_match = _re.search(r'data-day-dateline="(\d+)"', header)
            if dateline_match:
                last_dateline = int(dateline_match.group(1))
            if last_dateline is None:
                continue
            dateline = last_dateline
            time_cell = _re.search(r'calendar__time[^>]*>(.*?)</td>', body, _re.S)
            time_text = _re.sub(r"<[^>]+>", "", time_cell.group(1)).strip() if time_cell else ""
            currency = _re.search(r'calendar__currency[^>]*>(.*?)</td>', body, _re.S)
            currency_text = _re.sub(r"<[^>]+>", "", currency.group(1)).strip() if currency else ""
            impact = _re.search(r'icon--ff-impact-([a-z]+)', body)
            importance = impact_map.get(impact.group(1), "low") if impact else "low"
            title = _re.search(r'calendar__event-title[^>]*>(.*?)</span>', body, _re.S)
            title_text = _re.sub(r"<[^>]+>", "", title.group(1)).strip() if title else ""
            actual = _re.search(r'calendar__actual[^>]*>(.*?)</td>', body, _re.S)
            actual_text = _re.sub(r"<[^>]+>", "", actual.group(1)).strip() if actual else ""
            forecast = _re.search(r'calendar__forecast[^>]*>(.*?)</td>', body, _re.S)
            forecast_text = _re.sub(r"<[^>]+>", "", forecast.group(1)).strip() if forecast else ""
            previous = _re.search(r'calendar__previous[^>]*>(.*?)</td>', body, _re.S)
            previous_text = _re.sub(r"<[^>]+>", "", previous.group(1)).strip() if previous else ""
            if not title_text:
                continue
            event_dt = cls._forexfactory_datetime(dateline, time_text, site_offset)
            if event_dt is None:
                continue
            rows.append({
                "id": event_id,
                "date": event_dt.strftime("%d/%m/%Y"),
                "time": event_dt.strftime("%H:%M"),
                "currency": currency_text.upper(),
                "importance": importance,
                "event": title_text,
                "actual": actual_text,
                "forecast": forecast_text,
                "previous": previous_text,
            })
        return rows

    @staticmethod
    def _forexfactory_datetime(
        dateline: int, time_text: str, site_offset: Optional[float] = None
    ) -> Optional[datetime]:
        """Convert a Forex Factory dateline + clock to an NY-aware datetime.

        ``data-day-dateline`` is the UTC instant of the day's midnight in the
        site timezone. Applying the displayed clock on top of that midnight
        yields the event instant, which we shift to NY. ``site_offset`` (from
        the page header) is used when available; otherwise the offset is
        derived by scanning whole-hour offsets for one that lands exactly on
        midnight.
        """
        import re as _re
        from datetime import timezone as _tz
        clock = _re.search(r"(\d{1,2}):(\d{2})\s*([ap]m)", time_text, _re.I)
        if not clock:
            # All-day events (payroll, FOMC) have no clock on Forex Factory.
            # Default to 08:30 NY, the standard US macro release time.
            if not time_text.strip():
                hour, minute = 8, 30
            else:
                return None
        else:
            hour = int(clock.group(1)) % 12
            if clock.group(3).lower() == "pm":
                hour += 12
            minute = int(clock.group(2))
        site_midnight_utc = datetime.fromtimestamp(dateline, tz=_tz.utc)
        if site_offset is None:
            found_offset: Optional[float] = None
            for offset in range(-12, 15):
                local = site_midnight_utc.astimezone(_tz(timedelta(hours=offset)))
                if local.hour == 0 and local.minute == 0:
                    found_offset = float(offset)
                    break
            if found_offset is None:
                return None
            site_offset = found_offset
        try:
            aware_site = site_midnight_utc.astimezone(
                _tz(timedelta(hours=site_offset))
            ).replace(hour=hour, minute=minute, second=0, microsecond=0)
        except ValueError:
            return None
        return aware_site.astimezone(NY_TZ)

    def _fetch_investpy_events(self) -> Any:
        """Legacy fallback provider: Investing.com calendar via investpy.

        The MT5 Python package does not expose ``calendar_events`` in every
        build (it is absent in 5.0.5430), so this provider restores the original
        dashboard behavior. It is fetched at most once per cache TTL.
        """
        try:
            import investpy
        except ImportError:
            logger.error("investpy not installed; calendar fallback disabled")
            return None
        try:
            now_ny = self._now_ny()
            from_date = now_ny.strftime("%d/%m/%Y")
            to_date = (now_ny + timedelta(days=14)).strftime("%d/%m/%Y")
            countries = [
                _INVESTPY_COUNTRIES.get(code, code.lower())
                for code in self.countries
            ]
            # Request events in NY time so the 1h/15m alert windows and the UI
            # stay consistent with the rest of the application.
            offset = now_ny.utcoffset()
            offset_hours = int(offset.total_seconds() // 3600) if offset else -5
            time_zone = f"GMT {offset_hours:+d}:00"
            frame = investpy.economic_calendar(
                countries=countries,
                importances=["high", "medium"],
                time_zone=time_zone,
                from_date=from_date,
                to_date=to_date,
            )
            if frame is None or frame.empty:
                logger.warning("investpy returned no calendar events")
                return None
            rows = []
            for _, row in frame.iterrows():
                rows.append({
                    "id": row.get("id", ""),
                    "date": row.get("date", ""),
                    "time": row.get("time", ""),
                    "currency": row.get("currency", ""),
                    "importance": row.get("importance", ""),
                    "name": row.get("event", row.get("event_name", "Unknown event")),
                    "actual": row.get("actual", ""),
                    "forecast": row.get("forecast", ""),
                    "previous": row.get("previous", ""),
                })
            return rows
        except Exception as exc:
            logger.warning("investpy calendar request failed: %s", exc)
            return None

    def backoff_delay_seconds(self) -> float:
        """Current retry delay from consecutive failures: 1h -> 6h -> 24h cap."""
        if self._consecutive_failures <= 0:
            return 0.0
        if self._consecutive_failures == 1:
            return 3600.0
        if self._consecutive_failures == 2:
            return 6 * 3600.0
        return 24 * 3600.0

    def refresh_calendar(self, mt5_service: Any = None, force: bool = False) -> bool:
        """Refresh calendar events and persist them; never raises to callers.

        Provider order: native MT5 calendar first (when the installed build
        exposes it), then the public Forex Factory feed, then the legacy
        investpy fallback. A failed refresh always retains the last known
        cache and backs off (1h -> 6h -> 24h). Network I/O runs under a
        dedicated ``_refresh_lock`` so read endpoints (``get_events``) never
        wait on a slow feed. Native MT5 always goes through the bulk queue.
        """
        import time as _time
        now_wall = _time.time()
        if not force:
            if now_wall - self._last_refresh_attempt < 60.0:
                # Cooldown after any attempt; avoid hammering the feed.
                with self._lock:
                    return bool(self._cache is not None and not self._cache.empty)
            if now_wall < self._next_retry_at:
                with self._lock:
                    return bool(self._cache is not None and not self._cache.empty)
        self._last_refresh_attempt = now_wall
        if not self._refresh_lock.acquire(blocking=False):
            # Another refresh is already running; nothing to do.
            return False
        try:
            now_ny = self._now_ny()
            service = mt5_service or self._mt5_service
            raw_events = None
            if service is not None:
                # Bulk queue with a short timeout: calendar must never stall safety.
                try:
                    raw_events = service.run_serialized(self._fetch_native_events, timeout=2.0, priority="bulk")
                except TypeError:
                    raw_events = service.run_serialized(self._fetch_native_events)
            else:
                raw_events = self._fetch_native_events()
            normalized = self._normalize_events(raw_events, now_ny)
            provider = "MetaTrader5"
            if normalized.empty:
                raw_events = self._fetch_forexfactory_events()
                normalized = self._normalize_events(raw_events, now_ny)
                provider = "forexfactory"
            if normalized.empty:
                raw_events = self._fetch_investpy_events()
                normalized = self._normalize_events(raw_events, now_ny)
                provider = "investpy"
            if normalized.empty:
                self._last_error = "No usable events from MT5, forexfactory or investpy"
                self._consecutive_failures += 1
                self._next_retry_at = now_wall + self.backoff_delay_seconds()
                logger.warning("Calendar refresh found no usable events; retaining cache (failures=%d, next_retry_in=%.1fh)",
                               self._consecutive_failures, self.backoff_delay_seconds() / 3600.0)
                return False
            # Only the cache swap touches the shared read lock.
            with self._lock:
                self._cache = normalized
                self._cache_time = now_ny
                self._provider = provider
                self._last_error = None
                self._consecutive_failures = 0
                self._next_retry_at = 0.0
                self._last_success_at = now_wall
                self._save_cache()
                self._alerted_events.clear()
            logger.info("Calendar refreshed via %s: %d events", provider, len(normalized))
            return True
        finally:
            self._refresh_lock.release()

    def ensure_fresh(self, mt5_service: Any = None, force: bool = False) -> bool:
        """Refresh only when the cache is missing or older than the TTL.

        The calendar only needs a weekly fetch, so this is called lazily by the
        API and the worker instead of polling the feed every cycle.
        """
        self.reload_cache_if_newer()
        with self._lock:
            if not force and self._cache is not None and not self._cache.empty:
                if self._cache_time is not None:
                    age = (self._now_ny() - self._cache_time).total_seconds()
                    if age < self._max_cache_age:
                        return True
        return self.refresh_calendar(mt5_service=mt5_service, force=force)

    def ensure_fresh_async(self, mt5_service: Any = None) -> bool:
        """Never-blocking variant for web requests.

        Serves the current cache immediately and, when the cache is stale,
        triggers a single background refresh so the API response never waits on
        a network feed. Used by the calendar endpoint.
        """
        self.reload_cache_if_newer()
        with self._lock:
            if self._cache is not None and not self._cache.empty and self._cache_time is not None:
                age = (self._now_ny() - self._cache_time).total_seconds()
                if age < self._max_cache_age:
                    return True
            if self._refresh_in_progress:
                return False
            self._refresh_in_progress = True

        def _background_refresh() -> None:
            try:
                self.refresh_calendar(mt5_service=mt5_service, force=True)
            finally:
                self._refresh_in_progress = False

        threading.Thread(target=_background_refresh, name="CalendarRefresh", daemon=True).start()
        return False

    def _save_cache(self) -> None:
        if self._cache is None:
            return
        try:
            payload = {
                "provider": self._provider,
                "updated_at": self._cache_time.isoformat() if self._cache_time else None,
                "events": self._cache.to_dict(orient="records"),
            }
            temp_file = self._cache_file.with_suffix(".tmp")
            with temp_file.open("w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2, default=str)
            temp_file.replace(self._cache_file)
        except (OSError, TypeError, ValueError) as exc:
            logger.error("Failed to save economic calendar cache: %s", exc)

    def reload_cache_if_newer(self) -> None:
        """Reload the on-disk cache when another process refreshed it.

        The worker owns MT5 and persists the calendar cache; the API process
        re-reads the file when its mtime changes so the UI always reflects the
        latest worker data without polling the feed.
        """
        try:
            if not self._cache_file.exists():
                return
            mtime = self._cache_file.stat().st_mtime
            if self._cache_file_mtime is not None and mtime <= self._cache_file_mtime:
                return
            self._cache_file_mtime = mtime
            self._load_cache()
        except (OSError, ValueError):
            pass

    def _load_cache(self) -> None:
        try:
            if not self._cache_file.exists():
                return
            self._cache_file_mtime = self._cache_file.stat().st_mtime
            with self._cache_file.open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            events = payload.get("events", [])
            if events:
                frame = pd.DataFrame(events)
                for column in CALENDAR_COLUMNS:
                    if column not in frame:
                        frame[column] = ""
                self._cache = frame[CALENDAR_COLUMNS]
                self._provider = payload.get("provider", "MetaTrader5")
                updated_at = payload.get("updated_at")
                self._cache_time = datetime.fromisoformat(updated_at) if updated_at else None
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            logger.warning("Failed to load economic calendar cache: %s", exc)
            self._cache = None

    def get_cache_info(self) -> Dict[str, Any]:
        import time as _time
        with self._lock:
            return {
                "has_cache": self._cache is not None and not self._cache.empty,
                "event_count": len(self._cache) if self._cache is not None else 0,
                "last_updated": self._cache_time.strftime("%Y-%m-%d %H:%M") if self._cache_time else None,
                "provider": self._provider,
                "refresh_hours": CALENDAR_REFRESH_HOURS,
                "last_error": self._last_error,
                "consecutive_failures": self._consecutive_failures,
                "next_retry_in_seconds": max(0.0, self._next_retry_at - _time.time()) if self._next_retry_at else 0.0,
                "backoff_delay_seconds": self.backoff_delay_seconds(),
            }

    # ---------------------------------------------------- event ranking
    #: Keywords that identify the market-moving US releases. Anything else
    #: marked "high" by the feed is routine US data (tier-2): still notified
    #: once, but without the full pre-announcement ladder.
    US_TIER1_KEYWORDS = (
        "nonfarm", "non-farm", "employment situation", "fomc", "federal funds",
        "consumer price index", "cpi m/m", "cpi y/y", "core cpi", "pce price",
        "advance gdp", "unemployment rate",
    )
    #: Central-bank decisions are globally relevant regardless of country
    #: (BOJ, ECB, BoE, SNB, RBA, RBNZ, BOC...).
    GLOBAL_CB_KEYWORDS = (
        "bank of japan", "boj", "european central bank", "ecb", "bank of england",
        "boe", "swiss national bank", "snb", "reserve bank of australia", "rba",
        "reserve bank of new zealand", "rbnz", "bank of canada", "boc policy",
        "policy rate", "official cash rate", "interest rate decision",
    )
    #: Non-US data worth a global toast (AU CPI explicitly requested; UK/EU/JP
    #: CPI moves their currencies hard). Canadian employment stays out — that
    #: false positive is the bug this ranking exists to kill.
    GLOBAL_TIER1_KEYWORDS = GLOBAL_CB_KEYWORDS + (
        "consumer price index", "cpi y/y", "cpi m/m", "core cpi",
    )
    #: A non-US event within ±2h of any US high-impact release is drowned by
    #: the American window anyway: focus stays on the US data.
    US_WINDOW_SHADOW_MINUTES = 120.0

    #: US market holidays (NYSE/NASDAQ full closures) are an advance-notice
    #: tier of their own: the operator wants to know *before* the closed day.
    #: Ladder (single-shot, deduped in the persisted alert state): one week
    #: out, the day before, and the morning of the holiday itself.
    HOLIDAY_ALERT_LADDER = ((7 * 1440, "d7"), (1440, "d1"), (0, "today"))

    def _holiday_item(self, day_str: str, now) -> Optional[Dict[str, Any]]:
        """Briefing-style row for the US market holiday on ``day_str`` (dd/mm/yyyy)."""
        try:
            day = datetime.strptime(day_str, "%d/%m/%Y").date()
        except (TypeError, ValueError):
            return None
        name = is_us_holiday(day)
        if name is None:
            return None
        start = NY_TZ.localize(datetime(day.year, day.month, day.day))
        minutes = (start - now).total_seconds() / 60
        return {
            "date": day_str,
            "tier": "us_holiday",
            "event": f"Feriado nos EUA — {name}",
            "currency": "USD",
            "time": "00:00",
            "minutes": int(minutes),
            "importance": "high",
            "actual": "",
            "forecast": "",
            "previous": "",
        }

    def _holiday_alerts(self, now) -> List[Dict[str, Any]]:
        """Advance notices for the next US market holiday (D-7 / D-1 / day-of).

        Fires at most one rung per check (the most urgent applicable), and
        never repeats a rung: deduped in the persisted ``_alerted_events``.
        """
        found = next_us_holiday(now.date())
        if found is None:
            return []
        holiday, name = found
        start = NY_TZ.localize(datetime(holiday.year, holiday.month, holiday.day))
        minutes = (start - now).total_seconds() / 60
        rung = None
        if minutes <= 0:
            rung = "today"  # minutes in [-1440, 0]: the holiday day itself
        elif minutes <= 1440:
            rung = "d1"
        elif minutes <= 7 * 1440:
            rung = "d7"
        if rung is None:
            return []
        alert_key = f"us_holiday:{holiday.isoformat()}_{rung}"
        if alert_key in self._alerted_events:
            return []
        self._alerted_events[alert_key] = datetime.now().isoformat(timespec="seconds")
        day_label = holiday.strftime("%d/%m/%Y")
        if rung == "today":
            message = f"🇺🇸 Feriado hoje nos EUA — mercado fechado: {name} ({day_label})."
        else:
            when = f"em ~{int(minutes // 60)}h" if minutes < 1440 else f"em {int(minutes // 1440)} dia(s)"
            message = (f"🇺🇸 Feriado nos EUA {when} — mercado fechado: {name} ({day_label}).")
        return [{
            "type": f"us_holiday_{rung}",
            "tier": "us_holiday",
            "event": {"event": name, "currency": "USD", "date": day_label, "time": "00:00"},
            "minutes": int(minutes),
            "message": message,
        }]

    @classmethod
    def event_priority(cls, event: Dict[str, Any]) -> Optional[str]:
        """Classify one calendar event: ``us_tier1`` / ``us_tier2`` /
        ``global_tier1`` / ``None`` (not worth a toast).

        The ranking is text-driven on purpose: MT5 importance flags are too
        coarse (Canadian employment is flagged "high" while it never moves
        anything), and the operator wants US releases to own the US window.
        """
        text = f"{event.get('event') or ''}".lower()
        currency = str(event.get("currency") or "").upper()
        importance = str(event.get("importance") or "").lower()
        if importance != "high":
            return None
        if currency == "USD":
            if any(k in text for k in cls.US_TIER1_KEYWORDS):
                return "us_tier1"
            return "us_tier2"
        if any(k in text for k in cls.GLOBAL_TIER1_KEYWORDS):
            return "global_tier1"
        return None

    #: Per-tier alert ladder: (target minutes before, tolerance, type).
    #: Tier-1 US gets the full ladder (payroll: D-1, 1h, 30m); routine tiers
    #: get a single 1h heads-up. Windows are generous so a slow poll never
    #: misses the slot; the dedup key keeps each one single-shot.
    ALERT_POLICY = {
        "us_tier1": ((1440, 45, "economic_event_d1"), (60, 15, "economic_event_1h"),
                     (30, 10, "economic_event_30m"), (15, 5, "economic_event_15m")),
        "us_tier2": ((60, 15, "economic_event_1h"), (15, 5, "economic_event_15m")),
        "global_tier1": ((60, 15, "economic_event_1h"),),
    }

    def _alert_state_path(self) -> Path:
        return self._cache_file.parent / "calendar_alerts_state.json"

    def _load_alert_state(self) -> None:
        try:
            with self._alert_state_path().open("r", encoding="utf-8") as handle:
                payload = json.load(handle)
            seen = payload.get("alerted") or {}
            self._alerted_events = {k: str(v) for k, v in seen.items() if isinstance(k, str)}
        except (OSError, json.JSONDecodeError, AttributeError):
            self._alerted_events = {}

    def _save_alert_state(self) -> None:
        """Persist the dedup so a worker restart cannot replay the ladder.

        Entries older than 7 days are dropped to keep the file tiny; a weekly
        calendar never repeats within that span.
        """
        try:
            import time as _time
            now_iso = datetime.now().isoformat(timespec="seconds")
            fresh = {k: v for k, v in self._alerted_events.items() if str(v) >= _seven_days_ago_iso()}
            self._alerted_events = dict(sorted(fresh.items()))
            payload = {"updated_at": now_iso, "alerted": self._alerted_events}
            tmp = self._alert_state_path().with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._alert_state_path())
        except (OSError, TypeError, ValueError):
            logger.debug("calendar alert state save failed", exc_info=True)

    def _ranked_day_events(self, day: str) -> List[Dict[str, Any]]:
        """High-impact events of one local day, ranked US-first then by time."""
        events = self._cache[
            (self._cache["date"] == day)
            & self._cache["importance"].astype(str).str.lower().eq("high")
        ].to_dict("records")
        ranked = []
        for event in events:
            tier = self.event_priority(event)
            if tier is None:
                continue
            try:
                event_dt = NY_TZ.localize(datetime.strptime(
                    f"{event['date']} {event['time']}", "%d/%m/%Y %H:%M"
                ))
            except (KeyError, TypeError, ValueError):
                logger.debug("Ignoring malformed calendar event: %r", event)
                continue
            ranked.append({"tier": tier, "event": event, "event_dt": event_dt})
        ranked.sort(key=lambda r: (0 if r["tier"].startswith("us") else 1, r["event_dt"]))
        # Non-US events inside the US window (+-2h of any US release) are
        # suppressed: the US data is what moves the market then.
        us_times = [r["event_dt"] for r in ranked if r["tier"].startswith("us")]
        return [r for r in ranked
                if r["tier"].startswith("us") or all(
                    abs((r["event_dt"] - us).total_seconds()) > self.US_WINDOW_SHADOW_MINUTES * 60
                    for us in us_times)]

    def check_upcoming_events(self, has_open_positions: bool = False) -> List[Dict[str, Any]]:
        """Tiered pre-event alerts (D-1/1h/30m ladder for US tier-1)."""
        self.reload_cache_if_newer()
        with self._lock:
            now = self._now_ny()
            alerts: List[Dict[str, Any]] = []
            # US market holidays are knowledge, not feed data: they alert even
            # when the economic feed is dead (the holiday is always known).
            alerts.extend(self._holiday_alerts(now))
            if self._cache is None or self._cache.empty:
                if alerts:
                    self._save_alert_state()
                return alerts
            # Today AND tomorrow: the tier-1 ladder starts at D-1 (24h before),
            # so tomorrow's payroll must be visible to tonight's check.
            for offset_day in (0, 1):
                day = (now + timedelta(days=offset_day)).strftime("%d/%m/%Y")
                for ranked in self._ranked_day_events(day):
                    minutes = (ranked["event_dt"] - now).total_seconds() / 60
                    event_id = ranked["event"].get("id") or (
                        f"{ranked['event']['date']}_{ranked['event']['time']}_{ranked['event']['event']}")
                    urgent_ladder = ranked["tier"] in ("us_tier1", "us_tier2")
                    for target, tolerance, alert_type in self.ALERT_POLICY[ranked["tier"]]:
                        if target == 15 and not (urgent_ladder and has_open_positions):
                            continue  # the urgent 15m toast only fires with open positions
                        if not (target - tolerance <= minutes <= target + tolerance):
                            continue
                        alert_key = f"{event_id}_{alert_type}"
                        if alert_key in self._alerted_events:
                            continue
                        self._alerted_events[alert_key] = datetime.now().isoformat(timespec="seconds")
                        prefix = "🚨" if ranked["tier"] == "us_tier1" else "⚠️"
                        country = "EUA" if ranked["tier"].startswith("us") else ranked["event"].get("currency") or "global"
                        alerts.append({
                            "type": alert_type,
                            "tier": ranked["tier"],
                            "event": ranked["event"],
                            "minutes": int(minutes),
                            "message": (
                                f"{prefix} Dado de alto impacto ({country}) em ~{int(minutes)} min: "
                                f"{ranked['event']['event']}"
                            ),
                        })
            if alerts:
                self._save_alert_state()
            return alerts

    def day_briefing(self, past_minutes: float = 90.0) -> List[Dict[str, Any]]:
        """Today's market-moving releases for the startup popup (tier-1 only).

        Only releases that actually move the market make this list: US tier-1
        (payroll, FOMC, CPI...) plus global tier-1 (central-bank decisions and
        major CPIs). Includes recent past releases (they may have just dropped)
        and everything still ahead, sorted chronologically.
        """
        self.reload_cache_if_newer()
        with self._lock:
            now = self._now_ny()
            day = now.strftime("%d/%m/%Y")
            items: List[Dict[str, Any]] = []
            holiday_item = self._holiday_item(day, now)
            if holiday_item is not None:
                # The whole session is closed: midnight-to-midnight relevance,
                # immune to the past-minutes window below.
                items.append({"tier": "us_holiday", "event": holiday_item["event"],
                              "currency": "USD", "time": "00:00",
                              "minutes": int(holiday_item["minutes"]), "actual": "",
                              "forecast": "", "previous": ""})
            if self._cache is None or self._cache.empty:
                return items
            for ranked in self._ranked_day_events(day):
                if ranked["tier"] not in ("us_tier1", "global_tier1"):
                    continue
                minutes = (ranked["event_dt"] - now).total_seconds() / 60
                if minutes < -past_minutes:
                    continue
                items.append({
                    "tier": ranked["tier"],
                    "event": ranked["event"].get("event"),
                    "currency": ranked["event"].get("currency"),
                    "time": ranked["event_dt"].strftime("%H:%M"),
                    "minutes": int(minutes),
                    "actual": ranked["event"].get("actual") or "",
                    "forecast": ranked["event"].get("forecast") or "",
                    "previous": ranked["event"].get("previous") or "",
                })
            items.sort(key=lambda e: e["minutes"])
            return items

    def week_briefing(self) -> List[Dict[str, Any]]:
        """Relevant releases of the trading week (Mon-Fri) for the calendar tab.

        Uses the same relevance ranking as the banners/alerts: only tiered
        events (``us_tier1``/``us_tier2``/``global_tier1``) from
        :meth:`_ranked_day_events`, so routine or suppressed releases never
        clutter the panel. On weekends the panel shows the next week. Items
        are chronological (``minutes`` relative to now, NY) and carry the
        ``date`` (dd/mm/yyyy) used by the UI to group them per day.
        """
        self.reload_cache_if_newer()
        with self._lock:
            now = self._now_ny()
            monday = now.date() - timedelta(days=now.weekday())
            if now.weekday() >= 5:
                monday += timedelta(days=7)
            items: List[Dict[str, Any]] = []
            for offset in range(5):
                day = (monday + timedelta(days=offset)).strftime("%d/%m/%Y")
                holiday_item = self._holiday_item(day, now)
                if holiday_item is not None:
                    items.append(holiday_item)
                if self._cache is None or self._cache.empty:
                    continue
                for ranked in self._ranked_day_events(day):
                    minutes = (ranked["event_dt"] - now).total_seconds() / 60
                    items.append({
                        "date": day,
                        "tier": ranked["tier"],
                        "event": ranked["event"].get("event"),
                        "currency": ranked["event"].get("currency"),
                        "time": ranked["event_dt"].strftime("%H:%M"),
                        "minutes": int(minutes),
                        "importance": ranked["event"].get("importance") or "high",
                        "actual": ranked["event"].get("actual") or "",
                        "forecast": ranked["event"].get("forecast") or "",
                        "previous": ranked["event"].get("previous") or "",
                    })
            items.sort(key=lambda e: (e["minutes"], e["time"]))
            return items

    def next_dashboard_event(self, max_minutes: float = 26 * 60) -> Optional[Dict[str, Any]]:
        """Next market-moving release for the console banner (US tier-1 first).

        Covers up to ~26h ahead so the payroll D-1 banner shows the evening
        before. Returns ``{"tier", "event", "minutes", "when"}`` or ``None``.
        """
        self.reload_cache_if_newer()
        with self._lock:
            now = self._now_ny()
            best: Optional[Dict[str, Any]] = None
            # A US market holiday inside the window is a candidate like any
            # release (same banner contract); the earliest wins.
            found = next_us_holiday(now.date())
            if found is not None:
                holiday, name = found
                start = NY_TZ.localize(datetime(holiday.year, holiday.month, holiday.day))
                minutes = (start - now).total_seconds() / 60
                if 0 <= minutes <= max_minutes:
                    best = {"tier": "us_holiday", "event": name, "currency": "USD",
                            "minutes": int(minutes), "when": start.isoformat(timespec="seconds")}
            if self._cache is not None and not self._cache.empty:
                for offset_day in (0, 1):
                    day = (now + timedelta(days=offset_day)).strftime("%d/%m/%Y")
                    for ranked in self._ranked_day_events(day):
                        if ranked["tier"] not in ("us_tier1", "global_tier1"):
                            continue
                        minutes = (ranked["event_dt"] - now).total_seconds() / 60
                        if 0 <= minutes <= max_minutes and (best is None or minutes < best["minutes"]):
                            best = {
                                "tier": ranked["tier"],
                                "event": ranked["event"].get("event"),
                                "currency": ranked["event"].get("currency"),
                                "minutes": int(minutes),
                                "when": ranked["event_dt"].isoformat(timespec="seconds"),
                            }
            return best


_calendar_service: Optional[EconomicCalendarService] = None


def get_calendar_service() -> EconomicCalendarService:
    global _calendar_service
    if _calendar_service is None:
        _calendar_service = EconomicCalendarService()
    return _calendar_service
