# Historical Evaluation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task, inline/TDD, with one independent whole-delivery review. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver Tasks 11A–11C, verify causal partitions, common-week bootstrap and quality-aware classification, then present G3 for human acceptance without advancing to Tasks 12–14.

**Architecture:** Add pure evaluation functions over the existing immutable contracts in `services/research/evaluation.py`. Consume the complete `QualityIndex` and predeclared `CohortSpec` explicitly; never reconstruct missing jobs from surviving trades. Keep strategy, variant, path, physical series and cost scenarios separate, and leave `summarize(...)`, contracts, runner and native engines unchanged.

**Tech Stack:** Existing Python 3.14, standard library, installed NumPy and pytest; no installs or downloads.

**Spec:** `docs/superpowers/specs/2026-12-01-historical-research-design.md`, §§9, 10, 12 and 14; Tasks 11A–11C in `docs/superpowers/plans/2026-12-01-historical-research.md`. Subsequent G2 authorization: `docs/research/2026-12-03-historical-g2-approval.md`.

## Global Constraints

- “Não alterar comportamento, configurações, treinamento, execução, filas, alertas ou persistência do live.”
- “Não escrever, migrar ou aplicar retenção em `data/ops.sqlite` ou em qualquer armazenamento operacional.”
- “Não usar o cache recente como substituto do histórico solicitado e não fabricar dados quando faltar histórico.”
- “Manter o backtest legado e seus contratos públicos intactos; a nova capacidade será aditiva em `services/research/`.”
- “Usar Python e dependências já declaradas; armazenamento inicial em SQLite e arquivos de manifesto, sem exigir Parquet, DuckDB ou serviços novos.”
- “O pacote offline deve importar e executar sem MetaTrader5 instalado; somente o provedor de aquisição pode importar o SDK, de forma tardia.”
- “Conservar timestamps de origem e representar instantes internos em UTC; nunca inferir a regra histórica pelo offset atual da máquina ou do terminal.”
- “Nenhum resultado histórico autoriza treinamento operacional, promoção de parâmetros ou ordens reais.”
- The original documentary-only restriction was superseded only for expressly authorized batches; this batch is 11A–11C, not 12–14 or G5.
- Preserve the inherited offline launcher, network/MT5/store sentinels and provenance checks. No credentials, operational `.env`, real MT5, acquisition/campaigns, installs or downloads.
- G2 was accepted on December 3, 2026 for DST and both restricted ICT modes. `native_input_parity` remains diagnostic with historical fidelity `unverified`; `historical_verified` requires documented UTC/zero offset throughout context, evaluation and tail. Operational parity remains `not_claimed`; no EET/EEST expansion.
- Do not reopen Task 10, fix unrelated legacy failures or the four deferred minors, alter other worktrees, or overwrite prior evidence. No new push/merge authorization exists.

## Review Focus

- A cost scenario copy must not multiply the native sample; duplicate identities and inconsistent copies must fail closed (11A identity tests, 11C paired-cost tests).
- A partial first/last week or a long empty interval must stay in the common UTC grid; an interval crossing Monday must not acquire a guessed entry week (11B grid/ambiguity tests).
- A zero-signal failed member, a context defect before holdout, or incomplete M5 supplied to native replay must not disappear through trade-only filtering (11C inventory/scope tests).
- A causal subgroup or a repeated canonical instrument across feeds must not erase expected members, choose a primary retrospectively or inherit another subgroup's confidence interval (11C filters/primary-series tests).
- Missing/nonfinite/incoherent net observations and sparse resamples must not become a favorable or unfavorable result through survivor selection or numerical overflow (11B coverage/numerical tests, 11C thresholds).

---

## Authorization, baseline and execution boundary

The user approved G2 and the sequence through presentation of G3. Execution method is already chosen: native inline implementation with TDD, followed by one independent read-only review of the whole new delivery. Save and self-review this plan, then wait for the user's plan review before implementation; do not ask them to choose the method again.

Planning HEAD: `2eebab8c68dec63af739c8743fda94bb0a6c2f1b`, branch `research/historical-offline-g1`. Record the actual implementation BASE after approved planning documents are committed; do not silently change the source baseline or use another checkout. Verify the working tree before each bounded write/commit and preserve any concurrent user changes.

Historical authorities remain immutable: G0, adapter/clock/cost/runner handoffs, Task 10 review and closure receipts. The prior source manifest is `docs/research/baselines/2026-12-02-offline-metrics.json` (570 Python sources). A new additive manifest must preserve the approved baseline identity and every inherited source hash, adding only this delivery's declared Python sources. It does not retroactively rewrite earlier approvals.

## File responsibilities

| Action | Path | Responsibility |
| --- | --- | --- |
| Create | `services/research/evaluation.py` | Pure partition, weekly bootstrap, scoped quality and evaluation API; no I/O/replay |
| Create | `tests/research/evaluation_fixture.py` | Typed synthetic protocols, costed rows, jobs and cohorts; reuse `cost_fixture.trade`, not engine-generated expectations |
| Create | `tests/research/test_partitions.py` | Event membership, embargo, purge, identities and immutability |
| Create | `tests/research/test_bootstrap.py` | UTC grids, exact hand examples, shared resampling and numerical/JSON limits |
| Create | `tests/research/test_quality_scopes.py` | Complete expected-job inventory and conservative causal propagation |
| Create | `tests/research/test_evaluation.py` | Predeclared cohorts, paired costs, thresholds, primary series and classifications |
| Create | `docs/research/baselines/2026-12-03-offline-evaluation.json` | Additive declared-source manifest, linked to preserved predecessors |
| Create | `docs/research/2026-12-03-historical-evaluation.md` | Final handoff, API/schema, review, all rulings, limits and G3 request |
| Create | `docs/research/evidence/2026-12-03-offline-evaluation-*.md` | Independent review, verification and preservation evidence, each published once |
| Create | `.superpowers/sdd/2026-12-03-historical-evaluation/` | New execution ledger, snapshots, RED/GREEN logs and verification receipts |
| Preserve | `contracts.py`, `metrics.py`, `runner.py`, costs/adapters/engines and their existing tests | Existing authorities; no incidental changes |

## Shared interface and schema decisions

These definitions fill previously unspecified `Config` payloads; they do not change any dataclass or existing API. Config containers become immutable through the existing models and serialize through `to_jsonable`/`canonical_json` with no NaN/Infinity. Unknown input configuration keys are errors, not ignored options.

### Identity, events and protocol

- A costed observation identity is `(scenario, record_id)`. The same native record may appear once per scenario; every copy of its `TradeRecord` must be identical. Duplicate observation identities raise `ResearchError('duplicate_record')`; conflicting native copies raise `inconsistent_scenario_records`. Empty record/scenario identities and aggregate paths (`all`, `*`, including surrounding whitespace in this new API) are rejected, without changing the deferred metrics guard.
- `EventTime` is authoritative. Only when absent may an integer scalar supply an exact event. A scalar inconsistent with a supplied event raises `inconsistent_event_time`; it cannot replace uncertainty. Do not mutate rows, statuses or tags. Reasons use `canonical_json([scenario, record_id])` keys so scenario copies never overwrite one another.
- Validate protocol at each public entry: development ends at or before holdout starts; embargo is an integer >=0; seed is an integer; resamples/min_closed/min_nonempty_weeks are positive integers; valid fraction is finite in `(0,1]`; reject bools as integers. Only `entry_utc`/`entry_locked` are supported. Invalid settings raise `invalid_evaluation_protocol`, not an accidental exception or silent default. `primary_series` cannot contain duplicate keys.
- Defaults remain seed `20261201`, resamples `2000`, valid fraction `0.95`, min closed `100`, min nonempty weeks `20`. Splits/filters/primaries are supplied before evaluation, not optimized here. `TimeRange` is half-open; `EventTime` has inclusive bounds.

### `RecordPartitions`

Keep the six existing tuple fields. Every input observation belongs to exactly one field and has a reason in `reasons`; rows are deterministically ordered by scenario/record ID. A decision-only opportunity belongs by decision, but never contributes R. The outer observation span is `[development.start, holdout.end)`; any gap between splits is outside both samples, not a new split.

Priority: (1) fully outside/context-only and carry-in to the outer span; (2) development-origin entered observations whose entry/life reaches holdout, then development embargo; (3) uncertain split boundaries; (4) unequivocal development/holdout membership; (5) remaining outside. Purging an unknown lifetime of an entered development trade is conservative and never requires reading its future R; a genuine decision-only nonentry has no position lifetime to purge. `entry` in the tail yields `outside`/`boundary_crossing`; uncertain events crossing a boundary yield `censored`. Preserve native and adapter sample statuses separately from these partition assignments.

### `WeeklyBlocks` and `BootstrapResult`

- `weeks` is every Monday 00:00 UTC whose week intersects holdout, including empty weeks and partial extremes. Use integer epoch arithmetic (1970-01-05 Monday anchor), not local time.
- `weekly_blocks` first applies `partition_records`, even when passed a full run. It includes R only for holdout rows with normalized `status='closed'` and `sample_status='eligible'`, finite positive initial risk and finite gross R. Invalid closed observations remain counted with a blocking reason, not silently excluded. Open/nonentry/censored/outside rows remain available in evaluation denominators, not bootstrap R.
- Group key `g = canonical_json([strategy_id, variant_id, path, scenario])`; physical key `s = canonical_json(SeriesKey)`. `groups[g]` contains `dimensions`, `by_series[s]` and `pooled_trade_diagnostic`. The last two use the same leaf schema: `closed_count`, `assigned_count`, `nonempty_weeks`, `counts` (one integer per week), `net_sums_r` (one finite number or null per week), `net_observed_counts`, `ambiguous_record_ids`, `reasons`. `by_series[s]` also carries `series`. Pooled leaves sum series by week; they never claim portfolio equity or independent instruments.
- Missing net/cost provenance/coherence follows the existing I1 standard in `metrics._cost_reason`: finite cost/net, nonnegative cost (net R may be negative), correct `entry_locked` scenario, nonempty rule/instrument/provenance identities, and gross-cost≈net within four times the sum of operand ULPs. Reuse that pure helper read-only rather than duplicating a weaker rule or changing metrics. Validate finite positive native risk separately.
- Any original-sample missing/invalid net, invalid closed record or ambiguous entry week blocks that leaf's entire net interval; do not bootstrap a selected complete subset. Empty weeks have count/sum zero, not missing cost. An ambiguous trade remains in closed denominators and `ambiguous_record_ids`, but has no invented weekly assignment. Store top-level ambiguous native IDs uniquely; leaf IDs retain scope.
- `bootstrap_expectancy` draws exactly `resamples × len(weeks)` indices with a local `random.Random(seed)`, `randrange(len(weeks))` in row-major order. One matrix is reused across all groups/series/scenarios, with no global RNG mutation. Every draw computes total sampled R / total sampled trade count, never the mean of weekly means.
- `intervals[g]`, `valid[g]`, `invalid[g]`, `reasons[g]` each contain `by_series[s]` and `pooled_trade_diagnostic`; interval leaves are `{lower_r, upper_r, expectancy_r}`, count leaves are integers, reason leaves are lists of stable codes. Quantiles use installed `numpy.quantile(..., [0.025, 0.975], method='linear')`. No-trade draws are invalid; original-sample coverage failure invalidates all draws for that leaf. Intervals are null below `ceil(resamples * min_valid_resample_fraction)` valid draws, calculated without floating threshold drift.
- Guard nonfinite sums/conversions and report `numeric_overflow`/null without silently dropping trades. Exact intermediate arithmetic may use `Fraction`; no promise to serialize an unrepresentable total. Check manually supplied `WeeklyBlocks` dimensions/array lengths/count consistency before bootstrap and raise `invalid_weekly_blocks` on contradiction.

### Cohort filters, expected inventory and primaries

- `CohortSpec.series` lists scored physical series, not an inferred surviving universe. It must be nonempty/unique. Strategy/variant/path/cohort ID are explicit nonempty single values. Cohort IDs are unique. Malformed declarations raise `invalid_cohort`; never accept `path=all` or pool variants.
- `causal_filters={}` is valid. The only supported optional keys are `where` and `series_metadata`. `where` maps `direction`, `entry_year_utc`, `session`, `killzone`, `canonical_symbol`, `asset_class` to nonempty lists of accepted scalar values: OR within a field, AND between fields. Year values are integers or `unknown`; other values are nonempty strings. No return, exit/outcome, future regime or arbitrary expression filters. Unknown keys/types raise `invalid_cohort`.
- Direction comes from the record; entry year requires the entire entry event in one UTC year; missing/ambiguous labels are `unknown`. Session/killzone use recorded causal tags, preserving literal `none` if present. `series_metadata` is a list of `{series, canonical_symbol, asset_class}` from frozen caller-supplied metadata, unique per scored series; it supplies canonical/class labels even for a no-trade member. Never infer aliases/classes from spelling or current configuration. Missing metadata remains `unknown`.
- Record predicates never shrink the expected job inventory or erase quality. A session/year filter does not prove that an earlier context defect is irrelevant. Cohorts containing multiple physical series need complete canonical metadata and exactly one selected series per canonical instrument, present in `protocol.primary_series`. Additional aliases/feeds stay in separately declared diagnostic cohorts; do not auto-drop them or select a primary after seeing returns. One-series cohorts do not claim cross-instrument independence.
- Match an expected member to `JobCoverage` by physical instrument, and require its scored series in dependencies and its path in paths. Retain zero-trade jobs. Missing coverage produces scoped `missing_expected_job`/`missing_job_dependency`/`missing_job_path`; multiple jobs for the same expected physical instrument produce blocking `ambiguous_expected_job`, not an arbitrary winner. Duplicate job IDs, dangling job references and contradictory series/job identities raise `invalid_quality_index` rather than disappear.
- Noncomplete jobs are not implicitly healthy. An `error`, `pending` or unrecognized status blocks matching cohorts. For `partial`, use declared blocking issue scopes only when they explain the partial job; if no blocking issue explains it, synthesize `unexplained_partial_job`. A defect explicitly confined to another variant/path need not block a demonstrably independent cohort.
- Scope `None` is wildcard; `'*'` is also explicit wildcard for string scope fields. Otherwise match strategy/variant/path/job literally and series against **all matched job dependencies**, not just the scored timeframe. Global issues apply to all cohorts. Keep warnings visible; only blocking severity prevents automatic conclusions.
- Respect explicit native path evidence: `missing_m5` scoped to `m5` with `dependent_paths=['m5']` does not block `limit`; supplied `incomplete_m5` advertises both `limit` and `m5` and blocks both. A timeframe alone never proves independence. Conflicting explicit path/evidence scopes fail closed, not by intersection that discards the issue.
- Existing contracts have no formal certificate for temporal causal reach. In this delivery, an issue interval and `JobCoverage.causal_intervals` are diagnostic, not sufficient proof to trim a quality block. Temporal/context/clock defects without demonstrated narrower dependency apply to the entire affected job, including context/tail outside entry dates. Do not invent a new certificate protocol or whitelist intervals to obtain a conclusion.

### `EvaluationResult`

`cohorts[cohort_id]` contains `declaration`, `classification`, `reasons`, `quality_issues`, `expected_jobs`, `denominators`, `partitions`, `scenarios`, `descriptive_by_entry_year_utc`, `limitations`. `expected_jobs` includes each scored series, physical job ID/status or missing marker, and all causal dependencies. `partitions` reports counts and observation identities, not altered native records. Denominators include expected/matched/failed/missing jobs, native records once across scenarios, states/sample statuses, eligible closed, cost-observed/unknown, ambiguous-week counts, and nonempty weeks per scenario/series. Do not count scenario copies twice.

`scenarios[baseline|stress]` reports the aggregate cohort interval/counts and per-series diagnostics using the bootstrap schema, plus explicit missing/mismatch reasons. Reaggregate weekly sums/counts for the declared cohort and resample with common indices; never average individual-series confidence limits. Annual descriptive output uses the unchanged public `summarize` with mandatory dimensions plus `entry_year_utc`, serialized through `to_jsonable`; `unknown` stays visible. Predeclared year-set cohorts represent eras without a new era inference engine. Limitations state scenario-cost assumptions, trade-R/nonportfolio meaning, concentration by series, diagnostic/exploratory selection limits and no live authorization.

Classification applies only to declared strategy/variant/path/cohort:

1. Any relevant blocking quality, ambiguous week, invalid original sample or incomplete baseline net coverage => `inconclusive`.
2. Baseline requires >=`min_closed`, >=`min_nonempty_weeks`, and >=minimum valid resamples. If sufficient and `upper_r < 0`, return `unfavorable`. Stress is not independently required for this baseline-negative rule, but supplied contradictory scenario copies or relevant blocking cost-quality issues still block it.
3. `favorable_conditional` additionally requires a complete stress sample with exactly matching native record IDs/TradeRecords, sufficient stress resamples and `lower_r > 0` in both baseline and stress. Scenario counts are never added.
4. All other cases, including zero bounds, absent scenarios/holdout observations, gross-only, small samples or unresolved primary selection => `inconclusive`. Metadata cannot authenticate actual preregistration; no campaign registry is built before Task 12.

## Task 11A: Causal partitions, boundaries and purge

**Completed locally:** `b085d9c` and manifest `76de01f`; task-done 165 passed,
1 skipped, exit 0. The original step text below remains the approved checklist;
the execution ledger and final evidence record each completed step. Actual target
snapshot contained 47 paths, not the historical 46 mentioned in Step 1.

**Files:** Create `services/research/evaluation.py`, `tests/research/evaluation_fixture.py`, `tests/research/test_partitions.py`; begin the new ledger/snapshots and additive manifest for these sources.

**Interfaces:** Consume unchanged `CostedTrade`, `EvaluationProtocol`, `RecordPartitions`, `EventTime`, and `clock.event_in_range`. Produce `partition_records(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> RecordPartitions`. Fixture helpers: `protocol(**changes) -> EvaluationProtocol` defaults to the B/30-day/one-day-embargo split below; `record(name, *, decision, entry, exit, scenario='baseline', cost_r=0, **trade_changes) -> CostedTrade` wraps `cost_fixture.trade` with explicit matching synthetic provenance and `net_r=gross_r-cost_r`; `job(name, series, *, status='complete', paths=('main',), dependencies=None) -> JobCoverage` uses the series' physical instrument and defaults dependencies to that series; `cohort(name, series, *, strategy='fixture', variant='base', path='main', filters=None) -> CohortSpec` uses the supplied tuple of scored series and an empty filter map by default. Use immutable `replace`, never live resources.

- [ ] **Step 1: Snapshot the approved implementation starting point.** Record BASE, Git status, source hashes, existing evidence paths/hashes and the 46-path target-worktree inventory read-only in the new workspace; do not run old creation/seal modes. Capture the focused prechange baseline with `py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research/test_contracts.py tests/research/test_costs.py tests/research/test_cost_regimes.py tests/research/test_metrics.py -q` and retain command, exit, duration and source state. No baseline run is needed for this planning-only change.
- [ ] **Step 2: Write failing partition tests.** Set `B=2025-07-01T00:00:00Z`, development `[B-30d,B)`, holdout `[B,B+30d)`, embargo `86400`. `test_development_trade_crossing_holdout_is_purged`: decision/entry June 29, exit July 2 => purged; exit exactly B or unknown/open => purged; exit B-1 => development. `test_decision_and_entry_on_opposite_sides_are_never_holdout_trade`: decision June 30/entry B => purged, not holdout. `test_embargo_intersects_decision_or_entry`: either event intersects `[B-86400,B)` => purged; an event ending one second earlier is not embargoed. `test_interval_touching_boundary_is_not_forced_into_split`: entry `[B-1,B]` or unknown split membership => censored unless development-purge priority applies. Decision-only nonentries count by decision. Test outer carry-in, context exit before development, tail entry/boundary_crossing, tail decision, gaps, missing decisions and exact half-open endpoints.

  ```python
  parts = partition_records(rows, p)
  assert ids(parts.purged) == {'crossing', 'unknown_exit', 'opposite_sides'}
  assert ids(parts.holdout).isdisjoint(ids(parts.purged))
  assert sorted(observation_ids(parts)) == sorted((r.scenario, r.trade.record_id) for r in rows)
  assert canonical_json(rows) == before_json
  ```

  Add `test_cost_scenarios_share_native_partition_without_identity_collision`, `test_duplicate_observation_is_rejected`, `test_conflicting_native_scenario_copy_is_rejected`, `test_event_interval_overrides_scalar_uncertainty`, `test_protocol_rejects_invalid_bounds_thresholds_and_policies`, and `test_partitions_roundtrip_strict_json`. Assert codes from the shared decisions, no duplicate observation across six fields and no native/status mutation.
- [ ] **Step 3: Confirm RED.** Run `py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research/test_partitions.py -q`. Expected: missing evaluation API, not fixture/import/sentinel failure. Log actual failures before implementation.
- [ ] **Step 4: Implement `partition_records(...)` and its private validation/event helpers.** Use the priority and reasons above; purge an entered development trade's lifetime when exit upper reaches B or is unavailable, without consulting R. Never transfer development-origin entries into holdout or change the engine's native/sample status; decision-only nonentries are not purged for a nonexistent exit.
- [ ] **Step 5: Confirm GREEN and focused regressions.** Repeat partition tests plus `tests/research/test_contracts.py`, `tests/research/test_costs.py`, `tests/research/test_metrics.py` through the same launcher; all selected tests must pass, apart from an already documented platform skip. Include empty input, input-order invariance and immutable JSON roundtrips. Update only the new additive source manifest and verify preserved hashes.
- [ ] **Step 6: Commit 11A locally.** Stage only declared 11A files, new manifest and this batch's ledger/document changes. Commit `feat(research): partition uncertain events and purge holdout crossings`; record actual hash. No push/merge.

**Deliverable:** Disjoint causal observation partitions with honest uncertainty and no reset/replay of strategies.

## Task 11B: Entry-week blocks and common bootstrap

**Completed locally:** `29c2079`; task-done 197 passed, 1 skipped, exit 0.
Numeric leaf equality is semantic (`4` equals `4.0`), not JSON lexical equality.

**Files:** Modify `services/research/evaluation.py`, `tests/research/evaluation_fixture.py` only as needed; create `tests/research/test_bootstrap.py`; extend only the new source manifest/ledger.

**Interfaces:** Consume Task 11A's `partition_records` and unchanged `WeeklyBlocks`/`BootstrapResult`. Produce `weekly_blocks(records: Sequence[CostedTrade], protocol: EvaluationProtocol) -> WeeklyBlocks` and `bootstrap_expectancy(blocks: WeeklyBlocks, protocol: EvaluationProtocol) -> BootstrapResult` with the shared schemas.

- [ ] **Step 1: Write failing week/grid and arithmetic tests.** `test_cross_week_trade_belongs_only_to_entry_week`: decision June 28, 2026, entry June 29, exit July 6 => all R in June 29 week, if decision/entry both in holdout. `test_interval_spanning_monday_has_no_forced_week`: Sunday 23:59–Monday 00:01 => ambiguous ID, no assignment, closed count retained and interval null. `test_partial_and_empty_weeks_remain_in_grid`: holdout Wednesday June 24–Wednesday July 8, 2026 => Monday starts June 22, June 29, July 6, even if only the middle week has trades. Include negative epoch weeks, a one-second holdout and exact Monday boundaries.

  `test_bootstrap_uses_trade_weighted_ratio_not_weekly_mean`: two weeks with R `[2,2]` and `[-1]` have original expectancy `1`, not `0.5`. A hand-built, validated block and a stub local RNG produce these rows:

  ```python
  assert result.indices == ((0, 0), (1, 1), (0, 1))
  assert leaf['expectancy_r'] == pytest.approx(1)
  # Draw expectancies [2, -1, 1]; sorted [-1, 1, 2], linear quantiles.
  assert leaf['lower_r'] == pytest.approx(-0.9)
  assert leaf['upper_r'] == pytest.approx(1.95)
  ```

  Add `test_bootstrap_uses_common_weeks_across_symbols_and_scenarios` (identical matrix, no independent per-group draws), `test_same_seed_is_repeatable_and_does_not_mutate_global_rng`, `test_no_trade_draw_is_invalid_not_zero`, `test_incomplete_original_net_sample_cannot_bootstrap_survivors`, `test_nonfinite_or_overflow_has_null_with_reason`, `test_invalid_weekly_blocks_are_rejected`, `test_variants_and_paths_never_collapse`, and strict JSON/roundtrip tests. Test I1-incoherent net, unknown costs and invalid risk without reducing original closed denominators.
- [ ] **Step 2: Confirm RED.** Run the inherited launcher for `tests/research/test_bootstrap.py -q`; expected absent weekly/bootstrap API or missing required behavior, not fixture errors.
- [ ] **Step 3: Implement `weekly_blocks(...)` and `bootstrap_expectancy(...)`.** Use the fixed UTC grid and single local RNG matrix. Preserve empty weeks and ambiguity, sum per-trade net values/counts before division and apply linear quantiles only to valid draws. Keep per-series/pooled diagnostics separately labeled. Do not insert a chart/report/CLI or replace the existing metrics API.
- [ ] **Step 4: Confirm GREEN with 11A regressions.** Run both new suites plus contracts/costs/metrics via the guarded launcher. Explicitly assert `valid + invalid == resamples`, exact matrix dimensions, no survivor intervals and repeatable strict JSON. Extend and verify the additive manifest and preserved hashes.
- [ ] **Step 5: Commit 11B locally.** Stage only declared 11B changes; commit `feat(research): bootstrap common entry-week blocks without sample inflation`. Record the hash; do not push.

**Deliverable:** Reproducible common-week uncertainty, not evidence that 100 trades/20 weeks guarantees statistical power.

## Task 11C: Scoped quality and declared-cohort classification

**Completed locally:** `3d14a1a`; task-done 275 passed, 1 skipped, exit 0.
One material TDD correction pass followed the independent review in `7b1af53`;
focused correction GREEN was 157 passed. No second review was performed.

**Files:** Modify `services/research/evaluation.py`, fixture and new manifest; create `tests/research/test_quality_scopes.py`, `tests/research/test_evaluation.py`.

**Interfaces:** Consume Tasks 11A/B, immutable `QualityIndex`, `JobCoverage`, `QualityIssue`, `CohortSpec`, public `summarize` and its unchanged net-integrity helper. Produce `quality_for_cohort(quality: QualityIndex, cohort: CohortSpec, protocol: EvaluationProtocol) -> tuple[QualityIssue, ...]` and `evaluate(records: Sequence[CostedTrade], protocol: EvaluationProtocol, *, quality: QualityIndex, cohorts: tuple[CohortSpec, ...]) -> EvaluationResult`. No registry/adapter lookup or implicit I/O.

- [ ] **Step 1: Write failing quality/inventory tests.** `test_failed_zero_trade_member_blocks_declared_cohort_only`: jobs A complete/B error, records only A; A+B blocks, A alone does not; denominators still show B. `test_missing_expected_job_cannot_disappear`, `test_missing_dependency_or_path_blocks`, `test_multiple_jobs_for_one_member_are_not_arbitrarily_selected`, `test_partial_job_requires_explanatory_scoped_issues`, `test_global_blocking_and_warning_scopes`, `test_invalid_inventory_references_fail_closed`. Test strategy/variant/path wildcards and unrelated instruments explicitly.

  `test_missing_m5_does_not_block_independent_limit_cohort` uses the existing adapter-shaped `missing_m5`, `path='m5'`, `dependent_paths=['m5']`. `test_supplied_incomplete_m5_blocks_limit_and_m5` uses both advertised paths and an H1-scored cohort whose job also depends on M5. `test_clock_or_context_issue_without_causal_proof_covers_job` keeps a pre-holdout interval blocking even when it misses all observed entries; `causal_intervals` and a bare evidence boolean are not proof. Conflicting path claims must not suppress an issue.
- [ ] **Step 2: Confirm quality RED.** Run the inherited launcher for `tests/research/test_quality_scopes.py -q`; expect absent `quality_for_cohort`, not unrelated code failures.
- [ ] **Step 3: Implement `quality_for_cohort(...)`.** Match the complete expected inventory and all physical dependencies, retain warnings and synthesize missing/incomplete-inventory blocking issues with stable evidence. Sort/deduplicate issues deterministically by canonical serialized value. Apply conservative temporal propagation and explicit existing M5 path evidence without changing producers/contracts.
- [ ] **Step 4: Confirm scoped-quality GREEN.** Repeat the quality suite plus partitions/bootstrap; all relevant tests pass and independent cohorts remain independently evaluable.
- [ ] **Step 5: Write failing evaluation tests.** Build 100 closed synthetic records over exactly 20 nonempty weeks, with scenario-paired explicit costs and healthy expected jobs. Constant baseline/stress net `+1` => both bounds `+1` and `favorable_conditional`; constant baseline net `-1` => upper `-1` and `unfavorable` when quality suffices. Add the following boundary cases without large random-fixture uncertainty:

  ```python
  assert verdict(closed=99, nonempty_weeks=20) == 'inconclusive'
  assert verdict(closed=100, nonempty_weeks=19) == 'inconclusive'
  assert enough_valid(1899, resamples=2000, fraction=0.95) is False
  assert enough_valid(1900, resamples=2000, fraction=0.95) is True
  assert classify_bounds(baseline=(0, 1), stress=(1, 1)) == 'inconclusive'
  assert classify_bounds(baseline=(-1, 0), stress=(-2, -1)) == 'inconclusive'
  assert classify_bounds(baseline=(1, 1), stress=(-1, -1)) == 'inconclusive'
  ```

  `verdict`, `enough_valid` and `classify_bounds` above are test-local helpers constructing public evaluator/block results, not additional public APIs. Stub bootstrap results only for exact 1899/1900 validity and bound-edge classification tests; separate unmocked end-to-end tests exercise the real 2000-draw pipeline.

  Add `test_classifications_require_scoped_quality_and_matching_cost_samples`, `test_baseline_negative_rule_does_not_invent_stress_requirement`, `test_missing_or_fabricated_net_blocks_both_automatic_conclusions`, `test_gross_only_is_inconclusive`, `test_ambiguous_entry_week_blocks_classification_not_description`, `test_zero_signal_clean_cohort_is_inconclusive_not_unfavorable`, `test_scenario_copies_do_not_double_denominators`, `test_cohort_filters_are_causal_and_do_not_erase_expected_jobs`, `test_duplicate_aliases_without_declared_primary_block_pooling`, `test_cross_series_interval_uses_aggregate_draws_not_mean_limits`, `test_annual_unknown_and_predeclared_era_diagnostics`, and `test_evaluation_is_pure_repeatable_and_strict_json`.

  Test unknown filter keys/outcome predicates, inconsistent scenario TradeRecords, missing baseline IDs, duplicate cohort IDs, complete vs missing canonical metadata, a primary not in protocol, and two variants/ICT paths in separate cohorts. A cohort listing aliases beyond its selected primaries blocks instead of silently selecting survivors. Check native counts once across scenarios, scoped cost coverage, all six partition counts and no funded-equity claim. Include isolated-process import under the inherited sentinels.
- [ ] **Step 6: Confirm evaluation RED.** Run the inherited launcher for `tests/research/test_evaluation.py -q`; preserve expected missing evaluator/behavior failures.
- [ ] **Step 7: Implement `evaluate(...)` and private cohort/readiness helpers.** Validate declarations, join expected jobs independently of records, partition/filter the scored rows, calculate shared-week results, enforce original-sample net/primary guards and apply the strict classification rules. Preserve descriptive annual/state/partition data and reasons even when classification is blocked. No campaign/CLI/artifact implementation.
- [ ] **Step 8: Confirm GREEN and focused integration.** Run all four new test files plus contracts/costs/metrics and runner tests through the inherited launcher. Add one small existing-fixture runner→QualityIndex→evaluate integration test in `test_evaluation.py`, using a declared synthetic registry/dataset and explicit costs, not MT5 or a native research campaign. Verify no absent member can be reconstructed from records. Update/verify the new additive manifest after all new Python sources, including fixture/tests, exist.
- [ ] **Step 9: Commit 11C locally.** Stage only declared 11C changes; commit `feat(research): classify declared cohorts using scoped quality`. Record the actual hash; do not push/merge.

**Deliverable:** Auditable quality-aware research triage with separate paths/scenarios and no automatic G3 or live approval.

## Independent review, final verification and G3 handoff

- [x] Load `requesting-code-review` and dispatch one new independent read-only reviewer for the recorded BASE→implementation HEAD, using the approved native method. Supply spec/plan, G2 domain, interfaces, logs, changed-file list and prior handoffs as historical constraints. Review 11A–11C and their interaction with costs/runner/metrics, not a reacceptance of Task 10. Reviewer must not modify sources, run acquisition, push or seal old evidence.
- [x] Preserve the original review verbatim. Re-grade findings; address Critical/Important findings in one material TDD correction pass, logging RED→GREEN and focused regressions. Record minors/deferred items and every new ruling with its cost if wrong; do not claim a second review if only executor verification occurred. Unresolved material findings block presentation as ready for acceptance.
- [x] Load `verification-before-completion`. On the final source state, run `py -3.14 -B .superpowers/sdd/2026-12-02-historical-offline-7-9/spawn_offline_pytest.py tests/research -q` and the same launcher with `-q --continue-on-collection-errors` for the project. Use separate complete logs with command, HEAD/source hashes before/after, exit status and duration. No parallel full-suite runs, weakened sentinels, operational fixture changes or test-result assertions before completion.
- [x] Compare named failures/collection errors with preserved original, 7A, 7–9 and metrics inventories. Historical metrics evidence was research `486 passed, 1 skipped`, project `87 failed, 1692 passed, 4 skipped, 11 warnings, 6 errors`; these are past observations, not promised current results. Investigate any nominal addition/removal before concluding; do not incidentally fix legacy failures. Equal names do not prove equal causes or a regression-free project.
- [x] Verify every inherited source hash and evidence snapshot; ensure source changes are confined to declared new evaluation/test files. Reconcile actual new paths in the additive manifest; run the existing code-fingerprint verification tests. Check final diff/whitespace only for this delivery, without normalizing preserved review files. Confirm other worktrees/target paths unchanged against their snapshots.
- [x] Publish a new handoff and focused evidence documents with actual commands/results/commit IDs, original review, material fixes, exhaustive rulings, limitations and a new verified receipt. Never invoke old `publish_evidence.py`, `verify_evidence.py compare` or `close_integration.py seal` creation modes. Old closure verification, if needed, is read-only; do not repeat concluded Task 10 test runs for this plan's evidence.
- [x] Commit final documentation locally, verify final Git state and enumerate only disposable temporaries from this batch that may be removed after preservation. Do not delete evidence/data, alter other worktrees or integrate remotely without a separate authorization.
- [x] Present G3 with technical outcomes, remaining general-suite failures, unsupported/diagnostic ICT limits, deferred issues and the explicit request for human acceptance. **Stop.** Tasks 12–14 and G5 require subsequent authorization; do not infer approval from tests or from this sequence approval.

Documentary G3 submission is complete in the committed handoff's explicit request
for human acceptance; the final response repeats that submission. Documentation
commit `e97533c478e19e21ad7d2aeb5747684f97fea758` was read back: exactly seven
documentation/evidence paths, no source/test changes, all 62 inventoried artifacts
intact, clean index/worktree and fresh preservation verification exit 0.
This follow-up changes only the mutable plan's factual closing status. No disposable
temporary has been identified; preserve the branch, worktree and evidence workspace.
**G3 acceptance is still pending. No push/merge or Tasks 12–14 are authorized.**

## Planning self-review and execution status

Final source-state verification at `7b1af5372fbbfc6b23a79fc0feef753cb07e40f6`:
research **643 passed, 1 skipped**, exit 0; project **87 failed, 1849 passed,
4 skipped, 11 warnings, 6 errors**, exit 1. Four-baseline named inventories are
equal, with no causal-equivalence or all-regressions-absent claim. The helper-only
log adapter uses byte-preserving Latin-1 solely for this project log, whose
inventoried fields are ASCII; inherited reader/log bytes remain unchanged.
576 source hashes (570 inherited), 230 inherited artifacts, 47 target paths
and other-worktree HEADs/branches were verified. No suite rerun for publication.

The final package snapshots capture the pre-package checkpoint; packaging,
documentation-commit and presentation checkboxes below/above are updated only in
the mutable live plan after their actual results. Those live updates and the future
documentation commit identity are excluded from the receipt; the immutable snapshots
remain an honest record of their capture point, not a claim of later G3 acceptance.

Package creation and independent verification are complete: 62 artifact paths,
byte counts and hashes verified; comparison/receipt/test/manifest links and original
review intact. The ledger text snapshot normalizes one CRLF to LF; its exact produced
bytes are inventoried, and no textual difference from its capture input exists.
The plan snapshot matches its capture input exactly. No package was regenerated.
Receipt SHA-256: `8869967ef4c1433a9f8b9f1b944eecdaec27836c054c3584f8e2648d8cbe03ca`.
At package capture, documentation commit/read-back and the final response were
still pending. The documentary submission and commit verification are recorded
above; G3 remains pending explicit human acceptance.

- [x] Spec coverage mapped: §9→11A; §12 week/quantile requirements→11B; §12 inventory, primaries, sample and strict bounds→11C; §10 net integrity remains inherited; §14→review/G3 stop. Campaign registry/artifacts/CLI/benchmark intentionally remain in 12–14.
- [x] Type consistency checked against current `contracts.py`: unchanged dataclasses and exact five public signatures; nested Config schemas fixed above. No nonexistent dependency-by-path property is assumed.
- [x] Review Focus mapped to named tests in owning tasks; native/cost-copy identity, empty weeks, missing jobs, causal filters/aliases and numerical coverage each have explicit assertions.
- [x] Step/proportion review: tasks carry separate RED/GREEN cycles and local commits; no production implementation body is prescribed where interfaces/tests determine it. Conservative temporal handling and caller-supplied metadata limitations are explicit rather than hidden trust assumptions.
- [x] Human review of this saved plan confirms it captures the approved sequence: user replied “sim” on December 3, 2026; inline/TDD execution may begin within the stated boundaries.
- [x] Implementation/review/verification completed and G3 submission documented; explicit human acceptance remains pending.
