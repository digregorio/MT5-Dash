# Product specification

## 1. Product definition

**Working name:** EdgeFinder clone / Market intelligence workspace

**Category:** Market overview, asset research, and decision-support dashboard.

**Core promise:** Help a trader or investor understand the current context of an asset, compare it with related markets, and inspect the evidence behind a bias—without executing trades.

**Initial asset:** `USOIL`, with an explicit distinction between broker CFD, spot reference, and futures contract.

## 2. Problem statement

Market context is distributed across price action, macroeconomic releases, rates, positioning, sentiment, volatility, and recurring seasonal behavior. The product consolidates those inputs into a compact overview while preserving the raw evidence and uncertainty behind each conclusion.

The product should answer:

1. What is happening now?
2. Is the asset trending, ranging, accelerating, or losing momentum?
3. What macro events or cross-asset relationships matter?
4. Are positioning and sentiment aligned or conflicting?
5. How unusual is the current state historically?
6. Which inputs support or contradict a bullish/bearish interpretation?
7. How fresh and trustworthy is each input?

## 3. Target users

### Primary: discretionary macro/technical trader

Needs fast orientation before deeper chart work. Values a ranked overview, transparent factors, event awareness, and the ability to challenge a score.

### Secondary: swing trader/investor

Needs daily/weekly context, positioning, seasonality, valuation proxies, and historical comparisons.

### Tertiary: analyst/researcher

Needs reproducibility, timestamps, source attribution, exports, and methodology details.

## 4. Product principles

- **Context before conclusion:** show evidence before bias.
- **Explainable, not magical:** every score has factors, weights, and missing-data treatment.
- **Separate observation from interpretation:** raw provider values are not presented as facts about future returns.
- **Freshness is part of the value:** stale data must be visible.
- **Read-only by design:** no order, trade, position, SL/TP, or automation functionality.
- **Cross-asset awareness:** assets are analyzed in their economic relationships, not isolation.
- **Progressive disclosure:** overview first; methodology and raw values one click away.
- **Reference-informed, not proprietary-copying:** reproduce behavior and information architecture only where authorized and documented.

## 5. Scope

### MVP / Release 1

- Overview with market regime and data health.
- Scanner/ranking table for an initial universe.
- Watchlists and saved filters stored locally.
- USOIL asset detail page.
- Quote, returns, OHLCV chart, timeframe selector.
- Trend, moving averages, momentum, volatility, volume factors.
- Economic calendar context.
- US10Y and USD context where configured.
- Explainable score with model version.
- Methodology and data-health pages.
- Fixtures/offline mode and robust empty/error states.

### Release 2

- COT/institutional positioning.
- Retail sentiment.
- Seasonality.
- Cross-asset correlation and spread analysis.
- Broader macro dashboards.
- Historical factor/score snapshots.
- CSV/JSON export.

### Release 3

- Options positioning and implied volatility.
- Licensed news/social sentiment.
- Relative valuation modules.
- User accounts and cloud-synced workspaces.
- Configurable factor weights with model versioning.
- Alerts for data conditions, not trade execution.

## 6. Non-goals

- Automated trading.
- Broker connection required for startup.
- MT5 operational worker, safety service, trade journal, or execution commands.
- Copying hidden Looker Studio connectors or proprietary formulas.
- Guaranteed predictions or personalized financial advice.
- Replacing a full charting platform in the first release.
- Scraping sources in violation of terms or rate limits.

## 7. Success metrics

### Product metrics

- Time from opening the app to identifying the selected asset’s current context.
- Percentage of score factors with visible source/freshness metadata.
- Percentage of sessions where the user inspects a factor explanation.
- Successful scanner-to-asset-detail navigation.
- Data freshness SLA by provider.

### Quality metrics

- No score generated from silently missing data.
- Deterministic score output for identical fixtures and model version.
- 100% of provider failures represented in data-health state.
- No execution API, MT5 command, or mutation path in the project.

## 8. Product language

Use:

- `Bias`, `Context`, `Evidence`, `Contribution`, `Data quality`, `Observed`, `Derived`, `Delayed`, `Stale`, `Unavailable`.

Avoid:

- `Guaranteed`, `sure trade`, `prediction`, `buy now`, `risk-free`, `AI knows`, or unexplained `signal` language.

Suggested disclaimer:

> This dashboard is an informational research tool. Scores are derived from historical and current data, may be delayed or incomplete, and are not investment advice or a guarantee of future results.

## 9. Release gates

No provider integration or public release should pass unless:

- source license/terms are reviewed;
- field units and timezones are documented;
- stale/error behavior is implemented;
- score methodology is versioned;
- fixtures and contract tests exist;
- the read-only boundary is verified;
- reference differences are documented rather than guessed.
