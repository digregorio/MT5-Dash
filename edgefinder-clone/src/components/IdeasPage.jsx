import { PageHeader, Loading, Chip } from './ui.jsx';
import { statusLabel, fmt } from './utils.js';

export function IdeasPage({ data, symbol }) {
  if (!data) return <Loading />;
  const tone = data.idea_state === 'aligned_bullish' ? 'bullish' : data.idea_state === 'aligned_bearish' ? 'bearish' : 'neutral';
  return <div className="page">
    <PageHeader eyebrow="Ideas & Scenarios · read-only" title={`Rules-based read · ${symbol}`}
      description="A transparent check of which scorecard conditions hold right now. This is a research read, not a recommendation: no target, stop, size, or forecast is generated."
      action={<Chip status={data.status} />} />
    <div className="grid cols-3" style={{ marginBottom: 16 }}>
      <section className="card stat"><span className="stat-label">Idea state</span><div className={`stat-value chip ${tone}`} style={{ fontSize: 18 }}>{data.idea_state.replaceAll('_', ' ')}</div><div className="stat-sub">{data.headline}</div></section>
      <section className="card stat"><span className="stat-label">Composite score</span><div className="stat-value">{data.context.composite_score == null ? '—' : (data.context.composite_score > 0 ? '+' : '') + fmt(data.context.composite_score, 1)}<div className="stat-sub">edgefinder-v0 · coverage {Math.round((data.context.completeness ?? 0) * 100)}%</div></div></section>
      <section className="card stat"><span className="stat-label">Factor alignment</span><div className="stat-value" style={{ fontSize: 22 }}><span className="positive">{data.context.bull_factors} bull</span> · <span className="negative">{data.context.bear_factors} bear</span></div><div className="stat-sub">quote status: {statusLabel(data.context.quote_status)}</div></section>
    </div>
    <section className="card">
      <div className="card-header"><div><span className="caption">Every condition is shown, met or not</span><h2>Conditions</h2></div><span className="caption">{data.conditions.filter(condition => condition.met).length}/{data.conditions.length} met</span></div>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Factor</th><th>Requirement</th><th>Current</th><th>Met</th></tr></thead>
        <tbody>{data.conditions.map(condition => <tr key={condition.factor} style={{ cursor: 'default' }}>
          <td><span className="asset-cell"><strong>{condition.factor}</strong></span></td>
          <td>{condition.requirement}</td>
          <td className="num" style={{ fontFamily: 'var(--mono)' }}>{condition.current}</td>
          <td>{condition.met ? <span className="chip bullish">met</span> : <span className="chip neutral">not met</span>}</td>
        </tr>)}</tbody>
      </table></div>
      <div className="table-foot">Missing factors are listed as "not met" — they are never treated as neutral (edgefinder-v0 rule).</div>
    </section>
    <div className="note"><strong>Not advice</strong><span>{data.not_advice_note}</span></div>
  </div>;
}
