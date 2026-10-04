/* Top Setups — Compact (prints/NEW prints/TOPSETUPS-compact.png and -compact2.png).
 *
 * The reference reuses the Top Setups ranking but collapses the eighteen factor
 * columns into four numbers: Score, and the three component sums it is made of.
 * Reverse-engineered from the prints row by row:
 *
 *   Score = Technical Score + Sentiment Score + ECO Score
 *   AUDNZD  3 + 1 +  8 =  12      EURAUD −3 − 3 − 6 = −12
 *   JP-YEN  1 + 2 +  5 =   8      EURJPY −1 − 3 − 8 = −12
 *   … every one of the 39 printed rows adds up exactly.
 *
 * Bias is the same five-level band the reference paints on the score:
 * ≥ 7 Very Bullish · 4…6 Bullish · −3…3 Neutral · −4…−6 Bearish · ≤ −7 Very
 * Bearish — the very bands `/api/top-setups` applies (`_reference_verdict`).
 *
 * Every number comes from the same `/api/top-setups` payload the wide Top Setups
 * table renders, so the compact page can never disagree with the scorecard it
 * ranks. A component the sources cannot score prints "—" instead of a stand-in.
 */
import { useMemo, useState } from 'react';

/* Column tracks. The reference's own header order: Asset, Bias, Score,
   Technical Score, Sentiment Score, ECO Score. */
const TSC_COLUMNS = [
  { key: 'symbol', label: 'Asset', align: 'left' },
  { key: 'bias', label: 'Bias', align: 'left' },
  { key: 'score', label: 'Score', align: 'center', sorted: true },
  { key: 'technical', label: 'Technical Score', align: 'center' },
  { key: 'sentiment', label: 'Sentiment Score', align: 'center' },
  { key: 'eco', label: 'ECO Score', align: 'center' },
];
const TSC_GRID = 'minmax(120px,1.2fr) minmax(110px,1fr) 90px 130px 130px 110px';

/* Same ramp as the wide table, verified against the reference's own cell
   colours: neutral rgb(75,73,82), full bullish rgb(63,72,204), full bearish
   rgb(239,98,97), reached at |score| 10. */
const RAMP_CENTER = [75, 73, 82];
const RAMP_BULL = [63, 72, 204];
const RAMP_BEAR = [239, 98, 97];

function scoreTint(score) {
  if (typeof score !== 'number' || Number.isNaN(score)) return RAMP_CENTER;
  const t = Math.max(-1, Math.min(1, score / 10));
  const target = t >= 0 ? RAMP_BULL : RAMP_BEAR;
  const k = Math.abs(t);
  return RAMP_CENTER.map((channel, index) => Math.round(channel + (target[index] - channel) * k));
}
const rgb = ([r, g, b]) => `rgb(${r},${g},${b})`;
/* White text once the tint is dark/saturated enough, dark grey on the pale
   neutral end — matches the print's own contrast. */
const inkFor = score => (Math.abs(typeof score === 'number' ? score : 0) >= 4 ? '#ffffff' : '#2e2d33');

const numText = value => (typeof value === 'number' && !Number.isNaN(value) ? String(value) : '—');
const BIAS_LEVELS = ['Very Bullish', 'Bullish', 'Neutral', 'Bearish', 'Very Bearish'];

export default function TopSetupsCompact({ pack, error, onRetry, onSelect }) {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [bias, setBias] = useState('all');

  const categories = useMemo(
    () => [...new Set((pack?.rows || []).map(row => row.asset_class))].sort(),
    [pack],
  );
  const biasOptions = useMemo(
    () => BIAS_LEVELS.filter(level => (pack?.rows || []).some(row => row.bias === level)),
    [pack],
  );

  if (!pack) {
    return <div className="ef-report" style={{ background: '#2e2d33' }}>
      <div className={`ef-status${error ? ' ef-status-error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
        <span className="ef-status-title">{error ? 'Top Setups Compact unavailable' : 'Loading Top Setups Compact…'}</span>
        <span className="ef-status-detail">
          {error
            ? `The ranking did not load (${error}). The API answered slowly, was unreachable, or returned an error.`
            : 'Scoring every catalog instrument from the same readings the Asset Scorecard shows…'}
        </span>
        {error && <button type="button" className="ef-status-btn" onClick={onRetry}>Retry</button>}
      </div>
    </div>;
  }

  const rows = (pack.rows || [])
    .filter(row => category === 'all' || row.asset_class === category)
    .filter(row => bias === 'all' || row.bias === bias)
    .filter(row => {
      if (!query) return true;
      const needle = query.toLowerCase();
      return [row.symbol, row.name || '', ...(row.aliases || [])].join(' ').toLowerCase().includes(needle);
    });

  const updated = pack.computed_at || pack.generated_at;

  return <div className="ef-tsc-page">
    <div className="ef-tsc-head-row">
      <div className="ef-tsc-title">
        Top Setups - Compact
        <small>{updated ? `Data last updated ${new Date(updated).toLocaleString('en-US', {
          month: 'numeric', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
          second: '2-digit', timeZone: 'UTC',
        })}${pack.stale ? ' · STALE' : ''}${pack.partial ? ` · PARTIAL (${pack.missing?.length || 0} missing)` : ''}` : 'Data last updated —'}</small>
      </div>
      <div className="ef-tsc-filters">
        <input
          className="ef-tsc-input"
          aria-label="Asset"
          placeholder="Asset"
          value={query}
          onChange={event => setQuery(event.target.value)}
        />
        <select className="ef-tsc-select" aria-label="Category" value={category} onChange={event => setCategory(event.target.value)}>
          <option value="all">{`Category : All (${categories.length}) ▼`}</option>
          {categories.map(item => <option key={item} value={item}>{`Category : ${item} ▼`}</option>)}
        </select>
        <select className="ef-tsc-select" aria-label="Bias" value={bias} onChange={event => setBias(event.target.value)}>
          <option value="all">{`Bias : Very Bullish … Very Bearish (${biasOptions.length}) ▼`}</option>
          {biasOptions.map(item => <option key={item} value={item}>{`Bias : ${item} ▼`}</option>)}
        </select>
      </div>
    </div>

    <div className="ef-tsc-source">Source: EdgeFinder | www.a1trading.com</div>

    <div className="ef-tsc-head" style={{ gridTemplateColumns: TSC_GRID }}>
      {TSC_COLUMNS.map(column => <div
        key={column.key}
        className={`ef-tsc-head-cell ef-tsc-${column.align}`}
        title={column.sorted ? 'Rows are ranked by Score, descending' : undefined}
      >{column.label}{column.sorted ? ' ▾' : ''}</div>)}
    </div>

    <div className="ef-tsc-body">
      <div className="ef-tsc-grid" style={{ gridTemplateColumns: TSC_GRID }}>
        {rows.map(row => {
          const tint = rgb(scoreTint(row.score));
          const ink = inkFor(row.score);
          return <div className="ef-tsc-row" key={row.symbol}>
            <button
              type="button"
              className="ef-tsc-asset"
              style={{ background: tint, color: ink }}
              onClick={() => onSelect?.(row.symbol)}
              title={`${row.name} (${row.asset_class}) · score ${row.score ?? '—'} · ${row.status}`}
            >{row.symbol}</button>
            <div className="ef-tsc-bias" style={{ background: tint, color: ink }} title={`Score ${row.score ?? '—'} on the reference bias bands`}>
              {row.bias || 'No data'}
            </div>
            <div className="ef-tsc-score" style={{ background: tint, color: ink }}>{numText(row.score)}</div>
            <div className="ef-tsc-tech" style={{ background: tint, color: ink }}
              title="Trend (daily) + Trend (4H) + Seasonality, each ±1">
              {numText(row.technical_score)}
            </div>
            <div className="ef-tsc-sent" style={{ background: tint, color: ink }}
              title="COT net positioning + COT latest change + crowd sentiment, each ±1">
              {numText(row.sentiment_score)}
            </div>
            <div className="ef-tsc-eco" style={{ background: tint, color: ink }}
              title="Sum of the fourteen macro factor marks (growth, inflation, jobs)">
              {numText(row.eco_score)}
            </div>
          </div>;
        })}
        {!rows.length && <div className="ef-tsc-empty">No instrument matches this filter.</div>}
      </div>
    </div>
  </div>;
}
