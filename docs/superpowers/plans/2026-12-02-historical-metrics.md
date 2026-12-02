# Historical Metrics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver only Task 10 of the approved historical-research plan, independently review it, and integrate into `feature/drex-integration-and-fixes`.

**Architecture:** Pure aggregation of immutable `CostedTrade` records into the existing `MetricsReport(groups: Config)`. Compute symbol/source/timeframe groups first; any cross-symbol aggregation is explicitly a `pooled_trade_diagnostic`, never funded equity or a count of independent instruments. Preserve variant/scenario/path separation and all existing contracts and engines.

**Tech Stack:** Existing Python 3.14, standard library and pytest; no installs.

**Spec:** `docs/superpowers/specs/2026-12-01-historical-research-design.md`, §12; original Task 10 at `docs/superpowers/plans/2026-12-01-historical-research.md:467–495`.

## Authorization and approaches

The user confirmed the previously proposed scope and merge target on December 2,
2026. Implement the existing design, inline/TDD, then one new independent review,
push to origin, merge into `feature/drex-integration-and-fixes`, and safe cleanup.
No redesign or additional approval round is needed. Extending the runner or
changing contracts would exceed this task; rebuilding native strategy buckets
would violate the approved normalized-record design.

## Global Constraints

- Only Task 10; no Tasks 11–14 or presumed G2/G3 acceptance.
- No real MT5, acquisition, campaigns, training, live configuration or credentials.
- No installs/downloads; Git transport to the authorized origin is permitted for integration.
- Preserve legacy sources, G0, all prior evidence and other worktrees.
- Keep the existing offline bootstrap, network/MT5/store sentinels and provenance checks.
- General-suite failures must be named and compared, not fixed incidentally or hidden.
- Cleanup removes only this work's disposable temporaries after evidence preservation.

## Review Focus

- An interval entry straddling UTC New Year must remain `unknown`; scalars cannot override uncertain events.
- Closed trades missing any net result block the entire group's net metrics, never a selected-subset mean.
- Equal aliases in different feeds stay separate; pooling does not claim independent instruments.
- Missing exits suppress drawdown instead of invented chronology; ties use record IDs.
- Repeated records and reserved aggregate paths cannot silently multiply the sample.

## File responsibilities

- Create `services/research/metrics.py`: `summarize(records: Sequence[CostedTrade], *, group_by: tuple[str, ...]) -> MetricsReport`.
- Create `tests/research/test_metrics.py`: hand-valued arithmetic, grouping, lifecycle, time uncertainty, JSON, import isolation and integration tests.
- Create `docs/research/baselines/2026-12-02-offline-metrics.json`: additive approved source scope, linked to the preserved G0 and 7–9 manifests.
- Create `docs/research/2026-12-02-historical-metrics.md` and focused evidence documents: results, review, rulings, integration record and limits.
- Use `.superpowers/sdd/2026-12-02-historical-metrics/` for this plan's ledger and immutable raw evidence. Do not change old workspaces.

### Task 10: Normalized metrics and failure cohorts

**Files:** Create `services/research/metrics.py`, `tests/research/test_metrics.py`; add a new baseline manifest, never overwrite G0 or 7–9 evidence.

**Interfaces:** Consume existing `CostedTrade`, `TradeRecord`, `EventTime`, and `MetricsReport` contracts unchanged. Required group dimensions: `strategy`, `variant_id`, `scenario`, `path`. Optional dimensions: `source`, `broker_symbol`, `canonical_symbol`, `asset_class`, `timeframe`, `direction`, `entry_year_utc`, `session`, `killzone`.

- [ ] **Step 1: Write failing tests.** Hand-valued closed R `[2,-1,0]`, open, not-entered and censored records. Assert closed=3, open=1, expectancy=1/3, PF=2, DD=1, win rate=1/3, payoff=2, total R=1, known explicit zero costs, separate native/sample statuses and opportunities.
- [ ] **Step 2: Verify RED.** Run the inherited guarded launcher for `tests/research/test_metrics.py -q`; assert failures identify the absent metrics API, not broken fixtures.
- [ ] **Step 3: Implement pure metrics.** Eligible closed trades alone form the R sample. Missing gross/net observations block the respective full-cohort summary. Return nulls with reasons for undefined metrics. Separate per-series metrics from explicitly exploratory pooling. Sort exit curve by upper UTC and record ID; label interval approximation, omit unknown instants, suppress DD if chronology is incomplete. Year grouping requires the whole entry interval in one year. Tags absent from records remain unknown, without heuristics.
- [ ] **Step 4: Verify GREEN and regressions.** Arithmetic/empty/all-win/all-loss/breakeven, strict JSON, incomplete costs, unknown/interval dates and durations, equal exits, concurrent trades, repeated inputs, variants/scenarios/paths, equal feed aliases, pooled diagnostics, legacy statuses and import isolation must pass. Run contracts/costs as focused regressions. Refresh only the new additive manifest and verify preserved artifacts.
- [ ] **Step 5: Commit.** `git add services/research/metrics.py tests/research/test_metrics.py docs/research/baselines/2026-12-02-offline-metrics.json`; `git commit -m "feat(research): report normalized performance and failure cohorts"`.

## Review, verification and integration

- [ ] One independent review of this task from its recorded BASE to implementation HEAD, informed by the existing branch context but not attributed retroactively to 7–9.
- [ ] Re-grade findings; Critical/Important enter one material TDD fix pass; minors are documented and deferred.
- [ ] Execute full research and general suites with the inherited guarded launcher, preserving complete logs; compare named general failures/collection errors to preserved baselines. A matching red inventory is not a green project or causal proof.
- [ ] Publish the review, results, exhaustive rulings and deferred minors; seal a new evidence receipt without overwriting old evidence.
- [ ] Check origin and both worktrees before integration. Never force-push or discard concurrent changes. Push the research branch, merge into the confirmed destination and push that destination only after its verification.
- [ ] Preserve evidence and other worktrees; remove only explicitly enumerated disposable artifacts created by this task. Verify final Git state and remote commit IDs.
