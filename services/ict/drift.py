"""Detecção de drift live vs baseline → kill por evidência (Fase 4).

Puro, sem I/O: recebe ideias resolvidas (de `ideas_for_training`, fonte
`live`) e compara a janela recente com o baseline histórico por
(símbolo, timeframe). `should_kill` exige evidência mínima (n recente e
E[R] recente negativo com margem) — nunca mata por ruído.

A regra de kill efetivo vive em `ProtectionManager` (`ICT_PROT_DRIFT_ENABLED`,
opt-in) com a regra `drift`; este módulo só diagnostica.
"""
from __future__ import annotations

from typing import Any

from services.ict.protections import parse_ts


def groups(ideas: list[dict[str, Any]]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    out: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for idea in ideas:
        canon, tf = idea.get("canonical_symbol"), idea.get("timeframe")
        if not canon or not tf or idea.get("result_r") is None:
            continue
        out.setdefault((str(canon), str(tf)), []).append(idea)
    return out


def _mean(rs: list[float]) -> float | None:
    return round(sum(rs) / len(rs), 3) if rs else None


def drift_report(ideas: list[dict[str, Any]], *, recent_n: int = 20,
                 min_n: int = 30) -> dict[str, Any]:
    """Por (símbolo, TF): E[R] recente vs baseline + veredito de kill."""
    rows: list[dict[str, Any]] = []
    for (canon, tf), items in sorted(groups(ideas).items()):
        ordered = sorted(items, key=lambda i: parse_ts(i.get("resolved_at") or i.get("detected_at")))
        recent = ordered[-recent_n:] if recent_n else ordered
        baseline = ordered[:-recent_n] if recent_n else []
        recent_r = [float(i["result_r"]) for i in recent]
        base_r = [float(i["result_r"]) for i in baseline]
        recent_mean, base_mean = _mean(recent_r), _mean(base_r)
        hit_recent = round(sum(1 for x in recent_r if x > 0) / len(recent_r), 3) if recent_r else None
        rows.append({
            "symbol": canon, "timeframe": tf,
            "n": len(ordered), "n_recent": len(recent_r), "n_baseline": len(base_r),
            "exp_r_recent": recent_mean, "exp_r_baseline": base_mean,
            "hit_rate_recent": hit_recent,
            "kill": should_kill(recent_r, len(ordered), min_n=min_n),
        })
    killed = [r for r in rows if r["kill"]]
    return {"groups": rows, "total_groups": len(rows), "kill_candidates": killed,
            "min_n": min_n, "recent_n": recent_n, "generated": True}


def should_kill(recent_r: list[float], total_n: int, *, min_n: int = 30) -> bool:
    """Kill quando a evidência total é suficiente e a janela recente perde.

    Critério conservador: total_n >= min_n (amostra do grupo) E média
    recente < -0.20R. O kill é por performance live, não por comparação
    com o baseline (que só entra como contexto no relatório).
    """
    if total_n < min_n or not recent_r:
        return False
    mean = sum(recent_r) / len(recent_r)
    return mean < -0.20
