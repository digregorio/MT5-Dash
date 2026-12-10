"""Reports for the ICT ideas (plan Fase 4c / Fase 5).

* ``daily_summary`` — the day's resolved ideas, condensed for one desktop
  notification (§Fase 4, item (c): "resumo diário das resolvidas").
* ``weekly_report`` — automatic weekly report (§Fase 5): performance by group
  over the last 7 days plus the AI reviewer's cost/latency/invalid rate.

Both are pure aggregation over resolved live ideas; nothing here notifies or
executes. The alert worker schedules them and stores the results.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from services.ict import calibration, ideas

RESOLVED_STATES = ("alvo", "stop", "tempo", "cancelada")


def _resolved(idea: dict[str, Any]) -> bool:
    return idea.get("state") in RESOLVED_STATES


def daily_summary(resolved_ideas: list[dict[str, Any]], *, day: Optional[str] = None) -> dict[str, Any]:
    """One day of resolved ideas → notification lines + stats."""
    items = [i for i in resolved_ideas if _resolved(i)]
    stats_m5 = ideas.outcome_stats(items, "m5")
    stats_limit = ideas.outcome_stats(items, "limit")
    by_state: dict[str, int] = {}
    for idea in items:
        by_state[idea["state"]] = by_state.get(idea["state"], 0) + 1
    winners = sorted(
        (i for i in items if i.get("outcome") == "alvo" and i.get("result_r") is not None),
        key=lambda i: -float(i["result_r"]))
    lines = []
    for idea in winners[:3]:
        lines.append(f"{idea['symbol']} {idea['timeframe']} {idea['direction']} +{float(idea['result_r']):.1f}R")
    return {
        "day": day or datetime.now().date().isoformat(),
        "resolved": len(items),
        "by_state": by_state,
        "m5": stats_m5,
        "limit": stats_limit,
        "highlights": lines,
    }


def summary_notification_lines(summary: dict[str, Any]) -> list[str]:
    """At most 2 toast lines (the toast shows 2)."""
    m5 = summary.get("m5") or {}
    head = f"{summary.get('resolved', 0)} resolvida(s) · {m5.get('wins', 0)}W/{m5.get('losses', 0)}L"
    if m5.get("exp_r") is not None:
        head += f" · {m5['exp_r']:+.2f}R méd."
    if summary.get("highlights"):
        return [head, summary["highlights"][0]]
    return [head, "Sem trades elegíveis hoje"]


def weekly_report(store: Any, *, now: Optional[datetime] = None, weeks_back: int = 1) -> dict[str, Any]:
    """Performance of the last 7 days by group + AI reviewer stats (§Fase 5)."""
    now = now or datetime.now(tz=timezone.utc)
    since = (now - timedelta(days=7 * weeks_back)).isoformat(timespec="seconds")
    all_resolved = [i for i in store.list_ideas(source="live", resolved_since=since, limit=2000) if _resolved(i)]

    groups: dict[str, list[dict[str, Any]]] = {"all": all_resolved}
    for idea in all_resolved:
        groups.setdefault(f"tf={idea['timeframe']}", []).append(idea)
        groups.setdefault(f"tier={calibration.tier_of(idea.get('score'))}", []).append(idea)
        groups.setdefault(f"tf={idea['timeframe']}|tier={calibration.tier_of(idea.get('score'))}", []).append(idea)

    def robust_stats(items, kind):
        from services.strategy_performance import sample_stats
        outcome, value = ("outcome", "result_r") if kind == "m5" else ("limit_outcome", "limit_r")
        stats = sample_stats([i[value] for i in items if i.get(outcome) in ideas.TRADE_STATES and i.get(value) is not None])
        return {**ideas.outcome_stats(items, kind), **{key: stats[key] for key in ("median_r", "exp_r_ci95", "trimmed_exp_r", "sample_sufficient", "edge")}}

    report = {
        "generated_at": now.isoformat(timespec="seconds"),
        "window": {"since": since, "days": 7 * weeks_back},
        "ideas_detected": len(store.list_ideas(source="live", since=since, limit=5000)),
        "ideas_resolved": len(all_resolved),
        "groups": {key: {"m5": robust_stats(items, "m5"), "limit": robust_stats(items, "limit")}
                   for key, items in sorted(groups.items())},
        "ai": _ai_stats(store, since),
    }
    return report


def _ai_stats(store: Any, since: str) -> dict[str, Any]:
    """Reviews, tokens, latency and invalid rate since ``since`` (by prompt variant)."""
    rows = store.latest_ai_reviews(limit=5000, since=since)
    out: dict[str, Any] = {"reviews": len(rows), "by_version": {}}
    versions: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        versions.setdefault(row.get("prompt_version") or "?", []).append(row)
    for version, items in sorted(versions.items()):
        valid = [r for r in items if r.get("status") == "valid"]
        tokens = [int(r.get("tokens") or 0) for r in items]
        latency = [int(r.get("latency_ms") or 0) for r in valid]
        out["by_version"][version] = {
            "total": len(items), "valid": len(valid),
            "invalid": sum(1 for r in items if r.get("status") == "invalid"),
            "failed": sum(1 for r in items if (r.get("status") or "").startswith("error")),
            "invalid_rate": round(sum(1 for r in items if r.get("status") == "invalid") / len(items), 4) if items else None,
            "tokens_total": sum(tokens),
            "latency_ms_avg": round(sum(latency) / len(latency)) if latency else None,
        }
    from services.ict.ai_cohorts import financial_projection
    out["financial"] = financial_projection(store)
    return out


def weekly_notification_lines(report: dict[str, Any]) -> list[str]:
    """Short toast lines for the weekly report."""
    m5 = ((report.get("groups") or {}).get("all") or {}).get("m5") or {}
    head = f"Semana: {report.get('ideas_resolved', 0)} resolvidas · {m5.get('wins', 0)}W/{m5.get('losses', 0)}L"
    if m5.get("exp_r") is not None:
        head += f" · {m5['exp_r']:+.2f}R méd."
    return [head, "Relatório completo: painel › ICT › Track record"]
