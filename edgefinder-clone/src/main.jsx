import { useEffect, useMemo, useState } from 'react';
import { createRoot } from 'react-dom/client';
import {
  API, timeframes, REPORT_PAGES, pages, PCR_FALLBACK_COVERAGE, readTheme, readUrl, getJson,
  fmtDate,
} from './components/utils.js';
import { ErrorBoundary } from './components/ui.jsx';
import { ReportSidebar, Sidebar } from './components/Sidebar.jsx';
import { ReportRankingVariant } from './components/ReportRankingVariant.jsx';
import { EconomicHeatmap } from './components/EconomicHeatmap.jsx';
import { CalendarPage } from './components/CalendarPage.jsx';
import { MacroPage } from './components/MacroPage.jsx';
import { Methodology } from './components/Methodology.jsx';
import { HealthPage } from './components/HealthPage.jsx';
import { PriceChart, OfflineState } from './components/PriceChart.jsx';
import { SeasonalityPage } from './components/SeasonalityPage.jsx';
import { ScoreHistoryPage } from './components/ScoreHistoryPage.jsx';
import { UpdatesPage } from './components/UpdatesPage.jsx';
import { IdeasPage } from './components/IdeasPage.jsx';
import { MarketHeatmapPage } from './components/MarketHeatmapPage.jsx';
import { ReportDataPage } from './components/ReportDataPage.jsx';
import { ForexScorecard } from './components/ForexScorecardWrapper.jsx';
import Scorecard from './Scorecard.jsx';
import ForexScorecardCanvas from './ForexScorecard.jsx';
import TopSetupsCanvas from './TopSetups.jsx';
import TopSetupsCompact from './TopSetupsCompact.jsx';
import { CpiYearXYearPage } from './CpiPages.jsx';
import { CotHistoryPage, CotTrendsPage, CotVelocityPage, LatestCotReport } from './CotPages.jsx';
import { HedgingPressurePage } from './HedgingPressure.jsx';
import ScenarioBacktestsPage, { Control, REFERENCE_DISCLAIMER } from './ScenarioBacktests.jsx';
import { NetOptionsVolumePage, PutCallWallsPage, PcrPage } from './OptionsPages.jsx';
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
  const [pcrSymbol, setPcrSymbol] = useState(
    PCR_FALLBACK_COVERAGE.includes(initial.selected) ? initial.selected : 'XAUUSD');
  const [pcrRange, setPcrRange] = useState('window');
  const [netVol, setNetVol] = useState(null);
  const [walls, setWalls] = useState(null);
  const [scanner, setScanner] = useState(null);
  const [overview, setOverview] = useState(null);
  const [chart, setChart] = useState(null);
  const [health, setHealth] = useState(null);
  const [macro, setMacro] = useState(null);
  const [calendar, setCalendar] = useState(null);
  const [heatmap, setHeatmap] = useState(null);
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
  const [cpiCurrency, setCpiCurrency] = useState('USD');
  const [cpiData, setCpiData] = useState(null);
  const [cpiCountries, setCpiCountries] = useState([]);
  const [updates, setUpdates] = useState(null);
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
    if (region !== 'US') params.set('region', region);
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
    if (!['history', 'score-history', 'updates'].includes(page)) return;
    let cancelled = false;
    getJson(`/api/assets/${encodeURIComponent(selected)}/score-history?points=30`).then(data => { if (!cancelled) setScoreHistory(data); }).catch(() => {});
    getJson('/api/updates-log?limit=25').then(data => { if (!cancelled) setUpdates(data); }).catch(() => {});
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
    if (page !== 'walls') return;
    let cancelled = false;
    setWalls(null);
    getJson(`/api/options/${encodeURIComponent(pcrSymbol)}/walls`).then(data => { if (!cancelled) setWalls(data); }).catch(() => { if (!cancelled) setWalls({ error: true }); });
    return () => { cancelled = true; };
  }, [page, pcrSymbol, refreshTick]);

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
    if (!['top-setups', 'setups', 'top-setups-compact'].includes(page)) return undefined;
    let cancelled = false;
    setTopSetups(null); setTopSetupsError('');
    getJson('/api/top-setups', 60000)
      .then(data => { if (!cancelled) setTopSetups(data); })
      .catch(error => { if (!cancelled) setTopSetupsError(error?.message || 'request failed'); });
    return () => { cancelled = true; };
  }, [page, refreshTick, topSetupsRetry]);

  useEffect(() => {
    if (page !== 'scorecard' && page !== 'forex') return;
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

  useEffect(() => {
    const config = REPORT_PAGES[page];
    if (!config?.region) return;
    let cancelled = false;
    setHeatmap(null);
    getJson(`/api/economic-heatmap/${config.region}?window=8`).then(data => { if (!cancelled) setHeatmap(data); }).catch(() => {});
    return () => { cancelled = true; };
  }, [page, refreshTick]);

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
        {page === 'forex' && <ForexScorecard history={scoreHistory} overview={overview} chart={chart} pack={pack} packError={packError} onRetryPack={() => setPackRetry(attempt => attempt + 1)} timeframe={timeframe} setTimeframe={setTimeframe} rows={rows} selected={selected} onSelect={openAsset} />}
        {['top-setups', 'setups'].includes(page) && <TopSetupsCanvas pack={topSetups} error={topSetupsError} onRetry={() => setTopSetupsRetry(attempt => attempt + 1)} onSelect={openAsset} />}
        {page === 'top-setups-compact' && <TopSetupsCompact pack={topSetups} error={topSetupsError} onRetry={() => setTopSetupsRetry(attempt => attempt + 1)} onSelect={openAsset} />}
        {page === 'cpi-year' && <CpiYearXYearPage data={cpiData} currency={cpiCurrency} countries={cpiCountries} onSelect={setCpiCurrency} />}
        {page === 'top-setups-macro' && <ReportRankingVariant config={REPORT_PAGES[page]} rows={filteredRows} selected={selected} onSelect={openAsset} />}
        {['heatmap', 'au-heatmap', 'cn-heatmap', 'eu-heatmap', 'jp-heatmap', 'uk-heatmap', 'us-heatmap', 'ca-heatmap', 'nz-heatmap', 'ch-heatmap'].includes(page) && <EconomicHeatmap heatmap={heatmap} region={REPORT_PAGES[page]?.region || region} setRegion={setRegion} />}
        {page === 'calendar' && <CalendarPage calendar={calendar} />}
        {page === 'macro' && <MacroPage macro={macro} navigate={navigate} />}
        {page === 'methodology' && <Methodology />}
        {page === 'health' && <HealthPage health={health} />}
        {page === 'seasonality' && <SeasonalityPage data={seasonality} symbol={selected} />}
        {['cot', 'latest-cot'].includes(page) && <LatestCotReport data={cotBoard} />}
        {page === 'cot-velocity' && <CotVelocityPage data={cotVelocity} />}
        {page === 'cot-trends' && <CotTrendsPage data={cotTrends} selected={cotTrendSymbols} onToggle={symbol => setCotTrendSymbols(current => current.includes(symbol) ? current.filter(name => name !== symbol) : [...current, symbol])} />}
        {page === 'cot-history' && <CotHistoryPage data={cotHistory} onSelect={setCotSymbol} />}
        {page === 'hedging-pressure' && <HedgingPressurePage data={hedging} history={hedgingHistory} symbol={hedgingSymbol} onSelectSymbol={setHedgingSymbol} />}
        {['history', 'score-history'].includes(page) && <ScoreHistoryPage data={scoreHistory} symbol={selected} symbols={rows.map(row => row.instrument.symbol)} onSelect={symbol => setSelected(symbol)} />}
        {page === 'updates' && <UpdatesPage data={updates} />}
        {page === 'ideas' && <IdeasPage data={idea} symbol={selected} />}
        {page === 'trade-ideas' && <IdeasPage data={idea} symbol={selected} />}
        {page === 'backtests' && <ScenarioBacktestsPage data={scenarioData} symbols={scenarioSymbols} symbol={selected}
          onSelectSymbol={symbol => setSelected(symbol)} category={scenarioCategory} setCategory={setScenarioCategory}
          scenarioKey={scenario} setScenarioKey={setScenario} />}
        {page === 'pcr' && <PcrPage data={pcr} positioning={pcrPos} coverage={pcrCoverage} symbol={pcrSymbol} setSymbol={setPcrSymbol} range={pcrRange} setRange={setPcrRange} />}
        {page === 'netvol' && <NetOptionsVolumePage data={netVol} coverage={pcrCoverage} symbol={pcrSymbol} setSymbol={setPcrSymbol} range={pcrRange} setRange={setPcrRange} />}
        {page === 'walls' && <PutCallWallsPage data={walls} coverage={pcrCoverage} symbol={pcrSymbol} setSymbol={setPcrSymbol} />}
        {['market-heatmap', 'momentum-heatmap', 'volatility-heatmap'].includes(page) && <MarketHeatmapPage data={genericData} config={REPORT_PAGES[page]} rows={rows} symbol={selected} onSelect={symbol => setSelected(symbol)} />}
        {['eco-strength', 'eco-surprise', 'stock-surprise', 'gdp-growth', 'gdp-forecast', 'services-pmi', 'real-yield', 'carry', 'manuf-pmi', 'retail-sales', 'consumer-confidence', 'releases-coverage', 'vol-regime', 'carry-detail'].includes(page) && <ReportDataPage config={REPORT_PAGES[page]} data={genericData} rows={rows} symbol={selected} onSelect={symbol => setSelected(symbol)} />}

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
