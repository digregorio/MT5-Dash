from services.forensic_reconciliation import reconcile


def test_reconciliation_identifies_missing_closure_alert_and_trade_history():
    report = reconcile(
        ideas=[{"idea_id": "i", "state": "alvo"}],
        dst=[{"id": "dst-1", "exit_price": 1}, {"id": "dst-2", "exit_price": None}],
        journal=[{"trade_id": "A:position:1", "status": "closed"}],
        trades=[], alerts=[], jsonl_alerts=[],
    )
    assert report["missing_dst_alerts"] == ["dst-1"]
    assert report["missing_history"] == ["A:position:1"]
    assert report["missing_idea_alerts"] == ["i"]
    assert report["status"] == "divergent"


def test_reconciliation_joins_event_identity_instead_of_raw_counts():
    alert = {"alert_key": "X|M15|dst-close:dst-1|DST_TRADE_CLOSED|", "type": "DST_TRADE_CLOSED", "zone_id": "dst-close:dst-1"}
    report = reconcile(ideas=[], dst=[{"id": "dst-1", "exit_price": 1}], journal=[], trades=[],
                       alerts=[alert], jsonl_alerts=[alert, alert])
    assert report["status"] == "ok"
    assert report["jsonl_duplicate_keys"] == 1


def test_missing_dst_events_are_reconstructed_once_without_claiming_notification(tmp_path):
    from services.forensic_reconciliation import recover_dst_alerts
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    trade = {"id": "dst-1", "symbol": "X", "timeframe": "M15", "exit_price": 10,
             "exit_time": "2026-11-01T10:00:00", "profit_r": -1}
    assert recover_dst_alerts(store, [trade], tmp_path / "alerts.jsonl") == 1
    assert recover_dst_alerts(store, [trade], tmp_path / "alerts.jsonl") == 0
    alert = store.list_alerts()[0]
    assert alert["reconstructed"] is True
    assert alert["pushed"] is False
    assert alert["event_at"] == trade["exit_time"]
    assert len((tmp_path / "alerts.jsonl").read_text().splitlines()) == 1


def test_sqlite_only_operational_alarm_is_not_an_ict_mirror_divergence():
    report = reconcile(ideas=[], dst=[], journal=[], trades=[], jsonl_alerts=[],
                       alerts=[{"type": "DATA_DIVERGENCE", "alert_key": "forensic-reconciliation:day"}])
    assert report["status"] == "ok"
