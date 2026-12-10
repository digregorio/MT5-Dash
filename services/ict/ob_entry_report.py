"""Deterministic offline reports for paired OB entry experiments.

The runner consumes only a frozen JSON package. It has no MT5/store dependency and never
selects a variant from holdout results; the protocol and quality gates are fixed here.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from services.ict.ob_entry_experiment import evaluate_pair, net_r

UTC = timezone.utc
ARMS = ("original", "cap_1atr")
SCENARIOS = ("base", "stress")
BOOTSTRAP_DRAWS = 2000
BOOTSTRAP_SEED = 20261205
MIN_COMPLETE_PAIRS = 100
MIN_WEEKS = 20
MIN_BOOTSTRAP_VALID_RATE = 0.95
MAX_INCOMPLETE_RATE = 0.05


def _utc(value: Any, *, explicit: bool = False) -> datetime:
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if explicit and parsed.tzinfo is None:
        raise ValueError("campaign timestamps must be timezone-aware")
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


@dataclass(frozen=True)
class CampaignSpec:
    series: tuple[dict[str, Any], ...]
    development_start: datetime
    development_end: datetime
    holdout_start: datetime
    holdout_end: datetime
    outcome_cutoff: datetime
    embargo: timedelta
    clock_quality: bool
    coverage_quality: bool
    parameters: dict[str, Any]
    protocol: str

    @classmethod
    def from_dict(cls, manifest: dict[str, Any]) -> "CampaignSpec":
        development = manifest["development"]
        holdout = manifest["holdout"]
        embargo = timedelta(minutes=int(manifest.get("embargo_minutes", 0)))
        spec = cls(
            series=tuple(manifest.get("series") or ()),
            development_start=_utc(development["start"], explicit=True),
            development_end=_utc(development["end"], explicit=True),
            holdout_start=_utc(holdout["start"], explicit=True),
            holdout_end=_utc(holdout["end"], explicit=True),
            outcome_cutoff=_utc(manifest["outcome_cutoff"], explicit=True),
            embargo=embargo,
            clock_quality=(manifest.get("quality") or {}).get("clock") is True,
            coverage_quality=(manifest.get("quality") or {}).get("coverage") is True,
            parameters=deepcopy(manifest.get("parameters") or {}),
            protocol=str(manifest.get("protocol") or "ict-ob-proximal-cap-v1"),
        )
        if embargo < timedelta(0):
            raise ValueError("embargo cannot be negative")
        if not (spec.development_start < spec.development_end <= spec.development_outcome_cutoff):
            raise ValueError("invalid development interval or embargo")
        if not (spec.holdout_start < spec.holdout_end <= spec.outcome_cutoff):
            raise ValueError("invalid holdout/outcome interval")
        return spec

    @property
    def development_outcome_cutoff(self) -> datetime:
        return self.holdout_start - self.embargo

    def series_for(self, symbol: str) -> dict[str, Any] | None:
        return next((item for item in self.series if item.get("symbol") == symbol), None)


def _sample_of(detected: datetime, spec: CampaignSpec) -> str | None:
    if spec.development_start <= detected < spec.development_end:
        return "development"
    if spec.holdout_start <= detected < spec.holdout_end:
        return "holdout"
    return None


def _week_start(detected: datetime) -> datetime:
    return (detected - timedelta(days=detected.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)


def _cost_at(
    spec: CampaignSpec,
    symbol: str,
    scenario: str,
    fill_start: datetime,
    fill_end: datetime,
) -> tuple[float | None, str | None]:
    series = spec.series_for(symbol)
    windows = ((series or {}).get("costs") or {}).get(scenario) or []
    matches = []
    overlaps = 0
    for window in windows:
        start = _utc(window["start"], explicit=True)
        end_value = window.get("end")
        end = _utc(end_value, explicit=True) if end_value else None
        overlaps += int(start <= fill_end and (end is None or fill_start < end))
        if start <= fill_start and (end is None or fill_end < end):
            matches.append(window)
    if len(matches) != 1 or overlaps != 1:
        error = "ambiguous_cost_regime" if matches or overlaps else "missing_cost"
        return None, error
    try:
        value = float(matches[0]["roundtrip_price"])
    except (KeyError, TypeError, ValueError):
        return None, "missing_cost"
    if not math.isfinite(value) or value < 0:
        return None, "missing_cost"
    return value, None


def _trajectory_reaches(pair: dict, cutoff: datetime) -> bool:
    for arm_name in ARMS:
        arm = pair.get(arm_name) or {}
        for key in ("fill_interval", "exit_interval", "resolution_interval"):
            interval = arm.get(key)
            if interval and _utc(interval["end"]) >= cutoff:
                return True
    return False


def _net_arm(
    pair: dict,
    arm_name: str,
    *,
    scenario: str,
    sample: str,
    spec: CampaignSpec,
) -> tuple[float | None, str | None, str | None]:
    """Return net R, an incomplete-pair reason and an always-fatal quality issue."""
    arm = pair.get(arm_name) or {}
    status = arm.get("status")
    fill = arm.get("fill_interval")
    cost = None
    if fill:
        fill_start, fill_end = _utc(fill["start"]), _utc(fill["end"])
        if fill_end <= fill_start or fill_start < _utc(pair["detected_at"]):
            return None, "invalid_fill_interval", "invalid_fill_interval"
        if sample == "holdout" and fill_end >= spec.holdout_end:
            return None, "fill_outside_window", None
        cost, cost_error = _cost_at(spec, str(pair.get("symbol")), scenario, fill_start, fill_end)
        if cost_error:
            return None, cost_error, cost_error
    if status not in {"closed", "not_entered"}:
        return None, str(arm.get("reason") or status or "invalid"), None
    if status == "not_entered":
        return (0.0, None, None) if arm.get("gross_r") == 0.0 else (None, "invalid_no_fill", "invalid_no_fill")
    if not fill:
        return None, "missing_fill_interval", "missing_fill_interval"
    if not arm.get("exit_interval"):
        return None, "missing_exit_interval", "missing_exit_interval"
    if _utc(arm["exit_interval"]["end"]) > spec.outcome_cutoff:
        return None, "exit_outside_cutoff", "exit_outside_cutoff"
    try:
        value = net_r(
            float(arm["gross_r"]),
            entry=float(arm["entry"]),
            stop=float(arm["stop"]),
            roundtrip_price=cost,
        )
    except (KeyError, TypeError, ValueError):
        return None, "invalid_risk", "invalid_risk"
    return value, None, None


def _week_grid(start: datetime, end: datetime) -> list[datetime]:
    weeks = []
    week = _week_start(start)
    while week < end:
        weeks.append(week)
        week += timedelta(weeks=1)
    return weeks


def _bootstrap(records: list[dict[str, Any]], weeks: list[datetime]) -> tuple[tuple[float, float] | None, int, float]:
    if not records:
        return None, 0, 0.0
    by_week = [[record["delta"] for record in records if _week_start(record["detected"]) == week] for week in weeks]
    rng = np.random.default_rng(BOOTSTRAP_SEED)
    draws: list[float] = []
    for _ in range(BOOTSTRAP_DRAWS):
        selected = rng.integers(0, len(weeks), size=len(weeks))
        values = [delta for index in selected for delta in by_week[int(index)]]
        if values:
            draws.append(math.fsum(values) / len(values))
    valid_rate = len(draws) / BOOTSTRAP_DRAWS
    interval = None
    if valid_rate >= MIN_BOOTSTRAP_VALID_RATE:
        interval = (float(np.percentile(draws, 2.5)), float(np.percentile(draws, 97.5)))
    return interval, len(draws), valid_rate


def _empty_metrics() -> dict[str, Any]:
    return {
        "n_total": 0,
        "n_complete": 0,
        "n_incomplete": 0,
        "n_purged": 0,
        "incomplete_rate": 0.0,
        "incomplete_reasons": {},
        "fatal_issues": [],
        "original_net_r": None,
        "cap_net_r": None,
        "delta_net_r": None,
        "ci95": None,
        "valid_bootstrap_draws": 0,
        "bootstrap_valid_rate": 0.0,
        "bootstrap_weeks": 0,
        "n_weeks": 0,
        "week_starts": [],
        "fills": {"original": 0, "cap_1atr": 0},
        "fill_rate": {"original": None, "cap_1atr": None},
        "net_r_per_fill": {"original": None, "cap_1atr": None},
        "fill_changes": {"changed": 0, "lost": 0, "gained": 0},
        "time_exits": {"original": 0, "cap_1atr": 0},
        "groups": {},
        "sign_reversals": [],
    }


def _mean(values: list[float]) -> float | None:
    return math.fsum(values) / len(values) if values else None


def _summarize_sample(pairs: list[dict], *, sample: str, scenario: str, spec: CampaignSpec) -> dict[str, Any]:
    metrics = _empty_metrics()
    records: list[dict[str, Any]] = []
    fatal: set[str] = set()
    for pair in pairs:
        metrics["n_total"] += 1
        if sample == "development" and _trajectory_reaches(pair, spec.development_outcome_cutoff):
            metrics["n_purged"] += 1
            continue
        nets: dict[str, float] = {}
        reasons: set[str] = set()
        for arm_name in ARMS:
            value, reason, quality_issue = _net_arm(pair, arm_name, scenario=scenario, sample=sample, spec=spec)
            if quality_issue:
                fatal.add(quality_issue)
            if reason:
                reasons.add(reason)
            else:
                nets[arm_name] = float(value)
        if reasons:
            metrics["n_incomplete"] += 1
            for reason in reasons:
                metrics["incomplete_reasons"][reason] = metrics["incomplete_reasons"].get(reason, 0) + 1
            continue
        original, capped = nets["original"], nets["cap_1atr"]
        records.append({
            "pair": pair,
            "original": original,
            "cap_1atr": capped,
            "delta": capped - original,
            "detected": _utc(pair["detected_at"]),
        })

    metrics["n_complete"] = len(records)
    metrics["incomplete_rate"] = metrics["n_incomplete"] / metrics["n_total"] if metrics["n_total"] else 0.0
    metrics["fatal_issues"] = sorted(fatal)
    original_values = [record["original"] for record in records]
    cap_values = [record["cap_1atr"] for record in records]
    metrics["original_net_r"] = _mean(original_values)
    metrics["cap_net_r"] = _mean(cap_values)
    metrics["delta_net_r"] = _mean([record["delta"] for record in records])
    weeks = sorted({_week_start(record["detected"]) for record in records})
    metrics["n_weeks"] = len(weeks)
    metrics["week_starts"] = [week.date().isoformat() for week in weeks]

    for arm_name in ARMS:
        filled = [record for record in records if (record["pair"][arm_name].get("status") == "closed")]
        metrics["fills"][arm_name] = len(filled)
        metrics["fill_rate"][arm_name] = len(filled) / len(records) if records else None
        metrics["net_r_per_fill"][arm_name] = _mean([record[arm_name] for record in filled])
        metrics["time_exits"][arm_name] = sum(record["pair"][arm_name].get("reason") == "tempo" for record in filled)
    for record in records:
        original_filled = record["pair"]["original"].get("status") == "closed"
        cap_filled = record["pair"]["cap_1atr"].get("status") == "closed"
        if original_filled != cap_filled:
            metrics["fill_changes"]["changed"] += 1
            key = "lost" if original_filled else "gained"
            metrics["fill_changes"][key] += 1
        group_key = f"{record['pair'].get('symbol')}|{record['pair'].get('direction')}"
        group = metrics["groups"].setdefault(group_key, {"n": 0, "deltas": []})
        group["n"] += 1
        group["deltas"].append(record["delta"])
    overall = metrics["delta_net_r"]
    for key, group in metrics["groups"].items():
        group["delta_net_r"] = _mean(group.pop("deltas"))
        if overall is not None and group["delta_net_r"] is not None and overall * group["delta_net_r"] < 0:
            metrics["sign_reversals"].append(key)

    start, end = (spec.holdout_start, spec.holdout_end) if sample == "holdout" else (spec.development_start, spec.development_end)
    weeks = _week_grid(start, end)
    interval, valid, valid_rate = _bootstrap(records, weeks)
    metrics["ci95"] = interval
    metrics["valid_bootstrap_draws"] = valid
    metrics["bootstrap_valid_rate"] = valid_rate
    metrics["bootstrap_weeks"] = len(weeks)
    return metrics


def _quality_passes(metrics: dict[str, Any], spec: CampaignSpec) -> bool:
    return bool(
        spec.clock_quality
        and spec.coverage_quality
        and not metrics["fatal_issues"]
        and metrics["n_complete"] >= MIN_COMPLETE_PAIRS
        and metrics["n_weeks"] >= MIN_WEEKS
        and metrics["bootstrap_valid_rate"] >= MIN_BOOTSTRAP_VALID_RATE
        and metrics["incomplete_rate"] <= MAX_INCOMPLETE_RATE
    )


def summarize_pairs(pairs: list[dict], *, spec: CampaignSpec) -> dict:
    """Summarise paired net R per opportunity; only holdout drives the fixed decision."""
    seen: set[str] = set()
    selected = {"development": [], "holdout": []}
    for pair in pairs:
        opportunity_id = str(pair.get("opportunity_id"))
        if opportunity_id in seen:
            raise ValueError(f"duplicate opportunity_id: {opportunity_id}")
        seen.add(opportunity_id)
        sample = _sample_of(_utc(pair["detected_at"]), spec)
        if sample:
            selected[sample].append(pair)
    report = {
        "protocol": spec.protocol,
        "parameters": deepcopy(spec.parameters),
        "universe": sorted({str(item.get("symbol")) for item in spec.series}),
        "quality": {"clock": spec.clock_quality, "coverage": spec.coverage_quality},
        "development": {}, "holdout": {},
    }
    for sample in ("development", "holdout"):
        for scenario in SCENARIOS:
            report[sample][scenario] = _summarize_sample(selected[sample], sample=sample, scenario=scenario, spec=spec)

    base, stress = report["holdout"]["base"], report["holdout"]["stress"]
    decision = "inconclusivo"
    if _quality_passes(base, spec) and _quality_passes(stress, spec):
        favourable = all(
            metrics["ci95"] is not None and metrics["ci95"][0] > 0 and metrics["cap_net_r"] > 0
            for metrics in (base, stress)
        )
        if favourable:
            decision = "favorável"
        elif base["ci95"] is not None and base["ci95"][1] < 0:
            decision = "desfavorável"
    report["decision"] = decision
    return report


def _input_json(root: Path, descriptor: dict[str, Any]) -> Any:
    candidate = root / str(descriptor["path"])
    resolved = candidate.resolve(strict=True)
    if resolved != root and root not in resolved.parents:
        raise ValueError("input path escapes the frozen package")
    raw = resolved.read_bytes()
    if hashlib.sha256(raw).hexdigest() != descriptor.get("sha256"):
        raise ValueError(f"input hash mismatch: {descriptor.get('path')}")
    return json.loads(raw.decode("utf-8"))


def _check_output(path: Path, input_root: Path) -> None:
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"output destination already exists: {path}")
    absolute = Path(path.absolute())
    suffix = []
    existing = absolute
    while not existing.exists() and not existing.is_symlink() and existing.parent != existing:
        suffix.append(existing.name)
        existing = existing.parent
    resolved = existing.resolve()
    for part in reversed(suffix):
        resolved /= part
    if resolved == input_root or input_root in resolved.parents:
        raise ValueError("output must not modify the frozen input package")
    if any(part.lower() in {".git", "data", "runtime", "ops"} for part in (*absolute.parts, *resolved.parts)):
        raise ValueError("output destination looks operational")
    for parent in (absolute, *absolute.parents):
        if parent.is_symlink():
            raise ValueError("output path contains a link")


def _eligible_idea(idea: dict) -> bool:
    zone, levels = idea.get("zone") or {}, idea.get("levels") or {}
    try:
        return bool(
            idea.get("source") == "replay"
            and idea.get("timeframe") == "M15"
            and str(zone.get("kind")).upper() == "OB"
            and not idea.get("suppressed")
            and idea.get("eligible") is not False
            and float(zone["top"]) - float(zone["bottom"]) > float(levels["atr"])
        )
    except (KeyError, TypeError, ValueError):
        return False


def _json_bytes(payload: Any) -> bytes:
    return (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n").encode("utf-8")


def run_campaign(manifest_path: Path, output_dir: Path) -> dict:
    """Evaluate a frozen package and write a repeatable three-artifact research report."""
    manifest_path = Path(manifest_path)
    output_dir = Path(output_dir)
    root = manifest_path.parent.resolve(strict=True)
    _check_output(output_dir, root)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    spec = CampaignSpec.from_dict(manifest)

    pairs: list[dict] = []
    exclusions: dict[str, int] = {}
    for series in spec.series:
        symbol = str(series["symbol"])
        ideas_input = _input_json(root, series["ideas"])
        bars = {timeframe: _input_json(root, descriptor) for timeframe, descriptor in (series["bars"] or {}).items()}
        for idea in ideas_input:
            if str(idea.get("canonical_symbol") or idea.get("symbol")) != symbol or not _eligible_idea(idea):
                exclusions["ineligible"] = exclusions.get("ineligible", 0) + 1
                continue
            detected = _utc(idea.get("detected_at"))
            sample = _sample_of(detected, spec)
            if sample is None:
                exclusions["outside_windows"] = exclusions.get("outside_windows", 0) + 1
                continue
            cutoff = spec.outcome_cutoff if sample == "holdout" else spec.development_outcome_cutoff
            pairs.append(evaluate_pair(
                idea,
                bars.get("M15") or [],
                bars.get("M5") or [],
                tick_size=float(series["tick_size"]),
                cutoff=cutoff,
            ))
    pairs.sort(key=lambda pair: (pair["detected_at"], pair["opportunity_id"]))
    report = summarize_pairs(pairs, spec=spec)
    report["exclusions"] = exclusions
    campaign = deepcopy(manifest)
    campaign.update({"offline": True, "pair_count": len(pairs), "exclusions": exclusions})

    _check_output(output_dir, root)
    output_dir.mkdir(parents=True)
    (output_dir / "campaign.json").write_bytes(_json_bytes(campaign))
    lines = "".join(json.dumps(pair, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n" for pair in pairs)
    (output_dir / "pairs.jsonl").write_text(lines, encoding="utf-8")
    (output_dir / "report.json").write_bytes(_json_bytes(report))
    return report
