# Dynamic Pairlist — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans (inline). Checkbox steps.

**Goal:** Replace the hand-mapped universe slice with config-driven filters (volume, volatility, spread, range stability) that decide which mapped symbols deserve alerts.

**Architecture:** New pure module `services/ict/pairlist.py`: per-symbol metrics from cached bars + last tick, four individually toggleable filters, ranked selection capped at `ICT_PAIRLIST_MAX_SYMBOLS`. `alert_worker.refresh_universe` applies it after mapping (metrics need broker bars/ticks); any failure falls back to the previous universe slice (log warning). Opt-in via `ICT_PAIRLIST_ENABLED` (default false — existing behavior untouched).

**Tech Stack:** Python 3.14, existing `engine.atr`, `store.list_bars`, `ict_last_prices` kv.

**Spec:** Roadmap Phase 5. Done-when: filtered universe keeps good symbols / drops bad ones by metrics; disabling filters reproduces the old slice.

## Global Constraints
- Pure functions; no MT5 access; store reads only (SELECT).
- Fallback fail-open: filter error or empty result → previous universe.
- Watchlist symbols always kept (operator's explicit choice).

## Review Focus
- **Cold start:** no cached bars for a symbol → symbol cannot be scored → kept (fail-open), never silently dropped.
- **Cap semantics:** ranking order is deterministic (metrics tuple), cap keeps the best N.
- **Disable reproduces the slice:** `ICT_PAIRLIST_ENABLED=false` ⇒ output === old `contracts.universe()[:ICT_UNIVERSE_LIMIT]`.

---

### Task 1: Metrics + filters (pure)
**Files:** Create `services/ict/pairlist.py`; Test `tests/test_ict_pairlist.py`.
**Interfaces (produces):**
```python
def metrics(symbol: str, bars: list[dict], tick: Optional[dict]) -> dict:
    # {"symbol", "bars": n, "avg_volume", "atr_pct", "spread_pct", "range_stability"} (None where unknown)
def select(candidates: list[str], metrics_by_symbol: dict[str, dict], *,
           enabled: bool, max_symbols: int, watchlist: set[str],
           min_avg_volume: float, atr_pct_band: tuple[float, float],
           max_spread_pct: float, min_range_stability: float) -> list[str]:
```
- [ ] Step 1 failing tests: `test_metrics_from_bars_and_tick` (known bars → atr_pct, avg_volume, spread_pct from tick bid/ask, range_stability ∈ [0,1]); `test_metrics_empty_bars_all_none`; `test_select_disabled_returns_candidates_unchanged`; `test_select_filters_and_ranks_by_quality` (bad volume/vol/spread/stability dropped, rest ranked best-first, capped); `test_select_keeps_watchlist_and_unscorable` (no-bars symbol + watchlist always kept); `test_select_cap_keeps_best` (3 good symbols, cap 2 → best 2 first).
- [ ] Step 2 RED (ModuleNotFoundError). Step 3 implement. Step 4 GREEN. Step 5 commit `feat(ict): pairlist filters over cached bars`.

### Task 2: Worker wiring with fallback
**Files:** Modify `config.py` (+ `.env.example`): `ICT_PAIRLIST_ENABLED` (false), `ICT_PAIRLIST_MAX_SYMBOLS`, `ICT_PAIRLIST_MIN_AVG_VOLUME`, `ICT_PAIRLIST_ATR_PCT_MIN/MAX`, `ICT_PAIRLIST_MAX_SPREAD_PCT`, `ICT_PAIRLIST_MIN_RANGE_STABILITY`, `ICT_PAIRLIST_BARS` (lookback, default 200). Modify `services/ict/alert_worker.py` `refresh_universe`: after `self.symbols` built, if enabled → `pairlist.select(...)` from cached bars/ticks; failure → log warning, keep old slice. Modify tests (extend `tests/test_ict_alert_worker.py` or new).
- [ ] Step 1 failing test: `test_refresh_universe_applies_pairlist` (monkeypatch enabled + thresholds so one mapped symbol is dropped by metrics; assert `worker.symbols` excludes it, and with filter raising → universe unchanged + error logged); `test_refresh_universe_pairlist_disabled_unchanged`.
- [ ] Step 2 RED. Step 3 implement. Step 4 GREEN (`py -3.14 -m pytest -q` full). Step 5 commit `feat(ict): pairlist gates the alert universe in the worker`.
