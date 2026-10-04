import { useState } from 'react';
import { REPORT_PAGES } from './utils.js';

const NAV_TREE = [
  { label: 'Asset Scorecard', key: 'scorecard' },
  { label: 'Forex Scorecard', key: 'forex' },
  { label: 'Top Setups', children: [
    ['Top Setups', 'top-setups'], ['Top Setups (Compact)', 'top-setups-compact'], ['Top Setups (Macro Only)', 'top-setups-macro'], ['EdgeFinder Score History', 'score-history'], ['Trade Ideas', 'trade-ideas'],
  ] },
  { label: 'COT Data', children: [
    ['Latest COT Report', 'latest-cot'], ['COT Data History', 'cot-history'], ['COT Velocity', 'cot-velocity'], ['COT Trends', 'cot-trends'], ['Hedging Pressure', 'hedging-pressure'],
  ] },
  { label: 'Crowd Sentiment', children: [
    ['Retail Sentiment', null, 'No licensed retail-sentiment source is configured.'],
    ['Retail Sent. History', null, 'No licensed retail-sentiment history is available.'],
    ['Put-Call Ratio', 'pcr'], ['Net Options Volume', 'netvol'], ['Put & Call Walls', 'walls'],
    ['AAII Sentiment', null, 'The AAII survey is login-gated; no redistribution source is configured.'],
  ] },
  { label: 'Macro Scanners', children: [
    ['Economic Context', 'macro'], ['Economic Surprise', 'eco-surprise'], ['GDP Growth', 'gdp-growth'], ['GDP Growth Forecast', 'gdp-forecast'], ['Services PMI', 'services-pmi'],
  ] },
  { label: 'Economic Heatmaps', children: [
    ['AU Economic Heatmap', 'au-heatmap'], ['CA Economic Heatmap', 'ca-heatmap'], ['CH Economic Heatmap', 'ch-heatmap'],
    ['CN Economic Heatmap', 'cn-heatmap'], ['EU Economic Heatmap', 'eu-heatmap'], ['JP Economic Heatmap', 'jp-heatmap'],
    ['NZ Economic Heatmap', 'nz-heatmap'], ['UK Economic Heatmap', 'uk-heatmap'], ['US Economic Heatmap', 'us-heatmap'],
  ] },
  { label: 'Economic Data', children: [
    ['Economic Calendar', 'calendar'], ['Releases Coverage / Data Quality', 'releases-coverage'], ['CPI Year x Year', 'cpi-year'],
    ['Manufacturing PMI', 'manuf-pmi'], ['Retail Sales', 'retail-sales'], ['Consumer Confidence', 'consumer-confidence'],
  ] },
  { label: 'Economic Growth Data', children: [['GDP Growth', 'gdp-growth'], ['GDP Growth Forecast', 'gdp-forecast'], ['Services PMI', 'services-pmi']] },
  { label: 'Inflation Data', children: [['CPI Year x Year', 'cpi-year'], ['Real Yield History', 'real-yield']] },
  { label: 'Labor Market Data', children: [['Economic Calendar', 'calendar']] },
  { label: 'Interest Rates Data', children: [['Real Yield History', 'real-yield'], ['Carry Trade Scanner', 'carry'], ['Carry Detail', 'carry-detail']] },
  { label: 'US Housing Data', children: [['Economic Calendar', 'calendar']] },
  { label: 'Market Spreads', children: [
    ['BTC/GOLD Ratio', null, 'No approved source is configured.'], ['Credit Spreads Tracker', null, 'No licensed credit-spread source is configured.'], ['Put-Call Ratio', 'pcr'],
  ] },
  { label: 'Seasonality Scanners', children: [['Monthly Seasonality', 'seasonality'], ['Annual Seasonality', null, 'Annual seasonality is not part of the approved derived-data contract.']] },
  { label: 'Technical Scanners', children: [['Market Heatmap', 'market-heatmap'], ['Momentum Heatmap', 'momentum-heatmap'], ['Volatility Heatmap', 'volatility-heatmap'], ['Volatility Regime', 'vol-regime'], ['Scenario Backtests', 'backtests']] },
  { label: 'Reference', children: [
    ['Data Updates Log', 'updates'], ['Methodology', 'methodology'], ['Data Health', 'health'],
    ['AI News Feed', null, 'No licensed news provider is configured.'], ['Geopolitical Risk Tracker', null, 'No approved geopolitical-risk source is configured.'], ['Help', null, 'Help content is not yet published.'],
  ] },
];

const knownKeys = new Set(NAV_TREE.flatMap(group => group.key ? [group.key] : group.children.map(item => item[1]).filter(Boolean)));

export function ReportSidebar({ page, navigate }) {
  const [collapsed, setCollapsed] = useState(() => new Set());
  const toggle = label => setCollapsed(current => {
    const next = new Set(current);
    next.has(label) ? next.delete(label) : next.add(label);
    return next;
  });
  const renderItem = ([label, key, reason], child = false, suffix = '') => {
    const disabled = !key;
    const active = Boolean(key && page === key);
    return <button key={`${label}-${suffix}`} type="button" className={`report-nav-item ${child ? 'child' : ''} ${active ? 'active' : ''} ${disabled ? 'disabled' : ''}`}
      title={reason || undefined} aria-current={active ? 'page' : undefined} disabled={disabled}
      onClick={() => { if (key) navigate(key); }}>{label}</button>;
  };

  return <aside className="report-sidebar">
    <div className="report-title">EdgeFinder</div>
    <div className="report-nav">
      {NAV_TREE.map(group => group.key
        ? renderItem([group.label, group.key])
        : <section className="report-nav-group" key={group.label}>
          <button type="button" className={`report-nav-item group ${group.children.some(([, key]) => key && page === key) ? 'group-active' : ''}`}
            aria-expanded={!collapsed.has(group.label)} onClick={() => toggle(group.label)}>
            <span className="report-caret" aria-hidden="true">{collapsed.has(group.label) ? '▸' : '▾'}</span>{group.label}
          </button>
          {!collapsed.has(group.label) && group.children.map((item, index) => renderItem(item, true, String(index)))}
        </section>)}
      {Object.entries(REPORT_PAGES).filter(([key]) => !knownKeys.has(key)).map(([key, config]) => renderItem([config.label, key], true, key))}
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
