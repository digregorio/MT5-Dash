import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  API, timeframes, REPORT_PAGES, pages, PCR_FALLBACK_COVERAGE, readTheme, readUrl, getJson, postJson,
  fmtDate,
} from './components/utils.js';
import { ErrorBoundary } from './components/ui.jsx';
import { ReportSidebar, Sidebar } from './components/Sidebar.jsx';
import { ReportRankingVariant } from './components/ReportRankingVariant.jsx';
import { EconomicHeatmap } from './components/EconomicHeatmap.jsx';
import { MacroPage } from './components/MacroPage.jsx';
import { Methodology } from './components/Methodology.jsx';
import { HealthPage } from './components/HealthPage.jsx';
import { PriceChart, OfflineState } from './components/PriceChart.jsx';
import { SeasonalityPage } from './components/SeasonalityPage.jsx';
import { ScoreHistoryPage } from './components/ScoreHistoryPage.jsx';
import { IdeasPage } from './components/IdeasPage.jsx';
import { ReportDataPage } from './components/ReportDataPage.jsx';
import { ForexScorecard } from './components/ForexScorecardWrapper.jsx';
import Scorecard from './Scorecard.jsx';
import ForexScorecardCanvas from './ForexScorecard.jsx';
import TopSetupsCanvas from './TopSetups.jsx';
import TopSetupsCompact from './TopSetupsCompact.jsx';
import TopSetupsMacro from './TopSetupsMacro.jsx';
import TopSetupsIndicator from './TopSetupsIndicator.jsx';
import TradeIdeasPage from './TradeIdeasPage.jsx';
import { CpiYearXYearPage } from './CpiPages.jsx';
import { EconomicDataIndexPage, EconomicDataPage } from './EconomicData.jsx';
import { SeasonalityScannerPage } from './SeasonalityScanner.jsx';
import { CotHistoryPage, CotTrendsPage, CotVelocityPage, LatestCotReport } from './CotPages.jsx';
import { HedgingPressurePage } from './HedgingPressure.jsx';
import ScenarioBacktestsPage, { Control, REFERENCE_DISCLAIMER } from './ScenarioBacktests.jsx';
import { MomentumHeatmapPage, VolatilityHeatmapPage } from './TechnicalScanners.jsx';
import {
  OthersAiNewsPage, OthersEconomicCalendarPage, OthersGeopoliticalRiskPage,
  OthersMarketHeatmapPage, OthersUpdatesLogPage,
} from './OthersPages.jsx';
import { NetOptionsVolumePage, PutCallWallsPage, PcrPage } from './OptionsPages.jsx';
import { AaiiSentimentPage, RetailHistoryPage, RetailSentimentPage } from './CrowdPages.jsx';
import {
  CarryTradePage, EcoStrengthPage, EcoSurprisePage, RealYieldHistoryPage, StockSurprisePage,
} from './MacroScanners.jsx';
import './styles.css';

function App() {
  const initial = readUrl();
  const [page, setPage] = useState(initial.page);
  const [selected, setSelected] = useState(initial.selected);
  const [assetClass, setAssetClass] = useState(initial.assetClass);
  const [query, setQuery] = useState(initial.query);
  const [timeframe, setTimeframe] = useState(initial.timeframe);
  const [theme, setTheme] = useState(readTheme);
  const [region, setRegion] = useState(initial.region);
  const [scenario, setScenario] = useState(initial.scenario);
  const [scenarioCategory, setScenarioCategory] = useState(initial.scenarioCategory);
  const [scenarioData, setScenarioData] = useState(null);
  const [scenarioSymbols, setScenarioSymbols] = useState(null);
  const [idea, setIdea] = useState(null);
  const [pack, setPack] = useState(null);
  const [genericData, setGenericData] = useState(null);
  const [pcr, setPcr] = useState(null);
  const [pcrPos, setPcrPos] = useState(null);
  const [pcrCoverage, setPcrCoverage] = useState(null);
  /* The reference's PCR and Net Options Volume pages select SPX500; the global
     catalog selection (which defaults to XAUUSD) only wins when it is itself a
     covered options instrument the user came in with. */
  const [pcrSymbol, setPcrSymbol] = useState(
    initial.selected !== 'XAUUSD' && PCR_FALLBACK_COVERAGE.includes(initial.selected)
      ? initial.selected
      : 'SPX500');
  const [pcrRange, setPcrRange] = useState('window');
  const [netVol, setNetVol] = useState(null);
  const [walls, setWalls] = useState(null);
  /* The reference's Put & Call Walls page selects SPY, a different underlying
     from the SPX500 chain the PCR page plots, so it keeps its own selection. */
  const [wallsSymbol, setWallsSymbol] = useState('SPY');
  const [retailBook, setRetailBook] = useState(null);
  const [retailHistory, setRetailHistory] = useState(null);
  const [retailSymbol, setRetailSymbol] = useState('EURUSD');
  const [aaii, setAaii] = useState(null);
  const [macroEcoStrength, setMacroEcoStrength] = useState(null);
  const [macroEcoSurprise, setMacroEcoSurprise] = useState(null);
  const [macroStockSurprise, setMacroStockSurprise] = useState(null);
  const [macroRealYield, setMacroRealYield] = useState(null);
  const [macroCarryTrade, setMacroCarryTrade] = useState(null);
  const [economicData, setEconomicData] = useState(null);
  const [economicIndex, setEconomicIndex] = useState(null);
  const [seasonalityScanner, setSeasonalityScanner] = useState(null);
  const [scanner, setScanner] = useState(null);
  const [overview, setOverview] = useState(null);
  const [chart, setChart] = useState(null);
  const [health, setHealth] = useState(null);
  const [macro, setMacro] = useState(null);
  const [calendar, setCalendar] = useState(null);
  const [heatmap, setHeatmap] = useState(null);
  const [heatmapReference, setHeatmapReference] = useState(undefined);
  const [seasonality, setSeasonality] = useState(null);
  const [cotBoard, setCotBoard] = useState(null);
  const [cotVelocity, setCotVelocity] = useState(null);
  const [cotTrends, setCotTrends] = useState(null);
  const [cotHistory, setCotHistory] = useState(null);
  const [hedging, setHedging] = useState(null);
  const [hedgingHistory, setHedgingHistory] = useState(null);
  const [hedgingSymbol, setHedgingSymbol] = useState('XAUUSD');
  const [cotSymbol, setCotSymbol] = useState(initial.cotSymbol);
  const [cotTrendSymbols, setCotTrendSymbols] = useState(['Gold', 'USD', 'NASDAQ', 'EUR', 'SPX', 'JPY', 'GBP']);
  const [scoreHistory, setScoreHistory] = useState(null);
  const [packError, setPackError] = useState('');
  const [packRetry, setPackRetry] = useState(0);
  const [topSetups, setTopSetups] = useState(null);
  const [topSetupsError, setTopSetupsError] = useState('');
  const [topSetupsRetry, setTopSetupsRetry] = useState(0);
  const [indicator, setIndicator] = useState(null);
  const [indicatorError, setIndicatorError] = useState('');
  const [indicatorRange, setIndicatorRange] = useState('1Y');
  const [indicatorRetry, setIndicatorRetry] = useState(0);
  const [tradePlan, setTradePlan] = useState(null);
  const [tradePlanError, setTradePlanError] = useState('');
  const [tradePlanRetry, setTradePlanRetry] = useState(0);
  const [cpiCurrency, setCpiCurrency] = useState('USD');
  const [cpiData, setCpiData] = useState(null);
  const [cpiCountries, setCpiCountries] = useState([]);
  const [aiNewsRun, setAiNewsRun] = useState(null);
  const [aiGeoRun, setAiGeoRun] = useState(null);
  const [aiBusy, setAiBusy] = useState('');
  const [aiError, setAiError] = useState('');
  const [error, setError] = useState('');
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    window.localStorage.setItem('ef_theme', theme);
  }, [theme]);

  const [refreshTick, setRefreshTick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => setRefreshTick(tick => tick + 1), 5 * 60 * 1000);
    return () => window.clearInterval(id);
  }, []);

  useEffect(() => {
    const params = new URLSearchParams();
    if (page !== 'scorecard') params.set('page', page);
    if (selected !== 'XAUUSD') params.set('symbol', selected);
    if (assetClass !== 'all') params.set('asset_class', assetClass);
    if (query) params.set('q', query);
    if (timeframe !== '1D') params.set('timeframe', timeframe);
    // A region page already encodes its region in the route (`?page=eu-heatmap`);
    // only a region-browsing alias would need the extra parameter.
    if (region !== 'US' && !REPORT_PAGES[page]?.region) params.set('region', region);
    if (page === 'backtests' && scenario) params.set('scenario', scenario);
    if (page === 'backtests' && scenarioCategory) params.set('scenario_category', scenarioCategory);
    window.history.replaceState({}, '', `${window.location.pathname}${params.toString() ? `?${params}` : ''}`);
  }, [page, selected, assetClass, query, timeframe, region, scenario, scenarioCategory]);

  useEffect(() => {
    let cancelled = false;
    getJson('/health', 8000)
      .then(() => { if (!cancelled) setOffline(false); })
      .catch(() => { if (!cancelled) { setOffline(true); setError('API offline. Start the independent API on port 8174.'); } });
    return () => { cancelled = true; };
  }, [refreshTick]);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      getJson('/api/scanner?limit=100'),
      getJson('/api/data-health'),
      getJson('/api/macro/overview'),
      getJson('/api/calendar?currency=all&impact=all'),
      getJson('/api/economic-heatmap/US?window=8'),
    ]).then(([scannerData, healthData, macroData, calendarData, heatmapData]) => {
      if (!cancelled) {
        setScanner(scannerData); setHealth(healthData); setMacro(macroData);
        setCalendar(calendarData); setHeatmap(heatmapData);
        setError('');
      }
    }).catch(() => { if (!cancelled) setError('Some context data did not load in time. Reload to retry.'); });
    return () => { cancelled = true; };
  }, [refreshTick]);

  useEffect(() => {
    if (page !== 'seasonality') return;
    let cancelled = false;
    setSeasonality(null);
    getJson(`/api/seasonality/${encodeURIComponent(selected)}`).then(data => { if (!cancelled) setSeasonality(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, selected, refreshTick]);

  useEffect(() => {
    if (!['cot', 'latest-cot'].includes(page)) return undefined;
    let cancelled = false;
    setCotBoard(null);
    getJson('/api/cot-board', 60000).then(data => { if (!cancelled) setCotBoard(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'cot-velocity') return undefined;
    let cancelled = false;
    setCotVelocity(null);
    getJson('/api/cot-board/velocity', 60000).then(data => { if (!cancelled) setCotVelocity(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'cot-trends') return undefined;
    let cancelled = false;
    setCotTrends(null);
    getJson(`/api/cot-board/trends?symbols=${encodeURIComponent(cotTrendSymbols.join(','))}`, 60000)
      .then(data => { if (!cancelled) setCotTrends(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick, cotTrendSymbols]);

  useEffect(() => {
    if (page !== 'hedging-pressure') return undefined;
    let cancelled = false;
    setHedging(null);
    getJson('/api/hedging-pressure', 120000).then(data => { if (!cancelled) setHedging(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'hedging-pressure') return undefined;
    let cancelled = false;
    setHedgingHistory(null);
    getJson(`/api/hedging-pressure/${encodeURIComponent(hedgingSymbol)}/history?weeks=156`, 60000)
      .then(data => { if (!cancelled) setHedgingHistory(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick, hedgingSymbol]);

  useEffect(() => {
    if (page !== 'cot-history') return undefined;
    let cancelled = false;
    setCotHistory(null);
    getJson(`/api/cot-board/history?symbol=${encodeURIComponent(cotSymbol)}`, 60000)
      .then(data => { if (!cancelled) setCotHistory(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick, cotSymbol]);

  useEffect(() => {
    if (!['ideas', 'trade-ideas'].includes(page)) return;
    let cancelled = false;
    setIdea(null);
    getJson(`/api/assets/${encodeURIComponent(selected)}/idea`).then(data => { if (!cancelled) setIdea(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, selected, refreshTick]);

  /* Top Setups Indicator: the chart has its own long-range request.  Daily bars
     are server-stored (up to 2,600 sessions) — much deeper than the scorecard's
     90-point chart — and score snapshots are read from the same store. */
  useEffect(() => {
    if (page !== 'indicator') return undefined;
    let cancelled = false;
    setIndicator(null); setIndicatorError('');
    getJson(`/api/assets/${encodeURIComponent(selected)}/indicator?range=${encodeURIComponent(indicatorRange)}`, 60000)
      .then(data => { if (!cancelled) setIndicator(data); })
      .catch(error => { if (!cancelled) setIndicatorError(error?.message || 'request failed'); });
    return () => { cancelled = true; };
  }, [page, selected, indicatorRange, refreshTick, indicatorRetry]);

  /* Trade Ideas levels are a separate, deterministic contract from the legacy
     rules-based `/idea` read, so a plan failure cannot blank the conditions. */
  useEffect(() => {
    if (page !== 'trade-ideas') return undefined;
    let cancelled = false;
    setTradePlan(null); setTradePlanError('');
    getJson(`/api/assets/${encodeURIComponent(selected)}/setup-plan?sessions=32`, 60000)
      .then(data => { if (!cancelled) setTradePlan(data); })
      .catch(error => { if (!cancelled) setTradePlanError(error?.message || 'request failed'); });
    return () => { cancelled = true; };
  }, [page, selected, refreshTick, tradePlanRetry]);

  /* Scenario Backtests: the reference's whole matrix in one request per symbol,
     plus the instrument list its Symbol selector offers. The page's own window
     (20 years) is much deeper than the scorecard sample, so the request is slow
     on a cold deep store — the loader is shown until it lands. */
  useEffect(() => {
    if (page !== 'backtests') return;
    let cancelled = false;
    setScenarioData(null);
    getJson('/api/scenario-backtests/symbols').then(data => { if (!cancelled) setScenarioSymbols(data.options); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'backtests') return;
    let cancelled = false;
    const query = new URLSearchParams();
    if (scenarioCategory) query.set('category', scenarioCategory);
    if (scenario) query.set('scenario', scenario);
    const suffix = query.toString() ? `?${query}` : '';
    getJson(`/api/scenario-backtests/${encodeURIComponent(selected)}${suffix}`, 120000)
      .then(data => { if (!cancelled) setScenarioData(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, selected, scenario, scenarioCategory, refreshTick]);

  useEffect(() => {
    if (!['history', 'score-history'].includes(page)) return;
    let cancelled = false;
    getJson(`/api/assets/${encodeURIComponent(selected)}/score-history?points=30`).then(data => { if (!cancelled) setScoreHistory(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, selected, refreshTick]);

  useEffect(() => {
    if (page !== 'pcr') return;
    let cancelled = false;
    setPcr(null); setPcrPos(null);
    getJson('/api/options/coverage').then(data => { if (!cancelled) setPcrCoverage(data); }).catch(() => {});
    getJson(`/api/options/${encodeURIComponent(pcrSymbol)}/put-call-ratio`).then(data => { if (!cancelled) setPcr(data); }).catch(() => {});
    getJson(`/api/options/${encodeURIComponent(pcrSymbol)}/positioning`).then(data => { if (!cancelled) setPcrPos(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, pcrSymbol, refreshTick]);

  useEffect(() => {
    if (page !== 'netvol') return;
    let cancelled = false;
    setNetVol(null);
    getJson(`/api/options/${encodeURIComponent(pcrSymbol)}/net-volume`).then(data => { if (!cancelled) setNetVol(data); }).catch(() => { if (!cancelled) setNetVol({ error: true }); });
    return () => { cancelled = true; };
  }, [page, pcrSymbol, refreshTick]);

  useEffect(() => {
    if (page !== 'retail-sentiment') return;
    let cancelled = false;
    setRetailBook(null);
    getJson('/api/crowd/retail-sentiment')
      .then(data => { if (!cancelled) setRetailBook(data); })
      .catch(error => { if (!cancelled) setRetailBook({ error: error.message }); });
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'retail-history') return;
    let cancelled = false;
    setRetailHistory(null);
    getJson(`/api/crowd/retail-history?symbol=${encodeURIComponent(retailSymbol)}`)
      .then(data => { if (!cancelled) setRetailHistory(data); })
      .catch(error => { if (!cancelled) setRetailHistory({ error: error.message, symbol: retailSymbol }); });
    return () => { cancelled = true; };
  }, [page, retailSymbol, refreshTick]);

  useEffect(() => {
    if (page !== 'aaii') return;
    let cancelled = false;
    setAaii(null);
    getJson('/api/crowd/aaii?weeks=16')
      .then(data => { if (!cancelled) setAaii(data); })
      .catch(error => { if (!cancelled) setAaii({ error: error.message }); });
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  useEffect(() => {
    if (page !== 'walls') return;
    let cancelled = false;
    setWalls(null);
    getJson(`/api/options/${encodeURIComponent(wallsSymbol)}/walls`).then(data => { if (!cancelled) setWalls(data); }).catch(() => { if (!cancelled) setWalls({ error: true }); });
    return () => { cancelled = true; };
  }, [page, wallsSymbol, refreshTick]);

  /* The scorecard pack has its own request: the canvas must never wait on the
     chart or overview endpoints, and a pack failure needs to be retryable on
     its own instead of leaving the report area empty. */
  useEffect(() => {
    if (page !== 'scorecard' && page !== 'forex') return undefined;
    let cancelled = false;
    setPack(null); setPackError('');
    getJson(`/api/assets/${encodeURIComponent(selected)}/scorecard-pack`, 60000)
      .then(packData => { if (!cancelled) setPack(packData); })
      .catch(error => { if (!cancelled) setPackError(error?.message || 'request failed'); });
    return () => { cancelled = true; };
  }, [selected, page, refreshTick, packRetry]);

  /* Top Setups has its own ranking request: the table must never wait on the
     scanner or the macro context, and a failure needs its own retry. */
  useEffect(() => {
    if (!['top-setups', 'setups', 'top-setups-compact', 'top-setups-macro'].includes(page)) return undefined;
    let cancelled = false;
    setTopSetups(null); setTopSetupsError('');
    getJson('/api/top-setups?limit=100', 60000)
      .then(data => { if (!cancelled) setTopSetups(data); })
      .catch(error => { if (!cancelled) setTopSetupsError(error?.message || 'request failed'); });
    return () => { cancelled = true; };
  }, [page, refreshTick, topSetupsRetry]);

  /* Market context of the Asset Scorecard. The Forex Scorecard does not read it:
     its history, volatility and readings all travel in `pack.fx_scorecard`. */
  useEffect(() => {
    if (page !== 'scorecard') return;
    let cancelled = false;
    setOverview(null); setChart(null); setScoreHistory(null);
    Promise.all([
      getJson(`/api/assets/${encodeURIComponent(selected)}/overview`),
      getJson(`/api/assets/${encodeURIComponent(selected)}/chart?timeframe=${timeframe}&points=90`),
      getJson(`/api/assets/${encodeURIComponent(selected)}/score-history?points=30`),
    ]).then(([assetData, chartData, historyData]) => {
      if (cancelled) return;
      setOverview(assetData); setChart(chartData); setScoreHistory(historyData);
      setError('');
    }).catch(() => { if (!cancelled) setError(`Could not load market context for ${selected}.`); });
    return () => { cancelled = true; };
  }, [selected, timeframe, page, refreshTick]);

  /* CPI Year x Year reads its own endpoint: the country list once, the monthly
     series whenever the page or the selected country changes. */
  useEffect(() => {
    if (page !== 'cpi-year' || cpiCountries.length) return undefined;
    let cancelled = false;
    getJson('/api/cpi/countries').then(data => { if (!cancelled) setCpiCountries(data.countries || []); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, cpiCountries.length]);

  useEffect(() => {
    if (page !== 'cpi-year') return undefined;
    let cancelled = false;
    setCpiData(null);
    getJson(`/api/cpi/${encodeURIComponent(cpiCurrency)}/year-x-year`, 60000)
      .then(data => { if (!cancelled) setCpiData(data); })
      .catch(() => { if (!cancelled) setCpiData(null); });
    return () => { cancelled = true; };
  }, [page, cpiCurrency, refreshTick]);

  /* Macro Scanners: one endpoint per page. The Real Yield page also reads the
     Eco Strength payload because its two summary tables are the same snapshot. */
  useEffect(() => {
    const routes = {
      'eco-strength': ['/api/macro-scanners/eco-strength', setMacroEcoStrength],
      'eco-surprise': ['/api/macro-scanners/eco-surprise', setMacroEcoSurprise],
      'stock-surprise': ['/api/macro-scanners/stock-surprise', setMacroStockSurprise],
      'carry': ['/api/macro-scanners/carry', setMacroCarryTrade],
    };
    if (page === 'real-yield') {
      let cancelled = false;
      setMacroRealYield(null);
      getJson('/api/macro-scanners/real-yield', 60000)
        .then(data => { if (!cancelled) setMacroRealYield(data); })
        .catch(() => { if (!cancelled) setMacroRealYield(null); });
      getJson('/api/macro-scanners/eco-strength', 60000)
        .then(data => { if (!cancelled) setMacroEcoStrength(data); })
        .catch(() => {});
      return () => { cancelled = true; };
    }
    const route = routes[page];
    if (!route) return undefined;
    let cancelled = false;
    const [path, setter] = route;
    setter(null);
    getJson(path, 60000)
      .then(data => { if (!cancelled) setter(data); })
      .catch(() => { if (!cancelled) setter(null); });
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  /* Economic Data: the index and each page are slug routes, so `?page=nfp`
     asks for exactly one captured page. */
  useEffect(() => {
    const config = REPORT_PAGES[page];
    if (config?.kind !== 'economic-data') return undefined;
    let cancelled = false;
    if (page === 'economic-data') {
      setEconomicIndex(null);
      getJson('/api/economic-data').then(data => { if (!cancelled) setEconomicIndex(data); })
        .catch(() => { if (!cancelled) setEconomicIndex(null); });
    } else {
      setEconomicData(null);
      getJson(`/api/economic-data/${encodeURIComponent(page)}`).then(data => { if (!cancelled) setEconomicData(data); })
        .catch(() => { if (!cancelled) setEconomicData(null); });
    }
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  /* Seasonality Scanners: `?page=monthly-seasonality|annual-seasonality` are
     slug routes to the two captured pages. */
  useEffect(() => {
    if (REPORT_PAGES[page]?.kind !== 'seasonality-scanner') return undefined;
    let cancelled = false;
    setSeasonalityScanner(null);
    getJson(`/api/seasonality-scanner/${encodeURIComponent(page)}`)
      .then(data => { if (!cancelled) setSeasonalityScanner(data); })
      .catch(() => { if (!cancelled) setSeasonalityScanner(null); });
    return () => { cancelled = true; };
  }, [page, refreshTick]);

  /* The pre-region alias `?page=heatmap` has no fixed region; it redirects to
     the canonical US page instead of rendering an empty shell. */
  useEffect(() => {
    if (page === 'heatmap') setPage('us-heatmap');
  }, [page]);

  /* A region page fixes the region; the tabs may still browse the other eight.
     `region` is the single source, so a tab click refetches instead of leaving
     the previous region's payload on screen under a new label. */
  useEffect(() => {
    const fixed = REPORT_PAGES[page]?.region;
    if (fixed) setRegion(fixed);
  }, [page]);

  useEffect(() => {
    const config = REPORT_PAGES[page];
    if (!config?.region) return undefined;
    let cancelled = false;
    setHeatmap(undefined);
    setHeatmapReference(undefined);
    // The reference model is the page; the FRED matrix is the clone-only
    // secondary view and may legitimately 404 for a region (CA/NZ/CH).
    getJson(`/api/economic-heatmap/${region}`).then(data => { if (!cancelled) setHeatmap(data); }).catch(() => { if (!cancelled) setHeatmap(null); });
    getJson(`/api/economic-heatmap/${region}/releases`).then(data => { if (!cancelled) setHeatmapReference(data); }).catch(() => { if (!cancelled) setHeatmapReference(null); });
    return () => { cancelled = true; };
  }, [page, region, refreshTick]);

  useEffect(() => {
    const config = REPORT_PAGES[page];
    if (!config?.endpoint) { setGenericData(null); return undefined; }
    let cancelled = false;
    setGenericData(null);
    // Symbol-scoped reports re-fetch when the picker changes: the endpoint
    // carries a {symbol} placeholder swapped for the live selection.
    const endpoint = config.endpoint.includes('{symbol}')
      ? config.endpoint.replace('{symbol}', encodeURIComponent(selected))
      : config.endpoint;
    getJson(endpoint).then(data => { if (!cancelled) setGenericData(data); }).catch(() => { if (!cancelled) setGenericData(null); });
    return () => { cancelled = true; };
  }, [page, refreshTick, selected]);

  /* The Forex Scorecard only scores currency pairs, so opening it with a metal
     or index selected moves the selection to the first pair in the catalog. */
  useEffect(() => {
    if (page !== 'forex') return;
    const pairs = (scanner?.items || [])
      .filter(row => row.instrument.asset_class === 'forex')
      .map(row => row.instrument.symbol);
    if (pairs.length && !pairs.includes(selected)) setSelected(pairs[0]);
  }, [page, selected, scanner]);

  const rows = scanner?.items || [];
  /* The search matches every accepted name, not just the canonical symbol, so
     typing "Dow Jones" or "NASDAQ" finds US30 / NAS100 instead of nothing — a
     name mismatch must never look like missing data. */
  const filteredRows = useMemo(() => rows
    .filter(row => assetClass === 'all' || row.instrument.asset_class === assetClass)
    .filter(row => !query || [row.instrument.symbol, row.instrument.name, ...(row.instrument.aliases || [])]
      .join(' ').toLowerCase().includes(query.toLowerCase())), [rows, assetClass, query]);
  const classes = rows.length ? ['all', ...new Set(rows.map(row => row.instrument.asset_class))] : ['all'];
  const navigate = next => { setPage(next); window.scrollTo({ top: 0 }); };
  /* The two generative pages keep their last run so a re-render (or a theme
     switch) does not throw away a generation; a page change clears the error. */
  useEffect(() => { setAiError(''); }, [page]);
  const generateAi = async (endpoint, target, refresh) => {
    setAiBusy(target); setAiError('');
    try {
      const run = await postJson(`${endpoint}?refresh=${refresh ? 1 : 0}`);
      if (target === 'ai-news') setAiNewsRun(run); else setAiGeoRun(run);
    } catch (failure) {
      setAiError(failure?.message || 'The AI provider did not answer.');
    } finally {
      setAiBusy('');
    }
  };
  const withRun = (payload, run) => payload ? { ...payload, ai: { ...payload.ai, latest_run: run || payload.ai?.latest_run } } : null;
  /* Region tabs write the canonical page route, so a tab click produces a
     shareable URL (`?page=eu-heatmap`) instead of `?page=us-heatmap&region=EU`
     and a reload lands on the same economy. */
  const selectHeatmapRegion = code => {
    const slug = { US: 'us-heatmap', EU: 'eu-heatmap', UK: 'uk-heatmap', JP: 'jp-heatmap',
      CA: 'ca-heatmap', AU: 'au-heatmap', NZ: 'nz-heatmap', CH: 'ch-heatmap', CN: 'cn-heatmap' }[code];
    setRegion(code);
    if (slug && slug !== page && REPORT_PAGES[slug]) setPage(slug);
    window.scrollTo({ top: 0 });
  };
  const openAsset = symbol => { setSelected(symbol); setPage(page === 'forex' ? 'forex' : 'scorecard'); window.scrollTo({ top: 0 }); };

  const asOf = pack?.generated_at || health?.generated_at;
  const reportShell = true;
  return <div className="app-shell report-app">
    <a className="skip-link" href="#main-content">Skip to main content</a>
    {reportShell ? <ReportSidebar page={page} navigate={navigate} health={health} /> : <Sidebar page={page} navigate={navigate} health={health} />}
    <main className="main-content" id="main-content">
      <header className={reportShell ? 'topbar report-topbar' : 'topbar'}>
        <div className="topbar-title"><strong>EdgeFinder</strong> · Free research report</div>
        <label className="global-search"><span>⌕</span>
          <input aria-label="Search symbols" placeholder="Search symbol or name (e.g. XAUUSD, Gold, Dow Jones)" value={query} onChange={event => setQuery(event.target.value)} />
        </label>
        <div className="top-meta">
          <span className="asof-chip"><i /> {asOf ? `As of ${fmtDate(asOf, true)} UTC` : 'As of loading…'}</span>
          <button className="theme-toggle" aria-pressed={theme === 'dark'} aria-label="Toggle dark mode" title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'} onClick={() => setTheme(current => current === 'dark' ? 'light' : 'dark')}>
            {theme === 'dark' ? '☀' : '☾'}
          </button>
        </div>
      </header>
      {error && <div className="notice" role="alert">{error}</div>}
      {offline ? <OfflineState /> : <ErrorBoundary>
        {page === 'scorecard' && <Scorecard pack={pack} history={scoreHistory} error={packError} onRetry={() => setPackRetry(attempt => attempt + 1)} onSelect={symbol => setSelected(symbol)} />}
        {page === 'forex' && <ForexScorecard pack={pack} packError={packError} onRetryPack={() => setPackRetry(attempt => attempt + 1)} rows={rows} onSelect={openAsset} />}
        {['top-setups', 'setups'].includes(page) && <TopSetupsCanvas pack={topSetups} error={topSetupsError} onRetry={() => setTopSetupsRetry(attempt => attempt + 1)} onSelect={openAsset} />}
        {page === 'top-setups-compact' && <TopSetupsCompact pack={topSetups} error={topSetupsError} onRetry={() => setTopSetupsRetry(attempt => attempt + 1)} onSelect={openAsset} />}
        {page === 'cpi-year' && <CpiYearXYearPage data={cpiData} currency={cpiCurrency} countries={cpiCountries} onSelect={setCpiCurrency} />}
        {page === 'top-setups-macro' && <TopSetupsMacro pack={topSetups} error={topSetupsError} onRetry={() => setTopSetupsRetry(attempt => attempt + 1)} onSelect={openAsset} />}
        {page === 'indicator' && <TopSetupsIndicator data={indicator} error={indicatorError} onRetry={() => setIndicatorRetry(attempt => attempt + 1)}
          range={indicatorRange} setRange={setIndicatorRange} rows={rows} symbol={selected} setSymbol={setSelected} />}
        {['heatmap', 'au-heatmap', 'cn-heatmap', 'eu-heatmap', 'jp-heatmap', 'uk-heatmap', 'us-heatmap', 'ca-heatmap', 'nz-heatmap', 'ch-heatmap'].includes(page) && <EconomicHeatmap reference={heatmapReference} heatmap={heatmap} region={region} setRegion={selectHeatmapRegion} />}
        {page === 'economic-data' && <EconomicDataIndexPage data={economicIndex} navigate={navigate} />}
        {REPORT_PAGES[page]?.kind === 'economic-data' && page !== 'economic-data' && <EconomicDataPage data={economicData} navigate={navigate} />}
        {page === 'calendar' && <OthersEconomicCalendarPage data={genericData} />}
        {page === 'macro' && <MacroPage macro={macro} navigate={navigate} />}
        {page === 'methodology' && <Methodology />}
        {page === 'health' && <HealthPage health={health} />}
        {page === 'seasonality' && <SeasonalityPage data={seasonality} symbol={selected} />}
        {REPORT_PAGES[page]?.kind === 'seasonality-scanner' && <SeasonalityScannerPage data={seasonalityScanner} />}
        {['cot', 'latest-cot'].includes(page) && <LatestCotReport data={cotBoard} />}
        {page === 'cot-velocity' && <CotVelocityPage data={cotVelocity} />}
        {page === 'cot-trends' && <CotTrendsPage data={cotTrends} selected={cotTrendSymbols} onToggle={symbol => setCotTrendSymbols(current => current.includes(symbol) ? current.filter(name => name !== symbol) : [...current, symbol])} />}
        {page === 'cot-history' && <CotHistoryPage data={cotHistory} onSelect={setCotSymbol} />}
        {page === 'hedging-pressure' && <HedgingPressurePage data={hedging} history={hedgingHistory} symbol={hedgingSymbol} onSelectSymbol={setHedgingSymbol} />}
        {['history', 'score-history'].includes(page) && <ScoreHistoryPage data={scoreHistory} symbol={selected} symbols={rows.map(row => row.instrument.symbol)} onSelect={symbol => setSelected(symbol)} />}
        {page === 'updates' && <OthersUpdatesLogPage data={genericData} />}
        {page === 'ideas' && <IdeasPage data={idea} symbol={selected} />}
        {page === 'trade-ideas' && <TradeIdeasPage idea={idea} plan={tradePlan} error={tradePlanError}
          onRetry={() => setTradePlanRetry(attempt => attempt + 1)} rows={rows} symbol={selected} setSymbol={setSelected} />}
        {page === 'backtests' && <ScenarioBacktestsPage data={scenarioData} symbols={scenarioSymbols} symbol={selected}
          onSelectSymbol={symbol => setSelected(symbol)} category={scenarioCategory} setCategory={setScenarioCategory}
          scenarioKey={scenario} setScenarioKey={setScenario} />}
        {page === 'pcr' && <PcrPage data={pcr} positioning={pcrPos} coverage={pcrCoverage} symbol={pcrSymbol} setSymbol={setPcrSymbol} range={pcrRange} setRange={setPcrRange} />}
        {page === 'netvol' && <NetOptionsVolumePage data={netVol} coverage={pcrCoverage} symbol={pcrSymbol} setSymbol={setPcrSymbol} range={pcrRange} setRange={setPcrRange} />}
        {page === 'walls' && <PutCallWallsPage data={walls} coverage={pcrCoverage} symbol={wallsSymbol} setSymbol={setWallsSymbol} />}
        {page === 'retail-sentiment' && <RetailSentimentPage data={retailBook} />}
        {page === 'retail-history' && <RetailHistoryPage data={retailHistory} onSelect={setRetailSymbol} />}
        {page === 'aaii' && <AaiiSentimentPage data={aaii} />}
        {page === 'eco-strength' && <EcoStrengthPage data={macroEcoStrength} />}
        {page === 'eco-surprise' && <EcoSurprisePage data={macroEcoSurprise} />}
        {page === 'stock-surprise' && <StockSurprisePage data={macroStockSurprise} />}
        {page === 'real-yield' && <RealYieldHistoryPage data={macroRealYield} strength={macroEcoStrength} />}
        {page === 'carry' && <CarryTradePage data={macroCarryTrade} />}
        {page === 'market-heatmap' && <OthersMarketHeatmapPage data={genericData} />}
        {page === 'geopolitical-risk' && <OthersGeopoliticalRiskPage data={withRun(genericData, aiGeoRun)}
          onGenerate={refresh => generateAi('/api/others/geopolitical-risk/generate', 'geo', refresh)}
          busy={aiBusy === 'geo'} error={aiError} />}
        {page === 'ai-news' && <OthersAiNewsPage data={withRun(genericData, aiNewsRun)}
          onGenerate={refresh => generateAi('/api/others/ai-news/generate', 'ai-news', refresh)}
          busy={aiBusy === 'ai-news'} error={aiError} />}
        {page === 'momentum-heatmap' && <MomentumHeatmapPage data={genericData} />}
        {page === 'volatility-heatmap' && <VolatilityHeatmapPage data={genericData} />}
        {['gdp-growth', 'gdp-forecast', 'services-pmi', 'manuf-pmi', 'retail-sales', 'consumer-confidence', 'releases-coverage', 'vol-regime', 'carry-detail'].includes(page) && <ReportDataPage config={REPORT_PAGES[page]} data={genericData} rows={rows} symbol={selected} onSelect={symbol => setSelected(symbol)} />}

        {!reportShell && <footer className="disclaimer" id="terms">
          <strong>Informational research tool — not investment advice.</strong> Fixture values are labeled and are never presented as live data. Derived views
          (real yield, seasonality, heatmaps, ideas, backtests) are computed from labeled sources and carry their method notes. No content here is a
          recommendation, forecast, or guarantee of future results; no execution or order routing exists in this product. Market data: Twelve Data ·
          Positioning: CFTC public reports · Macro: FRED (St. Louis Fed) · Calendar: development fixture.
        </footer>}
      </ErrorBoundary>}
    </main>
  </div>;
}

createRoot(document.getElementById('root')).render(<App />);
