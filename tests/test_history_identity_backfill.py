from services.storage.sqlite_store import SQLiteStore
from scripts.backfill_trade_identity import backfill


def test_backfill_scopes_identity_and_retains_conflicting_evidence(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.upsert_trades([{"trade_id": "position:1", "position_id": 1, "account": {"account_key": "A"}, "net_profit": 5},
                         {"trade_id": "position:2", "position_id": 2, "net_profit": -3}])
    preview = backfill(store, apply=False)
    assert preview["candidates"] == 1
    assert store.list_trades()[0]["trade_id"] in {"position:1", "position:2"}
    report = backfill(store, apply=True)
    assert report["migrated"] == 1
    assert {r["trade_id"] for r in store.list_trades()} == {"A:position:1", "position:2"}
    assert backfill(store, apply=True)["migrated"] == 0
    assert report["unresolved"] == ["position:2"]
