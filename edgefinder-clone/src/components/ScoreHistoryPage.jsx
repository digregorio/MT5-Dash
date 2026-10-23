import { PageHeader, Loading, Chip } from './ui.jsx';
import { fmt, fmtDate } from './utils.js';

/* Score History plots the EdgeFinder score — the asset's Top Setups row (Σ of
   its 18 marks), the same number the Top Setups pages, the Asset Scorecard
   total and the Forex Scorecard gauge print — one point per UTC day, as the
   worker stored it (`daily`, built from `reference_score`). The edgefinder-v0
   composite that travels beside it in `points[].score` is legacy context and is
   not charted. Nothing is interpolated or backfilled: a day without a stored
   snapshot is a gap. */
const BAND = 5;
const RANGE = 12;

const dayLabel = day => new Date(`${day}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });

export function ScoreHistoryPage({ data, symbol, symbols = [], onSelect }) {
  if (!data) return <Loading />;
  const daily = (data.daily || []).filter(point => typeof point.score === 'number');
  const status = data.status || 'unknown';
  const isFixture = status === 'fixture';
  const options = symbols.length ? symbols : [symbol];
  const values = daily.map(point => point.score);
  const span = Math.max(RANGE, ...values.map(value => Math.abs(value)));
  const width = 960, height = 220, padX = 18, padTop = 14, padBottom = 22;
  const y = value => height - padBottom - ((value + span) / (2 * span)) * (height - padTop - padBottom);
  const x = index => padX + (index / Math.max(1, daily.length - 1)) * (width - padX * 2);
  const zero = y(0);

  /* Sessions without a stored snapshot (the worker writes when it runs). */
  const gaps = [];
  for (let index = 1; index < daily.length; index += 1) {
    const days = Math.round((Date.parse(daily[index].date) - Date.parse(daily[index - 1].date)) / 86400000);
    if (days > 1) gaps.push(`${dayLabel(daily[index - 1].date)} → ${dayLabel(daily[index].date)} (${days - 1} day${days > 2 ? 's' : ''} without a snapshot)`);
  }
  /* The line only joins consecutive sessions, so a gap is never drawn over. */
  const segments = [];
  daily.forEach((point, index) => {
    const consecutive = index > 0 && Math.round((Date.parse(point.date) - Date.parse(daily[index - 1].date)) / 86400000) === 1;
    if (!consecutive) segments.push([]);
    segments.at(-1).push(`${x(index)},${y(point.score)}`);
  });
  const mean = values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : null;

  return <div className="page">
    <PageHeader eyebrow="History & enrichment" title="Score History" description={`The EdgeFinder score of ${symbol} — its Top Setups row, the number every scorecard prints — one stored snapshot per session. Auditable history: every point was saved when it was computed, never recomputed retroactively.`}
      action={<div className="report-symbol-control"><span className="caption">Symbol</span><select className="ef-select ef-select-inline" aria-label="Symbol" value={symbol} onChange={event => onSelect?.(event.target.value)}>{options.map(item => <option key={item} value={item}>{item}</option>)}</select></div>} />
    <section className="card">
      <div className="card-header"><div><span className="caption">EdgeFinder score · Σ of the 18 Top Setups marks · bands ±{BAND}…±{RANGE}</span><h2>Score over time</h2></div><span className="caption" style={{ display: 'flex', gap: 8, alignItems: 'center' }}>{daily.length} session{daily.length === 1 ? '' : 's'} <Chip status={status} /></span></div>
      {isFixture && <div className="note amber" style={{ margin: '0 16px 12px' }}><strong>No stored snapshots</strong><span>Fixture mode serves a composite demo scaffold (seed_demo_history), which is not an EdgeFinder score and is not charted. Real points accumulate in data/store/score_history/*.jsonl as the worker records each session.</span></div>}
      {gaps.length > 0 && <div className="note" style={{ margin: '0 16px 12px' }}><strong>Gaps are sessions without a snapshot</strong><span>{gaps.join(', ')}. The worker stores the score when it runs; missing days are not filled in.</span></div>}
      {daily.length ? <div className="chart-box">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`EdgeFinder score of ${symbol}: ${daily.length} sessions from ${dayLabel(daily[0].date)} to ${dayLabel(daily.at(-1).date)}, latest ${values.at(-1)}`}>
          <rect x={padX} y={y(RANGE)} width={width - padX * 2} height={y(BAND) - y(RANGE)} fill="#3f48cc" opacity="0.35" />
          <rect x={padX} y={y(-BAND)} width={width - padX * 2} height={y(-RANGE) - y(-BAND)} fill="#ee6262" opacity="0.35" />
          <line x1={padX} x2={width - padX} y1={zero} y2={zero} stroke="var(--line)" strokeDasharray="4 4" strokeWidth="1" />
          {segments.filter(points => points.length > 1).map((points, index) => <polyline key={`segment-${index}`} points={points.join(' ')} fill="none" stroke="var(--blue)" strokeWidth="2" vectorEffect="non-scaling-stroke" />)}
          {daily.map((point, index) => <circle key={point.date} cx={x(index)} cy={y(point.score)} r="3" fill="var(--blue)"><title>{`${dayLabel(point.date)}: ${point.score}`}</title></circle>)}
        </svg>
        <div className="chart-labels"><span>{dayLabel(daily[0].date)}</span><span>0</span><span>{dayLabel(daily.at(-1).date)}</span></div>
      </div> : <div className="empty-state">No EdgeFinder score stored for {symbol} yet.</div>}
    </section>
    <div className="grid cols-2" style={{ marginTop: 16 }}>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Latest vs window</span>
        <div className="module-row"><span>Latest score</span><strong style={{ fontFamily: 'var(--mono)' }}>{values.length ? values.at(-1) : ' - '}</strong></div>
        <div className="module-row"><span>Window mean</span><strong style={{ fontFamily: 'var(--mono)' }}>{mean == null ? ' - ' : fmt(mean, 1)}</strong></div>
        <div className="module-row"><span>Window max / min</span><strong style={{ fontFamily: 'var(--mono)' }}>{values.length ? `${Math.max(...values)} / ${Math.min(...values)}` : ' - '}</strong></div>
        <div className="module-row"><span>Source</span><strong style={{ fontFamily: 'var(--mono)', fontSize: 12 }}>{status} {data.retrieved_at ? '- ' + fmtDate(data.retrieved_at, true) : ''}</strong></div>
      </section>
      <section className="card card-pad"><span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>What is stored</span>
        <h2 style={{ margin: '8px 0', fontWeight: 500 }}>Snapshots, not backfills</h2>
        <p style={{ color: 'var(--muted)', fontSize: 13, lineHeight: 1.6 }}>{data.score_basis || 'EdgeFinder score = the Top Setups row of the instrument, stored when the worker records the session.'} A score is never recomputed with today's data for a past date — that would fabricate a backtest.</p>
      </section>
    </div>
  </div>;
}
