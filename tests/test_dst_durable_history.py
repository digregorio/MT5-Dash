from services.dema_supertrend_tracker import DemaSupertrendTracker
from services.storage.sqlite_store import SQLiteStore
from tests.test_dema_supertrend_tracker import _sig


def test_legacy_history_above_500_survives_checkpoint_and_restart(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    trades = [{"id": f"dst-{n}", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
               "entry_time": f"{n:05}", "exit_time": f"{n:05}", "entry_price": 100,
               "exit_price": 102, "stop": 98, "profit_r": 1} for n in range(601)]
    store.set_value("dst_trades_state", {"trades": trades, "open": {}, "seq": 601})
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("new", trend=1, armed=False, close=100, low=99, high=101, stop=98))
    restarted = DemaSupertrendTracker(store)
    assert restarted.snapshot()["stats"]["closed_trades"] == 601
    assert "trades" not in store.get_value("dst_trades_state")
    first = store.dst_history(limit=100, offset=0, symbol="XAUUSD")
    last = store.dst_history(limit=100, offset=600, symbol="XAUUSD")
    assert first["total"] == 601
    assert len(first["items"]) == 100
    assert len(last["items"]) == 1
    assert first["items"][0]["id"] != last["items"][0]["id"]


def test_closed_trade_and_annotations_are_durable_without_reopening(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100, low=99, high=101, stop=98))
    tracker.annotate("dst-1", gate={"verdict": "GO"})
    tracker.process_signal("XAUUSD", "M15", _sig("t2", trend=-1, armed=False, close=104, low=103, high=105, stop=98))
    restarted = DemaSupertrendTracker(store)
    assert restarted.open == {}
    row = store.dst_history()["items"][0]
    assert row["profit_r"] == 2
    assert row["gate"]["verdict"] == "GO"
    assert store.dst_history(symbol="EURUSD")["total"] == 0
    assert restarted.process_signal("XAUUSD", "M15", _sig("t2", trend=-1, armed=False, close=104, low=103, high=105, stop=98)) == []


def test_orphan_repair_reads_the_durable_archive(tmp_path):
    from scripts.repair_dst_ledger import repair

    store = SQLiteStore(tmp_path / "ops.sqlite")
    trade = {"id": "dst-1", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
             "entry_time": "2026-11-01T00:00:00", "entry_price": 100, "stop": 98,
             "exit_price": None, "profit_r": 0}
    store.save_dst_state([trade], {"ledger_schema_version": 2, "open": {}, "seq": 1})
    report = repair(store, apply=True)
    assert report["quarantined"] == 1
    assert store.dst_history()["items"][0]["excluded"] is True


def test_annotations_can_return_to_a_previous_value_without_losing_latest_state(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    tracker = DemaSupertrendTracker(store)
    tracker.process_signal("XAUUSD", "M15", _sig("t1", trend=1, armed=True, close=100, low=99, high=101, stop=98))
    tracker.annotate("dst-1", gate="GO")
    tracker.annotate("dst-1", gate="NO_GO")
    tracker.annotate("dst-1", gate="GO")
    assert store.dst_history()["items"][0]["gate"] == "GO"
