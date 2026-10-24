"""Trade ideas: one deduplicated ICT setup followed from detection to its outcome.

The lifecycle is recomputed from the closed bars, so the live worker and the historical
replay share it:

    armada     --price reaches the zone's proximal edge-->                         na_zona
    na_zona    --an M5 close breaks the swing that led into the zone's extreme-->  confirmada
    confirmada --liquidity target first--> alvo | --stop first--> stop | --time barrier--> tempo

Exits without a trade: ``expirada`` (no retrace in time, target reached without entry, or no
M5 confirmation in time), ``invalidada`` (an M5 close beyond the stop before the
confirmation), ``descartada`` (the confirmation left less than ``min_rr_confirmed`` R to the
target) and ``sem_m5`` (the zone was reached while no M5 history covered it).

A shadow limit trade (limit at the proximal edge, same stop and target) is evaluated for
every idea that reached the zone. It needs no M5 history, so the replay can label the past,
and the value of the M5 confirmation can be measured against it. An idea is tracked until
both the lifecycle and the shadow trade are resolved (``tracking``).

Published results never move backwards: a final state is kept as it was, and a confirmed
trade keeps its confirmation even if the M5 bars that produced it are gone.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Optional

from services.ict import engine
from services.trade_enrichment import naive, parse_time

SCHEMA_VERSION = 1
ACTIVE_STATES = ("armada", "na_zona", "confirmada")
TRADE_STATES = ("alvo", "stop", "tempo")
FINAL_STATES = TRADE_STATES + ("expirada", "invalidada", "descartada", "sem_m5")
TF_MINUTES = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
# (wait for the retrace into the zone, wait for the M5 confirmation after it, hold the trade)
WINDOWS = {
    "M15": (timedelta(hours=24), timedelta(hours=2), timedelta(days=2)),
    "H1": (timedelta(hours=72), timedelta(hours=4), timedelta(days=5)),
    "H4": (timedelta(days=7), timedelta(hours=8), timedelta(days=12)),
}
STATE_LABEL = {
    "armada": "armada (aguardando retração)", "na_zona": "na zona (aguardando M5)", "confirmada": "confirmada no M5",
    "alvo": "alvo atingido", "stop": "stop atingido", "tempo": "encerrada por tempo",
    "expirada": "expirada", "invalidada": "invalidada", "descartada": "descartada", "sem_m5": "sem dados M5",
}
LIFECYCLE_KEYS = ("state", "state_reason", "events", "zone_entry", "confirmation", "trade", "outcome", "result_r", "resolved_at", "m5_coverage")
LIMIT_KEYS = ("limit_trade", "limit_outcome", "limit_r")

Bar = tuple[datetime, float, float, float, int]   # open time (server clock), high, low, close, minutes


def _dt(value: Any) -> Optional[datetime]:
    return naive(parse_time(value))


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat(timespec="seconds") if value else None


def _fmt_td(delta: timedelta) -> str:
    hours = delta.total_seconds() / 3600
    return f"{hours / 24:g} dias" if hours >= 48 else f"{hours:g} h"


def fmt_price(value: Any, digits: Optional[int] = None) -> str:
    """Readable price: the instrument's decimals when known, else about 6 significant digits."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "-"
    if digits is not None:
        return f"{v:.{max(0, min(10, int(digits)))}f}"
    a = abs(v)
    if a == 0 or not math.isfinite(a):
        return f"{v:g}"
    decimals = max(0, 6 - len(str(int(a)))) if a >= 1 else min(10, 5 - int(math.floor(math.log10(a))))
    return f"{v:.{decimals}f}"


def price_digits(values: list[Any], max_digits: int = 8) -> Optional[int]:
    """Decimals of the instrument's price grid, read from prices printed by bars (zone edges)."""
    best = None
    for value in values:
        try:
            v = float(value)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(v):
            continue
        tol = 1e-9 * max(1.0, abs(v))
        d = next((k for k in range(max_digits + 1) if abs(round(v, k) - v) <= tol), None)
        if d is not None:
            best = d if best is None else max(best, d)
    return best


def bar_close(open_time: Any, timeframe: str) -> Optional[str]:
    start = _dt(open_time)
    return _iso(start + timedelta(minutes=TF_MINUTES.get(timeframe, 15))) if start else None


def horizon(idea: dict[str, Any]) -> Optional[datetime]:
    """Latest moment the idea can still change: every window used to the end, plus a day."""
    detected = _dt(idea.get("detected_at"))
    if detected is None:
        return None
    wait_zone, wait_confirm, hold = WINDOWS.get(idea.get("timeframe"), WINDOWS["H1"])
    return detected + wait_zone + wait_confirm + hold + timedelta(days=1)


def _series(bars: list[dict[str, Any]], timeframe: str) -> list[Bar]:
    minutes = TF_MINUTES.get(timeframe, 15)
    out = []
    for bar in bars or []:
        t = _dt(bar.get("time"))
        if t is None:
            continue
        try:
            out.append((t, float(bar["high"]), float(bar["low"]), float(bar["close"]), minutes))
        except (KeyError, TypeError, ValueError):
            continue
    out.sort(key=lambda b: b[0])
    deduped: list[Bar] = []
    for item in out:
        if deduped and deduped[-1][0] == item[0]:
            deduped[-1] = item
        else:
            deduped.append(item)
    return deduped


def _merge(m5: list[Bar], coarse: list[Bar], since: datetime) -> list[Bar]:
    """M5 wherever it reproduces a whole bar of the idea's timeframe, that bar otherwise.

    The M5 bars inside a coarse bar are complete when they reach its high and its low (a
    session break leaves no trace, missing data does). A coarse bar that opened before
    ``since`` holds prices from before it and is never used; M5 bars fill that head. M5
    bars newer than the last closed coarse bar are appended, so the live path is as fresh
    as the latest M5 close.
    """
    fine = [b for b in m5 if b[0] >= since]
    coarse = [b for b in coarse if b[0] >= since]
    out: list[Bar] = []
    k = 0
    for bar in coarse:
        start, end = bar[0], bar[0] + timedelta(minutes=bar[4])
        while k < len(fine) and fine[k][0] < start:
            out.append(fine[k])
            k += 1
        inside = []
        while k < len(fine) and fine[k][0] < end:
            inside.append(fine[k])
            k += 1
        tol = 1e-7 * max(abs(bar[1]), abs(bar[2]), 1e-12)
        complete = bool(inside) and max(b[1] for b in inside) >= bar[1] - tol and min(b[2] for b in inside) <= bar[2] + tol
        out.extend(inside if complete else [bar])
    out.extend(fine[k:])
    return out


# --------------------------------------------------------------------- creation
def idea_from_setup(setup: dict[str, Any], *, source: str = "live", detected_at: Optional[str] = None) -> dict[str, Any]:
    """Freeze a setup into an idea. Everything here is known at detection time."""
    tf = setup["timeframe"]
    levels = dict(setup.get("levels") or {})
    levels.setdefault("entry_ref", setup.get("entry"))
    levels.setdefault("stop", setup.get("sl"))
    levels.setdefault("target", setup.get("tp1"))
    detected = detected_at or bar_close(setup.get("detected_bar_time") or setup.get("created_bar_time"), tf)
    leg = setup.get("leg") or {}
    grid = [setup.get("zone_top"), setup.get("zone_bottom"), (setup.get("mss") or {}).get("price"), (setup.get("sweep") or {}).get("extreme"),
            leg.get("high"), leg.get("low")]
    return {
        "schema_version": SCHEMA_VERSION,
        "idea_id": ("r:" if source == "replay" else "") + str(setup["setup_id"]),
        "setup_id": setup["setup_id"], "source": source, "engine_version": setup.get("engine_version"),
        "symbol": setup.get("broker_symbol") or setup["symbol"],
        "canonical_symbol": setup.get("canonical_symbol") or setup["symbol"],
        "timeframe": tf, "direction": setup["direction"], "bias": setup["bias"], "digits": price_digits(grid),
        "detected_at": detected, "created_bar_time": setup.get("created_bar_time"),
        "zone": {"zone_id": setup.get("zone_id"), "kind": setup.get("zone_kind"), "top": setup.get("zone_top"),
                 "bottom": setup.get("zone_bottom"), "ce": setup.get("zone_ce"), "time": setup.get("zone_time")},
        "levels": levels,
        "sweep": setup.get("sweep"), "mss": setup.get("mss"), "displacement": setup.get("displacement"), "leg": setup.get("leg"),
        "score": setup.get("score"), "tier": setup.get("tier"), "confluences": list(setup.get("confluences") or []),
        "score_breakdown": setup.get("score_breakdown"), "gates": setup.get("gates"), "features": dict(setup.get("features") or {}),
        "suppressed": bool(setup.get("suppressed")), "killzone": setup.get("killzone"),
        "confluent": [], "notified": [],
        "state": "armada", "state_reason": None, "events": [{"state": "armada", "at": detected, "text": "ideia detectada"}],
        "zone_entry": None, "confirmation": None, "trade": None, "limit_trade": None,
        "outcome": None, "result_r": None, "limit_outcome": None, "limit_r": None,
        "resolved_at": None, "m5_coverage": None, "probability": None, "tracking": True,
    }


def overlaps(idea: dict[str, Any], setup: dict[str, Any], tolerance_atr: float = 0.25) -> bool:
    """Same instrument, same direction, zones touching: the same trade seen from another zone or timeframe."""
    canonical = setup.get("canonical_symbol") or setup.get("symbol")
    if (idea.get("canonical_symbol") or idea.get("symbol")) != canonical or idea.get("direction") != setup.get("direction"):
        return False
    zone = idea.get("zone") or {}
    try:
        tol = tolerance_atr * float((idea.get("levels") or {}).get("atr") or 0.0)
        return float(setup["zone_bottom"]) <= float(zone["top"]) + tol and float(setup["zone_top"]) >= float(zone["bottom"]) - tol
    except (KeyError, TypeError, ValueError):
        return False


def attach(idea: dict[str, Any], setup: dict[str, Any], detected_at: Optional[str]) -> bool:
    """Record another setup of the same trade as a confluence. Returns False if already known."""
    known = {item.get("setup_id") for item in idea.get("confluent", [])} | {idea.get("setup_id")}
    if setup.get("setup_id") in known:
        return False
    idea.setdefault("confluent", []).append({
        "setup_id": setup.get("setup_id"), "timeframe": setup.get("timeframe"), "zone_kind": setup.get("zone_kind"),
        "zone_top": setup.get("zone_top"), "zone_bottom": setup.get("zone_bottom"), "score": setup.get("score"),
        "tier": setup.get("tier"), "detected_at": detected_at,
    })
    return True


# --------------------------------------------------------------------- lifecycle
def _run_trade(bars: list[Bar], start: int, entry: float, stop: float, target: float, hold: timedelta, long_: bool,
               target_on_first_bar: bool) -> dict[str, Any]:
    """First barrier touched from ``bars[start]``. A bar touching stop and target counts as stop."""
    risk = abs(entry - stop)
    reward = abs(target - entry) / risk if risk else 0.0
    if start >= len(bars) or risk <= 0:
        return {"status": "open", "entry": entry, "rr": round(reward, 2), "mfe_r": 0.0, "mae_r": 0.0}
    began = bars[start][0]
    mfe = mae = 0.0
    last_close = entry
    for j in range(start, len(bars)):
        t, hi, lo, close, minutes = bars[j]
        if t >= began + hold:
            r = (last_close - entry) / risk if long_ else (entry - last_close) / risk
            return {"status": "tempo", "entry": entry, "rr": round(reward, 2), "r": round(max(-1.0, min(reward, r)), 3),
                    "at": _iso(t), "mfe_r": round(mfe, 3), "mae_r": round(mae, 3)}
        favorable = (hi - entry) / risk if long_ else (entry - lo) / risk
        adverse = (entry - lo) / risk if long_ else (hi - entry) / risk
        stop_hit = lo <= stop if long_ else hi >= stop
        target_hit = (hi >= target if long_ else lo <= target) and (target_on_first_bar or j > start)
        mae = max(mae, min(1.0, adverse))
        if stop_hit:
            return {"status": "stop", "entry": entry, "rr": round(reward, 2), "r": -1.0, "at": _iso(t + timedelta(minutes=minutes)),
                    "mfe_r": round(mfe, 3), "mae_r": 1.0}
        if target_hit:
            return {"status": "alvo", "entry": entry, "rr": round(reward, 2), "r": round(reward, 3),
                    "at": _iso(t + timedelta(minutes=minutes)), "mfe_r": round(max(mfe, reward), 3), "mae_r": round(mae, 3)}
        mfe = max(mfe, favorable)
        last_close = close
    return {"status": "open", "entry": entry, "rr": round(reward, 2), "mfe_r": round(mfe, 3), "mae_r": round(mae, 3)}


def _confirmation_level(m5: list[Bar], swings: list[dict[str, Any]], ext_idx: int, entry_idx: int, j: int, long_: bool) -> Optional[float]:
    """The M5 swing that led into the extreme made in the zone; its break is the confirmation."""
    kind = "high" if long_ else "low"
    lo_bound = max(0, entry_idx - 24)
    candidates = [s for s in swings if s["kind"] == kind and lo_bound <= s["index"] <= ext_idx and s["confirmed_index"] <= j]
    if candidates:
        return float(candidates[-1]["price"])
    before = m5[max(0, ext_idx - 6):ext_idx]
    if not before:
        return None
    return max(b[1] for b in before) if long_ else min(b[2] for b in before)


def _trade_text(status: str, r: float, target_name: Optional[str]) -> str:
    if status == "alvo":
        return f"alvo {target_name} atingido (+{r:.2f}R)" if target_name else f"alvo atingido (+{r:.2f}R)"
    if status == "stop":
        return "stop atingido (-1R)"
    return f"encerrada por tempo ({r:+.2f}R)"


def evaluate(idea: dict[str, Any], tf_bars: list[dict[str, Any]], m5_bars: Optional[list[dict[str, Any]]] = None, *,
             min_rr_confirmed: float = 1.0, now: Optional[datetime] = None) -> dict[str, Any]:
    """Recompute the lifecycle of ``idea`` from its detection with the closed bars available now.

    ``now`` (server clock) resolves deadlines that passed without a new bar.
    """
    tf = idea["timeframe"]
    wait_zone, wait_confirm, hold = WINDOWS.get(tf, WINDOWS["H1"])
    long_ = idea["direction"] == "long"
    levels = idea.get("levels") or {}
    entry, stop, target = float(levels["entry_ref"]), float(levels["stop"]), float(levels["target"])
    detected = _dt(idea.get("detected_at"))
    tf_series = _series(tf_bars, tf)
    m5 = _series(m5_bars or [], "M5")
    events = [{"state": "armada", "at": idea.get("detected_at"), "text": "ideia detectada"}]
    out: dict[str, Any] = {"state": "armada", "state_reason": None, "events": events, "zone_entry": None, "confirmation": None,
                           "trade": None, "limit_trade": None, "outcome": None, "result_r": None, "limit_outcome": None,
                           "limit_r": None, "resolved_at": None, "m5_coverage": None, "tracking": True}
    if detected is None:
        out["tracking"] = False
        return out
    end_of_life = horizon(idea)

    def done() -> dict[str, Any]:
        stored = idea.get("confirmation") if idea.get("state") == "confirmada" else None
        if stored and (out.get("confirmation") or {}).get("at") != stored.get("at"):
            _resume_confirmed(idea, out, tf_series, m5, stop, target, hold, long_)
        limit_open = bool(out["limit_trade"]) and out["limit_trade"]["status"] == "open"
        past_horizon = now is not None and end_of_life is not None and now >= end_of_life
        out["tracking"] = (out["state"] in ACTIVE_STATES or limit_open) and not past_horizon
        return out

    def finish(state: str, at: Optional[str], reason: str) -> dict[str, Any]:
        out.update(state=state, state_reason=reason, resolved_at=at)
        events.append({"state": state, "at": at, "text": reason})
        return done()

    path = _merge(m5, tf_series, detected)
    # ---- armada: wait for the retrace into the zone
    deadline = detected + wait_zone
    touch = None
    for i, (t, hi, lo, _close, minutes) in enumerate(path):
        if t >= deadline:
            return finish("expirada", _iso(deadline), f"sem retração até a zona em {_fmt_td(wait_zone)}")
        if (lo <= entry) if long_ else (hi >= entry):
            touch = i
            break
        if (hi >= target) if long_ else (lo <= target):
            return finish("expirada", _iso(t + timedelta(minutes=minutes)), "alvo atingido sem retração até a zona")
    if touch is None:
        if now is not None and now >= deadline:
            return finish("expirada", _iso(deadline), f"sem retração até a zona em {_fmt_td(wait_zone)}")
        return done()
    touch_t, _, _, _, touch_minutes = path[touch]
    out["zone_entry"] = {"at": _iso(touch_t), "bar_minutes": touch_minutes, "price": entry}
    out["state"] = "na_zona"
    events.append({"state": "na_zona", "at": _iso(touch_t), "text": "preço chegou na zona"})

    # ---- shadow limit trade (entry at the proximal edge on the touch)
    limit = _run_trade(path, touch, entry, stop, target, hold, long_, target_on_first_bar=False)
    out["limit_trade"] = limit
    if limit["status"] in TRADE_STATES:
        out["limit_outcome"], out["limit_r"] = limit["status"], limit["r"]

    # ---- na_zona: the M5 bar that reached the zone starts the confirmation clock
    touch_end = touch_t + timedelta(minutes=touch_minutes)
    entry_idx = next((k for k, b in enumerate(m5) if touch_t <= b[0] < touch_end and ((b[2] <= entry) if long_ else (b[1] >= entry))), None)
    if entry_idx is None:
        out["m5_coverage"] = False
        confirm_deadline = touch_t + wait_confirm
        if (now is not None and now >= confirm_deadline) or (path and path[-1][0] >= confirm_deadline):
            return finish("sem_m5", _iso(confirm_deadline), "sem dados M5 na chegada à zona")
        return done()
    out["m5_coverage"] = True
    confirm_deadline = m5[entry_idx][0] + wait_confirm
    window_start = max(0, entry_idx - 40)
    swings = engine.find_swings([{"time": _iso(b[0]), "open": b[3], "high": b[1], "low": b[2], "close": b[3]} for b in m5[window_start:]], 2, 2)
    for s in swings:
        s["index"] += window_start
        s["confirmed_index"] += window_start
    ext: Optional[float] = None
    ext_idx = entry_idx
    for j in range(entry_idx, len(m5)):
        t, hi, lo, close, minutes = m5[j]
        closed_at = _iso(t + timedelta(minutes=minutes))
        if t >= confirm_deadline:
            return finish("expirada", _iso(confirm_deadline), f"sem confirmação no M5 em {_fmt_td(wait_confirm)}")
        if (long_ and close < stop) or ((not long_) and close > stop):
            return finish("invalidada", closed_at, "M5 fechou além do stop antes da confirmação")
        if (long_ and hi >= target) or ((not long_) and lo <= target):
            return finish("expirada", closed_at, "alvo atingido sem confirmação no M5")
        if ext is None or (long_ and lo < ext) or ((not long_) and hi > ext):
            ext, ext_idx = (lo if long_ else hi), j
            continue
        level = _confirmation_level(m5, swings, ext_idx, entry_idx, j, long_)
        if level is None or not ((long_ and close > level) or ((not long_) and close < level)):
            continue
        risk = abs(close - stop)
        if risk <= 0:
            return finish("descartada", closed_at, "confirmação sem risco mensurável")
        r = abs(target - close) / risk
        out["confirmation"] = {"at": closed_at, "price": close, "level": level, "extreme": ext, "rr": round(r, 2)}
        if r < min_rr_confirmed:
            return finish("descartada", closed_at, f"só {r:.2f}R até o alvo depois da confirmação")
        out["state"] = "confirmada"
        side = "acima" if long_ else "abaixo"
        digits = idea.get("digits")
        events.append({"state": "confirmada", "at": closed_at,
                       "text": f"M5 fechou {side} de {fmt_price(level, digits)}: entrada {fmt_price(close, digits)}, {r:.2f}R até o alvo"})
        trade = _run_trade(_merge(m5, tf_series, t + timedelta(minutes=minutes)), 0, close, stop, target, hold, long_, target_on_first_bar=True)
        trade["confirmed_at"] = closed_at
        out["trade"] = trade
        if trade["status"] in TRADE_STATES:
            out.update(outcome=trade["status"], result_r=trade["r"])
            return finish(trade["status"], trade["at"], _trade_text(trade["status"], trade["r"], levels.get("target_name")))
        return done()
    if now is not None and now >= confirm_deadline:
        return finish("expirada", _iso(confirm_deadline), f"sem confirmação no M5 em {_fmt_td(wait_confirm)}")
    return done()


def _resume_confirmed(idea: dict[str, Any], out: dict[str, Any], tf_series: list[Bar], m5: list[Bar], stop: float, target: float,
                      hold: timedelta, long_: bool) -> None:
    """The bars no longer reproduce a published confirmation: keep it and follow the trade from it."""
    conf = idea["confirmation"]
    since = _dt(conf.get("at"))
    for key in LIFECYCLE_KEYS:
        out[key] = idea.get(key)
    out["events"] = [e for e in idea.get("events", []) if e.get("state") in ACTIVE_STATES]
    out["state"], out["state_reason"], out["outcome"], out["result_r"], out["resolved_at"] = "confirmada", None, None, None, None
    for key in LIMIT_KEYS:
        if not out.get(key) and idea.get(key):
            out[key] = idea.get(key)
    if since is None:
        return
    trade = _run_trade(_merge(m5, tf_series, since), 0, float(conf["price"]), stop, target, hold, long_, target_on_first_bar=True)
    trade["confirmed_at"] = conf.get("at")
    out["trade"] = trade
    if trade["status"] in TRADE_STATES:
        text = _trade_text(trade["status"], trade["r"], (idea.get("levels") or {}).get("target_name"))
        out.update(state=trade["status"], state_reason=text, resolved_at=trade["at"], outcome=trade["status"], result_r=trade["r"])
        out["events"].append({"state": trade["status"], "at": trade["at"], "text": text})


def apply(idea: dict[str, Any], lifecycle: dict[str, Any]) -> list[dict[str, Any]]:
    """Merge a lifecycle result into ``idea`` and return the events that are new.

    A final state is sticky: later evaluations of a resolved idea only complete the shadow
    limit trade, so a revised bar history never rewrites a published outcome.
    """
    final = idea.get("state") in FINAL_STATES
    limit_final = idea.get("limit_outcome") in TRADE_STATES
    seen = {(e.get("state"), e.get("at")) for e in idea.get("events", [])}
    new = [] if final else [e for e in lifecycle["events"] if (e.get("state"), e.get("at")) not in seen]
    if not final:
        for key in LIFECYCLE_KEYS:
            idea[key] = lifecycle.get(key)
    if not limit_final:
        for key in LIMIT_KEYS:
            idea[key] = lifecycle.get(key)
    limit_open = (idea.get("limit_trade") or {}).get("status") == "open"
    idea["tracking"] = bool(lifecycle.get("tracking")) and (idea.get("state") in ACTIVE_STATES or limit_open)
    return new


# --------------------------------------------------------------------- statistics
def wilson(k: int, n: int, z: float = 1.96) -> Optional[tuple[float, float]]:
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (centre - spread) / denom), min(1.0, (centre + spread) / denom))


def outcome_stats(ideas: list[dict[str, Any]], kind: str = "m5") -> dict[str, Any]:
    """Win rate (target before stop) with a Wilson interval and mean R. Timeouts count in R only."""
    outcome_key, r_key, trade_key = ("outcome", "result_r", "trade") if kind == "m5" else ("limit_outcome", "limit_r", "limit_trade")
    resolved = [i for i in ideas if i.get(outcome_key) in TRADE_STATES and i.get(r_key) is not None]
    wins = sum(1 for i in resolved if i[outcome_key] == "alvo")
    losses = sum(1 for i in resolved if i[outcome_key] == "stop")
    timeouts = sum(1 for i in resolved if i[outcome_key] == "tempo")
    decided = wins + losses
    rs = [float(i[r_key]) for i in resolved]
    rr = [float((i.get(trade_key) or {}).get("rr") or 0.0) for i in resolved]
    ci = wilson(wins, decided)
    mean_rr = sum(rr) / len(rr) if rr else 0.0
    return {
        "n": len(resolved), "wins": wins, "losses": losses, "timeouts": timeouts,
        "win_rate": round(wins / decided, 4) if decided else None,
        "ci95": [round(ci[0], 4), round(ci[1], 4)] if ci else None,
        "exp_r": round(sum(rs) / len(rs), 3) if rs else None,
        "total_r": round(sum(rs), 2) if rs else 0.0,
        "avg_rr": round(mean_rr, 2) if rr else None,
        "breakeven_win_rate": round(1 / (1 + mean_rr), 4) if mean_rr > 0 else None,
    }
