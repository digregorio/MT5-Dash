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
        self._alerted_events: set[str] = set()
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
            return None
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

    def check_upcoming_events(self, has_open_positions: bool = False) -> List[Dict[str, Any]]:
        """Return one-hour and optional 15-minute alerts for high-impact events."""
        self.reload_cache_if_newer()
        with self._lock:
            if self._cache is None or self._cache.empty:
                return []
            now = self._now_ny()
            today = now.strftime("%d/%m/%Y")
            alerts: List[Dict[str, Any]] = []
            events = self._cache[
                (self._cache["date"] == today)
                & self._cache["importance"].astype(str).str.lower().eq("high")
            ]
            for event in events.to_dict("records"):
                try:
                    event_dt = NY_TZ.localize(datetime.strptime(
                        f"{event['date']} {event['time']}", "%d/%m/%Y %H:%M"
                    ))
                    minutes = (event_dt - now).total_seconds() / 60
                    event_id = event.get("id") or f"{event['date']}_{event['time']}_{event['event']}"
                    if 55 <= minutes <= 65:
                        alert_type = "economic_event_1h"
                    elif has_open_positions and 10 <= minutes <= 20:
                        alert_type = "economic_event_15m"
                    else:
                        continue
                    alert_key = f"{event_id}_{alert_type}"
                    if alert_key in self._alerted_events:
                        continue
                    self._alerted_events.add(alert_key)
                    alerts.append({
                        "type": alert_type,
                        "event": event,
                        "minutes": int(minutes),
                        "message": (
                            f"{'🚨' if alert_type.endswith('15m') else '⚠️'} "
                            f"Evento de alto impacto em ~{int(minutes)} min: "
                            f"{event['event']} ({event['currency']})"
                        ),
                    })
                except (KeyError, TypeError, ValueError):
                    logger.debug("Ignoring malformed calendar event: %r", event)
            return alerts


_calendar_service: Optional[EconomicCalendarService] = None


def get_calendar_service() -> EconomicCalendarService:
    global _calendar_service
    if _calendar_service is None:
        _calendar_service = EconomicCalendarService()
    return _calendar_service
