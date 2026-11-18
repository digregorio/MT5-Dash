from datetime import datetime

from services.strategy_performance import performance_report, sample_stats


def test_small_samples_and_outlier_sensitivity_do_not_claim_edge():
    stats = sample_stats([-1] * 9 + [20])
    assert stats["exp_r"] == 1.1
    assert stats["median_r"] == -1
    assert stats["trimmed_exp_r"] == -1
    assert stats["edge"] is False
    assert stats["sample_sufficient"] is False


def test_paired_comparison_uses_only_same_resolved_ideas():
    rows = [
        {"idea_id": "a", "symbol": "X", "timeframe": "M15", "direction": "long", "outcome": "alvo", "result_r": 2, "limit_outcome": "stop", "limit_r": -1},
        {"idea_id": "b", "symbol": "X", "outcome": "stop", "result_r": -1},
        {"idea_id": "c", "symbol": "X", "limit_outcome": "alvo", "limit_r": 20},
    ]
    report = performance_report(rows, [])
    paired = report["paired"]
    assert paired["n"] == 1
    assert paired["m5"]["exp_r"] == 2
    assert paired["limit"]["exp_r"] == -1
    assert paired["delta_m5_minus_limit"]["exp_r"] == 3
    assert report["strategies"]["ICT_M5"]["summary"]["n"] == 2


def test_dst_excludes_open_and_quarantined_trades_and_keeps_zero_returns():
    rows = [{"symbol": "X", "exit_price": 10, "profit_r": 0},
            {"symbol": "X", "exit_price": None, "profit_r": 10},
            {"symbol": "X", "exit_price": 20, "profit_r": 50, "excluded": True}]
    report = performance_report([], rows)
    assert report["strategies"]["DST"]["summary"]["n"] == 1
    assert report["strategies"]["DST"]["summary"]["total_r"] == 0
    assert report["strategies"]["DST"]["open_count"] == 1


def test_edge_requires_sample_confidence_and_profit_factor():
    assert sample_stats([1, -0.1] * 20)["edge"] is True
    assert sample_stats([1, -1] * 20)["edge"] is False


def test_endpoint_reads_both_archives(monkeypatch, tmp_path):
    from api import main
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.save_dst_state([{"id": "dst-1", "symbol": "X", "exit_price": 10, "profit_r": 2,
                           "entry_time": datetime.now().isoformat()}], {"ledger_schema_version": 2})
    store.upsert_ideas([{"idea_id": "open-idea", "source": "live", "symbol": "X", "timeframe": "M15",
                         "state": "armada", "tracking": True, "detected_at": datetime.now().isoformat()}])
    monkeypatch.setattr(main, "storage", type("Storage", (), {"sql": store})())
    report = main.strategy_performance(days=90)
    assert report["strategies"]["DST"]["summary"]["n"] == 1
    assert report["funnel"]["detected"] == 1
    assert report["strategies"]["ICT_M5"]["open_count"] == 1


def test_population_aging_and_curve_use_each_entrys_own_clock():
    rows = [{"idea_id": "a", "symbol": "X", "tracking": True, "state": "expirada",
             "detected_at": "2026-11-16T08:00:00", "limit_trade": {"status": "open", "entry": 10}},
            {"idea_id": "b", "symbol": "X", "state": "stop", "outcome": "stop", "result_r": -1,
             "limit_outcome": "alvo", "limit_r": 2, "resolved_at": "2026-11-16T08:00:00",
             "limit_trade": {"status": "alvo", "at": "2026-11-16T09:00:00", "mfe_r": 2}}]
    report = performance_report(rows, [], now=datetime(2026, 11, 16, 10))
    assert report["strategies"]["ICT_M5"]["open_count"] == 0
    assert report["strategies"]["ICT_LIMIT"]["open_count"] == 1
    assert report["strategies"]["ICT_LIMIT"]["curve"][0]["at"] == "2026-11-16T09:00:00"
    assert report["strategies"]["ICT_LIMIT"]["cells"][0]["mfe_r"] == 2


def test_reconciliation_endpoint_exposes_persisted_report(monkeypatch, tmp_path):
    from api import main
    from services.storage.sqlite_store import SQLiteStore
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.set_value("forensic_reconciliation", {"status": "divergent", "missing_history": ["A:position:1"]})
    monkeypatch.setattr(main, "storage", type("Storage", (), {"sql": store})())
    assert main.forensic_reconciliation()["missing_history"] == ["A:position:1"]
