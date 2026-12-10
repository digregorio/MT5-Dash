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

import math
from typing import Any

from services.ict import costs


def _rs_effective(row: dict[str, Any]) -> float | None:
    """P1-05: R must come from the SAME arm as the label.

    ``outcome`` labels the M5 trade; ``limit_r`` belongs to the shadow limit
    trade. Prefer ``result_r`` (M5); ``limit_r`` only when outcome is the
    limit outcome.
    """
    if row.get("outcome") in ("alvo", "stop", "tempo"):
        value = row.get("result_r")
    elif row.get("outcome") is None and row.get("limit_outcome") in ("alvo", "stop", "tempo"):
        value = row.get("limit_r")
    else:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if math.isfinite(result) else None


def _rs(row: dict[str, Any]) -> float | None:
    return _rs_effective(row)


def _idea_values(items: list[dict[str, Any]]) -> dict[str, float]:
    """Equal-weight idea clusters, never independent reviews of the same trade."""
    values: dict[str, list[float]] = {}
    for row in items:
        r = _rs(row)
        if row.get("idea_id") is not None and r is not None:
            values.setdefault(str(row["idea_id"]), []).append(r)
    return {key: sum(rs) / len(rs) for key, rs in values.items()}


def _stats(items: list[dict[str, Any]]) -> dict[str, Any]:
    rs = list(_idea_values(items).values())
    n = len(rs)
    if not n:
        return {"n": 0, "exp_r": None, "ci95": None, "hit_rate": None}
    mean = sum(rs) / n
    if n > 1:
        sd = (sum((x - mean) ** 2 for x in rs) / (n - 1)) ** 0.5
        ci = 1.96 * sd / (n ** 0.5)
        ci95: list[float] | None = [round(mean - ci, 3), round(mean + ci, 3)]
    else:
        ci95 = None
    return {"n": n, "exp_r": round(mean, 3), "ci95": ci95,
            "hit_rate": round(sum(1 for x in rs if x > 0) / n, 3)}


def _shadow_summary(rows: list[dict[str, Any]], min_labelled: int, min_per_arm: int) -> dict[str, Any]:
    """E[R] de operar vs aguardar/descartar sobre revisões rotuladas.

    Gate requires (a) unique-idea minima, (b) positive net operate value,
    (c) positive difference with an idea-cluster confidence interval.
    """
    labelled = [r for r in rows if r.get("outcome") in ("alvo", "stop")
                and r.get("idea_id") is not None and r.get("verdict") in ("operar", "aguardar", "descartar")
                and r.get("status", "valid") == "valid" and _rs_effective(r) is not None]
    operate = [r for r in labelled if r.get("verdict") == "operar"]
    skip = [r for r in labelled if r.get("verdict") in ("aguardar", "descartar")]
    op, sk = _stats(operate), _stats(skip)
    difference = None
    if op["exp_r"] is not None and sk["exp_r"] is not None:
        diff = op["exp_r"] - sk["exp_r"]
        # Idea-cluster sandwich SE: a trade reviewed in BOTH verdict groups
        # contributes one influence, including their covariance.
        lo = None
        if op["ci95"] is not None and sk["ci95"] is not None:
            ov, sv = _idea_values(operate), _idea_values(skip)
            ids = ov.keys() | sv.keys()
            om, sm = sum(ov.values()) / len(ov), sum(sv.values()) / len(sv)
            influences = [((ov[i] - om) / len(ov) if i in ov else 0)
                          - ((sv[i] - sm) / len(sv) if i in sv else 0) for i in ids]
            se = (len(ids) / (len(ids) - 1) * sum(x * x for x in influences)) ** .5
            lo = diff - 1.96 * se
        difference = {"exp_r": round(diff, 3), "ci95_lo": round(lo, 3) if lo is not None else None}
    op_net = op["exp_r"] - costs.cost_r() if op["exp_r"] is not None else None
    gate_ready = bool(
        len(_idea_values(labelled)) >= min_labelled
        and op["n"] >= min_per_arm and sk["n"] >= min_per_arm
        and op_net is not None and op_net > 0
        and difference and difference["exp_r"] > 0 and (difference["ci95_lo"] or 0) > 0
    )
    return {"operate": op, "skip": sk, "labelled": len(_idea_values(labelled)), "min_for_gate": min_labelled,
            "min_per_arm": min_per_arm, "operate_n": op["n"], "skip_n": sk["n"],
            "operate_net_exp_r": round(op_net, 3) if op_net is not None else None,
            "gate_ready": gate_ready, "difference": difference,
            "note": "modo sombra: a opinião da IA não filtra nada; o gate só liga com >=100 revisadas rotuladas (>=30/braço), E[R] líquido>0 e IC positivo"}


def shadow_report(rows: list[dict[str, Any]], *, min_labelled: int = 100, min_per_arm: int = 30) -> dict[str, Any]:
    """Unique ideas and cluster CIs; no pooling model/prompt groups to qualify."""
    by_group: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    # A stored review may be repeated by the query/caller. Keep one observation
    # per idea/model/prompt (newest first in the storage projection).
    seen = set()
    clean = []
    for row in rows:
        if row.get("idea_id") is None:
            continue
        group = tuple(str(row.get(k) or "legacy") for k in ("model", "prompt_version", "review_stage", "cohort_id"))
        key = (str(row["idea_id"]), *group)
        if key in seen:
            continue
        seen.add(key)
        clean.append(row)
        by_group.setdefault(group, []).append(row)
    report = _shadow_summary(clean, min_labelled, min_per_arm)
    groups = [{"model": m, "prompt_version": p, "review_stage": stage, "cohort_id": cohort,
               **_shadow_summary(items, min_labelled, min_per_arm)}
              for (m, p, stage, cohort), items in by_group.items()]
    report["groups"] = groups
    report["gate_ready"] = bool(report["gate_ready"] and groups and all(g["gate_ready"] for g in groups))
    report["sample_unit"] = "idea_id"
    return report


def paired_v2v3(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Comparação pareada v2 × v3 (mesma ideia, mesmo braço, ambos os prompts).

    Só conta pares rotulados. Sem pares, a resposta é honesta: nenhum
    resultado é inventado.

    P1-05: diferença pareada do valor da política (operar = R-custo,
    aguardar/descartar = zero), não médias de subconjuntos disjuntos.
    Pares sem R válido são excluídos.
    """
    by_key: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    for row in rows:
        if row.get("idea_id") is None or row.get("outcome") not in ("alvo", "stop") or row.get("status", "valid") != "valid":
            continue
        if str(row.get("prompt_version") or "") not in ("ict-review-v2", "ict-review-v3"):
            continue
        if row.get("verdict") not in ("operar", "aguardar", "descartar"):
            continue
        prospective = any(k in row for k in ("cohort_id", "review_stage", "comparison_id", "snapshot_hash"))
        if prospective and (row.get("cohort_id") in (None, "", "legacy")
                            or row.get("review_stage") not in ("armada", "na_zona")
                            or not row.get("comparison_id") or not row.get("snapshot_hash")
                            or not row.get("comparison_eligible")):
            continue
        key = tuple(str(row.get(k) or "legacy") for k in
                    ("idea_id", "model", "review_stage", "cohort_id", "comparison_id", "snapshot_hash"))
        by_key.setdefault(key, {}).setdefault(str(row.get("prompt_version")), row)
    pairs = [(v["ict-review-v2"], v["ict-review-v3"]) for v in by_key.values()
             if "ict-review-v2" in v and "ict-review-v3" in v
             and _rs_effective(v["ict-review-v2"]) is not None and _rs_effective(v["ict-review-v3"]) is not None]
    report = _paired_summary(pairs)
    by_model: dict[tuple, list[tuple[dict, dict]]] = {}
    for a, b in pairs:
        key = tuple(str(a.get(k) or "legacy") for k in ("model", "review_stage", "cohort_id"))
        by_model.setdefault(key, []).append((a, b))
    report["groups"] = [{"model": model, "review_stage": stage, "cohort_id": cohort, **_paired_summary(items)}
                        for (model, stage, cohort), items in by_model.items()]
    report["sample_unit"] = "idea_id"
    return report


def _paired_summary(pairs: list[tuple[dict, dict]]) -> dict[str, Any]:
    if not pairs:
        return {"pairs": 0, "v2": None, "v3": None, "agreement_rate": None,
                "exp_r_diff_v3_minus_v2": None, "diff_ci95": None, "note": "sem pares v2×v3 rotulados ainda"}
    v2_op = _stats([a for a, _ in pairs if a.get("verdict") == "operar"])
    v3_op = _stats([b for _, b in pairs if b.get("verdict") == "operar"])
    agreement = _idea_values([{"idea_id": a["idea_id"], "outcome": "alvo",
                               "result_r": float(a.get("verdict") == b.get("verdict"))} for a, b in pairs])
    agree = sum(agreement.values()) / len(agreement)
    # Paired R difference on the SAME ideas (treat-and-wait policy delta).
    cost = costs.cost_r()
    # The stored R is the SAME realized idea outcome for both prompts. Compare
    # policy values instead: an executed trade earns R-cost; standing down earns 0.
    clustered_diffs = _idea_values([
        {"idea_id": a["idea_id"], "outcome": "alvo",
         "result_r": ((_rs_effective(b) - cost) if b.get("verdict") == "operar" else 0.0)
                     - ((_rs_effective(a) - cost) if a.get("verdict") == "operar" else 0.0)}
        for a, b in pairs])
    diffs = list(clustered_diffs.values())
    diff = sum(diffs) / len(diffs) if diffs else None
    if len(diffs) > 1:
        mean_d = diff
        sd = (sum((x - mean_d) ** 2 for x in diffs) / (len(diffs) - 1)) ** 0.5
        half = 1.96 * sd / (len(diffs) ** 0.5)
        diff_ci = [round(mean_d - half, 3), round(mean_d + half, 3)]
    else:
        diff_ci = None
    diff_lo = diff_ci[0] if diff_ci else None
    return {"pairs": len(diffs), "v2": v2_op, "v3": v3_op,
            "v3_operate_net_exp_r": round(v3_op["exp_r"] - cost, 3) if v3_op["exp_r"] is not None else None,
            "agreement_rate": round(agree, 3),
            "exp_r_diff_v3_minus_v2": round(diff, 3) if diff is not None else None,
            "diff_ci95": diff_ci,
            "diff_ci95_lo": diff_lo,
            "note": "pareamento dentro de (idea_id, model); amostra e IC por ideia única; operar ganha R-custo, aguardar/descartar zero"}


def promotion_decision(report: dict[str, Any], paired: dict[str, Any], *,
                       min_labelled: int = 100, min_paired: int = 30,
                       paired_models: set[str] | None = None) -> dict[str, Any]:
    """Decisão advisory: `ready_for_human_approval` + motivos (nunca liga o gate).

    P1-05: 30 pares 'todos aguardar' nunca promovem — exige pares 'operar'
    com limite inferior do IC pareado >= 0 e E[R] líquido > 0.
    """
    reasons: list[str] = []
    required = ({g.get("model") for g in report.get("groups") or []}
                if paired_models is None else paired_models)
    paired_groups = {tuple(g.get(k, "legacy") for k in ("model", "review_stage", "cohort_id")): g
                     for g in paired.get("groups") or []}
    group_decisions = []
    for group in report.get("groups") or []:
        key = tuple(group.get(k, "legacy") for k in ("model", "review_stage", "cohort_id"))
        local = []
        if not group.get("gate_ready") or group.get("labelled", 0) < min_labelled:
            local.append("mínimos financeiros/IC insuficientes no grupo")
        needs_pair = group.get("model") in required
        evidence = paired_groups.get(key, {})
        if needs_pair and (evidence.get("pairs", 0) < min_paired
                           or (evidence.get("v3") or {}).get("n", 0) < min_paired
                           or evidence.get("diff_ci95_lo") is None or evidence["diff_ci95_lo"] < 0
                           or not (evidence.get("v3_operate_net_exp_r") or 0) > 0):
            local.append("evidência pareada insuficiente no grupo")
        reasons.extend(f"{reason} {key}" for reason in local)
        group_decisions.append({**{k: group.get(k) for k in ("model", "prompt_version", "review_stage", "cohort_id")},
                                "ready_for_human_approval": not local, "reasons": local,
                                "pairing": "required" if needs_pair else "not_applicable"})
    if not report.get("gate_ready"):
        reasons.append("gate de sombra não pronto (inclui mínimos por grupo)")
    if report.get("labelled", 0) < min_labelled:
        reasons.append(f"amostra rotulada {report.get('labelled', 0)} < {min_labelled}")
    if not (report.get("operate_net_exp_r") or 0) > 0:
        reasons.append("E[R] líquido do operar não supera zero")
    if not (report.get("difference") or {}).get("exp_r", 0) > 0:
        reasons.append("E[R](operar) não supera E[R](aguardar)")
    if not ((report.get("difference") or {}).get("ci95_lo") or 0) > 0:
        reasons.append("IC95 da diferença não é positivo")
    if required and paired.get("pairs", 0) < min_paired:
        reasons.append(f"pares v2×v3 {paired.get('pairs', 0)} < {min_paired} (v3 ainda não mensurável)")
    elif required:
        v3_op = paired.get("v3") or {}
        if v3_op.get("n", 0) < min_paired:
            reasons.append(f"pares v3 operar {v3_op.get('n', 0)} < {min_paired}")
        if not (paired.get("v3_operate_net_exp_r") or 0) > 0:
            reasons.append("E[R] líquido dos pares v3 operar não supera zero")
        diff, lo = paired.get("exp_r_diff_v3_minus_v2"), paired.get("diff_ci95_lo")
        if diff is None or lo is None or diff < 0 or lo < 0:
            reasons.append("não inferioridade v3×v2 não demonstrada pelo IC95 pareado")
    criteria = f"n_rotulada>={min_labelled}, E[R]liquido>0, diff_ic95>0"
    if required:
        criteria += f", pares_v2v3>={min_paired} com operar e v3>=v2 pareado"
    else:
        criteria += " (pareamento v2×v3 não aplicável: nenhum braço LLM na central)"
    return {"ready_for_human_approval": not reasons, "reasons": reasons,
            "groups": group_decisions, "pairing": "required" if required else "not_applicable",
            "requires_human": True, "auto_gate": False,
            "criteria": criteria}
