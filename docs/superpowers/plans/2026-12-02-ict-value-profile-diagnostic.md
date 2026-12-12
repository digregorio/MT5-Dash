# ICT Value Profile Diagnostic Phase A Implementation Plan

> **Reconciliação (2026-12-10):** `implemented_offline`. Checkboxes e contagens originais são transcrição; a divergência 1403×1406/revisão foi reconciliada na evidência forense. Aceite continua pendente apesar dos runs; ver `docs/STATUS.md`.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a resumable, read-only diagnostic of previous-session POC/VAH/VAL over the existing ICT ideas, with persisted statistical evidence and visible progress/visual inspection in the dashboard.

**Architecture:** Add a pure profile calculator and causal observation builder, store immutable runs/profiles/observations in SQLite, and process queued runs in bounded chunks inside the existing ICT worker. The API only enqueues and reads artifacts; a focused React panel polls the persisted report, while the existing chart optionally renders the historical value area.

**Tech Stack:** Python 3.14 standard library + NumPy already used by the project, SQLite, FastAPI, React 19, Vite 8, lightweight-charts, Node test runner, the existing synthetic Chromium smoke script.

**Spec:** `docs/superpowers/specs/2026-12-02-ict-value-profile-diagnostic-design.md`

## Global Constraints

- Phase A is observational: no new pools, targets, scores, gates, notifications, calibration features, orders or MT5 calls.
- Preserve `ict_ideas`, setups and current replay/models; tests use temporary SQLite databases and synthetic HTTP fixtures only.
- The primary cohort uses M15, `source=live`, `kind=limit`; live/replay and M5/limit are never pooled.
- Missing symbol configuration or coverage is an explicit exclusion, never a silent fallback.
- The API performs no long computation and starts no background thread; only the ICT worker processes queued runs, with a cooperative 2-second budget checked between units and before finalization.
- Do not modify `.env`, restart real services or access the operational database during implementation tests. Operational acceptance is a separate, explicitly approved step.
- No dependency installation and no new chart library. Follow existing `Panel`, `Table`, `Badge`, SVG and request-cancellation patterns.
- No `git commit`, push or other git mutation without fresh explicit user confirmation. Each task ends with a diff/test checkpoint instead.
- If execution uses an isolated worktree, create it with the `using-git-worktrees` skill before Task 1; preserve unrelated user changes.

## Review Focus

- Bars at session boundaries and US/EU DST mismatch weeks must not leak into the previous profile; covered by `test_session_uses_ny_close_and_historical_dst` in Task 1 and causality tests in Task 2.
- Range-zero candles, exact bin boundaries, volume ties and more than 512 bins must produce deterministic output or explicit exclusion; covered in Task 1.
- A worker restart or a crash between profile/observation/progress writes must resume without duplication or fake progress; covered in Tasks 3 and 5.
- Small samples, unresolved outcomes and a negative group effect must remain visible without becoming “top-ranked proof”; covered in Task 4 and the UI states in Task 7.
- Late polling responses, stale heartbeats and missing chart observations must not overwrite newer state or imply a healthy run; covered in Tasks 6–8.

---

### Task 1: Pure previous-session value profile

**Files:**
- Create: `services/ict/value_profile.py`
- Test: `tests/test_ict_value_profile.py`

**Interfaces:**
- Consumes: closed bar dictionaries and the historical `offset_for(server_dt)` convention from `backfill.offset_rule()`; no store or config import.
- Produces:
  - `ALGORITHM_VERSION = "range_uniform_v1"`
  - `class ValueProfileError(ValueError)` with stable `.reason`;
  - `@dataclass(frozen=True) class SymbolProfileConfig: price_step: float; expected_m15_bars: int = 96`;
  - `previous_value_session(detected_at: datetime, timeframe: str, offset_for: Callable[[datetime], float]) -> dict`;
  - `build_session_profile(bars: list[dict], *, session: dict, timeframe: str, symbol_config: SymbolProfileConfig, min_coverage: float = 0.90, max_bins: int = 512) -> dict`.

The profile payload contains `schema_version`, `algorithm_version`, UTC session/validity bounds, `timeframe`, `price_step`, expected/observed bars, coverage, total volume, POC/VAH/VAL and non-empty `bins`. Stable exclusion reasons are `invalid_symbol_config`, `no_profile_bars`, `insufficient_coverage`, `too_many_bins`, `invalid_volume` and `invalid_price`.

- [x] **Step 1: Write failing mathematical and session tests**

Cover all of these with small synthetic bars:

```python
def test_volume_is_conserved_and_value_area_is_contiguous(): ...
def test_range_zero_candle_and_exact_bin_boundaries(): ...
def test_poc_and_neighbor_ties_choose_the_lower_price(): ...
def test_coverage_and_bin_limit_have_explicit_reasons(): ...
def test_session_uses_ny_close_and_historical_dst(): ...
```

Assertions must include: distributed bin volume sums to source volume within `1e-9`; 70% value area is contiguous and deterministic; a candle crossing three bins is not triple-counted; the US-DST-active/EU-DST-inactive case matches `ZoneInfo("America/New_York")`; bars that straddle a session boundary are excluded.

- [x] **Step 2: Run the tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_value_profile.py`
Expected: collection failure because `services.ict.value_profile` does not exist.

- [x] **Step 3: Implement the pure calculator**

Use integer bin indexes and UTC-aware session bounds. Select only bars whose open is at/after session start and whose close is at/before session end. Compute coverage as `min(1, observed_unique_bars / expected_m15_bars)`. Allocate volume by overlap length, special-case zero-range candles, use 70% contiguous expansion from POC, and resolve every volume tie toward the lower price. Never infer a different step or timeframe after an exclusion.

- [x] **Step 4: Run focused and existing causality-adjacent tests**

Run: `py -3.14 -B -m pytest -q tests/test_ict_value_profile.py tests/test_ict_audit_temporal_regressions.py`
Expected: all PASS; no project module outside the new test imports the new module yet.

- [x] **Step 5: Review checkpoint**

Inspect the diff for hidden clock/store/MT5 dependencies and record the focused test counts. Do not commit without explicit authorization.

---

### Task 2: Causal idea observations

**Files:**
- Create: `services/ict/vp_observations.py`
- Test: `tests/test_ict_vp_observations.py`

**Interfaces:**
- Consumes: Task 1 interfaces and an ordinary persisted ICT idea.
- Produces:
  - `build_observation(run: dict, idea: dict, bars_m15: list[dict], *, symbol_config: SymbolProfileConfig | None, offset_for: Callable[[datetime], float]) -> dict`;
  - `profile_key(idea: dict, session: dict, config: SymbolProfileConfig) -> str`, a SHA-256 key over canonical symbol/session/algorithm/step/M15.

An observation contains `run_id`, `idea_id`, `source`, `symbol`, `canonical_symbol`, `timeframe`, `direction`, `detected_at`, `status=included|excluded`, `exclusion_reason`, `profile_id`, `profile`, `diagnostics`, `idea_hash`, and frozen `outcomes`. The run `cutoff_at` removes outcomes resolved after it. `diagnostics` has exactly the four measures defined in the spec plus the nearest-level names.

- [x] **Step 1: Write failing observation tests**

```python
def test_future_bars_cannot_change_an_included_observation(): ...
def test_cutoff_excludes_later_m5_and_limit_outcomes(): ...
def test_zone_poc_ahead_is_direction_aware(): ...
def test_missing_config_coverage_and_bad_idea_are_excluded_not_dropped(): ...
```

Use the same idea and profile session with and without future bars and require deep equality, excluding only the input-bar count if that field is deliberately not part of the observation. Assert that no call mutates the idea dictionary or its `features`.

- [x] **Step 2: Run tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_observations.py`
Expected: failure because `vp_observations` does not exist.

- [x] **Step 3: Implement the observation builder**

Resolve the session from the idea’s own detection close, select M15 bars with the historical offset rule, and call Task 1. Convert `ValueProfileError` into an excluded observation. Freeze only fields needed for metrics/chart plus the full-idea SHA-256; do not persist account or notification data. Keep live/replay identity and both outcome arms separate.

- [x] **Step 4: Run focused tests and lookahead harness**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_observations.py tests/test_ict_value_profile.py tests/test_ict_analysis.py`
Expected: PASS, including the truncated-versus-extended-bar invariant.

- [x] **Step 5: Review checkpoint**

Verify that no engine, calibration, notifier or `ict_ideas` write was added. Record exclusions and test counts.

---

### Task 3: Versioned SQLite artifacts and transactional checkpoints

**Files:**
- Modify: `services/storage/sqlite_store.py` (`SCHEMA_VERSION` and migrations)
- Test: `tests/test_ict_vp_storage.py`

**Interfaces:**
- Consumes: Task 1 profile and Task 2 observation shapes.
- Produces migration 16 and:
  - `create_vp_run(run: dict) -> dict`;
  - `get_vp_run(run_id: str) -> dict | None`;
  - `latest_vp_run() -> dict | None`;
  - `list_vp_runs(limit: int = 20) -> list[dict]`;
  - `update_vp_run(run_id: str, patch: dict) -> None` with an allowlist of mutable columns;
  - `find_vp_profile(profile_id: str) -> dict | None`;
  - `save_vp_observation(profile: dict | None, observation: dict, run_patch: dict) -> None`;
  - `list_vp_observations(run_id: str, *, status: str | None = None, group: str | None = None, limit: int = 50) -> list[dict]`;
  - `count_vp_observations(run_id: str, *, status: str | None = None, group: str | None = None) -> int`;
  - `get_vp_observation(run_id: str, idea_id: str) -> dict | None`;
  - `latest_vp_observation_for_idea(idea_id: str, run_id: str | None = None) -> dict | None`;
  - `prune_vp_runs(keep: int = 20) -> None`.

`save_vp_observation` commits optional profile, idempotent observation upsert and run counter/heartbeat/summary patch in one transaction.

- [x] **Step 1: Write failing migration and recovery tests**

Test migration 16 on a fresh store and on a copy containing migration 15 data; duplicate migration; profile/observation reads; status/group filtering; latest observation; and retention that keeps active runs. Inject a failure inside the transactional save and assert that neither the observation nor its progress becomes visible.

- [x] **Step 2: Run storage tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_storage.py`
Expected: failure because the migration and methods do not exist.

- [x] **Step 3: Implement the additive schema and methods**

Create `ict_vp_runs`, `ict_vp_profiles` and `ict_vp_observations`, with primary keys `run_id`, `profile_id`, `(run_id,idea_id)` and indexes for run status, observation filtering and idea lookup. Enforce one active run with a partial unique index for `queued/running` plus a transactional conflict check. Pruning deletes observations of expired runs and only profiles left unreferenced. Keep JSON payloads for forward-compatible diagnostics while indexing only hot filters. Preserve all existing tables and migration behavior.

- [x] **Step 4: Run new and existing storage regressions**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_storage.py tests/test_sqlite_store.py tests/test_ict_training_source_regressions.py`
Expected: PASS; migration is idempotent and old ideas/replays remain readable.

- [x] **Step 5: Review checkpoint**

Check transaction boundaries and confirm that no current replay/model method was redirected to the new tables.

---

### Task 4: Persisted cohort statistics and pre-registered conclusion

**Files:**
- Create: `services/ict/vp_metrics.py`
- Test: `tests/test_ict_vp_metrics.py`

**Interfaces:**
- Consumes: Task 2 observations and existing `ideas.outcome_stats()`.
- Produces:
  - `compare_value_membership(observations: list[dict], *, source: str, kind: str, bootstraps: int = 1000, seed: int = 20261202) -> dict`;
  - `summarize_run(observations: list[dict], *, final: bool) -> dict`;
  - `roadmap(run: dict | None) -> dict`.

The summary is keyed separately by `live/replay` and `limit/m5`, includes coverage/exclusions, descriptive POC/stop/sweep groups, and a single `conclusion`. Partial summaries use `bootstraps=0` and return `delta_ci95=None`.

- [x] **Step 1: Write failing statistical tests**

```python
def test_primary_comparison_is_live_limit_inside_vs_complement(): ...
def test_cluster_bootstrap_keeps_symbol_day_rows_together(): ...
def test_negative_stable_effect_is_not_discarded_by_rank(): ...
def test_conclusion_requires_sample_ci_and_same_sign_replay(): ...
def test_partial_summary_has_no_bootstrap_claim(): ...
```

Pin the exact conclusion rules from the spec. Include unresolved/timeouts, fewer than 30 decided outcomes per side, an effect whose CI crosses zero, and a useful negative effect.

- [x] **Step 2: Run tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_metrics.py`
Expected: module-not-found failure.

- [x] **Step 3: Implement metrics without changing the existing outcome definitions**

Adapt observations back to the narrow idea shape expected by `outcome_stats`. Compute inside versus its complement, not inside versus the already-pooled baseline. Use deterministic cluster bootstrap by `(canonical_symbol, detected_at[:10])`; calculate `exp_r_net` differences and report n/CI everywhere. Do not add fixed-2R labels or any model training.

- [x] **Step 4: Run focused and existing statistics tests**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_metrics.py tests/test_ict_ideas.py tests/test_fase4_drift_costs_tester.py`
Expected: PASS and identical existing outcome-stat assertions.

- [x] **Step 5: Review checkpoint**

Manually verify that `candidate_for_phase_c` cannot appear from an M5-only result, a replay-only result, an undersized group or a simple E[R] ranking.

---

### Task 5: On-demand resumable runner in the ICT worker

**Files:**
- Create: `services/ict/vp_runner.py`
- Modify: `services/ict/alert_worker.py`
- Modify: `config.py`
- Modify: `.env.example`
- Test: `tests/test_ict_vp_runner.py`
- Modify: `tests/test_ict_alert_worker.py` or the focused worker fixture that proves degraded-mode scheduling

**Interfaces:**
- Consumes: Tasks 1–4 and the existing store/bar cache.
- Produces:
  - `class RunConflictError(RuntimeError)` for the API to translate to HTTP 409;
  - `request_run(store: SQLiteStore, *, days: int = 90, sources: tuple[str, ...] = ("live", "replay")) -> dict`;
  - `run_chunk(store: SQLiteStore, *, max_seconds: float = 2.0, clock: Callable[[], float] = time.monotonic) -> dict | None`;
  - config `ICT_VP_DIAGNOSTIC_ENABLED=true`, `ICT_VP_DIAGNOSTIC_MAX_SECONDS=2.0`, `ICT_VP_MIN_COVERAGE=0.90`, `ICT_VP_MAX_BINS=512`, `ICT_VP_SYMBOLS={}`.

`request_run` freezes sorted idea IDs and `cutoff_at`, returns 409-style `RunConflictError` for an active run, and performs no profile computation. `run_chunk` resumes the oldest queued/running run, loads M15 bars once per symbol per chunk, reuses persisted profiles and writes a partial summary after each chunk.

- [x] **Step 1: Write failing queue, budget and resume tests**

Cover empty config, one active run only, stable frozen total, no new ideas after queueing, time budget, per-observation progress, final 1.000-bootstrap summary, `completed_with_errors`, and restart after the first item. Assert `run_chunk` never calls `train_models`, `backfill.replay_symbol`, the MT5 bridge or notifier.

Add a worker test proving `maybe_vp_diagnostic()` executes before the `worker_ready()` early return, while an exception in the diagnostic cannot break market alerts.

- [x] **Step 2: Run tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_runner.py tests/test_ict_alert_worker.py -k 'vp_diagnostic or runner'`
Expected: new tests fail because runner/config/scheduling do not exist.

- [x] **Step 3: Implement the runner and bounded worker hook**

Parse `ICT_VP_SYMBOLS` as JSON but validate each symbol only when used. Resume by subtracting persisted observation IDs from the frozen queue. Save partial summaries without bootstrap; check the remaining budget before finalization and, if exhausted, finalize in the next chunk. Mark fatal run errors `failed`; item errors become `status=excluded`, `exclusion_reason=processing_error` and increment the run’s failed counter. Keep the last valid summary and prune only completed/failed runs beyond 20.

Call `maybe_vp_diagnostic()` before the `if not self.worker_ready(): return` branch, guarded by the enabled flag and wrapped in the same fail-open error pattern used by the tester.

- [x] **Step 4: Run focused worker/replay regressions**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_runner.py tests/test_ict_alert_worker.py tests/test_ict_worker_integration_regressions.py tests/test_ict_replay.py`
Expected: PASS; the number of profile computations is bounded and existing worker behavior is unchanged without a queued run.

- [x] **Step 5: Review checkpoint**

Demonstrate with the fake clock that a chunk returns at its budget and that a second chunk resumes at the next ID. Record that no work occurs by default until a POST queues a run.

---

### Task 6: Read-only report API and additive chart payload

**Files:**
- Modify: `api/main.py`
- Create: `services/ict/vp_api.py` for response shaping only, not computation
- Test: `tests/test_ict_vp_api.py`
- Modify: `tests/test_ict_api.py`

**Interfaces:**
- Consumes: persisted artifacts from Tasks 3–5.
- Produces:
  - `POST /api/ict/vp/diagnostic/runs` → 202, body `{"days":90,"sources":["live","replay"]}`;
  - `GET /api/ict/vp/diagnostic?run_id=&source=live&kind=limit` → `run`, `runs`, `summary`, `roadmap`, `effective_status`, `worker_heartbeat`;
  - `GET /api/ict/vp/diagnostic/observations?run_id=&status=&group=&limit=50` → `items,total,limit`;
  - `GET /api/ict/vp/diagnostic/observations/{idea_id}?run_id=` → observation with embedded profile;
  - `GET /api/ict/chart?symbol=...&timeframe=...&idea_id=...&vp_run_id=...` adds nullable `value_profile` without removing any existing key.

A running/queued run with heartbeat older than `max(120, 3 × ICT_TICK_POLL_SECONDS)` is presented as `stalled`; the stored status remains unchanged.

- [x] **Step 1: Write failing API contract tests**

Use the existing `TestClient` isolated store and a bridge double that fails on any call. Cover 202 queueing, active-run 409, latest/selected run, stalled derivation, exclusion filtering, observation/profile embedding, missing observation 404, and chart compatibility with and without `vp_run_id`.

- [x] **Step 2: Run API tests and verify RED**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_api.py tests/test_ict_api.py -k 'vp or chart'`
Expected: routes return 404/422 before implementation.

- [x] **Step 3: Implement thin endpoints and response shaping**

The POST delegates only to `request_run`; GETs read stored summaries and rows without recomputing cohorts or bootstrap. For chart, embed only an included observation’s profile plus `run_id`, `run_status`, `partial`, `session bounds`, diagnostics and bins. An excluded/missing observation produces `value_profile=None`, not an approximation from current bars.

- [x] **Step 4: Run API and bridge-ownership regressions**

Run: `py -3.14 -B -m pytest -q tests/test_ict_vp_api.py tests/test_ict_api.py tests/test_ict_api_integration_regressions.py tests/test_bridge_contract.py tests/test_ict_alert_worker.py`
Expected: PASS, including the existing AST ownership checks. No request may reach MT5.

- [x] **Step 5: Review checkpoint**

Measure a GET against a synthetic completed run and verify it performs no profile computation, bootstrap or full-table idea scan per poll.

---

### Task 7: Diagnostic controller and visual dashboard panel

**Files:**
- Create: `src/ict/vpDiagnostic.js`
- Create: `src/ict/ValueProfileDiagnostic.jsx`
- Modify: `src/pages/IctAlerts.jsx`
- Modify: `src/styles.css`
- Test: `tests/ict_vp_diagnostic.test.mjs`
- Modify: `scripts/verify_ict_browser.mjs`

**Interfaces:**
- Consumes: Task 6 endpoints and existing `api`, `Badge`, `Panel`, `Table` components.
- Produces:
  - `createVpDiagnosticController(requester)` with `subscribe`, `getSnapshot`, `load`, `selectRun`, `selectCohort`, `startRun`, `destroy`;
  - pure `progressView(run, effectiveStatus)` and `cohortRows(summary, source, kind)` helpers for Node tests;
  - `<ValueProfileDiagnostic health={health} onOpenIdea={select} onRunChange={setVpRunId} />` inserted directly after `<StatusBar ... />`; `onRunChange` publishes the selected run ID for the chart integration in Task 8.

Controller polling: 5 seconds for queued/running/stalled and 60 seconds otherwise. Every load/start/filter change invalidates older requests; abort alone is not relied upon. Partial data is retained and labelled `prévia parcial`.

- [x] **Step 1: Write failing controller/view-model tests**

With deferred promises, test start-run request, overlapping polls, run/source/kind switching, late success/error, worker-offline queue, stale heartbeat, retry, cleanup, and no update after destroy. Assert exact text states for empty, queued, running, stalled, completed with exclusions, completed_with_errors, inconclusive and no_measured_effect; percent is `processed/total`, never based on included ideas.

- [x] **Step 2: Run Node tests and verify RED**

Run: `node --test tests/ict_vp_diagnostic.test.mjs`
Expected: module-not-found failure.

- [x] **Step 3: Implement controller and focused panel**

Render in this order:

1. run state, start button, `<progress>` with equivalent text, processed/total, current item and heartbeat;
2. included/excluded/pending/failed counts and top exclusion reasons;
3. run/source/arm selectors and a clear partial/final badge;
4. primary inside/outside table plus a small accessible SVG E[R]-net/CI chart, with the same numbers in the table;
5. secondary diagnostics and clickable observations/exclusions;
6. conclusion explanation and read-only B/C roadmap.

Disable start only when another run is active or a start request is already pending. If the ICT worker is offline, allow queueing and show that execution will resume when its heartbeat returns; never show queued work as running. Never label a result “edge”, “validated” or “aprovado” from a partial run.

- [x] **Step 4: Run UI unit tests and production build**

Run: `node --test tests/ict_vp_diagnostic.test.mjs tests/ict_ui_races.test.mjs tests/ict_lazy_pages.test.mjs`
Run: `npm run build`
Expected: all Node tests PASS and Vite build succeeds without a new dependency.

- [x] **Step 5: Extend and run synthetic Chromium acceptance**

Add fixtures for empty, active and completed reports, POST run, observation filters and an included chart profile. Assert start → queued/progress → completed, exclusion visibility, cohort switching, late-response safety and no horizontal overflow at 390 px and 1440 px.

Run: `node scripts/verify_ict_browser.mjs`
Expected: `ok:true`, zero runtime exceptions and all synthetic API interactions local. Keep screenshots/artifacts outside the repository or in its established ignored temp location.

- [x] **Step 6: Review checkpoint**

Check keyboard access, textual equivalents for color/SVG, focus order, last-good error behavior and that the main ICT board remains usable while polling.

---

### Task 8: Optional previous-value overlay on the idea chart

**Files:**
- Create: `src/ict/vpChart.js`
- Modify: `src/ict/layers.js`
- Modify: `src/ict/IctChart.jsx`
- Modify: `src/pages/IctAlerts.jsx` to hold `vpRunId` from `onRunChange` and forward it as `vp_run_id` when a diagnostic run was chosen
- Test: `tests/ict_vp_chart.test.mjs`
- Modify: `scripts/verify_ict_browser.mjs`

**Interfaces:**
- Consumes: nullable `data.value_profile` from Task 6 and the chosen run ID from Task 7.
- Produces:
  - layer key `valueProfile`, label `VP anterior`, default `false`;
  - `valueProfileShapes(profile, {serverToEpoch, enabled}) -> {bands, lines, prices, note}` used by `IctChart`.

- [x] **Step 1: Write failing shape tests**

Test disabled/missing/excluded profiles return no shapes; valid profile produces one value-area band and exactly POC/VAH/VAL lines restricted to `valid_from_utc`→`valid_until_utc`; `prices` is empty when disabled and includes all three levels when enabled. Include a running partial profile and assert that the note identifies it as diagnostic, not book liquidity.

- [x] **Step 2: Run tests and verify RED**

Run: `node --test tests/ict_vp_chart.test.mjs`
Expected: module-not-found failure.

- [x] **Step 3: Implement the chart layer**

Use the existing overlay primitives and colors with text labels. Merge shape prices into autoscale only when enabled. Forward `vp_run_id` in `/api/ict/chart` when a diagnostic run is selected; preserve current chart framing/reset behavior when no run is selected. Add the explanatory note beneath the chart rather than introducing a second chart instance.

- [x] **Step 4: Run chart/UI tests, build and browser smoke**

Run: `node --test tests/ict_vp_chart.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_ui_races.test.mjs`
Run: `npm run build`
Run: `node scripts/verify_ict_browser.mjs`
Expected: PASS; toggling VP cannot alter idea/zone/position shapes, and no-profile charts remain unchanged.

- [x] **Step 5: Review checkpoint**

Visually inspect one included historical idea at desktop and mobile widths. Confirm that POC/VAH/VAL do not extend beyond their validity session and that excluded ideas explain why no overlay exists.

---

### Task 9: Documentation, full regression and acceptance evidence

**Files:**
- Create: `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`
- Modify: `README.md`
- Modify: `docs/OFFICIAL_SOURCE_OF_TRUTH.md`
- Modify: this plan’s checkboxes/results during execution
- Create: `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md` when execution finishes

**Interfaces:**
- Consumes: all Task 1–8 behavior and actual command output.
- Produces: operator runbook, exact metric definitions, exclusions, limitations and B/C continuation gates.

- [x] **Step 1: Document operation and research boundaries**

Document `ICT_VP_SYMBOLS` with synthetic examples only, asset configuration review, NY session, coverage, run lifecycle, API/UI usage, frozen run semantics, no fixed-2R claim, and the difference between tick-volume approximation and book liquidity. Update canonical architecture and endpoint lists. Include the full B/C gates from the spec without adding their code or configuration flags.

  Result: created `docs/ICT_VALUE_PROFILE_DIAGNOSTIC.md`; updated README and canonical source with architecture, additive `source`/`kind` report keys, endpoints and research boundaries. No B/C code or flags added.

- [x] **Step 2: Run all focused tests together**

Run:

```text
py -3.14 -B -m pytest -q tests/test_ict_value_profile.py tests/test_ict_vp_observations.py tests/test_ict_vp_storage.py tests/test_ict_vp_metrics.py tests/test_ict_vp_runner.py tests/test_ict_vp_api.py
node --test tests/ict_vp_diagnostic.test.mjs tests/ict_vp_chart.test.mjs
```

Expected: zero failures. Record counts rather than claiming success before seeing output.

  Result: with test-only `METATRADER_DASH_AI3_API_KEY=sk-test-only`, focused Python reported 54 passed in 28.66s and focused Node reported 29 passed, 0 failed, 0 skipped; both exited 0.

- [x] **Step 3: Run the complete safe regression suite**

Run:

```text
py -3.14 -m pytest -q
node --test tests/ict_feed.test.mjs tests/ict_health_status.test.mjs tests/ict_lazy_pages.test.mjs tests/ict_ui_races.test.mjs tests/ict_vp_diagnostic.test.mjs tests/ict_vp_chart.test.mjs
npm run build
node scripts/verify_ict_browser.mjs
git diff --check
```

Expected: zero Python/Node failures, successful build/browser smoke and no whitespace errors. Do not treat a skipped optional live-provider test as a real-provider validation.

  Result: full Python 1386 passed, 3 optional live-provider skipped in 416.21s; full Node 52 passed, 0 failed/skipped; Vite built 449 modules in 1.02s; synthetic Chromium returned `ok:true`, `fixtures_only:true` and 21 assertions including zero runtime exceptions; `git diff --check` exited 0 with only LF/CRLF informational warnings. All commands used the test-only API key and exited 0.

- [x] **Step 4: Write the verification report**

Record commands, counts, browser assertions, files changed, known exclusions and remaining operational steps. Explicitly distinguish “implementation tests passed” from “statistical utility validated”. No Phase A run is evidence for Phase B/C until it has actually completed with real, reviewed asset configuration.

  Result: created `docs/forensics/2026-12-02-ict-value-profile-diagnostic-verification.md` with commands/output, raw-log paths, 21 browser assertions, file inventory, skips/exclusions and the explicit implementation-versus-statistical boundary.

- [ ] **Step 5: Optional operational acceptance, only with fresh user approval**

With reviewed `ICT_VP_SYMBOLS` values and the real dashboard running, queue one 90-day diagnostic, observe checkpoint/resume behavior, verify that idea counts/outcomes and notification state are unchanged, and capture the completed run ID. Do not change the operational database or restart services merely to satisfy this step without explicit approval.

  Result: pending and deliberately skipped; no fresh operational approval, reviewed real asset configuration or real run ID. No operational database/service/provider was touched.

- [x] **Step 6: Final review checkpoint**

Perform an independent whole-change review against the spec, create regression tests for every confirmed finding, and leave B/C unchecked unless separately requested. No git mutation without confirmation.

  Result: independent whole-branch review and scoped fix re-reviews completed. All findings, including cohort eligibility, cached-profile identity, source validation, null levels, failed-partial wording and exhaustive cursor pagination, were addressed with regressions and approved. Final evidence: 1406 Python passed/3 optional live-provider skipped; 64 Node passed; Vite 449 modules; 21 synthetic Chromium assertions; `git diff --check` clean. B/C remain unchecked and unimplemented; no git mutation occurred.

---

## Registered continuation — not implementation tasks in this plan

### Phase B: value as sweep-only liquidity

Prerequisites: human review of a completed Phase A run, acceptable coverage, and an explicit decision to test discovery of new ideas. Implement VAH/VAL as `pool_class="value"` sweep-only, keep POC out until its side rule is defined, forbid value targets, use a disabled flag and isolated `--no-train` replay, and assert byte-equivalence of all non-value ideas. Compare incremental coverage and E[R] net against the same baseline; never promote or delete from rank alone.

### Phase C: at most two calibration features and prospective shadow

Prerequisites: stable Phase A/B evidence and human approval. Select at most two causal features, make POC side direction-aware, version the feature/model contract, run purged walk-forward evaluation, and keep notifications unchanged during prospective shadow. Any operational gate requires separate prospective evidence and explicit human activation.

## Self-review

- Spec coverage: pure profile/session math → Task 1; causal annotations → Task 2; immutable/resumable artifacts → Tasks 3 and 5; statistical rules → Task 4; bounded worker execution → Task 5; API/progress → Tasks 5–7; visual cohort analysis → Task 7; chart inspection → Task 8; docs/verification → Task 9; B/C are registered but deliberately have no implementation task.
- Interface consistency: `profile_id`, `run_id`, observation status/reasons, `limit/m5`, `live/replay`, `valueProfile`, and `vp_run_id` use the same names across producer, storage, API and UI tasks.
- Statistical consistency: only live/limit inside-versus-complement can trigger `candidate_for_phase_c`; replay must replicate the sign with adequate n; no ranking or fixed-2R shortcut exists.
- Operational consistency: API queues/reads only; worker processes without MT5 readiness; tests use temporary stores/fixtures; real operational acceptance remains opt-in.
- Proportion: each task has an independently testable deliverable and does not include implementation bodies that the named interfaces/tests already determine.
