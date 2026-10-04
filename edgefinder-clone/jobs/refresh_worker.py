"""Detached refresh worker — scheduled writer of the EdgeFinder store.

    Runs the long-lived jobs that used to live as daemon threads inside the
API process (E-01/E-02 of the forensic audit):

* daily-bar sweep (``jobs.persist_daily.persist_missing``) every
  ``PERSIST_REFRESH_HOURS``;
* investing.com release capture (headless Chrome) every
  ``RELEASES_REFRESH_HOURS``;
* shared contract export (``jobs.export_contracts``) every
  ``CONTRACTS_REFRESH_MINUTES``.

The API process only reads the store. Stop with Ctrl+C / SIGTERM.

Usage::

    py -m jobs.refresh_worker           # loop forever
    py -m jobs.refresh_worker --once    # single sweep, then exit
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import config

logger = logging.getLogger("refresh_worker")
UTC = timezone.utc

_STATUS_PATH = Path(config.STORE_DIR) / "refresh_worker_status.json"
_REQUESTS_PATH = Path(config.STORE_DIR) / "refresh_requests"
_STATUS_LOCK = threading.Lock()


def queue_refresh(name: str, keys: list[str] | None = None) -> str:
    """Atomic request file: the API never runs a store writer in its process."""
    import uuid
    if name != "releases":
        raise ValueError("unsupported refresh job")
    _REQUESTS_PATH.mkdir(parents=True, exist_ok=True)
    identifier = uuid.uuid4().hex
    path = _REQUESTS_PATH / f"{identifier}.json"
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"job": name, "keys": keys, "queued_at": datetime.now(tz=UTC).isoformat()}), encoding="utf-8")
    os.replace(temporary, path)
    return identifier


def _process_requests() -> None:
    for path in _REQUESTS_PATH.glob("*.json") if _REQUESTS_PATH.exists() else ():
        claimed = path.with_suffix(".processing")
        try:
            os.replace(path, claimed)
        except OSError:
            continue
        try:
            request = json.loads(claimed.read_text(encoding="utf-8"))
            if request.get("job") == "releases":
                from providers import investing_calendar
                from jobs import persist_releases
                summary = investing_calendar.update_releases(request.get("keys"))
                persist_releases._append_job_log(summary)
                result = {"status": "completed", "summary": summary}
            else:
                raise ValueError("unsupported refresh request")
            result_path = claimed.with_suffix(".result")
            temp = result_path.with_suffix(".result.tmp")
            try:
                temp.write_text(json.dumps(result, default=str), encoding="utf-8")
                os.replace(temp, result_path)
            finally:
                temp.unlink(missing_ok=True)
        except Exception:
            logger.exception("refresh request failed: %s", path.name)
            try:
                os.replace(claimed, claimed.with_suffix(".failed"))
            except OSError:
                pass
        finally:
            claimed.unlink(missing_ok=True)


def _cleanup_requests(max_age_seconds: float = 7 * 86400) -> None:
    """Bound completed/failed request files; active requests are never removed."""
    for suffix in ("*.result", "*.failed"):
        for path in _REQUESTS_PATH.glob(suffix) if _REQUESTS_PATH.exists() else ():
            try:
                if time.time() - path.stat().st_mtime > max_age_seconds:
                    path.unlink(missing_ok=True)
            except OSError:
                continue


def _claim_worker() -> int:
    """Only one refresh process may own this store at a time."""
    path = Path(config.STORE_DIR) / "refresh_worker.lock"
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_CREAT | os.O_RDWR)
    try:
        os.lseek(descriptor, 0, os.SEEK_SET)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(descriptor)
        raise RuntimeError("another EdgeFinder refresh worker owns the store") from None
    return descriptor


def _write_status(status: dict[str, Any]) -> None:
    try:
        with _STATUS_LOCK:
            _STATUS_PATH.parent.mkdir(parents=True, exist_ok=True)
            import uuid
            temp = _STATUS_PATH.with_name(f".{_STATUS_PATH.name}.{uuid.uuid4().hex}.tmp")
            try:
                temp.write_text(json.dumps(status, default=str, indent=2), encoding="utf-8")
                os.replace(temp, _STATUS_PATH)
            finally:
                temp.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("could not write worker status: %s", exc)


def _seconds_until_next_at(at: str, weekdays: set[int] | None = None) -> float:
    """Seconds from now until the next wall-clock ``HH:MM`` (UTC), optionally on given weekdays (Mon=0)."""
    hour, minute = (int(part) for part in at.split(":"))
    now = datetime.now(tz=UTC)
    for offset in range(8):
        day = now + timedelta(days=offset)
        if weekdays is not None and day.weekday() not in weekdays:
            continue
        target = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target > now:
            return max(30.0, (target - now).total_seconds())
    return 24 * 3600.0


class Job:
    def __init__(self, name: str, interval_seconds: float, run: Callable[[], Any], enabled: bool = True,
                 deadline_seconds: float | None = None, at: str | None = None,
                 weekdays: set[int] | None = None):
        self.name = name
        self.interval = max(30.0, float(interval_seconds))
        self.run = run
        self.enabled = enabled
        # A slow job must never wedge the serial loop: after the deadline the
        # loop moves on (the run continues in background; all writers are atomic).
        self.deadline_seconds = deadline_seconds
        # Release-anchored schedule: "HH:MM" UTC, optionally restricted to weekdays.
        self.at = at
        self.weekdays = weekdays
        self.next_run = 0.0
        self.last_result: Any = None
        self.last_error: str | None = None
        self.last_run_at: str | None = None
        self.runs = 0
        self.started_at: str | None = None
        self.running = False

    def due(self, now: float) -> bool:
        return self.enabled and now >= self.next_run

    def _reschedule(self) -> None:
        candidates = [time.monotonic() + self.interval]
        if self.at:
            try:
                candidates.append(time.monotonic() + _seconds_until_next_at(self.at, self.weekdays))
            except (ValueError, TypeError):
                pass
        # Anchored time AND interval sweeps coexist: whichever comes first.
        self.next_run = min(candidates)

    def execute(self) -> None:
        started = time.monotonic()
        self.started_at = datetime.now(tz=UTC).isoformat(timespec="seconds")
        self.running = True
        try:
            if self.deadline_seconds:
                outcome: dict[str, Any] = {}
                def _target() -> None:
                    try:
                        outcome["result"] = self.run()
                    except Exception as exc:  # noqa: BLE001
                        outcome["error"] = exc
                thread = threading.Thread(target=_target, name=f"Job-{self.name}", daemon=True)
                thread.start()
                thread.join(timeout=self.deadline_seconds)
                if thread.is_alive():
                    raise TimeoutError(f"deadline exceeded ({self.deadline_seconds:.0f}s); continuing in background")
                if "error" in outcome:
                    raise outcome["error"]
                self.last_result = outcome.get("result")
            else:
                self.last_result = self.run()
            self.last_error = None
            logger.info("%s ok in %.1fs: %s", self.name, time.monotonic() - started, self.last_result)
        except Exception as exc:  # noqa: BLE001 - one job must never stop the worker
            self.last_error = str(exc)
            logger.exception("%s failed", self.name)
        finally:
            self.running = False
            self.runs += 1
            self.last_run_at = datetime.now(tz=UTC).isoformat(timespec="seconds")
            self._reschedule()

    def snapshot(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "interval_seconds": self.interval,
            "deadline_seconds": self.deadline_seconds,
            "at": self.at,
            "runs": self.runs,
            "last_run_at": self.last_run_at,
            "started_at": self.started_at,
            "running": self.running,
            "last_error": self.last_error,
            "last_result": self.last_result if isinstance(self.last_result, (dict, list, str, int, float)) else str(self.last_result),
        }


def _daily_bars() -> Any:
    from api import market_data_service
    from jobs import persist_daily

    result = persist_daily.persist_missing() if market_data_service.live_provider_enabled() else {"skipped": "live provider disabled"}
    if result.get("refreshed", 0) == 0 and result.get("failed", 0) > 0 and "skipped" not in result:
        raise RuntimeError(f"daily-bars refresh failed: {result.get('failed')}/{result.get('requested', '?')} failed")
    # Score history is a separately scheduled read of the canonical model;
    # a transient price fetch failure must not discard the daily score entry.
    from api.catalog import ASSETS
    scores = 0
    for asset in ASSETS:
        try:
            persist_daily._persist_score(asset["symbol"])
            scores += 1
        except Exception:
            logger.exception("score persistence failed: %s", asset["symbol"])
    result["scores_processed"] = scores
    return result


def _options_pcr() -> Any:
    """Collect once per session for each configured options proxy, outside HTTP."""
    from jobs import persist_daily
    from data import history

    from api import options_service as _options_service
    if _options_service._adapter() is None:
        return {"skipped": "options provider disabled"}
    today = datetime.now(timezone.utc).date().isoformat()
    refreshed = 0
    for symbol in config.OPTIONS_PROXY_MAP:
        rows = history.load_pcr_series(symbol, limit=1)
        if rows and rows[-1].get("date") == today:
            continue
        try:
            if (persist_daily._persist_pcr(symbol) or {}).get("ok"):
                refreshed += 1
        except Exception:
            logger.exception("options refresh failed: %s", symbol)
    return {"refreshed": refreshed}


_RELEASES_PROBE_KEYS = ("CPI YoY", "Non-Farm Payroll", "Interest Rates (Fed Funds)", "Weekly Jobless Claims")
_RELEASES_PURSUIT_WINDOW_HOURS = 6.0


def _releases_in_pursuit_window() -> list[str]:
    """Keys with a scheduled release within ±pursuit-window of now (or no store yet)."""
    from datetime import datetime as _dt, timezone as _tz

    from providers import investing_calendar

    now = _dt.now(tz=_tz.utc)
    active: list[str] = []
    known = False
    for key in list(getattr(investing_calendar, "EVENT_IDS", {})):
        try:
            rows = investing_calendar.select_releases(key, published=False)
        except Exception:  # noqa: BLE001 - one unreadable key must not block the sweep
            continue
        if rows:
            known = True
        for row in rows:
            try:
                when = _dt.fromisoformat(str(row.get("occurrence_time")).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=_tz.utc)
            except (ValueError, TypeError):
                continue
            if abs((when - now).total_seconds()) <= _RELEASES_PURSUIT_WINDOW_HOURS * 3600:
                active.append(key)
                break
    if not known:
        return list(getattr(investing_calendar, "EVENT_IDS", {}))
    return active


def _releases() -> Any:
    """Maintenance normally, pursuit around releases.

    Maintenance (no event within ±6h): capture only 4 high-tempo keys so new
    schedules keep arriving without paying 78 headless-Chrome captures.
    Pursuit (event within ±6h): full sweep plus 30min retries until actuals land.
    A total failure raises so the job records last_error instead of ok:0 silently.
    """
    from jobs import persist_releases
    from providers import investing_calendar

    active = _releases_in_pursuit_window()
    if active:
        summary = investing_calendar.update_releases(keys=active)
    else:
        summary = investing_calendar.update_releases(keys=list(_RELEASES_PROBE_KEYS))
    persist_releases._append_job_log(summary)
    result = {k: summary.get(k) for k in ("ok", "failed", "requested")}
    result["mode"] = "pursuit" if active else "maintenance"
    if summary.get("requested") and not summary.get("ok"):
        raise RuntimeError(f"releases refresh failed: {summary.get('failed')}/{summary.get('requested')} failed")
    return result


def _cot_history() -> Any:
    """Weekly COT snapshot anchored to Friday's CFTC publication (~15:30 ET).

    Runs Friday 21:00 UTC (covers both EST/EDT) plus a Saturday 12:00 UTC
    retry; per-symbol failures never break the sweep.
    """
    from jobs import persist_daily
    from api.catalog import ASSETS

    stored = failed = 0
    errors: list[str] = []
    for asset in ASSETS:
        try:
            persist_daily._persist_cot(asset["symbol"])
            stored += 1
        except Exception as exc:  # noqa: BLE001
            failed += 1
            errors.append(f"{asset['symbol']}: {exc}")
    result: dict[str, Any] = {"stored": stored, "failed": failed}
    if errors:
        result["errors"] = errors[:10]
    if stored == 0 and failed:
        raise RuntimeError(f"cot history refresh failed for all symbols: {errors[0]}")
    return result


def _warm_caches() -> Any:
    from api import scorecard_service

    scorecard_service.warm_reference_caches()
    return {"warmed": True}


def _warm_ranking() -> Any:
    from api import scorecard_service, macro_service
    from data import history

    result = scorecard_service.get_top_setups(limit=500, refresh=True)
    key = f"live={macro_service.macro_provider_enabled()}|symbols=ALL"
    cached = scorecard_service._top_setups_cache_get(key)
    if cached is not None:
        path = history._DAILY_DIR.parent / "top_setups.json"
        history._atomic_write_json(path, {"key": key, "at": cached["cached_at"], "payload": cached})
    return {"count": result["total"], "partial": result["partial"]}


def _contracts() -> Any:
    from jobs import export_contracts

    return export_contracts.export()


def _hedging_pressure() -> Any:
    from jobs import persist_hedging_pressure

    return persist_hedging_pressure.run()


def _intraday_bars() -> Any:
    from api import market_data_service
    from api.scorecard_service import _FOUR_HOUR_POINTS, _FOUR_HOUR_TIMEFRAME
    from api.catalog import ASSETS

    if not market_data_service.live_provider_enabled():
        return {"skipped": "live provider disabled"}
    refreshed = 0
    for asset in ASSETS:
        symbol = asset["symbol"]
        if market_data_service.is_live_symbol(symbol) and market_data_service.fetch_intraday_snapshot(
            symbol, _FOUR_HOUR_TIMEFRAME, _FOUR_HOUR_POINTS, blocking=True,
        ) is not None:
            refreshed += 1
    return {"refreshed": refreshed}


def _scenario_deep_bars() -> Any:
    from api import market_data_service, scenario_backtests_service
    from api.catalog import ASSETS

    if not market_data_service.live_provider_enabled():
        return {"skipped": "live provider disabled"}
    refreshed = 0
    for asset in ASSETS:
        symbol = asset["symbol"]
        if not market_data_service.is_live_symbol(symbol):
            continue
        payload = scenario_backtests_service._load_deep(symbol)
        if payload is not None and scenario_backtests_service._deep_is_fresh(payload):
            continue
        snapshot = market_data_service.fetch_live_snapshot(symbol, "ohlcv", timeframe="1D",
                                                          points=scenario_backtests_service.DEEP_BARS_POINTS, blocking=True)
        if snapshot and snapshot.get("records"):
            scenario_backtests_service._save_deep(symbol, [
                {"date": record.timestamp.date().isoformat(), "open": record.open,
                 "high": record.high, "low": record.low, "close": record.close, "volume": record.volume}
                for record in snapshot["records"]
            ], str(snapshot.get("source", "provider")))
            refreshed += 1
    return {"refreshed": refreshed}


def _scenario_vix() -> Any:
    from api import scenario_backtests_service as scenario
    from core.macro_protocols import MacroRequest
    from core.protocols import ProviderError
    from providers.fred import FredAdapter

    if not config.FRED_API_KEY:
        return {"skipped": "FRED provider disabled"}
    try:
        result = FredAdapter(config.FRED_API_KEY).fetch(MacroRequest(series_id=scenario.VIX_SERIES_ID, points=6000))
        bars = [{"date": record.timestamp.date().isoformat(), "close": record.value} for record in result.records]
        if bars:
            scenario._save_deep(scenario.VIX_SERIES_ID, bars, f"fred:{scenario.VIX_SERIES_ID}")
        return {"stored": len(bars)}
    except ProviderError as exc:
        return {"error": exc.code}


def build_jobs() -> list[Job]:
    return [
        Job("scorecard-warmup", 6 * 3600, _warm_caches, deadline_seconds=1800),
        Job("top-setups", 3600, _warm_ranking, deadline_seconds=1800),
        # Daily bars: 8h sweeps plus one run anchored after the NY close (03:05 UTC).
        Job("daily-bars", config.PERSIST_REFRESH_HOURS * 3600, _daily_bars,
            deadline_seconds=1800, at="03:05"),
        Job("intraday-bars", config.PERSIST_REFRESH_HOURS * 3600, _intraday_bars, enabled=config.PERSIST_WARMUP_ON_STARTUP,
            deadline_seconds=1800),
        Job("options-pcr", 6 * 3600, _options_pcr, deadline_seconds=1200),
        Job("scenario-deep-bars", 24 * 3600, _scenario_deep_bars, enabled=config.PERSIST_WARMUP_ON_STARTUP,
            deadline_seconds=3600),
        Job("scenario-vix", 24 * 3600, _scenario_vix, enabled=bool(config.FRED_API_KEY), deadline_seconds=600),
        # Releases: at most 2h cadence; pursuit/maintenance decided per cycle from the store.
        Job("releases", min(config.RELEASES_REFRESH_HOURS * 3600, 2 * 3600), _releases, enabled=config.RELEASES_REFRESH_ON_STARTUP, deadline_seconds=3600),
        # CFTC publishes on Fridays; a daily sweep keeps the study's store within a day of the print.
        Job("hedging-pressure", 24 * 3600, _hedging_pressure, deadline_seconds=1200),
        # COT history anchored to Friday's CFTC publication (~15:30 ET) + Saturday retry.
        Job("cot-history", 7 * 24 * 3600, _cot_history, at="21:00", weekdays={4, 5}, deadline_seconds=1800),
    ]


def run(once: bool = False, stop: threading.Event | None = None) -> int:
    stop = stop or threading.Event()
    jobs = build_jobs()
    contracts = Job("contracts", config.CONTRACTS_REFRESH_MINUTES * 60, _contracts)
    all_jobs = [contracts, *jobs]
    logger.info("refresh worker started (pid %s); jobs: %s", os.getpid(), ", ".join(j.name for j in jobs if j.enabled))
    def publish() -> None:
        _write_status({
            "pid": os.getpid(),
            "updated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
            "jobs": [j.snapshot() for j in all_jobs],
        })

    publish()

    def heartbeat() -> None:
        while not stop.wait(5.0):
            publish()

    if not once:
        threading.Thread(target=heartbeat, name="RefreshHeartbeat", daemon=True).start()
        def contracts_loop() -> None:
            while not stop.is_set():
                if contracts.due(time.monotonic()):
                    contracts.execute()
                    publish()
                stop.wait(1.0)

        threading.Thread(target=contracts_loop, name="ContractsRefresh", daemon=True).start()
    else:
        contracts.execute()
        publish()
    last_cleanup = 0.0
    while not stop.is_set():
        _process_requests()
        if time.monotonic() - last_cleanup > 3600:
            _cleanup_requests()
            last_cleanup = time.monotonic()
        now = time.monotonic()
        for job in jobs:
            if job.due(now):
                try:
                    job.execute()
                except Exception:  # noqa: BLE001 - one job's crash must never kill the worker
                    logger.exception("job %s crashed outside its guard", job.name)
                try:
                    publish()
                except Exception:  # noqa: BLE001 - heartbeat must survive a status write failure
                    logger.exception("status publish failed")
                if stop.is_set():
                    break
        if once:
            break
        stop.wait(5.0)
    logger.info("refresh worker stopped")
    return 0


def _configure_logging() -> None:
    """Bounded rotating logs so a long-running worker never grows unbounded."""
    if logging.getLogger().handlers:
        return
    from logging.handlers import RotatingFileHandler

    Path("logs").mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [logging.StreamHandler()]
    try:
        handlers.append(
            RotatingFileHandler("logs/edgefinder_worker.log", maxBytes=10 * 1000 * 1000,
                                backupCount=5, encoding="utf-8"),
        )
    except OSError:
        # Same Windows exclusive-lock guard as api.main: the launcher used
        # to redirect stdout to this path; never fail startup over logging.
        pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
    )


def main(argv: list[str] | None = None) -> int:
    _configure_logging()
    parser = argparse.ArgumentParser(description="EdgeFinder detached refresh worker")
    parser.add_argument("--once", action="store_true", help="Run every due job once and exit")
    args = parser.parse_args(argv)
    stop = threading.Event()

    def _stop(_signum, _frame):
        stop.set()

    for name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        signum = getattr(signal, name, None)
        if signum is not None:
            try:
                signal.signal(signum, _stop)
            except (ValueError, OSError):
                pass
    try:
        descriptor = _claim_worker()
    except RuntimeError as exc:
        logger.error("%s", exc)
        return 1
    try:
        return run(once=args.once, stop=stop)
    finally:
        os.close(descriptor)


if __name__ == "__main__":
    raise SystemExit(main())
