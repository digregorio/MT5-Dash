import { useState } from 'react';
import { REPORT_PAGES } from './utils.js';

export const NAV_TREE = [
  { label: 'Asset Scorecard', key: 'scorecard' },
  { label: 'Forex Scorecard', key: 'forex' },
  { label: 'Top Setups', children: [
    ['Top Setups', 'top-setups'], ['Top Setups (Compact)', 'top-setups-compact'], ['Top Setups (Macro Only)', 'top-setups-macro'], ['Top Setups Indicator', 'indicator'], ['EdgeFinder Score History', 'score-history'], ['Trade Ideas', 'trade-ideas'],
  ] },
  { label: 'COT Data', children: [
    ['Latest COT Report', 'latest-cot'], ['COT Data History', 'cot-history'], ['COT Velocity', 'cot-velocity'], ['COT Trends', 'cot-trends'], ['Hedging Pressure', 'hedging-pressure'],
  ] },
  { label: 'Crowd Sentiment', children: [
    ['Retail Sentiment', 'retail-sentiment'],
    ['Retail Sent. History', 'retail-history'],
    ['Put-Call Ratio', 'pcr'], ['Net Options Volume', 'netvol'], ['Put & Call Walls', 'walls'],
    ['AAII Sentiment', 'aaii'],
  ] },
  { label: 'Macro Scanners', children: [
    ['Eco Surprise Index', 'eco-surprise'], ['Eco Strength Index', 'eco-strength'],
    ['Real Yield History', 'real-yield'], ['Stock Surprise Meter', 'stock-surprise'],
    ['Carry Trade Scanner', 'carry'],
  ] },
  { label: 'Economic Heatmaps', children: [
    ['US Economic Heatmap', 'us-heatmap'], ['EU Economic Heatmap', 'eu-heatmap'], ['UK Economic Heatmap', 'uk-heatmap'],
    ['JP Economic Heatmap', 'jp-heatmap'], ['CA Economic Heatmap', 'ca-heatmap'], ['AU Economic Heatmap', 'au-heatmap'],
    ['NZ Economic Heatmap', 'nz-heatmap'], ['CH Economic Heatmap', 'ch-heatmap'], ['CN Economic Heatmap', 'cn-heatmap'],
  ] },
  /* The reference menu groups the five Economic Data sections under a single
     parent; Market Spreads sits beside it at the top level.  Children keep the
     reference's order and labels (e.g. "NFP (USA)"). */
  { label: 'Economic Data', children: [
    ['Economic Data Index', 'economic-data'],
    { label: 'Economic Growth Data', children: [
      ['GDP Growth', 'gdp-growth'], ['GDP Growth Forecast', 'gdp-growth-forecast'], ['Services PMI', 'services-pmi'],
      ['Manufacturing PMI', 'manufacturing-pmi'], ['Retail Sales', 'retail-sales'], ['Consumer Confidence', 'consumer-confidence'],
      ['Balance of Trade', 'balance-of-trade'],
    ] },
    { label: 'Inflation Data', children: [
      ['CPI YoY', 'cpi'], ['PPI YoY', 'ppi'], ['PCE YoY (USA)', 'pce'],
    ] },
    { label: 'Labor Market Data', children: [
      ['NFP (USA)', 'nfp'], ['ADP (USA)', 'adp'], ['Unemployment Rate', 'unemployment-rate'],
      ['Unemployment Claims (USA)', 'unemployment-claims'], ['Job Openings (USA)', 'job-openings'],
      ['Wage Growth (USA)', 'wage-growth'],
    ] },
    { label: 'Interest Rates Data', children: [
      ['Interest Rates', 'interest-rates'], ['Interest Rate Projections', 'interest-rate-projections'],
      ['US Treasury Yield Curve', 'yield-curve'],
    ] },
    { label: 'US Housing Data', children: [
      ['House Price Index', 'house-price-index'], ['Housing Inventory', 'housing-inventory'],
      ['Mortgage Applications', 'mortgage-applications'], ['Global Housing Prices', 'global-housing-prices'],
    ] },
  ] },
  { label: 'Market Spreads', children: [
    ['BTC/GOLD Ratio', 'btc-gold-ratio'], ['Credit Spreads Tracker', 'credit-spreads'],
  ] },
  { label: 'Seasonality Scanners', children: [['Monthly Seasonality', 'monthly-seasonality'], ['Annual Seasonality', 'annual-seasonality']] },
  { label: 'Technical Scanners', children: [['Momentum Heatmap', 'momentum-heatmap'], ['Volatility Heatmap', 'volatility-heatmap'], ['Volatility Regime', 'vol-regime'], ['Scenario Backtests', 'backtests']] },
  /* The export's Others branch: five working pages and the still-unpublished Help. */
  { label: 'Others', children: [
    ['AI News Feed', 'ai-news'], ['Geopolitical Risk Tracker', 'geopolitical-risk'],
    ['Market Heatmap', 'market-heatmap'], ['Economic Calendar', 'calendar'], ['Data Updates Log', 'updates'],
    ['Help', null, 'Help content is not yet published.'],
  ] },
  { label: 'Reference', children: [
    ['Methodology', 'methodology'], ['Data Health', 'health'],
    ['Releases Coverage / Data Quality', 'releases-coverage'],
  ] },
  /* Clone-only store pages: routes that exist in this build but have no entry
     in the reference menu, kept together so the reference branches stay exact. */
  { label: 'Clone-only Pages', children: [
    ['Economic Context', 'macro'], ['CPI Year x Year', 'cpi-year'], ['Manufacturing PMI (store history)', 'manuf-pmi'],
    ['GDP Growth Forecast (legacy)', 'gdp-forecast'], ['Carry Detail', 'carry-detail'],
    ['Seasonality (derived view)', 'seasonality'],
  ] },
];

const navKeys = children => children.flatMap(item => Array.isArray(item)
  ? (item[1] ? [item[1]] : [])
  : navKeys(item.children));
const knownKeys = new Set(NAV_TREE.flatMap(group => group.key ? [group.key] : navKeys(group.children)));

export function ReportSidebar({ page, navigate }) {
  const [collapsed, setCollapsed] = useState(() => new Set());
  const toggle = label => setCollapsed(current => {
    const next = new Set(current);
    next.has(label) ? next.delete(label) : next.add(label);
    return next;
  });
  const renderItem = ([label, key, reason], depth = 0, suffix = '') => {
    const disabled = !key;
    const active = Boolean(key && page === key);
    return <button key={`${label}-${suffix}`} type="button" className={`report-nav-item ${depth ? 'child' : ''} ${depth > 1 ? 'nested' : ''} ${active ? 'active' : ''} ${disabled ? 'disabled' : ''}`}
      title={reason || undefined} aria-current={active ? 'page' : undefined} disabled={disabled}
      onClick={() => { if (key) navigate(key); }}>{label}</button>;
  };

  const holdsPage = children => children.some(item => Array.isArray(item)
    ? Boolean(item[1] && page === item[1])
    : holdsPage(item.children));

  const renderGroup = (label, children, depth, suffix) => <section className={`report-nav-group ${depth ? 'nested' : ''}`} key={`${label}-${suffix}`}>
    <button type="button" className={`report-nav-item group ${depth ? 'subgroup' : ''} ${holdsPage(children) ? 'group-active' : ''}`}
      aria-expanded={!collapsed.has(label)} onClick={() => toggle(label)}>
      <span className="report-caret" aria-hidden="true">{collapsed.has(label) ? '▸' : '▾'}</span>{label}
    </button>
    {!collapsed.has(label) && children.map((item, index) => Array.isArray(item)
      ? renderItem(item, depth + 1, String(index))
      : renderGroup(item.label, item.children, depth + 1, String(index)))}
  </section>;

  return <aside className="report-sidebar">
    <div className="report-title">EdgeFinder</div>
    <div className="report-nav">
      {NAV_TREE.map(group => group.key
        ? renderItem([group.label, group.key])
        : renderGroup(group.label, group.children, 0, group.label))}
      {Object.entries(REPORT_PAGES).filter(([key]) => !knownKeys.has(key)).map(([key, config]) => renderItem([config.label, key], 1, key))}
    </div>
    <div className="report-source">www.a1trading.com/edgefinder/</div>
  </aside>;
}

const NAV = [
  { group: 'Scorecards', items: [['scorecard', 'Asset Scorecard'], ['forex', 'Forex Scorecard']] },
  { group: 'Rankings', items: [['setups', 'Top Setups']] },
  { group: 'Macro', items: [['heatmap', 'Economic Heatmap'], ['calendar', 'Economic Calendar'], ['macro', 'Macro Context']] },
  { group: 'History', items: [['history', 'Score History'], ['updates', 'Data Updates Log'], ['seasonality', 'Monthly Seasonality'], ['cot', 'COT Positioning']] },
  { group: 'Ideas & Scenarios', items: [['ideas', 'Trade Ideas (read-only)'], ['backtests', 'Scenario Backtests']] },
  { group: 'Options', items: [['pcr', 'Put-Call Ratio'], ['netvol', 'Net Options Volume']] },
  { group: 'Reference', items: [['methodology', 'Methodology'], ['health', 'Data Health']] },
];

export function Sidebar({ page, navigate, health }) {
  const live = health?.providers?.market_data === 'live';
  const cotLive = health?.providers?.positioning === 'live';
  return <aside className="sidebar">
    <div className="brand"><span className="brand-mark">EF</span><span><strong>EdgeFinder</strong><small>market intelligence</small></span></div>
    {NAV.map(group => <nav className="nav-group" key={group.group} aria-label={group.group}>
      <div className="nav-group-header">{group.group}</div>
      {group.items.map(([key, label]) => <button key={key} className={page === key ? 'nav-item active' : 'nav-item'} aria-current={page === key ? 'page' : undefined} onClick={() => navigate(key)}>{label}{key === 'cot' && cotLive ? <span className="status-dot ok" /> : null}</button>)}
    </nav>)}
    <div className="sidebar-foot"><span>Market data: {live ? 'live (Twelve Data)' : 'fixture'}</span><small>Macro: {health?.providers?.macro || 'fixture'} · COT: {cotLive ? 'live (CFTC)' : health?.providers?.positioning || 'fixture'} · read-only</small></div>
  </aside>;
}
