"""ICT / SMC alert worker — a separate process that never touches MT5.

Data flow (§6.2):

    Dash worker (MT5 owner) --GET_RATES/GET_TICKS via bridge--> this process
    EdgeFinder contracts (shared-contracts/*.json)          --> context/universe
    this process --> SQLite (zones, setups, ideas, alerts, health) --> Dash API / UI
                 --> desktop notifications (Windows toast + sound)

Guarantees:

* zero execution surface — it only ever submits read-only commands;
* structure is computed on **closed** bars; the idea lifecycle on closed M5 bars;
* one idea per trade, followed until its outcome (``services.ict.ideas``); only idea
  transitions can notify, and only for ideas worth it (``services.ict.idea_tracker``);
* MSS/sweep events are recorded for the feed and never notify;
* nothing derived from ``fixture`` or ``stale`` contract data.

Run with ``py -m services.ict.alert_worker``.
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
from typing import Any, Optional

import config
from services.data_storage import DataStorage
from services.ict import calibration, engine
from services.context.market_context import market_context, state_code
from copy import deepcopy
from services.ict.idea_tracker import IdeaTracker
from services.ict.notifier import IctNotifier
from services.ict import pairlist, vp_runner
from services.ict.protections import ProtectionManager
from services.ict import watermark as watermark_mod
from services.ict.sessions import classify_row as classify_watermark_row
from services.instrument_identity import canonical_symbol, resolve_broker_symbols
from services.operational_bridge import OperationalBridge
from services.storage.sqlite_store import SQLiteStore, get_store
from services.trade_enrichment import killzone_label, parse_time, naive, server_now as server_now_from_offset

logger = logging.getLogger("ict_alert_worker")
UTC = timezone.utc


def retention_days() -> int:
    """Validated ICT_RETENTION_DAYS: an int >= 1, else ERROR + fallback 7.

    0 must never silently become a long retention (the old ``or 90`` bug):
    the operator's 7-day decision (alerts/commands_audit/JSONL only) is the
    fallback, and a misconfiguration stays visible in the log. Reads the raw
    env value first so an invalid .env entry is reported here even though
    config.py itself falls back defensively at import time.
    """
    raw = os.getenv("ICT_RETENTION_DAYS", getattr(config, "ICT_RETENTION_DAYS", 7))
    try:
        days = int(raw)
    except (TypeError, ValueError):
        logger.error("ICT_RETENTION_DAYS=%r is not an integer; falling back to 7 days", raw)
        return 7
    if days < 1:
        logger.error("ICT_RETENTION_DAYS=%r is < 1; falling back to 7 days", raw)
        return 7
    return days

TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
SEVERITY = {"SWEEP_DETECTED": "info", "MSS_CONFIRMED": "info", "KILLZONE_OPEN": "info"}
RETRAIN_SECONDS = 24 * 3600
# A contract generated a few seconds in the future can be clock skew; a large
# future timestamp is not a freshness signal and must not become "fresh".
CONTRACT_FUTURE_TOLERANCE_SECONDS = 120.0
MARKET_ALERT_KINDS = {"SWEEP_DETECTED", "MSS_CONFIRMED", "DST_SIGNAL", "DST_TRADE_CLOSED"}


def build_dst_board_snapshot(timeframe: str, records: dict[str, dict]) -> dict:
    """Compact per-asset DEMA Supertrend snapshot for the UI board.

    ``records`` maps symbol -> raw ``latest_signal`` output. Assets whose
    indicators are not ready (few bars) are dropped, never fatal. One kv
    write per worker cycle keeps the API read-only and bridge-free.
    """
    symbols: dict[str, dict] = {}
    for sym, rec in records.items():
        if not isinstance(rec, dict) or not rec.get("ready"):
            continue
        symbols[sym] = {
            "time": rec.get("time"),
            "close": rec.get("close"),
            "trend": rec.get("trend"),
            "above_dema": rec.get("above_dema"),
            "dema": rec.get("dema"),
            "supertrend_line": rec.get("supertrend_line"),
            "entry_armed": rec.get("entry_armed"),
            "flipped_on_last_bar": rec.get("flipped_on_last_bar"),
            "stale": rec.get("stale", False),
            "plan": rec.get("plan"),
        }
    return {
        "updated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "timeframe": timeframe,
        "symbols": symbols,
    }


def _next_close_delay(seconds: int, offset_hours: float, now: Optional[float] = None) -> float:
    """Seconds until the next bar of ``seconds`` closes on the server clock, plus a 10 s grace."""
    now = time.time() if now is None else now
    server_ts = now + offset_hours * 3600
    return max(30.0, seconds - (server_ts % seconds) + 10)


class ContractReader:
    """Read-only access to the EdgeFinder contracts with freshness checks."""

    def __init__(self, directory: Path, max_age_seconds: float):
        self.directory = Path(directory)
        self.max_age = max_age_seconds

    def _load(self, name: str) -> Optional[dict[str, Any]]:
        path = self.directory / name
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if not isinstance(payload, dict):
            return None
        if payload.get("schema_version") != 1:
            logger.warning("contract %s has unexpected schema_version %r — refusing", name, payload.get("schema_version"))
            return None
        return payload

    @staticmethod
    def _age(payload: dict[str, Any]) -> Optional[float]:
        generated = parse_time(payload.get("generated_at"))
        if generated is None:
            return None
        if generated.tzinfo is None:
            generated = generated.replace(tzinfo=UTC)
        age = (datetime.now(tz=UTC) - generated).total_seconds()
        return None if age < -CONTRACT_FUTURE_TOLERANCE_SECONDS else age

    def universe(self) -> list[str]:
        payload = self._load("universe.v1.json")
        if not payload or payload.get("status") not in {"live", "delayed"}:
            return []
        age = self._age(payload)
        if age is None or age > self.max_age:
            logger.warning("universe contract stale (age %s) — refusing", age)
            return []
        return [str(item.get("symbol")).upper() for item in payload.get("items", []) if item.get("symbol")]

    def context(self) -> dict[str, Any]:
        # E0: filter by per-score quality, not just top-level status.
        # A stale/mislabeled live-with-fixture-scores contract must not feed ICT.
        payload = self._load("context.v1.json")
        if not payload:
            return {"status": "unavailable", "scores": {}, "events": []}
        age = self._age(payload)
        status = payload.get("status", "unknown")
        if status not in {"live", "delayed", "mixed"} or age is None or age > self.max_age:
            stale_label = "stale" if status in {"live", "delayed", "mixed"} else status
            return {"status": stale_label, "scores": {}, "events": [], "age_seconds": age}
        raw_scores = payload.get("scores", []) or []
        live_scores = {str(s.get("symbol")).upper(): s for s in raw_scores
                       if s.get("symbol") and str(s.get("quality") or "live").lower() in {"live", "delayed"}}
        suppressed = len(raw_scores) - len(live_scores)
        if not live_scores:
            return {"status": "fixture", "scores": {}, "events": [], "age_seconds": age,
                    "suppressed_fixture": suppressed}
        effective = "mixed" if suppressed else ("live" if status == "mixed" and not suppressed else status)
        if effective == "mixed" and not suppressed:
            effective = "live"
        return {"status": effective, "scores": live_scores, "events": payload.get("high_impact_events", []),
                "age_seconds": age, "suppressed_fixture": suppressed}


def relevant_currencies(canonical: str) -> Optional[set[str]]:
    """F14: moedas que movem o ativo (blackout de noticia sem over-suppression).

    FX de 6 letras -> as duas moedas. Indices/commodities/crypto -> moeda(s)
    da regiao driver. Fallback {"USD"} (nunca None = qualquer evento).
    """
    sym = str(canonical or "").upper().split(".")[0].split("-")[0].rstrip("M")
    if len(sym) == 6 and sym.isalpha():
        return {sym[:3], sym[3:6]}
    rules = (
        (("XAU", "GOLD", "XAG", "SILVER", "OIL", "BRENT", "WTI", "USOIL", "UKOIL", "NGAS", "GAS"), {"USD"}),
        (("US30", "US500", "SPX", "NAS100", "USTEC", "DJ30", "SP500", "VIX", "BTC", "ETH"), {"USD"}),
        (("GER", "DE40", "DAX", "EU50", "STOXX", "CAC", "EUR"), {"EUR", "USD"}),
        (("UK100", "FTSE", "GBP"), {"GBP", "USD"}),
        (("JP225", "NIKKEI", "JPY"), {"JPY", "USD"}),
        (("AUD",), {"AUD", "USD"}),
        (("NZD",), {"NZD", "USD"}),
        (("CAD",), {"CAD", "USD"}),
        (("CHF",), {"CHF", "USD"}),
    )
    for keys, currs in rules:
        if any(k in sym for k in keys):
            return set(currs)
    return {"USD"}


def minutes_to_next_event(events: list[dict[str, Any]], currencies: Optional[set[str]] = None, now: Optional[datetime] = None,
                          after_min: float = 30) -> Optional[int]:
    """Minutes to the next relevant event (negative = recent past).

    ``after_min`` keeps the blackout symmetric: an event up to ``after_min``
    minutes in the past still counts, so setups are suppressed both before
    and after high-impact releases.
    """
    now = now or datetime.now(tz=UTC)
    best: Optional[float] = None
    for event in events:
        if currencies and str(event.get("currency") or "").upper() not in currencies:
            continue
        when = parse_time(event.get("scheduled_at"))
        if when is None:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        delta = (when - now).total_seconds() / 60.0
        if -after_min <= delta and (best is None or delta < best):
            best = delta
    return int(best) if best is not None else None


def train_models(store: SQLiteStore) -> dict[str, Any]:
    """Fit operational models on live only; retain replay research separately."""
    live = store.ideas_for_training(sources=("live",))
    replay = store.ideas_for_training(sources=("replay",))
    models = {"limit": calibration.train(live, kind="limit"),
              "m5": calibration.train([r for r in live if r.get("outcome")], kind="m5")}
    descriptive = {"source": "replay", "descriptive": True, "n": len(replay), "ship": False, "gate_ready": False}
    for kind in ("limit", "m5"):
        rows = replay if kind == "limit" else [r for r in replay if r.get("outcome")]
        # Keep validation/group metrics useful to tester without letting even a
        # statistically strong replay model become an operational candidate.
        descriptive[kind] = {**calibration.train(rows, kind=kind), "source": "replay",
                             "descriptive": True, "ship": False, "gate_ready": False}
    models["replay"] = descriptive
    store.set_value("ict_calibration_models", models)
    logger.info("calibration: limit n=%s ship=%s (%s) · m5 n=%s ship=%s", models["limit"]["n"], models["limit"]["ship"],
                models["limit"].get("reason") or (models["limit"].get("validation") or {}).get("skill"), models["m5"]["n"], models["m5"]["ship"])
    return models


class IctAlertWorker:
    def __init__(self, bridge: Optional[OperationalBridge] = None, store: Optional[SQLiteStore] = None, storage: Optional[DataStorage] = None,
                 notifier: Optional[Any] = None, contracts: Optional[ContractReader] = None):
        self.bridge = bridge or OperationalBridge(config.OPERATIONAL_BRIDGE_DIR)
        self.store = store or get_store()
        self.storage = storage or DataStorage()
        self.notifier = notifier or IctNotifier()
        self.contracts = contracts or ContractReader(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS)
        self.timeframes = [tf for tf in config.ICT_TIMEFRAMES if tf in TIMEFRAME_SECONDS] or ["H4", "H1", "M15"]
        self.htf = config.ICT_HTF_TIMEFRAME if config.ICT_HTF_TIMEFRAME in self.timeframes else self.timeframes[0]
        self.engine_config = dict(getattr(config, "ICT_ENGINE_CONFIG", {}) or {})
        self.mapping: dict[str, dict[str, Any]] = {}       # canonical -> resolution
        self.symbols: dict[str, str] = {}                  # broker symbol -> canonical
        self.next_structure_run: dict[tuple[str, str], float] = {}
        self.next_m5_run: dict[str, float] = {}
        self.m5_backoff: dict[str, float] = {}
        self.m5_seeded: set[str] = set()
        self.seen: dict[tuple[str, str], dict[str, Any]] = {}   # (symbol, tf) -> {event_times, sweep_times, initialized}
        self.last_killzone: Optional[str] = None
        self._killzone_initialized = False
        # Feed records and desktop-delivery receipts survive a worker restart.
        # A plain in-memory set would replay a boundary after every restart.
        saved_killzone_events = self.store.get_value("ict_killzone_schedule_events", {}) or {}
        self._killzone_events: dict[str, dict[str, Any]] = (
            saved_killzone_events if isinstance(saved_killzone_events, dict) else {}
        )
        self.last_assets_at = 0.0
        self.last_tick_poll = 0.0
        self.last_train_at = 0.0
        self.errors: list[str] = []
        self.cycles = 0
        self.stats = {"alerts": 0, "zones": 0, "setups": 0}
        self.context_states: dict[str, dict[str, str]] = {}   # symbol -> {tf: state_code}
        self.server_offset_hours: Optional[float] = None   # tick-derived broker offset (single source)
        self.universe_error: Optional[str] = None
        self.universe_desired_count = 0
        self.universe_catalog_count = 0
        self.universe_unresolved: list[str] = []
        # Stall watchdog: heartbeat alone is not market progress.  These timestamps
        # are updated only by a successfully resolved universe, non-empty bar
        # data/ticks, or an actual market alert.  The persisted fields survive a
        # restart so the operator is told about a long-running outage.
        self.started_at = time.time()
        self._stall_last_progress_at = self.started_at
        self._stall_last_market_alert_at = self.started_at
        self._stall_last_stall_alert_at = 0.0
        self._stall_episode_key = ""
        self._stall_active = False
        self._stall_last_reason = ""
        self._stall_last_message = ""
        self._load_stall_state()
        self.prot_mgr = ProtectionManager(self.store)
        self.tracker = IdeaTracker(self.store, self.notifier, self._record_idea_alert, protections=self.prot_mgr,
                                   commit_event=self._commit_idea_event)
        # Watermark cache (symbol, tf) -> payload: last_attempt/last_success /
        # last_closed_bar. Seeded from the store once; every record merges.
        self._watermarks: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            for row in self.store.list_watermarks():
                self._watermarks[(str(row.get('symbol')), str(row.get('timeframe')).upper())] = dict(row)
        except Exception:  # noqa: BLE001 - watermark is diagnostic, never fatal
            pass

    def _record_watermark(self, symbol: str, timeframe: str, **fields: Any) -> None:
        """Merge-and-persist one watermark row (never raises)."""
        try:
            key = (str(symbol), str(timeframe or '').upper())
            prior = dict(self._watermarks.get(key) or {})
            merged = watermark_mod.payload(key[0], key[1],
                                           last_attempt=fields.get('last_attempt', prior.get('last_attempt')),
                                           last_success=fields.get('last_success', prior.get('last_success')),
                                           last_closed_bar=fields.get('last_closed_bar', prior.get('last_closed_bar')),
                                           ok=fields.get('ok', prior.get('ok', False)),
                                           error=fields.get('error'))
            self.store.set_watermark(key[0], key[1], merged)
            self._watermarks[key] = merged
        except Exception:  # noqa: BLE001
            logger.debug('watermark write failed for %s %s', symbol, timeframe, exc_info=True)

    def _commit_idea_event(self, idea: dict[str, Any], payload: dict[str, Any]) -> bool:
        """Transactional idea+alert+outbox commit (Fase 1). Never raises: False
        means the tracker must NOT push."""
        try:
            alert = dict(payload.get('alert') or {})
            outbox = dict(payload.get('outbox') or {})
            alert.update({'schema_version': 1, 'message': payload.get('message'),
                          'explanation': list(payload.get('explanation') or []),
                          'created_at': datetime.now().isoformat(timespec='seconds'),
                          **(payload.get('extra') or {})})
            if not self.store.commit_idea_event(idea, alert, outbox):
                return False
            if payload.get('kind') in MARKET_ALERT_KINDS or str(payload.get('kind') or '').startswith('IDEA_'):
                self._mark_stall_market_alert()
                self._mark_stall_progress()
            self.stats['alerts'] += 1
            self._append_jsonl(alert)
            logger.info('%s %s %s %s', payload.get('kind'), idea.get('symbol'), idea.get('timeframe'), payload.get('message'))
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning('idea event commit failed: %s', exc, exc_info=True)
            return False

    # -------------------------------------------------------- stall watchdog
    @staticmethod
    def _config_seconds(name: str, default: float) -> float:
        try:
            return max(0.0, float(getattr(config, name, default)))
        except (TypeError, ValueError):
            return float(default)

    @staticmethod
    def _iso_from_epoch(value: float) -> Optional[str]:
        return datetime.fromtimestamp(value).isoformat(timespec="seconds") if value else None

    def _load_stall_state(self) -> None:
        try:
            state = self.store.get_value("ict_stall_watchdog_state") or {}
        except Exception:  # noqa: BLE001 - watchdog state is diagnostic only
            return
        if not isinstance(state, dict):
            return
        for field, attr in (("last_progress_at", "_stall_last_progress_at"),
                            ("last_market_alert_at", "_stall_last_market_alert_at"),
                            ("last_stall_alert_at", "_stall_last_stall_alert_at")):
            try:
                value = float(state.get(field) or 0.0)
            except (TypeError, ValueError):
                continue
            if value > 0:
                setattr(self, attr, value)
        self._stall_episode_key = str(state.get("episode_key") or "")

    def _save_stall_state(self) -> None:
        try:
            self.store.set_value("ict_stall_watchdog_state", {
                "last_progress_at": self._stall_last_progress_at,
                "last_market_alert_at": self._stall_last_market_alert_at,
                "last_stall_alert_at": self._stall_last_stall_alert_at,
                "episode_key": self._stall_episode_key,
                "updated_at": datetime.now().isoformat(timespec="seconds"),
            })
        except Exception:  # noqa: BLE001 - watchdog state is diagnostic only
            logger.debug("stall watchdog state write failed", exc_info=True)

    def _mark_stall_progress(self, at: Optional[float] = None) -> None:
        self._stall_last_progress_at = float(at or time.time())
        self._stall_last_stall_alert_at = 0.0
        self._stall_episode_key = ""
        self._stall_active = False
        self._stall_last_reason = ""
        self._stall_last_message = ""

    def _mark_stall_market_alert(self) -> None:
        self._stall_last_market_alert_at = time.time()

    def _stall_diagnostic(self, now: float) -> Optional[tuple[str, str]]:
        if not bool(getattr(config, "ICT_STALL_WATCHDOG_ENABLED", True)):
            return None
        if self.universe_error:
            return "universe_empty", self.universe_error
        if not self.symbols:
            return "universe_empty", "universe_resolution_empty: no broker symbols resolved"
        no_progress = self._config_seconds("ICT_STALL_NO_PROGRESS_SECONDS", 900.0)
        no_alert = self._config_seconds("ICT_STALL_NO_ALERT_SECONDS", 5400.0)
        if (now - self._stall_last_progress_at >= no_progress
                and now - self._stall_last_market_alert_at >= no_alert):
            return ("no_progress_no_alert",
                    f"sem progresso de dados há {int((now - self._stall_last_progress_at) / 60)} min e sem alerta ICT há {int((now - self._stall_last_market_alert_at) / 60)} min")
        return None

    def _record_stall_alert(self, reason: str, message: str, episode_key: str) -> None:
        if self._stall_episode_key == episode_key:
            return
        self._stall_episode_key = episode_key
        self._alert(
            "SYSTEM_STALL", "*", "*", "*",
            zone={"zone_id": episode_key, "kind": "system", "bias": None, "score": 0},
            message=f"ICT parado ({reason}): {message}",
            explanation=[
                "Processo vivo não significa dados em movimento.",
                "Investigue MT5, bridge, resolução de símbolos da corretora, contratos e watchlist.",
            ],
            extra={"stall_reason": reason, "universe_mapped": len(self.symbols),
                   "universe_unresolved": list(self.universe_unresolved[:20])},
        )

    def maybe_stall_watchdog(self, now: Optional[float] = None) -> Optional[str]:
        """Desktop notification when the worker is alive but stops making progress.

        The condition intentionally combines *lack of market alerts* with
        *lack of data progress*: a quiet market alone does not prove a stall.
        An empty/unresolved universe is reported immediately because it means
        the worker cannot start the next analysis.  The feed alert is recorded
        once per episode; the desktop toast is repeated no more often than
        ``ICT_STALL_REMINDER_SECONDS`` while the episode continues.
        """
        now = float(now or time.time())
        diagnostic = self._stall_diagnostic(now)
        if diagnostic is None:
            self._stall_active = False
            self._stall_last_reason = ""
            self._stall_last_message = ""
            return None
        reason, message = diagnostic
        self._stall_active = True
        self._stall_last_reason = reason
        self._stall_last_message = message
        reminder = self._config_seconds("ICT_STALL_REMINDER_SECONDS", 3600.0)
        if self._stall_last_stall_alert_at and now - self._stall_last_stall_alert_at < reminder:
            return reason
        episode_key = f"{reason}:{int(self._stall_last_progress_at)}:{int(self._stall_last_market_alert_at)}"
        try:
            self._record_stall_alert(reason, message, episode_key)
        except Exception:  # noqa: BLE001 - watchdog must never break the worker
            logger.warning("stall watchdog alert record failed", exc_info=True)
        lines = [
            message,
            f"Universo: {len(self.symbols)} mapeado(s), {len(self.universe_unresolved)} não resolvido(s); catálogo={self.universe_catalog_count}.",
        ]
        if self.errors:
            lines.append(f"Último erro: {self.errors[-1]}")
        lines.append("Investigue MT5/bridge e resolução de símbolos; o worker pode estar vivo sem analisar mercado.")
        try:
            result = self.notifier.notify(
                "system_stall", "ICT parado — sem progresso",
                lines, tag=f"ict-stall-{reason}",
                url=f"{config.ICT_DASHBOARD_URL}/#ict",
            )
        except Exception:  # noqa: BLE001 - watchdog must never break the worker
            logger.warning("stall watchdog desktop notification failed", exc_info=True)
            return reason
        if result and result.get("sent"):
            self._stall_last_stall_alert_at = now
            self._save_stall_state()
        return reason

    # --------------------------------------------------------------- bridge
    def _command(self, action: str, payload: dict[str, Any], timeout: float = 20.0) -> Any:
        queued = self.bridge.submit_command(action, payload)
        result = self.bridge.wait_for_result(queued["id"], timeout=timeout)
        if result is None:
            raise TimeoutError(f"{action} timed out")
        if not result.get("success"):
            raise RuntimeError(result.get("error") or f"{action} failed")
        return result.get("result")

    def worker_ready(self) -> bool:
        # D1: structural analysis survives DEGRADED; only live prices need fresh ticks.
        snapshot = self.bridge.read_snapshot(max_age=None)
        if not snapshot:
            return False
        if snapshot.get("worker_alive") is False:
            return False
        state = snapshot.get("state")
        if state not in {"MONITORING", "DEGRADED", "MT5_UNAVAILABLE"}:
            return False
        # MT5_UNAVAILABLE still allows structural (bars-closed) work when the
        # snapshot carries last-good; live prices are gated separately.
        return True

    def ticks_fresh(self) -> bool:
        snapshot = self.bridge.read_snapshot(max_age=config.OPERATIONAL_SNAPSHOT_MAX_AGE)
        return bool(snapshot and not snapshot.get("stale") and snapshot.get("connected")
                    and snapshot.get("state") == "MONITORING")

    def worker_mode(self) -> str:
        if self.ticks_fresh():
            return "full"
        if self.worker_ready():
            return "structural-only"
        return "offline"

    def offset(self) -> float:
        return float(self.server_offset_hours if self.server_offset_hours is not None else config.MT5_SERVER_UTC_OFFSET_HOURS)

    # ------------------------------------------------------------- universe
    def refresh_universe(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.last_assets_at < 3600:
            return
        contract_canonicals = self.contracts.universe()
        watchlist_entries = [str(s).strip() for s in self.storage.load_watchlist() if str(s).strip()]
        watchlist_canonicals: list[str] = []
        for entry in watchlist_entries:
            canonical = canonical_symbol(entry)
            if canonical and canonical != "UNKNOWN" and canonical not in watchlist_canonicals:
                watchlist_canonicals.append(canonical)
        # The desired universe comes from the optional EdgeFinder contract plus
        # the local watchlist. Resolution always uses the broker's live MT5
        # catalog, so a broker change only changes names/suffixes, not code.
        desired_canonicals: list[str] = []
        for canonical in [*contract_canonicals, *watchlist_canonicals]:
            canonical = str(canonical).upper().strip()
            if canonical and canonical not in desired_canonicals:
                desired_canonicals.append(canonical)
        desired_canonicals = desired_canonicals[: config.ICT_UNIVERSE_LIMIT]
        assets = self._command("GET_ASSETS", {}, timeout=30.0) or []
        broker_symbols = [a.get("symbol") for a in assets if a.get("symbol")]
        resolved = resolve_broker_symbols(desired_canonicals, broker_symbols)
        watchlist_set = set(watchlist_canonicals)
        symbols: dict[str, str] = {}
        for canonical, info in resolved.items():
            info["source"] = "universe" if canonical in set(contract_canonicals) else ("watchlist" if canonical in watchlist_set else "universe")
            if info["broker_symbol"]:
                symbols[info["broker_symbol"]] = canonical
        unresolved = [canonical for canonical, info in resolved.items() if not info["broker_symbol"]]
        self.universe_desired_count = len(desired_canonicals)
        self.universe_catalog_count = len(broker_symbols)
        self.universe_unresolved = unresolved
        if not symbols:
            self.universe_error = (
                f"universe_resolution_empty: desired={len(desired_canonicals)} "
                f"catalog={len(broker_symbols)} unresolved={unresolved[:20]} "
                f"preserved_previous={bool(self.symbols)}"
            )
            self.errors.append(self.universe_error)
            for canonical, info in resolved.items():
                self.store.set_ict_health(info["broker_symbol"] or canonical, {
                    "symbol": info["broker_symbol"], "canonical_symbol": canonical,
                    "status": info["status"], "candidates": info.get("candidates", []),
                    "source": info.get("source", "universe"),
                })
            self.last_assets_at = now
            if self.symbols:
                logger.error("%s; keeping previous universe with %d symbols", self.universe_error, len(self.symbols))
            else:
                logger.error(self.universe_error)
            return
        self.universe_error = None
        pre_pairlist_symbols = dict(symbols)
        pre_pairlist_resolved = dict(resolved)
        # Dynamic pairlist (phase 5): rank the mapped universe by liquidity quality
        # and keep the best ones. Fail-open: any error keeps the previous slice.
        if config.ICT_PAIRLIST_ENABLED:
            try:
                canon_to_broker = {canon: broker for broker, canon in symbols.items()}
                prices = (self.store.get_value("ict_last_prices", {}) or {}).get("prices") or {}
                metrics_by_symbol = {
                    canon: pairlist.metrics(canon, self.store.list_bars(broker, "M15", limit=config.ICT_PAIRLIST_BARS), prices.get(broker))
                    for canon, broker in canon_to_broker.items()
                }
                keep = set(pairlist.select(
                    list(canon_to_broker), metrics_by_symbol,
                    enabled=True, max_symbols=config.ICT_PAIRLIST_MAX_SYMBOLS,
                    watchlist=watchlist_set,
                    min_avg_volume=config.ICT_PAIRLIST_MIN_AVG_VOLUME,
                    atr_pct_band=(config.ICT_PAIRLIST_ATR_PCT_MIN, config.ICT_PAIRLIST_ATR_PCT_MAX),
                    max_spread_pct=config.ICT_PAIRLIST_MAX_SPREAD_PCT,
                    min_range_stability=config.ICT_PAIRLIST_MIN_RANGE_STABILITY))
                resolved = {canon: info for canon, info in resolved.items() if canon in keep}
                symbols = {broker: canon for broker, canon in symbols.items() if canon in keep}
                logger.info("pairlist: %d of %d mapped canonical symbols kept", len(keep), len(canon_to_broker))
            except Exception as exc:  # noqa: BLE001 - a filter failure never empties the universe
                logger.warning("pairlist filter failed (previous universe kept): %s", exc, exc_info=True)
        if not symbols:
            logger.warning("pairlist returned an empty universe; keeping %d pre-filter symbols", len(pre_pairlist_symbols))
            symbols = pre_pairlist_symbols
            resolved = pre_pairlist_resolved
            self.universe_unresolved = [canonical for canonical, info in resolved.items() if not info["broker_symbol"]]
        self.mapping = resolved
        self.symbols = symbols
        self.last_assets_at = now
        for canonical, info in resolved.items():
            self.store.set_ict_health(info["broker_symbol"] or canonical, {"symbol": info["broker_symbol"], "canonical_symbol": canonical, "status": info["status"],
                                                                          "candidates": info.get("candidates", []), "source": info.get("source", "universe")})
        self._mark_stall_progress(now)
        logger.info("universe: %d canonical, %d mapped to broker symbols, %d unmapped", len(desired_canonicals), len(symbols), sum(1 for i in resolved.values() if i["status"] == "unmapped"))

    # ------------------------------------------------------------ structure
    def _context_for(self, canonical: str, context: dict[str, Any]) -> dict[str, Any]:
        score = context.get("scores", {}).get(canonical)
        currencies = relevant_currencies(canonical)
        return {"edgefinder_direction": (score or {}).get("direction"), "edgefinder_score": (score or {}).get("score"),
                "minutes_to_high_impact_event": minutes_to_next_event(context.get("events", []), currencies,
                                                                    after_min=config.ICT_NEWS_BLACKOUT_AFTER_MIN) if context.get("status") in {"live", "delayed"} else None}

    def analyze_symbol(self, symbol: str, context: dict[str, Any], force: bool = False) -> None:
        canonical = self.symbols.get(symbol, canonical_symbol(symbol))
        now = time.time()
        due = [tf for tf in self.timeframes if force or now >= self.next_structure_run.get((symbol, tf), 0.0)]
        if not due:
            return
        bars_by_tf: dict[str, list[dict[str, Any]]] = {}
        server_offset = None
        for tf in set(due) | {self.htf}:
            self._record_watermark(symbol, tf, last_attempt=watermark_mod.utc_now_iso())
            data = self._command("GET_RATES", {"symbol": symbol, "timeframe": tf, "count": config.ICT_BARS})
            self._record_watermark(symbol, tf, last_attempt=watermark_mod.utc_now_iso(),
                                   last_success=watermark_mod.utc_now_iso(),
                                   last_closed_bar=str(data.get('last_closed_time') or ''), ok=True, error=None)
            bars_by_tf[tf] = data.get("bars", [])
            # Closed bars feed the chart from last-good and the idea lifecycle.
            try:
                self.store.upsert_bars(symbol, tf, bars_by_tf[tf], keep=max(2000, config.ICT_BARS * 2))
            except Exception:
                logger.debug("closed-bar cache write failed for %s %s", symbol, tf, exc_info=True)
            server_offset = data.get("server_utc_offset_hours", server_offset)
            last_closed = naive(parse_time(data.get("last_closed_time")))
            known_offset = float(server_offset) if server_offset is not None else self.offset()
            # F3: aligned to the server clock (supports brokers at +5:30 etc.), not the UTC epoch.
            self.next_structure_run[(symbol, tf)] = now + (TIMEFRAME_SECONDS[tf] if last_closed is None else _next_close_delay(TIMEFRAME_SECONDS[tf], known_offset, now))
        if any(bars_by_tf.get(tf) for tf in bars_by_tf):
            self._mark_stall_progress(now)
        if server_offset is not None:
            first_offset = self.server_offset_hours is None
            self.server_offset_hours = float(server_offset)
            self.tracker.server_offset = float(server_offset)
            if first_offset:
                # The API converts server times with this offset: publish it at once, not after the first full sweep.
                self.publish_status("RUNNING" if self.worker_mode() == "full" else "DEGRADED")
        offset = self.offset()
        analysis_context = {**self._context_for(canonical, context), "server_utc_offset_hours": offset}
        analysis_now = server_now_from_offset(offset)
        results = {}
        for tf, bars in bars_by_tf.items():
            # GET_RATES buffers are closed individually, not an atomic snapshot.
            # Cut BEFORE HTF analysis so bias, trend AND day/week references all
            # come from closes available to this TF, never from a later buffer.
            windows = {tf: bars}
            if tf != self.htf:
                cutoff = watermark_mod.broker_close_epoch(bars[-1].get("time"), tf, offset) if bars else None
                windows[self.htf] = [bar for bar in bars_by_tf.get(self.htf, [])
                                     if cutoff is not None
                                     and (close := watermark_mod.broker_close_epoch(bar.get("time"), self.htf, offset)) is not None
                                     and close <= cutoff]
            snapshot = engine.analyze_symbol(symbol, windows, htf=self.htf, config=self.engine_config,
                                             now=analysis_now, context=analysis_context)
            results[tf] = snapshot["timeframes"][tf]
        result = {"timeframes": results, "bias": results.get(self.htf, {}).get("bias"),
                  "best_score": max((s["score"] for r in results.values() for s in r.get("setups", [])), default=0)}
        # Higher timeframes first: an H4 setup and an M15 setup at the same close become one H4 idea (as in the replay).
        for tf, tf_result in sorted(result["timeframes"].items(), key=lambda item: -TIMEFRAME_SECONDS.get(item[0], 0)):
            if tf not in due:
                continue
            self._persist_timeframe(symbol, canonical, tf, tf_result, tf_result.get("bias"), bars_by_tf.get(tf, []), bars_by_tf=bars_by_tf)
        # Materialize the latest market-context snapshot per broker symbol (bounded read,
        # merged per-TF, idempotent on identical content). Never consumes extra GET_RATES:
        # it reuses the bars already fetched for this cycle.
        if config.ICT_CONTEXT_ENABLED:
            self._materialize_context_kv(symbol, canonical, bars_by_tf, offset, results=result["timeframes"])
        self.store.set_ict_health(symbol, {"symbol": symbol, "canonical_symbol": canonical, "status": "mapped", "bias": result["bias"], "best_score": result["best_score"],
                                           "last_bar_time": {tf: r.get("last_bar_time") for tf, r in result["timeframes"].items()},
                                           "bars": {tf: r.get("bars_analyzed") for tf, r in result["timeframes"].items()}, "analyzed_at": datetime.now().isoformat(timespec="seconds"),
                                           "context": context.get("status"),
                                           "setup_rejections": {tf: r.get("setup_rejections") for tf, r in result["timeframes"].items() if r.get("setup_rejections")}})

    def _context_snapshot(self, symbol: str, canonical: str, tf: str, bars: list[dict[str, Any]],
                          tf_result: dict[str, Any], offset: float) -> Optional[dict[str, Any]]:
        """Produce one ``market-context/v1`` snapshot for a (symbol, tf) close.

        Pure over closed bars: no extra MT5 calls, no alert-table reads.
        ``htf_bias`` is None when tf == self.htf (never echo local bias as
        external confirmation). Levels default to null when no canonical
        snapshot is available (honest unknown, never forged from bar extremes).
        """
        if not bars:
            return None
        try:
            return market_context(
                symbol=symbol,
                timeframe=tf,
                bars=bars,
                htf=self.htf if tf != self.htf else None,
                htf_bias=None if tf == self.htf else tf_result.get("bias"),
                structure=self._adapt_structure(tf_result, bars),  # P1-03: engine BOS/CHOCH -> market-context/v1
                levels=None,
                candle_count=int(config.ICT_CONTEXT_CANDLES),
                atr_lookback=int(config.ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK),
            )
        except Exception as exc:  # noqa: BLE001 - context never blocks detection
            self.errors.append(f"market_context({symbol},{tf}): {exc}")
            logger.warning("market_context(%s,%s) failed: %s", symbol, tf, exc)
            return None

    @staticmethod
    def _adapt_structure(tf_result: dict[str, Any], bars: list[dict[str, Any]]) -> dict[str, Any]:
        """P1-03: engine ``structure`` (BOS/CHOCH events, no ``type`` on sweeps)
        -> market-context/v1 ``structure`` (bias/event/swings/bars_since).

        Sweeps carry no ``type`` key; structure events are BOS/CHOCH.
        bars_since_* counted by bar index, not alert-table timestamps.
        """
        engine_struct = tf_result.get("structure") or {}
        trend = engine_struct.get("trend")
        events = engine_struct.get("events") or []
        last_event = events[-1] if events else None
        bias = last_event.get("direction") if last_event else trend
        swings = tf_result.get("swings") or []
        last_high = next((s for s in reversed(swings) if s.get("kind") == "high"), None)
        last_low = next((s for s in reversed(swings) if s.get("kind") == "low"), None)
        n = len(bars)
        sweeps = tf_result.get("sweeps") or []
        last_sweep_idx = sweeps[-1].get("index") if sweeps else None
        last_mss_idx = last_event.get("index") if last_event else None
        event = None
        if last_event and last_event.get("type") in {"BOS", "CHOCH"}:
            event = "MSS"
        if isinstance(last_sweep_idx, int) and (not isinstance(last_mss_idx, int) or last_sweep_idx > last_mss_idx):
            event = "SWEEP"
        return {
            "bias": bias,
            "event": event,
            "last_swing_high": last_high.get("price") if last_high else None,
            "last_swing_low": last_low.get("price") if last_low else None,
            "bars_since_sweep": (n - 1 - last_sweep_idx) if isinstance(last_sweep_idx, int) and 0 <= last_sweep_idx < n else None,
            "bars_since_mss": (n - 1 - last_mss_idx) if isinstance(last_mss_idx, int) and 0 <= last_mss_idx < n else None,
        }

    @staticmethod
    def _bars_since(bars: list[dict[str, Any]], event_time: Optional[str]) -> Optional[int]:
        """Bars between ``event_time`` (bar close time) and the last bar close."""
        if event_time is None or not bars:
            return None
        try:
            last_close = parse_time(bars[-1]["time"])
            ev_close = parse_time(event_time)
        except (TypeError, ValueError, AttributeError):
            return None
        if last_close is None or ev_close is None or ev_close > last_close:
            return None
        step = None
        for i in range(len(bars) - 1):
            t0 = parse_time(bars[i]["time"])
            t1 = parse_time(bars[i + 1]["time"])
            if t0 and t1:
                step = (t1 - t0).total_seconds() / 60.0
                break
        if not step or step <= 0:
            return None
        return int((last_close - ev_close).total_seconds() / step / 60)

    def _materialize_context_kv(self, symbol: str, canonical: str,
                                bars_by_tf: dict[str, list[dict[str, Any]]],
                                offset: float, *, results: Optional[dict[str, Any]] = None) -> None:
        """Write ``ict_market_context_latest:<broker_symbol>`` in kv, merged per-TF.

        Idempotent: identical content (same bar close) does not rewrite, even
        across worker restarts because the stored value itself is the comparison
        state. Per-TF updates preserve other timeframes: TFs not due this cycle
        keep their existing snapshots (read-merge-write, one bounded kv read).
        """
        key = f"ict_market_context_latest:{symbol}"
        if results is None:
            results = engine.analyze_symbol(symbol, bars_by_tf, htf=self.htf, config=self.engine_config,
                                            now=server_now_from_offset(offset),
                                            context={"server_utc_offset_hours": offset})["timeframes"]
        try:
            existing = self.store.get_value(key) or {}
        except Exception:
            existing = {}
        existing_tfs = existing.get("timeframes") if isinstance(existing, dict) else None
        timeframes: dict[str, Any] = dict(existing_tfs) if isinstance(existing_tfs, dict) else {}
        context_states: dict[str, str] = {}
        for tf in sorted(bars_by_tf, key=lambda t: -TIMEFRAME_SECONDS.get(t, 0)):
            ctx_tf = self._context_snapshot(symbol, canonical, tf, bars_by_tf.get(tf, []),
                                            results.get(tf, {}), offset)
            if ctx_tf:
                timeframes[tf] = ctx_tf
                # state_code is derived at serialization time, never stored in
                # the frozen context dict (market_context contract).
                try:
                    context_states[tf] = state_code(ctx_tf)
                except (ValueError, TypeError, KeyError, AttributeError):
                    pass
        snapshot = {
            "schema_version": 1,
            "symbol": symbol,
            "canonical_symbol": canonical,
            "server_utc_offset_hours": offset,
            "timeframes": timeframes,
            "drex_summary": self._drex_summaries(symbol, bars_by_tf),
        }
        if snapshot == existing:
            return  # Idempotent: same close/content, no rewrite.
        try:
            self.store.set_value(key, snapshot)
        except Exception as exc:  # noqa: BLE001 - never break the sweep
            self.errors.append(f"kv_context({symbol}): {exc}")
            logger.warning("kv_context(%s) failed: %s", symbol, exc)
        self.context_states[symbol] = context_states

    @staticmethod
    def _drex_summaries(symbol: str, bars_by_tf: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
        """Legacy Drex per-TF closes summaries, materialized beside the context.

        Same windows/semantics as the API fallback (M15 96, H1 48, H4 42) plus
        the honest 10-interval M15 return, so ``_drex_context`` can skip the
        bar sweep entirely when every timeframe is present and fresh.
        """
        out: dict[str, Any] = {}
        for tf, window in (("M15", 96), ("H1", 48), ("H4", 42)):
            bars = bars_by_tf.get(tf) or []
            closes = [float(b.get("close") or 0) for b in bars if b.get("close")]
            if not closes:
                continue
            entry: dict[str, Any] = {}
            if len(closes) >= 5:
                last, first = closes[-1], closes[0]
                hi, lo = max(closes), min(closes)
                entry = {"last_close": last,
                         "change_pct": round((last - first) / first * 100, 2) if first else None,
                         "range_position_pct": round((last - lo) / (hi - lo) * 100, 1) if hi > lo else 50.0,
                         "window_bars": min(len(closes), window)}
            if tf == "M15" and len(closes) >= 11 and closes[-11]:
                entry["change_pct_last10"] = round((closes[-1] / closes[-11] - 1) * 100, 2)
            if entry:
                out[tf] = entry
        return out

    def _persist_timeframe(self, symbol: str, canonical: str, tf: str, result: dict[str, Any], bias: Optional[str], bars: list[dict[str, Any]],
                           *, bars_by_tf: Optional[dict[str, list[dict[str, Any]]]] = None) -> None:
        seen = self.seen.setdefault((symbol, tf), {"event_times": set(), "sweep_times": set(), "initialized": False})
        if result.get("status") != "ok":
            return
        zones = [{**z, "canonical_symbol": canonical, "broker_symbol": symbol, "atr_hint": result.get("atr")} for z in result["zones"]]
        setups = [{**s, "canonical_symbol": canonical, "broker_symbol": symbol} for s in result["setups"]]
        # Freeze market context into each setup's features BEFORE upsert_setups so
        # ideas inherit the snapshot; never overwrite an idea's existing context.
        # A setup whose detected_bar_time precedes the current bar (bootstrap /
        # replay of older setups) gets the context of ITS OWN detection close:
        # a bars prefix up to that bar, never the latest snapshot (E3 discipline).
        # Recompute all engine inputs at the detection close, including HTF bias
        # and confirmed swings. Truncating only OHLC while reusing `result` leaks.
        snapshots: dict[str, tuple[Any, Any]] = {}
        for setup in setups:
            features = setup.setdefault("features", {})
            stamp = str(setup.get("detected_bar_time") or "")
            if stamp not in snapshots:
                ctx, adapted = None, {}
                try:
                    detected = parse_time(stamp)
                    if detected is not None:
                        close = detected + timedelta(seconds=TIMEFRAME_SECONDS[tf])
                        cutoff = watermark_mod.broker_close_epoch(stamp, tf, self.offset())
                        windows = {frame: [b for b in values if cutoff is not None
                                   and (bar_close := watermark_mod.broker_close_epoch(b.get("time"), frame, self.offset())) is not None
                                   and bar_close <= cutoff]
                                   for frame, values in (bars_by_tf or {tf: bars}).items()}
                        prefix = windows.get(tf, [])
                        if prefix:
                            historical = engine.analyze_symbol(symbol, windows, htf=self.htf, config=self.engine_config,
                                                               now=close, context={"server_utc_offset_hours": self.offset()})["timeframes"].get(tf, {})
                            adapted = self._adapt_structure(historical, prefix)
                            if config.ICT_CONTEXT_ENABLED:
                                ctx = self._context_snapshot(symbol, canonical, tf, prefix, historical, self.offset())
                except Exception as exc:  # context must not block the underlying idea
                    self.errors.append(f"market_context({symbol},{tf}): {exc}")
                snapshots[stamp] = ctx, adapted
            ctx, adapted = snapshots[stamp]
            if ctx is not None and "context" not in features:
                features["context"] = deepcopy(ctx)
            setup["bars_since_sweep"] = adapted.get("bars_since_sweep")
            setup["bars_since_mss"] = adapted.get("bars_since_mss")
        self.store.upsert_zones(zones)
        current_ids = {z["zone_id"] for z in zones}
        retired_ids = set(result.get("retired_zone_ids", []))
        # Zones closed through by price are invalidated; zones that merely fell out of the
        # engine's ranking (max_zones) are expired silently.
        invalidated = self.store.list_zones(symbol=symbol, timeframe=tf, status="active", limit=5000)
        invalidated_ids = {z["zone_id"] for z in invalidated if z["zone_id"] in retired_ids}
        if invalidated_ids:
            self.store.mark_zones_missing(symbol, tf, current_ids | ({z["zone_id"] for z in invalidated} - invalidated_ids), status="invalidated")
        expired = self.store.mark_zones_missing(symbol, tf, current_ids, status="expired")
        self.store.upsert_setups(setups)
        self.store.expire_setups(symbol, tf, {s["setup_id"] for s in setups})
        # One canonical instrument must have one current broker identity.
        self.store.expire_setups_for_canonical_except(canonical, symbol, {s["setup_id"] for s in setups})
        self.stats["zones"] += len(zones)
        self.stats["setups"] += len(setups)

        events = result["structure"]["events"]
        sweeps = result["sweeps"]
        if seen["initialized"]:
            # Structure is context for the feed only: it never notifies.
            for ev in events:
                if ev["time"] in seen["event_times"]:
                    continue
                self._alert("MSS_CONFIRMED", symbol, canonical, tf, zone={"zone_id": f"mss:{ev['time']}", "kind": ev["type"], "bias": ev["direction"], "score": 0},
                            message=f"{ev['type']} {ev['direction']} @ {ev['price']:.5g}", explanation=[f"close beyond swing {ev['swing_time']}"])
            for sw in sweeps:
                if sw["time"] in seen["sweep_times"]:
                    continue
                self._alert("SWEEP_DETECTED", symbol, canonical, tf, zone={"zone_id": f"sweep:{sw['time']}:{sw['pool']}", "kind": sw["pool"], "bias": sw["direction"], "score": 0},
                            message=f"Sweep of {sw['pool']} @ {sw['pool_price']:.5g} ({sw.get('raid_bars', 1)} bar(s))",
                            explanation=[f"{sw.get('pool_class') or engine.pool_class(sw['pool'])} liquidity, wick beyond and close back inside"])
        seen.update({"event_times": {e["time"] for e in events}, "sweep_times": {s["time"] for s in sweeps}, "initialized": True})
        # Ideas: created on every cycle (also the first); stale setups never notify (see is_fresh).
        self.tracker.on_setups(symbol, canonical, tf, setups)
        if expired:
            logger.debug("%s %s: %d zones expired", symbol, tf, expired)

    # ---------------------------------------------------------------- ideas
    M5_NEAR_ATR = 1.0              # an armed idea gets M5 only once price is this close to its entry
    M5_BACKOFF_SECONDS = 900       # after a failed M5 read, leave that symbol alone for 15 min

    def _m5_count(self, symbol: str, server_now: datetime) -> int:
        """Bars to request. A first read is capped at 300 (25 h): a long M5 history request makes
        the terminal sync history inside the MT5 owner thread and stalls the safety poll."""
        if symbol in self.m5_seeded:
            return 120
        last = naive(parse_time(self.store.last_bar_time(symbol, "M5")))
        if last is not None and server_now - last < timedelta(hours=8):
            return 120
        return 300

    def _symbol_price(self, symbol: str, prices: dict[str, Any]) -> Optional[float]:
        quote = prices.get(symbol) or {}
        try:
            return float(quote["price"])
        except (KeyError, TypeError, ValueError):
            pass
        bars = self.store.list_bars(symbol, "M15", limit=1)
        try:
            return float(bars[-1]["close"]) if bars else None
        except (KeyError, TypeError, ValueError):
            return None

    def _needs_m5(self, idea: dict[str, Any], price: Optional[float]) -> bool:
        """M5 matters in the zone and in the trade; far from the zone the idea's own bars suffice."""
        state = idea.get("state")
        if state in {"na_zona", "confirmada"}:
            return True
        if state != "armada" or price is None:
            return False
        lv = idea.get("levels") or {}
        try:
            entry, atr = float(lv["entry_ref"]), float(lv.get("atr") or 0.0)
        except (KeyError, TypeError, ValueError):
            return False
        if atr <= 0:
            return True
        away = (price - entry) if idea.get("direction") == "long" else (entry - price)
        return away <= self.M5_NEAR_ATR * atr

    def track_ideas(self) -> None:
        """At every M5 close: advance the ideas in progress; read M5 only where it changes the answer.

        Called between symbol analyses too, so an M5 confirmation is never held back by a long
        structural sweep (61 symbols take minutes at an M15 close). M5 reads are rationed: only
        ideas near or inside their zone, at most one symbol without M5 cache per call, none while
        the MT5 worker's snapshot is not fresh, and a back-off after a failure.
        """
        self._retry_pending()
        symbols = sorted(self.tracker.symbols_to_watch())
        if not symbols:
            return
        now = time.time()
        offset = self.offset()
        server_now = server_now_from_offset(offset)
        prices = (self.store.get_value("ict_last_prices", {}) or {}).get("prices") or {}
        new_symbol_budget = 1
        mt5_healthy: Optional[bool] = None
        for symbol in symbols:
            if now < self.next_m5_run.get(symbol, 0.0):
                continue
            self.next_m5_run[symbol] = now + _next_close_delay(300, offset, now)
            price = self._symbol_price(symbol, prices)
            wants_m5 = any(self._needs_m5(i, price) for i in self.tracker.active.values() if i["symbol"] == symbol)
            if wants_m5 and now >= self.m5_backoff.get(symbol, 0.0):
                count = self._m5_count(symbol, server_now)
                if mt5_healthy is None:
                    mt5_healthy = self.ticks_fresh()
                if not mt5_healthy:
                    wants_m5 = False                     # never add load while the MT5 worker is behind
                elif count > 120 and new_symbol_budget <= 0:
                    self.next_m5_run[symbol] = now + 30  # first read of another symbol waits for the next call
                    continue
                if wants_m5:
                    try:
                        # Short timeout: the bridge gives bulk reads 6 s.
                        data = self._command("GET_RATES", {"symbol": symbol, "timeframe": "M5", "count": count}, timeout=10.0)
                        self.store.upsert_bars(symbol, "M5", data.get("bars", []), keep=config.ICT_M5_BARS_KEEP)
                        self.m5_seeded.add(symbol)
                        if count > 120:
                            new_symbol_budget -= 1
                    except Exception as exc:  # noqa: BLE001 - one symbol never stops the others
                        self.errors.append(f"{symbol} M5: {exc}")
                        self.m5_backoff[symbol] = now + self.M5_BACKOFF_SECONDS
                        if count > 120:
                            new_symbol_budget -= 1
            try:
                self.tracker.evaluate_symbol(symbol, server_now)
            except Exception as exc:  # noqa: BLE001
                self.errors.append(f"{symbol} ideas: {exc}")
                logger.warning("%s idea evaluation failed: %s", symbol, exc, exc_info=True)

    def maybe_retrain(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.last_train_at < RETRAIN_SECONDS:
            return
        self.last_train_at = now
        try:
            self.tracker.set_models(train_models(self.store))
        except Exception as exc:  # noqa: BLE001 - calibration is optional; ideas keep working
            self.errors.append(f"calibration: {exc}")
            logger.warning("calibration failed: %s", exc, exc_info=True)

    def maybe_auto_backfill(self) -> None:
        """Tester automático (Fase 4, opt-in): no máximo um replay por ciclo."""
        if not getattr(config, "ICT_AUTO_BACKFILL_ENABLED", False):
            return
        try:
            from services.ict import tester as _tester
            report = _tester.run_cycle(self.store, interval_hours=float(getattr(config, "ICT_AUTO_BACKFILL_HOURS", 24.0)))
            if report.get("replayed"):
                self.tracker.set_models(train_models(self.store))
        except Exception as exc:  # noqa: BLE001 - tester nunca quebra o ciclo
            self.errors.append(f"auto_backfill: {exc}")
            logger.warning("auto backfill failed: %s", exc, exc_info=True)

    def maybe_vp_diagnostic(self) -> Optional[dict]:
        """Process queued VP work even without MT5; never block market alerts."""
        if not getattr(config, "ICT_VP_DIAGNOSTIC_ENABLED", True):
            return None
        try:
            return vp_runner.run_chunk(
                self.store,
                max_seconds=float(getattr(config, "ICT_VP_DIAGNOSTIC_MAX_SECONDS", 2.0)),
            )
        except Exception as exc:  # noqa: BLE001 - diagnostic never breaks the cycle
            self.errors.append(f"vp_diagnostic: {exc}")
            logger.warning("value-profile diagnostic failed: %s", exc, exc_info=True)
            return None

    # ------------------------------------------------------- scheduled reports
    def _server_hour(self) -> tuple[int, str]:
        """(server hour, server date) for the report schedules."""
        server_now = server_now_from_offset(self.offset())
        return server_now.hour, server_now.date().isoformat()

    def maybe_daily_summary(self) -> None:
        """Fase 4(c): one desktop notification per day with the day's resolved ideas."""
        if not getattr(config, "ICT_DAILY_SUMMARY", True):
            return
        hour, day = self._server_hour()
        if hour < int(getattr(config, "ICT_DAILY_SUMMARY_HOUR", 21)):
            return
        if self.store.get_value("ict_daily_summary_last") == day:
            return
        self.store.set_value("ict_daily_summary_last", day)
        try:
            from services.ict import reports
            yesterday = (datetime.now().date() - timedelta(days=1)).isoformat()
            resolved = [i for i in self.store.list_ideas(source="live", resolved_since=yesterday, limit=500)
                        if i.get("state") in reports.RESOLVED_STATES]
            summary = reports.daily_summary(resolved, day=day)
            self.store.set_value("ict_daily_report", summary)
            lines = reports.summary_notification_lines(summary)
            self.notifier.notify("summary", "ICT · resumo do dia", lines,
                                 tag="ict-daily-summary",
                                 url=f"{config.ICT_DASHBOARD_URL}/#ict")
            self._alert("DAILY_SUMMARY", "*", "*", "*", zone={"zone_id": f"daily:{day}", "kind": "report", "bias": None, "score": 0},
                        message=lines[0], explanation=lines[1:], extra={"summary": summary})
            logger.info("Daily summary published: %s", lines[0])
        except Exception as exc:  # noqa: BLE001 - a report never breaks the worker
            self.errors.append(f"daily_summary: {exc}")
            logger.warning("daily summary failed: %s", exc, exc_info=True)

    def maybe_weekly_report(self) -> None:
        """Fase 5: automatic weekly report (performance by group + AI stats)."""
        if not getattr(config, "ICT_WEEKLY_REPORT", True):
            return
        hour, day = self._server_hour()
        weekday = datetime.strptime(day, "%Y-%m-%d").weekday()
        if weekday != int(getattr(config, "ICT_WEEKLY_REPORT_DAY", 0)) or hour < int(getattr(config, "ICT_DAILY_SUMMARY_HOUR", 21)):
            return
        week = datetime.strptime(day, "%Y-%m-%d").isocalendar()
        week_key = f"{week[0]}-W{week[1]:02d}"
        if self.store.get_value("ict_weekly_report_last") == week_key:
            return
        self.store.set_value("ict_weekly_report_last", week_key)
        try:
            from services.ict import reports
            report = reports.weekly_report(self.store)
            report["week"] = week_key
            path = Path(config.DATA_DIR) / "ict" / f"weekly-report-{week_key}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(report, ensure_ascii=False, default=str), encoding="utf-8")
            self.store.set_value("ict_weekly_report", report)
            lines = reports.weekly_notification_lines(report)
            self.notifier.notify("summary", "ICT · relatório semanal", lines,
                                 tag="ict-weekly-report",
                                 url=f"{config.ICT_DASHBOARD_URL}/#ict")
            self._alert("WEEKLY_REPORT", "*", "*", "*", zone={"zone_id": "weekly", "kind": "report", "bias": None, "score": 0},
                        message=lines[0], explanation=lines[1:], extra={"week": week_key, "path": str(path)})
            logger.info("Weekly report published: %s", lines[0])
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"weekly_report: {exc}")
            logger.warning("weekly report failed: %s", exc, exc_info=True)

    def _record_idea_alert(self, kind: str, idea: dict[str, Any], message: str, explanation: list[str], extra: dict[str, Any]) -> None:
        zone = idea.get("zone") or {}
        self._alert(kind, idea["symbol"], idea.get("canonical_symbol") or idea["symbol"], idea["timeframe"],
                    zone={"zone_id": zone.get("zone_id"), "kind": zone.get("kind"), "bias": idea.get("bias"), "score": idea.get("score")},
                    message=message, explanation=explanation, extra={**extra, "direction": idea.get("direction"), "tier": idea.get("tier")})

    # --------------------------------------------------------------- prices
    KILLZONE_EVENTS = (
        # (event, minutes relative to the window start): pre-open 30min before,
        # open at the start, closing 30min before the end.
        ("KILLZONE_PRE_OPEN", -30, "abre em 30 min"),
        ("KILLZONE_OPEN", 0, "aberta"),
        ("KILLZONE_CLOSING", 30, "encerra em 30 min"),  # relative to start; resolved against the end below
    )

    def _killzone_alerts(self, server_now, offset: float) -> None:
        """Deliver each timely killzone boundary once, durably.

        The schedule is evaluated in New York time through ``killzone_status``.
        We accept only a short poll/restart grace period: a restarted worker
        must never turn a morning's old boundary into a new desktop alert.
        """
        from services.trade_enrichment import killzone_status, KILLZONES_NY, KILLZONES, killzone_alert_windows
        status = killzone_status(server_now, offset)
        minutes, ny_day = status.get("ny_minutes"), status.get("ny_date")
        if minutes is None:
            return
        # Zoneinfo-free environments use the legacy server-clock table, whose
        # local date is still a perfectly valid durable schedule key.
        day = ny_day or server_now.date().isoformat()
        try:
            ny_weekday = datetime.fromisoformat(day).weekday()
        except (TypeError, ValueError):
            ny_weekday = None
        # Weekend gate: forex closes Friday ~17:00 NY and reopens with Asia on
        # Sunday evening. Saturday and post-close Friday Asia are pure noise.
        allowed = killzone_alert_windows(ny_weekday)
        windows = {name: span for name, span in (KILLZONES_NY if ny_day else KILLZONES).items()
                   if name in allowed}
        max_late_minutes = max(0.0, float(getattr(config, "ICT_KILLZONE_NOTIFICATION_MAX_LATE_SECONDS", 180.0))) / 60.0
        for name, (start, end) in windows.items():
            for kind, delta, label in self.KILLZONE_EVENTS:
                trigger = (end - 30) if kind == "KILLZONE_CLOSING" else start + delta
                late_by_minutes = minutes - trigger
                if late_by_minutes < 0 or late_by_minutes > max_late_minutes:
                    continue
                key = f"{day}|{name}|{kind}"
                event = self._killzone_events.get(key, {})
                if not event.get("recorded_at"):
                    # Keep about two weeks of receipts. This is enough for
                    # restarts while bounding the small SQLite KV payload.
                    if len(self._killzone_events) > 192:
                        self._killzone_events = dict(list(self._killzone_events.items())[-96:])
                    zone_id = f"{day}:{name}:{kind}"
                    self._alert(kind, "*", "*", "*", zone={"zone_id": zone_id, "kind": "killzone", "bias": None, "score": 0},
                                message=f"Killzone {name} {label}", explanation=[])
                    event = {"recorded_at": datetime.now(tz=UTC).isoformat(timespec="seconds")}
                    self._killzone_events[key] = event
                    self.store.set_value("ict_killzone_schedule_events", self._killzone_events)
                if event.get("notified_at"):
                    continue
                waiting = [i for i in self.tracker.active.values() if i.get("state") in {"armada", "na_zona"}]
                detail = (f" com {len(waiting)} ideia(s) aguardando: " + ", ".join(
                    f"{i['symbol']} {i['timeframe']} {i['direction']}"
                    for i in sorted(waiting, key=lambda x: -int(x.get('score') or 0))[:5])) if waiting else ""
                display_name = name.replace("_kz", "").replace("_", " ").title()
                result = self.notifier.notify(
                    "killzone", f"ICT · Killzone {display_name} {label}",
                    [f"{display_name}: {label}.{detail}".strip(), "Agenda ICT em horário de Nova York."],
                    tag=f"kz-{day}-{name}-{kind}", url=f"{getattr(config, 'ICT_DASHBOARD_URL', 'http://127.0.0.1:5173')}/#ict",
                )
                if result.get("sent"):
                    event["notified_at"] = datetime.now(tz=UTC).isoformat(timespec="seconds")
                    self._killzone_events[key] = event
                    self.store.set_value("ict_killzone_schedule_events", self._killzone_events)

    def _dst_market_context(self, symbol: str, tf: str, bars: list[dict[str, Any]]) -> Optional[dict[str, Any]]:
        """Measured market context for a DST signal (Task 9, Fase 2.1).

        Reuses the bars the DST cycle already loaded (zero extra GET_RATES) and
        memoizes per (symbol, tf, last bar time). A compact block — schema, time,
        regime, volatility_state, atr_percentile — goes into the Drex state;
        the full context does not (state budget).
        """
        if not bars or not config.ICT_CONTEXT_ENABLED:
            return None
        memo = getattr(self, "_dst_ctx_memo", None)
        if memo is None:
            memo = self._dst_ctx_memo = {}
        memo_key = (symbol, tf, str(bars[-1].get("time")))
        if memo_key in memo:
            return memo[memo_key]
        try:
            from services.context.market_context import market_context as _mc
            ctx = _mc(symbol=symbol, timeframe=tf, bars=list(bars),
                      structure=None, levels=None,
                      candle_count=1, atr_lookback=int(config.ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK))
        except Exception as exc:  # noqa: BLE001 - context never blocks the gate
            logger.debug("dst market_context(%s,%s) failed: %s", symbol, tf, exc)
            ctx = None
        result: Optional[dict[str, Any]] = None
        if ctx:
            result = {"schema": ctx.get("schema"), "time": ctx.get("time"),
                      "regime": ctx.get("regime"),
                      "volatility_state": (ctx.get("volatility") or {}).get("volatility_state"),
                      "atr_percentile": (ctx.get("volatility") or {}).get("atr_percentile")}
        memo[memo_key] = result
        if len(memo) > 128:
            for k in list(memo)[:64]:
                memo.pop(k, None)
        return result

    # ---------------------------------------------------- DEMA Supertrend
    def _dst_ledger(self):
        from services.dema_supertrend_tracker import DemaSupertrendTracker
        if getattr(self, "_dst_tracker", None) is None:
            self._dst_tracker = DemaSupertrendTracker(self.store)
        return self._dst_tracker

    def _retry_dst_intents(self) -> None:
        """Recover only durable intentions; no universe, bars or MT5 required.

        A write-ahead unknown state prevents blind resubmission after a crash
        during notify. Known failures can retry; ambiguous receipts require
        reconciliation, not an automatic second push.
        """
        from services.ai import drex_adapter
        tracker = self._dst_ledger()
        attempted = getattr(self, "_dst_attempted_in_cycle", None)
        if attempted is None:
            attempted = set()
        for event_id in list(tracker.intents):
            event = tracker.intents[event_id]
            if event.get("status") not in {"pending", "pending_gate"} or event_id in attempted:
                continue
            attempted.add(event_id)
            try:
                trade, signal, inputs = event["trade"], event["signal"], event.get("inputs") or {}
                symbol, tf = trade["symbol"], trade["timeframe"]
                opened = event["kind"] == "opened"
                if opened and event.get("gate") is None:
                    mode = inputs.get("mode", "shadow")
                    if inputs.get("enabled"):
                        try:
                            gate = drex_adapter.dst_risk_gate(symbol, tf, signal, risk=inputs.get("risk"),
                                minutes_to_event=inputs.get("minutes_to_event"), timeout=15.0,
                                market_context=inputs.get("market_context"))
                        except Exception as exc:
                            # Preserve the documented model fail-open policy, but
                            # persist that decision BEFORE any external delivery.
                            gate = {"action": "GO", "status": "error", "reasons": [str(exc)]}
                        gate = {**gate, "mode": mode}
                    else:
                        gate = {"action": "GO", "status": "disabled", "mode": mode}
                    status = "vetoed" if mode == "enforce" and gate.get("action") == "NO_GO" else "pending"
                    tracker.update_intent(event_id, gate=gate, status=status)
                    if status == "vetoed":
                        continue
                event = tracker.intents[event_id]
                canonical = (getattr(self, "symbols", None) or {}).get(symbol, canonical_symbol(symbol))
                protections = getattr(self, "prot_mgr", None)
                muted = protections is not None and protections.is_muted(canonical, tf)
                if opened:
                    close = naive(parse_time(trade["entry_time"])) + timedelta(seconds=TIMEFRAME_SECONDS.get(tf, 900))
                    now = server_now_from_offset(self.offset())
                    current_trade = tracker._find(str(trade["id"])) or trade
                    if not inputs.get("actionable", True) or current_trade.get("exit_time") is not None or not (
                        close <= now <= close + timedelta(seconds=TIMEFRAME_SECONDS.get(tf, 900) + 120)
                    ):
                        tracker.update_intent(event_id, status="expired")
                        continue
                if muted:
                    tracker.update_intent(event_id, status="suppressed", reason="muted")
                    continue
                if not opened:
                    # Closed Supertrend trades: feed alert and external
                    # notification disabled by user; ledger tracking unaffected.
                    tracker.update_intent(event_id, status="suppressed", reason="dst_closed_alerts_disabled")
                    continue
                side = "COMPRA" if signal.get("trend") == 1 else "VENDA"
                if opened:
                    kind, feed_kind = "dst_signal", "DST_SIGNAL"
                    title = f"📈 DEMA Supertrend {side} — {symbol} {tf}"
                    lines = [f"Entrada {side} @ {trade['entry_price']}", f"Stop: {trade['stop']}",
                             f"Saída: {(signal.get('plan') or {}).get('exit')}"]
                else:
                    kind, feed_kind = "dst_closed", "DST_TRADE_CLOSED"
                    title = f"DEMA Supertrend encerrada — {symbol} {tf}"
                    lines = [f"{trade['direction']} aberto em {trade['entry_price']}",
                             f"Saída ({trade['exit_reason']}) em {trade['exit_price']}",
                             f"Resultado: {trade['profit_r']:+.2f}R"]
                if not event.get("recorded"):
                    self._alert(feed_kind, symbol, canonical, tf,
                        zone={"zone_id": f"dst:{event_id}", "kind": "dema_supertrend", "bias": None, "score": 0},
                        message=title, explanation=lines)
                    tracker.update_intent(event_id, recorded=True)
                tracker.update_intent(event_id, status="delivery_unknown", delivery={"receipt": "unconfirmed", "reason": "notify_in_progress"})
                result = self.notifier.notify(kind, title, lines, tag=f"dst-{event_id}",
                    url=f"{getattr(config, 'ICT_DASHBOARD_URL', 'http://127.0.0.1:5173')}/#strategies")
                result = result if isinstance(result, dict) else {"sent": False, "receipt": "unconfirmed"}
                receipt = result.get("receipt")
                if receipt == "dry_run":
                    status = "simulated"
                elif receipt == "unconfirmed" or result.get("reason") == "receipt_pending":
                    status = "delivery_unknown"
                elif result.get("sent") and receipt in {None, "windows_toast_submitted", "ntfy_http_accepted"}:
                    status = "delivered"
                else:
                    status = "pending"
                tracker.update_intent(event_id, status=status, delivery=result,
                                      pushed=status == "delivered", delivered=status == "delivered",
                                      delivery_confirmed=False)
            except Exception as exc:
                logger.warning("DST intention %s recovery failed: %s", event_id, exc, exc_info=True)

    def _dema_supertrend_alerts(self) -> None:
        """Desktop alert + live ledger for the DEMA Supertrend strategy.

        Every armed signal opens a tracked trade; each new closed bar checks
        stop/exit and feeds the persistent ranking. Missed bars are replayed
        in order, so a stop touched while the worker was down is recorded.
        Dedup per
        (symbol, timeframe, bar time): the same signal never re-toasts on
        later polls, and a restart cannot replay it.
        """
        if getattr(self, "_retry_done_in_cycle", None) is None:
            self._dst_attempted_in_cycle = set()
        self._retry_dst_intents()
        symbols = [s for s in (getattr(config, "DST_ALERT_SYMBOLS", None) or []) if s]
        if not symbols:
            return
        now = time.time()
        if now - getattr(self, "_last_dst_check", 0.0) < 60.0:
            return
        self._last_dst_check = now
        tf = str(getattr(config, "DST_ALERT_TIMEFRAME", "M15"))
        try:
            from services.dema_supertrend_indicators import signal_series
        except Exception:  # noqa: BLE001 - import must never kill the loop
            return
        board_records: dict[str, dict] = {}
        short_history: set[str] = getattr(self, "_dst_short_history", set())
        self._dst_short_history = short_history
        for symbol in symbols:
            try:
                bars = self.store.list_bars(symbol, tf, limit=config.DST_BARS)
                if len(bars) < config.DST_MIN_BARS:
                    if symbol not in short_history:
                        logger.warning("DST short history for %s %s: %s bars (need %s)", symbol, tf, len(bars), config.DST_MIN_BARS)
                        short_history.add(symbol)
                    continue
                sigs = signal_series(bars, dema_length=config.DST_DEMA_LENGTH)
                sig = sigs[-1] if sigs else {"ready": False}
                if sig.get("ready"):
                    board_records[symbol] = sig
                def intent_inputs(open_sig):
                    from services.dema_supertrend_indicators import dst_risk_context
                    index = next(i for i, value in enumerate(sigs) if value["time"] == open_sig["time"])
                    prefix = [b for b in bars if str(b.get("time") or "") <= str(open_sig["time"])]
                    offset = self.offset()
                    seconds = TIMEFRAME_SECONDS.get(tf, 900)
                    close = watermark_mod.broker_close_epoch(open_sig["time"], tf, offset)
                    current = watermark_mod.broker_close_epoch(server_now_from_offset(offset), tf, offset) - seconds
                    actionable = (str(open_sig["time"]) == str(sigs[-1].get("time"))
                                  and close is not None and close <= current <= close + seconds + 120)
                    # Freeze current news only for an actionable opening. Historical
                    # prefixes have no reliable news snapshot; retry reads this input,
                    # never the contract's newer events.
                    minutes_to_event = None
                    if actionable:
                        try:
                            canonical = getattr(self, "symbols", {}).get(symbol, canonical_symbol(symbol))
                            minutes_to_event = self._context_for(canonical, self.contracts.context()).get("minutes_to_high_impact_event")
                        except Exception as exc:  # optional news must never roll back the ledger
                            logger.debug("DST news snapshot unavailable for %s: %s", symbol, exc)
                    return {"enabled": bool(config.DST_DREX_RISK_GATE),
                            "mode": str(config.DST_DREX_RISK_GATE_MODE),
                            "actionable": actionable,
                            "risk": dst_risk_context(prefix, sigs[:index + 1], dema_length=config.DST_DEMA_LENGTH),
                            "market_context": self._dst_market_context(symbol, tf, prefix),
                            "minutes_to_event": minutes_to_event}
                self._dst_ledger().process_bars(symbol, tf, sigs, intent_factory=intent_inputs)
            except Exception as exc:  # noqa: BLE001 - one symbol never stops the loop
                logger.warning("dema supertrend alert failed for %s: %s", symbol, exc, exc_info=True)
        self._retry_dst_intents()
        # Persist the per-asset snapshot for the UI board (single kv write/cycle;
        # written only after the full loop so a crash keeps the last good board).
        # Open trades not covered by the latest signals (insufficient bars, outage,
        # or symbol missing from DST_ALERT_SYMBOLS) are still surfaced so the
        # operator never loses sight of an in-progress position on the board.
        try:
            for trade in (self._dst_tracker.snapshot().get("open") or []):
                sym = str(trade.get("symbol") or "").split("|", 1)[0]
                if not sym or sym in board_records:
                    continue
                board_records[sym] = {
                    "ready": True,
                    "time": trade.get("entry_time") or "t",
                    "close": float(trade.get("entry_price") or 0.0),
                    "trend": 1 if str(trade.get("direction", "")).startswith("long") else -1,
                    "above_dema": None,
                    "dema": None,
                    "supertrend_line": float(trade.get("stop") or 0.0),
                    "entry_armed": False,
                    "flipped_on_last_bar": False,
                    "stale": True,
                    "plan": {"side": trade.get("direction") or "long", "stop": trade.get("stop") or 0.0, "exit": "open"},
                }
        except Exception as exc:  # noqa: BLE001 - open-trade backfill must never kill the loop
            logger.warning("dst board open-trade backfill failed: %s", exc, exc_info=True)
        try:
            self.store.set_value("dst_board_state", build_dst_board_snapshot(tf, board_records))
        except Exception as exc:  # noqa: BLE001 - board snapshot must never kill the loop
            logger.warning("dst board snapshot write failed: %s", exc, exc_info=True)

    def poll_prices(self) -> None:
        """Latest price of the instruments with ideas (for the UI) and the killzone feed."""
        now = time.time()
        if now - self.last_tick_poll < config.ICT_TICK_POLL_SECONDS:
            return
        self.last_tick_poll = now
        self._dema_supertrend_alerts()
        offset = self.offset()
        computed_server_now = server_now_from_offset(offset)
        self._killzone_alerts(computed_server_now, offset)
        current_kz = killzone_label(computed_server_now, offset)
        if not self._killzone_initialized:
            self._killzone_initialized = True     # starting inside a killzone is not an "open" transition
        self.last_killzone = current_kz
        symbols = sorted(self.tracker.symbols_to_watch())
        if not symbols or not self.ticks_fresh():
            return
        ticks = (self._command("GET_TICKS", {"symbols": symbols[:200]}) or {}).get("ticks", {})
        prices = {}
        for symbol, tick in ticks.items():
            if not tick or not tick.get("bid"):
                continue
            bid, ask = float(tick["bid"]), float(tick.get("ask") or tick["bid"])
            prices[symbol] = {"bid": bid, "ask": ask, "price": (bid + ask) / 2, "time": tick.get("time")}
        if prices:
            self.store.set_value("ict_last_prices", {"updated_at": datetime.now().isoformat(timespec="seconds"), "prices": prices})
            self._mark_stall_progress(now)

    # --------------------------------------------------------------- alerts
    # Feed keys of event kinds that must never re-emit after a restart (C6):
    # the sweep/MSS key already carries the bar time, so a repeated key means
    # the same event was processed twice — e.g. by a restarted worker on the
    # same store (the in-memory `seen` sets do not survive a restart).
    DEDUP_KINDS = {"SWEEP_DETECTED", "MSS_CONFIRMED", "DST_SIGNAL", "DST_TRADE_CLOSED"}

    def _alert(self, kind: str, symbol: str, canonical: str, tf: str, *, zone: dict[str, Any], message: str, explanation: list[str], extra: Optional[dict[str, Any]] = None) -> None:
        """Feed record (SQLite + daily JSONL). Notifications are decided by the idea tracker only."""
        # Alert-feed protections: suppress per-symbol alerts for muted (canonical, tf).
        # Broadcast records (symbol == "*": killzones, daily/weekly reports) are exempt.
        if kind != "DST_TRADE_CLOSED" and canonical != "*" and self.prot_mgr.is_muted(canonical, tf):
            logger.debug("protection muted alert for %s %s (%s)", canonical, tf, kind)
            return
        key = f"{symbol}|{tf}|{(extra or {}).get('idea_id') or zone.get('zone_id')}|{kind}|{(extra or {}).get('state') or ''}"
        if kind in self.DEDUP_KINDS and self.store.last_alert_at(key):
            self.stats["dedup_drops"] = self.stats.get("dedup_drops", 0) + 1
            logger.info("feed dedup drop: kind=%s key=%s", kind, key)
            return
        alert = {
            "schema_version": 1, "alert_key": key, "type": kind, "severity": SEVERITY.get(kind, "info"), "symbol": symbol, "canonical_symbol": canonical, "timeframe": tf,
            "zone_id": zone.get("zone_id"), "zone_kind": zone.get("kind"), "bias": zone.get("bias"), "score": int(zone.get("score") or 0), "message": message,
            "explanation": list(explanation), "chart_ref": {"symbol": symbol, "timeframe": tf, "zone_id": zone.get("zone_id"), "idea_id": (extra or {}).get("idea_id")},
            "created_at": datetime.now().isoformat(timespec="seconds"), **(extra or {}),
        }
        if not self.store.append_alert(alert, cooldown_seconds=0):
            return
        if kind in MARKET_ALERT_KINDS or kind.startswith("IDEA_"):
            self._mark_stall_market_alert()
            self._mark_stall_progress()
        self.stats["alerts"] += 1
        self._append_jsonl(alert)
        logger.info("%s %s %s %s", kind, symbol, tf, message)

    def _append_jsonl(self, alert: dict[str, Any]) -> None:
        # F6: rotacao diaria (evita append-only infinito de 14MB+/15d).
        try:
            day = datetime.now().date().isoformat()
            path = Path(config.DATA_DIR) / "ict" / f"alerts-{day}.v1.jsonl"
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(alert, ensure_ascii=False, default=str) + "\n")
            legacy = Path(config.DATA_DIR) / "ict" / "alerts.v1.jsonl"
            try:
                with legacy.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(alert, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass
        except OSError:
            logger.debug("alerts.jsonl append failed", exc_info=True)

    def context_status(self) -> dict[str, Any]:
        """Health of the market-context producer (fail-open, never silent)."""
        ctx_errors = [e for e in self.errors if e.startswith("market_context(") or e.startswith("kv_context(")]
        return {"enabled": bool(config.ICT_CONTEXT_ENABLED),
                "candles": int(config.ICT_CONTEXT_CANDLES),
                "atr_lookback": int(config.ICT_CONTEXT_ATR_PERCENTILE_LOOKBACK),
                "last_error": (ctx_errors[-1].split(": ", 1)[-1] if ctx_errors else None),
                "states": dict(self.context_states)}

    def publish_status(self, state: str, error: Optional[str] = None) -> None:
        try:
            mode = self.worker_mode()
        except Exception:
            mode = "unknown"
        # A live heartbeat with no resolvable universe / no market progress is
        # not a healthy run, even when the bridge snapshot itself is fine.
        if state == "RUNNING" and (self.universe_error or self._stall_active):
            state = "DEGRADED"
            error = error or self._stall_last_message or self.universe_error
        notifier_status = self.notifier.status() if hasattr(self.notifier, "status") else None
        # Watermark summary (Fase 1): progresso real por símbolo/TF, separado de
        # `state` (atividade de processo). Mercado aberto = ticks frescos.
        market_open = mode == "full"
        _now_epoch = time.time()
        _wm_rows = []
        for (_sym, _tf), _wm in self._watermarks.items():
            _wm_rows.append(classify_watermark_row(
                _wm, market_open=market_open, now_epoch=_now_epoch, offset=self.offset(),
                sessions=config.ICT_MARKET_SESSIONS, canonical_symbol=self.symbols.get(_sym)))
        _wm_summary = watermark_mod.summary(_wm_rows, market_open=market_open, now_epoch=_now_epoch)
        try:
            from services.ict import drift as _drift
            _drift_report = _drift.drift_report(
                self.store.ideas_for_training(sources=("live",)),
                recent_n=int(getattr(config, "ICT_PROT_DRIFT_RECENT_N", 20)),
                min_n=int(getattr(config, "ICT_PROT_DRIFT_MIN_N", 30)))
            _drift_summary = {"groups": _drift_report["total_groups"],
                              "kill_candidates": [f"{r['symbol']}/{r['timeframe']}" for r in _drift_report["kill_candidates"][:50]],
                              "rule_enabled": bool(getattr(config, "ICT_PROT_DRIFT_ENABLED", False))}
        except Exception:  # noqa: BLE001 - drift nunca quebra o status
            _drift_summary = {"groups": 0, "kill_candidates": [], "rule_enabled": bool(getattr(config, "ICT_PROT_DRIFT_ENABLED", False))}
        self.store.set_value("ict_worker_status", {
            "state": state, "mode": mode, "pid": os.getpid(), "updated_at": datetime.now().isoformat(timespec="seconds"),
            "heartbeat_at": watermark_mod.utc_now_iso(), "cycles": self.cycles, "timeframes": self.timeframes, "htf": self.htf,
            "server_utc_offset_hours": self.offset(), "engine_version": engine.ENGINE_VERSION,
            "universe": {"mapped": len(self.symbols), "unmapped": sum(1 for i in self.mapping.values() if i["status"] == "unmapped"), "total": len(self.mapping),
                         "desired": self.universe_desired_count, "catalog_symbols": self.universe_catalog_count,
                         "unresolved": list(self.universe_unresolved[:50]), "error": self.universe_error},
            "stall_watchdog": {"enabled": bool(getattr(config, "ICT_STALL_WATCHDOG_ENABLED", True)), "stalled": self._stall_active,
                               "reason": self._stall_last_reason or None, "message": self._stall_last_message or None,
                               "last_progress_at": self._iso_from_epoch(self._stall_last_progress_at),
                               "last_market_alert_at": self._iso_from_epoch(self._stall_last_market_alert_at),
                               "last_stall_alert_at": self._iso_from_epoch(self._stall_last_stall_alert_at),
                               "no_progress_seconds": self._config_seconds("ICT_STALL_NO_PROGRESS_SECONDS", 900.0),
                               "no_alert_seconds": self._config_seconds("ICT_STALL_NO_ALERT_SECONDS", 5400.0),
                               "reminder_seconds": self._config_seconds("ICT_STALL_REMINDER_SECONDS", 3600.0)},
            "stats": self.stats, "ideas": self.tracker.summary(), "notifications": notifier_status,
            "protections": self.prot_mgr.status(),
            "watermarks": _wm_summary, "watermark_rows": _wm_rows[:300],
            "drift": _drift_summary,
            "context": self.context_status(),
            "error": error, "recent_errors": self.errors[-5:],
            "config": {"idea_min_score": self.tracker.min_score, "notify_min_score": self.tracker.notify_score,
                       "notify_min_exp_r": self.tracker.notify_exp_r, "min_rr_confirmed": self.tracker.min_rr_confirmed, "push_per_day": config.ICT_PUSH_PER_DAY,
                       "ntfy": bool(config.ICT_NOTIFY_NTFY), "bars": config.ICT_BARS, "engine": self.engine_config},
        })

    # ----------------------------------------------------------------- loop
    def run_cycle(self, force: bool = False) -> None:
        self._retry_done_in_cycle = False
        self._dst_attempted_in_cycle = set()
        try:
            self._run_cycle(force=force)
        finally:
            self._retry_done_in_cycle = None
            self._dst_attempted_in_cycle = None

    def _retry_pending(self) -> None:
        """Delivery recovery is independent of active ideas, MT5 and the universe."""
        if getattr(self, "_retry_done_in_cycle", None) is True:
            return
        if getattr(self, "_retry_done_in_cycle", None) is False:
            self._retry_done_in_cycle = True
        try:
            self.tracker.retry_pending(now=server_now_from_offset(self.offset()))
        except Exception as exc:
            self.errors.append(f"pending delivery: {exc}")
            logger.warning("pending delivery recovery failed: %s", exc)
        try:
            self._retry_dst_intents()
        except Exception as exc:
            self.errors.append(f"DST pending delivery: {exc}")
            logger.warning("DST pending delivery recovery failed: %s", exc)

    def _run_cycle(self, force: bool = False) -> None:
        # `recent_errors` must describe this attempt, not every outage since the process started.
        self.errors = []
        # Protections recompute from the idea store every cycle (~20 s): a cooldown
        # must start as soon as a loss resolves, not up to an hour later when the
        # universe refresh runs. Failure never stops the cycle (fail-open).
        try:
            self.prot_mgr.refresh()
        except Exception as exc:  # noqa: BLE001 - protections never break the worker
            # Fail-open: unknown protection state must not keep suppressing alerts.
            self.prot_mgr.reset()
            self.errors.append(f"protections: {exc}")
            logger.warning("protection refresh failed: %s", exc, exc_info=True)
        self._retry_pending()
        # Killzone time is calendar-based, not market-data-based. Keep its
        # desktop schedule alive while MT5 is temporarily unavailable, using
        # the last known broker offset (or the configured fallback).
        try:
            offset = self.offset()
            self._killzone_alerts(server_now_from_offset(offset), offset)
        except Exception as exc:  # noqa: BLE001 - schedule must not stop analysis
            self.errors.append(f"killzone schedule: {exc}")
            logger.warning("killzone schedule failed: %s", exc)
        self.maybe_vp_diagnostic()
        if not self.worker_ready():
            self.publish_status("WAITING_WORKER", "operational worker process unavailable (no snapshot)")
            return
        mode = self.worker_mode()
        try:
            self.refresh_universe(force=force)
        except Exception as exc:  # noqa: BLE001
            self.universe_error = f"universe_resolution_failed: {exc}"
            self.errors.append(f"universe: {exc}")
            self.maybe_stall_watchdog()
            self.publish_status("DEGRADED", str(exc))
            return
        context = self.contracts.context()
        for symbol in list(self.symbols):
            try:
                self.analyze_symbol(symbol, context, force=force)
            except Exception as exc:  # noqa: BLE001 - one symbol never stops the sweep
                self.errors.append(f"{symbol}: {exc}")
                logger.warning("%s analysis failed: %s", symbol, exc)
                self.store.set_ict_health(symbol, {"symbol": symbol, "canonical_symbol": self.symbols.get(symbol), "status": "error", "error": str(exc)})
                for tf in self.timeframes:
                    self._record_watermark(symbol, tf, last_attempt=watermark_mod.utc_now_iso(), ok=False, error=str(exc))
            self.track_ideas()               # M5 closes that happened during the sweep are handled right away
        self.track_ideas()
        try:
            self.poll_prices()
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"ticks: {exc}")
        self.maybe_retrain()
        self.maybe_auto_backfill()
        try:
            self.maybe_daily_summary()
            self.maybe_weekly_report()
        except Exception as exc:  # noqa: BLE001 - reports never break the cycle
            self.errors.append(f"reports: {exc}")
        self.maybe_stall_watchdog()
        self.cycles += 1
        # F5: expurgo diario (1x/dia, nunca no hot loop de 20s).
        last_prune = float(getattr(self, "_last_prune_at", 0.0) or 0.0)
        now_start = time.time()
        if now_start - last_prune > 86400:
            try:
                self.store.prune_retention(days=retention_days())
            except Exception:
                logger.debug("retention prune failed", exc_info=True)
            self._last_prune_at = now_start
        self.errors = self.errors[-50:]
        final_error = self.universe_error or self._stall_last_message or (
            None if mode == "full" else f"structural-only ({mode}): ticks stale, live prices paused"
        )
        self.publish_status("RUNNING" if mode == "full" and not final_error else "DEGRADED", final_error)

    def run(self, stop: threading.Event, once: bool = False) -> int:
        logger.info("ICT alert worker started (pid %s) timeframes=%s htf=%s engine=%s", os.getpid(), self.timeframes, self.htf, engine.ENGINE_VERSION)
        self.publish_status("STARTING")
        first = True
        while not stop.is_set():
            started = time.monotonic()
            self.run_cycle(force=first)
            first = False
            if once:
                break
            stop.wait(max(1.0, config.ICT_TICK_POLL_SECONDS - (time.monotonic() - started)))
        self.publish_status("STOPPED")
        return 0


def main(argv: Optional[list[str]] = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description="ICT/SMC alert worker (read-only, MT5-free)")
    parser.add_argument("--once", action="store_true", help="Run a single analysis cycle and exit")
    args = parser.parse_args(argv)
    if not config.ICT_ALERTS_ENABLED:
        logger.warning("ICT_ALERTS_ENABLED=false; exiting")
        return 0
    from utils.process_lock import ProcessLock
    lock = ProcessLock("ict_alert_worker", Path(config.DATA_DIR))
    if not lock.acquire():
        logger.error("another ICT alert worker is running")
        return 1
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
        return IctAlertWorker().run(stop, once=args.once)
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
