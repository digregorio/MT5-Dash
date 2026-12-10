# Historical Integration Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver authorized tasks 12–14 as an auditable offline research tool and stop at G4.

**Architecture:** Add publication/campaign/checkpoint persistence above the existing runner, metrics and evaluation contracts. A strict TOML CLI calls the existing archive/dataset APIs; synthetic end-to-end tests and an offline benchmark demonstrate integration without changing engines or live behavior.

**Tech Stack:** Python 3.14, standard library, existing pytest/dependencies, SQLite and JSON/TOML/Markdown.

**Spec:** `docs/superpowers/specs/2026-12-01-historical-research-design.md`, §§11–14; exact task requirements in `docs/superpowers/plans/2026-12-01-historical-research.md`, tasks 12–14.

## Authorization and historical record

The user explicitly accepted G3 in the conversation after the 11A–11C submission and then requested push and implementation of tasks 12–14. This is an additive record: historical receipts and snapshots retain their original pending status at capture time. Starting HEAD: `a732c6b04efe7b726e050a7f48a3b289f3ab0863`. Initial push confirmed that exact commit on `origin/research/historical-offline-g1` on December 3, 2026.

## Global Constraints

- No real MT5, acquisition/campaign, training, dependency installation/download or changes outside this worktree. G5 remains separately blocked.
- Preserve engines, contracts, runner, metrics, evaluation, all prior evidence and other worktrees; only fix newly demonstrated integration defects in the new layer.
- No merge or force-push. Publish only the authorized research branch.
- Reports use R, never funded portfolio equity; ICT clock modes and three parity/fidelity claims remain separate.
- Source fingerprints include new Python files; checkpoints/publication fail closed on integrity or code changes.
- Original task 12–14 tests, commands and deliverables remain binding; this execution plan is not a reduced replacement.

## Review Focus

1. Traversal, filesystem aliases and sensitive config/diagnostics: reject unsafe writes before persistence and never serialize terminal secrets.
2. Process races or interrupted publication: OS locks plus sibling staging/no-overwrite rename; verify a winner before reuse.
3. Failed/empty jobs and unfavorable variants: complete quality inventory and all declared cohorts survive partial reports and campaign attempts.
4. CLI coercions or hidden defaults: reject unknown/schema/naive date inputs; explicitly propagate costs and ICT clock policy; no SDK on help/dry-run/offline paths.
5. Synthetic benchmark validity: actual nonempty DST/ICT replay, deterministic content hashes, increasing sizes and explicit estimated versus measured memory.

---

### Task 12: Reproducible publication, campaigns and reports

**Files:** Create `services/research/artifacts.py`, `reporting.py`, `tests/research/test_artifacts.py`, `test_reporting.py` and shared new test helpers as needed.

**Interfaces:** `FileCheckpointStore(root: Path)` implements `CheckpointStore`; `execute_run(spec, dataset, registry, root) -> ArtifactPaths`; `render_report(run, metrics, evaluation) -> str`; `regenerate_report(run_directory) -> Path`.

- [x] Write identity/publication/checkpoint/campaign/report tests specified by original task 12, plus Review Focus 1–3 cases.
- [x] Run `py -3.14 -B -m pytest tests/research/test_artifacts.py tests/research/test_reporting.py -q`; expected RED for absent modules.
- [x] Implement immutable campaign protocol and attempt-before-replay, hash-checked checkpoint envelopes, runner integration, strict hashed artifact bundles and deterministic report regeneration without replay/dataset/MT5.
- [x] Repeat suites; expected GREEN, full quality and explicit partial status, all variants/scenarios retained.
- [x] Commit task 12 with restricted paths and record result.

### Task 13: Offline-first CLI and examples

**Files:** Create `services/research/cli.py`, `__main__.py`, `tests/research/test_cli.py`, `docs/research/README.md`, `docs/research/examples/{acquire,dataset,run-dst,run-ict}.toml`; add narrowly scoped configuration helper if needed.

**Interfaces:** `load_config(path: Path, *, kind: str) -> Config`; `main(argv=None) -> int`; five subcommands exactly as original task 13.

- [x] Write subprocess tests with blocked MT5, safe dry-run, TOML errors, exit codes 0/2/3/4, explicit modes and unapproved acquisition; parse examples using the same schemas (Review Focus 4).
- [x] Run `py -3.14 -B -m pytest tests/research/test_cli.py -q`; expected RED.
- [x] Implement strict configs and lazy authorized provider import; document usage, uncertainty, G5 approvals and illustrative non-approved examples.
- [x] Repeat tests and `py -3.14 -B -m services.research --help`; expected GREEN, no runtime writes/SDK on help.
- [x] Commit task 13 with restricted paths and record result.

### Task 14: Integrated acceptance and measured offline scaling

**Files:** Create `tests/research/test_end_to_end.py`, `scripts/benchmark_research.py`; extend manual and additive G4 handoff/evidence/baseline documents.

**Interfaces:** benchmark arguments `--strategy {dst,ict} --bars N --workers N --memory-budget-mb N --output PATH`; fixture-only JSON phases/counts/hashes/footprint. Existing APIs remain unchanged.

- [x] Write nonempty fake-provider multi-instrument/multi-timeframe/revision E2E tests for DST and both ICT modes, partial data/tails, deterministic resume, third registry strategy and benchmark validation (Review Focus 5).
- [x] Run `py -3.14 -B -m pytest tests/research/test_end_to_end.py -q`; expected RED for incomplete benchmark integration.
- [x] Complete integration/benchmark only, measuring acquisition/read/replay/cost/report and artifact bytes; never truncate or split chronology to fit memory.
- [x] Run research suite, original task 14 regression selections, whole-project suite, and benchmark DST 10k/20k/40k and ICT 2k/4k/8k within budget. Preserve logs and distinguish inherited failures by nodeid from regressions; never claim causal equivalence from nominal equality. Post-review suites are recorded additively; historic benchmarks were not relabeled or repeated.
- [x] Commit additive final documentation/evidence, run preservation seal, and push the authorized branch fast-forward only. Present G4 as pending human acceptance; do not claim G4 acceptance or G5.

## Execution record

Native execution continues the prior lot's method; one independent final review, no per-task implementer dispatch. Decisions and commands are recorded in `.superpowers/sdd/2026-12-03-historical-integration/progress.md`. Prior lot workspace and all immutable artifacts remain untouched. A fresh baseline run of 11A–11C is not repeated merely to recover already recorded results.

## Self-review

Task interfaces match the existing immutable contracts. Original task requirements are incorporated by reference, not weakened; all five Review Focus inputs have named owning tasks. No engine, live, dependency or real-acquisition change is planned. Any implementation ruling must be recorded with its cost if wrong.
