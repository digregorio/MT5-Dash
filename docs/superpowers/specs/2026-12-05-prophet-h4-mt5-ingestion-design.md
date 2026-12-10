# MT5 historical ingestion to Prophet H4 final report

## Intent

Unblock the offline Prophet H4 evaluation by turning historical bars available
from the user's MT5 source into the canonical, auditable input package consumed
by `services.research.prophet_h4`. The outcome is a final per-asset analysis
report for XAUUSD and NAS100 when the supplied history satisfies the frozen
protocol; otherwise the report explains precisely what coverage or evidence is
missing and how much additional history is needed.

## Goals

- Make MT5 history acquisition a practical first phase, not a reason to stop.
- Keep acquisition read-only and isolated from dashboard, ICT scoring, orders,
  runtime stores, and operational database writes.
- Convert exported bars into the existing preregistration/partition contract,
  record provenance and hashes, and produce a useful coverage report early.
- Progress through diagnostics, development freeze, one final evaluation, and
  independent audit, preserving a clear outcome at each phase.
- Finish with one report separating XAUUSD and NAS100, including metrics,
  exclusions, data limitations, verdicts, and the exact source/window used.

## Non-goals and anti-goals

- No automatic trading, dashboard, shadow service, order, or ICT integration.
- No borrowing another symbol/feed to fill missing history.
- No silently inferring UTC from the computer's current timezone, filling OHLC,
  moving a target over a missing scheduled bar, or weakening protocol minima.
- No requirement to change the operational database or install dependencies into
  the production environment.

## Approaches considered

1. **Offline MT5 export + converter (chosen):** obtain the required symbol/timeframe
   history from MT5, then validate/normalize it into the canonical package. This
   keeps the analysis deterministic and auditable and avoids a terminal SDK in
   the research runtime. The project should provide the converter and a concise
   export procedure; the user supplies/authorizes the exported history.
2. Direct read-only connection to a running MT5 terminal: less manual work, but
   couples research execution to terminal availability, broker configuration,
   platform state and local permissions. It is unnecessary for a one-time
   historical experiment and is not selected for this phase.
3. Use the operational SQLite cache: faster, but known to have limited retention
   and insufficient provenance for the frozen 54-week test. It may diagnose
   format or environment only, not substitute for the MT5 history package.

## Phase sequence and exit criteria

1. **Acquire/export:** document a practical MT5 export for each exact broker
   symbol and H4 timeframe. Preserve the export unchanged and record terminal,
   broker/feed, symbol, timeframe, export time, and displayed/server-time basis.
   Exit: source files exist for each requested asset or a concrete per-asset
   acquisition limitation is recorded.
2. **Convert and diagnose:** build an offline converter/validator for the actual
   MT5 export format. Normalize timestamps only from explicit source timezone or
   documented broker offset history; create canonical bars, expected H4 slots,
   partition coverage and hashes; write only under
   `data/research/prophet_h4/imports/`. Report coverage and whether 54 complete
   weeks and all sample minima are reachable before opening the final split.
   Exit: every accepted row/calendar mapping is auditable; bad or ambiguous rows
   are itemized rather than hidden.
3. **Freeze development:** approve the existing quantitative protocol and
   preregistration for the feed/window, then run development only. Persist chosen
   Prophet variant, reference champion and calibration before evaluating holdout.
   Exit: valid frozen receipt, or an explicit per-asset insufficiency report.
4. **Final evaluation and audit:** if eligible, reserve target opens, evaluate
   the final split once, publish immutable artifacts and independently recompute
   metrics/verdicts from the prediction ledger. Exit: audit passes or a retained
   failure report identifies the broken invariant.
5. **Final delivery:** produce an easy-to-read Markdown report plus the
   machine-readable artifacts, with separate conclusions per asset and no
   deployment recommendation beyond the protocol's permitted next phase.

## Data and calendar handling

MT5 historical OHLC bars do not necessarily encode historical availability
timestamps. Unless the source provides trustworthy arrival/revision times, label
the series `reconstructed_as_of`, explicitly document the limitation, and use
bar-close availability as the simulation assumption. Do not call this observed
real-time availability.

An MT5 rates export contains observed bars, not necessarily every scheduled
slot. The converter must not define the expected calendar merely by copying the
observed opens, because that would conceal missing bars. It must use a
documented broker/symbol session calendar, account for the historical clock/DST
policy, and expose unresolved calendar gaps for review before confirmatory use.
If exact slot reconstruction is not available from the export alone, the first
phase still reports the observed-bar coverage and the specific calendar evidence
needed; it must not mislabel that diagnostic as a completed validation.

The source may have more history than the local cache; check the MT5-exported
date range and coverage directly. Do not assume the earlier cache's 538-bar
inventory is the maximum MT5 can provide.

## Implementation decisions

- Build on the existing canonical CSV/registration contract and isolated venv.
- Prefer an offline converter over a new MetaTrader5 Python dependency or
  operational worker modification.
- Make `diagnose` useful before confirmatory prerequisites are met: show actual
  range, count, duplicates, gaps, timezone assumptions, and estimated shortfall
  per asset.
- Do not view holdout outcomes while repairing or choosing the development
  window. Freeze code/lock/data hashes before final evaluation.

## Open implementation detail

The actual export flavor and historical server-time/DST evidence available from
the user's MT5 must be inspected before choosing exact parser fields and calendar
construction. The implementation should support the real export rather than
invent a generic format, and should fail diagnostically—not block the overall
project—when one evidence field is absent.
