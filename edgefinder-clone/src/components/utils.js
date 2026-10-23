export const API = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8174';
export const timeframes = ['15M', '1H', '4H', '1D'];

export const REPORT_PAGES = {
  scorecard: { label: 'Asset Scorecard', kind: 'scorecard' },
  forex: { label: 'Forex Scorecard', kind: 'forex' },
  'top-setups': { label: 'Top Setups', kind: 'top-setups' },
  'top-setups-compact': { label: 'Top Setups (Compact)', kind: 'top-setups-compact' },
  'top-setups-macro': { label: 'Top Setups (Macro Only)', kind: 'top-setups-macro' },
  indicator: { label: 'Top Setups Indicator', kind: 'indicator' },
  'score-history': { label: 'EdgeFinder Score History', kind: 'history' },
  'trade-ideas': { label: 'Trade Ideas', kind: 'ideas' },
  'retail-sentiment': { label: 'Retail Sentiment', kind: 'crowd-retail' },
  'retail-history': { label: 'Retail Sent. History', kind: 'crowd-retail-history' },
  aaii: { label: 'AAII Sentiment', kind: 'crowd-aaii' },
  'latest-cot': { label: 'Latest COT Report', kind: 'cot-latest' },
  'cot-history': { label: 'COT Data History', kind: 'cot-history' },
  'cot-trends': { label: 'COT Trends', kind: 'cot-trends' },
  'cot-velocity': { label: 'COT Velocity', kind: 'cot-velocity' },
  'hedging-pressure': { label: 'Hedging Pressure', kind: 'hedging-pressure' },
  'cpi-year': { label: 'CPI Year x Year', kind: 'cpi' },
  'eco-strength': { label: 'Eco Strength Index', kind: 'macro-eco-strength' },
  'eco-surprise': { label: 'Eco Surprise Index', kind: 'macro-eco-surprise' },
  'stock-surprise': { label: 'Stock Surprise Meter', kind: 'macro-stock-surprise' },
  carry: { label: 'Carry Trade Scanner', kind: 'macro-carry-trade' },
  'au-heatmap': { label: 'AU Economic Heatmap', kind: 'heatmap', region: 'AU' },
  'cn-heatmap': { label: 'CN Economic Heatmap', kind: 'heatmap', region: 'CN' },
  'eu-heatmap': { label: 'EU Economic Heatmap', kind: 'heatmap', region: 'EU' },
  'jp-heatmap': { label: 'JP Economic Heatmap', kind: 'heatmap', region: 'JP' },
  'uk-heatmap': { label: 'UK Economic Heatmap', kind: 'heatmap', region: 'UK' },
  'us-heatmap': { label: 'US Economic Heatmap', kind: 'heatmap', region: 'US' },
  'ca-heatmap': { label: 'CA Economic Heatmap', kind: 'heatmap', region: 'CA' },
  'nz-heatmap': { label: 'NZ Economic Heatmap', kind: 'heatmap', region: 'NZ' },
  'ch-heatmap': { label: 'CH Economic Heatmap', kind: 'heatmap', region: 'CH' },
  'manuf-pmi': { label: 'Manufacturing PMI (store history)', kind: 'generic', endpoint: '/api/releases/Manufacturing%20PMIS/history?limit=60' },
  /* Economic Data — one entry per snapshot in `pages/Economic Data/<section>`,
     plus the index. Slugs are the fixture names, so `?page=<slug>` maps 1:1. */
  'economic-data': { label: 'Economic Data', kind: 'economic-data' },
  'gdp-growth': { label: 'GDP Growth', kind: 'economic-data' },
  'gdp-growth-forecast': { label: 'GDP Growth Forecast', kind: 'economic-data' },
  'balance-of-trade': { label: 'Balance of Trade', kind: 'economic-data' },
  'manufacturing-pmi': { label: 'Manufacturing PMI', kind: 'economic-data' },
  'retail-sales': { label: 'Retail Sales', kind: 'economic-data' },
  'consumer-confidence': { label: 'Consumer Confidence', kind: 'economic-data' },
  'services-pmi': { label: 'Services PMI', kind: 'economic-data' },
  cpi: { label: 'CPI YoY', kind: 'economic-data' },
  pce: { label: 'PCE YoY', kind: 'economic-data' },
  ppi: { label: 'PPI YoY', kind: 'economic-data' },
  nfp: { label: 'NFP', kind: 'economic-data' },
  'unemployment-rate': { label: 'Unemployment Rate', kind: 'economic-data' },
  'unemployment-claims': { label: 'Unemployment Claims', kind: 'economic-data' },
  adp: { label: 'ADP', kind: 'economic-data' },
  'wage-growth': { label: 'Wage Growth', kind: 'economic-data' },
  'job-openings': { label: 'Job Openings', kind: 'economic-data' },
  'interest-rates': { label: 'Interest Rates', kind: 'economic-data' },
  'interest-rate-projections': { label: 'Interest Rate Projections', kind: 'economic-data' },
  'yield-curve': { label: 'US Treasury Yield Curve', kind: 'economic-data' },
  'house-price-index': { label: 'House Price Index', kind: 'economic-data' },
  'housing-inventory': { label: 'Housing Inventory', kind: 'economic-data' },
  'mortgage-applications': { label: 'Mortgage Applications', kind: 'economic-data' },
  'global-housing-prices': { label: 'Global Housing Prices', kind: 'economic-data' },
  'credit-spreads': { label: 'Credit Spreads Tracker', kind: 'economic-data' },
  'btc-gold-ratio': { label: 'BTC/Gold Ratio', kind: 'economic-data' },
  'releases-coverage': { label: 'Releases Coverage / Data Quality', kind: 'generic', endpoint: '/api/releases' },
  'vol-regime': { label: 'Volatility Regime', kind: 'generic', endpoint: '/api/volatility-regime?top=66' },
  'carry-detail': { label: 'Carry Detail', kind: 'generic', endpoint: '/api/carry-scanner' },
  'gdp-forecast': { label: 'GDP Growth Forecast (legacy)', kind: 'generic', note: 'No licensed GDP forecast source is configured.' },
  seasonality: { label: 'Seasonality (derived view)', kind: 'seasonality' },
  'monthly-seasonality': { label: 'Monthly Seasonality', kind: 'seasonality-scanner' },
  'annual-seasonality': { label: 'Annual Seasonality', kind: 'seasonality-scanner' },
  'market-heatmap': { label: 'Market Heatmap', kind: 'others-market-heatmap', endpoint: '/api/others/market-heatmap' },
  'momentum-heatmap': { label: 'Momentum Heatmap', kind: 'technical-momentum', endpoint: '/api/technical-scanners/momentum' },
  'volatility-heatmap': { label: 'Volatility Heatmap', kind: 'technical-volatility', endpoint: '/api/technical-scanners/volatility' },
  calendar: { label: 'Economic Calendar', kind: 'others-calendar', endpoint: '/api/others/economic-calendar' },
  'real-yield': { label: 'Real Yield History', kind: 'macro-real-yield' },
  backtests: { label: 'Scenario Backtests', kind: 'backtests' },
  updates: { label: 'Data Updates Log', kind: 'others-updates', endpoint: '/api/others/data-updates-log' },
  'geopolitical-risk': { label: 'Geopolitical Risk Tracker', kind: 'others-geopolitical', endpoint: '/api/others/geopolitical-risk' },
  'ai-news': { label: 'AI News Feed', kind: 'others-ai-news', endpoint: '/api/others/ai-news' },
};

export const pages = [...Object.keys(REPORT_PAGES), 'setups', 'heatmap', 'macro', 'methodology', 'health', 'cot', 'history', 'ideas', 'pcr', 'netvol', 'walls'];
export const PCR_FALLBACK_COVERAGE = ['SPX500', 'XAUUSD', 'USOIL', 'SPY', 'GLD'];

export function readTheme() {
  const saved = window.localStorage.getItem('ef_theme');
  if (saved === 'dark' || saved === 'light') return saved;
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function readUrl() {
  const params = new URLSearchParams(window.location.search);
  return {
    page: pages.includes(params.get('page')) ? params.get('page') : 'scorecard',
    selected: params.get('symbol') || 'XAUUSD',
    assetClass: params.get('asset_class') || 'all',
    query: params.get('q') || '',
    timeframe: timeframes.includes(params.get('timeframe')) ? params.get('timeframe') : '1D',
    region: ['US', 'AU', 'CN', 'EU', 'JP', 'UK', 'CA', 'NZ', 'CH'].includes(params.get('region')) ? params.get('region') : 'US',
    scenario: params.get('scenario') || '',
    scenarioCategory: params.get('scenario_category') || '',
    cotSymbol: params.get('cot_symbol') || params.get('symbol') || 'USD',
  };
}

/* Every request carries a deadline: without one a stalled API connection keeps
   a page on its loading state forever with no way to tell what happened. */
export async function getJson(path, timeoutMs = 30000) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API}${path}`, { signal: controller.signal });
    if (!response.ok) throw new Error(`API request failed (${response.status})`);
    return await response.json();
  } catch (error) {
    if (error?.name === 'AbortError') throw new Error(`no response after ${Math.round(timeoutMs / 1000)}s`);
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

/* AI generations take tens of seconds; the default deadline would abort them. */
export async function postJson(path, timeoutMs = 240000) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API}${path}`, { method: 'POST', signal: controller.signal });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(body?.detail || `API request failed (${response.status})`);
    }
    return await response.json();
  } catch (error) {
    if (error?.name === 'AbortError') throw new Error(`no response after ${Math.round(timeoutMs / 1000)}s`);
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export const classLabels = {
  all: 'All assets', commodities: 'Commodities', forex: 'Forex', indices: 'Indices',
  rates: 'Rates', crypto: 'Crypto', equities: 'Equities', etfs: 'ETFs',
};

export const fmt = (value, digits = 2) => value == null ? '—' : Number(value).toLocaleString('en-US', { maximumFractionDigits: digits, minimumFractionDigits: digits });
export const fmtPct = value => value == null ? '—' : `${value >= 0 ? '+' : ''}${fmt(value)}%`;
export const fmtDate = (value, detailed = false) => value ? new Date(value).toLocaleString('en-US', detailed
  ? { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit', timeZone: 'UTC' }
  : { month: 'short', day: 'numeric', timeZone: 'UTC' }) : '—';
export const directionLabel = value => ({ strongly_constructive: 'Strongly bullish', constructive: 'Bullish', mixed: 'Mixed', unfavorable: 'Bearish', strongly_unfavorable: 'Strongly bearish', insufficient_data: 'Insufficient data' }[value] || value);
export const directionTone = value => value?.includes('constructive') ? 'bullish' : value?.includes('unfavorable') ? 'bearish' : 'neutral';
export const statusLabel = value => ({ fixture: 'Fixture', live: 'Live', delayed: 'Delayed', stale: 'Stale', missing: 'Missing', error: 'Error', disabled: 'Disabled', partial: 'Partial', healthy: 'Healthy', available: 'Available' }[value] || value || 'Unknown');
