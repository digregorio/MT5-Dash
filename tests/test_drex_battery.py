"""Drex battery (Phase D): config knobs, atomic question set, policy factors, DEMA risk gate, unlimited budget."""
from __future__ import annotations

import time

import config
import pytest
from services.ai import settings
from services.ai.vyce_client import reset_state as _vyce_reset

from services.ict.ai_reviewer import AiReviewer
from services.storage.sqlite_store import SQLiteStore

from tests.test_ict_ai_reviewer import FakeClient, FakeStore, VALID_REPLY, make_idea  # noqa: E402


@pytest.fixture()
def with_key(monkeypatch):
    monkeypatch.setattr(settings, "api_key", lambda: "sk-test")
    monkeypatch.setattr(settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(settings, "model", lambda: "deepseek-v4.1")
    monkeypatch.setattr(settings, "base_url", lambda: "https://vyceai.test/v1")
    _vyce_reset()
    yield
    _vyce_reset()


def test_drex_battery_config_defaults():
    assert config.DREX_BATTERY_ENABLED is True
    assert config.DREX_BUDGET_UNLIMITED is True
    assert config.DREX_POLICY_NEWS_RISK_MAX == 0.7
    assert config.DREX_POLICY_MIN_SWEEP_QUALITY == 2
    assert config.DREX_POLICY_MIN_DISPLACEMENT == 0.4
    assert config.DREX_POLICY_MIN_ZONE_QUALITY == 1
    assert config.DREX_POLICY_MIN_SESSION_QUALITY == 1


def test_dst_drex_risk_gate_config_defaults():
    assert config.DST_DREX_RISK_GATE is True


# ---------------------------------------------------------- DST battery questions
def test_dst_battery_questions_shape():
    from services.ai.drex_adapter import dst_battery_questions
    qs = dst_battery_questions()
    assert set(qs.keys()) == {"news_risk", "regime", "volatility_state"}
    assert qs["news_risk"]["type"] == "score"
    assert qs["regime"]["type"] == "choice"
    assert set(qs["regime"]["criteria"]) == {"tendencia", "reversao", "caotico"}
    assert qs["volatility_state"]["type"] == "score"


def test_dst_battery_reuses_shared_questions():
    """news_risk and regime are the SAME objects as the main battery (no duplication)."""
    from services.ai.drex_adapter import battery_questions, dst_battery_questions
    main = battery_questions()
    dst = dst_battery_questions()
    assert dst["news_risk"]["instructions"] == main["news_risk"]["instructions"]
    assert dst["regime"]["criteria"] == main["regime"]["criteria"]


def test_dst_battery_excludes_ict_concepts():
    """ICT-specific concepts (sweep, zone, displacement) must NOT be in the DST battery."""
    from services.ai.drex_adapter import dst_battery_questions
    qs = dst_battery_questions()
    for ict_concept in ("sweep_quality", "zone_quality", "displacement_strength", "session_quality"):
        assert ict_concept not in qs, f"{ict_concept} should not be in DST battery"


def test_dst_extract_factors():
    from services.ai.drex_adapter import dst_extract_factors
    answers = {
        "news_risk": {"type": "score", "score": 0.3},
        "regime": {"type": "choice", "choice": "tendencia"},
        "volatility_state": {"type": "score", "score": 2.0},
    }
    factors = dst_extract_factors(answers)
    assert factors == {"news_risk": 0.3, "regime": "tendencia", "volatility_state": 2.0}


def test_dst_extract_factors_tolerates_missing():
    from services.ai.drex_adapter import dst_extract_factors
    factors = dst_extract_factors({"news_risk": {"type": "score", "score": 0.1}})
    assert factors == {"news_risk": 0.1}  # regime/volatility missing -> skipped


# ---------------------------------------------------------- battery questions (main, ICT)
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


def test_review_idea_with_battery_returns_factors(tmp_path, monkeypatch, with_key):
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
    row = store.list_drex_decisions(call_kind="review")[0]
    assert "regime" in row["questions"] and "news_risk" in row["questions"]


def test_battery_disabled_restores_legacy_questions(monkeypatch, tmp_path, with_key):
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


def test_battery_missing_answer_is_tolerated(monkeypatch, tmp_path, with_key):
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


# --------------------------------------- unlimited drex budget (Phase D)
def test_unlimited_drex_budget_bypasses_hourly_cap(monkeypatch, with_key):
    monkeypatch.setattr(config, "DREX_BUDGET_UNLIMITED", True)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["drex-max-finance"])
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter, "_systemone",
                        lambda state, questions, api_key, timeout=None: {"answers": {
                            "verdict": {"type": "choice", "choice": "operar",
                                        "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
                            "conviction": {"type": "score", "score": 2.0}}})
    store = FakeStore()
    reviewer = AiReviewer(store=store, client=FakeClient([]))
    reviewer.hour_marks.append(time.time())  # shared hourly cap already spent
    first = reviewer.review_idea(make_idea(), model="drex-max-finance")
    # the Drex call itself is NOT rate limited (adapter _systemone mocked above)
    assert first["status"] == "valid"


def test_unlimited_drex_budget_does_not_free_llm_budget(monkeypatch, with_key):
    monkeypatch.setattr(config, "DREX_BUDGET_UNLIMITED", True)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    store = FakeStore()
    reviewer = AiReviewer(store=store, client=FakeClient([VALID_REPLY]))
    reviewer.hour_marks.append(time.time())
    first = reviewer.review_idea(make_idea())
    assert first["status"] == "rate_limited"  # LLM arms still respect the shared cap


def test_unlimited_drex_reviews_leave_llm_budget_intact(monkeypatch, with_key):
    """A Drex review under DREX_BUDGET_UNLIMITED must NOT consume the shared
    hourly cap: hour_marks stays untouched and the next LLM review still passes."""
    monkeypatch.setattr(config, "DREX_BUDGET_UNLIMITED", True)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["drex-max-finance"])
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter, "_systemone",
                        lambda state, questions, api_key: {"answers": {
                            "verdict": {"type": "choice", "choice": "operar",
                                        "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
                            "conviction": {"type": "score", "score": 2.0}}})
    store = FakeStore()
    reviewer = AiReviewer(store=store, client=FakeClient([VALID_REPLY]))
    first = reviewer.review_idea(make_idea(), model="drex-max-finance")
    assert first["status"] == "valid"
    assert reviewer.hour_marks == [], "unlimited Drex review must not spend LLM budget"
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["deepseek-4.1-flash-1017"])
    second = reviewer.review_idea(make_idea())
    assert second["status"] == "valid", "LLM arm must still have its full budget"


def test_limited_drex_budget_counts_marks(monkeypatch, with_key):
    monkeypatch.setattr(config, "DREX_BUDGET_UNLIMITED", False)
    monkeypatch.setattr(config, "ICT_AI_MAX_PER_HOUR", 1)
    monkeypatch.setattr(config, "ICT_AI_MODELS", ["drex-max-finance"])
    store = FakeStore()
    reviewer = AiReviewer(store=store, client=FakeClient([]))
    reviewer.hour_marks.append(time.time())
    first = reviewer.review_idea(make_idea(), model="drex-max-finance")
    assert first["status"] == "rate_limited"  # legacy behavior when opted out


# ------------------------------------------- Task 8: single conviction scale
def test_every_score_question_uses_string_criteria_matching_its_legend():
    """Score questions must send the legend's label strings — the provider
    rejected the old numeric criteria (HTTP 422)."""
    from services.ai.drex_adapter import battery_questions, dst_battery_questions
    for qs in (battery_questions(), dst_battery_questions()):
        for name, q in qs.items():
            if q["type"] == "score":
                assert q["criteria"] == list(q["legend"].values()), name
                assert all(isinstance(c, str) for c in q["criteria"]), name


def test_conviction_label_and_policy_use_the_same_index():
    """Label and policy decision both derive from ONE conviction index (0-2)."""
    from services.ai import drex_policy
    from services.ai.drex_adapter import _conviction_label, conviction_index
    answer = {"type": "score", "score": 0.535}  # resposta real (forensic8)
    assert conviction_index(answer) == 1
    assert _conviction_label(answer) == "media"
    assert drex_policy.evaluate_factors_only({}, conviction_index(answer)).action == "SETUP_A"


def test_conviction_index_clamps_and_defaults():
    from services.ai.drex_adapter import conviction_index
    assert conviction_index({"type": "score", "score": 2.7}) == 2
    assert conviction_index({"type": "score", "score": -1.2}) == 0
    assert conviction_index({"type": "score", "score": "x"}) == 0
    assert conviction_index({"type": "score"}) == 0
    assert conviction_index({}) == 0
    assert conviction_index(None) == 0
    assert conviction_index({"type": "choice", "choice": "tendencia"}) == 0


def test_scan_symbol_returns_error_when_stamping_fails(tmp_path, monkeypatch):
    """A stamp_state failure must become a clean status: error row, no raw crash."""
    import services.storage.sqlite_store as store_mod
    from services.storage.sqlite_store import SQLiteStore
    import services.ai.drex_adapter as adapter
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "stamp_state", lambda s: (_ for _ in ()).throw(ValueError("x")))
    result = adapter.scan_symbol("XAUUSD", {})
    assert result["status"] == "error"
    rows = store.list_drex_decisions(call_kind="scan")
    assert len(rows) == 1 and rows[0]["error"] and rows[0]["answers"] is None


# ------------------------------------------------- DST risk gate (Task 10)
def _armed_sig():
    return {"ready": True, "time": "2026-11-06T10:00:00", "close": 1.25, "trend": 1,
            "above_dema": True, "dema": 1.24, "supertrend_line": 1.23, "entry_armed": True,
            "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 1.23, "exit": "close below Supertrend"}}


RISK = {"atr_ratio": 1.1, "dema_distance_atr": 0.8, "flips_last_50": 3}


def test_gate_sends_risk_state_and_logs_the_decision(tmp_path, monkeypatch):
    """_systemone -> news_risk 0.9: the gate must veto and persist the decision."""
    import services.storage.sqlite_store as store_mod
    from services.storage.sqlite_store import SQLiteStore
    import services.ai.drex_adapter as adapter
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    seen_state = {}

    def fake(state, questions, api_key, timeout=None):
        seen_state.update(state)
        return {"answers": {"news_risk": {"type": "score", "score": 0.9},
                            "regime": {"type": "choice", "choice": "tendencia"},
                            "volatility_state": {"type": "score", "score": 1.0}}}

    monkeypatch.setattr(adapter, "_systemone", fake)
    out = adapter.dst_risk_gate("XAUUSD", "M15", _armed_sig(), risk=RISK, minutes_to_event=12)
    assert out["action"] == "NO_GO"
    assert seen_state["minutes_to_high_impact_event"] == 12
    assert "atr_ratio" in seen_state and seen_state["atr_ratio"] == 1.1
    assert seen_state["side"] == "long" and seen_state["close"] == 1.25
    rows = store.list_drex_decisions(call_kind="dst_gate")
    assert rows and rows[0]["symbol"] == "XAUUSD"
    assert rows[0]["error"] is None
    # conviction comes from the battery answer, never a hardcoded constant:
    # this battery has no conviction question -> empty answer -> "baixa".
    assert rows[0]["conviction"] == "baixa"


def test_gate_error_is_go_and_logged(tmp_path, monkeypatch):
    """_systemone levanta: the gate must fail-open and log the error."""
    import services.storage.sqlite_store as store_mod
    from services.storage.sqlite_store import SQLiteStore
    import services.ai.drex_adapter as adapter
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    out = adapter.dst_risk_gate("XAUUSD", "M15", _armed_sig(), risk=RISK, minutes_to_event=12)
    assert out["status"] == "error" and out["action"] == "GO"
    rows = store.list_drex_decisions(call_kind="dst_gate")
    assert rows and rows[0]["error"]


def test_gate_without_key_is_skipped(tmp_path, monkeypatch):
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "")
    out = adapter.dst_risk_gate("XAUUSD", "M15", _armed_sig(), risk=RISK, minutes_to_event=12)
    assert out["status"] == "skipped" and out["action"] == "GO"
    assert "key" in " ".join(out["reasons"]).lower()


def test_gate_go_action_when_risk_is_clean(tmp_path, monkeypatch):
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone",
                        lambda state, questions, api_key, timeout=None: {"answers": {
                            "news_risk": {"type": "score", "score": 0.1},
                            "regime": {"type": "choice", "choice": "tendencia"},
                            "volatility_state": {"type": "score", "score": 1.0}}})
    out = adapter.dst_risk_gate("XAUUSD", "M15", _armed_sig(), risk=RISK, minutes_to_event=12)
    assert out["action"] == "GO" and out["status"] == "ok"
