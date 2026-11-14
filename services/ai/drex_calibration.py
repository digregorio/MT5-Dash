"""Drex calibration (Drex System One D4): the differential over the article.

The logged triples (``drex_decisions``, call_kind="review") carry the *real*
probabilities Drex returned for the verdict question. Ideas resolve to
``alvo``/``stop`` — the binary outcome the calibration scores against. This
is not "did Drex predict price": it is "did p(operar) mean what it says",
Brier + ECE + reliability curve, on the same R-realized base the LLM arms
compete on.

Never duplicates ``services/ict/calibration.py``: that module calibrates the
idea engine's own model with walk-forward; this one only scores the decision
model's probabilities and follows the same honesty gates (minimum sample,
explicit not-ready).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

BUCKETS = 5
KV_KEY = "drex_calibration_report"


def _bucket_of(p: float) -> int:
    return min(BUCKETS - 1, max(0, int(float(p) * BUCKETS)))


def calibrate(store: Any, *, min_sample: int = 20, now: datetime | None = None) -> dict[str, Any]:
    """Score logged Drex review decisions against resolved idea outcomes."""
    generated_at = (now or datetime.now(tz=timezone.utc)).isoformat(timespec="seconds")
    decisions = store.list_drex_decisions(call_kind="review", limit=5000)
    pairs: list[tuple[float, float, str | None]] = []
    skipped_no_prob = 0
    seen_idea_ids: set[str] = set()
    # Rows arrive newest-first; walk backwards so the EARLIEST decision per
    # idea wins. An idea is only marked as seen after a row proves usable
    # (valid probability + resolved outcome), so failed/error rows never
    # consume the idea — a later valid row can still be sampled.
    for d in reversed(decisions):
        idea_id = d.get("idea_id")
        if not idea_id:
            continue
        if idea_id in seen_idea_ids:
            continue
        idea = store.get_idea(str(idea_id))
        outcome = (idea or {}).get("outcome")
        if outcome not in ("alvo", "stop"):
            continue
        if d.get("error"):
            continue
        p = ((d.get("probabilities") or {}).get("verdict") or {}).get("operar")
        if p is None:
            skipped_no_prob += 1
            continue
        try:
            pairs.append((float(p), 1.0 if outcome == "alvo" else 0.0, d.get("conviction")))
        except (TypeError, ValueError):
            skipped_no_prob += 1
            continue
        seen_idea_ids.add(str(idea_id))

    sample = len(pairs)
    if sample < min_sample:
        report = {
            "ready": False, "reason": f"amostra insuficiente (n={sample} < {min_sample})",
            "sample": sample, "skipped_no_prob": skipped_no_prob, "generated_at": generated_at,
        }
        store.set_value(KV_KEY, report)
        return report

    brier = sum((p - y) ** 2 for p, y, _ in pairs) / sample
    groups: list[list[tuple[float, float]]] = [[] for _ in range(BUCKETS)]
    for p, y, _ in pairs:
        groups[_bucket_of(p)].append((p, y))
    reliability = []
    ece = 0.0
    for i, bucket in enumerate(groups):
        if not bucket:
            continue
        pred = sum(p for p, _ in bucket) / len(bucket)
        obs = sum(y for _, y in bucket) / len(bucket)
        ece += len(bucket) / sample * abs(obs - pred)
        reliability.append({
            "bucket": f"{i / BUCKETS:.0%}-{(i + 1) / BUCKETS:.0%}",
            "predicted": round(pred, 3), "observed": round(obs, 3), "n": len(bucket),
        })

    by_conviction: dict[str, dict[str, Any]] = {}
    for p, y, conviction in pairs:
        key = conviction or "sem_conviction"
        cell = by_conviction.setdefault(key, {"n": 0, "brier": 0.0})
        cell["n"] += 1
        cell["brier"] += (p - y) ** 2
    for cell in by_conviction.values():
        cell["brier"] = round(cell["brier"] / cell["n"], 4)

    report = {
        "ready": True, "reason": None, "sample": sample,
        "skipped_no_prob": skipped_no_prob,
        "brier": round(brier, 4), "ece": round(ece, 4),
        "reliability": reliability, "by_conviction": by_conviction,
        "generated_at": generated_at,
    }
    store.set_value(KV_KEY, report)
    return report


def load_report(store: Any) -> dict[str, Any] | None:
    """The last published report (for the race board); None when never run."""
    return store.get_value(KV_KEY, None)
