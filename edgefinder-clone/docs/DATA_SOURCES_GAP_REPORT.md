# Data sources — gap report & source investigation

_Created: Sep 13, 2026. Companion to `DATA_GAP_REPORT.md` (capability-level) and the
Asset Scorecard reference replica (Phase 7b)._

## 1. Where the dashboard stood

The Asset Scorecard macro tables mirror the reference layout (15 rows, 3 groups).
In live mode (FRED key configured) the table previously served only 5 generic FRED
series (10Y, 2Y, breakeven, WTI, Fed Funds) and, worse, several were not even in the
approved FRED catalog — the table could go empty and the dashboard was frozen at its
build date.

## 2. What was fixed (Sep 13, 2026)

- **Dynamic clock everywhere.** `generated_at` is now the real response time; fixture
  timestamps follow a fixture clock (`fixture_now()`: last closed session, 16:00 UTC,
  weekends pinned to Friday; override with `EF_FIXTURE_CLOCK`). Quotes/charts come from
  the live provider when configured (gold was serving Sep 13 candles during verification).
- **12 of 15 reference rows live via FRED** with real transforms:
  GDP QoQ (GDPC1, QoQ %), Retail Sales MoM (RSAFSNA, MoM %), Consumer Confidence
  (CSCICP03USM665S, level), Non-Farm Payroll (PAYEMS, monthly diff in thousands),
  Unemployment Rate (UNRATE), Weekly Jobless Claims (ICSA, persons→k), JOLTS
  (JTSJOL), CPI YoY (FPCPITOTLZGUSA), PPI YoY (PPIACO, YoY %), PCE YoY (PCEPI, YoY %),
  Fed Funds (FEDFUNDS), 2Y SMA21 (DGS2). Fetches are concurrent with a 15-minute TTL cache.
- **The As-of chip and the pack's Date widget follow the data clock**, not a hardcoded label.

## 3. Rows still missing — investigation results

| Row (group) | Why missing | Sources investigated | Decision |
|---|---|---|---|
| Manufacturing PMIS (Eco Growth) | FRED `NAPM` was discontinued (real HTTP 400; ISM stopped supplying) | FRED (discontinued), ISM `ismworld.org` (PDF/press only, no public API), Trading Economics API (paid, no free tier), Investing.com (scraping, ToS-risky) | **No free API.** Row stays in the table with status `missing`. Revisit if ISM publishes a data feed. |
| Services PMIS (Eco Growth) | FRED `NAPMNONMFG` discontinued (same reason) | Same as above (S&P Global also has PMIs but no free API) | **No free API.** Same handling. |
| ADP Employment Change (Jobs) | FRED `ADPTOTNUSME` discontinued | ADP publishes `adpemploymentreport.com` (monthly report site; data in HTML/PDF, no documented public API) | **No free API.** Manual/paid sources only; row stays `missing`. Possible future: parse the ADP report page (fragile). |

### 3.1 Forecast / Surprise columns (all rows)

The reference shows consensus **Forecast** and the **Surprise** (actual − forecast).
These are *event-consensus* data, sold by aggregators (Trading Economics, Bloomberg,
Refinitiv, Investing.com). There is **no free, licensable consensus API**. Decision
(unchanged, documented): forecasts stay `null` in live mode — missing is never faked.
In fixture mode they are labeled development estimates.

## 4. Other data the product lists as missing

- **Crowd/Retail sentiment** — no free reliable source; module disabled (see README).
- **Calendar consensus values** — same aggregator situation as 3.1.
- **Options PCR (Stage 3)** — implemented via Tradier adapter; needs `OPTIONS_API_KEY`.

## 5. How to extend

Add a series to `providers/fred.py::SERIES_CATALOG` (approved-list pattern), map it in
`api/scorecard_service.py::_LIVE_REFERENCE_ROWS` with a transform (`level`, `level_k`,
`yoy`, `mom`, `qoq`, `diff_k`, `sma21`), and refresh this report. If a row has no
source, keep it `missing` — the structure exists and the gap is honest.
