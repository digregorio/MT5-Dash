export const API = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8174';
export const timeframes = ['15M', '1H', '4H', '1D'];

export const REPORT_PAGES = {
  scorecard: { label: 'Asset Scorecard', kind: 'scorecard' },
  forex: { label: 'Forex Scorecard', kind: 'forex' },
  'top-setups': { label: 'Top Setups', kind: 'top-setups' },
  'top-setups-compact': { label: 'Top Setups (Compact)', kind: 'top-setups-compact' },
  'top-setups-macro': { label: 'Top Setups (Macro Only)', kind: 'generic', endpoint: '/api/scanner?limit=100', note: 'Macro-only view requires a dedicated macro ranking source.' },
  'score-history': { label: 'EdgeFinder Score History', kind: 'history' },
  'trade-ideas': { label: 'Trade Ideas', kind: 'ideas' },
  'latest-cot': { label: 'Latest COT Report', kind: 'cot-latest' },
  'cot-history': { label: 'COT Data History', kind: 'cot-history' },
  'cot-trends': { label: 'COT Trends', kind: 'cot-trends' },
  'cot-velocity': { label: 'COT Velocity', kind: 'cot-velocity' },
  'hedging-pressure': { label: 'Hedging Pressure', kind: 'hedging-pressure' },
  'cpi-year': { label: 'CPI Year x Year', kind: 'cpi' },
  'eco-strength': { label: 'Eco Strength Index', kind: 'generic', note: 'No dedicated economic-strength source is configured.' },
  'eco-surprise': { label: 'Eco Surprise Index', kind: 'generic', endpoint: '/api/calendar?currency=all&impact=all', note: 'Consensus history is unavailable; actual/forecast cells remain source-labelled.' },
  'stock-surprise': { label: 'Stock Surprise Meter', kind: 'generic', note: 'No earnings-surprise source is configured.' },
  carry: { label: 'Carry Trade Scanner', kind: 'generic', endpoint: '/api/carry-scanner' },
  'au-heatmap': { label: 'AU Economic Heatmap', kind: 'heatmap', region: 'AU' },
  'cn-heatmap': { label: 'CN Economic Heatmap', kind: 'heatmap', region: 'CN' },
  'eu-heatmap': { label: 'EU Economic Heatmap', kind: 'heatmap', region: 'EU' },
  'jp-heatmap': { label: 'JP Economic Heatmap', kind: 'heatmap', region: 'JP' },
  'uk-heatmap': { label: 'UK Economic Heatmap', kind: 'heatmap', region: 'UK' },
  'us-heatmap': { label: 'US Economic Heatmap', kind: 'heatmap', region: 'US' },
  'ca-heatmap': { label: 'CA Economic Heatmap', kind: 'heatmap', region: 'CA' },
  'nz-heatmap': { label: 'NZ Economic Heatmap', kind: 'heatmap', region: 'NZ' },
  'ch-heatmap': { label: 'CH Economic Heatmap', kind: 'heatmap', region: 'CH' },
  'manuf-pmi': { label: 'Manufacturing PMI', kind: 'generic', endpoint: '/api/releases/Manufacturing%20PMIS/history?limit=60' },
  'retail-sales': { label: 'Retail Sales', kind: 'generic', endpoint: '/api/releases/Retail%20Sales%20MoM/history?limit=60' },
  'consumer-confidence': { label: 'Consumer Confidence', kind: 'generic', endpoint: '/api/releases/Consumer%20Confidence/history?limit=60' },
  'releases-coverage': { label: 'Releases Coverage / Data Quality', kind: 'generic', endpoint: '/api/releases' },
  'vol-regime': { label: 'Volatility Regime', kind: 'generic', endpoint: '/api/volatility-regime?top=66' },
  'carry-detail': { label: 'Carry Detail', kind: 'generic', endpoint: '/api/carry-scanner' },
  'gdp-growth': { label: 'GDP Growth', kind: 'macro-series', note: 'The model has no fixed series mapping in the reference metadata.' },
  'gdp-forecast': { label: 'GDP Growth Forecast', kind: 'generic', note: 'No licensed GDP forecast source is configured.' },
  'services-pmi': { label: 'Services PMI', kind: 'macro-series', note: 'No dedicated PMI source is configured.' },
  seasonality: { label: 'Monthly Seasonality', kind: 'seasonality' },
  'market-heatmap': { label: 'Market Heatmap', kind: 'generic', endpoint: '/api/market-heatmap/{symbol}', symbolScoped: true },
  'momentum-heatmap': { label: 'Momentum Heatmap', kind: 'generic', endpoint: '/api/market-heatmap/{symbol}', symbolScoped: true },
  'volatility-heatmap': { label: 'Volatility Heatmap', kind: 'generic', endpoint: '/api/market-heatmap/{symbol}', symbolScoped: true },
  calendar: { label: 'Economic Calendar', kind: 'calendar' },
  'real-yield': { label: 'Real Yield History', kind: 'generic', endpoint: '/api/real-yield/US10Y' },
  backtests: { label: 'Scenario Backtests', kind: 'backtests' },
  updates: { label: 'Data Updates Log', kind: 'updates' },
};

export const pages = [...Object.keys(REPORT_PAGES), 'setups', 'heatmap', 'macro', 'methodology', 'health', 'cot', 'history', 'ideas', 'pcr', 'netvol', 'walls'];
export const PCR_FALLBACK_COVERAGE = ['XAUUSD', 'USOIL', 'SPY', 'GLD'];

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
