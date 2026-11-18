from copy import deepcopy

from scripts.reconcile_journal_history import reconcile_payload


def test_repair_uses_same_account_history_and_preserves_previous_evidence():
    row = {"trade_id": "A:position:1", "status": "closed", "entry": {"time": "2026-11-04T03:00:00"},
           "exit": {"time": "2026-11-04T03:00:00", "deals": [{"entry": 0}]},
           "result": {"net_profit": 0}, "analysis": {"close_data_warning": "no_closing_deal"},
           "events": [{"type": "closed", "at": "2026-11-04T03:00:00", "net_profit": 0}]}
    history = {"trade_id": "A:position:1", "historical": True, "deal_count": 2,
               "source": {"origin": "mt5_history"}, "entry_time_utc": "2026-11-04T01:00:00+00:00",
               "exit_time": "2026-11-04T04:00:00", "exit_time_utc": "2026-11-04T02:00:00+00:00",
               "exit_price": 90, "net_profit": -10, "outcome": "LOSS", "duration_seconds": 3600}
    original = deepcopy(row)
    fixed, report = reconcile_payload({"trades": [row]}, [history])
    trade = fixed["trades"][0]
    assert trade["exit"]["time"] == "2026-11-04T04:00:00"
    assert trade["result"]["net_profit"] == -10
    assert trade["duration_seconds"] == 3600
    assert trade["analysis"]["close_data_warning"] is None
    assert trade["reconciliation"]["previous_exit"] == original["exit"]
    assert trade["events"][0]["net_profit"] == -10
    assert row == original
    assert report["repaired"] == 1
    assert reconcile_payload(fixed, [history])[1]["repaired"] == 0
    assert reconcile_payload({"trades": [row]}, [{**history, "trade_id": "B:position:1"}])[1]["repaired"] == 0


def test_open_records_and_unverified_history_are_not_repaired():
    row = {"trade_id": "A:position:1", "status": "closed", "analysis": {"close_data_warning": "no_closing_deal"}}
    fixed, report = reconcile_payload({"trades": [row]}, [{"trade_id": row["trade_id"], "net_profit": 5}])
    assert fixed["trades"] == [row]
    assert report["unresolved"] == [row["trade_id"]]
