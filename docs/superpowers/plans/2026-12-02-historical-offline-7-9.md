# Historical offline research — remaining stages 7–9

**Authorization:** user request “implemente as etapas 7, 8 e 9”. This executes only original units 7B–7C, 8A–8B and 9A–9C; 7A is complete. Start: `0f714ffc116eff9c8a96d950e52b510565bb5fa0`.

**Spec:** `docs/superpowers/specs/2026-12-01-historical-research-design.md`.
**Binding detailed plan:** `docs/superpowers/plans/2026-12-01-historical-research.md`, tasks 7B–9C, including every test case and interface. This execution index supplements, not replaces, those briefs.

## Global constraints

Existing isolated worktree only. Additive research code; no changes to engines, operational config, training, stores, live/backtest APIs, or the delivered 7A. Exception authorized by the user's subsequent “sim”: extract only the pure replay boundary below, preserving `backfill.replay_symbol` compatibility. No installs, downloads, real MT5, campaigns, push, merge or cleanup. Preserve all earlier evidence and ledgers. No stages 10–14. Human G2 approval is not inferred from test results. Same-input parity is not historical or operational parity. Do not fix inherited suite failures or deferred minors incidentally.

Run tests with `py -3.14 -B .superpowers/sdd/2026-12-01-historical-research/offline_pytest.py`; retain full logs in this plan's own workspace. The inherited wrapper is read-only. Follow RED→GREEN per unit, commit each unit, then perform one independent review of this batch and one TDD fix pass for material findings. Final project-wide verification must report inherited failures by name, not claim a green project.

## Task 1: ICT native parity and import isolation (7B)

### Authorized prerequisite: minimal pure replay extraction

The earlier isolation stop remains a historical record, not a renewed authorization question. Move the existing replay algorithm, `TF_ORDER`, `_close` and `_freeze_causal_context` into `services/ict/replay.py`, without modifying engine or lifecycle rules. The pure entry point requires explicit `canonical` and `offset_for`; all other defaults remain native. It must not import config, calibration, storage, AI or worker modules. Keep `services.ict.backfill.replay_symbol`'s existing signature/defaults and resolve its legacy canonical/offset fallbacks in a thin compatibility wrapper. Preserve helper aliases for existing consumers. Research calls the pure entry point, not the wrapper.

TDD prerequisite: add `tests/research/test_ict_pure_replay.py`; run isolation in a fresh subprocess with config/storage/AI/MT5/runtime and operational file access prohibited, including context-enabled replay. Compare a nonempty replay against the pre-extraction algorithm and retain native regression tests. The subprocess test becomes stricter (no config/store definitions required); its operational sentinels are not relaxed. Record RED/GREEN under this plan's workspace. Commit extraction separately before finishing 7B. No other operational refactor is authorized.

Read original task 7B (lines 352–366). Create adapter and same-input nonempty parity fixture; extend import isolation without weakening the original boundary. Resolve frozen complete native defaults and explicit canonical/offset bridge; retain native ideas without bars. Stop if native import cannot be isolated without operational monkeypatches.

Interfaces: consumes ICTClockPolicy and AdapterInput; produces ICTAdapter and native evidence consumed by Task 2 and fingerprint roots consumed by Task 5.

RED: `tests/research/test_ict_adapter.py tests/research/test_import_boundary.py -q` (adapter absent).
GREEN/completion: same plus `tests/test_ict_replay.py -q`.
Commit: `feat(research): prove same-input ICT parity without operational effects`.

## Task 2: ICT normalization, requirements and quality (7C)

Read original task 7C (lines 368–382). Complete requirements and independent limit/m5 records, event uncertainty, full native safety horizon, carry-in/censoring, complete consumed-domain validation, path-specific missing M5 quality and conservative job clock scope.

Interfaces: consumes Task 1 replay, native WINDOWS/SLACK/EXTRA; produces full ResearchAdapter consumed by Tasks 5–7.

RED: `tests/research/test_ict_normalization.py -q` (normalization incomplete).
GREEN/completion: `tests/research/test_ict_normalization.py tests/research/test_ict_adapter.py tests/research/test_clock.py tests/test_ict_replay.py tests/test_backfill_context.py tests/test_ict_audit_replay_regressions.py -q`.
Commit: `feat(research): normalize ICT paths and scoped fidelity evidence`.

## Task 3: Entry-locked cost regimes and units (8A)

Read original task 8A (lines 384–398). Resolve whole inclusive entry event inside one half-open rule, validate structural overlaps and decimal instrument authority over full possible trade life; no exit/current-time selection.

Interfaces: consumes immutable costs/instrument/trade contracts; produces resolve_cost_rule consumed by Task 4.

RED/GREEN/completion: `tests/research/test_cost_regimes.py -q` (selector absent, then green).
Commit: `feat(research): resolve entry-locked cost regimes and units`.

## Task 4: Costs in R and explicit gross-only (8B)

Read original task 8B (lines 400–414). Implement specified cost formula, upper-bound duration for uncertain events, known zero distinct from unknown, structural errors still blocking, open results not converted to net.

Interfaces: consumes Task 3 selector; produces apply_costs consumed by Task 6.

RED: `tests/research/test_costs.py -q` (application absent).
GREEN/completion: `tests/research/test_cost_regimes.py tests/research/test_costs.py -q`.
Commit: `feat(research): apply explicit net scenarios and gross-only mode`.

## Task 5: Lazy registry and conservative transitive fingerprint (9A)

Read original task 9A (lines 416–432). Capture approved source superset including all new research sources, AST local imports including conditional/package imports, loaded-module second barrier, installed dependencies/Python/resources/tzdata; no reliance on HEAD or short adapter roots. Hashes contain relative paths, never secret content or host paths. Verify before/after replay and checkpoint reuse in Task 6.

Interfaces: consumes approved CodeBaseline and adapter roots; produces registry, capture/verify_code and run/job fingerprints consumed by Tasks 6–7. New sources are approved by this additive implementation authorization, not silent arbitrary discovery.

RED/GREEN/completion: `tests/research/test_fingerprints.py tests/research/test_extension_contract.py -q`.
Commit: `feat(research): fingerprint approved source superset and adapter registry`.

## Task 6: Sequential runner and full quality inventory (9B)

Read original task 9B (lines 434–449). One job per physical InstrumentKey, one load/TF and replay/variant, costs fan out afterward; failed zero-trade jobs remain in quality. Preserve dataset/cohort and instrument identity, read-only data, checkpoint identity and conservative quality independently of records. Initially workers=1.

Interfaces: consumes datasets, Tasks 2/4/5; produces run_research consumed by Task 7.

RED/GREEN/completion: `tests/research/test_runner.py tests/research/test_execution_isolation.py -q`.
Commit: `feat(research): run sequential offline jobs with scoped quality`.

## Task 7: Whole-instrument scheduling and cooperative budget (9C)

Read original task 9C (lines 451–465). Importable Windows multiprocessing worker, no split by year/chunk. Estimate before load/scheduling and re-evaluate after load; no truncation, structured recoverable MemoryError, preserve completed checkpoints after worker failure. Separate estimates from measured peaks; no hard RSS/OOM guarantee.

Interfaces: extends Task 6; no metrics, evaluation, campaign, artifacts or CLI implementation.

RED: `tests/research/test_scheduling.py -q` (parallelism/estimator absent).
GREEN/completion: `tests/research/test_scheduling.py tests/research/test_runner.py tests/research/test_execution_isolation.py -q`.
Commit: `feat(research): schedule whole-instrument jobs with estimated budgets`.

## Review focus

Examine consumed-boundary clocks (including last close offsets), native parity/nonempty fixtures, no fabricated exact intrabar time, carry-in and unclosed horizon outcomes, sparse optional M5 effects on limit as well as m5 where native merge uses it, ambiguous units/rates/lifetimes, conservative fingerprints (conditional/dynamic imports and loaded modules), untouched operational code/data, cross-source identity, quality on failed zero-record jobs, checkpoint validation and multiprocessing failures/budgets. Inspect validation gaps beyond happy fixtures. Preserve inherited failures and all historical evidence. No approval of historical ICT outside the declared UTC/zero domain or implied G2/live acceptance.
