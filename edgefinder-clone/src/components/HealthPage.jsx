import { PageHeader, Chip } from './ui.jsx';
import { fmtDate, statusLabel } from './utils.js';

export function HealthPage({ health }) {
  const items = health?.items || [];
  const reporting = items.filter(item => ['healthy', 'fixture', 'live'].includes(item.status)).length;
  return <div className="page">
    <PageHeader eyebrow="System transparency" title="Data Health" description="Which evidence is live, fixture, delayed, or disabled — and when each system last reported." />
    <div className="grid cols-3" style={{ marginBottom: 16 }}>
      <section className="card stat"><span className="stat-label">Systems reporting</span><div className="stat-value">{reporting}<span style={{ fontSize: 16, color: 'var(--muted)' }}> / {items.length}</span></div><div className="stat-sub">live, fixture, or healthy</div></section>
      <section className="card stat"><span className="stat-label">Market data</span><div className="stat-value" style={{ color: health?.providers?.market_data === 'live' ? 'var(--green)' : 'var(--amber)' }}>{statusLabel(health?.providers?.market_data)}</div><div className="stat-sub">Twelve Data when key is configured</div></section>
      <section className="card stat"><span className="stat-label">Macro</span><div className="stat-value" style={{ color: health?.providers?.macro === 'live' ? 'var(--green)' : 'var(--amber)' }}>{health?.providers?.macro || 'fixture'}</div><div className="stat-sub">FRED when key is configured</div></section>
    </div>
    <section className="card"><div className="table-wrap"><table className="data-table">
      <thead><tr><th>Provider</th><th>Capability</th><th>Status</th><th className="num">Records</th><th>Last success</th></tr></thead>
      <tbody>{items.map(item => <tr key={item.name} style={{ cursor: 'default' }}>
        <td><span className="asset-cell"><strong>{item.name}</strong></span></td>
        <td>{item.capability}</td><td><Chip status={item.status} /></td>
        <td className="num">{item.records}</td>
        <td>{item.last_success_at ? fmtDate(item.last_success_at, true) : '—'}</td>
      </tr>)}</tbody>
    </table>{!items.length && <div className="empty-state">Health data unavailable.</div>}</div></section>
  </div>;
}
