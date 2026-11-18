def test_dst_ledger_endpoint_accepts_pagination(monkeypatch, tmp_path):
    from api import main
    from services.storage.sqlite_store import SQLiteStore

    store = SQLiteStore(tmp_path / "ops.sqlite")
    trades = [{"id": f"dst-{n}", "symbol": "XAUUSD", "timeframe": "M15", "direction": "long",
               "entry_time": f"{n:05}", "exit_time": f"{n:05}", "exit_price": 102, "profit_r": 1}
              for n in range(5)]
    store.save_dst_state(trades, {"ledger_schema_version": 2, "open": {}, "seq": 5})
    monkeypatch.setattr(main, "storage", type("S", (), {"sql": store})())
    response = main.dst_ledger(limit=2, offset=2, symbol="XAUUSD", timeframe="M15")
    assert response["history"]["total"] == 5
    assert [row["id"] for row in response["history"]["items"]] == ["dst-2", "dst-1"]
