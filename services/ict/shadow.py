"""Sombra prospectiva e critérios de promoção pré-registrados (Fases 3 e 5).

Puro, sem I/O: recebe as linhas já juntadas de `ai_reviews_for_training`
(veredito + outcome realizado) e devolve o relatório de sombra + a decisão
advisory de promoção. **Nunca** liga `ICT_AI_GATE` — promoção exige
aprovação humana explícita registrada.

Critérios (pré-registrados, ver `docs/IA.md` §Modo Sombra):
* amostra rotulada `>= ICT_SHADOW_MIN_LABELLED` (default 100);
* E[R](operar) > E[R](aguardar/descartar) com IC95 da diferença positivo;
* comparação pareada v2×v3 com `>= ICT_SHADOW_MIN_PAIRED` pares (default 30)
  e v3 não pior que v2 em E[R] dos "operar".
"""
from __future__ import annotations

from typing import Any


def _rs_effective(row: dict[str, Any]) -> float | None:
    """P1-05: R must come from the SAME arm as the label.

    ``outcome`` labels the M5 trade; ``limit_r`` belongs to the shadow limit
    trade. Prefer ``result_r`` (M5); ``limit_r`` only when outcome is the
    limit outcome.
    """
    outcome = row.get("outcome")
    if outcome in ("alvo", "stop", "tempo"):
        value = row.get("result_r")
        if value is not None:
            return float(value)
    outcome_l = row.get("limit_outcome")
    if outcome_l in ("alvo", "stop", "tempo"):
        value = row.get("limit_r")
        if value is not None:
            return float(value)
    return None


def _rs(row: dict[str, Any]) -> float | None:
    # Compatibility: prefer same-arm R.
    r = _rs_effective(row)
    if r is not None:
        return r
    for key in ("result_r", "limit_r"):
        value = row.get(key)
        if value is not None:
            return float(value)
    return None


def _stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    rs = [r for r in (_rs(x) for x in items) if r is not None]
    n = len(rs)
    if not n:
        return {"n": 0, "exp_r": None, "ci95": None, "hit_rate": None}
    mean = sum(rs) / n
    if n > 1:
        sd = (sum((x - mean) ** 2 for x in rs) / n) ** 0.5
        ci = 1.96 * sd / (n ** 0.5)
        ci95: list[float] | None = [round(mean - ci, 3), round(mean + ci, 3)]
    else:
        ci95 = None
    return {"n": n, "exp_r": round(mean, 3), "ci95": ci95,
            "hit_rate": round(sum(1 for x in rs if x > 0) / n, 3)}


def shadow_report(rows: list[dict[str, Any]], *, min_labelled: int = 100, min_per_arm: int = 30) -> dict[str, Any]:
    """E[R] de operar vs aguardar/descartar sobre revisões rotuladas.

    P1-05: gate now requires (a) min per arm with valid R, (b) E[R] operate > 0
    net of ICT_COST_R, (c) paired difference CI (bootstrap-lite via pooled SE).
    """
    labelled = [r for r in rows if r.get("outcome") in ("alvo", "stop") and _rs_effective(r) is not None]
    operate = [r for r in labelled if r.get("verdict") == "operar"]
    skip = [r for r in labelled if r.get("verdict") in ("aguardar", "descartar")]
    op, sk = _stats(operate), _stats(skip)
    difference = None
    if op["exp_r"] is not None and sk["exp_r"] is not None:
        diff = op["exp_r"] - sk["exp_r"]
        # P1-05: proper pooled-SE CI for the difference (not IC_low_op - IC_high_sk).
        lo = None
        if op["ci95"] is not None and sk["ci95"] is not None:
            half_op = (op["ci95"][1] - op["ci95"][0]) / 2.0
            half_sk = (sk["ci95"][1] - sk["ci95"][0]) / 2.0
            pooled = (half_op ** 2 + half_sk ** 2) ** 0.5
            lo = diff - pooled
        difference = {"exp_r": round(diff, 3), "ci95_lo": round(lo, 3) if lo is not None else None}
    try:
        from services.ict import costs as _costs
        op_net = op["exp_r"] - _costs.cost_r() if op["exp_r"] is not None else None
    except Exception:
        op_net = op["exp_r"]
    gate_ready = bool(
        len(labelled) >= min_labelled
        and len(operate) >= min_per_arm and len(skip) >= min_per_arm
        and op_net is not None and op_net > 0
        and difference and difference["exp_r"] > 0 and (difference["ci95_lo"] or 0) > 0
    )
    return {"operate": op, "skip": sk, "labelled": len(labelled), "min_for_gate": min_labelled,
            "min_per_arm": min_per_arm, "operate_n": len(operate), "skip_n": len(skip),
            "operate_net_exp_r": round(op_net, 3) if op_net is not None else None,
            "gate_ready": gate_ready, "difference": difference,
            "note": "modo sombra: a opinião da IA não filtra nada; o gate só liga com >=100 revisadas rotuladas (>=30/braço), E[R] líquido>0 e IC positivo"}


def paired_v2v3(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Comparação pareada v2 × v3 (mesma ideia, mesmo braço, ambos os prompts).

    Só conta pares rotulados. Sem pares, a resposta é honesta: nenhum
    resultado é inventado.

    P1-05: diferença pareada por par (v3 R - v2 R) com IC do DIFF, não médias
    de subconjuntos disjuntos. Pares sem R válido são excluídos.
    """
    by_key: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for row in rows:
        if row.get("outcome") not in ("alvo", "stop") or row.get("status", "valid") != "valid":
            continue
        if str(row.get("prompt_version") or "") not in ("ict-review-v2", "ict-review-v3"):
            continue
        key = (str(row.get("idea_id")), str(row.get("model")))
        by_key.setdefault(key, {})[str(row.get("prompt_version"))] = row
    pairs = [(v["ict-review-v2"], v["ict-review-v3"]) for v in by_key.values()
             if "ict-review-v2" in v and "ict-review-v3" in v
             and _rs_effective(v["ict-review-v2"]) is not None and _rs_effective(v["ict-review-v3"]) is not None]
    if not pairs:
        return {"pairs": 0, "v2": None, "v3": None, "agreement_rate": None,
                "exp_r_diff_v3_minus_v2": None, "diff_ci95": None, "note": "sem pares v2×v3 rotulados ainda"}
    v2_op = _stats([a for a, _ in pairs if a.get("verdict") == "operar"])
    v3_op = _stats([b for _, b in pairs if b.get("verdict") == "operar"])
    agree = sum(1 for a, b in pairs if a.get("verdict") == b.get("verdict")) / len(pairs)
    # Paired R difference on the SAME ideas (treat-and-wait policy delta).
    diffs = [_rs_effective(b) - _rs_effective(a) for a, b in pairs]  # type: ignore[misc]
    diff = sum(diffs) / len(diffs) if diffs else None
    if len(diffs) > 1:
        mean_d = diff
        sd = (sum((x - mean_d) ** 2 for x in diffs) / len(diffs)) ** 0.5
        half = 1.96 * sd / (len(diffs) ** 0.5)
        diff_ci = [round(mean_d - half, 3), round(mean_d + half, 3)]
    else:
        diff_ci = None
    diff_lo = diff_ci[0] if diff_ci else None
    return {"pairs": len(pairs), "v2": v2_op, "v3": v3_op,
            "agreement_rate": round(agree, 3),
            "exp_r_diff_v3_minus_v2": round(diff, 3) if diff is not None else None,
            "diff_ci95": diff_ci,
            "diff_ci95_lo": diff_lo,
            "note": "pares = (idea_id, model) com revisão válida v2 E v3, outcome rotulado e R válido; diferença pareada por par"}


def promotion_decision(report: dict[str, Any], paired: dict[str, Any], *,
                       min_labelled: int = 100, min_paired: int = 30) -> dict[str, Any]:
    """Decisão advisory: `ready_for_human_approval` + motivos (nunca liga o gate).

    P1-05: 30 pares 'todos aguardar' nunca promovem — exige pares 'operar'
    com IC pareado positivo e E[R] líquido > 0.
    """
    reasons: list[str] = []
    if report.get("labelled", 0) < min_labelled:
        reasons.append(f"amostra rotulada {report.get('labelled', 0)} < {min_labelled}")
    if not (report.get("operate_net_exp_r") or 0) > 0:
        reasons.append("E[R] líquido do operar não supera zero")
    if not (report.get("difference") or {}).get("exp_r", 0) > 0:
        reasons.append("E[R](operar) não supera E[R](aguardar)")
    if not ((report.get("difference") or {}).get("ci95_lo") or 0) > 0:
        reasons.append("IC95 da diferença não é positivo")
    if paired.get("pairs", 0) < min_paired:
        reasons.append(f"pares v2×v3 {paired.get('pairs', 0)} < {min_paired} (v3 ainda não mensurável)")
    else:
        v3_op = paired.get("v3") or {}
        if not v3_op.get("n"):
            reasons.append("nenhum par v3 operar (comparação não informativa)")
        elif (paired.get("diff_ci95_lo") or 0) < 0 and (paired.get("exp_r_diff_v3_minus_v2") or 0) < 0:
            reasons.append("v3 pior que v2 em E[R] pareado")
        if not v3_op.get("n") or (paired.get("exp_r_diff_v3_minus_v2") or 0) < 0:
            if v3_op.get("n"):
                reasons.append("v3 não supera v2 em E[R] pareado")
    return {"ready_for_human_approval": not reasons, "reasons": reasons,
            "requires_human": True, "auto_gate": False,
            "criteria": f"n_rotulada>={min_labelled}, E[R]liquido>0, diff_ic95>0, pares_v2v3>={min_paired} com operar e v3>=v2 pareado"}
