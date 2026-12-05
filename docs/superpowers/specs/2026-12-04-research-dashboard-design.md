# Research dashboard integration

## Intent and approach

Expose the existing historical research tools in a dedicated Portuguese dashboard
area, with API endpoints and real task/result integration. The user selected the
recommended dedicated area and asked to proceed. Keep the existing Strategies
cache backtest unchanged. Extending Strategies was considered and rejected because
it would mix operational cache diagnostics with offline historical evidence.

## Constraints and scope

- Reuse React, FastAPI and the attested research CLI, without new dependencies.
- Expose only G5 preparation, acquisition dry-run, archive audit, dataset freeze,
  offline replay and verified report inspection. Never expose real acquisition,
  `--allow-mt5`, arbitrary commands, uploads, approval changes or source autoapproval.
- The API must not import research engines or MT5. Run research in a clean child
  with provenance installed before project imports.
- Server-owned TOML files live in `configs/` under `RESEARCH_DASHBOARD_ROOT`
  (default `data/research`). Archive, dataset and result inputs/outputs are confined
  to that root; reject traversal, absolute client paths and filesystem aliases.
  Terminal paths in G5 wrappers remain subject to existing lexical-only checks.
- Existing API mutation authentication applies. No new credentials in the page.
- Preserve current changes/evidence; no commit, merge or push.

## API and execution (implementation choices)

`GET /api/research/catalog` returns relative config/archive/dataset/bundle IDs,
capabilities and limitations, without reading TOML contents into API responses.
`POST /api/research/jobs` accepts an operation and only its required IDs;
`GET /api/research/jobs` and `GET /api/research/jobs/{id}` return task state/results.
One active task per API process, at most 100 retained jobs, one-hour timeout.
Jobs are in-memory and disappear on API restart; artifact bundles remain on disk.
No fabricated progress percentages: queued/running/succeeded/partial/failed.
Exit 2 is a validation/blocking failure, 3 partial, 4 unexpected failure. Safe
JSON results and deterministic verified report text are returned; stderr and
unexpected exception arguments are not exposed. Reports render as plain text,
not executable HTML. A report is verified by `read_bundle` and deterministically
rendered, without modifying the bundle.

## UI

Add `#research` navigation, matching current panels/tokens. Present an offline
boundary notice, operation help, labeled selects for required inputs, submit and
refresh controls, task list, selected task result/receipt/report and pending G5
checks. Preserve technical completion versus statistical conclusion, and show
partial/failure states explicitly. Poll tasks only while visible, cancel requests
on unmount, handle API outages and empty catalogs, and prevent duplicate submits.

## Verification

TDD for confinement, aliases, command whitelist, subprocess safety, task capacity,
exit/timeout/malformed-output handling, API validation/auth and real offline CLI
integration. Frontend interaction helpers receive Node tests; verify React build
and browser flow when available. Run focused suites and full research regression;
report exact outcomes and any unavailable checks. Local catalog files are trusted
administrator inputs, not a sandbox against hostile concurrent filesystem edits.
