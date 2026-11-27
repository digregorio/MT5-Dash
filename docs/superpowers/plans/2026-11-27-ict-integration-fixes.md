# ICT integration fixes implementation plan

**Goal:** Close the concrete worker/watermark/supervisor/API/UI review findings using synthetic regressions, without commits or production I/O.

**Spec:** User's implementation request and `docs/forensics/2026-11-26-auditoria-profunda-alertas-ict.md` (selected findings).

**Architecture:** Keep the existing components. Persist DST event intentions together with the ledger cursor in its existing KV/state transaction; persist causal gate inputs before external work. Separate paper lifecycle, gate decision and delivery acknowledgement. Use the coordinator's `list_ideas(board_order=...)` API; do not edit storage, ICT tracker or notifier.

**Execution:** Inline in the shared workspace as requested; no subagents, commits, dependencies or real providers.

## Tasks (each: regression RED → minimal implementation → GREEN)

- [x] Context: exercise producer→KV→reader, chronological setup boundaries and engine prefix recomputation. Modify `services/ict/alert_worker.py`; tests in `tests/test_ict_worker_integration_regressions.py`.
- [x] Watermarks: normalize broker bar opening to UTC close, reject future/missing progress, respect last-success age. Modify `services/ict/watermark.py` and worker; synthetic offsets and stalled bars.
- [x] Retry/supervisor: retry before operational returns and empty symbols, once per cycle; retain supervisor ownership through cleanup. Same regression file, fake children and temporary locks only.
- [x] API: consume active/resolved SQL ordering, share server-clock cutoffs across displayed reports. Test isolated application storage using temporary SQLite.
- [x] UI: clear chart state on null resource; sequence/abort independent polling responses. Node regression tests against actual callbacks/helpers; run Vite build.
- [x] DST: durable event queue in `services/dema_supertrend_tracker.py`, own-prefix gate for every opening, restart recovery without bars/new symbols, persistent veto, mute without lifecycle rollback, retry only proven delivery failures; ambiguous outcomes persist as `delivery_unknown` without blind retry. Tests use temporary storage and fake gate/notifier.
- [x] Run focused integration/regression suites and report failures/coordination requirements.
- [x] HTTP integration: verify outbox counts through the actual `/api/ict/health` response at `worker.ideas.outbox`, with real tracker summary and worker publication; no storage/tracker edits.
- [x] P1-10 source isolation: operational m5/limit train on live only; replay retains descriptive models/metrics and tester retrain, never eligible; no calibration edits.
- [x] Full safe offline suite: coordinator rerun after stabilization — 1295 passed, 3 provider smoke skips in 166.65s; Node 13 passed; Vite build and diff check passed.

## Review focus

- Crash after cursor commit but before gate: recover original causal inputs.
- Failed commit/annotation: never send before durable decision; retries must not replay lifecycle.
- Empty universe/unavailable MT5: recover delivery without market I/O.
- Historical catch-up: every gate gets only its own prefix; old entries must not become actionable pushes.
- Null/error/timeframe switch and inverted poll completion: no stale canvas or state regression.

## Verification checkpoint (2026-11-27)

- Focused Python: initial checkpoint 135 passed; final focused rerun 139 passed (14 selected files, including +1 HTTP and +3 source/retrain tests; commands recorded in the forensic report).
- Node: 11 passed; callbacks and chart drawing effect run in VM with deferred API and rendering doubles, not a browser E2E test.
- Vite build: success, 443 modules; main JS 685.52 kB, chunk-size warning remains.
- `git diff --check` on owned tracked files: exit 0 (line-ending warnings only).
- No commits, subagents, new dependencies or edits to reserved storage/ICT tracker/notifier files by this implementation.
- Phase 4 is not fully satisfied: alerts offset/total and code splitting remain pending. API outbox count visibility is implemented by the coordinator and validated here at `/api/ict/health → worker.ideas.outbox`.
- No browser E2E, production delivery or large-history performance benchmark was run. Prefix recomputation/state growth costs remain unmeasured.
- Watermark legacy/missing-close fallback and missing session-calendar semantics, plus DST transaction boundaries, are explicitly recorded in the forensic report.
- Independent reviewer `ses_de4d843c0ffelod1gF3ie6D4mr` is coordinated by the main session; no duplicate review or global test run in this implementation scope.

## Final three-fix follow-up (2026-11-27)

- [x] Main snapshot: analyze each TF with HTF bars closed at or before that TF's latest close, before bias/reference/trend computation. Preserve the full cache and persist per-TF bias. Real-engine nonempty invariance covers inclusive boundaries, offsets 0/-5/+2/+5.5 and aware HTF versus naive LTF.
- [x] Frozen setup context: use the same broker-close epoch comparison in historical recomputation; mixed aware/naive buffers no longer silently lose `features.context`. Keep the real-engine context assertion.
- [x] Health expiry: reclassify watermarks at request time using current clock and broker-close/offset; report independent `worker_heartbeat` with fresh/stale/unknown. UI does not paint recorded RUNNING as green liveness when heartbeat is stale/unknown.
- [x] Current DST news: persist relevant-event minutes for an actionable current opening; historical/unavailable news stays null. Retry/restart consumes frozen inputs, never refreshes news. Optional news failures cannot roll back ledger/cursor or prevent durable gate/delivery.
- [x] Reproduce the coordinator's 15 intermediate failures locally (15 failed, 43 passed), then verify the same three files unchanged in their assertions: 58 passed in 13.61s.
- [x] Final selected worker/context/API/DST/supervisor tests: **160 passed in 34.96s**; Node **13 passed**; Vite build successful (443 modules, JS 685.90 kB / gzip 215.31 kB, existing >500 kB warning).
- [x] Coordinator's final global run after this handoff: `py -3.14 -B -m pytest -q -ra tests` — **1295 passed, 3 skipped in 166.65s**. Skips require `PROVIDER_SMOKE=1`; no real providers activated. Node **13 passed**, Vite build success (685.90 kB JS / 215.31 kB gzip), `git -c core.safecrlf=false diff --check` exit 0. Phase 4 alerts offset/total and code splitting remain pending.
