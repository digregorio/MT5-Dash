# Reference dashboard audit

## 1. Reference identity

- **URL:** supplied Google Looker Studio report.
- **Report ID:** `9dcec9fb-10be-4f20-b7f1-367ba41a192f`.
- **Page ID:** `p_1pe2kd5uzd`.
- **Visible title from public page:** `EdgeFinder Free Week: 8/31/2026-9/7/2026`.
- **URL filter:** `USOIL`.
- **Rendering:** dynamic Google Data Studio/Looker Studio report.

## 2. What is verified

| Item | Evidence | Confidence |
|---|---|---|
| Dashboard/report format | URL domain and page title | High |
| EdgeFinder naming | Report title | High |
| Time-limited/free-week context | Report title | High |
| Selected asset | URL filter contains `USOIL` | High |
| One report page address | Page ID in URL | High |
| Exact visual components | Not exposed by text extraction | None |
| Exact formulas/weights | Not exposed | None |
| Underlying connectors | Not exposed | None |

## 3. Publicly described EdgeFinder capability areas

Public search results describe EdgeFinder as a macro and market-sentiment scanner that combines or presents:

- technical trends and momentum;
- macroeconomic data;
- institutional/COT activity;
- retail sentiment;
- seasonality score based on historical monthly/weekly performance;
- economic growth data such as GDP, retail sales, and consumer confidence;
- interest-rate context;
- market spreads and relative-value/risk appetite relationships;
- asset scorecards;
- top setups/rankings with a bias score.

One public result states that positive scores at or above `+5` indicate a bullish outlook. Treat this only as publicly described behavior, not as an implementation requirement, until verified against the authorized reference.

## 4. Detailed replication hypothesis

The following is the target information architecture for an EdgeFinder-style clone, not a claim that every item is present in the supplied page.

### Overview / scanner

Likely purpose: rank multiple assets and surface the strongest context.

Required candidate components:

- universe/asset-class filter;
- symbol search;
- score/bias column;
- technical, macro, sentiment, and positioning sub-scores;
- direction labels;
- sortable table;
- timeframe/date filter;
- top/bottom setup views;
- data freshness indicator.

### Asset scorecard

Likely purpose: inspect a selected instrument such as `USOIL`.

Required candidate components:

- asset name, last price, change, and period;
- overall bias score;
- score components and contributions;
- bullish/bearish labels;
- factor explanations/tooltips;
- related asset context;
- selected symbol filter synchronized across modules.

### Technical analysis

Candidate components:

- price chart;
- timeframe selector;
- trend/momentum score;
- moving-average state;
- momentum oscillator;
- volatility/ATR;
- volume or volume anomaly;
- support/resistance or key levels;
- historical returns.

### Macro dashboard

Candidate components:

- economic growth;
- inflation;
- employment;
- interest rates/yields;
- dollar index;
- central-bank/rate expectations;
- high-impact calendar events;
- macro score and direction.

### Positioning and sentiment

Candidate components:

- institutional/COT net position;
- weekly positioning change;
- percentile/extreme positioning;
- retail long/short split;
- change in retail positioning;
- options/put-call or volatility sentiment;
- sentiment score and direction.

### Seasonality

Candidate components:

- monthly and weekly historical return profile;
- positive-period frequency;
- current calendar position;
- sample size and lookback;
- seasonality score;
- current price trend versus seasonal tendency.

### Market spreads / correlations

Candidate components:

- related-asset pair selector;
- ratio/spread chart;
- rolling correlation;
- risk-on/risk-off interpretation;
- divergence flag;
- window selector.

## 5. Reference validation matrix

| Question | Current answer | Needed evidence | Owner action |
|---|---|---|---|
| How many pages/tabs? | Unknown | Authorized PDF/screenshots | Capture all pages |
| What is on page `p_1pe2kd5uzd`? | Unknown beyond `USOIL` filter | Screenshot/export | Map components |
| Which filters exist? | `USOIL` confirmed | Visual inspection | Record names/defaults |
| Is score global or asset-class-relative? | Unknown | Methodology/help text | Define model contract |
| What are score ranges/thresholds? | `+5` publicly described, unverified | Reference labels | Validate before adopting |
| What factor weights are used? | Unknown | Methodology/source | Do not guess |
| What data providers are connected? | Unknown | Owner/export/config access | Obtain licensing/source list |
| What periods/timeframes exist? | Date window only inferred | UI controls | Record exact options |
| Is data live or delayed? | Unknown | Source labels/timestamps | Implement explicit freshness |
| Are values exportable? | Unknown | UI interaction | Test authorized export |
| Does `USOIL` mean CFD or future? | Unknown | Source/schema | Require instrument mapping |

## 6. Capture protocol for the next discovery step

Only use an account/session with permission to inspect the report.

For each page and state:

1. Capture full viewport and a full-page export if available.
2. Record viewport dimensions and browser zoom.
3. Capture default state and `USOIL` state.
4. Change each visible filter one at a time.
5. Record component title, type, value, unit, period, source, and timestamp.
6. Note whether interactions cross-filter other components.
7. Export visible table data only where authorized.
8. Store screenshots/exports outside source control unless redistribution is approved.
9. Update this file with evidence links and confidence, not assumptions.

## 7. Replication rule

We can implement the same user-facing research workflow with original code and approved data. We must not extract, reproduce, or redistribute private data, credentials, connector secrets, proprietary formulas, or protected visual assets without authorization.
