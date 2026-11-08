# Sweep Reversal Map + DST detail panel Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Port the Pine "Sweep Reversal Map [Herman]" engine to pure Python and render it on the DstChart; add a mechanical per-asset detail panel to the DST board.

**Architecture:** New pure module `services/sweep_reversal.py` (faithful Pine port over closed bars). `GET /api/dema-supertrend/chart` gains a `sweeps` key (developing + confirmed zones, chart TF only). `DstChart` renders zones/levels/labels via the existing `IctOverlay` primitive. `DstBoard` detail column gains a mechanical facts panel (signal, open trade with live unrealized R, asset history, console buttons).

**Tech Stack:** Python 3.14, FastAPI, React, lightweight-charts (IctOverlay primitive).

**Spec:** `docs/superpowers/specs/2026-11-08-dst-sweep-reversal-detail-design.md`

## Global Constraints

- Faithful Pine semantics: swing 5 / ATR 14 (Wilder) / min penetration 0.0 ATR / structure 3 / max confirmation 12 bars / displacement 0.2 ATR body / history 80.
- Chart TF only (M15); no HTF layers, no worker changes, no new persisted state.
- Closed bars only (no repaint).
- Detail panel is mechanical only (no Drex).

## Review Focus

1. Pivot confirmation off-by-one: candidate at `i - swing_length`, needs `swing_length` bars on BOTH sides; pivot time = bar `i - swing_length`'s time. Test in Task 1.
2. Structure level uses PREVIOUS bars only (`lowest(low, 3)[1]` = bars i-3..i-1) — no lookahead. Test in Task 1.
3. Confirmation may happen on the sweep bar itself (reclaim + break + displacement in one bar). Test in Task 1.
4. ATR warm-up: no zone logic fires before ATR is defined. Test in Task 1.
5. Chart route with insufficient bars: `sweeps` absent/empty, no 500 (existing contract). Test in Task 2.

---

### Task 1: Sweep reversal engine (pure port)

**Files:**
- Create: `services/sweep_reversal.py`
- Test: `tests/test_sweep_reversal.py`

**Interfaces:**
- Consumes: `wilder_atr(bars, length)` from `services.dema_supertrend_indicators`.
- Produces:
  `detect_sweep_reversals(bars: list[dict], *, swing_length=5, atr_length=14, min_penetration_atr=0.0, structure_length=3, max_confirmation_bars=12, min_displacement_atr=0.2, history_limit=80) -> dict`
  returning `{"developing": {"bearish": zone|None, "bullish": zone|None}, "confirmed": [zone, ...]}` where
  `zone = {"side": "bearish"|"bullish", "start_time": str, "pivot_time": str, "level": float, "extreme": float, "confirmed": bool, "confirmed_time": str|None}`

- [ ] **Step 1: Write the failing tests** — synthetic OHLC bar builders; cover: bearish sweep→reclaim→structure-break confirms (zone fields exact), same-bar confirmation, expiry drops the setup, active setup is developing with updated extreme, displacement gate blocks confirmation, no new setup while active, bullish mirror, ATR warm-up no-fire.
- [ ] **Step 2: Run to verify FAIL** (`py -3.14 -m pytest tests/test_sweep_reversal.py -q`).
- [ ] **Step 3: Implement** the state machine per side (mirroring the Pine `f_engine`): pivots update `latest_swing`; sweep starts setup (level, pivot_time, start bar/time, confirmation level from previous-bars structure, extreme); while active: extreme updates, reclaim OR-accumulates, confirmation (reclaim ∧ close beyond structure ∧ displacement) → confirmed zone; expiry (bars_since_start > max) → discard. Confirmed list capped to newest `history_limit`.
- [ ] **Step 4: Run to verify PASS.**
- [ ] **Step 5: Commit** `git commit -m "feat: sweep reversal engine (Pine port) for the DST chart"`.

---

### Task 2: Chart route serves `sweeps`

**Files:**
- Modify: `api/main.py` (`dst_chart`)
- Test: `tests/test_sweep_reversal.py` (route tests with TestClient, existing fixture pattern from `tests/test_dema_supertrend_board.py`)

**Interfaces:**
- Produces: `GET /api/dema-supertrend/chart` gains `"sweeps": {"developing": {"bearish": zone|None, "bullish": zone|None}, "confirmed": [zone, ...]}` when `ready`; absent when not ready.

- [ ] **Step 1: Write the failing test** — seed bars containing a sweep sequence; assert `body["sweeps"]["confirmed"]` contains the expected zone; and the insufficient-bars case returns no `sweeps` key (or empty) with 200.
- [ ] **Step 2: Run to verify FAIL.**
- [ ] **Step 3: Implement** — call `detect_sweep_reversals(rows)` inside `dst_chart` after the ready check; add to the payload.
- [ ] **Step 4: Run to verify PASS.**
- [ ] **Step 5: Commit** `git commit -m "feat: /api/dema-supertrend/chart serves sweep reversal zones"`.

---

### Task 3: DstChart renders sweep zones

**Files:**
- Modify: `src/dst/DstChart.jsx`

**Interfaces:**
- Consumes: `IctOverlay` from `../ict/overlay.js` (`setData(times, barSeconds, {bands, boxes, lines, labels})`); `data.sweeps` from Task 2.
- Produces: zones drawn as boxes `rgba(255,159,67,…)` (developing α .12 fill / .35 stroke; confirmed α .65 fill / .95 stroke), level lines `rgba(127,29,29,…)` (dotted developing, solid confirmed), label `×` at pivot; confirmed box extends 2 bars past `confirmed_time`, developing box ends at last bar.

- [ ] **Step 1: Implement** — attach a dedicated `IctOverlay` instance to the candle series (own ref, detach on cleanup); build shapes from `data.sweeps`; call `overlay.setData(...)` in the draw effect.
- [ ] **Step 2: `npm run build` must pass.**
- [ ] **Step 3: Commit** `git commit -m "feat: DstChart draws sweep reversal zones (boxes, level, pivot marker)"`.

---

### Task 4: Mechanical detail panel in DstBoard

**Files:**
- Modify: `src/pages/Strategies.jsx`

**Interfaces:**
- Consumes: board record `sel` (signal + open_trade), `board.recent` (closed trades), console `evaluate`/`backtest` (refactored to accept an explicit symbol).
- Produces: `DstDetail` rendered under `DstChart` in the detail column: facts (price, DEMA above/below, Supertrend trend, armed, plan), open trade with live unrealized R (long `(close-entry)/(entry-stop)`, short `(entry-close)/(stop-entry)`), asset history stats (closed trades, win rate, total R from `board.recent` filtered by symbol), table of the symbol's recent closed trades, buttons "Avaliar agora" / "Backtest" that drive the console.

- [ ] **Step 1: Implement** — refactor `evaluate`/`backtest` to take an optional symbol; add `DstDetail`; wire buttons.
- [ ] **Step 2: `npm run build` must pass.**
- [ ] **Step 3: Commit** `git commit -m "feat: DST board per-asset mechanical detail panel"`.

---

### Task 5: Full validation + push

- [ ] **Step 1:** `py -3.14 -m pytest -q` all green.
- [ ] **Step 2:** `npm run build`.
- [ ] **Step 3:** commit design/plan docs and `git push origin feature/drex-integration-and-fixes`.
