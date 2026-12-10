"""On-demand, bounded and resumable value-profile diagnostic execution.

The request path only freezes a run. All profile work happens here in the ICT
worker, from cached M15 bars, without MT5, replay, training or notifications.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
import time
import uuid
from typing import Any, Callable, Iterator

import config
from services.ict import backfill
from services.ict.value_profile import SymbolProfileConfig, previous_value_session
from services.ict.vp_metrics import summarize_run
from services.ict.vp_observations import _server_utc, build_observation, profile_key
from services.storage.sqlite_store import SQLiteStore


UTC = timezone.utc
_ACTIVE = {"queued", "running"}
_EMPTY_ARM = {"outcome": None, "result_r": None, "trade": None}
_IDEA_BATCH_SIZE = 1000


class RunConflictError(RuntimeError):
    """The store already has a queued or running diagnostic."""


class RunConfigurationError(ValueError):
    """The diagnostic cannot start without valid symbol configuration."""


def _require_symbols_configuration(raw: Any) -> dict:
    try:
        symbols = json.loads(raw or "{}") if isinstance(raw, str) else deepcopy(raw)
    except (TypeError, ValueError, json.JSONDecodeError):
        raise RunConfigurationError("invalid_symbols_config") from None
    if not isinstance(symbols, dict):
        raise RunConfigurationError("invalid_symbols_config")
    if not symbols:
        raise RunConfigurationError("no_symbols_configured")
    return symbols


def _now_iso() -> str:
    return datetime.now(tz=UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _oldest_active(store: SQLiteStore) -> dict | None:
    active = [run for run in store.list_vp_runs(limit=1000) if run.get("status") in _ACTIVE]
    if not active:
        return None
    return min(active, key=lambda run: (str(run.get("created_at") or ""), str(run.get("run_id") or "")))


def _idea_cursor(row: dict) -> tuple[str | None, str]:
    if "_sqlite_detected_at" not in row or "_sqlite_idea_id" not in row:
        raise RuntimeError("idea pagination row is missing its SQLite cursor")
    idea_id = row["_sqlite_idea_id"]
    if not idea_id:
        raise RuntimeError("idea pagination row is missing idea_id")
    detected_at = row["_sqlite_detected_at"]
    return (None if detected_at is None else str(detected_at), str(idea_id))


def _cursor_order(cursor: tuple[str | None, str]) -> tuple[int, str, str]:
    detected_at, idea_id = cursor
    return (0, "", idea_id) if detected_at is None else (1, detected_at, idea_id)


def _iter_source_ideas(store: SQLiteStore, source: str) -> Iterator[dict]:
    """Yield every source row in bounded keyset pages, including null timestamps."""
    batch_size = _IDEA_BATCH_SIZE
    if isinstance(batch_size, bool) or not isinstance(batch_size, int) or batch_size <= 0:
        raise ValueError("idea batch size must be a positive integer")
    cursor: tuple[str | None, str] | None = None
    while True:
        rows = store.list_ideas(
            source=source,
            since=cursor[0] if cursor is not None else None,
            after=cursor,
            limit=batch_size,
            ascending=True,
            include_cursor=True,
        )
        if not rows:
            return
        for row in rows:
            yield row
        next_cursor = _idea_cursor(rows[-1])
        if cursor is not None and _cursor_order(next_cursor) <= _cursor_order(cursor):
            raise RuntimeError("idea pagination cursor did not advance")
        cursor = next_cursor
        if len(rows) < batch_size:
            return


def request_run(
    store: SQLiteStore, *, days: int = 90, sources: tuple[str, ...] = ("live", "replay"),
) -> dict:
    """Freeze population/configuration and enqueue; never compute a profile."""
    active = _oldest_active(store)
    if active is not None:
        raise RunConflictError(f"active value-profile run already exists: {active.get('run_id')}")
    if isinstance(days, bool) or not isinstance(days, int) or days <= 0:
        raise ValueError("days must be a positive integer")
    sources = tuple(dict.fromkeys(sources))
    if not sources or any(source not in {"live", "replay"} for source in sources):
        raise ValueError("sources must contain live and/or replay")
    _require_symbols_configuration(getattr(config, "ICT_VP_SYMBOLS", "{}"))

    cutoff = datetime.now(tz=UTC).replace(microsecond=0)
    cutoff_at = cutoff.isoformat(timespec="seconds").replace("+00:00", "Z")
    since = cutoff - timedelta(days=days)
    offset_for = _offset_for(store)
    idea_ids: set[str] = set()
    for source in sources:
        # Raw detected_at strings mix naive server times and aware suffixes, so
        # SQL text comparison is not an eligibility check for the UTC interval.
        for row in _iter_source_ideas(store, source):
            if not row.get("idea_id"):
                continue
            try:
                detected_utc = _server_utc(row.get("detected_at"), offset_for)
            except (TypeError, ValueError, OverflowError):
                continue
            if since <= detected_utc < cutoff:
                idea_ids.add(str(row["idea_id"]))

    frozen_ids = sorted(idea_ids)
    run = {
        "run_id": f"vp-{uuid.uuid4().hex}",
        "status": "queued",
        "days": days,
        "sources": list(sources),
        "cutoff_at": cutoff_at,
        "idea_ids": frozen_ids,
        "total": len(frozen_ids),
        "processed": 0,
        "included": 0,
        "excluded": 0,
        "failed": 0,
        "current_idea_id": None,
        "heartbeat_at": None,
        "started_at": None,
        "completed_at": None,
        "summary": None,
        "error": None,
        "config": {
            "symbols": deepcopy(getattr(config, "ICT_VP_SYMBOLS", "{}")),
            "min_coverage": getattr(config, "ICT_VP_MIN_COVERAGE", 0.90),
            "max_bins": getattr(config, "ICT_VP_MAX_BINS", 512),
        },
    }
    try:
        return store.create_vp_run(run)
    except RuntimeError as exc:
        raise RunConflictError(str(exc)) from exc


def _configuration(run: dict) -> tuple[dict, float, int]:
    configuration = run.get("config") or {}
    raw_symbols = configuration.get("symbols", "{}")
    if isinstance(raw_symbols, str):
        symbols = json.loads(raw_symbols or "{}")
    else:
        symbols = deepcopy(raw_symbols)
    if not isinstance(symbols, dict):
        raise ValueError("ICT_VP_SYMBOLS must be a JSON object")
    min_coverage = float(configuration.get("min_coverage", 0.90))
    max_bins = configuration.get("max_bins", 512)
    if not math.isfinite(min_coverage) or not 0.0 <= min_coverage <= 1.0:
        raise ValueError("ICT_VP_MIN_COVERAGE must be between 0 and 1")
    if isinstance(max_bins, bool) or not isinstance(max_bins, int) or max_bins <= 0:
        raise ValueError("ICT_VP_MAX_BINS must be a positive integer")
    return symbols, min_coverage, max_bins


def _symbol_config(symbols: dict, idea: dict) -> SymbolProfileConfig | None:
    broker = idea.get("symbol")
    canonical = idea.get("canonical_symbol") or broker
    raw = symbols.get(broker, symbols.get(canonical))
    if raw is None:
        return None
    if not isinstance(raw, dict):
        return SymbolProfileConfig(price_step=None)  # type: ignore[arg-type]
    return SymbolProfileConfig(
        price_step=raw.get("price_step"),
        expected_m15_bars=raw.get("expected_m15_bars", 96),
    )


def _bars_limit() -> int:
    """Bound the per-symbol M15 cache read by the retention window (perf only)."""
    try:
        keep = int(getattr(config, "ICT_VP_BARS_KEEP", 10000))
    except (TypeError, ValueError):
        keep = 10000
    return max(2000, min(100000, keep))


def _offset_for(store: SQLiteStore):
    status = store.get_value("ict_worker_status", {}) or {}
    try:
        live_offset = float(status.get("server_utc_offset_hours"))
    except (TypeError, ValueError):
        live_offset = float(config.MT5_SERVER_UTC_OFFSET_HOURS)
    return backfill.offset_rule(live_offset)


def _all_observations(store: SQLiteStore, run: dict) -> list[dict]:
    return store.list_vp_observations(
        run["run_id"], limit=max(1, int(run.get("total") or 0), len(run.get("idea_ids") or [])),
    )


def _counts(observations: list[dict]) -> dict:
    return {
        "processed": len(observations),
        "included": sum(row.get("status") == "included" for row in observations),
        "excluded": sum(row.get("status") == "excluded" for row in observations),
        "failed": sum(row.get("exclusion_reason") == "processing_error" for row in observations),
    }


def _profile_identity(idea: dict, symbol_config: SymbolProfileConfig | None, offset_for) -> str | None:
    if symbol_config is None:
        return None
    try:
        detected_at = datetime.fromisoformat(str(idea.get("detected_at")).replace("Z", "+00:00"))
        session = previous_value_session(detected_at, idea.get("timeframe"), offset_for)
        return profile_key(idea, session, symbol_config)
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
        # The observation builder owns the stable invalid_idea/config exclusion.
        return None


def _cached_profile(
    store: SQLiteStore, idea: dict, symbol_config: SymbolProfileConfig | None,
    offset_for, profiles: dict[str, dict], *, min_coverage: float, max_bins: int,
) -> dict | None:
    identity = _profile_identity(idea, symbol_config, offset_for)
    if identity is None:
        return None
    if identity not in profiles:
        found = store.find_vp_profile(identity)
        if found is not None:
            try:
                usable = float(found.get("coverage", 0.0)) >= min_coverage and len(found.get("bins") or []) <= max_bins
            except (TypeError, ValueError, OverflowError):
                usable = False
            if usable:
                profiles[identity] = found
    return profiles.get(identity)


def _processing_error(run: dict, idea_id: str, idea: dict | None) -> dict:
    idea = idea if isinstance(idea, dict) else {"idea_id": idea_id}
    canonical = json.dumps(idea, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return {
        "run_id": run["run_id"],
        "idea_id": idea_id,
        "source": idea.get("source"),
        "symbol": idea.get("symbol"),
        "canonical_symbol": idea.get("canonical_symbol") or idea.get("symbol"),
        "timeframe": idea.get("timeframe"),
        "direction": idea.get("direction"),
        "detected_at": idea.get("detected_at"),
        "status": "excluded",
        "exclusion_reason": "processing_error",
        "profile_id": None,
        "profile": None,
        "diagnostics": None,
        "idea_hash": hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        "outcomes": {"m5": dict(_EMPTY_ARM), "limit": dict(_EMPTY_ARM)},
    }


def run_chunk(
    store: SQLiteStore, *, max_seconds: float = 2.0,
    clock: Callable[[], float] = time.monotonic,
) -> dict | None:
    """Resume the oldest active run, stopping cooperatively between idea units."""
    run = _oldest_active(store)
    if run is None:
        return None
    run_id = run["run_id"]
    try:
        budget = float(max_seconds)
        if not math.isfinite(budget) or budget < 0:
            raise ValueError("max_seconds must be a finite non-negative number")
        started = clock()
        if run.get("status") == "queued":
            store.update_vp_run(run_id, {
                "status": "running", "started_at": _now_iso(), "heartbeat_at": _now_iso(),
            })
            run = store.get_vp_run(run_id)

        observations = _all_observations(store, run)
        persisted_ids = {row.get("idea_id") for row in observations}
        pending = [idea_id for idea_id in run.get("idea_ids") or [] if idea_id not in persisted_ids]
        symbols, min_coverage, max_bins = _configuration(run)
        offset_for = _offset_for(store)
        bars_by_symbol: dict[str, list[dict]] = {}
        profiles: dict[str, dict] = {}
        next_index = 0

        while next_index < len(pending):
            if clock() - started >= budget:
                break
            idea_id = pending[next_index]
            next_index += 1
            idea = None
            try:
                idea = store.get_idea(idea_id)
                if not isinstance(idea, dict):
                    raise ValueError("frozen idea no longer exists")
                symbol_config = _symbol_config(symbols, idea)
                symbol = str(idea.get("symbol") or "")
                if symbol and symbol not in bars_by_symbol:
                    bars_by_symbol[symbol] = store.list_bars(symbol, "M15", limit=_bars_limit())
                cached = _cached_profile(
                    store, idea, symbol_config, offset_for, profiles,
                    min_coverage=min_coverage, max_bins=max_bins,
                )
                observation = build_observation(
                    run, idea, bars_by_symbol.get(symbol, []),
                    symbol_config=symbol_config, offset_for=offset_for,
                    persisted_profile=cached,
                    min_coverage=min_coverage, max_bins=max_bins,
                )
                if not isinstance(observation, dict):
                    raise TypeError("observation builder returned a non-dictionary")
            except Exception:  # noqa: BLE001 - one bad item must not discard the cohort
                observation = _processing_error(run, idea_id, idea)

            if observation.get("status") == "included" and observation.get("profile_id"):
                profiles[observation["profile_id"]] = observation["profile"]
            observations.append(observation)
            store.save_vp_observation(
                observation.get("profile"), observation,
                {
                    "status": "running", **_counts(observations),
                    "current_idea_id": idea_id, "heartbeat_at": _now_iso(),
                },
            )

        remaining = pending[next_index:]
        partial = summarize_run(observations, final=False)
        store.update_vp_run(run_id, {
            "status": "running", **_counts(observations),
            "current_idea_id": remaining[0] if remaining else None,
            "heartbeat_at": _now_iso(), "summary": partial,
        })
        run = store.get_vp_run(run_id)
        if remaining:
            return run

        # Final bootstrap is a separate budgeted unit. If this check fails, the
        # next chunk sees all observations persisted and only finalizes.
        if clock() - started >= budget:
            return run
        final = summarize_run(observations, final=True)
        counts = _counts(observations)
        store.update_vp_run(run_id, {
            "status": "completed_with_errors" if counts["failed"] else "completed",
            **counts, "current_idea_id": None, "heartbeat_at": _now_iso(),
            "completed_at": _now_iso(), "summary": final, "error": None,
        })
        store.prune_vp_runs(keep=20)
        return store.get_vp_run(run_id)
    except Exception as exc:  # noqa: BLE001 - fatal run state must survive the worker
        store.update_vp_run(run_id, {
            "status": "failed", "current_idea_id": None,
            "heartbeat_at": _now_iso(), "completed_at": _now_iso(),
            "error": str(exc)[:1000],
        })
        store.prune_vp_runs(keep=20)
        return store.get_vp_run(run_id)
