# Prophet H4 offline research runbook

This package is an isolated research tool. It does not read operational databases,
connect to MT5, serve a dashboard, publish to runtime stores, or place orders.
Only use a historical package explicitly supplied and approved for this experiment.

## Inputs and execution gate

Place the approved package under `data/research/prophet_h4/imports/`. Its
`preregistration.json` must identify each feed, UTC H4 slot calendar, warmup,
development and holdout partitions, SHA-256 digests, availability policy, and
the frozen protocol/code/dependency digests. Do not use a cache inventory,
synthetic fixture, or live/operational database as confirmatory evidence.

If no approved package is present, stop: report `insufficient_data` and do not
run `evaluate`. A Prophet smoke test establishes environment compatibility only;
it is not predictive evidence. Keep Prophet and its pinned dependencies in the
dedicated `.venv-prophet-h4` environment.

## Offline commands

Run from the repository root, using the isolated environment's Python executable:

```powershell
$python = '.\.venv-prophet-h4\Scripts\python.exe'
$root = 'data/research/prophet_h4'
$registration = "$root/imports/approved-h4-v1/preregistration.json"
$run = "$root/runs/confirmatory-h4-v1"

& $python -m services.research.prophet_h4 develop --registration $registration --run-dir $run
& $python -m services.research.prophet_h4 evaluate --registration $registration --run-dir $run
& $python -m services.research.prophet_h4 audit --run-dir $run
```

`develop` reads only warmup and development OHLC and freezes the selection and
calibration. `evaluate` refuses a mismatched freeze, reserves holdout target
opens exclusively before reading final OHLC, and publishes an immutable
attempt-specific artifact directory. A failed attempt is retained and must not
be represented as a positive conclusion. `audit` checks artifact hashes and
reconstructs per-asset metrics and verdicts from `predictions.csv` without
refitting. Exit code `0` means the command completed, not that an asset passed;
exit code `2` means a global input, invariant, or audit failure.

## Interpretation and boundaries

Read the result separately for XAUUSD and NAS100. `insufficient_data`,
`insufficient_evidence`, `no_gain`, and `invalid_run` are valid outcomes; do not
relax thresholds or retune on the holdout. Even `eligible_for_shadow` only
permits a separately reviewed prospective-shadow plan. It does not authorize a
dashboard, operational integration, scoring, risk decisions, or orders. Retain
all artifacts and failures for independent review.
