"""REST API for the MT5 console.

This process is deliberately MT5-free. The operational worker is the only
process that owns MetaTrader5; this module reads atomic snapshots and submits
idempotent commands through OperationalBridge.
"""
from __future__ import annotations

import hmac
import hashlib
import json
import uuid
from contextlib import asynccontextmanager
from datetime import datetime

from typing import Any, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Body
from pydantic import BaseModel, Field

import logging

import config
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
from services.notifications import sound_log
from services.data_storage import DataStorage
from services.economic_calendar_service import get_calendar_service
from services.operational_bridge import OperationalBridge
from services.instrument_identity import alias_health, canonical_symbol
from services.tp_calculator import calculate_aggregate_take_profit
from services.trade_analytics_service import TradeAnalyticsService
from services.automation_control import AutomationControl
from services.automation_repository import AutomationRepository
from services.dema_supertrend_strategy import DeSupertrendConfig
from services import dema_supertrend_indicators as dst_ind
from services import sweep_reversal as dst_sweep
from services import backtest_adapters
from services import backtest_contract
from services.backtest_matrix import build_matrix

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


class ValueProfileRunRequest(BaseModel):
    days: int = Field(default=90, gt=0)
    sources: list[Literal["live", "replay"]] = Field(
        default_factory=lambda: ["live", "replay"], min_length=1,
    )


class BacktestRunRequest(BaseModel):
    strategy: Literal["dst", "kst"]
    symbol: str = Field(min_length=1, max_length=32)
    timeframe: str = "M15"
    bars: int = Field(default=1500, gt=0, le=5000)
    params: dict[str, Any] = Field(default_factory=dict)
    execution: dict[str, Any] = Field(default_factory=dict)
    costs: dict[str, Any] = Field(default_factory=dict)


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
            # Constant-time compare; UTF-8 encoding keeps non-ASCII input from
            # raising TypeError (compare_digest only accepts ASCII str).
            if not hmac.compare_digest(presented.encode("utf-8"), OPERATIONAL_API_TOKEN.encode("utf-8")):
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
    killzone = {"current": None, "next": None}
    try:
        from services.trade_enrichment import killzone_status, server_now
        offset = snapshot.get("server_utc_offset_hours")
        offset = float(offset) if offset is not None else None
        if offset is None:
            import config as _cfg
            offset = float(getattr(_cfg, "MT5_SERVER_UTC_OFFSET_HOURS", 2.0))
        killzone = killzone_status(server_now(offset), offset)
    except Exception:  # noqa: BLE001 - health must never fail on session info
        pass
    # Market-moving release banner (payroll/FOMC/CPI first): the console must
    # surface the events that actually move the market, not the raw feed.
    economic_alert = None
    try:
        economic_alert = get_calendar_service().next_dashboard_event()
    except Exception:  # noqa: BLE001 - banner is best effort
        economic_alert = None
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
        "killzone": killzone,
        "economic_alert": economic_alert,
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


_market_close_cache: dict[str, Any] = {"data": None, "at": 0.0}


@app.get("/api/positions/market-close-info")
def positions_market_close_info() -> dict[str, Any]:
    """Close schedule + projected carry (swap) for every symbol with an open position.

    Backed by a 5-minute cache: the schedule changes slowly and the swap rates
    never change intraday. The bridge call is skipped entirely when the account
    is flat (nothing to warn about).
    """
    import time as _time
    snap = _worker_snapshot_resilient()
    positions = snap.get("positions_last_good") or snap.get("positions") or []
    symbols = sorted({str(p.get("symbol")) for p in positions if p.get("symbol")})
    if not symbols:
        return {"items": {}, "server_utc_offset_hours": None, "flat": True,
                "positions": [], "generated_at": None}
    import config as _cfg
    now = _time.time()
    cached = _market_close_cache["data"]
    if cached and now - _market_close_cache["at"] < 300 and set((cached.get("items") or {}).keys()) >= set(symbols):
        cached = dict(cached)
        cached["positions"] = _enrich_positions_with_close(positions, cached.get("items") or {})
        return cached
    result = _command("GET_MARKET_CLOSE_INFO", {"symbols": symbols}, wait=True)
    data = result.get("result") if isinstance(result, dict) else None
    if not isinstance(data, dict) or "items" not in (data or {}):
        raise HTTPException(502, "GET_MARKET_CLOSE_INFO failed")
    _market_close_cache["data"] = data
    _market_close_cache["at"] = now
    out = dict(data)
    out["positions"] = _enrich_positions_with_close(positions, data.get("items") or {})
    return out


def _enrich_positions_with_close(positions: list[dict[str, Any]], items: dict[str, Any]) -> list[dict[str, Any]]:
    """Join each open position with its symbol's close/swap brief (per position).

    Crypto (24/7) also returns a brief: ``close_kind='rollover'`` marks the
    nightly swap boundary (no market close), so the banner can show the carry
    for every ICT watchlist asset.
    """
    out = []
    for p in positions:
        info = items.get(str(p.get("symbol")))
        if not info:
            out.append({**p, "market_close": None})
            continue
        side = "long" if str(p.get("type")) == "Buy" else "short"
        try:
            vol = float(p.get("volume") or 0.0)
        except (TypeError, ValueError):
            vol = 0.0
        per_lot = (info.get("swap_per_lot") or {}).get(side)
        amount = None if per_lot is None else round(per_lot * vol, 2)
        out.append({
            **p,
            "market_close": {
                "close_at": info.get("close_at"),
                "close_in_minutes": info.get("close_in_minutes"),
                "close_kind": info.get("close_kind"),
                "trades_24_7": bool(info.get("trades_24_7", False)),
                "reopen_minutes": info.get("reopen_minutes"),
                "triple_swap_night": bool(info.get("triple_swap_night")),
                "swap_mode": info.get("swap_mode"),
                "swap_currency": info.get("swap_currency"),
                "swap_amount": amount,
                "swap_exact": bool(info.get("swap_exact", True)),
            },
        })
    return out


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
        journal = storage.load_trade_journal()
        records = journal.get("trades", []) if isinstance(journal, dict) else []
        for record in records if isinstance(records, list) else []:
            if not isinstance(record, dict) or record.get("status") != "closed":
                continue
            items.append({**record, "account": record.get("account_identity") or {}, "source": "journal"})
    # Account + position is stable; exit_time may change when an observed
    # journal close is reconciled with the authoritative MT5 deal close.
    # When journal rows are merged, let analyze() perform and count the final
    # deduplication; it runs after filtering and records duplicates_removed.
    if not include_journal:
        items = TradeAnalyticsService.deduplicate_trades(items)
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
    items = _filtered_trades(None, None, None, None, None, None, None, True)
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
        "currencies": sorted({str((i.get("account") or {}).get("currency") or "UNKNOWN").upper() for i in items}),
        "sessions": ["asia", "london", "overlap", "new_york", "off_hours"],
        "aliases": alias_health(),
        "sync": storage.load_history_sync_metadata(),
    }


@app.get("/api/trade-analytics/periods")
def trade_analytics_periods():
    """P&L claro por período calendário (hoje, semana, mês, ano correntes).

    Sempre sobre o histórico completo (sem filtros): é a visão "como estou
    indo" que o operador le primeiro. Semana comeca na segunda-feira; mes no
    dia 1; ano em 1/1 — datas de SAIDA (exit_time).
    """
    from datetime import date, timedelta
    items = TradeAnalyticsService.deduplicate_trades(
        _filtered_trades(None, None, None, None, None, None, None, True)
    )
    today = date.today()
    buckets = {
        "today": today.isoformat(),
        "week": (today - timedelta(days=today.weekday())).isoformat(),
        "month": today.replace(day=1).isoformat(),
        "year": today.replace(month=1, day=1).isoformat(),
    }

    def bucket(start_iso: str) -> dict[str, Any]:
        rows = [t for t in items if str(t.get("exit_time") or "")[:10] >= start_iso]
        currencies = sorted({str((t.get("account") or {}).get("currency") or "UNKNOWN").upper() for t in rows})

        def summarize(group: list[dict[str, Any]]) -> dict[str, Any]:
            net = sum(float(t.get("net_profit") or 0) for t in group)
            wins = sum(1 for t in group if str(t.get("outcome") or "").upper() == "WIN")
            return {"net_profit": round(net, 2), "trades": len(group),
                    "win_rate": round(wins / len(group) * 100, 2) if group else None}

        summary = summarize(rows)
        if len(currencies) > 1:
            # Never display a cross-currency sum as if it had one currency.
            summary["net_profit"] = None
            summary["mixed_currencies"] = True
            summary["by_currency"] = [{"currency": currency, **summarize([
                t for t in rows if str((t.get("account") or {}).get("currency") or "UNKNOWN").upper() == currency
            ])} for currency in currencies]
        return summary

    return {name: bucket(start) for name, start in buckets.items()}


@app.post("/api/trade-analytics/ai-insights")
def trade_ai_insights(days: int = Query(30, ge=7, le=3650), force: bool = Query(False)):
    """Análise de IA do histórico de um período: padrões, riscos e ações.

    Uma chamada de modelo por solicitação, com cache de 6h por período (o
    histórico muda devagar) — ``force=true`` regenera sob demanda. O modelo
    recebe somente agregados do relatório (nunca credenciais) e responde um
    JSON estruturado.
    """
    import json as _json
    from datetime import date, datetime, timedelta
    from services.ai import settings as ai_settings, vyce_client
    from services.ict.ai_reviewer import _json_block

    cache_key = "trade_ai_insights"
    cached = storage.get_value(cache_key, None) or {}
    if not force and cached.get("days") == days and cached.get("generated_at"):
        try:
            age_h = (datetime.now() - datetime.fromisoformat(str(cached["generated_at"]))).total_seconds() / 3600.0
            if age_h < 6:
                return {**cached, "cached": True}
        except (TypeError, ValueError):
            pass

    date_to = date.today().isoformat()
    date_from = (date.today() - timedelta(days=int(days))).isoformat()
    items = _filtered_trades(None, None, None, None, date_from, date_to, None, include_journal=True)
    report = analytics_service.analyze(items, storage.load_history_sync_metadata())
    if report.get("status") == "mixed_currency":
        raise HTTPException(422, "O período contém moedas diferentes; a IA não consolida valores sem conversão cambial.")
    if report.get("status") != "ready":
        raise HTTPException(404, f"Sem trades fechados no período {date_from} → {date_to}. Sincronize o histórico do MT5.")
    s = report["summary"]
    by_asset = sorted(report.get("by_asset") or [], key=lambda r: -(r.get("net_profit") or 0))
    payload = {
        "periodo_dias": days, "janela": {"de": date_from, "ate": date_to},
        "resumo": {k: s.get(k) for k in ("trades", "net_profit", "win_rate", "profit_factor", "expectancy",
                                          "payoff_ratio", "max_drawdown", "average_win", "average_loss",
                                          "best_trade", "worst_trade", "max_consecutive_wins", "max_consecutive_losses")},
        "onde_ha_edge": report.get("edge_candidates") or [],
        "clusters_de_perda": report.get("loss_clusters") or [],
        "melhores_ativos": by_asset[:6], "piores_ativos": list(reversed(by_asset[-6:] or [])),
        "por_mes": (report.get("by_month") or [])[-6:], "por_dia_semana": report.get("by_weekday") or [],
        "por_sessao": report.get("by_session") or [], "por_hora_entrada": report.get("by_entry_hour") or [],
    }
    system = (
        "Voce e um analista de trading profissional. Analise EXCLUSIVAMENTE os dados fornecidos "
        "(sem inventar numeros) e responda APENAS com um objeto JSON, em portugues, no schema: "
        '{"overview": string (2-4 frases sobre o resultado do periodo, citando net_profit, win_rate, profit_factor), '
        '"highlights": [{"title": string, "detail": string}] (3-5 achados numericos importantes), '
        '"patterns_win": [string] (padroes que geram lucro, citando os dados), '
        '"patterns_loss": [string] (padroes que geram perda, citando os dados), '
        '"risks": [string] (riscos: drawdown, concentracao, amostras pequenas), '
        '"actions": [string] (3-5 acoes acionaveis e concretas)}. '
        "Se uma amostra for pequena (n<20), diga explicitamente que nao e evidencia estatistica."
    )
    try:
        call = vyce_client.chat([{"role": "system", "content": system},
                                 {"role": "user", "content": _json.dumps(payload, ensure_ascii=False)}],
                                max_tokens=2400, temperature=0.2,
                                timeout=max(120.0, float(getattr(__import__("config"), "ICT_AI_TIMEOUT", 120.0))))
        insights = _json_block(call["content"])
    except vyce_client.AiError as exc:
        raise HTTPException(503, f"Provedor de IA indisponível ({exc.code}): {exc.detail[:200]}")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(502, f"Resposta da IA fora do contrato: {exc}")
    out = {"days": days, "generated_at": datetime.now().isoformat(timespec="seconds"),
           "model": ai_settings.model(), "period": {"date_from": date_from, "date_to": date_to, "trades": s.get("trades")},
           "insights": insights}
    try:
        storage.set_value(cache_key, out)
    except Exception:  # noqa: BLE001 - cache é best effort
        pass
    return out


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


@app.get("/api/sounds/catalog")
def sounds_catalog():
    """Full registry: every sound event in the system and what it sounds like."""
    return {"catalog": sound_log.catalog()}


@app.get("/api/sounds/log")
def sounds_log(limit: int = 200):
    """Forensic log: every sound played/throttled/failed, newest first.

    Use this to answer \"what was that sound?\" — each entry has the timestamp,
    the event name, a human-readable description and the outcome.
    """
    limit = max(1, min(int(limit), 500))
    return {"events": sound_log.get_log(limit=limit)}


@app.post("/api/sounds/test/{event}")
def sounds_test(event: str):
    """Play one sound from the catalog so the user can identify it by ear."""
    from services.notifications import sound_log as sl
    if event not in sl.SOUND_CATALOG:
        raise HTTPException(404, f"Unknown sound event: {event}")
    if alerts_service.enable_sound is False:
        sl.log_sound(event, source="api-test", outcome="disabled",
                     detail="alertas sonoros desligados pelo toggle global")
        return {"played": False, "disabled": True, "event": event, "description": sl.describe(event)}
    if event.startswith("ict_"):
        from services.ict.notifier import SOUNDS
        pattern = SOUNDS.get(event[4:], [])
        import winsound, time as _t
        for freq, ms in pattern:
            if freq <= 0:
                _t.sleep(ms / 1000)
            else:
                winsound.Beep(int(freq), int(ms))
        sl.log_sound(event, source="api-test", outcome="played")
        return {"played": True, "event": event, "description": sl.describe(event)}
    played = alerts_service._sound.send("", "", alert_type=event)
    return {"played": bool(played), "event": event, "description": sl.describe(event)}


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
        "withdrawal_reminder": service.withdrawal_settings(),
        "withdrawal_state": service.withdrawal_state(),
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


class WithdrawalReminderChange(BaseModel):
    enabled: Optional[bool] = None
    min_profit: Optional[float] = Field(default=None, ge=0, le=1_000_000)


@app.put("/api/alerts/withdrawal")
def update_withdrawal_reminder(change: WithdrawalReminderChange):
    """Config do lembrete de saque (lucro mínimo da OPERAÇÃO encerrada)."""
    config = storage.load_alerts_config()
    section = config.setdefault("withdrawal_reminder", {})
    if change.enabled is not None:
        section["enabled"] = change.enabled
    if change.min_profit is not None:
        section["min_profit"] = float(change.min_profit)
    storage.save_alerts_config(config)
    return alerts()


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


@app.get("/api/calendar/day-briefing")
def calendar_day_briefing():
    """Today's market-moving releases (tier-1 only) for the startup popup."""
    service = get_calendar_service()
    try:
        service.ensure_fresh_async()
    except Exception as exc:  # noqa: BLE001 - banner is best effort
        logger.warning("Calendar ensure_fresh failed (serving cached): %s", exc)
    return {"items": service.day_briefing()}


@app.get("/api/calendar/week-briefing")
def calendar_week_briefing():
    """Relevant releases of the trading week (Mon-Fri) for the calendar tab.

    Same relevance ranking as the banners/alerts (tiered events only, US
    window shadow applied), grouped by the UI per day. MT5-free and
    self-refreshing like the other calendar endpoints.
    """
    service = get_calendar_service()
    try:
        service.ensure_fresh_async()
    except Exception as exc:  # noqa: BLE001 - panel is best effort
        logger.warning("Calendar ensure_fresh failed (serving cached): %s", exc)
    info = service.get_cache_info()
    return {"items": service.week_briefing(), "cache": info,
            "provider": info.get("provider"), "fetched_at": info.get("last_updated"),
            "stale": not info.get("has_cache")}


# ------------------------------------------------------------ DEMA Supertrend
DST_DEFAULTS = {"dema_length": 200, "atr_period": 12, "atr_multiplier": 3.0}


def _dst_bars(symbol: str, timeframe: str, limit: int) -> list[dict[str, Any]]:
    bars = storage.sql.list_bars(symbol, timeframe, limit=max(210, min(int(limit), 5000)))
    return [b for b in bars if b.get("close")]


@app.get("/api/dema-supertrend/evaluate")
def dst_evaluate(symbol: str, timeframe: str = "M15", bars: int = 1000,
                 dema_length: int = 200, atr_period: int = 12, atr_multiplier: float = 3.0):
    """Current DEMA/Supertrend state and the live trade plan for one symbol."""
    rows = _dst_bars(symbol, timeframe, bars)
    if len(rows) < max(dema_length, atr_period) + 5:
        raise HTTPException(404, f"Barras insuficientes em cache para {symbol} {timeframe} (precisa ~{dema_length}). Rode o worker com ICT bar cache ou sincronize.")
    result = dst_ind.latest_signal(rows, dema_length=dema_length, atr_period=atr_period,
                                   atr_multiplier=atr_multiplier)
    result.update({"symbol": symbol, "timeframe": timeframe, "bars_used": len(rows),
                   "converged": len(rows) >= config.DST_MIN_BARS})
    return result


def _json_safe(obj: Any) -> Any:
    """FastAPI cannot JSON-encode inf/nan (ValueError -> 500 'Falha na API').

    Recursively replaces non-finite floats with None so computed stats
    (e.g. an all-wins backtest's profit_factor = win/0 = inf) serialize.
    """
    if isinstance(obj, float):
        return obj if (obj == obj and obj != float("inf") and obj != float("-inf")) else None
    if isinstance(obj, dict):
        return {k: _json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_json_safe(v) for v in obj]
    return obj


@app.get("/api/dema-supertrend/backtest")
def dst_backtest(symbol: str, timeframe: str = "M15", bars: int = 1500,
                 dema_length: int = 200, atr_period: int = 12, atr_multiplier: float = 3.0):
    """Backtest da estratégia DEMA Supertrend sobre o cache de barras fechadas."""
    rows = _dst_bars(symbol, timeframe, bars)
    if len(rows) < max(dema_length, atr_period) + 10:
        raise HTTPException(404, f"Barras insuficientes para backtest de {symbol} {timeframe}.")
    try:
        result = dst_ind.run_backtest(rows, symbol=symbol, dema_length=dema_length,
                                      atr_period=atr_period, atr_multiplier=atr_multiplier,
                                      timeframe=timeframe)
    except Exception as exc:  # noqa: BLE001 - report the real error instead of a bare 500
        logger.error("dst backtest failed for %s %s: %s", symbol, timeframe, exc)
        raise HTTPException(502, f"Backtest falhou para {symbol} {timeframe}: {exc}") from exc
    run_id = uuid.uuid4().hex
    params = {"dema_length": dema_length, "atr_period": atr_period,
              "atr_multiplier": atr_multiplier}
    envelope = backtest_adapters.run_dst_backtest(
        rows, symbol=symbol, timeframe=timeframe, params=params,
        execution={}, costs={"spread": 0.0, "commission": 0.0, "swap": 0.0, "slippage": 0.0},
        source="cache", requested_bars=bars,
    )
    envelope["run_id"] = run_id
    envelope["bars"] = rows
    envelope = _persist_backtest_envelope(envelope)
    # Compatibility contract: Strategies.jsx consumes result.stats/trades.
    return {**_json_safe(envelope["native"]), "run_id": run_id,
            "status": envelope["status"], "canonical_stats": _json_safe(envelope["canonical_stats"])}


def _persist_backtest_envelope(envelope: dict[str, Any]) -> dict[str, Any]:
    """Persist envelope + deduplicated bars snapshot; return it."""
    envelope["run_id"] = envelope.get("run_id") or uuid.uuid4().hex
    envelope["created_at"] = envelope.get("created_at") or datetime.now().isoformat()
    bars = envelope.pop("bars", [])
    # Snapshot hash is content-based (dedup); the adapter's input_hash already
    # encodes strategy/params, so keep it and store the snapshot separately.
    snapshot_hash = storage.sql.save_backtest_bars_snapshot(bars)
    envelope["data_snapshot"] = snapshot_hash
    storage.sql.save_backtest_run(_json_safe(envelope))
    # Compatibility: old consumers and tests expect backtest_run:{id} to have
    # the full native result under "result" with input_bars inline. Keep it
    # only in the kv detail (deduplicated index already holds the snapshot).
    legacy_detail = dict(_json_safe(envelope))
    legacy_detail["result"] = _json_safe(envelope.get("native") or {})
    legacy_detail["input_bars"] = bars
    storage.sql.set_value(f"backtest_run:{envelope['run_id']}", legacy_detail)
    return envelope


def _run_adapter(strategy: str, bars: list[dict[str, Any]], request: BacktestRunRequest) -> dict[str, Any]:
    kwargs = dict(symbol=request.symbol, timeframe=request.timeframe,
                  params=request.params, execution=request.execution,
                  costs=request.costs, source="cache",
                  requested_bars=request.bars)
    if strategy == "dst":
        return backtest_adapters.run_dst_backtest(bars, **kwargs)
    return backtest_adapters.run_kst_backtest(bars, **kwargs)


@app.post("/api/backtest/run")
def backtest_run(request: BacktestRunRequest):
    """Synchronous canonical backtest (ADR-3), capped at 5000 bars.

    Failures are persisted as ``failed`` runs, never as a 500 with a row of
    zeros and never as an exception escaping to the client.
    """
    run_id = uuid.uuid4().hex
    try:
        rows = _dst_bars(request.symbol, request.timeframe, request.bars)
        if not rows:
            raise ValueError(f"Sem barras em cache para {request.symbol} {request.timeframe}")
        envelope = _run_adapter(request.strategy, rows, request)
    except Exception as exc:  # noqa: BLE001 - error becomes a failed run
        logger.error("generic backtest failed: %s", exc, exc_info=True)
        envelope = backtest_contract.failed_run(
            "BACKTEST_ERROR", str(exc), symbol=request.symbol,
            timeframe=request.timeframe, strategy=request.strategy.upper(),
        )
        envelope["params"] = request.params
        envelope["execution"] = request.execution
        envelope["costs"] = request.costs
    envelope["run_id"] = run_id
    envelope["bars"] = rows
    return _json_safe(_persist_backtest_envelope(envelope))


@app.get("/api/backtest/runs")
def backtest_runs(strategy: str | None = None, symbol: str | None = None,
                 timeframe: str | None = None, status: str | None = None,
                 limit: int = 50, offset: int = 0):
    """Paginated indexed history with filters (criterion 10)."""
    limit = max(1, min(int(limit), 200))
    offset = max(0, int(offset))
    items = storage.sql.list_backtest_runs(strategy=strategy, symbol=symbol,
                                           timeframe=timeframe, status=status,
                                           limit=limit, offset=offset)
    total = storage.sql.count_backtest_runs(strategy=strategy, symbol=symbol,
                                            timeframe=timeframe, status=status)
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@app.get("/api/backtest/matrix")
def backtest_matrix(n_min: int = 10, limit: int = 200):
    """Derived adhesion matrix (ADR-4), never a persisted aggregate.

    Cells compare only same-unit runs; 'best' requires n >= n_min.
    """
    runs = storage.sql.list_backtest_runs(limit=max(1, min(int(limit), 1000)), offset=0)
    return build_matrix(runs, n_min=max(1, int(n_min)))


@app.get("/api/backtest/{run_id}")
def backtest_run_detail(run_id: str):
    run = storage.sql.get_backtest_run(run_id)
    if run is None:
        raise HTTPException(404, f"Run {run_id} não encontrado")
    return _json_safe(run)


@app.get("/api/dema-supertrend/status")
def dst_status():
    """Parâmetros-padrão e onde os dados vêm (para o painel da estratégia)."""
    return {"defaults": DST_DEFAULTS, "source": "ict bar cache (worker MT5)",
            "rules": {
                "long": "close > DEMA(200) e Supertrend(12,3.0) vira bullish",
                "short": "close < DEMA(200) e Supertrend(12,3.0) vira bearish",
                "stop": "banda do Supertrend no sinal",
                "exit": "fechamento do lado oposto do Supertrend",
            }}


@app.get("/api/dema-supertrend/ledger")
def dst_ledger(limit: int = 50, offset: int = 0, symbol: str | None = None,
               timeframe: str | None = None, direction: str | None = None):
    """Ledger ao vivo: trades em aberto, recentes, stats e ranking (R)."""
    from services.dema_supertrend_tracker import DemaSupertrendTracker
    tracker = DemaSupertrendTracker(storage.sql)
    snapshot = tracker.snapshot()
    history = storage.sql.dst_history(limit=limit, offset=offset, symbol=symbol, timeframe=timeframe, direction=direction)
    snapshot["history"] = history
    return snapshot


@app.get("/api/dema-supertrend/board")
def dst_board():
    """DST board: sinal DEMA Supertrend por ativo da watchlist + trade aberto.

    Lê o snapshot gravado pelo alert worker (kv ``dst_board_state``) e o
    ledger do tracker (kv ``dst_trades_state``) — só SQLite, sem bridge.
    """
    from services.dema_supertrend_tracker import DemaSupertrendTracker
    snap = storage.sql.get_value("dst_board_state", {}) or {}
    ledger = DemaSupertrendTracker(storage.sql).snapshot()
    open_by_key = {f"{t.get('symbol', '')}|{t.get('timeframe', '')}": t for t in (ledger.get("open") or [])}
    timeframe = snap.get("timeframe")
    symbols = []
    seen_symbols = set()
    for sym, rec in (snap.get("symbols") or {}).items():
        if not isinstance(rec, dict):
            continue  # kv corrupt/partial: keep board alive, skip bad record
        entry = {"symbol": sym, **rec}
        entry["open_trade"] = open_by_key.get(f"{sym}|{timeframe}")
        symbols.append(entry)
        seen_symbols.add(sym)
    # Open trades whose symbol is missing from the latest snapshot (e.g. symbol
    # had <210 bars, worker outage, or DST_ALERT_TIMEFRAME changed) still appear
    # so the operator never loses sight of an in-progress position.
    for t in ledger.get("open") or []:
        sym = t.get("symbol")
        if not sym or sym in seen_symbols:
            continue
        symbols.append({
            "symbol": sym,
            "close": t.get("entry_price"),
            "trend": 1 if t.get("direction") == "long" else -1,
            "above_dema": None,
            "dema": None,
            "supertrend_line": t.get("stop"),
            "entry_armed": False,
            "flipped_on_last_bar": False,
            "plan": {"side": t.get("direction"), "stop": t.get("stop"), "exit": "open"},
            "open_trade": t,
        })
    symbols.sort(key=lambda s: str(s.get("symbol", "")))
    return {
        "updated_at": snap.get("updated_at"),
        "timeframe": timeframe,
        "symbols": symbols,
        "stats": ledger.get("stats") or {},
        "recent": ledger.get("recent") or [],
    }


@app.get("/api/dema-supertrend/chart")
def dst_chart(symbol: str, timeframe: str = "M15", count: int = 300,
              dema_length: int = 200, atr_period: int = 12, atr_multiplier: float = 3.0):
    """Séries para o gráfico do board DST: barras fechadas + DEMA + Supertrend.

    Com barras insuficientes em cache responde ``{"ready": false}`` (HTTP 200)
    em vez de erro — o board segue navegável.
    """
    rows = _dst_bars(symbol, timeframe, count)
    if len(rows) < max(dema_length, atr_period) + 5:
        return {"ready": False, "reason": f"barras insuficientes em cache para {symbol} {timeframe}",
                "symbol": symbol, "timeframe": timeframe}
    closes = [float(b.get("close") or 0.0) for b in rows]
    d_vals = dst_ind.dema(closes, dema_length)
    st_points = dst_ind.supertrend(rows, atr_period, atr_multiplier)
    sweeps = dst_sweep.detect_sweep_reversals(rows)
    bars = [{"time": b.get("time"), "open": b.get("open"), "high": b.get("high"),
             "low": b.get("low"), "close": b.get("close")} for b in rows]
    dema_series = [{"time": rows[i].get("time"), "value": d_vals[i]} for i in range(len(rows))]
    supertrend_series = [{"time": rows[i].get("time"), "value": st_points[i].line,
                          "trend": st_points[i].trend} for i in range(len(rows))]
    # Per-asset price precision (personalization fix): the instrument's real digit
    # count, derived from the raw cached bars — the string heuristic on a rounded
    # close was giving 2-3 digits to instruments that trade with 3-5.
    last_close = closes[-1] if closes else 0.0
    digits = 2 if last_close >= 1000 else 3 if last_close >= 10 else 5 if last_close >= 1 else 6
    return {"ready": True, "symbol": symbol, "timeframe": timeframe,
            "bars": bars, "dema": dema_series, "supertrend": supertrend_series,
            "sweeps": sweeps, "digits": digits}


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
def _ict_vp_selected_run(run_id: Optional[str]) -> Optional[dict[str, Any]]:
    run = storage.sql.get_vp_run(run_id) if run_id is not None else storage.sql.latest_vp_run()
    if run_id is not None and run is None:
        raise HTTPException(404, "Value-profile diagnostic run not found")
    return run


@app.post("/api/ict/vp/diagnostic/runs", status_code=202)
def ict_vp_request_run(payload: ValueProfileRunRequest):
    """Freeze and queue a diagnostic; the ICT worker owns all profile work."""
    from services.ict.vp_runner import RunConflictError, request_run

    try:
        return request_run(storage.sql, days=payload.days, sources=tuple(payload.sources))
    except RunConflictError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.get("/api/ict/vp/diagnostic")
def ict_vp_diagnostic(run_id: Optional[str] = None, source: str = "live", kind: str = "limit"):
    from services.ict import vp_api

    run = _ict_vp_selected_run(run_id)
    return vp_api.diagnostic_report(
        run,
        storage.sql.list_vp_runs(limit=20),
        storage.sql.get_value("ict_worker_status", {}) or {},
        source=source,
        kind=kind,
        tick_poll_seconds=config.ICT_TICK_POLL_SECONDS,
        now_epoch=__import__("time").time(),
    )


@app.get("/api/ict/vp/diagnostic/observations")
def ict_vp_observations(run_id: Optional[str] = None, status: Optional[str] = None,
                        group: Optional[str] = None, limit: int = Query(50, ge=1, le=500)):
    run = _ict_vp_selected_run(run_id)
    if run is None:
        return {"items": [], "total": 0, "limit": limit}
    selected_run_id = run["run_id"]
    return {
        "items": storage.sql.list_vp_observations(
            selected_run_id, status=status, group=group, limit=limit,
        ),
        "total": storage.sql.count_vp_observations(selected_run_id, status=status, group=group),
        "limit": limit,
    }


@app.get("/api/ict/vp/diagnostic/observations/{idea_id}")
def ict_vp_observation(idea_id: str, run_id: Optional[str] = None):
    observation = storage.sql.latest_vp_observation_for_idea(idea_id, run_id=run_id)
    if observation is None:
        raise HTTPException(404, "Value-profile diagnostic observation not found")
    return observation


@app.get("/api/ict/health")
def ict_health():
    from datetime import datetime

    status = storage.sql.get_value("ict_worker_status", {"state": "NEVER_STARTED"})
    worker_snapshot = bridge.read_snapshot(max_age=None)
    fresh = bool(worker_snapshot and not worker_snapshot.get("stale") and worker_snapshot.get("connected")
                 and worker_snapshot.get("state") == "MONITORING")
    alive = bool(worker_snapshot and worker_snapshot.get("worker_alive", True))
    symbols = storage.sql.list_ict_health()
    from services.ict import watermark as _wm
    _now = __import__("time").time()
    _status = status if isinstance(status, dict) else {}
    # Publication is not a freshness lease: reclassify even when the saved
    # summary says fresh. Prefer the full table over the publication's 300-row cap.
    try:
        _rows = storage.sql.list_watermarks()
    except Exception:
        _rows = _status.get("watermark_rows") or []
    _offset = _ict_offset()
    from services.ict.sessions import classify_row as _classify_row
    _canonical = {s.get("symbol"): s.get("canonical_symbol") for s in symbols}
    _classified = [_classify_row(r, market_open=fresh, now_epoch=_now, offset=_offset,
                                 sessions=config.ICT_MARKET_SESSIONS, canonical_symbol=_canonical.get(r.get("symbol"))) for r in _rows]
    _wm_summary = _wm.summary(_classified, market_open=fresh, now_epoch=_now)
    _wm_rows = _classified[:300]
    _heartbeat_at = _status.get("heartbeat_at") or _status.get("updated_at")
    _heartbeat_epoch = _wm.parse_epoch(_heartbeat_at)
    if "heartbeat_at" not in _status and _heartbeat_at:
        # Legacy updated_at used the API/worker host's local naive clock.
        try:
            _heartbeat_epoch = datetime.fromisoformat(str(_heartbeat_at).replace("Z", "+00:00")).timestamp()
        except (TypeError, ValueError):
            _heartbeat_epoch = None
    _heartbeat_age = _now - _heartbeat_epoch if _heartbeat_epoch is not None else None
    _heartbeat_limit = max(120.0, 3 * config.ICT_TICK_POLL_SECONDS)
    _heartbeat = {"status": "unknown" if _heartbeat_age is None else
                  "fresh" if 0 <= _heartbeat_age <= _heartbeat_limit else "stale",
                  "at": _heartbeat_at, "age_seconds": _heartbeat_age, "max_age_seconds": _heartbeat_limit}
    return {
        "worker": status,
        "worker_heartbeat": _heartbeat,
        "watermarks": _wm_summary,
        "watermark_rows": _wm_rows or [],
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


# ------------------------------------------------------------ market context
_CONTEXT_TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
_CONTEXT_FRESH_GRACE_SECONDS = 120


def _resolve_broker_symbol(symbol: str) -> Optional[str]:
    """Map a canonical/broker symbol to the broker symbol that owns kv context.

    One bounded health read; never matches by uppercase alone — the canonical
    mapping the worker published is the authority.
    """
    up = str(symbol or "").strip().upper()
    if not up:
        return None
    if storage.sql.get_value(f"ict_market_context_latest:{up}") is not None:
        return up
    try:
        for row in storage.sql.list_ict_health():
            if str(row.get("canonical_symbol") or "").upper() == up and row.get("symbol"):
                return str(row["symbol"])
            if str(row.get("symbol") or "").upper() == up:
                return str(row["symbol"])
    except Exception:
        pass
    return None


def _context_freshness(ctx: dict[str, Any], offset_hours: Any, tf: str) -> Optional[str]:
    """'fresh' | 'stale' | None (invalid: future close or unknown offset)."""
    from datetime import datetime, timedelta, timezone
    minutes = _CONTEXT_TF_MINUTES.get(str(tf).upper())
    if minutes is None or offset_hours is None:
        return None
    try:
        close = datetime.fromisoformat(str(ctx.get("time") or "").replace("Z", ""))
        offset = float(offset_hours)
    except (TypeError, ValueError):
        return None
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    server_now = utc_now + timedelta(hours=offset)  # P1-02: server clock = UTC + offset
    age_seconds = (server_now - close).total_seconds()
    if age_seconds < -_CONTEXT_FRESH_GRACE_SECONDS:
        return None  # future close: clock or data corruption
    if age_seconds > minutes * 60 + _CONTEXT_FRESH_GRACE_SECONDS:
        return "stale"
    return "fresh"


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
def ict_alerts(since: Optional[str] = None, symbol: Optional[str] = None, type: Optional[str] = None,
               min_score: int = Query(0, ge=0, le=100), limit: int = Query(200, ge=1, le=2000),
               offset: int = Query(0, ge=0), category: str = Query("all", pattern="^(all|ideas|structure)$"),
               snapshot_id: Optional[int] = Query(None, ge=0)):  # noqa: A002 - 'type' is the public query param name
    return storage.sql.alerts_page(since=since, limit=limit, offset=offset, symbol=symbol,
                                  alert_type=type, min_score=min_score, category=category, snapshot_id=snapshot_id)


@app.get("/api/ict/context/{symbol}")
def ict_context(symbol: str):
    """O(1) market context for a single symbol from the materialized kv view.

    Symbol resolution: the caller may pass the canonical (XAUUSD) or broker
    (GOLD) form. The key ``ict_market_context_latest:<symbol>`` is tried first;
    on a miss, ONE bounded scan of ``ict_health`` maps ``canonical_symbol`` to
    the worker's published broker ``symbol`` (never an uppercase-only match)
    and the key is retried with the broker form. Bars/zones/alerts stores are
    never queried: cost is one kv read for the resolved symbol only.

    Freshness: each per-TF close is a server-clock time; the envelope's
    ``server_utc_offset_hours`` converts it against UTC now (age = server_now -
    close). Future closes drop the TF; age beyond the TF duration + 120 s marks
    it ``stale`` (still returned). Without a usable offset the TF is dropped —
    unavailable for decisions. ``state_code`` is derived per response via
    ``services.context.market_context.state_code`` and never persisted.
    """
    from datetime import datetime, timedelta, timezone
    from services.context.market_context import TF_MINUTES, state_code
    from services.context.reader import validated_context

    if not getattr(config, "ICT_CONTEXT_ENABLED", True):
        return {"symbol": symbol, "timeframes": {}, "freshness": {}, "status": "unavailable"}

    sql = storage.sql
    kv_key = f"ict_market_context_latest:{symbol}"
    envelope = sql.get_value(kv_key)
    if not isinstance(envelope, dict) or envelope.get("schema_version") != 1:
        # One bounded scan of the published health mapping only.
        up = symbol.upper()
        broker = None
        for row in sql.list_ict_health():
            if str(row.get("canonical_symbol") or "").upper() == up:
                broker = row.get("symbol")
                break
        if broker:
            kv_key = f"ict_market_context_latest:{broker}"
            envelope = sql.get_value(kv_key)
        if not isinstance(envelope, dict) or envelope.get("schema_version") != 1:
            return {"symbol": symbol, "timeframes": {}, "freshness": {}, "status": "unavailable"}

    resolved_symbol = envelope.get("symbol") or symbol
    try:
        offset = float(envelope.get("server_utc_offset_hours"))
    except (TypeError, ValueError):
        return {"symbol": resolved_symbol, "timeframes": {}, "freshness": {}, "status": "unavailable"}

    # Server clock = UTC now + broker offset; ages are measured in that clock.
    server_now = datetime.now(tz=timezone.utc).replace(tzinfo=None) + timedelta(hours=offset)
    timeframes: dict[str, Any] = {}
    freshness: dict[str, str] = {}
    for tf, ctx in (envelope.get("timeframes") or {}).items():
        tf_up = str(tf).upper()
        validated = validated_context(ctx)
        if validated is None:
            continue
        try:
            close = datetime.fromisoformat(str(validated.get("time")))
            age = (server_now - close).total_seconds()
        except (TypeError, ValueError):
            continue
        if age < 0:
            continue  # future close: invalid for decisions
        duration = TF_MINUTES.get(tf_up, 0) * 60.0
        freshness[tf_up] = "stale" if age > duration + 120.0 else "fresh"
        ctx_out = dict(validated)
        ctx_out["state_code"] = state_code(validated)  # response-only, never persisted
        timeframes[tf_up] = ctx_out

    status = "ok" if timeframes else "unavailable"
    return {"symbol": resolved_symbol, "timeframes": timeframes, "freshness": freshness, "status": status}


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


_DEADLINE_PHASE = {"armada": 0, "na_zona": 1, "confirmada": 2}


def _idea_deadline(idea: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Time left in the current phase, in trading minutes (weekends do not consume it)."""
    from services.ict import ideas as ict_ideas
    state = idea.get("state")
    label = ict_ideas.WINDOW_LABEL.get(state)
    if not label:
        return None
    window = idea.get("window") or {}
    span = ict_ideas.WINDOWS.get(idea.get("timeframe"), ict_ideas.WINDOWS["H1"])[_DEADLINE_PHASE[state]]
    total = int(window.get("total_minutes") or span)
    used = int(window.get("used_minutes") or 0)
    remaining = window.get("remaining_minutes")
    remaining = max(0, int(remaining)) if remaining is not None else max(0, total - used)
    return {"label": label, "remaining_minutes": remaining, "remaining_label": f"{ict_ideas.fmt_minutes(remaining)} de pregão",
            "used_minutes": used, "total_minutes": total}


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
        "deadline": deadline,
        "live": _idea_live(idea, prices) if idea.get("state") in ict_ideas.ACTIVE_STATES else None,
        "events": events,
        "rr": (idea.get("features") or {}).get("rr"),
        "window": idea.get("window"),
    }
    if full:
        out = {**idea, **base}
        out["ai_review"] = _ai_review_view(_idea_ai_review(idea.get("idea_id"))) if idea.get("state") in ("armada", "na_zona", "confirmada") else None
        return out
    keys = ("idea_id", "source", "symbol", "canonical_symbol", "timeframe", "direction", "bias", "tier", "score", "state", "state_reason",
            "detected_at", "resolved_at", "zone", "levels", "probability", "confirmation", "zone_entry", "trade", "limit_trade", "outcome",
            "result_r", "limit_outcome", "limit_r", "notified", "eligible", "fresh", "digits", "killzone", "m5_coverage", "engine_version",
            "confluences", "tracking", "updated_at", "features")
    out = {k: idea.get(k) for k in keys}
    lv = dict(out.get("levels") or {})
    lv.pop("targets", None)
    out["levels"] = lv
    out["confluent"] = [{k: c.get(k) for k in ("setup_id", "timeframe", "zone_kind", "score", "tier")} for c in idea.get("confluent") or []]
    out["ai_review"] = _ai_review_view(_idea_ai_review(idea.get("idea_id"))) if idea.get("state") in ("armada", "na_zona", "confirmada") else None
    return {**out, **base}


def _ai_review_view(review: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    """Public shape of a review — the key and the raw prompt never leave the process."""
    if not review:
        return None
    return {k: review.get(k) for k in ("review_id", "idea_id", "prompt_version", "model", "verdict", "conviction",
                                       "reasons", "risks", "wait_for", "invalidation", "target", "missing",
                                       "summary", "status", "error", "source", "tokens", "latency_ms", "created_at")}


def _idea_ai_review(idea_id: str) -> Optional[dict[str, Any]]:
    from services.storage.sqlite_store import get_store
    try:
        return get_store().latest_ai_review_for_idea(idea_id)
    except Exception:  # noqa: BLE001 - a review must never break the board
        return None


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
                                        limit=limit, board_order="active")
        since = (server_now(offset) - timedelta(days=days)).isoformat(timespec="seconds")
        recent = [] if states else storage.sql.list_ideas(source=source, symbol=symbol, timeframe=timeframe, states=list(FINAL_STATES),
                                                          resolved_since=since, limit=limit, board_order="resolved")
        items = (active + recent)[:limit]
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


def _stats_by(rows: list[dict[str, Any]], key, kind: str, result_order: bool = False) -> list[dict[str, Any]]:
    from services.ict.ideas import outcome_stats
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        groups.setdefault(str(key(row)), []).append(row)
    out = [{"group": name, **outcome_stats(items, kind)} for name, items in groups.items()]
    resolved = [g for g in out if g["n"]]
    if result_order:
        # DST parity: profit first (highest expectancy, then total R), losses last.
        return sorted(resolved, key=lambda g: (-(g["exp_r"] if g["exp_r"] is not None else float("-inf")), -(g["total_r"] or 0.0), -g["n"]))
    return sorted(resolved, key=lambda g: -g["n"])


@app.get("/api/ict/track-record")
def ict_track_record(days: int = Query(90, ge=1, le=3650)):
    """Measured results of the ideas: live (M5 entry and limit entry) and the historical replay.

    P2-05: since-cut uses server clock (offset-adjusted); replay honors days.
    """
    from datetime import datetime, timedelta, timezone
    from services.ict import calibration as ict_calibration
    from services.ict.ideas import outcome_stats
    from services.trade_enrichment import server_now as _server_now
    since = (_server_now(_ict_offset()) - timedelta(days=days)).isoformat(timespec="seconds")
    sections: dict[str, Any] = {}
    for source in ("live", "replay"):
        rows = storage.sql.ideas_for_training((source,))
        # P2-05: replay also honors the days window (was live-only).
        rows = [r for r in rows if str(r.get("detected_at") or "") >= since]
        tier = lambda r: ict_calibration.tier_of(r.get("score"))  # noqa: E731
        sections[source] = {kind: {"all": outcome_stats(rows, kind),
                                   "by_timeframe": _stats_by(rows, lambda r: r.get("timeframe"), kind),
                                   "by_symbol": _stats_by(rows, lambda r: r.get("canonical_symbol"), kind, result_order=True),
                                   "by_symbol_timeframe": _stats_by(rows, lambda r: f"{r.get('canonical_symbol')} · {r.get('timeframe')}", kind, result_order=True),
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


@app.get("/api/strategy-performance")
def strategy_performance(days: int = 90):
    from datetime import datetime, timedelta
    from services.strategy_performance import performance_report
    from services.trade_enrichment import server_now
    now = server_now(_ict_offset())
    since = (now - timedelta(days=max(1, min(int(days), 3650)))).isoformat(timespec="seconds")
    rows = storage.sql.list_ideas(source="live", since=since, limit=1000000)
    count = storage.sql.dst_history(limit=1)["total"]
    trades = [r for r in storage.sql.dst_history(limit=max(count, 1))["items"] if str(r.get("entry_time") or "") >= since]
    return performance_report(rows, trades, now=now)


@app.get("/api/forensic-reconciliation")
def forensic_reconciliation():
    return storage.sql.get_value("forensic_reconciliation", {"status": "not_run"})


# --------------------------------------------------------------------- protections


@app.get("/api/ict/protections")
def ict_protections():
    """Current alert-feed protection state.

    Prefers the worker's fresh published state (updated every cycle); recomputes
    read-only from the idea store when the worker hasn't published it yet or the
    kv is stale (> 120 s) — no full idea scan per dashboard poll in the normal case.
    """
    from datetime import datetime, timezone
    from services.ict.protections import ProtectionManager
    published = storage.sql.get_value("ict_worker_status", {}) or {}
    published_at = _kv_age_seconds(published.get("updated_at"))
    status = published.get("protections") if isinstance(published.get("protections"), dict) else None
    source = "published"
    if status is None or "muted" not in status or published_at is None or published_at > 120:
        manager = ProtectionManager(storage.sql)
        manager.refresh()
        status = manager.status()
        source = "recomputed"
    for entry in status["muted"]:
        until = entry.get("until")
        if isinstance(until, (int, float)):
            entry["until"] = datetime.fromtimestamp(until, tz=timezone.utc).isoformat(timespec="seconds")
    status["source"] = source
    status["generated_at"] = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    return status


def _kv_age_seconds(value: Any) -> Optional[float]:
    """Age of a naive-local ISO timestamp (the worker writes ``datetime.now()``)."""
    from datetime import datetime
    try:
        ts = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return (datetime.now() - ts).total_seconds()


@app.get("/api/ict/performance")
def ict_performance(days: int = 30, kind: str = "m5"):
    """Per-symbol / per-setup performance report over resolved ideas.

    Reuses the same ``ict_ideas`` source that ``/api/ict/track-record`` reads,
    so every number (win rate, exp_r, total_r) reconciles exactly.

    The mute flags from Phase 1 are inlined:
      * ``global_mute`` — True while the trailing N ideas are all losses.
      * ``muted`` — whether the symbol currently carries a mute rule.
      * ``protection_rules`` — list of rule names that apply.
    """
    from datetime import datetime, timedelta, timezone
    from services.ict import performance as perf_mod
    from services.ict.protections import ProtectionManager

    from services.trade_enrichment import server_now
    since = (server_now(_ict_offset()) - timedelta(days=max(1, min(int(days), 3650)))).isoformat(timespec="seconds")
    rows = [r for r in storage.sql.ideas_for_training(("live",))
            if str(r.get("detected_at") or "") >= since]

    report = perf_mod.performance_report(rows, kind=kind)

    # Annotate mute status per symbol (aggregate across timeframes). Prefer the
    # worker's published state when fresh (~20 s cycle); recompute only when it is
    # stale or absent (review #10 — no full idea scan per request).
    published = storage.sql.get_value("ict_worker_status", {}) or {}
    published_at = _kv_age_seconds(published.get("updated_at"))
    prot_status = published.get("protections") if isinstance(published.get("protections"), dict) else None
    prot_source = "published"
    if prot_status is None or "muted" not in prot_status or published_at is None or published_at > 120:
        prot = ProtectionManager(storage.sql)
        prot.refresh()
        prot_status = prot.status()
        prot_source = "recomputed"
    flags: dict[str, set[str]] = {}
    for m in prot_status["muted"]:
        sym = m["symbol"]
        flags.setdefault(sym, set()).update(m["rules"])
    if prot_status["global_mute"]:
        global_reason = str(prot_status.get("global_reason") or "max_drawdown")

    annotated = []
    for entry in report["by_symbol"]:
        sym = entry["label"]
        rules = sorted(flags.get(sym, set()))
        if prot_status["global_mute"] and not rules:
            rules = [global_reason]              # the mute has a visible cause (review #9)
        annotated.append({
            **entry,
            "muted": sym in flags or prot_status["global_mute"],
            "protection_rules": rules,
        })

    report["by_symbol"] = annotated
    report["global_mute"] = prot_status["global_mute"]
    report["global_reason"] = prot_status["global_reason"]
    report["gate_protections_source"] = prot_source
    report["generated_at"] = datetime.now(tz=timezone.utc).isoformat(timespec="seconds")
    return report


# --------------------------------------------------------------------- ai (fase 3)

@app.get("/api/ict/ai/status")
def ict_ai_status():
    """Reviewer state, provider, budget and the shadow-mode comparison (never the key)."""
    from datetime import datetime
    from services.ai import settings as ai_settings
    from services.ict.ai_reviewer import AiReviewer
    status = storage.sql.get_value("ict_ai_reviewer_status", None)
    if status is None:
        status = AiReviewer(store=storage.sql).status()
    from services.ict import shadow as _shadow
    import config as app_config
    counts = storage.sql.ai_review_counts(day_prefix=datetime.now().strftime("%Y-%m-%d"))
    rows = storage.sql.ai_reviews_for_training(limit=2000)
    labelled = [r for r in rows if r.get("outcome") in ("alvo", "stop")]
    _min_labelled = int(getattr(app_config, "ICT_SHADOW_MIN_LABELLED", 100))
    comparison = _shadow.shadow_report(rows, min_labelled=_min_labelled)
    _paired = _shadow.paired_v2v3(rows)
    _promotion = _shadow.promotion_decision(
        comparison, _paired, min_labelled=_min_labelled,
        min_paired=int(getattr(app_config, "ICT_SHADOW_MIN_PAIRED", 30)))

    def _stats(items: list[dict[str, Any]]) -> dict[str, Any]:
        return _shadow._stats(items)
    # Fase 5: model race — the same comparison, per model arm.
    by_model: dict[str, Any] = {}
    for row in labelled:
        by_model.setdefault(str(row.get("model") or "?"), []).append(row)
    models: dict[str, Any] = {}
    for model_name, rows_model in sorted(by_model.items()):
        m_operate = [r for r in rows_model if r.get("verdict") == "operar"]
        m_skip = [r for r in rows_model if r.get("verdict") in ("aguardar", "descartar")]
        models[model_name] = {"labelled": len(rows_model), "operate": _stats(m_operate), "skip": _stats(m_skip)}
    # A/B split of the shadow comparison by prompt arm.
    ab: dict[str, Any] = {}
    if app_config.ICT_AI_PROMPT_AB:
        by_arm: dict[str, list[dict[str, Any]]] = {}
        for row in labelled:
            by_arm.setdefault(str(row.get("prompt_version") or "?"), []).append(row)
        for version, rows_arm in sorted(by_arm.items()):
            arm_operate = [r for r in rows_arm if r.get("verdict") == "operar"]
            arm_skip = [r for r in rows_arm if r.get("verdict") in ("aguardar", "descartar")]
            ab[version] = {"labelled": len(rows_arm), "operate": _stats(arm_operate), "skip": _stats(arm_skip)}
    return {"reviewer": status, "provider": ai_settings.provider_info(), "counts": counts,
            "shadow": comparison, "paired_v2v3": _paired, "promotion": _promotion,
            "gate": bool(app_config.ICT_AI_GATE), "ab": ab, "by_model": models,
            "drex_calibration": storage.sql.get_value("drex_calibration_report", None)}


@app.post("/api/ict/ai/drex-calibrate")
def ict_ai_drex_calibrate():
    """Recompute the Drex calibration report (Brier/ECE vs realized R)."""
    from services.ai.drex_calibration import calibrate
    return calibrate(storage.sql)


@app.get("/api/ict/drift")
def ict_drift():
    """Drift live vs baseline por (símbolo, TF) + kill candidates (Fase 4).

    Diagnóstico sempre disponível; a regra de mute só atua com
    `ICT_PROT_DRIFT_ENABLED=true`.
    """
    from services.ict import drift as _drift
    import config as app_config
    report = _drift.drift_report(
        storage.sql.ideas_for_training(sources=("live",)),
        recent_n=int(getattr(app_config, "ICT_PROT_DRIFT_RECENT_N", 20)),
        min_n=int(getattr(app_config, "ICT_PROT_DRIFT_MIN_N", 30)))
    report["rule_enabled"] = bool(getattr(app_config, "ICT_PROT_DRIFT_ENABLED", False))
    return report


@app.get("/api/ict/tester")
def ict_tester_report():
    """Último ciclo do tester automático (Fase 4; MT5-free)."""
    return storage.sql.get_value("ict_tester_report", None) or {"published": False}


@app.post("/api/ict/tester/run")
def ict_tester_run():
    """Roda um ciclo do tester agora (no máximo um replay; MT5-free)."""
    from services.ict import tester as _tester
    import config as app_config
    return _tester.run_cycle(
        storage.sql, interval_hours=float(getattr(app_config, "ICT_AUTO_BACKFILL_HOURS", 24.0)))


@app.get("/api/ict/reports/daily")
def ict_daily_report():
    """Fase 4(c): the latest daily summary of resolved ideas (published by the worker at ~21h server)."""
    return storage.sql.get_value("ict_daily_report", None) or {"published": False}


@app.get("/api/ict/reports/weekly")
def ict_weekly_report():
    """Fase 5: the latest automatic weekly report (performance by group + AI stats)."""
    return storage.sql.get_value("ict_weekly_report", None) or {"published": False}


@app.get("/api/ict/ai/command")
def ict_ai_command():
    """Centro de comando da corrida de modelos: saúde por braço, ranking parcial,
    matriz de concordância e atividade recente (never the key)."""
    from datetime import datetime, timedelta
    from services.ict.ai_reviewer import AiReviewer
    import config as app_config
    reviewer = AiReviewer(store=storage.sql)
    status = storage.sql.get_value("ict_ai_reviewer_status", None) or reviewer.status()
    since = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
    rows = storage.sql.latest_ai_reviews(limit=4000, since=since)
    models = list(app_config.ICT_AI_MODELS) or [status.get("models", ["?"])[0]]
    # Retired arms may still exist until the explicit maintenance command is
    # run. They must never contaminate the active command centre meanwhile.
    active_models = set(models)

    arms: dict[str, dict[str, Any]] = {}
    for name in models:
        arms[name] = {"model": name, "valid": 0, "invalid": 0, "failed": 0, "tokens": 0,
                      "latency_ms": [], "last_error": None, "last_review_at": None,
                      "operate": {"n": 0, "exp_r": None, "ci95": None}, "skip": {"n": 0},
                      "fallback_count": 0, "last_payload_hash": None, "bad_json": 0}
    by_idea: dict[str, dict[str, str]] = {}
    for row in rows:
        name = str(row.get("model") or "?")
        if name not in active_models:
            continue
        arm = arms[name]
        state = row.get("status") or ""
        if row.get("via_fallback"):
            arm["fallback_count"] += 1
        arm["last_payload_hash"] = (row.get("input_hash") or arm["last_payload_hash"] or "")[:16] or None
        if state == "valid":
            arm["valid"] += 1
            arm["tokens"] += int(row.get("tokens") or 0)
            if row.get("latency_ms") is not None:
                arm["latency_ms"].append(int(row["latency_ms"]))
            verdict = row.get("verdict")
            if verdict == "operar":
                arm["operate"]["n"] += 1
            elif verdict in ("aguardar", "descartar"):
                arm["skip"]["n"] += 1
        elif state == "invalid":
            arm["invalid"] += 1
            arm["last_error"] = (row.get("error") or "resposta inválida")[:120]
        elif state.startswith("error"):
            arm["failed"] += 1
            arm["last_error"] = (row.get("error") or state)[:120]
            if "bad_json" in state or "bad_json" in str(row.get("error") or "").lower():
                arm["bad_json"] += 1
        arm["last_review_at"] = row.get("created_at") or arm["last_review_at"]
        if state == "valid":
            by_idea.setdefault(str(row.get("idea_id")), {})[name] = row.get("verdict")

    # An arm is only paused when its provider breaker is open AND its NVIDIA
    # fallback cannot take over (per-provider state, fallback-aware).
    breaker_map = status.get("breaker") or {}

    def _arm_paused(entry) -> bool:
        if not isinstance(entry, dict):
            return bool((entry or {}).get("open"))
        return bool(entry.get("open")) and not bool(entry.get("fallback_ready"))

    breaker_open = any(_arm_paused(b) for b in breaker_map.values()) if isinstance(breaker_map, dict) else bool(breaker_map.get("open"))
    for name, arm in arms.items():
        latencies = sorted(arm["latency_ms"])
        n = len(latencies)
        arm["latency_ms_avg"] = round(sum(latencies) / n) if n else None
        arm["latency_ms_p50"] = latencies[(n - 1) // 2] if n else None
        arm["latency_ms_p95"] = latencies[min(n - 1, int(n * .95))] if n else None
        arm["latency_ms"] = None
        total = arm["valid"] + arm["invalid"] + arm["failed"]
        recent_bad = arm["invalid"] + arm["failed"]
        if breaker_open:
            arm["health"] = "pausado"
        elif total >= 3 and recent_bad / max(total, 1) >= 0.5:
            arm["health"] = "falhando"
        elif recent_bad and recent_bad >= 2:
            arm["health"] = "degradado"
        elif total:
            arm["health"] = "ok"
        else:
            arm["health"] = "sem amostra"
        arm["invalid_rate"] = round(arm["invalid"] / max(arm["valid"] + arm["invalid"], 1), 3)
        attempts = arm["valid"] + arm["invalid"] + arm["failed"]
        arm["bad_json_rate"] = round(arm.pop("bad_json") / max(attempts, 1), 3)

    # Ranking: E[R] of each arm's "operar" verdicts, labelled by the idea outcome.
    labelled = storage.sql.ai_reviews_for_training(limit=4000)
    for row in labelled:
        if row.get("outcome") not in ("alvo", "stop"):
            continue
        arm = arms.get(str(row.get("model") or "?"))
        if not arm:
            continue
        value = row.get("result_r") if row.get("result_r") is not None else row.get("limit_r")
        if value is None:
            continue
        if row.get("verdict") == "operar":
            arm["operate"].setdefault("_rs", []).append(float(value))
        elif row.get("verdict") in ("aguardar", "descartar"):
            # What the arm avoided by skipping: negative average = good filter.
            arm["skip"].setdefault("_rs", []).append(float(value))
    leader = None
    for arm in arms.values():
        rs = arm["operate"].pop("_rs", None)
        if rs:
            arm["operate"]["exp_r"] = round(sum(rs) / len(rs), 3)
            arm["operate"]["hit_rate"] = round(sum(1 for v in rs if v > 0) / len(rs), 3)
            if len(rs) > 1:
                mean = sum(rs) / len(rs)
                sd = (sum((x - mean) ** 2 for x in rs) / (len(rs) - 1)) ** 0.5
                ci = 1.96 * sd / len(rs) ** 0.5
                arm["operate"]["ci95"] = [round(arm["operate"]["exp_r"] - ci, 3), round(arm["operate"]["exp_r"] + ci, 3)]
            arm["operate"]["n"] = len(rs)
            arm["operate"]["wins"] = sum(1 for v in rs if v > 0)
        skipped_rs = arm["skip"].pop("_rs", None)
        if skipped_rs:
            arm["skip"]["n"] = len(skipped_rs)
            # Average R of the ideas the arm told us to skip. Negative = the arm
            # filtered out losers (good); positive = it skipped winners (too shy).
            arm["skip"]["exp_r"] = round(sum(skipped_rs) / len(skipped_rs), 3)

    # Conviction calibration: does "alta" actually hit more often than "media"?
    # Brier score over 'operar' verdicts with a labelled outcome — implied
    # confidence from conviction, outcome 1.0 (alvo) / 0.0 (stop). Lower = better
    # calibrated; a model with brier > 0.5 is anti-informative.
    implied = {"alta": 0.75, "media": 0.5, "baixa": 0.25}
    for row in labelled:
        if row.get("outcome") not in ("alvo", "stop"):
            continue
        arm = arms.get(str(row.get("model") or "?"))
        if not arm or row.get("verdict") != "operar" or not row.get("conviction"):
            continue
        p = implied.get(str(row["conviction"]).lower())
        if p is None:
            continue
        outcome = 1.0 if row["outcome"] == "alvo" else 0.0
        cal = arm["operate"].setdefault("_cal", {"squared": [], "hits": {}})
        cal["squared"].append((p - outcome) ** 2)
        cal["hits"].setdefault(str(row["conviction"]).lower(), []).append(outcome)
    for arm in arms.values():
        cal = arm["operate"].pop("_cal", None)
        if not cal or not cal["squared"]:
            continue
        arm["operate"]["brier"] = round(sum(cal["squared"]) / len(cal["squared"]), 3)
        arm["operate"]["brier_n"] = len(cal["squared"])
        arm["operate"]["conviction_hit_rate"] = {
            level: round(sum(vals) / len(vals), 3)
            for level, vals in sorted(cal["hits"].items()) if vals
        }

    # Composite leadership score: E[R] discounted by the arm's garbage rate —
    # a model with a high invalid/bad_json share cannot "lead" on a lucky tail.
    leader = None
    for arm in arms.values():
        op = arm["operate"]
        score = None
        if op.get("exp_r") is not None and op.get("n", 0) >= 10:
            penalty = (1.0 - arm.get("invalid_rate", 0.0)) * (1.0 - arm.get("bad_json_rate", 0.0))
            score = round(op["exp_r"] * max(penalty, 0.0), 3)
        arm["operate"]["score"] = score
        if arm["health"] == "ok" and score is not None:
            if leader is None or score > arms[leader]["operate"]["score"]:
                leader = arm["model"]

    # Agreement matrix: do the arms give the same verdict for the same idea?
    agreement: dict[str, dict[str, Any]] = {}
    names = sorted(arms)
    for a in names:
        for b in names:
            if a >= b:
                continue
            shared = [(v.get(a), v.get(b)) for v in by_idea.values() if a in v and b in v]
            agree = sum(1 for x, y in shared if x == y)
            agreement[f"{a}|{b}"] = {"shared": len(shared), "agree": agree,
                                     "rate": round(agree / len(shared), 3) if shared else None}

    # Technical-health ranking: which arms/providers are failing mechanically
    # (timeouts, empty replies, bad JSON, transport errors), worst first.
    from datetime import timedelta as _td
    err_rows = storage.sql.ai_review_error_counts(since=(datetime.now() - _td(days=7)).isoformat(timespec="seconds"))
    PROVIDER_LABELS = {"anyrouter.dev": "Router (P2)", "integrate.api.nvidia.com": "NVIDIA NIM (P3)",
                       "console.nace.ai": "Nace / Drex (P4)"}

    def _provider_of(model: str) -> dict[str, str]:
        _, base = __import__("services.ai.settings", fromlist=["settings"]).provider_for(model)
        if str(model).startswith("wusrouter/"):
            label = "WusRouter (P5)"
        elif str(model).startswith("experientiallabs/"):
            label = "ExperientialLabs (P6)"
        else:
            label = next((v for k, v in PROVIDER_LABELS.items() if k in base), base)
        return {"base_url": base, "provider": label}

    errors_by_model: dict[str, dict[str, int]] = {}
    last_error_at: dict[str, str] = {}
    for r in err_rows:
        model = str(r.get("model") or "?")
        code = str(r.get("status") or "").split(":", 1)[-1]
        errors_by_model.setdefault(model, {})[code] = int(r.get("n") or 0)
        if r.get("last_at"):
            prev = last_error_at.get(model)
            if not prev or str(r["last_at"]) > prev:
                last_error_at[model] = str(r["last_at"])

    tech_ranking = []
    for name, arm in arms.items():
        errs = errors_by_model.get(name, {})
        fail_total = sum(errs.values())
        attempts = arm["valid"] + arm["invalid"] + arm["failed"]
        fail_rate = round(fail_total / max(attempts, 1), 3) if attempts else None
        prov = _provider_of(name)
        brk = (status.get("breaker") or {}).get(name) or {}
        paused = bool(brk.get("open")) and not bool(brk.get("fallback_ready"))
        # Worst technical state first: paused > failing > degraded > ok.
        if paused:
            tech = "pausado"
        elif fail_rate is not None and fail_rate >= 0.5 and attempts >= 3:
            tech = "falhando"
        elif arm["failed"] >= 2 or (arm.get("bad_json_rate") or 0) >= 0.2:
            tech = "degradado"
        else:
            tech = "ok"
        tech_ranking.append({
            "model": name, "provider": prov["provider"], "base_url": prov["base_url"],
            "tech_status": tech,
            "errors": errs, "attempts": attempts, "success_rate": round(arm["valid"] / attempts, 3) if attempts else None,
            "fail_total": fail_total, "fail_rate": fail_rate,
            "timeout": errs.get("timeout", 0), "empty_content": errs.get("empty_content", 0),
            "bad_json": errs.get("bad_json", 0) + errs.get("bad_response", 0),
            "upstream": errs.get("upstream", 0) + errs.get("circuit_open", 0) + errs.get("http_503", 0) + errs.get("http_502", 0),
            "invalid": arm["invalid"], "invalid_rate": arm.get("invalid_rate"),
            "latency_ms_avg": arm.get("latency_ms_avg"), "latency_ms_p50": arm.get("latency_ms_p50"),
            "latency_ms_p95": arm.get("latency_ms_p95"),
            "breaker_open": bool(brk.get("open")), "breaker_failures": int(brk.get("failures") or 0),
            "fallback_ready": bool(brk.get("fallback_ready")),
            "via_fallback_count": arm.get("fallback_count", 0),
            "last_error": arm.get("last_error"), "last_error_at": last_error_at.get(name),
            "last_review_at": arm.get("last_review_at"),
        })
    order = {"pausado": 0, "falhando": 1, "degradado": 2, "ok": 3}
    tech_ranking.sort(key=lambda a: (order.get(a["tech_status"], 9), -(a["fail_total"]), a["model"] or ""))

    # Provider-level rollup: aggregate every arm that rides on the same base URL.
    providers: dict[str, dict[str, Any]] = {}
    for entry in tech_ranking:
        p = providers.setdefault(entry["base_url"], {"provider": entry["provider"], "base_url": entry["base_url"],
                                                     "models": [], "fail_total": 0, "timeout": 0, "empty_content": 0,
                                                     "breaker_open": False, "fallback_models": 0})
        p["models"].append(entry["model"])
        p["fail_total"] += entry["fail_total"]
        p["timeout"] += entry["timeout"]
        p["empty_content"] += entry["empty_content"]
        p["breaker_open"] = p["breaker_open"] or entry["breaker_open"]
        p["fallback_models"] += int(entry["fallback_ready"])
    provider_health = sorted(providers.values(), key=lambda p: -p["fail_total"])

    # Current health is intentionally independent of the seven-day error
    # ledger. A recovered arm should show as operational now while its historic
    # outage stays visible below for diagnosis.
    current_since = (datetime.now() - timedelta(hours=24)).isoformat(timespec="seconds")
    current_rows = storage.sql.latest_ai_reviews(limit=2000, since=current_since)
    current_tech = []
    now = datetime.now()
    for name in models:
        attempts_rows = [row for row in current_rows if row.get("model") == name]
        valid = sum(row.get("status") == "valid" for row in attempts_rows)
        invalid = sum(row.get("status") == "invalid" for row in attempts_rows)
        failed = sum(str(row.get("status") or "").startswith("error:") for row in attempts_rows)
        latest = max(attempts_rows, key=lambda row: str(row.get("created_at") or ""), default=None)
        brk = (status.get("breaker") or {}).get(name) or {}
        paused = bool(brk.get("open")) and not bool(brk.get("fallback_ready"))
        age_seconds = None
        if latest and latest.get("created_at"):
            try:
                age_seconds = max(0, int((now - datetime.fromisoformat(str(latest["created_at"]))).total_seconds()))
            except (TypeError, ValueError):
                pass
        last_status = str((latest or {}).get("status") or "")
        if paused:
            current_status = "pausado"
        elif last_status == "valid":
            current_status = "operando"
        elif last_status:
            current_status = "falhando"
        else:
            current_status = "sem amostra"
        latest_error = (latest or {}).get("error") if last_status != "valid" else None
        current_tech.append({
            "model": name, "provider": _provider_of(name)["provider"], "status": current_status,
            "attempts_24h": len(attempts_rows), "valid_24h": valid, "invalid_24h": invalid,
            "failed_24h": failed, "success_rate": round(valid / len(attempts_rows), 3) if attempts_rows else None,
            "last_status": last_status or None, "last_review_at": (latest or {}).get("created_at"),
            "age_seconds": age_seconds, "failure_class": last_status.split(":", 1)[-1] if last_status.startswith("error:") else ("invalid_contract" if last_status == "invalid" else None),
            "last_error": latest_error, "fallback_recovered": bool((latest or {}).get("via_fallback") and last_status == "valid"),
            "breaker_open": bool(brk.get("open")),
        })
    current_order = {"pausado": 0, "falhando": 1, "sem amostra": 2, "operando": 3}
    current_tech.sort(key=lambda row: (current_order.get(row["status"], 9), row["model"]))

    counts = storage.sql.ai_review_counts()
    recent = [_ai_review_view(r) for r in storage.sql.latest_ai_reviews(limit=25)]
    budget = status.get("budget") or {}
    from services.ict import shadow as _shadow
    labels_all = storage.sql.ai_reviews_for_training(limit=4000)
    shadow_report = _shadow.shadow_report(
        labels_all, min_labelled=int(getattr(app_config, "ICT_SHADOW_MIN_LABELLED", 100)))
    paired = _shadow.paired_v2v3(labels_all)
    promotion = _shadow.promotion_decision(
        shadow_report, paired,
        min_labelled=int(getattr(app_config, "ICT_SHADOW_MIN_LABELLED", 100)),
        min_paired=int(getattr(app_config, "ICT_SHADOW_MIN_PAIRED", 30)))
    return {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "reviewer": {"state": status.get("state"), "enabled": status.get("enabled"),
                     "breaker": status.get("breaker"), "errors": status.get("errors") or [],
                     "cycles": status.get("cycles"), "stats": status.get("stats") or {},
                     "prompt": {"version": status.get("prompt_version"), "ab": status.get("prompt_ab")}},
        "budget": {"daily_limit": app_config.ICT_AI_MAX_REVIEWS_PER_DAY, "client_calls_today": vyce_client_calls(),
                   "max_per_hour": app_config.ICT_AI_MAX_PER_HOUR, "reviews_today": counts.get("valid", 0) + counts.get("invalid", 0)},
        "models": [arms[name] for name in models if name in arms] + [arms[n] for n in arms if n not in models],
        "current_tech": current_tech,
        "tech_ranking": tech_ranking,
        "provider_health": provider_health,
        "leader": leader,
        "drex_calibration": storage.sql.get_value("drex_calibration_report", None),
        "agreement": agreement,
        "gate": {"enabled": bool(app_config.ICT_AI_GATE),
                 "min_labelled": int(getattr(app_config, "ICT_SHADOW_MIN_LABELLED", 100)),
                 "labelled_total": sum(a["operate"]["n"] + a["skip"]["n"] for a in arms.values())},
        "shadow": shadow_report, "paired_v2v3": paired, "promotion": promotion,
        "recent": recent,
    }


def vyce_client_calls():
    from services.ai import vyce_client
    return vyce_client.calls_today()


@app.get("/api/ict/ai/reviews")
def ict_ai_reviews(limit: int = Query(100, ge=1, le=500), status: Optional[str] = None):
    """Latest reviews (board shows them joined to ideas; this is the raw feed). P2-04: filter before limit."""
    # Filter in SQL (before LIMIT) — Python filtering after LIMIT undercounts.
    where, params = [], []
    if status:
        where.append("status = ?"); params.append(status)
    sql = f"SELECT * FROM ict_ai_reviews {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY created_at DESC, review_id LIMIT ?"
    rows = storage.sql.latest_ai_reviews(limit=limit, status=status)
    return {"items": [_ai_review_view(r) for r in rows], "counts": storage.sql.ai_review_counts()}


@app.post("/api/ict/ai/review/{idea_id}")
def ict_ai_review_now(idea_id: str):
    """On-demand review (the card button). Same budget, cache and validation as the worker."""
    from services.ict.ai_reviewer import AiReviewer
    idea = storage.sql.get_idea(idea_id)
    if idea is None:
        raise HTTPException(404, "Idea not found")
    reviewer = AiReviewer(store=storage.sql)
    result = reviewer.review_idea(idea, source="on_demand")
    code = 200 if result.get("status") in {"valid", "error:daily_limit", "error:not_configured", "error:circuit_open", "rate_limited"} else 200
    return {**result, "review": _ai_review_view(result) if result.get("status") == "valid" else None}


class DrexQueryRequest(BaseModel):
    symbol: str = Field(min_length=1, max_length=40)


def _materialized_drex_summaries(up: str) -> Optional[dict[str, Any]]:
    """Fresh per-TF Drex summaries from the worker's kv view (Task 10).

    Freshness reuses the endpoint's rule: close within TF + 120s grace. Returns
    only timeframes that are present, valid and fresh — the caller falls back
    to the bar sweep for the missing ones. Resolves the broker symbol first
    (the kv key is the broker symbol, never the canonical one).
    """
    from datetime import datetime, timedelta, timezone
    from services.context.reader import validated_context
    broker = _resolve_broker_symbol(up)
    if not broker:
        return None
    raw = storage.sql.get_value(f"ict_market_context_latest:{broker}")
    if not isinstance(raw, dict) or raw.get("schema_version") != 1:
        return None
    offset_hours = raw.get("server_utc_offset_hours")
    if offset_hours is None:
        return None
    try:
        offset = float(offset_hours)
    except (TypeError, ValueError):
        return None
    summaries = raw.get("drex_summary")
    if not isinstance(summaries, dict) or not summaries:
        return None
    # Server clock = UTC now + broker offset (same convention as
    # ``ict_context``); subtracting it would age every close by 2x the offset.
    now_server = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=offset)
    out: dict[str, Any] = {}
    for tf in ("M15", "H1", "H4"):
        entry = summaries.get(tf)
        if not isinstance(entry, dict):
            continue
        # Freshness comes from the timeframe's context doc when present.
        ctx_doc = (raw.get("timeframes") or {}).get(tf) or {}
        good = validated_context(ctx_doc) if ctx_doc else None
        if good is None:
            continue
        try:
            close = datetime.fromisoformat(str(good.get("time") or "").replace("Z", ""))
        except (TypeError, ValueError):
            continue
        minutes = {"M15": 15, "H1": 60, "H4": 240}[tf]
        age = (now_server - close).total_seconds()
        if age < -120 or age > minutes * 60 + 120:
            continue  # future or stale: not current
        out[tf.lower()] = entry
    return out or None


def _drex_context(symbol: str) -> dict[str, Any]:
    """Rich, read-only context for one symbol from the ICT store.

    Grounded in the alert theory: H4 bias governs, zones carry the liquidity
    narrative, sweeps/MSS show recent raids, and per-timeframe closes give the
    momentum and range position the decision model needs.

    Task 10: when the worker's materialized kv view has fresh per-TF summaries,
    the bar sweep is skipped for those timeframes (zero ``list_bars`` calls);
    missing timeframes fall back to the legacy sweep.
    """
    from datetime import datetime, timedelta, timezone
    sym = str(symbol or "").strip()
    up = sym.upper()
    ctx: dict[str, Any] = {"timeframes": {}}
    match = next((h for h in storage.sql.list_ict_health() if str(h.get("symbol") or "").upper() == up), None)
    if match:
        ctx["bias"] = match.get("bias")
        if match.get("best_score"):
            ctx["setup_score"] = int(match.get("best_score"))
    # Per-timeframe structure: materialized summaries first, bar sweep fallback.
    materialized = _materialized_drex_summaries(up) or {}
    for tf, window in (("M15", 96), ("H1", 48), ("H4", 42)):
        if tf.lower() in materialized:
            ctx["timeframes"][tf.lower()] = materialized[tf.lower()]
            if tf == "M15":
                ctx["_m15_closes_source"] = []  # summary already carries last10
                ctx["_m15_summary_only"] = True
            continue
        try:
            bars = storage.sql.list_bars(sym, tf, limit=window) or []
        except Exception:
            bars = []
        closes = [float(b.get("close") or 0) for b in bars if b.get("close")]
        if tf == "M15":
            # Keep the raw M15 closes around so the on-demand query can compute
            # the honest 10-interval return (`change_pct_last10`) separately from
            # the 96-bar (24h) window that `scan_symbol` consumes.
            ctx["_m15_closes_source"] = bars
        if len(closes) >= 5:
            last, first = closes[-1], closes[0]
            hi, lo = max(closes), min(closes)
            ctx["timeframes"][tf.lower()] = {
                "last_close": last,
                "change_pct": round((last - first) / first * 100, 2) if first else None,
                "range_position_pct": round((last - lo) / (hi - lo) * 100, 1) if hi > lo else 50.0,
            }
    try:
        zones = storage.sql.list_zones(symbol=sym, limit=500, status="active", min_score=0) or []
    except Exception:
        zones = []
    ctx["active_zones"] = len(zones)
    close = (ctx["timeframes"].get("m15") or {}).get("last_close")
    if close and zones:
        dists = []
        for z in zones:
            for edge in (z.get("top"), z.get("bottom")):
                try:
                    dists.append(abs(float(edge) - close) / close * 100)
                except (TypeError, ValueError, ZeroDivisionError):
                    pass
        if dists:
            ctx["nearest_zone_pct"] = round(min(dists), 3)
    # Recent raids (last 12h) — the events the alert feed is built from.
    try:
        since = (datetime.now(timezone.utc) - timedelta(hours=12)).isoformat()
        alerts = storage.sql.list_alerts(since=since, symbol=sym, limit=500) or []
        ctx["sweeps_12h"] = sum(1 for a in alerts if a.get("type") == "SWEEP_DETECTED")
        ctx["mss_12h"] = sum(1 for a in alerts if a.get("type") == "MSS_CONFIRMED")
    except Exception:
        ctx["sweeps_12h"] = 0
        ctx["mss_12h"] = 0
    # Killzone state computed locally (same source as /health).
    # NOTE: no broken storage-module import here (the old line pointed at a
    # non-existent path); that swallowed ModuleNotFoundError used to force
    # killzone to "none" forever.
    try:
        from services.trade_enrichment import killzone_status, server_now
        offset = _ict_offset()
        kz = killzone_status(server_now(offset), offset)
        ctx["killzone"] = (kz.get("current") or {}).get("name") if isinstance(kz.get("current"), dict) else (kz.get("current") or "none")
    except Exception:
        ctx["killzone"] = "none"
    # Measured market context (Task 10): compact per-TF facts from the worker's
    # materialized view, validated by the v1 reader (fresh ones only).
    try:
        broker_for_ctx = _resolve_broker_symbol(up) or up
        raw = storage.sql.get_value(f"ict_market_context_latest:{broker_for_ctx}")
        if isinstance(raw, dict) and raw.get("schema_version") == 1:
            from services.context.reader import validated_context
            measured: dict[str, Any] = {}
            for tf, doc in (raw.get("timeframes") or {}).items():
                good = validated_context(doc)
                if good:
                    measured[str(tf).upper()] = {
                        "schema": good.get("schema"), "time": good.get("time"),
                        "regime": good.get("regime"),
                        "volatility_state": (good.get("volatility") or {}).get("volatility_state"),
                        "atr_percentile": (good.get("volatility") or {}).get("atr_percentile"),
                    }
            if measured:
                ctx["market_context"] = measured
    except Exception:
        pass
    return ctx


def _drex_query_context(ctx: dict[str, Any]) -> dict[str, Any]:
    """Adapter-facing context for the on-demand Drex query (one symbol).

    ``change_pct_last10`` is the return over the last 10 M15 intervals
    (closes[-1] vs closes[-11]) — NOT the 96-bar (24h) window stored in
    ``timeframes.m15.change_pct``, which ``scan_symbol`` consumes as-is.
    """
    working = {k: v for k, v in ctx.items() if k != "_m15_closes_source"}
    closes = [float(b.get("close") or 0) for b in (ctx.get("_m15_closes_source") or []) if b.get("close")]
    last10 = None
    if len(closes) >= 11 and closes[-11]:
        last10 = round((closes[-1] / closes[-11] - 1) * 100, 2)
    m15 = (ctx.get("timeframes") or {}).get("m15") or {}
    working.update({"last_close": m15.get("last_close"),
                    "change_pct_last10": last10,
                    "range_position_pct": m15.get("range_position_pct")})
    mc = ctx.get("market_context")
    if isinstance(mc, dict) and mc:
        working["market_context"] = mc
    return working


@app.post("/api/ict/ai/drex-query")
def ict_ai_drex_query(req: DrexQueryRequest):
    """On-demand Drex (Nace) decision for one asset: comprar / vender / aguardar."""
    from fastapi.responses import JSONResponse
    from services.ai import drex_adapter
    if not drex_adapter.is_configured():
        return JSONResponse(status_code=503, content={"status": "disabled",
                                                       "reason": "METATRADER_DASH_AI4_API_KEY nao configurada"})
    symbol = req.symbol.strip().upper()
    ctx = _drex_context(symbol)
    context = _drex_query_context(ctx)
    result = drex_adapter.query_asset(symbol, context)
    if result.get("status") != "ok":
        return JSONResponse(status_code=502, content=result)
    return result


@app.post("/api/ict/ai/drex-scan")
def ict_ai_drex_scan(body: dict = Body(default=None)):
    """Bulk Drex scan: one call per mapped asset, answering M15/H1/H4 verdicts.

    Groups results by the H4 (HTF) verdict — the timeframe the ICT theory says
    governs — and sorts each group by confidence (H4 probability of that
    verdict, tie-broken by the weighted directional edge across timeframes).
    """
    import time as _time
    from concurrent.futures import ThreadPoolExecutor
    from fastapi.responses import JSONResponse
    from datetime import datetime as _dt
    from services.ai import drex_adapter
    if not drex_adapter.is_configured():
        return JSONResponse(status_code=503, content={"status": "disabled",
                                                       "reason": "METATRADER_DASH_AI4_API_KEY nao configurada"})
    requested = (body or {}).get("symbols")
    mapped = [s.get("symbol") for s in storage.sql.list_ict_health()
              if s.get("status") == "mapped" and s.get("symbol")]
    symbols = [str(s).upper() for s in (requested or mapped) if s]
    if not symbols:
        return JSONResponse(status_code=409, content={"status": "empty",
                                                       "reason": "nenhum ativo mapeado no universo ICT"})
    symbols = list(dict.fromkeys(symbols))[: drex_adapter.SCAN_LIMIT]
    started = _time.time()
    with ThreadPoolExecutor(max_workers=6) as pool:
        items = list(pool.map(lambda s: drex_adapter.scan_symbol(s, _drex_context(s)), symbols))
    # Group by H4 verdict; confidence = H4 probability of that verdict, with a
    # weighted directional edge (H4 50% / H1 30% / M15 20%) as tie-breaker.
    def edge_of(item: dict) -> float:
        total = 0.0
        for tf, weight in (("h4", 0.5), ("h1", 0.3), ("m15", 0.2)):
            probs = ((item.get("timeframes") or {}).get(tf) or {}).get("probabilities") or {}
            total += weight * (float(probs.get("comprar") or 0) - float(probs.get("vender") or 0))
        return total

    def conf_of(item: dict) -> float:
        h4 = ((item.get("timeframes") or {}).get("h4") or {}).get("probabilities") or {}
        return float(h4.get("comprar") or 0), float(h4.get("vender") or 0)

    groups: dict[str, list[dict[str, Any]]] = {"comprar": [], "vender": [], "aguardar": []}
    errors = []
    for item in items:
        if item.get("status") != "ok":
            errors.append({"symbol": item.get("symbol"), "reason": (item.get("reason") or "")[:160]})
            continue
        verdict = ((item.get("timeframes") or {}).get("h4") or {}).get("verdict") or "aguardar"
        item["edge"] = round(edge_of(item), 4)
        conf = conf_of(item)
        item["confidence"] = round(conf[0] if verdict == "comprar" else conf[1] if verdict == "vender" else
                                   float((((item.get("timeframes") or {}).get("h4") or {}).get("probabilities") or {}).get("aguardar") or 0), 4)
        groups.setdefault(verdict, []).append(item)
    for verdict, lst in groups.items():
        # Policy score first (D3): SETUP_A > SETUP_B > STAND_DOWN, then policy
        # probability; items without a policy (older responses) keep the
        # legacy confidence/edge ordering as fallback.
        lst.sort(key=lambda it: (
            {"SETUP_A": 2, "SETUP_B": 1}.get(((it.get("policy") or {}).get("action")) or "", -1),
            float((it.get("policy") or {}).get("score") or 0.0),
            it.get("confidence") or 0, it.get("edge") or 0), reverse=True)
    return {"status": "ok", "generated_at": _dt.now().isoformat(timespec="seconds"),
            "scanned": len(symbols), "ok": len(items) - len(errors), "errors": errors,
            "took_s": round(_time.time() - started, 1),
            "groups": {k: groups.get(k, []) for k in ("comprar", "vender", "aguardar")}}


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
def ict_chart(symbol: str, timeframe: str = "M15", count: int = Query(200, ge=50, le=1000),
              idea_id: Optional[str] = None, vp_run_id: Optional[str] = None):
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
    # Idea markers (phase 6): the symbol's recent ideas, newest first — the chart
    # draws them as a toggleable layer, so markers come and go with this payload.
    idea_markers = [{k: i.get(k) for k in ("idea_id", "direction", "state", "tier", "score", "detected_at", "outcome")}
                    for i in storage.sql.list_ideas(source="live", symbol=symbol, timeframe=timeframe, limit=20)]
    # Per-asset price precision: from the focused idea, else from any recent idea
    # of the instrument, else derived from the price magnitude — so every symbol's
    # chart carries its own digits, not a generic heuristic (personalization fix).
    digits = idea_overlay.get("digits") if idea_overlay else None
    if not isinstance(digits, int):
        digits = next((i.get("digits") for i in
                       (storage.sql.list_ideas(source="live", symbol=symbol, limit=5))), None)
    if not isinstance(digits, int):
        last_close = bars[-1].get("close") if bars else None
        digits = 2 if (last_close or 0) >= 1000 else 3 if (last_close or 0) >= 10 else 5 if (last_close or 0) >= 1 else 6
    value_profile = None
    if idea_id:
        from services.ict import vp_api

        observation = storage.sql.latest_vp_observation_for_idea(idea_id, run_id=vp_run_id)
        vp_run = storage.sql.get_vp_run(observation["run_id"]) if observation is not None else None
        value_profile = vp_api.chart_value_profile(observation, vp_run)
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
        "ideas": idea_markers, "digits": digits, "value_profile": value_profile,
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
