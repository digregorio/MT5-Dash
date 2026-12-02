"""Causal ICT replay with explicit identity and clock; no operational imports.

The algorithm is extracted unchanged from backfill. Its CLI/config/store
fallbacks remain in backfill's compatibility wrapper, not in this module.
"""
from __future__ import annotations

import bisect
import time
from datetime import datetime, timedelta
from typing import Any, Callable, Optional

from services.ict import engine, ideas

TF_ORDER = {"H4": 0, "H1": 1, "M15": 2, "M5": 3}


def _close(bar: dict[str, Any], minutes: int) -> Optional[datetime]:
    t = ideas._dt(bar.get("time"))
    return t + timedelta(minutes=minutes) if t else None


def _freeze_causal_context(setup: dict[str, Any], symbol: str, tf: str,
                           win: list[dict[str, Any]], close_dt: datetime,
                           res: dict[str, Any]) -> None:
    """Attach only the market context from the prefix closed at detection."""
    try:
        from services.context.market_context import market_context
        ctx = market_context(symbol=symbol, timeframe=tf, bars=list(win),
                             htf=None, htf_bias=None,
                             structure=res.get("structure"),
                             levels=None)
    except Exception:  # noqa: BLE001 - replay must never break on context
        return
    if not ctx:
        return
    try:
        if ctx.get("time") and close_dt is not None:
            if str(ctx["time"]) > close_dt.isoformat(timespec="seconds"):
                return  # never a future snapshot
    except (TypeError, ValueError):
        pass
    features = setup.setdefault("features", {})
    features.setdefault("context", ctx)


def replay_symbol(symbol: str, bars_by_tf: dict[str, list[dict[str, Any]]], m5_bars: Optional[list[dict[str, Any]]] = None, *,
                  canonical: str, offset_for: Callable[[datetime], float],
                  timeframes: Optional[list[str]] = None, htf: str = "H4", window: int = 400,
                  engine_config: Optional[dict[str, Any]] = None, min_score: int = 55, min_rr_confirmed: float = 1.0,
                  include_context: bool = False) -> dict[str, Any]:
    """Replay complete lists; caller supplies canonical identity and offset policy."""
    started = time.perf_counter()
    cfg = engine._cfg(engine_config)
    timeframes = sorted([tf for tf in (timeframes or list(bars_by_tf)) if tf in bars_by_tf and tf in ideas.TF_MINUTES],
                        key=lambda tf: TF_ORDER.get(tf, 9))
    min_bars = max(20, cfg["atr_period"] + cfg["swing_left"] + cfg["swing_right"] + 2)
    htf_bars = bars_by_tf.get(htf, [])
    htf_minutes = ideas.TF_MINUTES.get(htf, 240)
    htf_closes = [_close(b, htf_minutes) for b in htf_bars]
    htf_bias: list[tuple[datetime, Optional[str]]] = []
    htf_bias_times: list[datetime] = []
    candidates: list[tuple[datetime, int, dict[str, Any]]] = []
    seen: set[str] = set()
    analyses = 0
    for tf in ([htf] if htf in timeframes else []) + [tf for tf in timeframes if tf != htf]:
        bars = bars_by_tf[tf]
        minutes = ideas.TF_MINUTES[tf]
        start = min(window, max(min_bars, len(bars) - 1))
        if tf != htf:
            htf_bias_times = [c for c, _ in htf_bias]
        for end in range(start, len(bars) + 1):
            win = bars[max(0, end - window):end]
            close_dt = _close(win[-1], minutes)
            if close_dt is None:
                continue
            context = {"server_utc_offset_hours": offset_for(close_dt), "quality": "replay"}
            if tf == htf:
                res = engine.analyze_timeframe(symbol, tf, win, config=cfg, now=close_dt, context=context, self_bias=True,
                                               ref_levels=engine.reference_levels(win, offset_for(close_dt)))
                htf_bias.append((close_dt, res.get("bias") if res.get("status") == "ok" else None))
            else:
                k = bisect.bisect_right(htf_bias_times, close_dt) - 1
                bias = htf_bias[k][1] if k >= 0 else None
                if bias is None:
                    continue                                   # live never builds LTF setups without HTF bias
                h_end = bisect.bisect_right(htf_closes, close_dt)
                ref = engine.reference_levels(htf_bars[max(0, h_end - window):h_end], offset_for(close_dt)) if h_end else None
                res = engine.analyze_timeframe(symbol, tf, win, bias=bias, config=cfg, now=close_dt, context=context, ref_levels=ref)
            analyses += 1
            for setup in res.get("setups", []):
                sid = setup["setup_id"]
                if sid in seen or int(setup.get("score") or 0) < min_score or setup.get("suppressed"):
                    continue
                seen.add(sid)
                if include_context:
                    _freeze_causal_context(setup, symbol, tf, win, close_dt, res)
                candidates.append((close_dt, -minutes, {**setup, "broker_symbol": symbol, "canonical_symbol": canonical}))

    candidates.sort(key=lambda c: (c[0], c[1]))
    end_of_data = max((c for c in (_close(bars_by_tf[tf][-1], ideas.TF_MINUTES[tf]) for tf in timeframes if bars_by_tf[tf]) if c), default=None)
    m5_sorted = sorted(m5_bars or [], key=lambda b: str(b.get("time")))
    m5_times = [str(b.get("time")) for b in m5_sorted]
    tf_times = {tf: [str(b.get("time")) for b in bars_by_tf[tf]] for tf in timeframes}
    tracked: list[tuple[dict[str, Any], Optional[datetime]]] = []
    out: list[dict[str, Any]] = []
    attached = 0
    for detected, _rank, setup in candidates:
        detected_iso = ideas._iso(detected)
        host = next((i for i, until in tracked if (until is None or until > detected) and ideas.overlaps(i, setup)), None)
        if host is not None:
            attached += int(ideas.attach(host, setup, detected_iso))
            continue
        idea = ideas.idea_from_setup(setup, source="replay", detected_at=detected_iso)
        tf = idea["timeframe"]
        tf_after = bars_by_tf[tf][bisect.bisect_left(tf_times[tf], detected_iso):]
        m5_after = m5_sorted[bisect.bisect_left(m5_times, ideas._iso(detected - timedelta(hours=4))):] if m5_sorted else []
        ideas.apply(idea, ideas.evaluate(idea, tf_after, m5_after, min_rr_confirmed=min_rr_confirmed, now=end_of_data))
        until: Optional[datetime] = None
        if not idea.get("tracking"):
            ends = [ideas._dt(idea.get("resolved_at")), ideas._dt((idea.get("limit_trade") or {}).get("at"))]
            until = max((e for e in ends if e), default=detected)
        tracked.append((idea, until))
        out.append(idea)
    return {"symbol": symbol, "ideas": out, "analyses": analyses, "candidates": len(candidates), "attached": attached,
            "seconds": round(time.perf_counter() - started, 1)}
