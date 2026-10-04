# Instrument names and aliases

Generated from `api/aliases.py` — the single source of truth. Do not edit
by hand; edit the module and run:

```bash
py -m api.aliases > docs/SYMBOL_ALIASES.md
```

**Why this exists.** The same market is called `US30`, `DOW`, `DJI`, `DJIA`,
`Dow Jones` or `YM` depending on who you ask. A name that fails to resolve
looks exactly like a broken data source, so a naming mismatch used to be
indistinguishable from a real outage. Resolution now happens in one place,
`api/aliases.resolve()`, and every name below is accepted by the API.

## Catalog instruments

66 of the 66 curated instruments, each with
every name that means it. The canonical symbol is the one the API returns
and the one the store is keyed by.

| canonical | other names accepted |
|---|---|
| **AAPL** | `APPLE`, `APPLE INC`, `AAPL.US` |
| **AMZN** | `AMAZON`, `AMAZON.COM`, `AMZN.US` |
| **AU200** | `ASX200` |
| **AUDCAD** |  |
| **AUDCHF** |  |
| **AUDJPY** |  |
| **AUDNZD** |  |
| **AUDUSD** | `AU-DOLLAR`, `AUD/USD`, `AUSSIE`, `AUD` |
| **BTCUSD** | `BITCOIN`, `BITCOIN USD`, `BTC/USD`, `BTC`, `XBTUSD`, `XBT` |
| **CADCHF** |  |
| **CADJPY** |  |
| **CH20** | `SMI` |
| **CHFJPY** |  |
| **CHINA50** | `CN50`, `XIN9` |
| **COPPER** | `XCU/USD`, `XCUUSD`, `COPPER #1`, `DR COPPER` |
| **CORN** | `CORN USD`, `CORNUSD`, `CORN/USD` |
| **DXY** | `US-DOLLAR`, `DOLLAR INDEX`, `DOLLARINDEX`, `USDX`, `USDOLLARINDEX`, `US DOLLAR INDEX`, `DXY INDEX` |
| **ETHUSD** | `ETHEREUM`, `ETHEREUM USD`, `ETH/USD`, `ETH`, `ETHER` |
| **EURAUD** |  |
| **EURCAD** |  |
| **EURCHF** |  |
| **EURGBP** | `EUR/GBP`, `EURO-STERLING`, `EUROSTERLING` |
| **EURJPY** |  |
| **EURNZD** |  |
| **EURUSD** | `EURO`, `EUR/USD`, `EURO FX`, `EUR`, `FIBER`, `EURODOLLAR` |
| **GBPAUD** |  |
| **GBPCAD** |  |
| **GBPCHF** |  |
| **GBPJPY** |  |
| **GBPNZD** |  |
| **GBPUSD** | `GB-POUND`, `GBP/USD`, `CABLE`, `STERLING`, `POUND`, `GBP` |
| **GER40** | `DAX`, `DAX40`, `DE40`, `GER30`, `GERMANY40`, `GER40CASH` |
| **GLD** | `SPDR GOLD SHARES`, `GOLD SHARES`, `GOLD ETF`, `GLD.US` |
| **JPN225** | `NIKKEI`, `NIKKEI 225`, `NIKKEI225`, `JP225`, `N225`, `JAPAN225` |
| **META** | `FACEBOOK`, `FB`, `META PLATFORMS`, `METAPLATFORMS`, `META.US` |
| **MSFT** | `MICROSOFT`, `MICROSOFT CORP`, `MSFT.US` |
| **NAS100** | `NASDAQ`, `NASDAQ 100`, `NASDAQ100`, `NASDAQ-100`, `NDX`, `NDX100`, `US100`, `USTEC`, `NAS100USD`, `USA100` |
| **NATGAS** | `NATURAL GAS`, `NATURALGAS`, `NGAS`, `NG/USD`, `XNGUSD`, `HENRY HUB` |
| **NVDA** | `NVIDIA`, `NVIDIA CORP`, `NVDA.US` |
| **NZDCAD** |  |
| **NZDCHF** |  |
| **NZDJPY** |  |
| **NZDUSD** | `NZ-DOLLAR`, `NZD/USD`, `KIWI`, `NZD` |
| **NZX50** |  |
| **PLATINUM** | `XPTUSD` |
| **QQQ** | `INVESCO QQQ`, `QQQ TRUST`, `NASDAQ 100 ETF`, `QQQ.US` |
| **RUSSELL** | `US2000`, `RTY` |
| **SOLUSD** | `SOLANA`, `SOL/USD`, `SOL` |
| **SPY** | `SPDR S&P 500`, `SPDR SP 500`, `SP500 ETF`, `SPY.US` |
| **TLT** | `ISHARES 20+ YEAR TREASURY`, `20+ YEAR TREASURY ETF`, `TLT.US` |
| **TSLA** | `TESLA`, `TESLA INC`, `TSLA.US` |
| **UK100** | `FTSE`, `FTSE 100`, `FTSE100`, `UK100CASH`, `UK100GBP` |
| **UKOIL** | `BRENT`, `BRENT OIL`, `BRENTOIL`, `BRN/USD`, `XBRUSD`, `BRENT CRUDE` |
| **US02Y** | `UST2Y`, `UST02`, `2Y`, `US2Y`, `US02YYIELD`, `2-YEAR YIELD` |
| **US10Y** | `US10T`, `UST10Y`, `UST10`, `TNX`, `10Y`, `US10YYIELD`, `10-YEAR YIELD` |
| **US30** | `DOW`, `DOW JONES`, `DOWJONES`, `DJI`, `DJIA`, `DOW30`, `DOW JONES INDUSTRIAL AVERAGE`, `DOW JONES INDUSTRIAL AVG`, `US30CASH`, `WS30`, `USA30` |
| **US500** | `SPX500`, `SPX`, `SP500`, `S&P 500`, `S&P500`, `US500CASH`, `USA500`, `GSPC`, `INX`, `SPX500USD` |
| **USDCAD** | `CA-DOLLAR`, `USD/CAD`, `LOONIE`, `CAD` |
| **USDCHF** | `CH-FRANC`, `USD/CHF`, `SWISSIE`, `SWISS FRANC`, `CHF` |
| **USDJPY** | `JP-YEN`, `USD/JPY`, `JPY`, `YEN`, `DOLLAR-YEN`, `DOLLARYEN` |
| **USDZAR** |  |
| **USOIL** | `WTI`, `WTI/USD`, `WTIUSD`, `CRUDE`, `CRUDE OIL`, `WEST TEXAS`, `OIL` |
| **VIX** | `VIX INDEX`, `VIXINDEX`, `CBOE VIX`, `CBOEVIX`, `VOLATILITY INDEX` |
| **WHEAT** | `WHEAT SRW`, `WHEATSRW`, `WHEATUSD`, `WHEAT/USD` |
| **XAGUSD** | `SILVER`, `SILVER SPOT`, `SILVERSPOT`, `SILVER/USD`, `SILVERUSD`, `XAG/USD`, `XAG`, `PRATA` |
| **XAUUSD** | `GOLD`, `GOLD SPOT`, `GOLDSPOT`, `GOLD CASH`, `GOLD/USD`, `GOLDUSD`, `XAU/USD`, `XAU`, `OZ GOLD`, `OURO` |

Matching ignores case, spaces and separators, so `US 30`, `us-30` and
`US30` are the same name. A short list of broker suffixes (`CASH`, `SPOT`,
`PRO`, `MINI`, `MICRO`, `INDEX`, `M`, …) is stripped **only when what
remains resolves**, so an unknown name can never be rewritten into a known
one. `XAUUSDm`, `US30.cash` and `NAS100.pro` therefore resolve; `ZQXm` does
not.

## Reference names deliberately out of the catalog

The EdgeFinder pages scan a wider universe. This section is empty because every
instrument in the current reference Top Setups snapshot is now a first-class
catalog entry.

| reference name | what it is |
|---|---|

## Distinct instruments — never aliased

These tickers sit close enough to a catalog instrument to be confused with
it. They resolve to **nothing** on purpose: serving the wrong market behind
a familiar label is worse than reporting no data.

| ticker | why it is not an alias |
|---|---|
| `1D` | the reference's one-day change column, not an instrument |
| `6A` | CME Australian dollar futures — not AUDUSD spot |
| `6B` | CME British pound futures — not GBPUSD spot |
| `6C` | CME Canadian dollar futures — not USDCAD spot |
| `6E` | CME Euro FX futures — not EURUSD spot |
| `6J` | CME Japanese yen futures — not USDJPY spot |
| `6N` | CME New Zealand dollar futures — not NZDUSD spot |
| `6S` | CME Swiss franc futures — not USDCHF spot |
| `BNO` | Brent crude-oil ETF — the stand-in for UKOIL pricing, not Brent itself |
| `BRN` | ICE Brent futures (broker ticker) — not UKOIL spot |
| `BZ` | ICE Brent futures — not the Brent spot pricing behind UKOIL |
| `CL` | NYMEX WTI futures — not the WTI spot pricing behind USOIL |
| `CPER` | copper ETF — the stand-in for COPPER pricing, not copper itself |
| `DIA` | Dow Jones ETF — the stand-in for US30 pricing, not the index |
| `DX` | ICE US Dollar Index futures — not the DXY index |
| `ES` | CME E-mini S&P 500 futures — not the US500 index |
| `EWG` | Germany equity ETF — an approximate stand-in for GER40, not the DAX |
| `EWJ` | Japan equity ETF — an approximate stand-in for JPN225, not the Nikkei |
| `EWU` | United Kingdom equity ETF — an approximate stand-in for UK100, not the FTSE |
| `GC` | COMEX gold futures — a dated contract with a basis; not XAUUSD spot |
| `HG` | COMEX copper futures — not the copper spot pricing |
| `NG` | NYMEX Henry Hub futures — not the natural-gas spot behind NATGAS |
| `NQ` | CME E-mini Nasdaq-100 futures — not the NAS100 index |
| `PL` | NYMEX platinum futures — not the platinum spot the reference lists |
| `RTY` | CME E-mini Russell 2000 futures — not the reference's RUSSELL index |
| `SI` | COMEX silver futures — not XAGUSD spot |
| `SLV` | silver bullion ETF — the stand-in for XAGUSD pricing, not spot silver |
| `UNG` | natural-gas ETF — the stand-in for NATGAS pricing, not gas itself |
| `USO` | crude-oil ETF — the stand-in for USOIL pricing, not WTI itself |
| `UUP` | US dollar index ETF — the stand-in for DXY pricing, not the index |
| `VIXY` | VIX short-term futures ETF — the stand-in for VIX pricing; it decays |
| `WEAT` | wheat ETF — the stand-in for WHEAT pricing, not wheat itself |
| `XPTUSD` | platinum spot — the reference's PLATINUM, not in the catalog |
| `YM` | CBOT E-mini Dow futures — not the US30 index |
| `ZC` | CBOT corn futures — not the corn spot pricing behind CORN |
| `ZS` | CBOT soybean futures — no catalog instrument |
| `ZW` | CBOT wheat futures — not the wheat spot pricing behind WHEAT |

## Where the names came from

* the reference page names were read out of the frozen Looker snapshots in
  `pages/` (the Top Setups scanner lists 54 instruments; the Asset Scorecard
  filter value is what pins `GOLD` → `XAUUSD`);
* the platform names are the common broker/terminal tickers for the same
  markets;
* the provider symbols live in `api/provider_registry.py`, which is also
  where a stand-in instrument is declared when the provider will not quote
  the market directly.

