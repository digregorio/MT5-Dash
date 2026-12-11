"""SQLite operational store contract tests."""
from __future__ import annotations

import json

from services.storage.sqlite_store import SQLiteStore


def test_migrations_are_idempotent(tmp_path):
    path = tmp_path / "ops.sqlite"
    SQLiteStore(path)
    store = SQLiteStore(path)  # reopen -> no error, single migration row
    health = store.health()
    assert health["schema_version"] == 17
    assert set(health["counts"]) >= {"snapshots", "trades", "zones", "ict_bars", "alerts", "ict_ideas", "ict_ai_reviews", "dst_trades"}


def test_reopening_store_migrates_legacy_dst_blob_into_append_only_history(tmp_path):
    path = tmp_path / "ops.sqlite"
    store = SQLiteStore(path)
    legacy = {
        "trades": [{
            "id": "dst-1", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
            "entry_time": "2026-11-01T00:00:00", "exit_time": "2026-11-01T01:00:00",
            "entry_price": 100, "exit_price": 102, "stop": 98, "profit_r": 1,
        }],
        "open": {}, "last_bar": {"XAUUSD|M15": "2026-11-01T01:00:00"}, "seq": 1,
    }
    store.set_value("dst_trades_state", legacy)

    reopened = SQLiteStore(path)
    state = reopened.get_value("dst_trades_state")
    history = reopened.dst_history()

    assert history["total"] == 1
    assert history["items"][0]["id"] == "dst-1"
    assert state["ledger_schema_version"] == 2
    assert "trades" not in state
    assert state["last_bar"] == legacy["last_bar"]


def test_dst_migration_retains_open_trade_missing_from_legacy_list(tmp_path):
    path = tmp_path / "ops.sqlite"
    store = SQLiteStore(path)
    trade = {"id": "dst-8", "symbol": "X", "timeframe": "M15", "direction": "long"}
    store.set_value("dst_trades_state", {"trades": [], "open": {"X|M15": trade}, "seq": 8})
    assert SQLiteStore(path).dst_history()["items"] == [trade]


def test_ideas_round_trip_filter_and_keep_created_at(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    idea = {"idea_id": "s1", "source": "live", "symbol": "GOLD", "canonical_symbol": "XAUUSD", "timeframe": "H1", "direction": "long",
            "state": "armada", "tracking": True, "score": 78, "tier": "A", "detected_at": "2026-10-20T10:00:00", "levels": {"stop": 1.0}}
    replay = {**idea, "idea_id": "r:s1", "source": "replay", "state": "alvo", "tracking": False, "outcome": "alvo", "result_r": 2.1}
    assert store.upsert_ideas([idea, replay]) == 2
    created = store.get_idea("s1")["created_at"]
    store.upsert_ideas([{**idea, "state": "na_zona"}])
    stored = store.get_idea("s1")
    assert stored["state"] == "na_zona" and stored["created_at"] == created and stored["levels"] == {"stop": 1.0}
    assert [i["idea_id"] for i in store.list_ideas(tracking=True)] == ["s1"]
    assert [i["idea_id"] for i in store.list_ideas(source="replay", states=["alvo"])] == ["r:s1"]
    assert store.list_ideas(symbol="xauusd", since="2026-10-21") == []
    assert store.idea_counts() == {"na_zona": 1}
    assert store.delete_ideas("replay") == 1 and store.list_ideas(source="replay") == []
    try:
        store.delete_ideas("live")
    except ValueError:
        pass
    else:
        raise AssertionError("live ideas must never be bulk-deleted")


def test_bars_since_returns_ascending_window(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    bars = [{"time": f"2026-10-20T10:{m:02d}:00", "high": m, "low": m, "close": m} for m in range(0, 30, 5)]
    store.upsert_bars("GOLD", "M5", bars, keep=0)
    assert [b["close"] for b in store.list_bars_since("GOLD", "M5", "2026-10-20T10:15:00")] == [15, 20, 25]


def test_snapshots_append_and_filter(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    for i in range(5):
        store.append_snapshot({"timestamp": f"2026-03-02T10:00:0{i}", "profit": i, "equity": 100 + i, "balance": 100,
                               "account": {"account_key": "A:1:s"}, "positions": [{"symbol": "XAUUSD" if i % 2 else "US30"}]})
    items = store.list_snapshots(limit=10)
    assert [s["profit"] for s in items] == [4, 3, 2, 1, 0]
    assert len(store.list_snapshots(symbol="XAUUSD")) == 2
    assert len(store.list_snapshots(start="2026-03-02T10:00:03")) == 2
    store.trim_snapshots(2)
    assert len(store.list_snapshots()) == 2


def test_trades_upsert_is_idempotent(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    trade = {"trade_id": "A:1:s:position:9", "account": {"account_key": "A:1:s", "broker": "A"}, "canonical_symbol": "XAUUSD",
             "broker_symbol": "GOLD", "direction": "Buy", "entry_time": "2026-03-02T10:00:00", "exit_time": "2026-03-02T11:00:00", "net_profit": 5.0, "outcome": "WIN"}
    store.upsert_trades([trade])
    store.upsert_trades([{**trade, "net_profit": 7.0}])
    items = store.list_trades()
    assert len(items) == 1 and items[0]["net_profit"] == 7.0
    assert store.list_trades(canonical_symbol="xauusd")[0]["trade_id"] == trade["trade_id"]
    assert store.list_trades(account_key="B:2:s") == []


def test_ict_bar_cache_is_bounded_and_round_trips(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    bars = [{"time": f"2026-03-02T10:00:0{i}", "open": i, "close": i + 1} for i in range(4)]
    assert store.upsert_bars("GOLD", "m15", bars, keep=2) == 4
    assert store.list_bars("GOLD", "M15") == bars[-2:]
    replacement = {**bars[-1], "close": 99}
    assert store.upsert_bars("GOLD", "M15", [replacement], keep=2) == 1
    assert store.list_bars("GOLD", "M15")[-1]["close"] == 99
    assert store.health()["counts"]["ict_bars"] == 2


def test_zones_setups_lifecycle(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    zone = {"zone_id": "z1", "symbol": "GOLD", "canonical_symbol": "XAUUSD", "timeframe": "M15", "kind": "OB", "bias": "bullish", "top": 2, "bottom": 1, "ce": 1.5, "status": "active", "score": 70, "time": "t"}
    store.upsert_zones([zone, {**zone, "zone_id": "z2", "score": 30}])
    assert [z["zone_id"] for z in store.list_zones(symbol="XAUUSD")] == ["z1", "z2"]
    assert store.mark_zones_missing("GOLD", "M15", {"z1"}) == 1
    assert [z["zone_id"] for z in store.list_zones(symbol="GOLD")] == ["z1"]
    assert store.list_zones(symbol="GOLD", status="expired")[0]["zone_id"] == "z2"
    store.upsert_setups([{"setup_id": "s1", "symbol": "GOLD", "timeframe": "M15", "direction": "long", "score": 80, "zone_id": "z1"}])
    assert store.list_setups(min_score=60)[0]["setup_id"] == "s1"
    assert store.expire_setups("GOLD", "M15", set()) == 1
    assert store.list_setups() == []


def test_canonical_symbol_change_expires_old_active_setups(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_setups([
        {"setup_id": "old", "symbol": "BRENTCash", "canonical_symbol": "UKOIL", "timeframe": "M15", "direction": "short", "score": 90},
        {"setup_id": "current", "symbol": "BRENTOIL-PERP", "canonical_symbol": "UKOIL", "timeframe": "M15", "direction": "short", "score": 80},
    ])
    assert store.expire_setups_for_canonical_except("UKOIL", "BRENTOIL-PERP", {"current"}) == 1
    assert [item["setup_id"] for item in store.list_setups(symbol="BRENTOIL-PERP")] == ["current"]
    assert store.list_setups(symbol="BRENTCash") == []


def test_alert_cooldown_dedupes(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    alert = {"alert_key": "GOLD|M15|z1|PRICE_APPROACHING", "type": "PRICE_APPROACHING", "symbol": "GOLD", "severity": "warning", "score": 70}
    assert store.append_alert(alert, cooldown_seconds=1800) is True
    assert store.append_alert(alert, cooldown_seconds=1800) is False
    assert store.append_alert({**alert, "type": "PRICE_IN_ZONE", "alert_key": "GOLD|M15|z1|PRICE_IN_ZONE"}, cooldown_seconds=1800) is True
    assert len(store.list_alerts()) == 2
    assert len(store.list_alerts(alert_type="PRICE_IN_ZONE")) == 1


def test_legacy_import_and_export(tmp_path):
    history = tmp_path / "trading_history.json"
    history.write_text(json.dumps([{"timestamp": "2026-01-01T00:00:00", "profit": 1, "account": {}, "positions": []}]), encoding="utf-8")
    trades = tmp_path / "trade_history.json"
    trades.write_text(json.dumps({"schema_version": 1, "trades": [{"trade_id": "X:1:s:position:1", "account": {"account_key": "X:1:s"}, "canonical_symbol": "US30", "net_profit": -3, "outcome": "LOSS", "exit_time": "2026-01-01T01:00:00"}]}), encoding="utf-8")
    store = SQLiteStore(tmp_path / "ops.sqlite")
    imported = store.import_legacy_json(history, trades)
    assert imported == {"snapshots": 1, "trades": 1}
    assert store.import_legacy_json(history, trades) == {"snapshots": 0, "trades": 0}  # one-shot
    out = store.export_trades_contract(tmp_path / "trade_history.v1.json")
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1 and payload["count"] == 1 and payload["status"] == "live"
