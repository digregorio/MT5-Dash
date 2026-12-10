# Full Project Regression Repair Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Investigate all 19 historical failures and every failure in fresh full runs, and obtain a genuinely green offline project suite.

**Architecture:** Repair the source of each regression after reproduction. Current evidence points to incomplete synthetic source manifests and test fixtures that inherit production model selection or age out with wall time; preserve production provenance and date/provider rules.

**Tech Stack:** Python 3.14, pytest, FastAPI TestClient, Node test runner, Vite.

**Spec:** User request: “investigue as 19 falhas, corrijindo tudo para deixar o porjeto inteiro verde.” Existing offline/security boundaries remain in `docs/superpowers/specs/2026-12-04-research-dashboard-design.md`.

## Global Constraints
- Execute inline in the existing worktree; preserve all prior work and logs.
- No commit, merge, push, live provider calls, MT5 access or baseline autoapproval.
- Do not edit Python sources during provenance-sensitive test runs.
- Do not skip failing tests, weaken assertions or update historical evidence to obtain green.
- Full `tests/research` and full project verification are required, not just focused tests.

## Review Focus
- Newly imported dashboard modules must remain fingerprinted, not exempted.
- Synthetic benchmark baselines must be explicitly non-authorizing.
- Offline AI tests must configure the model they exercise, without real credentials.
- Performance tests must exercise the 30-day filter rather than silently broaden it.
- All residual failures must be reported individually before claiming green.

### Task 1: Diagnose and repair synthetic provenance coverage
**Files:** `scripts/benchmark_research.py`, `tests/research/test_end_to_end.py`; existing `tests/research/runner_fixture.py` change preserved.
**Interfaces:** `_baseline() -> CodeBaseline`, `capture_code(baseline, repository=ROOT)`.
- [x] Read historical failures: 13 scheduling cases refused missing dashboard source before scheduling.
- [x] Fresh research run: 7 end-to-end/benchmark cases refuse `api/research.py` (765 passed, 1 skipped).
- [x] Verify the existing scheduling fixture repair with the complete scheduling file: 20 passed in 512.11s.
- [x] Add a focused regression exercising real `capture_code` for the benchmark baseline; observe missing-source refusal.
- [x] Include dashboard dependency sources in the synthetic benchmark manifest without altering historical manifests or capture validation.
- [x] Run the focused regression and complete end-to-end file; require all pass: 15 passed in 1082.72s.

### Task 2: Isolate AI model and performance time fixtures
**Files:** `tests/test_ict_ai_reviewer.py`, `tests/test_ict_ai_api.py`, `tests/test_ict_performance_api.py`.
**Interfaces:** Existing `with_key`/`client` fixtures, `AiReviewer.models()`, `/api/ict/performance`.
- [x] Reproduce 6 failures with locals: 5 `not_configured`, one empty performance group.
- [x] Test model-selection hypothesis without source edits: explicit fake model makes all 57 AI tests pass.
- [x] Pin synthetic AI fixture arms to `deepseek-v4.1`, retaining explicit per-test race overrides.
- [x] Use recent detection timestamps for recent-loss fixtures; preserve old-row exclusion assertions.
- [x] Run all three files and verify fake model/cache/retry/budget and mute/filter behavior: 64 passed in 7.95s.

### Task 3: Verify the entire project with stable sources
**Files:** `.superpowers/sdd/2026-12-04-project-green/progress.md`, existing dashboard/provenance ledgers and plans.
- [x] Record outstanding pre-repair full-project result when its notification arrives.
- [x] Run `py -3.14 -m pytest tests/research -q` and `py -3.14 -m pytest -q` after all Python edits stop.
- [x] Investigate any remaining failures through reproduce → root cause → minimal fix → rerun: no residual failures.
- [x] Run `node --test src/research.test.js`, `npm run build`, `git diff --check` and inspect final status.
- [x] Record exact results, review changes and only then report acceptance or remaining blockers.

## Execution authorization and self-review
The user directly requested investigation and repair now; continue the already selected inline method without an additional approval loop. No new product behavior is planned. Each task has a focused reproduction and a full regression gate; no interface changes are needed. Skipped live smoke tests remain explicitly reported, not claimed executed.

## Final acceptance
- Project: **2151 passed, 4 skipped in 3734.46s (1:02:14)**.
- Research: **773 passed, 1 skipped in 2782.25s (0:46:22)**.
- End-to-end: **15 passed in 1082.72s**; ICT repair files: **64 passed in 7.95s**.
- Frontend: **7 passed**; production build passed (449 modules, 662ms).
- Independent repair review: no Critical/Important/Minor findings.
- Four skips confirmed by focused `-rs`: one host symlink-privilege limitation,
  three live-provider smoke tests intentionally disabled for offline execution.
- No source edits during full runs; no historical evidence changes or new approval.
- Branch/worktree and all logs preserved; no commit, merge or push.
- Evidence: `.superpowers/sdd/2026-12-04-project-green/`.
