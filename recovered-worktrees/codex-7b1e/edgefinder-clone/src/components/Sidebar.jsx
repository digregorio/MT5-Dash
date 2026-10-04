import { useState } from 'react';
import { REPORT_PAGES } from './utils.js';

/* ---------------- Shell ---------------- */

const NAV = [
  { group: 'Scorecards', items: [['scorecard', 'Asset Scorecard'], ['forex', 'Forex Scorecard']] },
  { group: 'Rankings', items: [['setups', 'Top Setups']] },
  { group: 'Macro', items: [['heatmap', 'Economic Heatmap'], ['calendar', 'Economic Calendar'], ['macro', 'Macro Context']] },
  { group: 'History', items: [['history', 'Score History'], ['updates', 'Data Updates Log'], ['seasonality', 'Monthly Seasonality'], ['cot', 'COT Positioning']] },
  { group: 'Ideas & Scenarios', items: [['ideas', 'Trade Ideas (read-only)'], ['backtests', 'Scenario Backtests']] },
  { group: 'Options', items: [['pcr', 'Put-Call Ratio'], ['netvol', 'Net Options Volume']] },
  { group: 'Reference', items: [['methodology', 'Methodology'], ['health', 'Data Health']] },
];

const DISABLED = [
  ['Crowd Sentiment', 'Retail sentiment has no free reliable source; module stays disabled.'],
];

/* Reference sidebar hierarchy (prints/NEW prints, 2026-09). The reference is an
   accordion: bold group headers with indented children, and the options pages
   live under "Crowd Sentiment" — never as top-level rows. Entries whose source
   does not exist stay visible but unreachable, with the reason attached, which
   is this project's convention for a module that has no feed. */
const NAV_TREE = [
  { label: 'Asset Scorecard', key: 'scorecard' },
  { label: 'Forex Scorecard', key: 'forex' },
  { label: 'Top Setups', children: [
    { label: 'Top Setups', key: 'top-setups' },
    { label: 'Top Setups (Compact)', key: 'top-setups-compact' },
    { label: 'Top Setups (Macro Only)', key: 'top-setups-macro' },
    { label: 'EdgeFinder Score History', key: 'score-history' },
    { label: 'Trade Ideas', key: 'trade-ideas' },
  ] },
  { label: 'COT Data', children: [
    { label: 'Latest COT Report', key: 'latest-cot' },
    { label: 'COT Data History', key: 'cot-history' },
    { label: 'COT Velocity', key: 'cot-velocity' },
    { label: 'COT Trends', key: 'cot-trends' },
    { label: 'Hedging Pressure', key: 'hedging-pressure' },
  ] },
  { label: 'Crowd Sentiment', children: [
    { label: 'Retail Sentiment', unavailable: 'No licensed retail-sentiment feed is configured; the module stays off instead of showing a fixture.' },
    { label: 'Retail Sent. History', unavailable: 'Same missing source as Retail Sentiment — no licensed history to plot.' },
    { label: 'Put-Call Ratio', key: 'pcr' },
    { label: 'Net Options Volume', key: 'netvol' },
    { label: 'Put & Call Walls', key: 'walls' },
    { label: 'AAII Sentiment', unavailable: 'The AAII survey is login-gated; no free redistribution endpoint is configured.' },
  ] },
];

/* Every route in REPORT_PAGES stays reachable: the tree places the pages whose
   reference position is known from the prints, and the remainder is appended in
   catalogue order, so a new REPORT_PAGES key can never silently drop out. */
const NAV_TREE_KEYS = new Set(NAV_TREE.flatMap(entry => entry.children ? entry.children.map(child => child.key) : [entry.key]).filter(Boolean));

export function ReportSidebar({ page, navigate, health }) {
  const [collapsed, setCollapsed] = useState(() => new Set());
  const toggleGroup = label => setCollapsed(current => {
    const next = new Set(current);
    if (next.has(label)) next.delete(label); else next.add(label);
    return next;
  });
  const renderItem = (entry, isChild) => {
    const unavailable = Boolean(entry.unavailable);
    const active = !unavailable && entry.key && page === entry.key;
    return <button key={entry.label} type="button" title={entry.unavailable}
      className={`report-nav-item ${isChild ? 'child' : ''} ${active ? 'active' : ''} ${unavailable ? 'disabled' : ''}`}
      aria-current={active ? 'page' : undefined} disabled={unavailable}
      onClick={() => { if (!unavailable) navigate(entry.key); }}>{entry.label}</button>;
  };
  return <aside className="report-sidebar">
    <div className="report-title">EdgeFinder</div>
    <div className="report-nav">
      {NAV_TREE.map(entry => entry.children
        ? <div className="report-nav-group" key={entry.label}>
          <button type="button" className={`report-nav-item group ${entry.children.some(child => child.key && child.key === page) ? 'group-active' : ''}`}
            aria-expanded={!collapsed.has(entry.label)} onClick={() => toggleGroup(entry.label)}>
            <span className="report-caret">{collapsed.has(entry.label) ? '▸' : '▾'}</span>{entry.label}
          </button>
          {!collapsed.has(entry.label) && entry.children.map(child => renderItem(child, true))}
        </div>
        : renderItem(entry, false))}
      {Object.entries(REPORT_PAGES).filter(([key]) => !NAV_TREE_KEYS.has(key)).map(([key, config]) => renderItem({ label: config.label, key }, false))}
    </div>
    <div className="report-source">www.a1trading.com/edgefinder/</div>
  </aside>;
}

export function Sidebar({ page, navigate, health }) {
  const live = health?.providers?.market_data === 'live';
  const cotLive = health?.providers?.positioning === 'live';
  return <aside className="sidebar">
    <div className="brand"><span className="brand-mark">EF</span><span><strong>EdgeFinder</strong><small>market intelligence</small></span></div>
    {NAV.map(group => <nav className="nav-group" key={group.group} aria-label={group.group}>
      <div className="nav-group-header">{group.group}</div>
      {group.items.map(([key, label]) => <button key={key} className={page === key ? 'nav-item active' : 'nav-item'} aria-current={page === key ? 'page' : undefined} onClick={() => navigate(key)}>{label}{key === 'cot' && cotLive ? <span className="status-dot ok" /> : null}</button>)}
    </nav>)}
    <nav className="nav-group" aria-label="Unavailable modules">
      <div className="nav-group-header">Not connected</div>
      {DISABLED.map(([label, reason]) => <button key={label} className="nav-item" disabled title={reason} style={{ opacity: 0.45, cursor: 'not-allowed' }}>{label}</button>)}
    </nav>
    <div className="sidebar-foot">
      <span>Market data: {live ? 'live (Twelve Data)' : 'fixture'}</span>
      <small>Macro: {health?.providers?.macro || 'fixture'} · COT: {cotLive ? 'live (CFTC)' : health?.providers?.positioning || 'fixture'} · read-only</small>
    </div>
  </aside>;
}
