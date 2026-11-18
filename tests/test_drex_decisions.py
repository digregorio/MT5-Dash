"""Drex decision triples: SQLite table (migration v6), insert/list contract."""
from __future__ import annotations

import services.ai.drex_adapter as adapter
from services.ai.drex_state import stamp_state
from services.storage.sqlite_store import SQLiteStore


def _decision(**overrides):
    payload = {
        "symbol": "XAUUSD", "timeframe": "M15", "call_kind": "scan",
        "state": {"symbol": "XAUUSD", "h4_bias": "bullish"},
        "questions": {"verdict": {"type": "choice"}},
        "answers": {"verdict": {"choice": "comprar"}},
        "probabilities": {"verdict": {"comprar": 0.7, "vender": 0.2, "aguardar": 0.1}},
        "error": None, "latency_ms": 120, "request_id": "req-1",
        "as_of": "2026-11-07T12:00:00+00:00", "state_schema_version": 1,
        "model": "drex-max-finance", "idea_id": None,
        "verdict": "comprar", "conviction": "alta",
    }
    payload.update(overrides)
    return payload


def test_schema_version_matches_migrations(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    import sqlite3
    with sqlite3.connect(store.path) as connection:
        applied = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
    assert store.health()["schema_version"] == applied


def test_insert_and_list_drex_decision(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    rid = store.insert_drex_decision(_decision())
    assert rid
    rows = store.list_drex_decisions(call_kind="scan", limit=10)
    assert len(rows) == 1 and rows[0]["symbol"] == "XAUUSD" and rows[0]["id"] == rid
    assert rows[0]["probabilities"]["verdict"]["comprar"] == 0.7  # JSON round-trip
    assert rows[0]["state"]["h4_bias"] == "bullish"
    assert rows[0]["as_of"] == "2026-11-07T12:00:00+00:00"


def test_list_filters_by_call_kind_and_orders_recent_first(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(call_kind="review", request_id="r-review"))
    store.insert_drex_decision(_decision(call_kind="scan", request_id="r-scan"))
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1 and rows[0]["request_id"] == "r-review"
    # newest first without filter
    store.insert_drex_decision(_decision(request_id="r-latest"))
    all_rows = store.list_drex_decisions()
    assert len(all_rows) == 3 and all_rows[0]["request_id"] == "r-latest"


def test_failure_row_persists_without_answers(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(answers=None, probabilities=None, error="drex HTTP 503: busy"))
    rows = store.list_drex_decisions()
    assert rows[0]["error"] and rows[0]["answers"] is None and rows[0]["probabilities"] is None


def test_idea_id_round_trip(tmp_path):
    store = SQLiteStore(tmp_path / "ops.sqlite")
    store.insert_drex_decision(_decision(call_kind="review", idea_id="idea-42"))
    rows = store.list_drex_decisions(call_kind="review")
    assert rows[0]["idea_id"] == "idea-42"


# ------------------------------------------------ adapter persists triples
def _with_real_store(tmp_path, monkeypatch):
    import services.storage.sqlite_store as store_mod
    store = SQLiteStore(tmp_path / "ops.sqlite")
    monkeypatch.setattr(store_mod, "get_store", lambda path=None: store)
    return store


def _fake_systemone(monkeypatch, answers):
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    monkeypatch.setattr(adapter, "_systemone", lambda state, questions, api_key: answers)


def test_review_idea_persists_triple(tmp_path, monkeypatch):
    store = _with_real_store(tmp_path, monkeypatch)
    _fake_systemone(monkeypatch, {
        "request_id": "req-77",
        "answers": {
            "verdict": {"type": "choice", "choice": "operar",
                        "probabilities": {"operar": 0.8, "aguardar": 0.15, "descartar": 0.05}},
            "conviction": {"type": "score", "score": 2.0},
        },
    })
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-77")
    assert result["status"] == "valid"
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1
    row = rows[0]
    assert row["idea_id"] == "idea-77" and row["symbol"] == "XAUUSD"
    assert row["verdict"] == "operar" and row["conviction"] in ("alta", "media", "baixa")
    assert row["probabilities"]["verdict"]["operar"] == 0.8
    assert row["request_id"] == "req-77" and row["latency_ms"] is not None
    assert row["state_schema_version"] == 2
    assert row["as_of"] and "T" in row["as_of"]
    assert "as_of" in row["state"] and "state_schema_version" in row["state"]


def test_query_and_scan_persist_triples(tmp_path, monkeypatch):
    store = _with_real_store(tmp_path, monkeypatch)
    _fake_systemone(monkeypatch, {
        "request_id": "req-q",
        "answers": {
            "verdict": {"type": "choice", "choice": "comprar",
                        "probabilities": {"comprar": 0.6, "vender": 0.3, "aguardar": 0.1}},
            "conviction": {"type": "score", "score": 1.0},
        },
    })
    from services.ai.drex_adapter import query_asset, scan_symbol
    query_asset("XAUUSD", {"bias": "bullish"})
    scan_symbol("EURUSD", {"bias": "bearish"})
    kinds = sorted(r["call_kind"] for r in store.list_drex_decisions())
    assert kinds == ["query", "scan"]


def test_decision_log_failure_is_silent(tmp_path, monkeypatch):
    store = _with_real_store(tmp_path, monkeypatch)
    _fake_systemone(monkeypatch, {
        "answers": {"verdict": {"type": "choice", "choice": "operar",
                                "probabilities": {"operar": 0.8}}},
        "conviction": {"type": "score", "score": 2.0},
    })
    monkeypatch.setattr(store, "insert_drex_decision", lambda decision: (_ for _ in ()).throw(RuntimeError("db down")))
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-1")
    assert result["status"] == "valid"  # the call itself is unaffected


def test_decision_without_probabilities_persists(tmp_path, monkeypatch):
    store = _with_real_store(tmp_path, monkeypatch)
    _fake_systemone(monkeypatch, {
        "answers": {"verdict": {"type": "choice", "choice": "aguardar"},
                    "conviction": {"type": "score", "score": 1.0}},
    })
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-2")
    assert result["status"] == "valid"
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1 and rows[0]["probabilities"] is None


def test_failure_call_persists_error_row(tmp_path, monkeypatch):
    store = _with_real_store(tmp_path, monkeypatch)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    def boom(state, questions, api_key):
        raise ValueError("boom")
    monkeypatch.setattr(adapter, "_systemone", boom)
    from services.ai.drex_adapter import review_idea
    result = review_idea({"symbol": "XAUUSD"}, idea_id="idea-3")
    assert result["status"].startswith("error:")
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1 and rows[0]["error"] and rows[0]["answers"] is None


def test_log_decision_without_stamped_state_persists_row(tmp_path, monkeypatch):
    """The as_of fallback inside _log_decision must work on its own (no state stamp)."""
    store = _with_real_store(tmp_path, monkeypatch)
    from services.ai.drex_adapter import _log_decision
    _log_decision(call_kind="query", symbol="XAUUSD", state=None, questions={}, error="x")
    rows = store.list_drex_decisions(call_kind="query")
    assert len(rows) == 1 and rows[0]["as_of"]  # fallback produced a timestamp


def test_review_idea_malformed_idea_returns_error_not_raise(tmp_path, monkeypatch):
    """A corrupted idea must never abort the review cycle.

    State schema v2 reads the real fields (``idea["probability"]``, not the
    legacy ``idea["stats"]``) and tolerates bare/minimal ideas with ``None``
    where unknown — so malformed legacy fields are ignored and the review
    still completes, writing its decision row.
    """
    store = _with_real_store(tmp_path, monkeypatch)
    _fake_systemone(monkeypatch, {"answers": {"verdict": {"choice": "operar"}}})
    from services.ai.drex_adapter import review_idea
    bad_idea = {"symbol": "XAUUSD", "stats": {"similar": {"n": "not-a-number", "win_2r": "x"}}}
    result = review_idea(bad_idea, idea_id="idea-bad")
    assert result["status"] == "valid"  # tolerant state builder: no crash, no error
    rows = store.list_drex_decisions(call_kind="review")
    assert len(rows) == 1


def test_scan_symbol_error_row_has_error_filled(tmp_path, monkeypatch):
    """Every scan failure path must leave an error row with `error` filled in."""
    store = _with_real_store(tmp_path, monkeypatch)
    import services.ai.drex_adapter as adapter
    monkeypatch.setattr(adapter.settings, "api_key_4", lambda: "sk-test")
    # path 1: the Drex call itself fails
    monkeypatch.setattr(adapter, "_systemone", lambda s, q, k: (_ for _ in ()).throw(ValueError("boom")))
    from services.ai.drex_adapter import scan_symbol
    result = scan_symbol("XAUUSD", {})
    assert result["status"] == "error"
    rows = store.list_drex_decisions(call_kind="scan")
    assert len(rows) == 1 and rows[0]["error"] and rows[0]["answers"] is None
    # path 2: stamping the state fails (must not leak UnboundLocalError either)
    monkeypatch.setattr(adapter, "stamp_state", lambda s: (_ for _ in ()).throw(ValueError("stamp down")))
    result = scan_symbol("EURUSD", {})
    assert result["status"] == "error" and "stamp" in result["reason"]
    rows = store.list_drex_decisions(call_kind="scan")
    assert len(rows) == 2 and all(r["error"] for r in rows)


# ------------------------------------- review state v2 (real ICT setup data)
REAL_IDEA = {
    # Fixture copied from the real idea 701c35ec6173c3df (forensic8):
    # entry 61450.2, pool NYPM_L, rr 2.21, killzone_active True,
    # similar n=42 / win 0.2143 / exp_r -0.312.
    "idea_id": "701c35ec6173c3df", "source": "live", "symbol": "BTCUSD",
    "timeframe": "M15", "direction": "long", "state": "armada", "score": 81, "tier": "A",
    "detected_at": "2026-11-14 20:05:00", "digits": 2, "suppressed": False,
    "bias": "bullish",
    "zone": {"zone_id": "z1", "kind": "FVG", "top": 61500.0, "bottom": 61420.0,
             "ce": 61460.0, "time": "2026-11-14 19:40:00"},
    "levels": {"entry_ref": 61450.2, "stop": 61395.5, "atr": 55.0, "risk": 54.7,
               "target": 61570.8, "target_name": "PWH", "target_class": "htf",
               "targets": [{"name": "PWH", "price": 61570.8, "r": 2.21}]},
    "sweep": {"pool": "NYPM_L", "price": 61395.5, "pool_class": "session",
              "major": False, "raid_bars": 1},
    "mss": {"type": "CHOCH", "price": 61480.0, "time": "2026-11-14 19:55:00"},
    "displacement": {"atr_multiple": 1.8},
    "leg": {"high": 61510.0, "low": 61390.0, "zone_retracement": 0.62},
    "dealing_range": {"high": 61510.0, "low": 61390.0, "position": "discount"},
    "features": {"timeframe": "M15", "direction": "long", "zone_kind": "FVG", "pool": "NYPM_L",
                 "pool_class": "session", "mss_type": "CHOCH", "bars_sweep_to_mss": 4,
                 "sweep_wick_atr": 0.3, "raid_bars": 1, "disp": True, "disp_fvg": True,
                 "disp_atr": 1.8, "disp_close_frac": 0.9, "volume_ratio": 1.2,
                 "zone_height_atr": 1.45, "fvg_size_atr": 0.4, "zone_retracement": 0.62,
                 "in_ote": True, "rr": 2.21, "nearest_liquidity_r": 2.21, "targets_before": 0,
                 "target_progress": 0.0, "distance_atr": 0.5, "target_class": "htf",
                 "htf_bias_source": "htf", "edgefinder": "aligned", "news_minutes": None,
                 "killzone_at_mss": "ny_pm_kz", "atr_ratio": 1.0, "hour_ny": 15, "weekday": 5},
    "gates": {"killzone_active": True},
    "confluent": [],
    "probability": {"p": 0.2143, "group_n": 42, "group_ci95": [0.12, 0.34], "exp_r": -0.312},
}


def test_review_state_carries_real_setup_data():
    s = adapter._state_from_idea(REAL_IDEA)
    assert s["entry"] == 61450.2 and s["sweep"]["pool"] == "NYPM_L" and s["rr"] == 2.21
    assert s["killzone_active"] is True and s["similar"] == {"n": 42, "win_rate": 0.2143, "exp_r": -0.312}
    assert "{" not in str(s["sweep"]["pool"]) and stamp_state(s)["state_schema_version"] == 2


def test_review_state_tolerates_a_bare_idea():
    assert adapter._state_from_idea({"symbol": "X"})["entry"] is None
