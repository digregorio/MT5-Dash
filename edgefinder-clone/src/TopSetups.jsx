/* Top Setups — replica of `pages/ … Top Setups ….html` (3rd item in the
 * reference menu, straight after Forex Scorecard).
 *
 * The reference canvas is one cross-asset ranking table. Its geometry was read
 * from the snapshot: the report sits at x 64…1583 / y 88…833, the column grid is
 * 21 fixed-width tracks that add to 1519px, the group band sits at y 156, and
 * the rows live in a 647px pane that scrolls (`pancake … height:647px;
 * overflow:auto`). The canvas is reproduced at that size and scaled to the
 * viewport, so the column proportions, the group spans and the row pane behave
 * exactly like the reference.
 *
 * Visual language is copied from what the reference paints: a positive factor
 * mark is a solid blue cell (#3f48cc), zero is grey (#4b4952), a negative mark
 * is red (#ef6261), and the Symbol / Bias / Score block is tinted along the same
 * blue→grey→red ramp by the size of the score. The reference's own chrome
 * (EdgeFinder logo, "Top Setups" duplicated as a page title, the a1trading.com
 * link and the legal footer) is not part of the report and is dropped — the
 * same treatment as the Asset and Forex scorecards.
 *
 * Every cell is real API data: the `/api/top-setups` endpoint reads the same
 * scorecard payload the Asset Scorecard renders, so a symbol's row cannot
 * disagree with its own scorecard. Where a source genuinely does not exist the
 * cell prints "No data" with the reason in its tooltip — never a stand-in value.
 */
import { useEffect, useMemo, useRef, useState } from 'react';

/* Cropped report area of the reference canvas. */
const TSET_OFF_X = 64;
const TSET_OFF_Y = 88;
const TSET_W = 1519;
/* Report area 745px + a caption band for the mark legend and the macro scope
   note (this caption is ours, not the reference's). */
const TSET_H = 785;
const TSET_NOTE_TOP = (186 - TSET_OFF_Y) + 647 + 6;

/* Column tracks, in reference pixels — taken one-for-one from the snapshot's
   own `headerCell` widths so the column proportions are exact. */
const TSET_COLUMNS = [
  { key: 'symbol', label: 'Symbol', width: 101.75, group: 'Output', align: 'left' },
  { key: 'bias', label: 'Bias', width: 94.49, group: 'Output', align: 'center' },
  { key: 'score', label: 'Score', width: 74.66, group: 'Output', align: 'center' },
  { key: 'trend', label: 'Trend', width: 52.97, group: 'Technical', align: 'center' },
  { key: 'seasonality', label: 'Seasonality', width: 80.14, group: 'Technical', align: 'center' },
  { key: 'cot', label: 'COT', width: 65.95, group: 'Sentiment', align: 'center' },
  { key: 'crowd', label: 'Crowd Sentiment', width: 92.44, group: 'Sentiment', align: 'center' },
  { key: 'gdp', label: 'GDP', width: 61.94, group: 'Economic Growth & Consumer Strength', align: 'center' },
  { key: 'mpmi', label: 'mPMI', width: 67.54, group: 'Economic Growth & Consumer Strength', align: 'center' },
  { key: 'spmi', label: 'sPMI', width: 66.67, group: 'Economic Growth & Consumer Strength', align: 'center' },
  { key: 'retail', label: 'Retail Sales', width: 63.32, group: 'Economic Growth & Consumer Strength', align: 'center' },
  { key: 'cnsmr', label: 'Cnsmr Conf', width: 66.09, group: 'Economic Growth & Consumer Strength', align: 'center' },
  { key: 'cpi', label: 'CPI YoY', width: 64.64, group: 'Inflation', align: 'center' },
  { key: 'ppi', label: 'PPI YoY', width: 64.58, group: 'Inflation', align: 'center' },
  { key: 'pce', label: 'PCE YoY', width: 63.13, group: 'Inflation', align: 'center' },
  { key: 'rates', label: 'Interest Rates', width: 78.44, group: 'Inflation', align: 'center' },
  { key: 'nfp', label: 'NFP', width: 57.57, group: 'Jobs Market', align: 'center' },
  { key: 'urate', label: 'Unemploy. Rate', width: 90.40, group: 'Jobs Market', align: 'center' },
  { key: 'claims', label: 'Unemploy. Claims', width: 88.92, group: 'Jobs Market', align: 'center' },
  { key: 'adp', label: 'ADP', width: 55.60, group: 'Jobs Market', align: 'center' },
  { key: 'jolts', label: 'JOLTS', width: 67.76, group: 'Jobs Market', align: 'center' },
];

/* Reference band geometry (canvas coordinates, minus the crop origin). */
const TSET_BAND_TOP = 156 - TSET_OFF_Y;
const TSET_TABLE_TOP = 186 - TSET_OFF_Y;
const TSET_TABLE_H = 647;
const TSET_ROW_H = 25;

const GRID_TEMPLATE = TSET_COLUMNS.map(column => `${column.width}px`).join(' ');

/* The reference's blue→grey→red ramp, verified against its own cell colours:
   neutral is rgb(75,73,82), the full bullish end rgb(63,72,204) and the full
   bearish end rgb(239,98,97) — both reached at |score| 10. */
const RAMP_CENTER = [75, 73, 82];
const RAMP_BULL = [63, 72, 204];
const RAMP_BEAR = [239, 98, 97];

function biasTint(score) {
  if (typeof score !== 'number' || Number.isNaN(score)) return 'rgb(75,73,82)';
  const t = Math.max(-1, Math.min(1, score / 10));
  const target = t >= 0 ? RAMP_BULL : RAMP_BEAR;
  const k = Math.abs(t);
  const [r, g, b] = RAMP_CENTER.map((channel, index) => Math.round(channel + (target[index] - channel) * k));
  return `rgb(${r},${g},${b})`;
}

const toneClass = tone => `ef-tset-cell ef-tset-${tone}`;

const scoreText = score => (typeof score === 'number' && !Number.isNaN(score) ? String(Math.round(score)) : '—');

export default function TopSetups({ pack, error, onRetry, onSelect }) {
  const wrap = useRef(null);
  const [scale, setScale] = useState(1);
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [bias, setBias] = useState('all');
  /* The reference's three score filters: one per score block the table sums
     (Macro = ECO, Sentiment + COT = Sentiment, Technical = Technical). Each
     lists the group sums actually present, Looker-style. */
  const [macroScore, setMacroScore] = useState('all');
  const [sentScore, setSentScore] = useState('all');
  const [techScore, setTechScore] = useState('all');

  /* The canvas only exists once the pack arrives, so the fit has to re-run then
     or the report would stay at 1:1 and clip its right/bottom edge. */
  useEffect(() => {
    const node = wrap.current;
    if (!node) return undefined;
    const fit = () => {
      const rect = node.getBoundingClientRect();
      if (!rect.width) return;
      const height = rect.height || Math.max(320, window.innerHeight - 54);
      setScale(Math.min(rect.width / TSET_W, height / TSET_H));
    };
    fit();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', fit);
      return () => window.removeEventListener('resize', fit);
    }
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    return () => observer.disconnect();
  }, [pack]);

  const categories = useMemo(
    () => [...new Set((pack?.rows || []).map(row => row.category || row.asset_class))].sort(),
    [pack],
  );
  const scoreOptions = useMemo(() => {
    const values = key => [...new Set((pack?.rows || []).map(row => row[key]).filter(value => typeof value === 'number'))]
      .sort((a, b) => b - a);
    return {
      macro: values('eco_score'),
      sentiment: values('sentiment_score'),
      technical: values('technical_score'),
    };
  }, [pack]);
  const markText = value => (typeof value === 'number' ? (value >= 0 ? `+${value}` : String(value)) : 'No data');
  const biasOptions = useMemo(
    () => ['Very Bullish', 'Bullish', 'Neutral', 'Bearish', 'Very Bearish']
      .filter(level => (pack?.rows || []).some(row => row.bias === level)),
    [pack],
  );

  if (!pack) {
    return <div className="ef-report" ref={wrap}>
      <div className={`ef-status${error ? ' ef-status-error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
        <span className="ef-status-title">{error ? 'Top Setups unavailable' : 'Loading Top Setups…'}</span>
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
    .filter(row => category === 'all' || (row.category || row.asset_class) === category)
    .filter(row => bias === 'all' || row.bias === bias)
    .filter(row => macroScore === 'all' || row.eco_score === Number(macroScore))
    .filter(row => sentScore === 'all' || row.sentiment_score === Number(sentScore))
    .filter(row => techScore === 'all' || row.technical_score === Number(techScore))
    .filter(row => {
      if (!query) return true;
      const needle = query.toLowerCase();
      // Match every accepted name ("Dow Jones" → US30), not just the ticker.
      return [row.symbol, row.display_name || '', row.name || '', ...(row.aliases || [])].join(' ').toLowerCase().includes(needle);
    });

  const groups = pack.groups || [];
  const updated = pack.computed_at || pack.generated_at;
  const macroNote = pack.macro_scope_note || '';

  return <div className="ef-report" ref={wrap}>
    <div className="ef-canvas" style={{ width: TSET_W * scale, height: TSET_H * scale }}>
      <div className="ef-stage ef-tset-stage" style={{ width: TSET_W, height: TSET_H, transform: `scale(${scale})` }}>

        {/* ---- title (reference position) ---- */}
        <div className="ef-tset-title" style={{ left: 132 - TSET_OFF_X, top: 98 - TSET_OFF_Y }}>
          Top Setups
          <small>{updated ? `Data last updated ${new Date(updated).toLocaleString('en-US', {
            month: 'numeric', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit',
            second: '2-digit', timeZone: 'UTC',
          })}${pack.stale ? ' · STALE' : ''}${pack.partial ? ` · PARTIAL (${pack.missing?.length || 0} missing)` : ''}` : 'Data last updated —'}</small>
        </div>

        {/* ---- filters (reference row: Search, Category, Bias) ---- */}
        <div className="ef-tset-filters" style={{ left: 798 - TSET_OFF_X, top: 88 - TSET_OFF_Y, width: 1583 - 798 }}>
          <input
            className="ef-tset-input"
            aria-label="Search"
            placeholder="Search"
            value={query}
            onChange={event => setQuery(event.target.value)}
          />
          <select className="ef-tset-select" aria-label="Category" value={category} onChange={event => setCategory(event.target.value)}>
            <option value="all">{`Category : All (${categories.length}) ▼`}</option>
            {categories.map(item => <option key={item} value={item}>{`Category : ${item} ▼`}</option>)}
          </select>
          <select className="ef-tset-select" aria-label="Bias" value={bias} onChange={event => setBias(event.target.value)}>
            <option value="all">{`Bias : Very Bullish … Very Bearish (${biasOptions.length}) ▼`}</option>
            {biasOptions.map(item => <option key={item} value={item}>{`Bias : ${item} ▼`}</option>)}
          </select>
          <select className="ef-tset-select" aria-label="Macro Score Filter" value={macroScore} onChange={event => setMacroScore(event.target.value)}>
            <option value="all">{`Macro Score : All (${scoreOptions.macro.length}) ▼`}</option>
            {scoreOptions.macro.map(value => <option key={value} value={value}>{`Macro Score : ${markText(value)} ▼`}</option>)}
          </select>
          <select className="ef-tset-select" aria-label="Sentiment + COT Score Filter" value={sentScore} onChange={event => setSentScore(event.target.value)}>
            <option value="all">{`Sentiment + COT Score : All (${scoreOptions.sentiment.length}) ▼`}</option>
            {scoreOptions.sentiment.map(value => <option key={value} value={value}>{`Sentiment + COT Score : ${markText(value)} ▼`}</option>)}
          </select>
          <select className="ef-tset-select" aria-label="Technical Score Filter" value={techScore} onChange={event => setTechScore(event.target.value)}>
            <option value="all">{`Technical Score : All (${scoreOptions.technical.length}) ▼`}</option>
            {scoreOptions.technical.map(value => <option key={value} value={value}>{`Technical Score : ${markText(value)} ▼`}</option>)}
          </select>
        </div>

        {/* ---- group band: exactly the reference's six spans ---- */}
        <div className="ef-tset-band" style={{ top: TSET_BAND_TOP, gridTemplateColumns: GRID_TEMPLATE }}>
          {groups.map((group, index) => {
            const first = TSET_COLUMNS.findIndex(column => column.group === group.label);
            const isMacro = group.label !== 'Output' && group.label !== 'Technical' && group.label !== 'Sentiment';
            return <div
              key={group.label}
              className={`ef-tset-band-cell${group.label === 'Output' ? ' ef-tset-band-output' : ''}`}
              style={{ gridColumn: `${first + 1} / span ${group.span}`, cursor: isMacro ? 'help' : 'default' }}
              title={isMacro ? macroNote : undefined}
            >{group.label}</div>;
          })}
        </div>

        {/* ---- column captions ---- */}
        <div className="ef-tset-head" style={{ top: TSET_TABLE_TOP, gridTemplateColumns: GRID_TEMPLATE }}>
          {TSET_COLUMNS.map(column => <div
            key={column.key}
            className={`ef-tset-head-cell ef-tset-${column.align}`}
            title={pack.sources?.[column.label] || (column.group === 'Output' ? 'Reference Output block.' : undefined)}
          >{column.label}</div>)}
        </div>

        {/* ---- rows: the reference's scrolling 647px pane ---- */}
        <div className="ef-tset-body" style={{ top: TSET_TABLE_TOP + 30, height: TSET_TABLE_H - 30 }}>
          <div className="ef-tset-grid" style={{ gridTemplateColumns: GRID_TEMPLATE }}>
            {rows.map(row => {
              const tint = biasTint(row.score);
              return <div className="ef-tset-row" key={row.symbol}>
                <button
                  type="button"
                  className="ef-tset-symbol"
                  style={{ background: tint }}
                  onClick={() => onSelect?.(row.symbol)}
                  title={`${row.name} (${row.asset_class}) · score ${row.score ?? '—'} · ${row.status}`}
                >{row.display_name || row.symbol}</button>
                <div className="ef-tset-bias" style={{ background: tint }} title={`edgefinder-v0 score ${row.score ?? '—'} — sum of the 18 printed marks`}>
                  {row.bias || 'No data'}
                </div>
                <div className="ef-tset-score" style={{ background: tint }}>{scoreText(row.score)}</div>
                {TSET_COLUMNS.slice(3).map(column => {
                  const cell = row.cells?.[column.key] || { value: null, tone: 'missing', note: '' };
                  return <div
                    key={column.key}
                    className={toneClass(cell.tone)}
                    title={cell.note}
                  >{cell.value == null ? 'No data' : markText(cell.value)}</div>;
                })}
              </div>;
            })}
            {!rows.length && <div className="ef-tset-empty">No instrument matches this filter.</div>}
          </div>
        </div>

        {/* ---- legend + honest caption for the shared macro block ---- */}
        <div className="ef-tset-note" style={{ top: TSET_NOTE_TOP, width: TSET_W, height: TSET_H - TSET_NOTE_TOP }}>
          <span className="ef-tset-legend">
            Mark −2…+2:
            <i style={{ background: '#3f48cc' }} />positive
            <i style={{ background: '#4b4952' }} />zero
            <i style={{ background: '#ef6261' }} />negative
            · Bias block tinted on the same ramp by the score
          </span>
          <span className="ef-tset-scope" title={macroNote}>{macroNote}</span>
        </div>
      </div>
    </div>

    {/* ---- the reference's companion table: "Asset | 1 Day Change" ----
        Score change against the previous session, one line per row. An
        unknown change (no prior session snapshot) prints No data, never 0. */}
    <div style={{ margin: '12px 4px 0', maxWidth: TSET_W }}>
      <div style={{ fontWeight: 600, margin: '0 0 6px' }}>Asset · 1 Day Change</div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(190px, 1fr))', gap: '2px 16px', fontSize: 12 }}>
        {rows.map(row => (
          <div key={row.symbol} style={{ display: 'flex', justifyContent: 'space-between', gap: 8, borderBottom: '1px solid rgba(128,128,128,.25)', padding: '1px 0' }}>
            <span>{row.display_name || row.symbol}</span>
            <span title={row.day_change == null ? 'No previous session snapshot stored yet' : 'Score change vs previous session'}>
              {row.day_change == null ? 'No data' : markText(row.day_change)}
            </span>
          </div>
        ))}
        {!rows.length && <span>No instrument matches this filter.</span>}
      </div>
    </div>
  </div>;
}
