"""Phase 4: hyperopt for ICT engine thresholds (services.ict.hyperopt)."""
from __future__ import annotations

import json

import pytest

import config
from hyperopt_fixture import REPLAY_WINDOW, replay_fixture
from services.ict.hyperopt import DEFAULT_SPACE, evaluate_candidate, grid, objective, space, sweep


def test_space_defaults_and_override(monkeypatch):
    assert "displacement_atr" in space()
    monkeypatch.setenv("ICT_HYPEROPT_SPACE", json.dumps({"min_rr": [1.5, 2.0]}))
    assert space() == {"min_rr": [1.5, 2.0]}


def test_grid_capped_and_deterministic():
    g = grid(DEFAULT_SPACE, max_combos=24)
    assert len(g) == 24
    assert g[0] == {"displacement_atr": 1.25, "sweep_max_bars": 2, "stop_buffer_atr": 0.4, "min_rr": 1.5}
    assert grid(DEFAULT_SPACE, max_combos=24) == g
    # the parameter — not the env var — caps the grid (review finding #2)
    assert len(grid({"min_rr": [1.5, 2.0, 2.5, 3.0]}, max_combos=2)) == 2
    assert len(grid({"min_rr": [1.5, 2.0]}, max_combos=99)) == 2


def test_objective_reports_both_paths():
    ideas = [
        {"outcome": "alvo", "result_r": 2.0, "limit_outcome": "alvo", "limit_r": 2.5, "limit_trade": {"rr": 3.0}},
        {"outcome": "alvo", "result_r": 2.0},
        {"outcome": "stop", "result_r": -1.0, "limit_outcome": "stop", "limit_r": -1.0, "limit_trade": {"rr": 3.0}},
        {"outcome": "tempo", "result_r": 0.1},   # counts in R, not in win rate
    ]
    obj = objective(ideas)
    assert obj["m5"]["n"] == 4
    assert obj["m5"]["exp_r"] == round((2.0 + 2.0 - 1.0 + 0.1) / 4, 3)
    assert obj["m5"]["wins"] == 2 and obj["m5"]["losses"] == 1
    assert obj["limit"]["n"] == 2 and obj["limit"]["wins"] == 1


def test_objective_empty():
    obj = objective([])
    assert obj["m5"]["n"] == 0 and obj["limit"]["n"] == 0
    assert obj["m5"]["exp_r"] is None and obj["limit"]["exp_r"] is None


# ------------------------------------------------------------- replay-backed
def test_evaluate_candidate_over_synthetic_replay():
    """Real causal replay (backfill.replay_symbol) over the synthetic fixture."""
    fx = replay_fixture()
    result = evaluate_candidate({"displacement_atr": 1.5}, bars_by_symbol=fx,
                                timeframes=["M15", "H4"], htf="H4",
                                window=REPLAY_WINDOW, min_score=55)
    assert result["params"] == {"displacement_atr": 1.5}
    assert result["objective"]["limit"]["n"] >= 1
    assert result["objective"]["limit"]["exp_r"] is not None


def test_sweep_picks_best_and_ranks_deterministically():
    fx = replay_fixture()

    def fake_lookahead(params):
        return {"ok": True, "mismatches": []}

    r1 = sweep({"displacement_atr": [1.25, 1.5]}, fx, {}, lookahead_fn=fake_lookahead, max_combos=4)
    r2 = sweep({"displacement_atr": [1.25, 1.5]}, fx, {}, lookahead_fn=fake_lookahead, max_combos=4)
    assert r1["best"] == r2["best"]
    assert r1["best"] is not None
    assert [c["params"] for c in r1["table"]] == [c["params"] for c in r2["table"]]
    assert r1["table"][0]["params"] == r1["best"]["params"]
    assert json.loads(r1["engine_config_json"]) == r1["best"]["params"]


def test_sweep_rejects_leaky_winner():
    fx = replay_fixture()
    calls = {"n": 0}

    def leaky_lookahead(params):
        calls["n"] += 1
        # reject the FIRST candidate (would-be best) — sweep must fall through
        return {"ok": calls["n"] != 1, "mismatches": [{"keys": ["x"]}] if calls["n"] == 1 else []}

    report = sweep({"displacement_atr": [1.25, 1.5]}, fx, {}, lookahead_fn=leaky_lookahead, max_combos=4)
    assert len(report["rejected_by_lookahead"]) == 1
    assert report["best"] is not None
    assert report["best"]["params"] != report["rejected_by_lookahead"][0]["params"]


def test_sweep_gates_before_the_expensive_replay(monkeypatch):
    """A lookahead-rejected candidate must skip the replay entirely (cheap gate first)."""
    import services.ict.hyperopt as h
    fx = replay_fixture()
    calls = {"evaluate": 0, "gate": 0}
    real_evaluate = h.evaluate_candidate

    def counting_evaluate(params, **kwargs):
        calls["evaluate"] += 1
        return real_evaluate(params, **kwargs)

    def gate_rejects_all(params):
        calls["gate"] += 1
        return {"ok": False, "mismatches": [{"keys": ["x"]}]}

    monkeypatch.setattr(h, "evaluate_candidate", counting_evaluate)
    report = h.sweep({"displacement_atr": [1.25, 1.5]}, fx, {}, lookahead_fn=gate_rejects_all, max_combos=4)
    assert calls["gate"] == 2
    assert calls["evaluate"] == 0        # gate rejects BEFORE any replay runs
    assert report["best"] is None
    assert len(report["rejected_by_lookahead"]) == 2


def test_sweep_empty_data():
    report = sweep({"displacement_atr": [1.5]}, {}, {}, max_combos=4)
    assert report["best"] is None and report["reason"] == "no_ideas"
