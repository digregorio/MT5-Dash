import { PageHeader, Loading, Chip } from './ui.jsx';
import { fmt, fmtPct } from './utils.js';

export function SeasonalityPage({ data, symbol }) {
  if (!data) return <Loading />;
  const months = data.months || [];
  /* Same token-driven fill/ink pair as the heatmap matrix, over the green/red
     return ramp: the tint comes from the theme, and the ink follows the tint's
     strength instead of a fixed threshold on the value. */
  const seasonFill = value => {
    if (value == null) return { '--heat-bg': 'var(--surface-2)' };
    const t = Math.round(Math.max(-1, Math.min(1, value / 3)) * 100);
    const pct = Math.abs(t);
    return {
      '--heat-bg': t >= 0
        ? `color-mix(in srgb, var(--green) ${pct}%, var(--green-soft))`
        : `color-mix(in srgb, var(--red) ${pct}%, var(--red-soft))`,
      '--heat-ink': pct > 45 ? 'var(--heat-ink-strong)' : 'var(--heat-ink-soft)',
    };
  };
  return <div className="page">
    <PageHeader eyebrow="History & enrichment" title="Monthly Seasonality" description={`Average ${symbol} return per calendar month over the last ${data.years_used} years, computed from stored ${data.source_detail}. Positive/negative is color; magnitude is opacity.`}
      action={<Chip status={data.status} />} />
    <div className="grid cols-2" style={{ marginBottom: 16 }}>
      <section className="card stat"><span className="stat-label">Sample</span><div className="stat-value">{data.years_used}<span style={{ fontSize: 16, color: 'var(--muted)' }}> years</span></div><div className="stat-sub">{data.source_detail}</div></section>
      <section className="card stat"><span className="stat-label">Strongest month</span><div className="stat-value">{data.strongest_month?.month || '—'}</div><div className="stat-sub">avg {fmtPct(data.strongest_month?.avg_return_pct)} · {data.strongest_month?.win_rate ?? '—'}% win rate</div></section>
    </div>
    <section className="card">
      <div className="card-header"><div><span className="caption">Average monthly return</span><h2>Seasonal pattern</h2></div><span className="caption">±{fmt(3)}% color scale</span></div>
      <div className="table-wrap" style={{ padding: '10px 8px 6px' }}>
        <table className="heat-table">
          <thead><tr><th className="row-label">Metric</th>{months.map(m => <th key={m.month}>{m.month.slice(0, 3)}</th>)}</tr></thead>
          <tbody>
            <tr><th className="row-label"><span className="asset-cell"><strong>Avg return</strong><span>mean of monthly closes</span></span></th>
              {months.map(m => <td key={m.month}><div className="heat-cell" style={seasonFill(m.avg_return_pct)} title={`${m.month}: ${fmtPct(m.avg_return_pct)}`}>{m.avg_return_pct == null ? '—' : fmtPct(m.avg_return_pct)}</div></td>)}</tr>
            <tr><th className="row-label"><span className="asset-cell"><strong>Win rate</strong><span>% of positive months</span></span></th>
              {months.map(m => <td key={m.month}><div className="heat-cell" style={{ background: 'var(--surface-2)' }}>{m.win_rate == null ? '—' : `${m.win_rate}%`}</div></td>)}</tr>
          </tbody>
        </table>
      </div>
    </section>
    <div className="note amber"><strong>Labeled fixture</strong><span>{data.method_note} Monthly patterns are unstable through time — informational context, never a trade trigger.</span></div>
  </div>;
}
