# Asset catalog

## Current standalone catalog

The standalone application currently exposes **39 provider-neutral development instruments**. They are used to validate the scanner, filtering, score model, and analysis UI without requiring a broker terminal or third-party credentials.

| Asset class | Symbols | Count |
|---|---|---:|
| Commodities | USOIL, UKOIL, NATGAS, XAUUSD, XAGUSD, COPPER, WHEAT, CORN | 8 |
| Forex | EURUSD, GBPUSD, USDJPY, AUDUSD, USDCAD, USDCHF, NZDUSD, EURGBP | 8 |
| Indices | US30, US500, NAS100, GER40, UK100, JPN225, VIX | 7 |
| Rates / macro | US10Y, US02Y, DXY | 3 |
| Crypto | BTCUSD, ETHUSD, SOLUSD | 3 |
| Equities | AAPL, MSFT, NVDA, TSLA, AMZN, META | 6 |
| ETFs | SPY, QQQ, GLD, TLT | 4 |
| **Total** |  | **39** |

## Important distinction

This is not the same as “all assets available in the current MT5 broker terminal.” A broker’s inventory is account-, server-, and provider-specific and can contain suffixes or naming variants such as `USOIL.cash`, `US500Cash`, or `BTCUSDm`.

A local MT5 enumeration was attempted from the parent project, but the terminal call timed out. No incomplete broker result is being presented as authoritative. The new project therefore remains independent and uses the curated catalog until a read-only provider adapter is approved.

## Provider inventory contract

A future provider adapter must return, for every discovered instrument:

- canonical symbol;
- exact provider symbol;
- provider and account/server identity;
- asset class and subclass;
- instrument type: CFD, spot, future, equity, ETF, index, rate, or crypto;
- currency and quote precision;
- tick size and volume metadata where applicable;
- session and timezone;
- contract month/expiry/rollover information where applicable;
- availability of quote, OHLCV, volume, and historical data;
- retrieval timestamp and data-quality status.

Provider inventory should be merged into the catalog only after explicit mapping and duplicate detection. It must not replace the curated research universe silently.

## Expansion policy

Add an asset only when:

1. its symbol mapping is unambiguous;
2. at least quote and historical price coverage are available;
3. instrument type and timezone are known;
4. score-factor compatibility is documented;
5. source licensing permits display and storage;
6. fixture and contract tests exist.
