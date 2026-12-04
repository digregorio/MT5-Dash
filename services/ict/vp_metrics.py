"""Pure, source-separated statistics over persisted value-profile observations."""
from __future__ import annotations

import random
from typing import Any

from services.ict import ideas


_DEFAULT_BOOTSTRAPS = 1000
_DEFAULT_SEED = 20261202
_MIN_DECIDED = 30


def _eligible(observations: list[dict], source: str) -> list[dict]:
    return [
        observation for observation in observations
        if observation.get("status") == "included"
        and observation.get("source") == source
        and observation.get("timeframe") == "M15"
    ]


def _idea(observation: dict, kind: str) -> dict:
    arm = (observation.get("outcomes") or {}).get(kind) or {}
    if kind == "m5":
        return {
            "outcome": arm.get("outcome"),
            "result_r": arm.get("result_r"),
            "trade": arm.get("trade"),
        }
    return {
        "limit_outcome": arm.get("outcome"),
        "limit_r": arm.get("result_r"),
        "limit_trade": arm.get("trade"),
    }


def _stats(observations: list[dict], kind: str) -> dict:
    stats = ideas.outcome_stats([_idea(observation, kind) for observation in observations], kind)
    return {
        "n_observations": len(observations),
        "unresolved": len(observations) - stats["n"],
        "decided": stats["wins"] + stats["losses"],
        **stats,
    }


def _delta(inside: dict, outside: dict) -> float | None:
    if inside["exp_r_net"] is None or outside["exp_r_net"] is None:
        return None
    return round(inside["exp_r_net"] - outside["exp_r_net"], 3)


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    fraction = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * fraction


def _cluster_key(observation: dict) -> tuple[str, str]:
    symbol = observation.get("canonical_symbol") or observation.get("symbol") or ""
    return str(symbol), str(observation.get("detected_at") or "")[:10]


def _bootstrap_delta(
    observations: list[dict], *, kind: str, bootstraps: int, seed: int,
) -> tuple[list[float] | None, int, int]:
    clusters: dict[tuple[str, str], list[tuple[bool, dict]]] = {}
    for observation in observations:
        diagnostics = observation.get("diagnostics") or {}
        key = _cluster_key(observation)
        clusters.setdefault(key, []).append((diagnostics.get("zone_in_value") is True, _idea(observation, kind)))

    keys = sorted(clusters)
    rng = random.Random(seed)
    deltas = []
    for _ in range(bootstraps):
        resampled_inside = []
        resampled_outside = []
        for key in (rng.choice(keys) for _ in keys):
            for is_inside, idea in clusters[key]:
                (resampled_inside if is_inside else resampled_outside).append(idea)
        inside = ideas.outcome_stats(resampled_inside, kind)
        outside = ideas.outcome_stats(resampled_outside, kind)
        delta = _delta(inside, outside)
        if delta is not None:
            deltas.append(delta)

    ci = None
    if deltas:
        ci = [round(_percentile(deltas, 0.025), 3), round(_percentile(deltas, 0.975), 3)]
    return ci, len(deltas), len(clusters)


def compare_value_membership(
    observations: list[dict], *, source: str, kind: str,
    bootstraps: int = _DEFAULT_BOOTSTRAPS, seed: int = _DEFAULT_SEED,
) -> dict:
    """Compare inside-value observations with their complement in one source/arm."""
    eligible = _eligible(observations, source)
    inside_rows = [
        observation for observation in eligible
        if (observation.get("diagnostics") or {}).get("zone_in_value") is True
    ]
    outside_rows = [
        observation for observation in eligible
        if (observation.get("diagnostics") or {}).get("zone_in_value") is not True
    ]
    inside = _stats(inside_rows, kind)
    outside = _stats(outside_rows, kind)
    ci, valid, cluster_count = _bootstrap_delta(
        eligible, kind=kind, bootstraps=bootstraps, seed=seed,
    )
    return {
        "source": source,
        "kind": kind,
        "inside": inside,
        "outside": outside,
        "delta_exp_r_net": _delta(inside, outside),
        "delta_ci95": ci,
        "bootstrap": {
            "requested": bootstraps,
            "valid": valid,
            "seed": seed,
            "clusters": cluster_count,
            "unit": "canonical_symbol+detected_at[:10]",
        },
    }


def _descriptive(observations: list[dict], kind: str) -> dict:
    groups = {
        "poc": {"ahead": [], "behind": [], "at": []},
        "stop": {"poc": [], "vah": [], "val": []},
        "sweep": {"poc": [], "vah": [], "val": []},
    }
    for observation in observations:
        diagnostics = observation.get("diagnostics") or {}
        poc_ahead = diagnostics.get("zone_poc_ahead_atr")
        poc_group = "ahead" if poc_ahead > 0 else "behind" if poc_ahead < 0 else "at"
        groups["poc"][poc_group].append(observation)
        for measure, key in (("stop", "stop_nearest_value_level"), ("sweep", "sweep_nearest_value_level")):
            level = diagnostics.get(key)
            if level in groups[measure]:
                groups[measure][level].append(observation)
    return {
        measure: {label: _stats(rows, kind) for label, rows in levels.items()}
        for measure, levels in groups.items()
    }


def _coverage(observations: list[dict]) -> dict:
    included = [observation for observation in observations if observation.get("status") == "included"]
    excluded = [observation for observation in observations if observation.get("status") == "excluded"]
    profile_coverage = [
        float(observation["profile"]["coverage"]) for observation in included
        if isinstance(observation.get("profile"), dict)
        and observation["profile"].get("coverage") is not None
    ]
    return {
        "total": len(observations),
        "included": len(included),
        "excluded": len(excluded),
        "included_rate": round(len(included) / len(observations), 4) if observations else None,
        "profile_min": min(profile_coverage) if profile_coverage else None,
        "profile_mean": round(sum(profile_coverage) / len(profile_coverage), 3) if profile_coverage else None,
    }


def _exclusions(observations: list[dict]) -> dict:
    counts: dict[str, int] = {}
    for observation in observations:
        if observation.get("status") == "excluded":
            reason = str(observation.get("exclusion_reason") or "unknown")
            counts[reason] = counts.get(reason, 0) + 1
    return {reason: counts[reason] for reason in sorted(counts, key=lambda item: (-counts[item], item))}


def _adequate(comparison: dict) -> bool:
    return (
        comparison["inside"]["decided"] >= _MIN_DECIDED
        and comparison["outside"]["decided"] >= _MIN_DECIDED
    )


def _conclusion(cohorts: dict) -> str:
    primary = cohorts["live"]["limit"]
    replay = cohorts["replay"]["limit"]
    ci = primary["delta_ci95"]
    primary_delta = primary["delta_exp_r_net"]
    replay_delta = replay["delta_exp_r_net"]
    same_sign = (
        primary_delta is not None and replay_delta is not None
        and ((primary_delta > 0 and replay_delta > 0) or (primary_delta < 0 and replay_delta < 0))
    )
    if (
        _adequate(primary) and _adequate(replay) and same_sign and ci is not None
        and (ci[0] > 0 or ci[1] < 0)
    ):
        return "candidate_for_phase_c"
    if _adequate(primary) and ci is not None and ci[0] <= 0 <= ci[1]:
        return "no_measured_effect"
    return "inconclusive"


def summarize_run(observations: list[dict], *, final: bool) -> dict:
    """Summarize all source/arm cohorts without pooling them."""
    bootstraps = _DEFAULT_BOOTSTRAPS if final else 0
    cohorts: dict[str, dict[str, dict]] = {}
    for source in ("live", "replay"):
        cohorts[source] = {}
        eligible = _eligible(observations, source)
        for kind in ("limit", "m5"):
            comparison = compare_value_membership(
                observations, source=source, kind=kind,
                bootstraps=bootstraps, seed=_DEFAULT_SEED,
            )
            comparison["descriptive"] = _descriptive(eligible, kind)
            cohorts[source][kind] = comparison
    return {
        "partial": not final,
        "coverage": _coverage(observations),
        "exclusions": _exclusions(observations),
        "cohorts": cohorts,
        "conclusion": _conclusion(cohorts),
    }


def roadmap(run: dict | None) -> dict:
    """Expose the registered continuation gates without enabling either phase."""
    if run is None:
        status, conclusion = "not_started", None
    else:
        status = run.get("status")
        summary: Any = run.get("summary")
        conclusion = summary.get("conclusion") if isinstance(summary, dict) else None
    return {
        "phase_a": {"status": status, "conclusion": conclusion},
        "phase_b": {"implemented": False, "requires_human_review": True},
        "phase_c": {
            "implemented": False,
            "candidate": conclusion == "candidate_for_phase_c",
            "requires_human_approval": True,
        },
    }
