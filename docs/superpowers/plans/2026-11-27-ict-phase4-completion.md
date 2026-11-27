# ICT Phase 4 Completion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox syntax for tracking.

**Goal:** Close the remaining implemented-code gaps in the ICT audit with reproducible offline evidence.

**Architecture:** Extend existing storage and HTTP contracts additively; keep feed request state in a focused module. Share optional session rules between worker and HTTP classification. Load navigation pages lazily and measure SQL before adding indexes.

**Tech Stack:** Python 3.14, SQLite, FastAPI, React 19, Vite 8, Node test runner.

**Spec:** `docs/superpowers/specs/2026-11-27-ict-phase4-completion-design.md` (approved scope, builder review recorded).

## Global Constraints

- Work inline on the current checkout; preserve all preexisting changes, no commit/push.
- No gates, operational database access, process restart or real providers.
- Preserve `list_alerts()` list return and existing exact-type filters.
- Session rules are optional; do not invent broker calendars.
- Report test doubles, snapshot/retention semantics and limits honestly.

## Review Focus

- New alerts during pagination must not shift subsequent anchored pages (Task 1).
- Structural noise must not hide older idea alerts; filter before LIMIT/count (Task 1).
- Late filter/page/poll responses must not overwrite the current feed (Task 2).
- Session reopening/breaks must not report an absent first full bar as stale (Task 4).
- Receipt aliases must not double-count channels or imply human delivery (Task 3).

### Task 1: Paginated feed and measured SQL

**Files:** `services/storage/sqlite_store.py`, `api/main.py`, new `tests/test_ict_feed_pagination.py`, new `scripts/benchmark_ict_feed.py`.

**Interface:** `SQLiteStore.alerts_page(*, since=None, limit=50, offset=0, symbol=None, alert_type=None, min_score=0, category="all", snapshot_id=None) -> dict` returns `items,total,limit,offset,has_more,snapshot_id`. Shared `_alert_filter` supplies production SQL for plan checks. HTTP adds `offset`, `category`, `snapshot_id` without removing `items` or prior parameters.

- [x] RED: tests for complete filtered traversal, insertion anchor, canonical symbol/exclusive since/score/type combination, empty/beyond-end, HTTP validation and consistent count/page snapshot; run `py -3.14 -B -m pytest -q tests/test_ict_feed_pagination.py`.
- [x] GREEN: implement shared SQL builder, one read transaction for count/items, deterministic IDs, additive endpoint contract. Measure category/type queries before creating migration 11 indexes.
- [x] Verify: same tests pass; benchmark uses generated data in temporary SQLite, prints EXPLAIN and timing at representative cardinalities; does not open operational DB.

### Task 2: Feed UI and lazy navigation

**Files:** new `src/ict/feed.js`, new `src/ict/IctFeed.jsx`, `src/pages/IctAlerts.jsx`, `src/main.jsx`, tests `tests/ict_feed.test.mjs`, `tests/ict_lazy_pages.test.mjs`.

**Interface:** pure request-state controller in `feed.js` owns abort/sequence, anchored navigation, refresh, subscription and cleanup; component renders labels, category filters, retry/refresh, loading/error, previous/next and range. Navigation uses `React.lazy` within existing keyed boundary and `Suspense`.

- [x] RED: deferred promises verify category change, pagination, overlapping same-key refresh, late errors/success, cleanup and shrinking total; lazy source/build contract verifies dynamic imports/fallback; run `node --test tests/ict_feed.test.mjs tests/ict_lazy_pages.test.mjs`.
- [x] GREEN: implement controller and focused component; replace old Feed; lazy-load secondary pages, preserving direct hash selection and current state reset behavior.
- [x] Verify: Node tests plus existing UI tests, `npm run build`; inspect emitted chunks and initial size, not just source patterns. Real-browser rejected-chunk recovery and 390px layout also RED→GREEN.

### Task 3: Channel metrics

**Files:** `services/storage/sqlite_store.py`, `tests/test_ict_outbox_channels.py`, `tests/test_ict_api.py`.

**Interface:** `outbox_summary()` adds `by_channel` and `without_channel_receipts` beside existing `total/by_status`; each channel maps observed receipt states to counts. Missing receipts are explicit, not inferred from outbox status.

- [x] RED: mixed receipts/aliases, disabled/dry-run/unknown, malformed and legacy data; real worker publication→health endpoint read-only integration; run focused pytest.
- [x] GREEN: aggregate via SQLite JSON functions; no alias double-count, no reinterpretation of delivery.
- [x] Verify: health twice leaves outbox unchanged and preserves summary fields; existing exact-shape assertions updated for additive fields.

### Task 4: Configured market sessions

**Files:** new `services/ict/sessions.py`, `config.py`, `services/ict/watermark.py`, `services/ict/alert_worker.py`, `api/main.py`, new `tests/test_ict_sessions.py`.

**Interface:** config `ICT_MARKET_SESSIONS` JSON mapping broker/canonical symbols (and optional `*`) to `{timezone, weekly, exceptions, timeframes}`. Weekly keys ISO weekday 0=Monday..6=Sunday; values `[ ["HH:MM","HH:MM"], ... ]`, overnight windows end next day; exceptions override windows on their starting date. `classify_row(row, *, market_open, now_epoch, offset, sessions, canonical_symbol=None) -> dict` exposes calendar source/open/error and calls shared watermark classification. Explicit valid calendar overrides the global market-open proxy only for schedule status; acquisition health remains independent. Before the first bar closes after opening, show `waiting`.

- [x] RED: no-rule compatibility, symbol precedence, weekends/overnight/break/reopen, exceptions, aware/fixed-offset timezones including DST, invalid rule conservative unknown, future/stale timestamps, timeframe override; worker/API agreement. Run focused pytest.
- [x] GREEN: implement validated pure calendar, explicit UTC close progress (broker-aligned grid constrained to session start), shared row classification and both consumers. Document no default broker sessions.
- [x] Verify: existing watermark/health/worker regressions and new session suite. Noncanonical exception dates additionally RED→GREEN after independent review.

### Task 5: Integration, review and evidence

**Files:** forensic report and this checklist; new `docs/ict-market-sessions.md`.

- [x] Run full safe Python tests, all ICT Node tests, production build, benchmark and diff check. Fix demonstrated regressions without weakening gates. Final: 1328 Python passed,3 provider skips;20 Node passed;build/Chrome/benchmark/diff check passed.
- [x] Independent whole-change review against design; regressions for confirmed findings before fixes. Follow-up accepted both original fixes; stale schema assertion reproduced/updated, 27 storage/Drex tests GREEN.
- [x] Document config, query plans/timings/chunks, final commands/results and remaining operational acceptance. Do not equate implementation completion with real production validation. See forensic verification report and docs/ict-market-sessions.md; no commit/push or operational side effects.

## Self-review

Spec coverage maps to Tasks 1–4; evidence/limits map to Task 5. Public storage/API names and channel nesting checked against current code. No commits or isolated worktree because existing uncommitted audit fixes are required inputs. Execution remains inline, as requested by the continuing user instruction.
