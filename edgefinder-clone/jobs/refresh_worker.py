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
    from api.top_setup_universe import _SYNTHETIC_CURRENCY_INDEXES
    scores = 0
    # The seven synthetic currency indices have an Asset Scorecard (and so a
    # score history) of their own; the one writer covers them too.
    for symbol in [asset["symbol"] for asset in ASSETS] + list(_SYNTHETIC_CURRENCY_INDEXES):
        try:
            persist_daily._persist_score(symbol)
            scores += 1
        except Exception:
            logger.exception("score persistence failed: %s", symbol)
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
_LAST_FULL_SWEEP_PATH = Path(config.STORE_DIR) / "releases_last_full_sweep.txt"
_LAST_REGIONAL_SWEEP_PATH = Path(config.STORE_DIR) / "releases_last_full_sweep_regional.txt"


def _last_full_sweep_at() -> datetime | None:
    """When the last full US sweep completed, or None if never."""
    try:
        raw = _LAST_FULL_SWEEP_PATH.read_text(encoding="utf-8").strip()
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return stamp
    except (OSError, ValueError):
        return None


def _record_full_sweep_at(when: datetime) -> None:
    """Persist the full-sweep timestamp atomically."""
    try:
        _LAST_FULL_SWEEP_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _LAST_FULL_SWEEP_PATH.with_suffix(".tmp")
        tmp.write_text(when.isoformat(), encoding="utf-8")
        os.replace(tmp, _LAST_FULL_SWEEP_PATH)
    except OSError as exc:
        logger.warning("could not record full sweep time: %s", exc)


def _last_regional_sweep_at() -> datetime | None:
    """When the last regional full sweep completed, or None if never."""
    try:
        raw = _LAST_REGIONAL_SWEEP_PATH.read_text(encoding="utf-8").strip()
        if not raw:
            return None
        stamp = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
        return stamp
    except (OSError, ValueError):
        return None


def _record_regional_sweep_at(when: datetime) -> None:
    """Persist the regional full-sweep timestamp atomically."""
    try:
        _LAST_REGIONAL_SWEEP_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = _LAST_REGIONAL_SWEEP_PATH.with_suffix(".tmp")
        tmp.write_text(when.isoformat(), encoding="utf-8")
        os.replace(tmp, _LAST_REGIONAL_SWEEP_PATH)
    except OSError as exc:
        logger.warning("could not record regional sweep time: %s", exc)


def _releases_in_pursuit_window() -> list[str]:
    """Back-compat shim: keys within ±pursuit-window (or all if store empty)."""
    keys, _reason = _releases_needing_refresh(datetime.now(tz=UTC))
    # Preserve old contract for any external caller: return pursuit-like subset
    # when possible, but the worker itself now uses _releases_needing_refresh directly.
    return keys


def _releases_needing_refresh(now: datetime) -> tuple[list[str], str]:
    """Decide which investing.com keys need a refresh right now.

    Returns (keys, reason) where reason ∈
      pursuit | post_due_retry | stale | full_sweep | maintenance

    Four signals are unioned (deduplicated, order-preserving):
      a) pursuit:       scheduled release within ±PURSUIT_WINDOW
      b) post_due_retry: scheduled but overdue with actual=None within POST_DUE_RETRY
      c) stale:         file updated_at older than STALENESS_DAYS (or missing)
      d) full_sweep:    guaranteed full US sweep every FULL_SWEEP_HOURS

    If none fires, falls back to PROBE_KEYS (maintenance) — preserving the
    previous low-cost cadence when the store is fully current.
    """
    from providers import investing_calendar

    pursuit_window = float(getattr(config, "RELEASES_PURSUIT_WINDOW_HOURS", 6))
    post_due_hours = float(getattr(config, "RELEASES_POST_DUE_RETRY_HOURS", 72))
    staleness_days = float(getattr(config, "RELEASES_STALENESS_DAYS", 4))
    full_sweep_hours = float(getattr(config, "RELEASES_FULL_SWEEP_HOURS", 24))

    all_keys = list(getattr(investing_calendar, "EVENT_IDS", {}).keys())

    # Full-sweep guarantee: if never swept or overdue, return all immediately.
    last_full = _last_full_sweep_at()
    if last_full is None or (now - last_full).total_seconds() >= full_sweep_hours * 3600:
        # Only trigger full sweep if store is not empty (known); on first boot
        # the stale/pursuit paths already return all via known==False.
        # We check staleness to avoid sweeping an already-fresh store on every restart.
        # If last_full is None the store has never had a full sweep — do it.
        if last_full is None:
            return all_keys, "full_sweep"
        # Verify store has some history before forcing sweep; otherwise stale handles it.
        has_any = False
        for k in all_keys:
            try:
                if investing_calendar.load_releases(k) is not None:
                    has_any = True
                    break
            except Exception:
                continue
        if has_any:
            return all_keys, "full_sweep"

    pursuit: list[str] = []
    post_due: list[str] = []
    stale: list[str] = []
    known = False

    for key in all_keys:
        try:
            rows = investing_calendar.select_releases(key, published=False)
        except Exception:  # noqa: BLE001 - one unreadable key must not block the sweep
            continue
        if rows:
            known = True

        # a) pursuit: within ±window
        for row in rows:
            try:
                when = datetime.fromisoformat(str(row.get("occurrence_time")).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
            except (ValueError, TypeError):
                continue
            if abs((when - now).total_seconds()) <= pursuit_window * 3600:
                pursuit.append(key)
                break

        # b) post-due retry: overdue scheduled row with actual=None still within retry window
        for row in rows:
            if row.get("actual") is not None:
                continue
            try:
                when = datetime.fromisoformat(str(row.get("occurrence_time")).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
            except (ValueError, TypeError):
                continue
            delta_hours = (now - when).total_seconds() / 3600
            if 0 < delta_hours <= post_due_hours:
                post_due.append(key)
                break

        # c) stale: file not updated within STALENESS_DAYS
        try:
            payload = investing_calendar.load_releases(key)
        except Exception:
            payload = None
        if payload is None or not payload.get("updated_at"):
            stale.append(key)
        else:
            try:
                updated = datetime.fromisoformat(str(payload["updated_at"]).replace("Z", "+00:00"))
                if updated.tzinfo is None:
                    updated = updated.replace(tzinfo=UTC)
                age_days = (now - updated).total_seconds() / 86400
                if age_days > staleness_days:
                    stale.append(key)
            except (ValueError, TypeError):
                stale.append(key)

    if not known:
        return all_keys, "full_sweep"

    # Union in priority order: pursuit > post_due > stale (deduplicated)
    seen: set[str] = set()
    ordered: list[str] = []
    reason = "maintenance"
    for bucket, bucket_reason in ((pursuit, "pursuit"), (post_due, "post_due_retry"), (stale, "stale")):
        for k in bucket:
            if k not in seen:
                seen.add(k)
                ordered.append(k)
                if reason == "maintenance":
                    reason = bucket_reason

    if ordered:
        return ordered, reason

    # Nothing stale/pursuit/post-due → maintenance probes
    return list(_RELEASES_PROBE_KEYS), "maintenance"


def _releases() -> Any:
    """Refresh investing.com releases with liveness guarantees.

    Four signals (pursuit, post-due retry, staleness, full sweep) are unioned
    so a missed ±6h window can never deadlock a key. A guaranteed full sweep
    every FULL_SWEEP_HOURS ensures every US indicator is refreshed at least
    once per day even if the other signals somehow miss it. Failures raise
    so the job records last_error instead of ok:0 silently.
    """
    from jobs import persist_releases
    from providers import investing_calendar

    now = datetime.now(tz=UTC)
    keys, reason = _releases_needing_refresh(now)
    summary = investing_calendar.update_releases(keys=keys)
    # Enrich log with reason/keys for observability; _append_job_log is tolerant to extra keys.
    try:
        persist_releases._append_job_log({**summary, "reason": reason, "keys": keys})
    except Exception:
        persist_releases._append_job_log(summary)
    result = {k: summary.get(k) for k in ("ok", "failed", "requested")}
    result["mode"] = reason
    result["keys"] = keys
    if reason == "full_sweep" and summary.get("ok", 0) > 0:
        _record_full_sweep_at(now)
    if summary.get("requested") and not summary.get("ok"):
        raise RuntimeError(f"releases refresh failed: {summary.get('failed')}/{summary.get('requested')} failed")
    # Structured log for alerting/monitoring
    logger.info("releases refresh reason=%s keys=%s ok=%s failed=%s requested=%s",
                reason, keys, summary.get("ok"), summary.get("failed"), summary.get("requested"))
    return result


def _regional_releases_needing_refresh(now: datetime) -> tuple[list[str], str]:
    """Regional keys with a scheduled row about to print or overdue without actual.

    The US sweep's pursuit/post_due_retry criteria (both scan the unpublished
    rows), with a 7-day retry window instead of 72h: a regional release can stay
    unpublished far longer after its date (the CN rows were 95h overdue), and a
    3-day window left them permanently outside the sweep.
    """
    from providers import investing_calendar

    pursuit_window = float(getattr(config, "RELEASES_PURSUIT_WINDOW_HOURS", 6))
    retry_hours = float(getattr(config, "RELEASES_REGIONAL_POST_DUE_RETRY_HOURS", 168))
    pursuit: list[str] = []
    post_due: list[str] = []
    for key, spec in investing_calendar.all_indicator_specs().items():
        if spec.get("region", "US") == "US":
            continue
        try:
            rows = investing_calendar.select_releases(key, published=False)
        except Exception:  # noqa: BLE001 - one unreadable key must not block the sweep
            continue
        for row in rows:
            try:
                when = datetime.fromisoformat(str(row.get("occurrence_time")).replace("Z", "+00:00"))
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
            except (ValueError, TypeError):
                continue
            delta_hours = (now - when).total_seconds() / 3600
            if abs(delta_hours) <= pursuit_window:
                pursuit.append(key)
                break
            if 0 < delta_hours <= retry_hours:
                post_due.append(key)
                break
    if pursuit:
        return list(dict.fromkeys(pursuit + post_due)), "pursuit"
    if post_due:
        return post_due, "post_due_retry"
    return [], "maintenance"


def _regional_releases() -> Any:
    """Regional heatmap releases — weekly full sweep, 2h due-row retries.

    Runs every cycle like the US ``releases`` job (2h cadence). The full sweep
    over the 64 region-prefixed keys (AU/CN/EU/JP/UK/NZ/CA/CH) stays weekly on
    its own clock file (releases_last_full_sweep_regional.txt); between sweeps
    the job refreshes only the keys whose scheduled rows are due or overdue
    without their actual (pursuit/post_due_retry, 7-day window) — the criterion
    that used to run every 168h, which left a regional release 7 to 14 days
    stale (D-55). Same batch caps (4 / 8s) and the global 80/min throttle, so
    US daily (14 keys) and regional never starve each other and never burst the
    anti-bot gate. A full sweep failure raises so the job records last_error.
    """
    from jobs import persist_releases
    from providers import investing_calendar

    now = datetime.now(tz=UTC)
    regional_hours = float(getattr(config, "RELEASES_REGIONAL_FULL_SWEEP_HOURS", 168))
    last_regional = _last_regional_sweep_at()
    sweep_due = last_regional is None or (now - last_regional).total_seconds() >= regional_hours * 3600

    regional_keys = [k for k, spec in investing_calendar.all_indicator_specs().items() if spec.get("region", "US") != "US"]
    if not regional_keys:
        return {"skipped": "no regional keys mapped"}

    if sweep_due:
        keys, mode = regional_keys, "regional_full_sweep"
    else:
        keys, mode = _regional_releases_needing_refresh(now)
        if not keys:
            age_h = (now - last_regional).total_seconds() / 3600
            return {"skipped": f"regional sweep due in {regional_hours - age_h:.1f}h; no due row without actual",
                    "last_regional_sweep_at": last_regional.isoformat()}

    summary = investing_calendar.update_releases(keys=keys, batch_size=4, batch_pause_seconds=8.0)
    try:
        persist_releases._append_job_log({**summary, "reason": mode, "keys": keys})
    except Exception:
        persist_releases._append_job_log(summary)
    result: dict[str, Any] = {k: summary.get(k) for k in ("ok", "failed", "requested")}
    result["mode"] = mode
    result["keys"] = keys
    if mode == "regional_full_sweep" and summary.get("ok", 0) > 0:
        _record_regional_sweep_at(now)
    if summary.get("requested") and not summary.get("ok"):
        raise RuntimeError(f"regional releases sweep failed: {summary.get('failed')}/{summary.get('requested')} failed")
    logger.info("regional releases %s ok=%s failed=%s requested=%s", mode, summary.get("ok"), summary.get("failed"), summary.get("requested"))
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


def _smc_intraday_bars() -> Any:
    """SMC/ICT bar feed (Phase 8): M15/H1/H4 sweep over INTRA_DAY_SYMBOLS."""
    from jobs import smc_feeder

    if not config.INTRA_DAY_ENABLED and config.EF_SMC_MODE != "fixture":
        return {"skipped": "intraday feed disabled"}
    return smc_feeder.sweep()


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
        # SMC/ICT structure canvas (Phase 8): M15/H1/H4 for the SMC allowlist.
        Job("smc-bars", config.INTRA_DAY_REFRESH_HOURS * 3600, _smc_intraday_bars,
            enabled=config.INTRA_DAY_ENABLED or config.EF_SMC_MODE == "fixture",
            deadline_seconds=1800),
        Job("options-pcr", 6 * 3600, _options_pcr, deadline_seconds=1200),
        Job("scenario-deep-bars", 24 * 3600, _scenario_deep_bars, enabled=config.PERSIST_WARMUP_ON_STARTUP,
            deadline_seconds=3600),
        Job("scenario-vix", 24 * 3600, _scenario_vix, enabled=bool(config.FRED_API_KEY), deadline_seconds=600),
        # Releases: at most 2h cadence; pursuit/maintenance decided per cycle from the store.
        Job("releases", min(config.RELEASES_REFRESH_HOURS * 3600, 2 * 3600), _releases, enabled=config.RELEASES_REFRESH_ON_STARTUP, deadline_seconds=3600),
        # Regional releases: 2h cadence like the US sweep. The full sweep over the
        # 64 non-US heatmap keys (AU/CN/EU/JP/UK/NZ/CA/CH) stays weekly on its own
        # clock file (releases_last_full_sweep_regional.txt); between sweeps the job
        # refreshes only the keys with a due row missing its actual. Same batch caps
        # (4/8s) and shared 80/min throttle as the US daily sweep — never burst,
        # never starves US.
        Job("regional-releases", 2 * 3600, _regional_releases, enabled=config.RELEASES_REFRESH_ON_STARTUP, deadline_seconds=5400),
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
