/* Top Setups — Compact (pages/ … Top Setups (Compact) … .html).
 *
 * The reference collapses the eighteen factor columns into six sums:
 *
 *   Score = Technicals + Cot Data + Crowd Sentiment + Growth + Inflation + Jobs
 *
 * with the macro block split exactly as the Macro Only page prints it:
 *   Growth    = GDP + mPMI + sPMI + Retail Sales + Consumer Confidence
 *   Inflation = CPI + PPI + PCE + Interest Rates
 *   Jobs      = NFP + Unemployment Rate + Claims + ADP + JOLTS
 * and Technicals = Trend + Seasonality (the two technical factor marks).
 *
 * Every number comes from the same `/api/top-setups` payload the wide Top Setups
 * table renders, so the compact page cannot disagree with its own Score. The
 * left panel is the reference's "Macro Fundamentals" list (Asset · 1 Day
 * Change): its values are the score change against the previous session and
 * print "—" until a prior snapshot exists.
 *
 * Tint follows the reference's own cells: a positive value is solid blue
 * (#3f48cc), zero grey (#4b4952), negative red (#ef6261) — magnitude does not
 * change the colour. The panel is transparent with blue / grey / red text.
 */
import { useMemo, useState } from 'react';

const TSC_COLUMNS = [
  { key: 'symbol', label: 'Symbol', align: 'left' },
  { key: 'bias', label: 'EdgeFinder Bias', align: 'left' },
  { key: 'score', label: 'Score', align: 'center', sorted: true },
  { key: 'technical', label: 'Technicals', align: 'center' },
  { key: 'cot', label: 'Cot Data', align: 'center' },
  { key: 'crowd', label: 'Crowd Sentiment Signal', align: 'center' },
  { key: 'growth', label: 'Economic Growth Data', align: 'center' },
  { key: 'inflation', label: 'Inflation Data', align: 'center' },
  { key: 'jobs', label: 'Jobs Market Data', align: 'center' },
];
const TSC_GRID = 'minmax(84px,0.9fr) minmax(104px,1.1fr) 56px repeat(6,minmax(72px,1fr))';

/* The Compact page's macro groups, in reference column order. */
const GROWTH_KEYS = ['gdp', 'mpmi', 'spmi', 'retail', 'cnsmr'];
const INFLATION_KEYS = ['cpi', 'ppi', 'pce', 'rates'];
const JOBS_KEYS = ['nfp', 'urate', 'claims', 'adp', 'jolts'];

const RAMP_CENTER = [75, 73, 82];
const RAMP_BULL = [63, 72, 204];
const RAMP_BEAR = [239, 98, 97];

function tintFor(value) {
  if (typeof value !== 'number' || Number.isNaN(value)) return RAMP_CENTER;
  if (value > 0) return RAMP_BULL;
  if (value < 0) return RAMP_BEAR;
  return RAMP_CENTER;
}
const rgb = ([r, g, b]) => `rgb(${r},${g},${b})`;
const cellStyle = value => ({ background: rgb(tintFor(value)), color: '#ffffff' });

/* Mark text follows the reference: +0, +1, −1 — a blank cell is never printed. */
const markText = value => (typeof value === 'number' && !Number.isNaN(value)
  ? `${value > 0 ? '+' : ''}${value}`
  : '—');
const numText = value => (typeof value === 'number' && !Number.isNaN(value) ? String(value) : '—');
const BIAS_LEVELS = ['Very Bullish', 'Bullish', 'Neutral', 'Bearish', 'Very Bearish'];

/* The Compact groups are backend fields; older cached payloads only carry the
   individual cells, so fall back to summing them rather than showing a gap. */
function groupValue(row, field, keys) {
  if (typeof row[field] === 'number') return row[field];
  const marks = keys.map(key => row.cells?.[key]?.value);
  if (marks.some(mark => typeof mark !== 'number')) return null;
  return marks.reduce((total, mark) => total + mark, 0);
}

/* Macro Only's verdict is the same five bands applied to the macro sum. */
function macroBias(row) {
  if (row.macro_bias) return row.macro_bias;
  if (typeof row.eco_score !== 'number') return '—';
  const score = row.eco_score;
  if (score >= 7) return 'Very Bullish';
  if (score >= 4) return 'Bullish';
  if (score <= -7) return 'Very Bearish';
  if (score <= -4) return 'Bearish';
  return 'Neutral';
}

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
      return [row.symbol, row.display_name || '', row.name || '', ...(row.aliases || [])]
        .join(' ').toLowerCase().includes(needle);
    });

  const updated = pack.computed_at || pack.generated_at;

  return <div className="ef-tsc-page">
    <div className="ef-tsc-head-row">
      <div className="ef-tsc-title">
        Top Setups (Compact)
        <small>{updated ? `Data last updated ${new Date(updated).toLocaleString('en-US', {
          month: 'numeric', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
          second: '2-digit', timeZone: 'UTC',
        })}${pack.stale ? ' · STALE' : ''}${pack.partial ? ` · PARTIAL (${pack.missing?.length || 0} missing)` : ''}` : 'Data last updated —'}</small>
      </div>
      <div className="ef-tsc-filters">
        <input
          className="ef-tsc-input"
          aria-label="Symbol search"
          placeholder="Symbol search"
          value={query}
          onChange={event => setQuery(event.target.value)}
        />
        <select className="ef-tsc-select" aria-label="Category" value={category} onChange={event => setCategory(event.target.value)}>
          <option value="all">{`Category : All (${categories.length}) ▼`}</option>
          {categories.map(item => <option key={item} value={item}>{`Category : ${item} ▼`}</option>)}
        </select>
        <select className="ef-tsc-select" aria-label="Bias" value={bias} onChange={event => setBias(event.target.value)}>
          <option value="all">{`Bias : All (${biasOptions.length}) ▼`}</option>
          {biasOptions.map(item => <option key={item} value={item}>{`Bias : ${item} ▼`}</option>)}
        </select>
      </div>
    </div>

    <div className="ef-tsc-source">Source: EdgeFinder | www.a1trading.com</div>

    <div className="ef-tsc-layout">
      <aside className="ef-tsc-panel" aria-label="Macro Fundamentals">
        <div className="ef-tsc-panel-title">Macro Fundamentals</div>
        <div className="ef-tsc-panel-head">
          <span>Asset</span>
          <span>1 Day Change</span>
        </div>
        <div className="ef-tsc-panel-body">
          {rows.map(row => {
            const change = row.day_change;
            const tone = typeof change !== 'number' ? '#8a8890' : change > 0 ? '#669df6' : change < 0 ? '#ee6262' : '#bdbdbd';
            return <div className="ef-tsc-panel-row" key={`panel-${row.symbol}`}>
              <button
                type="button"
                className="ef-tsc-panel-asset"
                style={{ color: tone }}
                onClick={() => onSelect?.(row.symbol)}
                title={row.name}
              >{row.display_name || row.symbol}</button>
              <span
                className="ef-tsc-panel-change"
                style={{ color: tone }}
                title={typeof change === 'number'
                  ? 'Score change against the previous session'
                  : 'No prior session snapshot yet — the change is unknown, not zero'}
              >{typeof change === 'number' ? markText(change) : '—'}</span>
            </div>;
          })}
        </div>
      </aside>

      <section className="ef-tsc-main" aria-label="EdgeFinder AI Summary">
        <div className="ef-tsc-ai-title">EdgeFinder AI Summary</div>
        <div className="ef-tsc-table">
          <div className="ef-tsc-head" style={{ gridTemplateColumns: TSC_GRID }}>
            {TSC_COLUMNS.map(column => <div
              key={column.key}
              className={`ef-tsc-head-cell ef-tsc-${column.align}`}
              title={column.sorted ? 'Rows are ranked by Score, descending' : column.label}
            >{column.label}{column.sorted ? ' ▾' : ''}</div>)}
          </div>

          <div className="ef-tsc-body">
            <div className="ef-tsc-grid" style={{ gridTemplateColumns: TSC_GRID }}>
              {rows.map(row => {
                const technical = row.technical_score;
                const cot = row.cells?.cot?.value;
                const crowd = row.cells?.crowd?.value;
                const growth = groupValue(row, 'growth_score', GROWTH_KEYS);
                const inflation = groupValue(row, 'inflation_score', INFLATION_KEYS);
                const jobs = groupValue(row, 'jobs_score', JOBS_KEYS);
                return <div className="ef-tsc-row" key={row.symbol}>
                  <button
                    type="button"
                    className="ef-tsc-asset"
                    style={cellStyle(row.score)}
                    onClick={() => onSelect?.(row.symbol)}
                    title={`${row.name} (${row.asset_class}) · score ${row.score ?? '—'}${row.status ? ` · ${row.status}` : ''}`}
                  >{row.display_name || row.symbol}</button>
                  <div className="ef-tsc-bias" style={cellStyle(row.score)} title={`Score ${row.score ?? '—'} on the reference bias bands`}>
                    {row.bias || 'No data'}
                  </div>
                  <div className="ef-tsc-score" style={cellStyle(row.score)}>{numText(row.score)}</div>
                  <div className="ef-tsc-tech" style={cellStyle(technical)}
                    title="Trend + Seasonality (the two technical factor marks)">
                    {markText(technical)}
                  </div>
                  <div className="ef-tsc-cot" style={cellStyle(cot)}
                    title="CFTC net positioning mark (base − quote differential for FX pairs)">
                    {markText(cot)}
                  </div>
                  <div className="ef-tsc-crowd" style={cellStyle(crowd)}
                    title="Crowd sentiment raw-side mark">
                    {markText(crowd)}
                  </div>
                  <div className="ef-tsc-growth" style={cellStyle(growth)}
                    title="GDP + mPMI + sPMI + Retail Sales + Consumer Confidence">
                    {markText(growth)}
                  </div>
                  <div className="ef-tsc-inflation" style={cellStyle(inflation)}
                    title="CPI + PPI + PCE + Interest Rates">
                    {markText(inflation)}
                  </div>
                  <div className="ef-tsc-jobs" style={cellStyle(jobs)}
                    title="NFP + Unemployment Rate + Claims + ADP + JOLTS">
                    {markText(jobs)}
                  </div>
                </div>;
              })}
              {!rows.length && <div className="ef-tsc-empty">No instrument matches this filter.</div>}
            </div>
          </div>
        </div>
      </section>
    </div>
  </div>;
}
