import { PageHeader, Chip } from './ui.jsx';
import { fmt } from './utils.js';

export function MacroPage({ macro, navigate }) {
  const observations = macro?.observations || [];
  return <div className="page">
    <PageHeader eyebrow="Macro context" title="The environment around markets" description="Rates, inflation breakevens, and energy from FRED when a key is configured — labeled fixtures otherwise."
      action={<button className="pill-btn" onClick={() => navigate('heatmap')}>Open heatmap →</button>} />
    <section className="card card-pad" style={{ marginBottom: 16 }}>
      <span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Current regime</span>
      <h2 style={{ margin: '8px 0 4px', fontWeight: 500 }}>{macro?.regime?.label || 'Macro data unavailable'}</h2>
      <span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Curve 10Y−2Y: {fmt(macro?.regime?.curve_10y_2y, 2)}pp · derived from {macro?.regime?.derived_from?.join(' + ')}</span>
      <div style={{ marginTop: 10 }}><Chip status={macro?.regime?.quality || 'missing'} /></div>
    </section>
    <div className="grid cols-4">
      {observations.map(observation => <section className="card stat" key={observation.series_id}>
        <span className="stat-label">{observation.label}</span>
        <div className="stat-value">{fmt(observation.value)}{observation.unit === '%' ? '%' : ''}</div>
        <div className="stat-sub">{observation.period} · {observation.frequency}{observation.change != null ? ` · Δ ${observation.change >= 0 ? '+' : ''}${fmt(observation.change)}` : ''}</div>
        <div style={{ marginTop: 8 }}><Chip status={observation.status} /></div>
      </section>)}
    </div>
    <div className="note"><strong>Provenance</strong><span>Every observation keeps source, period, release timestamp, and quality state; the regime line is derived, never a vendor number.</span></div>
  </div>;
}
