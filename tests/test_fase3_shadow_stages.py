"""Fases 3/5: sombra prospectiva, pares v2×v3 e revisão por estágio."""
from services.ict import shadow


def _row(idea_id, model, prompt_version, verdict, outcome, result_r):
    return {"idea_id": idea_id, "model": model, "prompt_version": prompt_version,
            "verdict": verdict, "outcome": outcome, "result_r": result_r}


def test_shadow_report_needs_evidence():
    assert shadow.shadow_report([], min_labelled=100)["gate_ready"] is False
    rows = ([_row(f"o{i}", "m", "ict-review-v2", "operar", "alvo", 2.0) for i in range(60)]
            + [_row(f"s{i}", "m", "ict-review-v2", "aguardar", "stop", -1.0) for i in range(60)])
    rep = shadow.shadow_report(rows, min_labelled=100)
    assert rep["labelled"] == 120 and rep["gate_ready"] is True
    assert rep["difference"]["exp_r"] == 3.0


def test_paired_v2v3_honest_without_data():
    assert shadow.paired_v2v3([])["pairs"] == 0
    rows = [_row("I1", "m", "ict-review-v2", "operar", "alvo", 2.0),
            _row("I1", "m", "ict-review-v3", "operar", "alvo", 2.0),
            _row("I2", "m", "ict-review-v2", "aguardar", "stop", -1.0),
            _row("I2", "m", "ict-review-v3", "operar", "alvo", 2.0)]
    paired = shadow.paired_v2v3(rows)
    assert paired["pairs"] == 2 and paired["agreement_rate"] == 0.5


def test_promotion_decision_never_auto_gates():
    rep = shadow.shadow_report([])
    decision = shadow.promotion_decision(rep, {"pairs": 0})
    assert decision["ready_for_human_approval"] is False
    assert decision["auto_gate"] is False and decision["requires_human"] is True
    assert decision["reasons"], "sem evidência, os motivos têm de ser explícitos"


def test_stage_changes_input_hash():
    """Cada estágio gera payload/hash distintos (revisão por estágio sem custo extra de código)."""
    from services.ict import review_payload
    base = {"idea_id": "S1", "symbol": "GOLD", "timeframe": "H1", "direction": "long",
            "detected_at": "2026-11-20T09:00:00", "score": 80, "levels": {}, "zone": {},
            "features": {"rr": 2.0}}
    hashes = {review_payload.input_hash(review_payload.build_payload({**base, "state": s}))
              for s in ("armada", "na_zona", "confirmada")}
    assert len(hashes) == 3, "estágio deve compor o hash (cache natural por estágio)"
