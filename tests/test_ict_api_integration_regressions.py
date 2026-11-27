"""Compile actual route bodies without importing the operational application."""
import ast
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Optional

from fastapi import Query
from services.storage.sqlite_store import SQLiteStore
from services.trade_enrichment import server_now


def routes(store):
    names = {"ict_ideas_list", "ict_track_record", "ict_performance", "strategy_performance", "_stats_by", "_kv_age_seconds"}
    tree = ast.parse(Path("api/main.py").read_text(encoding="utf-8"))
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names]
    for n in functions:
        n.decorator_list = []
    ns = {"Any": Any, "Optional": Optional, "Query": Query, "storage": SimpleNamespace(sql=store),
          "_ict_offset": lambda: 5.5, "_ict_prices": lambda: {}, "_idea_view": lambda i, *a: i,
          "_STATE_ORDER": {"confirmada": 0, "na_zona": 1, "armada": 2}}
    exec(compile(ast.Module(body=functions, type_ignores=[]), "api/main.py", "exec"), ns)
    return ns


def test_board_priority_is_sql_order_before_limit(tmp_path):
    store = SQLiteStore(tmp_path / "api.sqlite")
    ns = routes(store)
    now = server_now(5.5)
    rows = [{"idea_id": f"new-{i}", "source": "live", "state": "armada", "detected_at": now.isoformat(),
             "symbol": "GOLD", "timeframe": "M15"} for i in range(205)]
    rows.append({**rows[0], "idea_id": "old-confirmed", "state": "confirmada", "detected_at": (now - timedelta(days=10)).isoformat()})
    store.upsert_ideas(rows)
    result = ns["ict_ideas_list"](scope="board", source="live", symbol=None, timeframe=None, state=None, days=3, limit=1)
    assert [i["idea_id"] for i in result["items"]] == ["old-confirmed"]


def test_resolved_board_orders_resolution_before_limit_not_detection(tmp_path):
    store = SQLiteStore(tmp_path / "resolved.sqlite")
    ns = routes(store)
    now = server_now(5.5)
    rows = [{"idea_id": f"final-{i}", "source": "live", "state": "alvo", "detected_at": now.isoformat(),
             "resolved_at": (now - timedelta(hours=1)).isoformat(), "symbol": "GOLD", "timeframe": "M15"}
            for i in range(205)]
    rows.append({**rows[0], "idea_id": "old-detection-latest-resolution", "detected_at": (now - timedelta(days=10)).isoformat(),
                 "resolved_at": now.isoformat()})
    store.upsert_ideas(rows)
    result = ns["ict_ideas_list"](scope="board", source="live", symbol=None, timeframe=None, state=None, days=3, limit=1)
    assert [i["idea_id"] for i in result["items"]] == ["old-detection-latest-resolution"]


def test_performance_routes_share_server_clock_and_inclusive_cutoff(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "reports.sqlite")
    ns = routes(store)
    fixed = datetime(2026, 11, 27, 17, 30)
    import services.trade_enrichment as enrichment
    monkeypatch.setattr(enrichment, "server_now", lambda offset: fixed)
    cutoff = fixed - timedelta(days=1)
    row = {"idea_id": "before", "source": "live", "state": "alvo", "symbol": "GOLD", "canonical_symbol": "XAUUSD",
           "timeframe": "M15", "detected_at": (cutoff - timedelta(seconds=1)).isoformat(),
           "outcome": "alvo", "result_r": 1.0}
    store.upsert_ideas([row, {**row, "idea_id": "edge", "detected_at": cutoff.isoformat()}])
    track = ns["ict_track_record"](days=1)
    perf = ns["ict_performance"](days=1)
    assert track["live"]["m5"]["all"]["n"] == 1
    assert perf["by_symbol"][0]["n"] == 1
    comparison = ns["strategy_performance"](days=1)
    assert comparison["strategies"]["ICT_M5"]["summary"]["n"] == 1
    assert comparison["generated_at"] == fixed.isoformat()


def test_strategy_open_age_uses_same_broker_clock_as_cutoff(tmp_path, monkeypatch):
    store = SQLiteStore(tmp_path / "ages.sqlite")
    ns = routes(store)
    fixed = datetime(2026, 11, 27, 17, 30)
    import services.trade_enrichment as enrichment
    monkeypatch.setattr(enrichment, "server_now", lambda offset: fixed)
    store.upsert_ideas([{"idea_id": "open", "source": "live", "state": "confirmada", "tracking": True,
                         "symbol": "GOLD", "timeframe": "M15", "detected_at": (fixed - timedelta(hours=2)).isoformat(),
                         "trade": {"status": "open"}}])
    report = ns["strategy_performance"](days=1)
    assert report["strategies"]["ICT_M5"]["oldest_open_hours"] == 2.0
