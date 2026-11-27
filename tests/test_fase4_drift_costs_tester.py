"""Fase 4: kill por drift, E[R] líquido e tester automático."""
from services.ict import drift, tester
from services.ict.ideas import outcome_stats
from services.ict.protections import ProtectionManager
from services.storage.sqlite_store import SQLiteStore


def _idea(sym, tf, result_r, n, start_day=1):
    month = 11 if start_day < 28 else 12
    day = (start_day % 28) + 1
    return {"idea_id": f"{sym}{tf}{n:03d}", "canonical_symbol": sym, "timeframe": tf,
            "result_r": result_r, "resolved_at": f"2025-{month:02d}-{day:02d}T10:00:00",
            "detected_at": f"2025-{month:02d}-{day:02d}T09:00:00",
            "outcome": "alvo" if result_r > 0 else "stop"}


def test_should_kill_needs_evidence():
    assert drift.should_kill([-2.0] * 5, total_n=5, min_n=30) is False  # sem amostra
    assert drift.should_kill([-1.0] * 20, total_n=40, min_n=30) is True  # recente perde
    assert drift.should_kill([+1.0] * 20, total_n=40, min_n=30) is False


def test_drift_report_groups_and_kills():
    # wins mais antigas (dias 1-20 com wrap), losses mais recentes (dias 21-28):
    # a ordenação por resolved_at fica estável dentro do dia (ordem de inserção).
    ideas = [_idea("XAUUSD", "H1", 2.0, i, start_day=i) for i in range(20)]
    ideas += [_idea("XAUUSD", "H1", -1.0, 100 + i, start_day=20 + i) for i in range(20)]
    rep = drift.drift_report(ideas, recent_n=20, min_n=30)
    [group] = rep["groups"]
    assert group["exp_r_recent"] == -1.0 and group["exp_r_baseline"] == 2.0
    assert [k["symbol"] for k in rep["kill_candidates"]] == ["XAUUSD"]


def test_outcome_stats_reports_net_r():
    ideas = [{"outcome": "alvo", "result_r": 2.0, "trade": {"rr": 2.0}},
             {"outcome": "stop", "result_r": -1.0, "trade": {"rr": 2.0}}]
    stats = outcome_stats(ideas, "m5")
    assert stats["exp_r"] == 0.5  # bruto intacto
    assert stats["exp_r_net"] == 0.45  # menos ICT_COST_R default (0.05)
    assert stats["cost_r"] == 0.05


def test_drift_protection_is_opt_in(tmp_path, monkeypatch):
    # Proteções leem `config` pelo binding do módulo; `test_protections_config`
    # faz reload(config), então patchar `prot_mod.config` (e não o import local)
    # é o caminho robusto à ordem dos testes.
    from services.ict import protections as prot_mod
    cfg = prot_mod.config
    # `test_protections_config` faz reload(config) com ICT_PROT_ENABLED=0 e o
    # deixa False para o resto da sessão — este teste tem estado próprio.
    monkeypatch.setattr(cfg, "ICT_PROT_ENABLED", True)
    monkeypatch.setattr(cfg, "ICT_PROT_DRIFT_ENABLED", False)
    monkeypatch.setattr(cfg, "ICT_PROT_COOLDOWN_BARS", 0)
    monkeypatch.setattr(cfg, "ICT_PROT_STOPLOSS_MAX_STOPS", 0)
    monkeypatch.setattr(cfg, "ICT_PROT_LOWPROFIT_MIN_IDEAS", 0)
    monkeypatch.setattr(cfg, "ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES", 0)
    store = SQLiteStore(tmp_path / "ops.sqlite")
    ideas = [_idea("XAUUSD", "H1", 2.0, i, start_day=i) for i in range(20)]
    ideas += [_idea("XAUUSD", "H1", -1.0, 100 + i, start_day=20 + i) for i in range(20)]
    for idea in ideas:
        store.upsert_ideas([{**idea, "source": "live", "symbol": "GOLD",
                             "state": "alvo" if idea["result_r"] > 0 else "stop",
                             "outcome": "alvo" if idea["result_r"] > 0 else "stop",
                             "tracking": False}])
    mgr = ProtectionManager(store)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "H1") is False  # desligado: diagnóstico apenas

    monkeypatch.setattr(cfg, "ICT_PROT_DRIFT_ENABLED", True)
    mgr.refresh()
    assert mgr.is_muted("XAUUSD", "H1") is True
    rules = [m["rules"] for m in mgr.status()["muted"] if m["symbol"] == "XAUUSD"][0]
    assert "drift" in rules


def test_tester_due_and_cycle(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    assert tester.due_symbols(store, ["A", "B"], interval_hours=24) == ["A", "B"]
    seen = []

    def fake_replay(symbol):
        seen.append(symbol)
        return {"ideas": [{"idea_id": f"r:{symbol}-1", "setup_id": f"{symbol}-1", "source": "replay", "symbol": symbol,
                           "canonical_symbol": symbol, "timeframe": "H1", "direction": "long", "state": "armada",
                           "tracking": 1, "score": 70, "detected_at": "2026-01-01T00:00:00"}]}

    rep = tester.run_cycle(store, symbols=["A", "B"], replay=fake_replay,
                           interval_hours=24)
    assert rep["replayed"] == "A" and rep["error"] is None
    assert tester.due_symbols(store, ["A", "B"], interval_hours=24) == ["B"]
    assert store.get_value("ict_tester_report")["replayed"] == "A"
