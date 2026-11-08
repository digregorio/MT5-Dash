# DEMA Supertrend Board Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Add a **DST Board** UI listing all watchlist symbols with their live DEMA Supertrend signal/state, and a per-asset chart overlay — mirroring the ICT Alerts board layout.

**Architecture:**
1. **Worker persists snapshot** (Task 1): in `alert_worker._dema_supertrend_alerts()`, after computing `latest_signal(bars)` per asset, write a compact per-asset snapshot to kv `dst_board_state` (keyed by symbol: tf, time, close, trend, above_dema, dema, supertrend_line, entry_armed, flipped_on_last_bar, plan). One kv write per cycle (~60s).
2. **API route** (Task 2): `GET /api/dema-supertrend/board` reads the snapshot kv + tracker snapshot (`dst_trades_state`) and returns one record per watchlist asset with its signal + open trade (if any) + stats.
3. **Frontend** (Task 3): new `DSTBoard` component in `Strategies.jsx` (top section): grouped list (Armados / Em operacao / Sem gatilho / Encerradas), search filter, click-to-select asset; detail pane shows a chart with DEMA 200 + Supertrend(12,3) overlay via lightweight-charts (existing dependency, used by IctChart), bars from a new chart route.
4. **Chart route** (Task 4): `GET /api/dema-supertrend/chart?symbol&timeframe&count` returns closed bars + DEMA line + Supertrend line values computed from the cached bars (reuses `dema()` / `supertrend()` from `dema_supertrend_indicators.py`).

**Tech Stack:** Python 3.14, FastAPI, SQLite kv, React (Vite), lightweight-charts.

## Global Constraints
- Worker keeps its 1/60s throttle; snapshot write is a single kv set at the end of the cycle.
- Missing/short bars for an asset must NOT break the cycle: that asset is simply omitted from the snapshot.
- `DST_ALERT_SYMBOLS` (config.py:104-107) is the authoritative watchlist; board shows exactly those symbols.
- No new frontend dependencies.
- The risk gate (`DST_DREX_RISK_GATE`) and alert flow are untouched.

## Review Focus
1. Asset with <210 bars cached: omitted from board, no 500 (Task 1 + Task 2 tests).
2. Worker crash mid-cycle: last good snapshot remains (kv write only after full loop) (Task 2 test: stale snapshot still serves).
3. Asset with open trade but signal not ready: still listed under Em operacao with trade info (Task 2 test).
4. Board must not block on network: reads only SQLite (Task 2 test: no bridge call).
5. Chart for a symbol with insufficient bars: returns a clear `ready:false` payload, not an exception (Task 4 test).

---

### Task 1: Worker persists per-asset signal snapshot

**Files:**
- Modify: `services/ict/alert_worker.py` (`_dema_supertrend_alerts`, ~:659-700)
- Test: `tests/test_dema_supertrend_board.py` (new)

**Interfaces:**
- Consumes: `latest_signal(bars)` from `services.dema_supertrend_indicators`; `self.store` (SQLiteStore with `set_value/get_value`).
- Produces: kv key `dst_board_state` with shape:
  ```python
  {"updated_at": iso_utc, "timeframe": "M15",
   "symbols": {"XAUUSD": {"time": str, "close": float, "trend": int, "above_dema": bool,
                            "dema": float, "supertrend_line": float, "entry_armed": bool,
                            "flipped_on_last_bar": bool, "plan": {"side": str, "stop": float, "exit": str}}}}
  ```

- [ ] **Step 1: Write the failing test** — extract the snapshot-building into a module-level helper in alert_worker so it is unit-testable without instantiating the worker:
  `build_dst_board_snapshot(timeframe: str, records: dict[str, dict]) -> dict` where `records` maps symbol -> raw `latest_signal` output; it must drop non-ready records and return the documented shape with `updated_at`.

  ```python
  def test_build_dst_board_snapshot_drops_not_ready():
      from services.ict.alert_worker import build_dst_board_snapshot
      out = build_dst_board_snapshot("M15", {
          "A": {"ready": True, "time": "t1", "close": 1.0, "trend": 1, "above_dema": True,
                "dema": 0.9, "supertrend_line": 0.8, "entry_armed": True,
                "flipped_on_last_bar": True, "plan": {"side": "long", "stop": 0.8, "exit": "x"}},
          "B": {"ready": False},
      })
      assert "A" in out["symbols"] and "B" not in out["symbols"]
      assert out["timeframe"] == "M15" and out["updated_at"]
  ```

- [ ] **Step 2: Run to verify FAIL** (`py -3.14 -m pytest tests/test_dema_supertrend_board.py -q`).
- [ ] **Step 3: Implement** the helper in `services/ict/alert_worker.py` and call it at the end of `_dema_supertrend_alerts()` (collect `records` during the loop; single `self.store.set_value("dst_board_state", build_dst_board_snapshot(tf, records))` after the loop, inside the existing try/except so it never kills the loop).
- [ ] **Step 4: Run to verify PASS**.
- [ ] **Step 5: Commit** `git add services/ict/alert_worker.py tests/test_dema_supertrend_board.py && git commit -m "feat: DST worker persists per-asset signal snapshot for the board"`.

---

### Task 2: Board API route

**Files:**
- Modify: `api/main.py` (new route near the existing DST routes, ~:804)
- Test: `tests/test_dema_supertrend_board.py`

**Interfaces:**
- Consumes: `storage.sql.get_value("dst_board_state", {})`, `DemaSupertrendTracker(storage.sql).snapshot()` (open/recent/stats/ranking).
- Produces: `GET /api/dema-supertrend/board` ->
  ```python
  {"updated_at": str|None, "timeframe": str, "symbols": [ {sym record..., "open_trade": dict|None} ],
   "stats": {...overall...}, "recent": [last 10 closed trades]}
  ```

- [ ] **Step 1: Write the failing test** using the existing `TestClient(main.app)` pattern (see `tests/test_ict_api.py` fixture): seed kv with a snapshot + a tracker state having one open trade and two closed trades; assert the route merges `open_trade` into the matching symbol record and returns stats/recent. Also test: empty store -> 200 with `symbols: []` and `updated_at: None`.

  ```python
  def test_board_merges_snapshot_with_ledger(client):
      api, store = client
      store.set_value("dst_board_state", {"updated_at": "u", "timeframe": "M15",
          "symbols": {"XAUUSD": {"time": "t", "close": 1.0, "trend": 1, "above_dema": True,
                                  "dema": 0.9, "supertrend_line": 0.8, "entry_armed": True,
                                  "flipped_on_last_bar": True,
                                  "plan": {"side": "long", "stop": 0.8, "exit": "x"}}}})
      body = api.get("/api/dema-supertrend/board").json()
      assert body["timeframe"] == "M15"
      assert body["symbols"][0]["symbol"] == "XAUUSD"
      assert body["symbols"][0]["open_trade"] is None

  def test_board_empty_store_is_ok(client):
      api, store = client
      body = api.get("/api/dema-supertrend/board").json()
      assert body["symbols"] == [] and body["updated_at"] is None
  ```

  (The fixture must monkeypatch `main.storage` with a `SimpleNamespace(sql=SQLiteStore(tmp))` — copy from `test_ict_api.py`.)

- [ ] **Step 2: Run to verify FAIL**.
- [ ] **Step 3: Implement** the route in `api/main.py` right after `dst_ledger`:
  `def dst_board():` — read snapshot kv; build `open_by_symbol = {t["symbol"]: t for t in ledger["open"]}`; return the documented shape. No network/bridge access.
- [ ] **Step 4: Run to verify PASS**.
- [ ] **Step 5: Commit** `git add api/main.py tests/test_dema_supertrend_board.py && git commit -m "feat: GET /api/dema-supertrend/board (watchlist signals + open trades)"`.

---

### Task 3: Chart API route (DEMA + Supertrend series)

**Files:**
- Modify: `api/main.py` (new route after `dst_board`)
- Test: `tests/test_dema_supertrend_board.py`

**Interfaces:**
- Consumes: `_dst_bars(symbol, timeframe, limit)` (existing helper), `dst_ind.dema(closes, length)`, `dst_ind.supertrend(bars, period, multiplier)`.
- Produces: `GET /api/dema-supertrend/chart?symbol&timeframe&count&dema_length&atr_period&atr_multiplier` ->
  ```python
  {"symbol": str, "timeframe": str, "bars": [{"time": str, "open": f, "high": f, "low": f, "close": f}],
   "dema": [{"time": str, "value": f|null}], "supertrend": [{"time": str, "value": f|null, "trend": int}]}
  ```
  Returns `{"ready": False, "reason": "barras insuficientes"}` (HTTP 200) when fewer than ~dema_length bars are cached (mirrors Review Focus item 5).

- [ ] **Step 1: Write the failing test**: seed bars via `store.upsert_bars` (pattern in `test_ict_api.py` — helper `m5_rows`); assert 200 + `ready: True` + series lengths match bars; assert insufficient bars -> 200 with `ready: False`.
- [ ] **Step 2: Run to verify FAIL**.
- [ ] **Step 3: Implement** the route: compute `d = dema(closes, dema_length)`, `st = supertrend(bars, atr_period, atr_multiplier)`; serialize `SupertrendPoint` fields (`.line`, `.trend`) into dicts; align by bar index/time.
- [ ] **Step 4: Run to verify PASS**.
- [ ] **Step 5: Commit** `git add api/main.py tests/test_dema_supertrend_board.py && git commit -m "feat: GET /api/dema-supertrend/chart (bars + DEMA + Supertrend series)"`.

---

### Task 4: Frontend DSTBoard (list + chart, Strategies.jsx top)

**Files:**
- Create: `src/dst/DstChart.jsx` — lightweight-charts candlesticks + DEMA line + Supertrend line (green/red by trend) for one symbol; fetches `/api/dema-supertrend/chart` on mount/symbol change; no overlays beyond the two indicator lines.
- Modify: `src/pages/Strategies.jsx` — new `DSTBoard` section rendered ABOVE the existing "Console ao vivo" panel:
  - Polls `GET /api/dema-supertrend/board` every 30s (same pattern as `LiveLedger`).
  - Groups: `Armados agora` (entry_armed), `Em operacao` (has open_trade), `Sem gatilho` (ready, not armed, no open trade); each row: symbol, direction badge (plan.side), trend badge (above/below DEMA), supertrend line value, open-trade R if any.
  - Text search filter (substring on symbol) + direction filter (tudo/compra/venda).
  - Click row -> selects symbol (fills the existing `symbol` state so "Avaliar agora"/Backtest also target it) and shows `DstChart` in the board's right column (2-col layout, ICT-style).
  - "Encerradas (ultimos dias)" collapsible list from `body.recent` (same idea as IctAlerts closed group).
- Validation: `npm run build` must pass (no JS test infra in the repo).

- [ ] **Step 1: Implement** `DstChart.jsx` + `DSTBoard` and wire into `Strategies.jsx` (keep the existing console/backtest/ledger below, unchanged).
- [ ] **Step 2: `npm run build`** must pass.
- [ ] **Step 3: Commit** `git add src/dst/DstChart.jsx src/pages/Strategies.jsx && git commit -m "feat: DST board UI — grouped watchlist list with per-asset DEMA/Supertrend chart"`.

---

### Task 5: Full validation + push

- [ ] **Step 1:** `py -3.14 -m pytest -q` (all green, expected ~405+ tests).
- [ ] **Step 2:** `npm run build`.
- [ ] **Step 3:** `git push origin feature/drex-integration-and-fixes`.
