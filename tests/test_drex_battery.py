"""Drex battery (Phase D): config knobs, atomic question set, policy factors, unlimited budget."""
from __future__ import annotations

import config
import pytest

from services.storage.sqlite_store import SQLiteStore


def test_drex_battery_config_defaults():
    assert config.DREX_BATTERY_ENABLED is True
    assert config.DREX_BUDGET_UNLIMITED is True
    assert config.DREX_POLICY_NEWS_RISK_MAX == 0.7
    assert config.DREX_POLICY_MIN_SWEEP_QUALITY == 2
    assert config.DREX_POLICY_MIN_DISPLACEMENT == 0.4
    assert config.DREX_POLICY_MIN_ZONE_QUALITY == 1
    assert config.DREX_POLICY_MIN_SESSION_QUALITY == 1


# ---------------------------------------------------------- battery questions
def test_battery_questions_shape():
    from services.ai.drex_adapter import battery_questions
    qs = battery_questions()
    assert qs["regime"]["type"] == "choice"
    assert set(qs["regime"]["criteria"]) == {"tendencia", "reversao", "caotico"}
    assert qs["sweep_quality"]["type"] == "score"
    assert qs["news_risk"]["type"] == "score"
    assert qs["session_quality"]["type"] == "score"
    assert qs["zone_quality"]["type"] == "score"
    assert qs["displacement_strength"]["type"] == "score"


def _battery_answers():
    return {
        "verdict": {"type": "choice", "choice": "operar",
                    "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
        "conviction": {"type": "score", "score": 2.0},
        "regime": {"type": "choice", "choice": "tendencia"},
        "sweep_quality": {"type": "score", "score": 3.0},
        "displacement_strength": {"type": "score", "score": 0.8},
        "zone_quality": {"type": "score", "score": 3.0},
        "news_risk": {"type": "score", "score": 0.1},
        "session_quality": {"type": "score", "score": 3.0},
    }


def test_review_idea_with_battery_returns_factors(tmp_path, monkeypatch):
    import services.storage.sqlite_store as store_mod
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: {"answers": _battery_answers()})
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD", "timeframe": "M15"}, idea_id="idea-bat")
    assert result["status"] == "valid"
    f = result["factors"]
    assert f["regime"] == "tendencia" and f["sweep_quality"] == 3.0
    assert f["news_risk"] == 0.1 and f["displacement_strength"] == 0.8
    # the questions sent to Drex carry the battery
    row = store.list_drex_decisions(call_kind="review")[0]
    assert "regime" in row["questions"] and "news_risk" in row["questions"]


def test_battery_disabled_restores_legacy_questions(monkeypatch, tmp_path):
    import services.storage.sqlite_store as store_mod
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    monkeypatch.setattr(config, "DREX_BATTERY_ENABLED", False)
    import services.ai.drex_adapter as adapter
    seen_questions = {}

    def fake(state, questions, api_key):
        seen_questions.update(questions)
        return {"answers": {"verdict": {"type": "choice", "choice": "operar"},
                            "conviction": {"type": "score", "score": 2.0}}}

    monkeypatch.setattr(adapter, "_systemone", fake)
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-leg")
    assert result["status"] == "valid"
    assert "regime" not in seen_questions and "news_risk" not in seen_questions
    assert "factors" not in result


def test_battery_missing_answer_is_tolerated(monkeypatch, tmp_path):
    import services.storage.sqlite_store as store_mod
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    import services.ai.drex_adapter as adapter
    partial = {k: v for k, v in _battery_answers().items() if k != "regime"}
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: {"answers": partial})
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-part")
    assert result["status"] == "valid"
    assert "regime" not in result["factors"]
    assert result["factors"]["sweep_quality"] == 3.0
