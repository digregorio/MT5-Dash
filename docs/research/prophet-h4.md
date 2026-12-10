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

## Prepare the legacy Pepperstone MT5 export

Use the two exact symbols `XAUUSD` and `NAS100`, timeframe H4, from the same
approved Pepperstone MT5 feed. Keep the original per-symbol CSVs byte-for-byte,
with `snapshot_metadata.json` (source, broker evidence, clock convention, UTC
request limits, capture time, row counts and filenames) and `SHA256SUMS.txt`.
The converter supports the legacy capture that serialized the server clock in
`open_at_utc` with a `+00:00` suffix. Do not reuse that metadata convention for a
native UTC export. The converter does not connect to MT5 or read account data.

```powershell
$python = '.\.venv-prophet-h4\Scripts\python.exe'
$root = 'data/research/prophet_h4'
& $python -m services.research.prophet_h4 prepare-mt5 `
    --snapshot "$root/imports/mt5-snapshot-20251205" `
    --calendar 'docs/research/pepperstone-h4-calendar-2025-2026.json' `
    --output "$root/imports/pepperstone-h4-prepared-reproduction"
```

Both directories must be direct children of `imports/`; the output must be new.
`calendar_reconciliation.json` reports candidate counts and discrepant opens
without publishing prices. The candidate comes from broker session evidence,
not the bars in the CSV. Complete monthly evidence, a reviewed historical quote
calendar and feed-specific price basis are separate prerequisites; observed
opens inconsistent with the candidate block that asset. Do not mark evidence as
verified just to obtain canonical CSVs. A public trading-hours document is
diagnostic-only. A separate `reviewed_quote_sessions` input must bind its
per-symbol `review_evidence` to the exact `source_uid` and `broker_symbol`, with
sources for `clock`, `quote_schedule`, and `price_basis` (`Bid` or `Last`). The
importer supports only the regular weekday schedule with date-specific close
overrides; other quote schedules need an explicit converter change. For an eligible input, slots crossing
UTC cuts remain in the calendar to preserve adjacency but do not contribute
OHLC or count toward partition coverage. Availability equal to slot close is
`reconstructed_as_of`, not evidence of actual arrival.

## Offline commands

Run from the repository root, using the isolated environment's Python executable:

```powershell
$python = '.\.venv-prophet-h4\Scripts\python.exe'
$root = 'data/research/prophet_h4'
$registration = "$root/imports/approved-h4-v1/preregistration.json"
$run = "$root/runs/confirmatory-h4-v1"

& $python -m services.research.prophet_h4 develop --registration $registration --run-dir $run
# Only if development.json says 'frozen' and has an eligible asset:
# & $python -m services.research.prophet_h4 evaluate --registration $registration --run-dir $run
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
For status-only runs the audit checks artifact hashes and per-asset statuses;
there are no model metrics to reconstruct. For an MT5-prepared run it also checks
the preregistration, timestamp reconciliation, evidence copy and protocol, without
opening raw bars. See the [Pepperstone report](prophet-h4-pepperstone-report.md).

## Interpretation and boundaries

Read the result separately for XAUUSD and NAS100. `insufficient_data`,
`insufficient_evidence`, `no_gain`, and `invalid_run` are valid outcomes; do not
relax thresholds or retune on the holdout. Even `eligible_for_shadow` only
permits a separately reviewed prospective-shadow plan. It does not authorize a
dashboard, operational integration, scoring, risk decisions, or orders. Retain
all artifacts and failures for independent review.
