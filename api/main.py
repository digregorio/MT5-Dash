"""REST API for the MT5 console.

This process is deliberately MT5-free. The operational worker is the only
process that owns MetaTrader5; this module reads atomic snapshots and submits
idempotent commands through OperationalBridge.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, Optional

from fastapi import FastAPI, HTTPException, Query
from pydantic import BaseModel, Field

import logging

from config import (
    OPERATIONAL_ALLOW_COMMANDS,
    OPERATIONAL_API_TOKEN,
    OPERATIONAL_BRIDGE_DIR,
    OPERATIONAL_COMMAND_TIMEOUT,
    OPERATIONAL_REQUIRE_AUTH,
    OPERATIONAL_SNAPSHOT_MAX_AGE,
    SHARED_CONTEXT_MAX_AGE_SECONDS,
    SHARED_CONTRACTS_DIR,
)

logger = logging.getLogger(__name__)
from services.alert_service import AlertService
from services.data_storage import DataStorage
from services.economic_calendar_service import get_calendar_service
from services.operational_bridge import OperationalBridge
from services.instrument_identity import alias_health, canonical_symbol
from services.tp_calculator import calculate_aggregate_take_profit
from services.trade_analytics_service import TradeAnalyticsService
from services.automation_control import AutomationControl
from services.automation_repository import AutomationRepository

bridge = OperationalBridge(OPERATIONAL_BRIDGE_DIR)
storage = DataStorage()
alerts_service = AlertService(storage)
analytics_service = TradeAnalyticsService()


class Command(BaseModel):
    action: str = Field(min_length=1, max_length=64)
    payload: dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False
    request_id: Optional[str] = Field(default=None, min_length=8, max_length=128)
    wait: bool = True


class WatchlistChange(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)


class PriceAlertChange(BaseModel):
    symbol: str = Field(min_length=1, max_length=32)
    price: float = Field(gt=0)
    condition: str = Field(default="above", pattern="^(above|below|equals|cross)$")


class FinancialAlertChange(BaseModel):
    alert_type: str = Field(min_length=1, max_length=32)
    value: float
    sound: dict[str, Any] = Field(default_factory=dict)
    model_config = {"extra": "forbid"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    # API startup never initializes MT5 and never starts an operational runtime.
    app.state.bridge_only = True
    app.state.worker_contract = "operational_bridge_v1"
    yield


app = FastAPI(title="MT5 Operational Console API", version="3.0.0", lifespan=lifespan)


@app.middleware("http")
async def _auth_gate(request, call_next):
    # Fail-closed only when the operator has opted into auth. No token configured → no gate.
    if OPERATIONAL_REQUIRE_AUTH and OPERATIONAL_API_TOKEN and request.url.path.startswith("/api/"):
        # GETs are read-only; mutations require the token
        if request.method in ("POST", "PUT", "DELETE", "PATCH"):
            presented = request.headers.get("x-api-token") or request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if presented != OPERATIONAL_API_TOKEN:
                from fastapi.responses import JSONResponse
                return JSONResponse(status_code=401, content={"detail": "Missing or invalid API token"})
    return await call_next(request)


def _worker_snapshot(*, allow_stale: bool = False) -> dict[str, Any]:
    data = bridge.read_snapshot(max_age=None if allow_stale else OPERATIONAL_SNAPSHOT_MAX_AGE)
    if data is None:
        raise HTTPException(503, "Operational worker has not published a snapshot")
    if data.get("stale") and not allow_stale:
        raise HTTPException(503, "Operational worker snapshot is stale")
    return data


def _worker_snapshot_resilient() -> dict[str, Any]:
    """D0: MT5-free callers get last-good + stale flag instead of 503."""
    import time as _time
    data = bridge.read_snapshot(max_age=None)
    if data is None:
        return {'state': 'WORKER_UNAVAILABLE', 'worker_alive': False, 'connected': False,
                'running': False, 'stale_data': True, 'valid': False,
                'account': {}, 'account_last_good': {}, 'positions': [], 'positions_last_good': [],
                'automation': AutomationControl(AutomationRepository()).snapshot(worker_alive=False, mt5_connected=False),
                'journal': {}, 'error': 'Worker has not published a snapshot'}
    published = data.get("published_at")
    age = None
    try:
        age = max(0.0, _time.time() - float(published)) if isinstance(published, (int, float)) else None
    except (TypeError, ValueError):
        age = None
    data = dict(data)
    data["snapshot_age"] = age
    fresh = age is not None and age <= OPERATIONAL_SNAPSHOT_MAX_AGE and not data.get('stale')
    data['worker_alive'] = fresh and data.get('worker_alive', True) is True
    data['connected'] = bool(fresh and data.get('connected'))
    if not fresh:
        data['stale_data'] = True
        data['state'] = 'WORKER_UNAVAILABLE'
        data['running'] = False
        if data.get('last_ok_age') is not None and age is not None:
            data['last_ok_age'] += age
    # Backfill new D0 fields for old snapshots written before the upgrade.
    data.setdefault("worker_alive", True)
    data.setdefault("stale_data", bool(data.get("stale")))
    if data.get("last_ok_age") is None and age is not None and not data.get("connected"):
        data["last_ok_age"] = age
    if data.get("account_last_good") is None:
        data["account_last_good"] = data.get("account", {})
    if data.get("positions_last_good") is None:
        data["positions_last_good"] = data.get("positions", [])
    return data


def _command(action: str, payload: Optional[dict[str, Any]] = None, *, wait: bool = True, request_id: Optional[str] = None) -> dict[str, Any]:
    queued = bridge.submit_command(action, payload or {}, request_id=request_id)
    if not wait:
        return {"status": "queued", "command": queued}
    result = bridge.wait_for_result(queued["id"], timeout=OPERATIONAL_COMMAND_TIMEOUT)
    if result is None:
        return {"status": "pending", "command_id": queued["id"], "action": action}
    if not result.get("success"):
        raise HTTPException(400, result.get("error") or "Worker rejected command")
    return {"status": "completed", "command_id": queued["id"], "result": result.get("result")}


@app.get("/health")
def health() -> dict[str, Any]:
    import time as _time
    snapshot = bridge.read_snapshot(max_age=None)
    if snapshot is None:
        return {
            "ok": False,
            "state": "WORKER_UNAVAILABLE",
            "connected": False,
            "worker": False,
            "worker_alive": False,
            "mt5_connected": False,
            "snapshot_age": None,
            "last_ok_age": None,
            "degraded": True,
            "error": "Operational worker has not published a snapshot",
            "commands_enabled": OPERATIONAL_ALLOW_COMMANDS,
            "bridge_only": True,
        }
    now = _time.time()
    try:
        age = max(0.0, now - float(snapshot.get("published_at", now)))
    except (TypeError, ValueError):
        age = None
    fresh = age is not None and age <= OPERATIONAL_SNAPSHOT_MAX_AGE and not snapshot.get("stale")
    connected = bool(snapshot.get("connected"))
    state = snapshot.get("state", "UNKNOWN")
    worker_alive = bool(fresh and snapshot.get("worker_alive", True))
    connected = bool(worker_alive and connected)
    if not worker_alive:
        state = 'WORKER_UNAVAILABLE'
    ok = bool(fresh and state == "MONITORING" and connected)
    degraded = not ok and worker_alive
    return {
        "ok": ok,
        "state": state,
        "connected": connected,
        "mt5_connected": connected,
        "worker": worker_alive,
        "worker_alive": worker_alive,
        "snapshot_age": age,
        "last_ok_age": snapshot.get("last_ok_age"),
        "per_section_age": snapshot.get("per_section_age"),
        "stale_data": bool(snapshot.get("stale_data", snapshot.get("stale"))),
        "degraded": degraded,
        "poll_thread_alive": snapshot.get("poll_thread_alive", True),
        "mt5_queues": snapshot.get("mt5_queues", {}),
        "error": snapshot.get("error"),
        "commands_enabled": OPERATIONAL_ALLOW_COMMANDS,
        "bridge_only": True,
    }


@app.get("/api/snapshot")
def get_snapshot() -> dict[str, Any]:
    # D0: serve last-good with stale_data flag instead of 503.
    return _worker_snapshot_resilient()


@app.get("/api/account")
def account() -> dict[str, Any]:
    return _worker_snapshot_resilient()["account"]


@app.get("/api/positions")
def positions() -> dict[str, Any]:
    data = _worker_snapshot_resilient()
    items = data["positions"]
    return {"items": items, "count": len(items), "stale_data": data.get("stale_data"), "last_ok_age": data.get("last_ok_age")}


@app.get("/api/positions/stats")
def position_stats() -> dict[str, Any]:
    items = _worker_snapshot_resilient()["positions"]
    profits = [float(item.get("profit", 0) or 0) for item in items]
    return {
        "total_positions": len(items),
        "total_profit": sum(profits),
        "buy_positions": sum(item.get("type") == "Buy" for item in items),
        "sell_positions": sum(item.get("type") == "Sell" for item in items),
        "profitable_count": sum(value > 0 for value in profits),
        "losing_count": sum(value <= 0 for value in profits),
        "symbols_count": len({item.get("symbol") for item in items}),
    }


@app.get("/api/history")
def history(limit: int = Query(500, ge=1, le=5000), cycle: bool = Query(False, description="cycle=true scopes the curve to the current operation cycle")):
    """Operational curve. cycle=true starts at the current operation cycle
    (auto-reset on every new trade), so the chart follows the live trade."""
    op_cycle = storage.load_operation_cycle()
    # Cycle membership (every ticket the operation ever held) is worker-internal.
    op_cycle = {key: value for key, value in op_cycle.items() if key != "known_tickets"} if isinstance(op_cycle, dict) else {}
    started = op_cycle.get("started_at")
    if cycle and started:
        items = storage.sql.list_snapshots(limit=limit, start=started)
        # list_snapshots returns newest-first; keep that order for the UI.
        return {"items": items, "cycle": op_cycle, "scoped": True}
    return {"items": storage.get_trade_history(limit=limit), "cycle": op_cycle, "scoped": False}


@app.get("/api/profit/by-asset")
def profit_by_asset() -> dict[str, Any]:
    values: dict[str, float] = {}
    for item in _worker_snapshot_resilient()["positions"]:
        symbol = str(item.get("symbol", "UNKNOWN"))
        try:
            values[symbol] = values.get(symbol, 0.0) + float(item.get("profit", 0) or 0)
        except (TypeError, ValueError) as exc:
            logger.warning("Skipping corrupt profit value for %s: %r (%s)", symbol, item.get("profit"), exc)
    return {"items": values}


@app.get("/api/trade-journal")
def journal(limit: int = Query(200, ge=1, le=200), status: str = "all", symbol: Optional[str] = None):
    data = _worker_snapshot_resilient().get("journal", {})
    items = data.get("items", [])
    if status.lower() != "all":
        items = [item for item in items if item.get("status") == status.lower()]
    if symbol:
        items = [item for item in items if str(item.get("symbol", "")).upper() == symbol.upper()]
    return {"items": items[:limit], "statistics": data.get("statistics", {})}


@app.get("/api/trade-journal/{trade_id}")
def journal_detail(trade_id: str):
    item = next((item for item in _worker_snapshot_resilient().get("journal", {}).get("items", []) if item.get("trade_id") == trade_id), None)
    if item is None:
        raise HTTPException(404, "Trade not found in current snapshot")
    return item


def _filtered_trades(broker: Optional[str], account_key: Optional[str], asset: Optional[str], direction: Optional[str],
                     date_from: Optional[str], date_to: Optional[str], session: Optional[str], include_journal: bool) -> list[dict[str, Any]]:
    items = storage.load_historical_trades()
    if include_journal:
        # D4: dedupe by (account_key, position_id, exit_time) — ticket alone is
        # reusable across brokers/years and collided inter-broker.
        def _identity(i: dict[str, Any]) -> tuple[str, str, str]:
            return (str((i.get("account") or {}).get("account_key")),
                    str(i.get("position_id")),
                    str(i.get("exit_time") or "")[:16])
        seen = {_identity(i) for i in items}
        journal = storage.load_trade_journal()
        records = journal.get("trades", []) if isinstance(journal, dict) else []
        for record in records if isinstance(records, list) else []:
            if not isinstance(record, dict) or record.get("status") != "closed":
                continue
            identity = record.get("account_identity") or {}
            key = (str(identity.get("account_key")), str(record.get("position_id")),
                   str(record.get("exit_time") or "")[:16])
            if key in seen:
                continue
            items.append({**record, "account": identity, "source": "journal"})
    return TradeAnalyticsService.filter_trades(items, broker=broker, account_key=account_key, asset=asset, direction=direction,
                                               date_from=date_from, date_to=date_to, session=session)


@app.get("/api/trade-history")
def trade_history(limit: int = Query(100, ge=1, le=50000), offset: int = Query(0, ge=0),
                  broker: Optional[str] = None, account_key: Optional[str] = None,
                  asset: Optional[str] = None, direction: Optional[str] = None, date_from: Optional[str] = None,
                  date_to: Optional[str] = None, session: Optional[str] = None):
    # D4: paginated (limit/offset) so the UI never pulls 10y at once.
    items = _filtered_trades(broker, account_key, asset, direction, date_from, date_to, session, include_journal=False)
    items.sort(key=lambda item: str(item.get("exit_time") or ""), reverse=True)
    total = len(items)
    page = items[offset:offset + limit]
    # D4 compat: legacy callers passed limit=300/500 expecting the first page.
    return {"items": page, "count": total, "limit": limit, "offset": offset,
            "sync": storage.load_history_sync_metadata()}


@app.get("/api/trade-analytics")
def trade_analytics(broker: Optional[str] = None, account_key: Optional[str] = None, asset: Optional[str] = None,
                    direction: Optional[str] = None, date_from: Optional[str] = None, date_to: Optional[str] = None,
                    session: Optional[str] = None, include_journal: bool = True):
    items = _filtered_trades(broker, account_key, asset, direction, date_from, date_to, session, include_journal)
    return analytics_service.analyze(items, storage.load_history_sync_metadata())


@app.get("/api/trade-analytics/filters")
def trade_analytics_filters():
    items = storage.load_historical_trades()
    accounts: dict[str, dict[str, Any]] = {}
    for item in items:
        account = item.get("account") or {}
        key = account.get("account_key")
        if key and key not in accounts:
            accounts[key] = {"account_key": key, "broker": account.get("broker"), "login": account.get("login"), "server": account.get("server"), "currency": account.get("currency")}
    return {
        "accounts": sorted(accounts.values(), key=lambda a: str(a["account_key"])),
        "brokers": sorted({str((i.get("account") or {}).get("broker")) for i in items if (i.get("account") or {}).get("broker")}),
        "assets": sorted({str(i.get("canonical_symbol")) for i in items if i.get("canonical_symbol")}),
        "sessions": ["asia", "london", "overlap", "new_york", "off_hours"],
        "aliases": alias_health(),
        "sync": storage.load_history_sync_metadata(),
    }


@app.post("/api/trade-history/sync")
def sync_trade_history(days: int = Query(3650, ge=1, le=7300), wait: bool = Query(False, description="wait=true blocks up to 30s (legacy); default async with job_id")):
    """SYNC_HISTORY via bridge. Default async: returns job_id immediately so the
    10-year MT5 sync never freezes the page; poll GET /api/trade-history/sync/{job_id}."""
    if not OPERATIONAL_ALLOW_COMMANDS:
        raise HTTPException(403, "Operational commands are disabled")
    if wait:
        return _command("SYNC_HISTORY", {"days": days}, wait=True)
    queued = bridge.submit_command("SYNC_HISTORY", {"days": days})
    return {"status": "queued", "job_id": queued["id"], "action": "SYNC_HISTORY",
            "poll": f"/api/trade-history/sync/{queued['id']}", "days": days,
            "hint": "Poll the poll URL until status=completed; the worker writes history incrementally."}


@app.get("/api/trade-history/sync/{job_id}")
def sync_trade_history_status(job_id: str):
    """Poll a SYNC_HISTORY job submitted via POST /api/trade-history/sync."""
    try:
        result = bridge.read_result(bridge.validate_id(job_id))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    if result is None:
        return {"status": "pending", "job_id": job_id, "action": "SYNC_HISTORY",
                "sync": storage.load_history_sync_metadata()}
    if not result.get("success"):
        raise HTTPException(400, result.get("error") or "Worker rejected SYNC_HISTORY")
    return {"status": "completed", "job_id": job_id, "action": "SYNC_HISTORY",
            "result": result.get("result"), "sync": storage.load_history_sync_metadata()}


@app.get("/api/automation")
def automation():
    snapshot = _worker_snapshot_resilient()
    return {
        "automation": snapshot.get("automation", {}),
        "account": snapshot.get("account_last_good") or snapshot.get("account") or {},
        "positions": snapshot.get("positions_last_good") or snapshot.get("positions") or [],
        "state": snapshot.get("state"),
        "running": snapshot.get("running"),
        "connected": snapshot.get("connected"),
        "worker_alive": snapshot.get("worker_alive", True),
        "stale_data": snapshot.get("stale_data"),
        "last_ok_age": snapshot.get("last_ok_age"),
        "commands_enabled": OPERATIONAL_ALLOW_COMMANDS,
        "snapshot_age": snapshot.get('snapshot_age'),
    }


@app.get("/api/automation/events")
def automation_events(limit: int = Query(10, ge=1, le=200), offset: int = Query(0, ge=0)):
    """Latest rule transitions plus operator commands, newest first."""
    repository = AutomationRepository()
    events = repository.list_events(limit=1000, offset=0)
    audit = bridge._read_json(bridge.root / "audit.json") or {}
    actions = {"AUTOMATION_PLAN_REPLACE", "AUTOMATION_ARM", "AUTOMATION_RESET"}
    for item in audit.get("items", []) if isinstance(audit.get("items"), list) else []:
        if item.get("action") in actions:
            events.append({"event": item.get("action", "command").lower(), "at": item.get("recorded_at"),
                           "success": item.get("success"), "error": item.get("error"), "source": "worker_audit"})
    try:
        events.sort(key=lambda item: float(item.get("at") or item.get("recorded_at") or 0), reverse=True)
    except (TypeError, ValueError):
        pass
    return {"items": events[offset:offset + limit], "count": len(events), "limit": limit, "offset": offset}


@app.post("/api/automation/validate")
def validate_automation(payload: dict[str, Any]):
    """Pure dry-run validation. It never queues or mutates the MT5 worker."""
    return AutomationControl(AutomationRepository()).validate(payload)


def _require_automation_commands() -> None:
    if not OPERATIONAL_ALLOW_COMMANDS:
        raise HTTPException(403, "Operational commands are disabled")


@app.put("/api/automation/plan")
def replace_automation_plan(payload: dict[str, Any]):
    _require_automation_commands()
    validation = AutomationControl(AutomationRepository()).validate(payload)
    if not validation["valid"]:
        raise HTTPException(422, detail={"message": "Invalid automation plan", "errors": validation["errors"]})
    return _command("AUTOMATION_PLAN_REPLACE", payload)


@app.post("/api/automation/arm")
def arm_automation(payload: dict[str, Any]):
    _require_automation_commands()
    if type(payload.get('armed')) is not bool:
        raise HTTPException(422, 'armed must be boolean')
    if payload.get("armed") is True:
        snapshot = _worker_snapshot()
        if not snapshot.get("connected") or snapshot.get('stale_data') or not snapshot.get('worker_alive'):
            raise HTTPException(409, "MT5 is disconnected; automation cannot be armed")
        if not payload.get('revision'):
            raise HTTPException(422, 'plan_revision_required')
        validation = AutomationControl(AutomationRepository()).validate()
        if not validation["valid"]:
            raise HTTPException(422, detail={"message": "Invalid automation plan", "errors": validation["errors"]})
    return _command("AUTOMATION_ARM", payload)


@app.post("/api/automation/reset")
def reset_automation():
    _require_automation_commands()
    return _command("AUTOMATION_RESET", {})




@app.get("/api/watchlist")
def watchlist():
    return {"items": storage.load_watchlist()}


@app.post("/api/watchlist")
def add_watchlist(change: WatchlistChange):
    symbol = change.symbol.strip().upper()
    storage.add_to_watchlist(symbol)
    return watchlist()


@app.delete("/api/watchlist/{symbol}")
def remove_watchlist(symbol: str):
    storage.remove_from_watchlist(symbol.upper())
    return watchlist()


@app.get("/api/assets")
def assets():
    if not _worker_snapshot().get("connected"):
        raise HTTPException(503, "Worker is not connected to MT5")
    return {"items": _command("GET_ASSETS")["result"]}


@app.get("/api/assets/{symbol}")
def asset(symbol: str):
    return _command("GET_ASSET", {"symbol": symbol.upper()})["result"]


@app.get("/api/alerts")
def alerts():
    service = alerts_service
    return {
        "financial": service.get_financial_alerts(),
        "history": service.get_alert_history(limit=200),
        "price": storage.load_price_alerts(),
        "sound_enabled": service.enable_sound,
        "sound_settings": service.get_sound_settings(),
        "notification_status": service.check_notification_status(),
    }


class AlertsGlobalChange(BaseModel):
    enabled: bool


@app.put("/api/alerts/sound")
def update_all_sound(change: AlertsGlobalChange):
    config = storage.load_alerts_config()
    config.setdefault("alert_settings", {})["sound_enabled"] = change.enabled
    storage.save_alerts_config(config)
    alerts_service.enable_sound = change.enabled
    return alerts()


@app.put("/api/alerts/financial/enabled")
def update_all_financial_alerts(change: AlertsGlobalChange):
    config = storage.load_alerts_config()
    for item in config.get("financial_alerts", []):
        item["enabled"] = change.enabled
    storage.save_alerts_config(config)
    return alerts()


class SoundSettingsChange(BaseModel):
    enabled: Optional[bool] = None
    frequency: Optional[int] = Field(default=None, ge=50, le=20000)
    duration: Optional[int] = Field(default=None, ge=50, le=10000)


@app.put("/api/alerts/sound/{alert_type}")
def update_sound(alert_type: str, change: SoundSettingsChange):
    updates = change.model_dump(exclude_none=True)
    if not updates or len(alert_type) > 64:
        raise HTTPException(400, "No valid sound settings supplied")
    alerts_service.update_sound_settings(alert_type, updates)
    return alerts()


@app.post("/api/alerts/financial")
def financial_alert(change: FinancialAlertChange):
    storage.add_financial_alert(change.alert_type, change.value, change.sound)
    return alerts()


@app.delete("/api/alerts/financial/{alert_id}")
def delete_financial_alert(alert_id: str):
    storage.remove_financial_alert(alert_id)
    return alerts()


@app.post("/api/alerts/price")
def price_alert(change: PriceAlertChange):
    storage.add_price_alert({"symbol": change.symbol.strip().upper(), "price": change.price, "condition": change.condition, "enabled": True})
    return alerts()


@app.delete("/api/alerts/price/{alert_id}")
def delete_price_alert(alert_id: str):
    storage.remove_price_alert(alert_id)
    return alerts()


@app.get("/api/calendar")
def calendar(date_filter: str = "week"):
    # D1: MT5-free, self-refreshing — never 503 because the worker is down.
    service = get_calendar_service()
    try:
        service.ensure_fresh_async()
    except Exception as exc:
        logger.warning("Calendar ensure_fresh failed (serving cached): %s", exc)
    events = service.get_events(date_filter=date_filter)
    info = service.get_cache_info()
    return {"items": events.to_dict(orient="records") if not events.empty else [], "cache": info,
            "provider": info.get("provider"), "fetched_at": info.get("last_updated"),
            "stale": not info.get("has_cache")}


@app.get("/api/tp-calculator")
def tp_calculator(target_profit: float = 100.0):
    data = _worker_snapshot_resilient()
    result = calculate_aggregate_take_profit(data["positions"], target_profit)
    if isinstance(result, dict):
        result = {**result, "stale_data": data.get("stale_data"), "last_ok_age": data.get("last_ok_age")}
    return result


@app.get("/api/signals")
def signals(limit: int = 50):
    return {"items": storage.get_smart_money_signals(limit=max(1, min(limit, 500)))}


@app.get("/api/signals/archive")
def archived_signals(limit: int = 200):
    return {"items": storage.get_archived_smart_money_signals(limit=max(1, min(limit, 500)))}


@app.get("/api/diagnostics")
def diagnostics():
    snapshot = bridge.read_snapshot(max_age=None)
    return {
        "bridge_only": True,
        "worker_snapshot": snapshot,
        "commands_enabled": OPERATIONAL_ALLOW_COMMANDS,
        "bridge_dir": str(OPERATIONAL_BRIDGE_DIR),
        "snapshot_max_age": OPERATIONAL_SNAPSHOT_MAX_AGE,
    }


# ----------------------------------------------------------------- ICT / SMC (read-only store)
@app.get("/api/ict/health")
def ict_health():
    status = storage.sql.get_value("ict_worker_status", {"state": "NEVER_STARTED"})
    worker_snapshot = bridge.read_snapshot(max_age=None)
    fresh = bool(worker_snapshot and not worker_snapshot.get("stale") and worker_snapshot.get("connected")
                 and worker_snapshot.get("state") == "MONITORING")
    alive = bool(worker_snapshot and worker_snapshot.get("worker_alive", True))
    symbols = storage.sql.list_ict_health()
    return {
        "worker": status,
        "worker_mode": (status or {}).get("mode") if isinstance(status, dict) else None,
        "mt5_worker_ready": bool(worker_snapshot and alive),
        "mt5_ticks_fresh": fresh,
        "symbols": symbols,
        "mapped": sum(1 for s in symbols if s.get("status") == "mapped"),
        "unmapped": sum(1 for s in symbols if s.get("status") == "unmapped"),
        "errors": sum(1 for s in symbols if s.get("status") == "error"),
        "aliases": alias_health(),
        "context": _context_payload(summary_only=True),
    }


@app.get("/api/ict/zones")
def ict_zones(symbol: Optional[str] = None, timeframe: Optional[str] = None, status: str = "active", min_score: int = Query(0, ge=0, le=100), limit: int = Query(300, ge=1, le=5000)):
    return {"items": storage.sql.list_zones(symbol=symbol, timeframe=timeframe, status=status, limit=limit, min_score=min_score)}


@app.get("/api/ict/setups")
def ict_setups(symbol: Optional[str] = None, min_score: int = Query(0, ge=0, le=100), status: str = "active", limit: int = Query(100, ge=1, le=1000)):
    raw = storage.sql.list_setups(limit=max(limit * 2, limit), min_score=min_score, status=status, symbol=symbol)
    invalid = []
    valid = []
    required = ("entry", "sl", "tp1", "tp2", "zone_id", "created_bar_time")
    for setup in raw:
        missing = [key for key in required if setup.get(key) is None]
        if missing:
            invalid.append({"setup_id": setup.get("setup_id"), "symbol": setup.get("symbol"), "missing": missing,
                            "updated_at": setup.get("updated_at")})
        else:
            valid.append(setup)
    return {"items": valid[:limit], "integrity": {"requested": len(raw), "returned": min(len(valid), limit),
                                                     "excluded_invalid": len(invalid), "invalid_samples": invalid[:10]}}


@app.get("/api/ict/alerts")
def ict_alerts(since: Optional[str] = None, symbol: Optional[str] = None, type: Optional[str] = None, min_score: int = Query(0, ge=0, le=100), limit: int = Query(200, ge=1, le=2000)):  # noqa: A002 - 'type' is the public query param name
    return {"items": storage.sql.list_alerts(since=since, limit=limit, symbol=symbol, alert_type=type, min_score=min_score)}


# ---------------------------------------------------------------- ICT ideas (phases 1-2)
def _ict_offset() -> float:
    from config import MT5_SERVER_UTC_OFFSET_HOURS
    status = storage.sql.get_value("ict_worker_status", {}) or {}
    try:
        return float(status.get("server_utc_offset_hours"))
    except (TypeError, ValueError):
        return float(MT5_SERVER_UTC_OFFSET_HOURS)


def _server_to_utc(value: Any, offset: float) -> Optional[str]:
    from datetime import timedelta, timezone
    from services.ict.ideas import _dt
    t = _dt(value)
    return (t - timedelta(hours=offset)).replace(tzinfo=timezone.utc).isoformat(timespec="seconds") if t else None


def _ict_prices() -> dict[str, Any]:
    payload = storage.sql.get_value("ict_last_prices", {}) or {}
    return payload.get("prices") or {}


def _idea_deadline(idea: dict[str, Any]) -> Optional[dict[str, Any]]:
    from datetime import timedelta
    from services.ict import ideas as ict_ideas
    wait_zone, wait_confirm, hold = ict_ideas.WINDOWS.get(idea.get("timeframe"), ict_ideas.WINDOWS["H1"])
    state = idea.get("state")
    if state == "armada":
        start, span, label = idea.get("detected_at"), wait_zone, "retração até"
    elif state == "na_zona":
        start, span, label = (idea.get("zone_entry") or {}).get("at"), wait_confirm, "confirmação M5 até"
    elif state == "confirmada":
        start, span, label = (idea.get("confirmation") or {}).get("at"), hold, "tempo máximo"
    else:
        return None
    t = ict_ideas._dt(start)
    return {"label": label, "at": ict_ideas._iso(t + span)} if t else None


def _idea_live(idea: dict[str, Any], prices: dict[str, Any]) -> Optional[dict[str, Any]]:
    quote = prices.get(idea.get("symbol"))
    lv = idea.get("levels") or {}
    try:
        price, entry, stop, target = float(quote["price"]), float(lv["entry_ref"]), float(lv["stop"]), float(lv["target"])
    except (TypeError, KeyError, ValueError):
        return None
    long_ = idea.get("direction") == "long"
    sign = 1 if long_ else -1
    risk = abs(entry - stop) or None
    span = abs(target - entry) or None
    out = {"price": price, "time": quote.get("time"),
           "from_entry_r": round(sign * (price - entry) / risk, 2) if risk else None,
           "to_target_progress": round(sign * (price - entry) / span, 3) if span else None,
           "atr_from_entry": round(sign * (price - entry) / float(lv["atr"]), 2) if lv.get("atr") else None}
    conf = idea.get("confirmation") or {}
    if idea.get("state") == "confirmada" and conf.get("price") is not None:
        c_risk = abs(float(conf["price"]) - stop)
        out["open_r"] = round(sign * (price - float(conf["price"])) / c_risk, 2) if c_risk else None
    return out


def _idea_view(idea: dict[str, Any], offset: float, prices: dict[str, Any], *, full: bool = False) -> dict[str, Any]:
    from services.ict import ideas as ict_ideas
    deadline = _idea_deadline(idea)
    events = [{**e, "at_utc": _server_to_utc(e.get("at"), offset)} for e in idea.get("events") or []]
    base = {
        "detected_at_utc": _server_to_utc(idea.get("detected_at"), offset),
        "resolved_at_utc": _server_to_utc(idea.get("resolved_at"), offset),
        "state_label": ict_ideas.STATE_LABEL.get(idea.get("state"), idea.get("state")),
        "deadline": {**deadline, "at_utc": _server_to_utc(deadline["at"], offset)} if deadline else None,
        "live": _idea_live(idea, prices) if idea.get("state") in ict_ideas.ACTIVE_STATES else None,
        "events": events,
        "rr": (idea.get("features") or {}).get("rr"),
    }
    if full:
        return {**idea, **base}
    keys = ("idea_id", "source", "symbol", "canonical_symbol", "timeframe", "direction", "bias", "tier", "score", "state", "state_reason",
            "detected_at", "resolved_at", "zone", "levels", "probability", "confirmation", "zone_entry", "trade", "limit_trade", "outcome",
            "result_r", "limit_outcome", "limit_r", "notified", "eligible", "fresh", "digits", "killzone", "m5_coverage", "engine_version",
            "confluences", "tracking", "updated_at", "features")
    out = {k: idea.get(k) for k in keys}
    lv = dict(out.get("levels") or {})
    lv.pop("targets", None)
    out["levels"] = lv
    out["confluent"] = [{k: c.get(k) for k in ("setup_id", "timeframe", "zone_kind", "score", "tier")} for c in idea.get("confluent") or []]
    return {**out, **base}


_STATE_ORDER = {"confirmada": 0, "na_zona": 1, "armada": 2}


@app.get("/api/ict/ideas")
def ict_ideas_list(scope: str = Query("board", pattern="^(board|history)$"), source: str = Query("live", pattern="^(live|replay)$"),
                   symbol: Optional[str] = None, timeframe: Optional[str] = None, state: Optional[str] = None,
                   days: int = Query(3, ge=1, le=120), limit: int = Query(300, ge=1, le=2000)):
    """``board``: ideas in progress plus those resolved in the last ``days``; ``history``: everything, newest first."""
    from datetime import datetime, timedelta
    from services.ict.ideas import FINAL_STATES
    from services.trade_enrichment import server_now
    offset = _ict_offset()
    prices = _ict_prices()
    states = [s for s in (state or "").split(",") if s]
    if scope == "board":
        active = storage.sql.list_ideas(source=source, symbol=symbol, timeframe=timeframe, states=states or ["armada", "na_zona", "confirmada"],
                                        limit=limit)
        since = (server_now(offset) - timedelta(days=days)).isoformat(timespec="seconds")
        recent = [] if states else storage.sql.list_ideas(source=source, symbol=symbol, timeframe=timeframe, states=list(FINAL_STATES),
                                                          resolved_since=since, limit=limit)
        # Within a state: what would notify first (eligible), then the confluence score, then the model's expected R.
        active.sort(key=lambda i: (_STATE_ORDER.get(i.get("state"), 9), not i.get("eligible"), -int(i.get("score") or 0),
                                   -float(((i.get("probability") or {}).get("exp_r")) or -9)))
        recent.sort(key=lambda i: str(i.get("resolved_at") or i.get("detected_at") or ""), reverse=True)
        items = active + recent
    else:
        items = storage.sql.list_ideas(source=source, symbol=symbol, timeframe=timeframe, states=states or None, limit=limit)
    prices_meta = storage.sql.get_value("ict_last_prices", {}) or {}
    return {"items": [_idea_view(i, offset, prices) for i in items], "counts": storage.sql.idea_counts(source),
            "server_utc_offset_hours": offset, "prices_updated_at": prices_meta.get("updated_at"),
            "generated_at": datetime.now().isoformat(timespec="seconds")}


@app.get("/api/ict/ideas/{idea_id}")
def ict_idea_detail(idea_id: str):
    idea = storage.sql.get_idea(idea_id)
    if idea is None:
        raise HTTPException(404, "Idea not found")
    offset = _ict_offset()
    view = _idea_view(idea, offset, _ict_prices(), full=True)
    history = [i for i in storage.sql.list_ideas(source=idea.get("source") or "live", symbol=idea.get("symbol"), limit=60)
               if i.get("idea_id") != idea_id and i.get("state") not in _STATE_ORDER][:12]
    view["symbol_history"] = [_idea_view(i, offset, {}) for i in history]
    return view


def _stats_by(rows: list[dict[str, Any]], key, kind: str) -> list[dict[str, Any]]:
    from services.ict.ideas import outcome_stats
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(key(row)), []).append(row)
    out = [{"group": name, **outcome_stats(items, kind)} for name, items in groups.items()]
    return sorted((g for g in out if g["n"]), key=lambda g: -g["n"])


@app.get("/api/ict/track-record")
def ict_track_record(days: int = Query(90, ge=1, le=3650)):
    """Measured results of the ideas: live (M5 entry and limit entry) and the historical replay."""
    from datetime import datetime, timedelta
    from services.ict import calibration as ict_calibration
    from services.ict.ideas import outcome_stats
    since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    sections: dict[str, Any] = {}
    for source in ("live", "replay"):
        rows = storage.sql.ideas_for_training((source,))
        if source == "live":
            rows = [r for r in rows if str(r.get("detected_at") or "") >= since]
        tier = lambda r: ict_calibration.tier_of(r.get("score"))  # noqa: E731
        sections[source] = {kind: {"all": outcome_stats(rows, kind),
                                   "by_timeframe": _stats_by(rows, lambda r: r.get("timeframe"), kind),
                                   "by_tier": _stats_by(rows, tier, kind),
                                   "by_direction": _stats_by(rows, lambda r: r.get("direction"), kind),
                                   "by_zone": _stats_by(rows, lambda r: (r.get("features") or {}).get("zone_kind"), kind),
                                   "by_pool": _stats_by(rows, lambda r: (r.get("features") or {}).get("pool_class"), kind)}
                            for kind in ("m5", "limit")}
        sections[source]["counts"] = storage.sql.idea_counts(source)
    models = storage.sql.get_value("ict_calibration_models", {}) or {}
    calibration = {kind: {k: m.get(k) for k in ("kind", "trained_at", "n", "ship", "gate_ready", "reason", "base_rate", "validation", "top_features")}
                   for kind, m in models.items() if isinstance(m, dict)}
    offset = _ict_offset()
    recent = [_idea_view(i, offset, {}) for i in storage.sql.list_ideas(source="live", states=["alvo", "stop", "tempo"], limit=30)]
    status = storage.sql.get_value("ict_worker_status", {}) or {}
    return {"days": days, "live": sections["live"], "replay": sections["replay"], "calibration": calibration,
            "backfill": storage.sql.get_value("ict_backfill_report", None), "recent_trades": recent,
            "notifications": status.get("notifications"), "config": status.get("config"),
            "definition": "sucesso = alvo de liquidez antes do stop; M5 = entrada no fechamento que confirma; limite = ordem na borda da zona"}


def _intact_pools(bars: list[dict[str, Any]], pools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Liquidity still resting at the last bar (no bar traded through it after it formed)."""
    from services.ict.engine import pool_class
    out = []
    for pool in pools:
        try:
            price, start = float(pool["price"]), int(pool.get("index", 0)) + 1
        except (KeyError, TypeError, ValueError):
            continue
        after = bars[start:]
        if after:
            taken = max(float(b["high"]) for b in after) >= price if pool.get("side") == "buy_side" else min(float(b["low"]) for b in after) <= price
            if taken:
                continue
        out.append({"name": pool.get("kind"), "side": pool.get("side"), "price": price, "time": pool.get("time"), "class": pool_class(pool.get("kind"))})
    return out


@app.get("/api/ict/chart")
def ict_chart(symbol: str, timeframe: str = "M15", count: int = Query(200, ge=50, le=1000), idea_id: Optional[str] = None):
    """Bars plus the engine's reading of them; with ``idea_id`` the window frames that idea and carries its levels.

    Live bars come from the worker; persisted closed bars are the fallback (MT5 down) and the only
    source for past ideas and for M5.
    """
    from datetime import timedelta
    import config as app_config
    from services.ict import engine as ict_engine
    from services.ict import ideas as ict_ideas
    timeframe = timeframe.upper()
    requested_symbol = symbol
    offset = _ict_offset()
    idea = storage.sql.get_idea(idea_id) if idea_id else None
    if idea_id and idea is None:
        raise HTTPException(404, "Idea not found")
    if idea is not None:
        symbol = idea["symbol"]
    minutes = ict_ideas.TF_MINUTES.get(timeframe, 15)
    window: Optional[tuple[str, Optional[str]]] = None
    if idea is not None:
        anchors = [ict_ideas._dt(t) for t in ((idea.get("zone") or {}).get("time"), (idea.get("sweep") or {}).get("time"), idea.get("detected_at"))]
        start = min((a for a in anchors if a), default=None)
        end = ict_ideas._dt(idea.get("resolved_at")) if idea.get("state") in ict_ideas.FINAL_STATES else None
        if start is not None:
            window = (ict_ideas._iso(start - timedelta(minutes=minutes * 80)), ict_ideas._iso(end + timedelta(minutes=minutes * 40)) if end else None)

    def cached_for(sym: str) -> list[dict[str, Any]]:
        if window is None:
            return storage.sql.list_bars(sym, timeframe, limit=count)
        rows = storage.sql.list_bars_since(sym, timeframe, window[0], limit=1500)
        rows = [b for b in rows if window[1] is None or str(b.get("time")) <= window[1]]
        return rows[-1000:]

    cached = cached_for(symbol)
    # A broker can expose one canonical instrument under several symbols over time: resolve
    # that identity before declaring the chart unavailable.
    if not cached:
        canonical = canonical_symbol(symbol)
        rows = sorted(storage.sql.list_ict_health(), key=lambda row: str(row.get("analyzed_at") or row.get("updated_at") or ""), reverse=True)
        for row in rows:
            candidate = row.get("symbol")
            if row.get("status") == "mapped" and candidate and candidate != symbol and canonical_symbol(candidate) == canonical:
                cached = cached_for(candidate)
                if cached:
                    symbol = candidate
                    break
    data = None
    live_window = window is None or window[1] is None
    if live_window and timeframe != "M5":
        try:
            snapshot = _worker_snapshot_resilient()
            if snapshot.get("connected"):
                result = _command("GET_RATES", {"symbol": symbol, "timeframe": timeframe, "count": count})
                data = result.get("result") if result.get("status") == "completed" else None
        except HTTPException:
            data = None
    bars = cached
    if isinstance(data, dict) and data.get("bars"):
        fresh = data["bars"]
        if window is not None and cached:
            merged = {str(b["time"]): b for b in cached}
            merged.update({str(b["time"]): b for b in fresh})
            bars = [merged[k] for k in sorted(merged)][-1000:]
        else:
            bars = fresh
    source = "worker" if isinstance(data, dict) and data.get("bars") else "sqlite_last_good"
    if not bars:
        raise HTTPException(404, "No cached ICT bars for this symbol and timeframe")
    htf_bias = None
    try:
        for row in storage.sql.list_ict_health():
            if str(row.get("symbol") or "").upper() == symbol.upper() and row.get("bias") in {"bullish", "bearish"}:
                htf_bias = row.get("bias")
                break
    except Exception as exc:  # noqa: BLE001
        logger.debug("HTF bias lookup failed, falling back to structure: %s", exc)
    engine_config = dict(getattr(app_config, "ICT_ENGINE_CONFIG", {}) or {})
    h4 = storage.sql.list_bars(symbol, "H4", limit=400) if timeframe != "H4" else bars[-400:]
    tail = bars[-400:]
    analysis = ict_engine.analyze_timeframe(symbol, timeframe, tail, bias=htf_bias, self_bias=htf_bias is None, config=engine_config,
                                            context={"server_utc_offset_hours": offset},
                                            ref_levels=ict_engine.reference_levels(h4) if h4 else None)
    zones = storage.sql.list_zones(symbol=symbol, timeframe=timeframe, status="active", limit=100) if timeframe != "M5" else []
    killzones = []
    if minutes <= 60:
        killzones = [{"name": w["name"], "start": w["start_time"], "end": w["end_time"], "high": w["high"], "low": w["low"], "closed": w["closed"]}
                     for w in ict_engine.killzone_windows(tail, offset)]
    idea_overlay = None
    if idea is not None:
        idea_overlay = {k: idea.get(k) for k in ("idea_id", "timeframe", "direction", "state", "state_reason", "zone", "levels", "confirmation",
                                                  "zone_entry", "trade", "limit_trade", "sweep", "mss", "leg", "events", "detected_at",
                                                  "resolved_at", "digits", "tier", "score", "confluent")}
    return {
        "symbol": symbol, "requested_symbol": requested_symbol, "timeframe": timeframe, "bars": bars if window is not None else bars[-count:],
        "forming": data.get("forming") if isinstance(data, dict) else None,
        "zones": zones, "source": source, "quality": "live" if source == "worker" else "stale",
        "generated_at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "server_utc_offset_hours": offset,
        "structure": analysis.get("structure"), "swings": analysis.get("swings", []), "liquidity": analysis.get("liquidity", []),
        "intact_liquidity": _intact_pools(tail, analysis.get("liquidity", [])), "sweeps": analysis.get("sweeps", []),
        "dealing_range": analysis.get("dealing_range"), "setups": analysis.get("setups", []), "atr": analysis.get("atr"), "bias": analysis.get("bias"),
        "bias_source": analysis.get("bias_source"), "htf_bias": htf_bias, "htf_bias_source": "health" if htf_bias is not None else "structure",
        "killzones": killzones, "idea": idea_overlay, "price": (_ict_prices().get(symbol) or {}).get("price"),
    }


@app.get("/api/ict/hit-rate")
def ict_hit_rate():
    """Did executed trades enter inside a stored zone? Base metric for a future backtest."""
    trades = storage.load_historical_trades()
    zones = storage.sql.list_zones(status="all", limit=5000)
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for zone in zones:
        by_symbol.setdefault(str(zone.get("canonical_symbol") or zone.get("symbol")), []).append(zone)
    matched, aligned, wins_in_zone, wins_out = 0, 0, 0, 0
    considered = 0
    for trade in trades:
        price = trade.get("entry_price")
        if price is None:
            continue
        considered += 1
        candidates = by_symbol.get(str(trade.get("canonical_symbol")), [])
        inside = [z for z in candidates if z.get("bottom") is not None and z["bottom"] <= float(price) <= z["top"] and str(z.get("created_bar_time") or z.get("time") or "") <= str(trade.get("entry_time") or "")]
        if inside:
            matched += 1
            direction = "bullish" if str(trade.get("direction", "")).lower() == "buy" else "bearish"
            if any(z.get("bias") == direction for z in inside):
                aligned += 1
            if trade.get("outcome") == "WIN":
                wins_in_zone += 1
        elif trade.get("outcome") == "WIN":
            wins_out += 1
    min_n = 20
    note = "Zones only exist from the moment the alert worker started; older trades cannot match. Small samples (n<20) are not evidence."
    if considered < min_n or matched < min_n or (considered - matched) < min_n:
        note += f" Amostra abaixo do mínimo (trades={considered}, na zona={matched}, fora={considered - matched}) — taxas em muted."
    return {
        "trades_considered": considered, "entries_in_zone": matched, "entries_aligned_with_zone_bias": aligned,
        "win_rate_in_zone": round(wins_in_zone / matched * 100, 2) if matched else None,
        "win_rate_outside_zone": round(wins_out / (considered - matched) * 100, 2) if considered - matched else None,
        "sample_warning": considered < min_n or matched < min_n or (considered - matched) < min_n,
        "min_n": min_n,
        "note": note,
    }


# ----------------------------------------------------------------- shared contracts (EdgeFinder)
def _context_payload(summary_only: bool = False) -> dict[str, Any]:
    import json
    path = SHARED_CONTRACTS_DIR / "context.v1.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"status": "unavailable", "path": str(path)}
    if not isinstance(payload, dict) or payload.get("schema_version") != 1:
        logger.warning("context contract has unexpected schema_version %r — treating as unavailable",
                       payload.get("schema_version") if isinstance(payload, dict) else None)
        return {"status": "unavailable", "path": str(path),
                "reason": "unexpected schema_version"}
    generated = payload.get("generated_at")
    age = None
    try:
        from datetime import datetime, timezone
        parsed = datetime.fromisoformat(str(generated).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        age = (datetime.now(tz=timezone.utc) - parsed).total_seconds()
    except (TypeError, ValueError):
        pass
    status = payload.get("status", "unknown")
    scores = payload.get("scores", []) or []
    # E0: never trust a live label when scores are fixture-backed.
    live_n = sum(1 for s in scores if str((s or {}).get("quality") or "live").lower() in {"live", "delayed"})
    fixture_n = sum(1 for s in scores if str((s or {}).get("quality") or "").lower() == "fixture")
    quality_summary = payload.get("quality_summary") or {"live": live_n, "fixture": fixture_n, "total": len(scores)}
    if scores and live_n == 0 and status in {"live", "delayed", "mixed"}:
        status = "fixture"
    effective = status if (status in {"live", "delayed", "mixed"} and age is not None and age <= SHARED_CONTEXT_MAX_AGE_SECONDS) else ("stale" if status in {"live", "delayed", "mixed"} else status)
    if effective in {"live", "mixed"} and scores and live_n == 0:
        effective = "fixture"
    summary = {"status": effective, "source_status": payload.get("status", "unknown"), "generated_at": generated, "age_seconds": age,
               "scores": len(scores), "live_scores": live_n, "fixture_scores": fixture_n,
               "events": len(payload.get("high_impact_events", [])), "warnings": (payload.get("warnings", []) or [])[:5],
               "quality_summary": quality_summary}
    if summary_only:
        return summary
    # Full payload serves only live-backed scores; fixture stays visible under items_fixture for audit.
    live_items = [s for s in scores if str((s or {}).get("quality") or "live").lower() in {"live", "delayed"}]
    return {**summary, "items": live_items, "items_fixture": [s for s in scores if s not in live_items],
            "high_impact_events": payload.get("high_impact_events", [])}


@app.get("/api/context")
def context():
    return _context_payload()


@app.get("/api/storage")
def storage_health():
    worker_status: dict[str, Any] | None = None
    worker_status_error: str | None = None
    try:
        import json as _json
        from pathlib import Path as _Path

        candidates = [
            SHARED_CONTRACTS_DIR.parent / "edgefinder-clone" / "data" / "store" / "refresh_worker_status.json",
            _Path("edgefinder-clone") / "data" / "store" / "refresh_worker_status.json",
        ]
        for candidate in candidates:
            try:
                worker_status = _json.loads(candidate.read_text(encoding="utf-8"))
                break
            except (OSError, ValueError):
                continue
        if worker_status is None:
            worker_status_error = "refresh_worker_status.json unavailable — EdgeFinder worker may be down"
    except Exception as exc:  # noqa: BLE001 - health endpoint must never 500
        worker_status_error = str(exc)
    payload: dict[str, Any] = {"sqlite": storage.storage_health(), "aliases": alias_health(),
                               "contracts_dir": str(SHARED_CONTRACTS_DIR),
                               "edgefinder_worker": worker_status, "edgefinder_worker_error": worker_status_error}
    try:
        jobs = (worker_status or {}).get("jobs") if isinstance(worker_status, dict) else None
        items = jobs.items() if isinstance(jobs, dict) else (
            [(job.get("name"), job) for job in jobs] if isinstance(jobs, list) else [])
        failures = []
        for name, job in items:
            if isinstance(job, dict) and job.get("last_error"):
                failures.append({"job": name, "last_error": job.get("last_error"),
                                 "last_run_at": job.get("last_run_at")})
        if failures:
            payload["edgefinder_failures"] = failures
        updated = (worker_status or {}).get("updated_at") if isinstance(worker_status, dict) else None
        if updated:
            try:
                from datetime import datetime, timezone
                age = (datetime.now(tz=timezone.utc) - datetime.fromisoformat(str(updated).replace("Z", "+00:00"))).total_seconds()
                payload["edgefinder_worker_age_seconds"] = age
                if age > 300:
                    payload["edgefinder_worker_stale"] = True
            except (TypeError, ValueError):
                pass
    except Exception:  # noqa: BLE001
        pass
    return payload


@app.post("/api/trade-history/export")
def export_trade_history():
    path = storage.export_trade_history_contract()
    return {"exported": str(path)}


@app.post("/api/commands")
def command(command: Command):
    if not command.confirm:
        raise HTTPException(400, "confirm=true is required")
    if not OPERATIONAL_ALLOW_COMMANDS:
        raise HTTPException(403, "Operational commands are disabled")
    try:
        return _command(command.action, command.payload, wait=command.wait, request_id=command.request_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
