"""ICT / SMC alert worker — a separate process that never touches MT5.

Data flow (§6.2):

    Dash worker (MT5 owner) --GET_RATES/GET_TICKS via bridge--> this process
    EdgeFinder contracts (shared-contracts/*.json)          --> context/universe
    this process --> SQLite (zones, setups, alerts, health) --> Dash API / UI
                 --> notifications (desktop / ntfy)
                 --> shared-contracts/zones.v1.json

Guarantees:

* zero execution surface — it only ever submits read-only commands;
* structural alerts are computed on **closed** bars; ``PRICE_*`` alerts use
  the latest tick and require a valid, fresh worker snapshot;
* dedupe + cooldown per ``(symbol, timeframe, zone_id, type)``;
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
from services.ict import engine
from services.instrument_identity import canonical_symbol, resolve_broker_symbols
from services.operational_bridge import OperationalBridge
from services.storage.sqlite_store import SQLiteStore, get_store
from services.trade_enrichment import killzone_label, parse_time, naive, server_now as server_now_from_offset

logger = logging.getLogger("ict_alert_worker")
UTC = timezone.utc

TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}
SEVERITY = {"ZONE_CREATED": "info", "PRICE_APPROACHING": "info", "PRICE_IN_ZONE": "high", "PRICE_AT_CE": "high", "SWEEP_DETECTED": "info",
            "MSS_CONFIRMED": "warning", "ZONE_INVALIDATED": "info", "KILLZONE_OPEN": "info", "SETUP_READY": "warning"}
# U2: PRICE_APPROACHING e info sem push (feed vira transicao de estado, nao spam).


def _score_band(score: int) -> tuple[int, str]:
    """Alert band (tier) for transition-based alerting.

    An id re-alerts only when it climbs into a *higher* band (low -> watch ->
    A -> A+); a setup that is born below the threshold and matures later is
    announced exactly when it crosses it (never on every cycle).
    """
    if score >= 80:
        return 3, "A+"
    if score >= 70:
        return 2, "A"
    if score >= 55:
        return 1, "watch"
    return 0, "low"


def _band_name(rank: Optional[int]) -> str:
    return {3: "A+", 2: "A", 1: "watch", 0: "low"}.get(rank or 0, "low")


class Notifier:
    """Fan-out to the existing notification providers; never raises."""

    def __init__(self) -> None:
        self.providers = []
        try:
            if config.ENABLE_DESKTOP_NOTIFICATIONS:
                from services.notifications.desktop import DesktopNotificationProvider
                self.providers.append(DesktopNotificationProvider(enabled=True, app_name="ICT Alerts"))
        except Exception:  # noqa: BLE001
            logger.debug("desktop provider unavailable", exc_info=True)
        try:
            if config.NTFY_ENABLED and config.NTFY_TOPIC:
                from services.notifications.ntfy import NtfyNotificationProvider
                self.providers.append(NtfyNotificationProvider(enabled=True, server=config.NTFY_SERVER, topic=config.NTFY_TOPIC, default_priority=config.NTFY_PRIORITY))
        except Exception:  # noqa: BLE001
            logger.debug("ntfy provider unavailable", exc_info=True)

    def send(self, title: str, message: str, severity: str) -> None:
        for provider in self.providers:
            try:
                provider.send(title, message, priority="high" if severity == "high" else "default")
            except Exception:  # noqa: BLE001
                logger.debug("notification failed via %s", getattr(provider, "name", provider), exc_info=True)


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
        return (datetime.now(tz=UTC) - generated).total_seconds()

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


class IctAlertWorker:
    def __init__(self, bridge: Optional[OperationalBridge] = None, store: Optional[SQLiteStore] = None, storage: Optional[DataStorage] = None,
                 notifier: Optional[Notifier] = None, contracts: Optional[ContractReader] = None):
        self.bridge = bridge or OperationalBridge(config.OPERATIONAL_BRIDGE_DIR)
        self.store = store or get_store()
        self.storage = storage or DataStorage()
        self.notifier = notifier or Notifier()
        self.contracts = contracts or ContractReader(config.SHARED_CONTRACTS_DIR, config.SHARED_CONTEXT_MAX_AGE_SECONDS)
        self.timeframes = [tf for tf in config.ICT_TIMEFRAMES if tf in TIMEFRAME_SECONDS] or ["H4", "H1", "M15"]
        self.htf = config.ICT_HTF_TIMEFRAME if config.ICT_HTF_TIMEFRAME in self.timeframes else self.timeframes[0]
        self.mapping: dict[str, dict[str, Any]] = {}       # canonical -> resolution
        self.symbols: dict[str, str] = {}                  # broker symbol -> canonical
        self.next_structure_run: dict[tuple[str, str], float] = {}
        self.seen: dict[tuple[str, str], dict[str, Any]] = {}   # (symbol, tf) -> {event_time, sweep_time, zone_ids}
        self.last_killzone: Optional[str] = None
        self._killzone_initialized = False
        self.last_assets_at = 0.0
        self.last_tick_poll = 0.0
        self.last_contract_export = 0.0
        self.errors: list[str] = []
        self.cycles = 0
        self.stats = {"alerts": 0, "zones": 0, "setups": 0}
        self.server_offset_hours: Optional[float] = None   # tick-derived broker offset (single source)
        self._price_day = ""
        self._price_counts: dict[str, int] = {}            # per-symbol PRICE_* daily cap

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
        # D1: structural analysis survives DEGRADED; only PRICE_* needs fresh ticks.
        snapshot = self.bridge.read_snapshot(max_age=None)
        if not snapshot:
            return False
        if snapshot.get("worker_alive") is False:
            return False
        state = snapshot.get("state")
        if state not in {"MONITORING", "DEGRADED", "MT5_UNAVAILABLE"}:
            return False
        # MT5_UNAVAILABLE still allows structural (bars-closed) work when the
        # snapshot carries last-good; proximity ticks are gated separately.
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

    # ------------------------------------------------------------- universe
    def refresh_universe(self, force: bool = False) -> None:
        now = time.time()
        if not force and now - self.last_assets_at < 3600:
            return
        canonicals = self.contracts.universe()[: config.ICT_UNIVERSE_LIMIT]
        watchlist = [str(s).upper() for s in self.storage.load_watchlist()]
        assets = self._command("GET_ASSETS", {}, timeout=30.0) or []
        broker_symbols = [a.get("symbol") for a in assets if a.get("symbol")]
        resolved = resolve_broker_symbols(canonicals, broker_symbols)
        symbols: dict[str, str] = {}
        for canonical, info in resolved.items():
            if info["broker_symbol"]:
                symbols[info["broker_symbol"]] = canonical
        available = set(broker_symbols)
        for raw in watchlist:
            if raw in available and raw not in symbols:
                symbols[raw] = canonical_symbol(raw)
                resolved.setdefault(symbols[raw], {"canonical_symbol": symbols[raw], "broker_symbol": raw, "status": "mapped", "candidates": [raw], "source": "watchlist"})
        self.mapping = resolved
        self.symbols = symbols
        self.last_assets_at = now
        for canonical, info in resolved.items():
            self.store.set_ict_health(info["broker_symbol"] or canonical, {"symbol": info["broker_symbol"], "canonical_symbol": canonical, "status": info["status"],
                                                                          "candidates": info.get("candidates", []), "source": info.get("source", "universe")})
        logger.info("universe: %d canonical, %d mapped to broker symbols, %d unmapped", len(canonicals), len(symbols), sum(1 for i in resolved.values() if i["status"] == "unmapped"))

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
            data = self._command("GET_RATES", {"symbol": symbol, "timeframe": tf, "count": config.ICT_BARS})
            bars_by_tf[tf] = data.get("bars", [])
            # Persist closed bars with the analysis store so the chart remains
            # usable from last-good while MT5 is degraded or disconnected.
            try:
                self.store.upsert_bars(symbol, tf, bars_by_tf[tf], keep=max(2000, config.ICT_BARS * 2))
            except Exception:
                logger.debug("closed-bar cache write failed for %s %s", symbol, tf, exc_info=True)
            server_offset = data.get("server_utc_offset_hours", server_offset)
            seconds = TIMEFRAME_SECONDS[tf]
            last_closed = naive(parse_time(data.get("last_closed_time")))
            # F3: alinha pelo relogio do servidor (suporta broker +5:30 etc.), nao epoch UTC.
            known_offset = float(server_offset if server_offset is not None else (self.server_offset_hours if self.server_offset_hours is not None else config.MT5_SERVER_UTC_OFFSET_HOURS))
            server_ts = now + known_offset * 3600
            # next closed bar = last_closed + 2*tf (last_closed is the open time of the closed bar); +10s grace.
            self.next_structure_run[(symbol, tf)] = now + (seconds if last_closed is None else max(30.0, seconds - (server_ts % seconds) + 10))
        offset = float(server_offset if server_offset is not None else config.MT5_SERVER_UTC_OFFSET_HOURS)
        if server_offset is not None:
            self.server_offset_hours = float(server_offset)
        computed_server_now = server_now_from_offset(offset)
        result = engine.analyze_symbol(symbol, bars_by_tf, htf=self.htf, now=computed_server_now,
                                       context={**self._context_for(canonical, context), "server_utc_offset_hours": offset})
        for tf, tf_result in result["timeframes"].items():
            if tf not in due:
                continue
            self._persist_timeframe(symbol, canonical, tf, tf_result, result["bias"])
        self.store.set_ict_health(symbol, {"symbol": symbol, "canonical_symbol": canonical, "status": "mapped", "bias": result["bias"], "best_score": result["best_score"],
                                           "last_bar_time": {tf: r.get("last_bar_time") for tf, r in result["timeframes"].items()},
                                           "bars": {tf: r.get("bars_analyzed") for tf, r in result["timeframes"].items()}, "analyzed_at": datetime.now().isoformat(timespec="seconds"),
                                           "context": context.get("status")})

    def _persist_timeframe(self, symbol: str, canonical: str, tf: str, result: dict[str, Any], bias: Optional[str]) -> None:
        key = (symbol, tf)
        seen = self.seen.setdefault(key, {"event_times": set(), "sweep_times": set(), "zone_ids": set(), "setup_ids": set(),

                                       "zone_band": {}, "setup_band": {}, "announced_zone_ids": set(), "zone_geom": {}, "initialized": False})
        seen.setdefault("announced_zone_ids", set())
        seen.setdefault("zone_geom", {})
        if result.get("status") != "ok":
            return
        zones = [{**z, "canonical_symbol": canonical, "broker_symbol": symbol, "atr_hint": result.get("atr")} for z in result["zones"]]
        setups = [{**s, "canonical_symbol": canonical, "broker_symbol": symbol} for s in result["setups"]]
        self.store.upsert_zones(zones)
        current_ids = {z["zone_id"] for z in zones}
        retired_ids = set(result.get("retired_zone_ids", []))
        # Zones closed through by price are invalidated; zones that merely fell out of the
        # engine's ranking (max_zones) are expired silently and never produce an alert.
        invalidated_now = {zid for zid in seen["zone_ids"] if zid in retired_ids}
        if invalidated_now:
            self.store.mark_zones_missing(symbol, tf, current_ids | (seen["zone_ids"] - invalidated_now), status="invalidated")
        expired = self.store.mark_zones_missing(symbol, tf, current_ids, status="expired")
        self.store.upsert_setups(setups)
        self.store.expire_setups(symbol, tf, {s["setup_id"] for s in setups})
        # One canonical instrument must have one current broker identity. When
        # a broker changes suffix or the resolver chooses a better candidate,
        # old active rows must not remain in the ranking forever.
        self.store.expire_setups_for_canonical_except(canonical, symbol, {s["setup_id"] for s in setups})
        self.stats["zones"] += len(zones)
        self.stats["setups"] += len(setups)

        events = result["structure"]["events"]
        sweeps = result["sweeps"]
        zone_band = {z["zone_id"]: _score_band(int(z.get("score") or 0)) for z in zones}
        setup_band = {s["setup_id"]: _score_band(int(s.get("score") or 0)) for s in setups}
        if seen["initialized"]:
            for zone in zones:
                zid, score = zone["zone_id"], int(zone.get("score") or 0)
                rank, name = zone_band[zid]
                prev = seen["zone_band"].get(zid)
                if score >= config.ICT_MIN_SETUP_SCORE and (prev is None or rank > prev):
                    upgrade = f" (upgrade {_band_name(prev)}->{name})" if prev is not None else ""
                    self._alert("ZONE_CREATED", symbol, canonical, tf, zone=zone,
                                message=f"{zone['kind']} {zone['bias']} {zone['bottom']:.5g}-{zone['top']:.5g} score {score} [{name}]{upgrade}",
                                explanation=zone.get("confluences", []))
                    seen["announced_zone_ids"].add(zid)
            # F17: gate simetrico — so invalida o que foi anunciado (evita obitos de zonas nunca vistas).
            for zone_id in sorted(invalidated_now):
                if zone_id not in seen["announced_zone_ids"]:
                    continue
                geom = seen["zone_geom"].get(zone_id, {})
                kind, zbias = geom.get("kind", "zone"), geom.get("bias", bias)
                top, bottom = geom.get("top"), geom.get("bottom")
                levels = f" {bottom:.5g}-{top:.5g}" if top is not None and bottom is not None else ""
                self._alert("ZONE_INVALIDATED", symbol, canonical, tf, zone={"zone_id": zone_id, "kind": kind, "bias": zbias, "score": 0},
                            message=f"{kind} {zbias or ''}{levels} invalidated by close through", explanation=["close beyond the zone extreme"])
                seen["announced_zone_ids"].discard(zone_id)
            for ev in events:
                if ev["time"] in seen["event_times"]:
                    continue
                self._alert("MSS_CONFIRMED", symbol, canonical, tf, zone={"zone_id": f"mss:{ev['time']}", "kind": ev["type"], "bias": ev["direction"], "score": 50},
                            message=f"{ev['type']} {ev['direction']} @ {ev['price']:.5g}", explanation=[f"close beyond swing {ev['swing_time']}"])
            for sw in sweeps:
                if sw["time"] in seen["sweep_times"]:
                    continue
                self._alert("SWEEP_DETECTED", symbol, canonical, tf, zone={"zone_id": f"sweep:{sw['time']}", "kind": sw["pool"], "bias": sw["direction"], "score": 60 if sw["major"] else 30},
                            message=f"Sweep of {sw['pool']} @ {sw['pool_price']:.5g} ({sw.get('raid_bars', 1)} bar(s))",
                            explanation=["wick beyond pool, close back inside"])
            for setup in setups:
                sid, score = setup["setup_id"], int(setup.get("score") or 0)
                rank, name = setup_band[sid]
                prev = seen["setup_band"].get(sid)
                if score >= config.ICT_MIN_SETUP_SCORE and (prev is None or rank > prev):
                    upgrade = f" · upgrade {_band_name(prev)}->{name}" if prev is not None else ""
                    self._alert("SETUP_READY", symbol, canonical, tf, zone={"zone_id": setup["zone_id"], "kind": setup["zone_kind"], "bias": setup["bias"], "score": score},
                                message=f"{setup['direction'].upper()} setup score {score} [{name}] · zone {setup['zone_bottom']:.5g}-{setup['zone_top']:.5g}{upgrade}",
                                explanation=setup["confluences"],
                                extra={"setup_id": setup["setup_id"], "invalidation": setup["invalidation"], "targets": setup["targets"], "tier": name})
        for z in zones:
            seen["zone_geom"][z["zone_id"]] = {"kind": z.get("kind"), "bias": z.get("bias"), "top": z.get("top"), "bottom": z.get("bottom")}
        for zid in list(seen["zone_geom"]):
            if zid not in current_ids and zid not in invalidated_now:
                seen["zone_geom"].pop(zid, None)
        seen.update({"event_times": {e["time"] for e in events}, "sweep_times": {s["time"] for s in sweeps},
                     "zone_ids": current_ids, "setup_ids": {s["setup_id"] for s in setups},
                     "zone_band": {zid: max(r for r in (seen["zone_band"].get(zid), rank) if r is not None) for zid, (rank, _) in zone_band.items()},
                     "setup_band": {sid: max(r for r in (seen["setup_band"].get(sid), rank) if r is not None) for sid, (rank, _) in setup_band.items()},
                     "initialized": True})
        if expired:
            logger.debug("%s %s: %d zones expired", symbol, tf, expired)

    # ------------------------------------------------------------ proximity
    def poll_ticks(self, context: dict[str, Any]) -> None:
        now = time.time()
        if now - self.last_tick_poll < config.ICT_TICK_POLL_SECONDS or not self.symbols:
            return
        self.last_tick_poll = now
        # D1: PRICE_* needs fresh ticks; structural work continues in DEGRADED.
        if not self.ticks_fresh():
            logger.debug("ticks stale (%s): structural-only, skipping proximity", self.worker_mode())
            return
        zones_by_symbol: dict[str, list[dict[str, Any]]] = {}
        for zone in self.store.list_zones(status="active", limit=5000, min_score=max(1, config.ICT_MIN_SETUP_SCORE - 20)):
            zones_by_symbol.setdefault(zone.get("broker_symbol") or zone.get("symbol"), []).append(zone)
        symbols = [s for s in self.symbols if s in zones_by_symbol]
        if not symbols:
            return
        ticks = (self._command("GET_TICKS", {"symbols": symbols[:200]}) or {}).get("ticks", {})
        # Single source of truth for the broker clock: the tick-derived offset
        # captured in analyze_symbol (config value is only the fallback).
        offset = float(self.server_offset_hours if self.server_offset_hours is not None else config.MT5_SERVER_UTC_OFFSET_HOURS)
        computed_server_now = server_now_from_offset(offset)
        current_kz = killzone_label(computed_server_now, offset)
        if not self._killzone_initialized:
            # Starting inside a killzone is not an "open" transition.
            self._killzone_initialized = True
        elif current_kz and current_kz != self.last_killzone:
            active = self.store.list_setups(min_score=config.ICT_MIN_SETUP_SCORE, limit=50)
            if active:
                self._alert("KILLZONE_OPEN", "*", "*", "*", zone={"zone_id": current_kz, "kind": "killzone", "bias": None, "score": 0},
                            message=f"{current_kz} open with {len(active)} active setup(s): " + ", ".join(f"{s['symbol']} {s['direction']} {s['score']}" for s in active[:5]), explanation=[])
        self.last_killzone = current_kz
        for symbol, tick in ticks.items():
            if not tick or not tick.get("bid"):
                continue
            tick_time = naive(parse_time(tick.get("time")))
            if tick_time is None:
                continue
            age = computed_server_now - tick_time
            if age > timedelta(minutes=15) or age < -timedelta(minutes=2):
                continue  # stale tick (closed market) or clock-skewed future tick -> no proximity alerts
            price = (float(tick["bid"]) + float(tick["ask"])) / 2 if tick.get("ask") else float(tick["bid"])
            zones = zones_by_symbol.get(symbol, [])
            for tf in {z.get("timeframe") for z in zones}:
                tf_zones = [z for z in zones if z.get("timeframe") == tf]
                atr_value = self._atr_hint(symbol, tf, tf_zones)
                for event in engine.proximity_events(tf_zones, price, atr_value, config.ICT_PROXIMITY_ATR):
                    zone = next(z for z in tf_zones if z["zone_id"] == event["zone_id"])
                    self._alert(event["type"], symbol, self.symbols.get(symbol, symbol), tf, zone=zone,
                                message=f"price {price:.5g} · {zone['kind']} {zone['bias']} {zone['bottom']:.5g}-{zone['top']:.5g} · dist {event['distance_atr']} ATR · score {zone.get('score', 0)}",
                                explanation=zone.get("confluences", []), extra={"price": price, "distance": event["distance"], "distance_atr": event["distance_atr"]})

    def _atr_hint(self, symbol: str, tf: str, zones: list[dict[str, Any]]) -> float:
        # ATR recorded at analysis time; zone heights are the fallback proxy (typical OB ~ 1 ATR).
        hints = [float(z["atr_hint"]) for z in zones if z.get("atr_hint")]
        if hints:
            return max(hints)
        heights = sorted(abs(z["top"] - z["bottom"]) for z in zones if z.get("top") is not None)
        return heights[len(heights) // 2] if heights else 0.0

    # --------------------------------------------------------------- alerts
    def _alert(self, kind: str, symbol: str, canonical: str, tf: str, *, zone: dict[str, Any], message: str, explanation: list[str], extra: Optional[dict[str, Any]] = None) -> None:
        key = f"{symbol}|{tf}|{zone.get('zone_id')}|{kind}"
        alert = {
            "schema_version": 1, "alert_key": key, "type": kind, "severity": SEVERITY.get(kind, "info"), "symbol": symbol, "canonical_symbol": canonical, "timeframe": tf,
            "zone_id": zone.get("zone_id"), "zone_kind": zone.get("kind"), "bias": zone.get("bias"), "score": int(zone.get("score") or 0), "message": message,
            "explanation": list(explanation), "chart_ref": {"symbol": symbol, "timeframe": tf, "zone_id": zone.get("zone_id")}, "created_at": datetime.now().isoformat(timespec="seconds"),
            **(extra or {}),
        }
        price_kind = kind in {"PRICE_APPROACHING", "PRICE_IN_ZONE", "PRICE_AT_CE"}
        if price_kind:
            day = datetime.now().date().isoformat()
            if self._price_day != day:
                self._price_day, self._price_counts = day, {}
            cap = int(getattr(config, "ICT_PRICE_ALERTS_PER_DAY", 0) or 0)
            if cap > 0 and self._price_counts.get(symbol, 0) >= cap:
                return  # teto diário por símbolo: proximidade nunca deve virar spam
        cooldown = 0 if kind in {"ZONE_CREATED", "ZONE_INVALIDATED", "MSS_CONFIRMED", "SWEEP_DETECTED", "SETUP_READY"} else config.ICT_ALERT_COOLDOWN_SECONDS
        if not self.store.append_alert(alert, cooldown_seconds=cooldown):
            return
        if price_kind:
            self._price_counts[symbol] = self._price_counts.get(symbol, 0) + 1
        self.stats["alerts"] += 1
        self._append_jsonl(alert)
        title = f"ICT {kind.replace('_', ' ').title()} · {symbol} {tf}"
        if alert["severity"] in {"warning", "high"} or kind == "SETUP_READY":
            self.notifier.send(title, message, alert["severity"])
        logger.info("%s %s", title, message)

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

    def export_zones_contract(self) -> None:
        now = time.time()
        if now - self.last_contract_export < 300:
            return
        self.last_contract_export = now
        try:
            # F7: exporta top-2000 por score mas declara total + truncamento.
            all_open = self.store.list_zones(status="active", limit=5000)
            total_open = len(all_open)
            if total_open == 5000:
                total_open = self.store.count_zones(status="active")
            zones = all_open[:2000]
            truncated = total_open > len(zones)
            payload = {"schema_version": 1, "contract": "zones", "generated_at": datetime.now(tz=UTC).isoformat(timespec="seconds"), "source": "metatrader-dash/ict_alert_worker",
                       "status": "live", "count": len(zones), "total_open": total_open, "truncated": truncated, "limit": 2000, "zones": zones,
                       "note": "Derivado de SQLite (source of truth). A API /api/ict/zones lê do SQLite; este arquivo é export."}
            path = Path(config.SHARED_CONTRACTS_DIR) / "zones.v1.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            temp = path.with_suffix(".tmp")
            temp.write_text(json.dumps(payload, ensure_ascii=False, default=str), encoding="utf-8")
            os.replace(temp, path)
        except OSError:
            logger.debug("zones contract export failed", exc_info=True)

    def publish_status(self, state: str, error: Optional[str] = None) -> None:
        try:
            mode = self.worker_mode()
        except Exception:
            mode = "unknown"
        # Note: proximity_atr kept; cooldown exposed separately (fixes swapped key).
        self.store.set_value("ict_worker_status", {
            "state": state, "mode": mode, "pid": os.getpid(), "updated_at": datetime.now().isoformat(timespec="seconds"), "cycles": self.cycles, "timeframes": self.timeframes, "htf": self.htf,
            "universe": {"mapped": len(self.symbols), "unmapped": sum(1 for i in self.mapping.values() if i["status"] == "unmapped"), "total": len(self.mapping)},
            "stats": self.stats, "error": error, "recent_errors": self.errors[-5:], "config": {"min_setup_score": config.ICT_MIN_SETUP_SCORE, "proximity_atr": config.ICT_PROXIMITY_ATR,
                                                                                                "cooldown_seconds": config.ICT_ALERT_COOLDOWN_SECONDS, "bars": config.ICT_BARS},
        })

    # ----------------------------------------------------------------- loop
    def run_cycle(self, force: bool = False) -> None:
        if not self.worker_ready():
            self.publish_status("WAITING_WORKER", "operational worker process unavailable (no snapshot)")
            return
        mode = self.worker_mode()
        try:
            self.refresh_universe(force=force)
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"universe: {exc}")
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
        try:
            self.poll_ticks(context)
        except Exception as exc:  # noqa: BLE001
            self.errors.append(f"ticks: {exc}")
        self.export_zones_contract()
        self.cycles += 1
        # F5: expurgo diario (1x/dia, nunca no hot loop de 20s).
        try:
            last_prune = float(getattr(self, "_last_prune_at", 0.0))
        except (TypeError, ValueError):
            last_prune = 0.0
        if now_start := time.time():
            if now_start - last_prune > 86400:
                try:
                    self.store.prune_retention(days=int(getattr(config, "ICT_RETENTION_DAYS", 90) or 90))
                except Exception:
                    logger.debug("retention prune failed", exc_info=True)
                self._last_prune_at = now_start
        self.errors = self.errors[-50:]
        # D1: surface degraded mode so the UI can explain suppressed PRICE_*.
        self.publish_status("RUNNING" if mode == "full" else "DEGRADED",
                            None if mode == "full" else f"structural-only ({mode}): ticks stale, PRICE_* paused")

    def run(self, stop: threading.Event, once: bool = False) -> int:
        logger.info("ICT alert worker started (pid %s) timeframes=%s htf=%s", os.getpid(), self.timeframes, self.htf)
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
