# UX specification

> **Design gate:** esta especificação deve ser lida junto com [`DESIGN_VALIDATION.md`](DESIGN_VALIDATION.md) e [`PAGES_AUDIT.md`](PAGES_AUDIT.md). O clone seguirá os templates de dashboard, gráficos, tabelas, filtros e densidade validados nesses documentos. Paridade exata continua condicionada a evidência visual autorizada.

## 1. Information architecture

The reference navigation is hierarchical rather than a flat application menu. The clone should group pages into Scorecards, Rankings, COT/Positioning, Sentiment, Macro scanners, Market matrices, History/Scenarios, and System/Methodology. Desktop keeps a persistent sidebar; mobile collapses it.

Primary navigation:

1. **Overview** — market regime, ranked opportunities, major events, provider health.
2. **Scanner** — searchable universe and factor comparison.
3. **Asset analysis** — selected asset deep dive; starts at `USOIL`.
4. **Macro** — rates, growth, inflation, labor, dollar, and event context.
5. **Sentiment** — retail, institutional, volatility, options, and news modules.
6. **Seasonality** — historical recurring behavior.
7. **Watchlists** — saved symbols, groups, and research filters.
8. **Methodology** — factors, weights, formulas, thresholds, limitations.
9. **Data health** — provider status, latency, stale fields, and last successful updates.

## 2. Global shell

- Persistent product name and read-only status.
- Navigation with active route.
- Global symbol search.
- Watchlist shortcut.
- Last refresh indicator.
- Data-health indicator.
- Theme preference only if needed; default should support long research sessions.
- No trade buttons, account balances, open positions, or automation controls.

## 3. Overview screen

### Header

- Page title: `Market overview`.
- Global period selector: `Today`, `5D`, `1M`, `3M`, `YTD`, custom.
- Asset-class selector.
- Last refresh and data-health summary.

### Main content

- Market regime strip: trend, volatility, USD/rates context.
- Ranked table: symbol, class, last, period return, overall score, technical, macro, sentiment, seasonality, freshness.
- Top positive and negative context lists.
- Upcoming high-impact events.
- Provider health summary.

### Empty state

Explain how to select an asset class or connect a provider. Do not use fake rankings.

## 4. Scanner screen

Controls:

- Search symbol/name.
- Asset class.
- Score direction.
- Minimum data completeness.
- Timeframe.
- Sort field and ascending/descending order.
- Save filter to watchlist.

Table behavior:

- Sticky header on long tables.
- Keyboard-accessible row navigation.
- Clicking a row opens asset analysis.
- Missing factor shown as `—` with reason on hover/focus.
- Sort must preserve a visible indicator and never reorder while the user is reading unless explicitly refreshed.

## 5. Asset analysis screen

The scorecard template is the primary visual anchor for the clone. It must use the shared asset header, a real OHLCV visualization, contribution bars centered at zero, and source/quality metadata. Do not substitute a generic KPI card for the scorecard or imply that the current fixture model is the reference formula.

### Asset header

- `USOIL` and normalized display name.
- Asset class and instrument type.
- Last price, absolute/percentage change.
- Market/session state.
- Source, observed timestamp, freshness badge.
- Add/remove watchlist action.
- Methodology link.

### Score area

- Overall score and direction.
- Completeness percentage.
- Model version.
- `Why this score?` expandable breakdown.
- Factor contribution bars centered at zero.
- Contradictory evidence section.

### Price and technical area

The chart contract is not just a line: when OHLCV is available, render OHLC/candles with optional EMA/levels, timeframe controls, crosshair/tooltip, legend and a text summary. A line-only fixture renderer is acceptable only as a temporary fallback and must be visibly labeled.

- OHLCV chart with timeframe tabs.
- Crosshair/tooltip.
- Overlay toggles for moving averages and levels.
- Trend state per timeframe.
- Momentum and volatility summaries.
- Volume state.

### Context area

- Macro factors.
- Events timeline.
- Positioning/sentiment.
- Seasonality.
- Related assets/correlations.

Unavailable modules must use an informative panel:

> This factor is not connected. The score excludes it. Connect an approved source to enable this analysis.

## 6. Macro screen

Macro pages use the shared historical-series, event-table and heatmap templates. A heatmap must expose its scale, window, unit, region, missing cells and tooltip details; a macro table must separate reference period from publication/revision time.

- Macro regime summary.
- Yield curve/rates cards.
- USD context.
- Growth/inflation/labor series.
- Central-bank calendar.
- Event impact list.
- Asset sensitivity/relationship table.
- Each chart shows unit, period, source, and release lag.

## 7. Sentiment screen

- Retail positioning split and trend.
- Institutional/COT net positioning and percentile.
- Volatility regime.
- Options positioning if licensed.
- News/social sentiment if licensed.
- Conflict detector: price bullish but positioning bearish, or inverse.
- Explicit sample size and timestamp.

## 8. Seasonality screen

- Month/week selector.
- Historical return distribution.
- Positive-period frequency.
- Current period marker.
- Lookback and sample-size label.
- Warning when sample is too small or instrument history is discontinuous.

## 9. Methodology screen

For each factor:

- definition;
- raw input;
- normalization;
- direction mapping;
- weight;
- missing-data behavior;
- update cadence;
- source and license;
- model version;
- known limitations.

Include a worked score example using fixture values.

## 10. Data health screen

Provider table:

- provider name;
- domain/factor;
- status;
- last success;
- observed timestamp;
- latency;
- stale threshold;
- error message;
- records updated;
- next retry.

Statuses: `Healthy`, `Delayed`, `Stale`, `Missing`, `Error`, `Disabled`.

## 11. Responsive behavior

- Desktop: persistent navigation and multi-column analysis layout.
- Tablet: collapsible navigation, two-column factor/context layout.
- Mobile: single-column flow; score and freshness remain above the fold; tables become horizontally scrollable or transform into stacked rows.
- Charts must remain readable and expose a text summary.
- No essential information should require hover only.

## 12. Accessibility

- Semantic landmarks and heading hierarchy.
- Keyboard-accessible navigation, tabs, tables, controls, and disclosures.
- Visible focus ring.
- Color is never the only encoding of direction/status.
- Text alternative for every chart summary.
- Minimum contrast target of WCAG AA.
- Reduced-motion mode.
- Localized dates, numbers, currency, and timezone labels.

## 13. Motion and feedback

Use restrained transitions for route changes, filter application, table sorting, and expandable explanations. Never animate values in a way that implies a market move when it is only a refresh. Respect `prefers-reduced-motion`.

## 14. Required states

Charts and tables additionally require: empty legend/axis state, no comparable instruments, missing cell, partial series, revision/vintage marker, tooltip keyboard focus, sort loading, stale snapshot, and export-disabled-by-license state.

Every screen must define:

- loading/skeleton;
- first-run empty;
- no results;
- provider unavailable;
- stale data;
- partial data;
- invalid symbol;
- rate-limited source;
- selected state;
- keyboard focus;
- responsive overflow;
- disclaimer/methodology disclosure.
