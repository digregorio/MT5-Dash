# Technical architecture

## 1. Runtime boundary

This project is an independent application.

### It owns

- frontend application;
- read-only market-intelligence API;
- provider adapters;
- normalization and factor computation;
- score model;
- research workspace/watchlist persistence;
- data-health and methodology metadata.

### It does not own or call

- MT5 operational runtime;
- `POST /api/commands`;
- trade automation;
- account/position management;
- stop-loss/take-profit controls;
- notification execution paths from the current console;
- current dashboard UI modules as dependencies.

If MT5 is used, it is a read-only provider behind a narrow adapter with no access to execution methods.

## 2. Proposed repository layout

```text
edgefinder-clone/
├── README.md
├── package.json
├── vite.config.js
├── index.html
├── .env.example
├── src/
│   ├── main.jsx
│   ├── styles.css
│   ├── app/
│   ├── components/
│   ├── features/
│   ├── pages/
│   └── lib/
├── api/
│   ├── main.py
│   ├── schemas.py
│   ├── routes/
│   └── services/
├── data/
│   ├── fixtures/
│   └── cache/
├── tests/
└── docs/
```

The folder is currently documentation-first with a minimal frontend shell. The backend and domain modules should be added inside this folder, not in the current project’s `api/` or `services/` trees.

## 3. Layers

### Frontend

- route/screen composition;
- reusable data panels and chart wrappers;
- query state and URL-shareable filters;
- loading/partial/error rendering;
- no factor calculations in presentation components.

### API

- read-only endpoints;
- request validation;
- response schemas;
- pagination and filter handling;
- cache headers and provider status.

### Domain

- canonical instrument registry;
- provider-independent observations;
- factor calculations;
- score model;
- methodology registry;
- freshness and completeness evaluation.

### Provider adapters

- market data;
- economic calendar;
- macro series;
- positioning;
- sentiment;
- news;
- seasonality/history.

Each adapter returns normalized records plus metadata and never leaks provider-specific payloads into the UI.

### Storage

- raw provider observations, where license permits;
- normalized observations;
- instrument mappings;
- factor snapshots;
- score snapshots;
- watchlists/preferences;
- refresh/job status.

## 4. Provider interface

Conceptual Python contract:

```python
class Provider(Protocol):
    name: str
    capabilities: set[str]

    def health(self) -> ProviderHealth: ...
    def fetch(self, request: ProviderRequest) -> ProviderResult: ...
```

`ProviderResult` must contain `records`, `source`, `retrieved_at`, `observed_at`, `status`, `freshness_seconds`, `warnings`, and `raw_reference` where permitted.

## 5. Refresh strategy

- Quote/intraday bars: configurable polling or websocket provider.
- Daily macro: scheduled refresh after source release.
- Economic calendar: cached refresh with release-time updates.
- COT: weekly after publication.
- Seasonality: recompute after historical backfill or daily close.
- News/sentiment: provider-specific cadence and rate limits.

The UI should read cached normalized data and never block the page on a slow provider.

## 6. Failure isolation

- Provider failures are scoped to their factor family.
- A missing sentiment provider must not hide technical or macro data.
- A quote failure must mark the asset header unavailable rather than showing old data as current.
- Background refresh failures retain the last good snapshot with a stale state.
- Exponential retry with provider-specific limits.

## 7. Security

- No secrets in source control.
- Provider keys only in environment/secret storage.
- No user-supplied provider URL fetches.
- Validate symbols and query ranges.
- Rate-limit public endpoints if hosted.
- Audit model changes and provider configuration.
- `READ_ONLY=true` is a guardrail, not the sole security control; no execution routes are implemented.

## 8. Observability

Log structured events for:

- provider request, success, failure, latency, and record count;
- normalization warnings;
- score calculation version and completeness;
- cache hit/miss/stale;
- user-visible API errors.

Never log API keys or full proprietary payloads.

## 9. Testing strategy

- Unit tests for normalization and factor calculations.
- Contract tests for every provider adapter using fixtures.
- Golden tests for score model versions.
- API schema tests.
- Frontend component tests for partial/stale/error states.
- End-to-end tests for scanner → asset detail → methodology.
- Accessibility checks for navigation and charts.
- Visual regression only after the authorized reference capture.

## 10. Deployment model

### Local development

- Vite frontend on port `5174`.
- Independent API port, proposed `8174`.
- Fixtures enabled by default.
- External providers disabled unless explicitly configured.

### Hosted read-only beta

- Static frontend plus API service.
- Scheduled refresh worker separate from request process.
- Managed storage for normalized time series.
- Monitoring for provider freshness and failures.

### Production

- Authentication only when user-specific workspaces are required.
- Secret manager.
- Provider terms and attribution surfaced in product.
- Backups, retention policy, and audit log.
