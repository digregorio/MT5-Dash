"""Regressão das correções da auditoria 2026-11-26 (PDI-01..P1-11).

Cada teste exercita o caminho corrigido com dublês / SQLite temporário.
"""
from __future__ import annotations

import pytest

from services.ict import shadow
from services.storage.sqlite_store import SQLiteStore


# --------------------------------------------------------------- P1-01
def test_p1_01_notify_threshold_is_real(tmp_path):
    """Sub-70 ideas with no gate-ready model must not notify; >=70 must."""
    from tests.test_ict_idea_tracker import (
        APPROACH,
        FakeNotifier,
        _setup,
        _tracker,
    )
    from datetime import timedelta

    from tests.test_ict_idea_tracker import START

    # score 60, notify_score 70 -> silent lifecycle (no push), events tracked
    notifier = FakeNotifier()
    tracker, store, alerts = _tracker(tmp_path / "t1", APPROACH)
    tracker.notifier = notifier
    tracker.on_setups("GOLD", "XAUUSD", "H1", [_setup(score=60)])
    tracker.evaluate_symbol("GOLD", START + timedelta(hours=3))
    assert notifier.sent == []
    assert store.get_idea("S1")["state"] in ("expirada", "alvo", "stop", "tempo", "armada", "na_zona", "confirmada")

    # score 75 -> notifies
    notifier2 = FakeNotifier()
    tracker2, _, _ = _tracker(tmp_path / "t2", APPROACH)
    tracker2.notifier = notifier2
    tracker2.on_setups("GOLD", "XAUUSD", "H1", [_setup(score=75)])
    assert notifier2.sent, "score>=70 should notify"


# --------------------------------------------------------------- P1-05
def _row(idea, verdict, outcome, r, prompt="ict-review-v2", model="m1"):
    return {"idea_id": idea, "model": model, "verdict": verdict,
            "outcome": outcome, "result_r": r, "prompt_version": prompt,
            "status": "valid"}


def test_p1_05_shadow_rejects_fragile_samples():
    """2 operare negativos + 98 aguardares negativos never promote."""
    rows = (
        [_row(f"op{i}", "operar", "stop", -1.0) for i in range(2)]
        + [_row(f"sk{i}", "aguardar", "stop", -1.0) for i in range(98)]
    )
    rep = shadow.shadow_report(rows, min_labelled=100, min_per_arm=30)
    dec = shadow.promotion_decision(rep, {"pairs": 0}, min_labelled=100, min_paired=30)
    assert rep["gate_ready"] is False
    assert dec["ready_for_human_approval"] is False


def test_p1_05_shadow_requires_outperforming_operate_net_zero():
    """Operate E[R] positive but net-of-cost <= 0 never gates."""
    rows = (
        [_row(f"op{i}", "operar", "alvo", 0.04) for i in range(40)]
        + [_row(f"sk{i}", "aguardar", "stop", -1.0) for i in range(60)]
    )
    rep = shadow.shadow_report(rows, min_labelled=100, min_per_arm=30)
    # operate gross +0.04, cost 0.05 -> net -0.01
    assert rep["operate_net_exp_r"] is not None and rep["operate_net_exp_r"] <= 0
    assert rep["gate_ready"] is False


def test_p1_05_thirty_all_wait_pairs_never_promote():
    rows = [
        _row(f"p{i}", "aguardar", "stop", -1.0, prompt="ict-review-v2")
        for i in range(30)
    ] + [
        _row(f"p{i}", "aguardar", "stop", -1.0, prompt="ict-review-v3")
        for i in range(30)
    ]
    paired = shadow.paired_v2v3(rows)
    assert paired["pairs"] == 30
    rep = shadow.shadow_report(
        [_row(f"o{i}", "operar", "alvo", 2.0) for i in range(50)]
        + [_row(f"s{i}", "aguardar", "stop", -1.0) for i in range(50)],
        min_labelled=100, min_per_arm=30,
    )
    dec = shadow.promotion_decision(rep, paired, min_labelled=100, min_paired=30)
    assert dec["ready_for_human_approval"] is False


# --------------------------------------------------------------- P1-07
def test_p1_07_outbox_preserves_pushed_and_idempotency(tmp_path):
    store = SQLiteStore(str(tmp_path / "o.sqlite"))
    store.commit_idea_event(
        {"idea_id": "i1", "source": "live", "symbol": "GOLD", "canonical_symbol": "GOLD",
         "timeframe": "H1", "direction": "long", "state": "alvo", "tracking": 0,
         "score": 80, "detected_at": "2026-01-01T00:00:00", "resolved_at": "2026-01-02T00:00:00"},
        alert={"alert_key": "k1", "type": "IDEA_TARGET", "severity": "info", "symbol": "GOLD",
               "canonical_symbol": "GOLD", "timeframe": "H1", "score": 80, "message": "m", "explanation": []},
        outbox={"id": "i1:t", "idea_id": "i1", "transition_key": "t", "state": "alvo",
                "mode": "live", "status": "pending", "pushed": False},
    )
    store.update_outbox("i1", "t", "delivered", True)
    # Omitted pushed must not nullify a delivered mark.
    store.update_outbox("i1", "t", "recorded")
    out = store.list_outbox(limit=10)
    assert out and out[0]["pushed"] is True
    # Idempotent retry: same alert_key does not create a second alert.
    store.commit_idea_event(
        {"idea_id": "i1", "source": "live", "symbol": "GOLD", "canonical_symbol": "GOLD",
         "timeframe": "H1", "direction": "long", "state": "alvo", "tracking": 0,
         "score": 80, "detected_at": "2026-01-01T00:00:00", "resolved_at": "2026-01-02T00:00:00"},
        alert={"alert_key": "k1", "type": "IDEA_TARGET", "severity": "info", "symbol": "GOLD",
               "canonical_symbol": "GOLD", "timeframe": "H1", "score": 80, "message": "m", "explanation": []},
        outbox={"id": "i1:t", "idea_id": "i1", "transition_key": "t", "state": "alvo",
                "mode": "live", "status": "recorded", "pushed": True},
    )
    assert len(store.list_alerts(limit=50)) == 1


def test_p1_07_final_state_never_regresses(tmp_path):
    store = SQLiteStore(str(tmp_path / "o.sqlite"))
    store.upsert_ideas([{"idea_id": "i1", "source": "live", "symbol": "GOLD", "canonical_symbol": "GOLD",
                         "timeframe": "H1", "direction": "long", "state": "alvo", "tracking": 0,
                         "score": 80, "detected_at": "2026-01-01T00:00:00",
                         "resolved_at": "2026-01-02T00:00:00"}])
    # Later stale write with older state must not regress alvo -> confirmada.
    store.upsert_ideas([{"idea_id": "i1", "source": "live", "symbol": "GOLD", "canonical_symbol": "GOLD",
                         "timeframe": "H1", "direction": "long", "state": "confirmada", "tracking": 1,
                         "score": 80, "detected_at": "2026-01-01T00:00:00"}])
    assert store.get_idea("i1")["state"] == "alvo"


# --------------------------------------------------------------- P1-06
def test_p1_06_single_m5_is_not_complete_h1():
    """One M5 echoing an H1 high/low must not replace the hour."""
    from datetime import datetime, timedelta

    from services.ict.ideas import _merge

    coarse = [(datetime(2026, 1, 1, 10, 0), 100.0, 99.0, 99.5, 60)]
    fine = [(datetime(2026, 1, 1, 10, 30), 100.0, 99.0, 99.5, 5)]  # 1 of 12
    merged = _merge(fine, coarse, datetime(2026, 1, 1, 9, 0))
    assert len(merged) == 1 and merged[0][4] == 60  # coarse kept


def test_p1_06_full_m5_replaces_h1():
    from datetime import datetime

    from services.ict.ideas import _merge

    coarse = [(datetime(2026, 1, 1, 10, 0), 100.0, 99.0, 99.5, 60)]
    fine = [(datetime(2026, 1, 1, 10, 0) + i * __import__("datetime").timedelta(minutes=5),
             99.8 + 0.2 * (i % 2), 99.2, 99.6, 5) for i in range(12)]
    fine[5] = (fine[5][0], 100.0, fine[5][2], 99.6, 5)
    fine[8] = (fine[8][0], fine[8][1], 99.0, 99.6, 5)
    merged = _merge(fine, coarse, datetime(2026, 1, 1, 9, 0))
    assert len(merged) == 12


# --------------------------------------------------------------- P1-12
def test_p1_12_watermark_utc_explicit(tmp_path):
    from services.ict import watermark

    iso = watermark.utc_now_iso()
    assert iso.endswith("Z")
    assert watermark.parse_epoch(iso) is not None
    # Legacy naive treated as UTC (documented basis).
    assert watermark.parse_epoch("2026-11-26T10:00:00") is not None


# --------------------------------------------------------------- P1-02
def test_p1_02_single_context_route():
    import api.main as main

    routes = [r for r in main.app.routes if getattr(r, "path", "") == "/api/ict/context/{symbol}"]
    assert len(routes) == 1


def test_p1_02_context_offset_sign():
    from api.main import _context_freshness

    ctx = {"time": "2026-11-26T10:00:00"}
    # Server UTC+2: close 10 min ago in server clock is fresh.
    from datetime import datetime, timedelta, timezone

    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    server_now = utc_now + timedelta(hours=2.0)
    close = (server_now - timedelta(minutes=10)).isoformat()
    assert _context_freshness({"time": close}, 2.0, "M15") == "fresh"
