"""Alert feed protection rules over resolved ideas.

Four freqtrade-style protections applied to the *idea* store (read-only SELECT):
CooldownPeriod, StoplossGuard, MaxDrawdown, LowProfitPairs. Nothing here ever
calls the broker or modifies trades — only suppresses emitted alerts.

Outcome vocabulary (services.ict.reports.RESOLVED_STATES):
  "alvo"  = target hit  → win   (result_r > 0)
  "stop"  = stop lost   → loss  (result_r < 0)
  "tempo" = time out    → neutral
  "cancelada" = cancelled → neutral
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

import config
from services.storage.sqlite_store import SQLiteStore

UTC = timezone.utc

TIMEFRAME_SECONDS = {"M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400, "D1": 86400}

RULE_COOLDOWN = "cooldown"
RULE_STOPLOSS = "stoploss_guard"
RULE_DRAWDOWN = "max_drawdown"
RULE_LOWPROFIT = "low_profit_pairs"
RULE_DRIFT = "drift"

_LOSS = "stop"
_WIN = "alvo"


def parse_ts(value: Any) -> float:
    """Parse an ISO timestamp string to a Unix timestamp (UTC).

    Worker-written times are naive **server** time (broker offset, e.g. UTC+2):
    attach the configured offset so age math is correct regardless of the
    machine's local zone. Aware timestamps are used as-is.
    """
    if value is None:
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return 0.0
    if dt.tzinfo is None:
        offset_hours = float(getattr(config, "MT5_SERVER_UTC_OFFSET_HOURS", 0.0) or 0.0)
        dt = dt.replace(tzinfo=timezone(timedelta(hours=offset_hours)))
    return dt.timestamp()


# Backwards-compatible alias (the private name is used by services.ict.performance).
_parse_ts = parse_ts


class ProtectionManager:
    """Recomputes muted (symbol+timeframe) state from the ict_ideas table.

    Mute decisions are rebuilt on every call to ``refresh()`` and are therefore
    persistent across worker restarts: the state is derived from the database,
    never from an in-memory cache.
    """

    def __init__(self, store: SQLiteStore):
        self.store = store
        self._muted: dict[tuple[str, str], dict[str, Any]] = {}
        self._global_mute: bool = False
        self._global_reason: str | None = None

    # ---------------------------------------------------------------- main
    def refresh(self) -> None:
        """Rebuild mute decisions from every resolved idea in the database."""
        if not config.ICT_PROT_ENABLED:
            self._muted.clear()
            self._global_mute = False
            self._global_reason = None
            return

        ideas = [
            i for i in self.store.ideas_for_training(sources=("live",))
            if i.get("resolved_at")
        ]
        ideas.sort(key=lambda i: _parse_ts(i.get("resolved_at")))

        self._muted = {}
        self._apply_cooldown(ideas)
        self._apply_stoploss_guard(ideas)
        self._apply_lowprofit_pairs(ideas)
        self._apply_drift(ideas)
        self._global_mute, self._global_reason = self._apply_max_drawdown(ideas)

    def is_muted(self, canonical_symbol: str, timeframe: str) -> bool:
        return self._global_mute or (canonical_symbol, timeframe) in self._muted

    def reset(self) -> None:
        """Drop every mute decision (fail-open).

        Called by the worker when a refresh fails: unknown protection state must
        not keep suppressing alerts indefinitely (stale-mute finding #15).
        """
        self._muted.clear()
        self._global_mute = False
        self._global_reason = None

    def status(self) -> dict[str, Any]:
        return {
            "global_mute": self._global_mute,
            "global_reason": self._global_reason,
            "muted": list(self._muted.values()),
        }

    # ----------------------------------------------------------- cooldown
    def _apply_cooldown(self, ideas: list[dict]) -> None:
        """Mute a (symbol, tf) for N bars after a losing idea resolves.

        The mute expires automatically once ``ICT_PROT_COOLDOWN_BARS`` bars of
        the idea's timeframe have elapsed since ``resolved_at``.
        """
        now = datetime.now(tz=UTC).timestamp()
        for i in ideas:
            if i.get("outcome") != _LOSS:
                continue
            canon, tf = i.get("canonical_symbol"), i.get("timeframe")
            if not canon or not tf or tf not in TIMEFRAME_SECONDS:
                continue
            until = _parse_ts(i["resolved_at"]) + config.ICT_PROT_COOLDOWN_BARS * TIMEFRAME_SECONDS[tf]
            if until <= now:
                continue  # cooldown period already elapsed
            key = (canon, tf)
            entry = self._muted.setdefault(key, {"symbol": canon, "timeframe": tf, "rules": [], "until": None})
            if RULE_COOLDOWN not in entry["rules"]:
                entry["rules"].append(RULE_COOLDOWN)
            existing = entry["until"]
            if existing is None or until > existing:
                entry["until"] = until

    # ---------------------------------------------------- stoploss guard
    def _apply_stoploss_guard(self, ideas: list[dict]) -> None:
        """Mute a (symbol, tf) once N stoploss outcomes land within the window.

        The window is ``ICT_PROT_STOPLOSS_WINDOW_BARS`` M15-equivalent bars.
        The mute persists until the history slides (i.e. it does not auto-expire
        based on wall clock — it clears when new wins accumulate).
        A configured threshold of 0 disables the rule.
        """
        threshold = config.ICT_PROT_STOPLOSS_MAX_STOPS
        if threshold <= 0:
            return
        window_sec = config.ICT_PROT_STOPLOSS_WINDOW_BARS * TIMEFRAME_SECONDS["M15"]
        now = datetime.now(tz=UTC).timestamp()
        counts: dict[tuple[str, str], int] = {}
        for i in ideas:
            if i.get("outcome") != _LOSS or not i.get("resolved_at"):
                continue
            canon, tf = i.get("canonical_symbol"), i.get("timeframe")
            if not canon or not tf or tf not in TIMEFRAME_SECONDS:
                continue
            ts = _parse_ts(i["resolved_at"])
            if now - ts > window_sec:
                continue
            key = (canon, tf)
            counts[key] = counts.get(key, 0) + 1
        for key, n in counts.items():
            if n >= threshold:
                canon, tf = key
                entry = self._muted.setdefault(key, {"symbol": canon, "timeframe": tf, "rules": [], "until": None})
                if RULE_STOPLOSS not in entry["rules"]:
                    entry["rules"].append(RULE_STOPLOSS)

    # ------------------------------------------------------- low profit
    def _apply_lowprofit_pairs(self, ideas: list[dict]) -> None:
        """Mute a (symbol, tf) when mean result_r < threshold over min ideas.

        A configured minimum of 0 disables the rule.
        """
        min_ideas = config.ICT_PROT_LOWPROFIT_MIN_IDEAS
        if min_ideas <= 0:
            return
        min_er = config.ICT_PROT_LOWPROFIT_MIN_ER
        groups: dict[tuple[str, str], list[float]] = {}
        for i in ideas:
            canon, tf = i.get("canonical_symbol"), i.get("timeframe")
            if not canon or not tf or tf not in TIMEFRAME_SECONDS:
                continue
            rr = i.get("result_r")
            if rr is None:
                continue
            groups.setdefault((canon, tf), []).append(float(rr))
        for key, rrs in groups.items():
            if len(rrs) < min_ideas:
                continue
            mean_rr = sum(rrs) / len(rrs)
            if mean_rr < min_er:
                canon, tf = key
                entry = self._muted.setdefault(key, {"symbol": canon, "timeframe": tf, "rules": [], "until": None})
                if RULE_LOWPROFIT not in entry["rules"]:
                    entry["rules"].append(RULE_LOWPROFIT)

    # ------------------------------------------------------- drift kill
    def _apply_drift(self, ideas: list[dict]) -> None:
        """Kill por drift live vs baseline (Fase 4, opt-in).

        `ICT_PROT_DRIFT_ENABLED=false` (default) = diagnóstico apenas: o
        relatório segue disponível em `services.ict.drift`/`GET /api/ict/drift`,
        nenhum mute é aplicado. Habilitado, (símbolo, TF) com E[R] recente
        negativo por evidência (ver `drift.should_kill`) é mutado.
        """
        if not getattr(config, "ICT_PROT_DRIFT_ENABLED", False):
            return
        from services.ict import drift as drift_mod
        report = drift_mod.drift_report(
            ideas, recent_n=int(getattr(config, "ICT_PROT_DRIFT_RECENT_N", 20)),
            min_n=int(getattr(config, "ICT_PROT_DRIFT_MIN_N", 30)))
        for row in report["kill_candidates"]:
            canon, tf = row["symbol"], row["timeframe"]
            if tf not in TIMEFRAME_SECONDS:
                continue
            entry = self._muted.setdefault((canon, tf), {"symbol": canon, "timeframe": tf, "rules": [], "until": None})
            if RULE_DRIFT not in entry["rules"]:
                entry["rules"].append(RULE_DRIFT)

    # ------------------------------------------------------- max drawdown
    def _apply_max_drawdown(self, ideas: list[dict]) -> tuple[bool, str | None]:
        """Global risk-off while the trailing N resolved ideas are all losses.

        Clears automatically when the window slides past the old losses (i.e.
        any new win or non-loss in the last N ideas resets the global mute).
        A configured N of 0 disables the rule (never a vacuous global mute).
        """
        n = config.ICT_PROT_DRAWDOWN_MAX_CONSECUTIVE_LOSSES
        if n <= 0 or len(ideas) < n:
            return False, None
        tail = ideas[-n:]
        if all(i.get("outcome") == _LOSS for i in tail):
            return True, f"{n} consecutive losses in the last {n} resolved ideas"
        return False, None
