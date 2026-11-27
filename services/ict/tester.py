"""Tester automático (Fase 4): replay causal em ciclo.

O `backfill.replay_symbol` já é causal e puro; este módulo só agenda: um
símbolo por ciclo (round-robin pelo menos-recentemente-executado), publica o
relatório em `kv.ict_tester_report` e re-treinna via `train_models`. Tudo
opt-in (`ICT_AUTO_BACKFILL_ENABLED=false` por padrão) — o CLI de backfill
continua sendo o caminho manual.

Nunca toca MT5: lê só `ict_bars` do SQLite.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable


def due_symbols(store: Any, symbols: list[str], *, interval_hours: float,
                now_iso: str | None = None) -> list[str]:
    """Símbolos cujo último replay excede o intervalo (o menos recente primeiro)."""
    state = store.get_value("ict_tester_state", {}) or {}
    last_runs: dict[str, str] = state.get("last_runs", {}) if isinstance(state, dict) else {}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    due = []
    for sym in symbols:
        last = last_runs.get(sym)
        if not last:
            due.append((sym, None))
            continue
        try:
            when = datetime.fromisoformat(str(last)).replace(tzinfo=None)
        except ValueError:
            due.append((sym, None))
            continue
        age_h = (now - when).total_seconds() / 3600.0
        if age_h >= interval_hours:
            due.append((sym, last))
    due.sort(key=lambda item: item[1] or "")
    return [sym for sym, _ in due]


def run_cycle(store: Any, *, symbols: list[str] | None = None,
              replay: Callable | None = None,
              retrain: Callable | None = None,
              interval_hours: float = 24.0) -> dict[str, Any]:
    """Roda no máximo UM replay (evita travar o worker). Retorna o relatório."""
    if symbols is None:
        symbols = store.bar_symbols("M15")
    due = due_symbols(store, list(symbols), interval_hours=interval_hours)
    report: dict[str, Any] = {"generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "replayed": None, "due": len(due), "ideas": 0, "error": None}
    if not due:
        store.set_value("ict_tester_report", report)
        return report
    symbol = due[0]
    try:
        if replay is None:
            from services.ict import backfill
            import config
            bars_by_tf = {tf: store.list_bars(symbol, tf, limit=100000)
                          for tf in config.ICT_TIMEFRAMES}
            bars_by_tf = {tf: b for tf, b in bars_by_tf.items() if b}
            m5 = store.list_bars(symbol, "M5", limit=100000)
            result = backfill.replay_symbol(symbol, bars_by_tf, m5)
        else:
            result = replay(symbol)
        result = (result or {}) if isinstance(result, dict) else {}
        ideas = result.get("ideas", [])
        # P1-08: never wipe replay before validation succeeds.
        if result.get("error") is not None:
            raise ValueError(f"replay error: {result.get('error')}")
        if not isinstance(ideas, list):
            raise ValueError(f"replay ideas expected list, got {type(ideas).__name__}")
        if not ideas:
            report["error"] = "replay produced no ideas (kept previous replay)"
            store.set_value("ict_tester_report", report)
            return report
        # Validate upsert can succeed BEFORE deleting: test-write then swap.
        try:
            store.upsert_ideas(list(ideas))
        except Exception:
            raise
        # Upsert replaced overlapping ids; drop stale replay ids for this symbol.
        try:
            keep = {str(i.get("idea_id")) for i in ideas}
            for row in store.list_ideas(source="replay", symbol=symbol, limit=100000):
                if str(row.get("idea_id")) not in keep:
                    store._write("DELETE FROM ict_ideas WHERE idea_id=?", (row.get("idea_id"),))
        except Exception:
            pass
        report_preserved = True
        ideas = list(ideas)
        state = store.get_value("ict_tester_state", {}) or {}
        last_runs = dict(state.get("last_runs", {}) if isinstance(state, dict) else {})
        last_runs[symbol] = report["generated_at"]
        store.set_value("ict_tester_state", {"last_runs": last_runs, "updated_at": report["generated_at"]})
        report["replayed"] = symbol
        report["ideas"] = len(list(ideas))
        if retrain is not None:
            retrain(store)
        elif callable(getattr(store, "get_value", None)):
            from services.ict.alert_worker import train_models
            models = train_models(store)
            report["calibration"] = {kind: {"n": m.get("n"), "ship": m.get("ship")}
                                     for kind, m in (models or {}).items()}
    except Exception as exc:  # noqa: BLE001 - tester nunca quebra o worker
        report["error"] = str(exc)[:200]
    store.set_value("ict_tester_report", report)
    return report
