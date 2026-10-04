import { PageHeader, Loading } from './ui.jsx';
import { fmt, fmtDate } from './utils.js';

export function ScoreHistoryPage({ data, symbol, symbols = [], onSelect }) {
  if (!data) return <Loading />;
  const points = data.points || [];
  // Reference picker: "Symbol AUDCAD AUDCHF …" — a full symbol dropdown. The
  // score is asset-scoped, so the picker drives the app selection and the
  // pack/history fetches follow.
  const options = symbols.length ? symbols : [symbol];
  const values = points.map(point => point.score);
  const width = 960, height = 220, padX = 18, padTop = 14, padBottom = 22;
  const numeric = values.filter(value => value != null);
  const y = value => height - padBottom - ((value + 10) / 20) * (height - padTop - padBottom);
  const x = index => padX + (index / Math.max(1, values.length - 1)) * (width - padX * 2);
  const line = values.map((value, index) => `${x(index)},${y(value)}`).join(' ');
  const zero = y(0);
  return <div className="page">
    <PageHeader eyebrow="History & enrichment" title="Score History" description={`How the context score for ${symbol} evolved over the stored snapshot window. Auditable history — every point is a saved snapshot, never recomputed retroactively.`}
      action={<div className="report-symbol-control"><span className="caption">Symbol</span><select className="ef-select ef-select-inline" aria-label="Symbol" value={symbol} onChange={event => onSelect?.(event.target.value)}>{options.map(item => <option key={item} value={item}>{item}</option>)}</select></div>} />
    <section className="card">
      <div className="card-header"><div><span className="caption">edgefinder-v0 · −10..+10</span><h2>Score over time</h2></div><span className="caption">{points.length} snapshots</span></div>
      {points.length ? <div className="chart-box">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Score history chart">
          <rect x={padX} y={y(6)} width={width - padX * 2} height={y(2) - y(6)} fill="var(--green-soft)" opacity="0.55" />
          <rect x={padX} y={y(-2)} width={width - padX * 2} height={y(-6) - y(-2)} fill="var(--red-soft)" opacity="0.55" />
          <line x1={padX} x2={width - padX} y1={zero} y2={zero} stroke="var(--line)" strokeDasharray="4 4" strokeWidth="1" />
          {numeric.length ? <polyline points={points.map((point, index) => ({ value: point.score, x: x(index) })).filter(item => item.value != null).map((item, idx) => `${item.x},${y(item.value)}`).join(' ')} fill="none" stroke="var(--blue)" strokeWidth="2" vectorEffect="non-scaling-stroke" /> : null}
          {points.map((point, index) => point.score != null ? <circle key={`pt${index}`} cx={x(index)} cy={y(point.score)} r="2.5" fill="var(--blue)" /> : null)}
        </svg>
        <div className="chart-labels"><span>{fmtDate(points[0].calculated_at)}</span><span>0</span><span>{fmtDate(points.at(-1).calculated_at)}</span></div>
      </div> : <div className="empty-state">No score snapshots stored yet.</div>}
    </section>
    <div className="grid cols-2" style={{ marginTop: 16 }}>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Latest vs window</span>
        <div className="module-row"><span>Latest score</span><strong style={{ fontFamily: 'var(--mono)' }}>{values.length ? fmt(values.filter(v => v != null).at(-1) ?? values.at(-1), 1) : '—'}</strong></div>
        <div className="module-row"><span>Window mean</span><strong style={{ fontFamily: 'var(--mono)' }}>{values.filter(v => v != null).length ? fmt(values.filter(v => v != null).reduce((acc, v) => acc + v, 0) / values.filter(v => v != null).length, 1) : '—'}</strong></div>
        <div className="module-row"><span>Window max / min</span><strong style={{ fontFamily: 'var(--mono)' }}>{values.filter(v => v != null).length ? `${fmt(Math.max(...values.filter(v => v != null)), 1)} / ${fmt(Math.min(...values.filter(v => v != null)), 1)}` : '—'}</strong></div>
      </section>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Why this matters</span>
        <h2 style={{ margin: '8px 0', fontWeight: 500 }}>Snapshots, not backfills</h2>
        <p style={{ color: 'var(--muted)', fontSize: 13, lineHeight: 1.6 }}>Scores are persisted when calculated. A score is never recomputed with today's data for a past date — that would fabricate a backtest. In fixture mode the series is labeled accordingly.</p>
      </section>
    </div>
  </div>;
}
