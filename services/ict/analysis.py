"""Phase 3 harness: lookahead + walk-forward stability for ICT features and Drex state."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from services.ict import engine
from services.ict import ideas as idea_lib
from services.ict import calibration
from services.ict.ideas import TRADE_STATES
from services.trade_enrichment import naive, parse_time


UTC = timezone.utc


# ----------------------------------------------------------- helpers
def _feature_json(f: dict[str, Any]) -> str:
    """Canonical string for a feature dict — floats→str so NaN-vs-NaN comparison works."""
    return json.dumps(f, sort_keys=True, default=str)


def _same_setup(a: dict, b: dict) -> bool:
    return a.get("setup_id") == b.get("setup_id")


def _compare_two(a: dict, b: dict) -> list[str]:
    """Return keys present in a but not b or with different canonicalised values."""
    keys = set(list(a.keys()) + list(b.keys()))
    diffs = []
    for k in keys:
        va, vb = a.get(k), b.get(k)
        if isinstance(va, float) and isinstance(vb, float):
            if va != vb and not (va != va and vb != vb):  # NaN is never == NaN
                diffs.append(k)
        elif va != vb:
            diffs.append(k)
    return diffs


# ---------------------------------------------------------- lookahead_report
def lookahead_report(
    bars: list[dict],
    extract: Callable[[list[dict], Any], list[dict]],
    *,
    horizon: int = 3,
    min_bars: int = 30,
    uncapped_extract: Optional[Callable[[list[dict], Any], list[dict]]] = None,
) -> dict[str, Any]:
    """Prove that feature extraction on a truncated window matches an extended window.

    ``extract(window, as_of_time) -> list[feature-dicts]`` returns the features of
    setups detected at ``as_of`` (a bar time). For every cut ``t``:

      * truncated = ``extract(bars[:t], bars[t-1]["time"])``  — no future bars;
      * extended  = ``extract(bars[:t + horizon], bars[t-1]["time"])`` — future bars present.

    A causal extractor must produce identical feature rows for the same
    ``setup_id``; any difference is a leak. A setup present in only one window
    is a presence mismatch unless an explicit uncapped extraction proves the
    same identity and snapshot existed in BOTH populations before ranking.

    ``compared`` counts cuts with at least one identifiable common setup, not
    merely nonempty outputs. No common identities means insufficient evidence.
    Returns ``{"ok", "cuts_checked", "compared", "dropped_by_cap", "mismatches"}``.
    """
    results: dict[str, Any] = {"ok": True, "cuts_checked": 0, "compared": 0,
                               "dropped_by_cap": 0, "mismatches": []}
    if len(bars) < min_bars:
        results["ok"] = False
        results["reason"] = "insufficient_data"
        return results

    for t in range(min_bars, len(bars) + 1):
        as_of = bars[t - 1].get("time")
        if as_of is None:
            continue
        results["cuts_checked"] += 1
        # P1-09: require effective future coverage; identical windows prove nothing.
        extended_end = min(t + horizon, len(bars))
        if extended_end <= t:
            continue
        ref_rows = extract(bars[:extended_end], as_of)
        trunc_rows = extract(bars[:t], as_of)
        if not ref_rows and not trunc_rows:
            continue
        ref_by_id = {s["setup_id"]: s for s in ref_rows if s.get("setup_id")}
        trunc_by_id = {s["setup_id"]: s for s in trunc_rows if s.get("setup_id")}
        if ref_by_id.keys() & trunc_by_id.keys():
            results["compared"] += 1
        uncapped_ref, uncapped_trunc = {}, {}
        if uncapped_extract is not None and ref_by_id.keys() != trunc_by_id.keys():
            uncapped_ref = {s["setup_id"]: s for s in uncapped_extract(bars[:extended_end], as_of) if s.get("setup_id")}
            uncapped_trunc = {s["setup_id"]: s for s in uncapped_extract(bars[:t], as_of) if s.get("setup_id")}
        for sid in set(ref_by_id) | set(trunc_by_id):
            r, w = ref_by_id.get(sid), trunc_by_id.get(sid)
            if r is None or w is None:
                ur, ut = uncapped_ref.get(sid), uncapped_trunc.get(sid)
                if (ur is not None and ut is not None and _feature_json(ur) == _feature_json(ut)
                        and _feature_json(r if r is not None else w) == _feature_json(ur)):
                    results["dropped_by_cap"] += 1
                else:
                    results["ok"] = False
                    results["mismatches"].append({"cut": t, "setup_id": sid, "keys": ["presence"],
                                                  "as_of": as_of, "extended": r is not None, "truncated": w is not None})
                continue
            # P1-09: compare score/tier/bias too, not features alone.
            diff_keys = _compare_two(r.get("features") or {}, w.get("features") or {})
            for key in ("score", "tier", "bias"):
                if key in r and key in w and r[key] != w[key]:
                    diff_keys.append(key)
            if diff_keys:
                results["ok"] = False
                results["mismatches"].append({"cut": t, "setup_id": sid, "keys": diff_keys, "as_of": as_of})
    if results["compared"] == 0:
        results["ok"] = False
        results["reason"] = "insufficient_data"
    return results


# ---------------------------------------------------------- engine_extract
def engine_extract(
    symbol: str,
    tf: str,
    *,
    config: Optional[dict[str, Any]] = None,
    htf_bars: Optional[list[dict]] = None,
    htf: str = "H4",
) -> Callable[[list[dict], Any], list[dict]]:
    """Bind the real ICT engine ``analyze_timeframe`` into the ``extract`` closure
    for use with ``lookahead_report``.

    With HTF bars, the bias effective at ``as_of`` is derived causally from the
    H4 bars already closed by then (``self_bias`` on that closed slice) — the
    same rule live and ``backfill.replay_symbol`` follow. Without HTF bars the
    timeframe biases itself. Either way the extract MUST produce setups, or the
    harness compares nothing and the gate is vacuous.

    ``as_of`` identifies the last available LTF bar. The engine analyzes all
    bars it receives (``now`` is not a historical cutoff), so this adapter must
    bound its input explicitly. The gate tests this snapshot boundary, not
    invariance of a latest-bar analysis after the market has moved forward.
    """
    cfg = engine._cfg(config)
    htf_minutes = idea_lib.TF_MINUTES.get(htf, 240)

    def _htf_bias_for(as_of_dt: Optional[datetime]) -> Optional[str]:
        """Bias from the HTF bars closed by ``as_of`` (never a future bar)."""
        if not htf_bars or as_of_dt is None:
            return None
        closed = [b for b in htf_bars
                  if (idea_lib._dt(b.get("time")) or as_of_dt) + timedelta(minutes=htf_minutes) <= as_of_dt]
        if not closed:
            return None
        res = engine.analyze_timeframe(symbol, htf, closed[-400:], config=cfg, now=closed[-1].get("time"),
                                       context={"server_utc_offset_hours": 2.0, "quality": "analysis"}, self_bias=True)
        return res.get("bias") if res.get("status") == "ok" else None

    def _extract(window: list[dict], as_of: Any) -> list[dict]:
        # Resolve the requested bar BEFORE calling the latest-snapshot engine.
        # Passing future bars and merely filtering detected_bar_time afterwards
        # discards every extended-side row: that stamp is always bars[-1].time.
        target_index = None
        for i in range(len(window) - 1, -1, -1):
            if window[i].get("time") == as_of:
                target_index = i
                break
        if target_index is None:
            return []
        closed_window = window[:target_index + 1]
        target_bar = closed_window[-1]
        as_of_dt = naive(parse_time(as_of))
        bias = _htf_bias_for(as_of_dt)
        res = engine.analyze_timeframe(
            symbol, tf, closed_window, bias=bias,
            config=cfg, now=target_bar.get("time"),
            context={"server_utc_offset_hours": 2.0, "quality": "analysis"},
            self_bias=bias is None,
            ref_levels=None,
        )
        out = []
        for s in res.get("setups", []):
            # Only include setups whose detection time aligns with as_of.
            if s.get("detected_bar_time") == as_of:
                out.append({k: v for k, v in s.items()
                            if k in {"setup_id", "features", "detected_bar_time",
                                     "created_bar_time", "score", "tier", "bias"}})
        return out

    return _extract


# ----------------------------------------------------------- walk_forward_report
def walk_forward_report(
    rows: list[dict[str, Any]],
    *,
    kind: str = "m5",
    min_train: int = 30,
    step: int = 10,
    tolerance: float = 0.15,
) -> dict[str, Any]:
    """Rolling-origin stability for the calibration model.

    For each origin ``cut`` (starting at ``3 * min_train`` so the per-cut fit has
    enough data for its own internal walk-forward validation): fit
    ``calibration.train(rows[:cut])`` and score ``rows[cut:cut + step]`` strictly
    ahead. The aggregate OOS Brier is compared against the true in-sample Brier
    (single fit on all rows, evaluated on those same rows): ``stable`` iff
    ``oos <= insample + tolerance`` (absolute Brier tolerance, 0..1 scale).

    Rows are sorted by ``detected_at`` first (same order ``labelled`` uses).
    """
    if len(rows) < min_train + step:
        return {"folds": [], "oos_brier": None, "insample_brier": None, "stable": False, "reason": "few_rows"}

    rows = sorted(rows, key=lambda r: calibration._time(r.get("detected_at")) or datetime.min.replace(tzinfo=UTC))
    train_kwargs = dict(kind=kind, min_train=min_train, folds=3, min_samples=10, min_skill=-1.0)
    outcome_key = calibration.LABEL_KEYS[kind][0]   # "outcome" (m5) / "limit_outcome" (limit)

    folds: list[dict[str, Any]] = []
    oos_pairs: list[tuple[float, int]] = []
    ins_pairs: list[tuple[float, int]] = []
    for cut in range(3 * min_train, len(rows) - step + 1, step):
        # Purge BEFORE train(): its full fit AND empirical fallback groups must
        # see only labels available at this origin, not just its inner folds.
        train_rows = [r for r in rows[:cut]
                      if calibration.label_available_before(r, kind, rows[cut].get("detected_at"))]
        if len(train_rows) < min_train:
            continue
        model = calibration.train(train_rows, **train_kwargs)
        oos_preds: list[tuple[float, int]] = []
        ins_preds: list[tuple[float, int]] = []
        # P1-09: only rows with a DECIDED outcome (alvo/stop) count; timeouts
        # or missing outcomes must not be scored as y=0 losses.
        def _y(row: dict[str, Any]) -> Optional[int]:
            oc = row.get(outcome_key)
            if oc == "alvo":
                return 1
            if oc == "stop":
                return 0
            return None
        for row in train_rows:
            y = _y(row)
            if y is None:
                continue
            pred = calibration.predict(model, row)
            if pred and pred.get("p") is not None:
                ins_preds.append((float(pred["p"]), y))
        for row in rows[cut:cut + step]:
            y = _y(row)
            if y is None:
                continue
            pred = calibration.predict(model, row)
            if pred and pred.get("p") is not None:
                oos_preds.append((float(pred["p"]), y))
        if not oos_preds:
            continue
        oos = sum((p - y) ** 2 for p, y in oos_preds) / len(oos_preds)
        oos_pairs.append((oos, len(oos_preds)))
        ins = sum((p - y) ** 2 for p, y in ins_preds) / len(ins_preds) if ins_preds else None
        if ins is not None:
            ins_pairs.append((ins, len(ins_preds)))
        folds.append({"cut": cut, "n_train": len(train_rows), "n_test": len(oos_preds),
                      "brier": round(oos, 4), "insample_brier": round(ins, 4) if ins is not None else None})

    if not folds:
        return {"folds": [], "oos_brier": None, "insample_brier": None, "stable": False, "reason": "no_fold_produced"}

    oos_brier = sum(b * n for b, n in oos_pairs) / sum(n for _, n in oos_pairs)
    insample_brier = (sum(b * n for b, n in ins_pairs) / sum(n for _, n in ins_pairs)) if ins_pairs else None
    stable = True if insample_brier is None else oos_brier <= insample_brier + tolerance
    return {
        "folds": folds,
        "oos_brier": round(oos_brier, 4),
        "insample_brier": round(insample_brier, 4) if insample_brier is not None else None,
        "stable": bool(stable),
    }
