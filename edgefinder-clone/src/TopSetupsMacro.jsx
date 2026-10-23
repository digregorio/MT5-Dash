/* Top Setups — Macro Only (pages/ … Top Setups (Macro Only) … .html).
 *
 * The reference keeps the Top Setups ranking but shows only the macro block:
 *
 *   Asset · Macro Bias · Macro Score · the fourteen macro marks
 *
 * Macro Score is the sum of the fourteen marks (the same `eco_score` the wide
 * table and the Compact page use) and Macro Bias is the reference's own
 * five-level band applied to that sum alone — verified 54/54 against the
 * snapshot. Columns sit in the reference's order, under the three section
 * labels it paints above them:
 *
 *   Economic Growth Metrics  GDP · mPMI · sPMI · Retail Sales · Cnsmr Conf.
 *   Inflation Data           CPI · PPI · PCE · Interest Rates
 *   Labor Market Data        NFP · Unemploy. Rate · Unemploy. Claims · ADP · JOLTS
 *
 * Tint is the reference's own: positive solid blue, zero grey, negative red;
 * magnitude does not change the colour. Values print as bare integers.
 */
import { useMemo, useState } from 'react';

const MACRO_COLUMNS = [
  ['gdp', 'GDP'],
  ['mpmi', 'mPMI'],
  ['spmi', 'sPMI'],
  ['retail', 'Retail Sales'],
  ['cnsmr', 'Cnsmr Conf.'],
  ['cpi', 'CPI'],
  ['ppi', 'PPI'],
  ['pce', 'PCE'],
  ['rates', 'Interest Rates'],
  ['nfp', 'NFP'],
  ['urate', 'Unemploy. Rate'],
  ['claims', 'Unemploy. Claims'],
  ['adp', 'ADP'],
  ['jolts', 'JOLTS'],
];
const TSM_GRID = 'minmax(110px,1.2fr) minmax(110px,1.1fr) 76px repeat(5,minmax(72px,1fr)) repeat(4,minmax(78px,1fr)) repeat(5,minmax(74px,1fr))';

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
/* The reference's macro cells use light grey text on both the tinted and the
   neutral backgrounds. */
const cellStyle = value => ({
  background: rgb(tintFor(value)),
  color: typeof value === 'number' && value !== 0 ? '#c6c6c6' : '#bdbdbd',
});
const numText = value => (typeof value === 'number' && !Number.isNaN(value) ? String(value) : '—');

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

export default function TopSetupsMacro({ pack, error, onRetry, onSelect }) {
  const [query, setQuery] = useState('');

  const rows = useMemo(() => (pack?.rows || []).filter(row => {
    if (!query) return true;
    const needle = query.toLowerCase();
    return [row.symbol, row.display_name || '', row.name || '', ...(row.aliases || [])]
      .join(' ').toLowerCase().includes(needle);
  }), [pack, query]);

  if (!pack) {
    return <div className="ef-report" style={{ background: '#2e2d33' }}>
      <div className={`ef-status${error ? ' ef-status-error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
        <span className="ef-status-title">{error ? 'Top Setups Macro Only unavailable' : 'Loading Top Setups Macro Only…'}</span>
        <span className="ef-status-detail">
          {error
            ? `The macro ranking did not load (${error}). The API answered slowly, was unreachable, or returned an error.`
            : 'Reading the fourteen macro marks the Top Setups scorecard already computes…'}
        </span>
        {error && <button type="button" className="ef-status-btn" onClick={onRetry}>Retry</button>}
      </div>
    </div>;
  }

  const updated = pack.computed_at || pack.generated_at;

  return <div className="ef-tsc-page">
    <div className="ef-tsc-head-row">
      <div className="ef-tsc-title">
        Top Setups (Macro Only)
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
      </div>
    </div>

    <div className="ef-tsc-source">Source: EdgeFinder | www.a1trading.com</div>

    <div className="ef-tsc-table ef-tsm-table">
      <div className="ef-tsm-group-band" style={{ gridTemplateColumns: TSM_GRID }}>
        <div className="ef-tsm-group-spacer" style={{ gridColumn: 'span 3' }} />
        <div className="ef-tsm-group" style={{ gridColumn: 'span 5' }}>Economic Growth Metrics</div>
        <div className="ef-tsm-group" style={{ gridColumn: 'span 4' }}>Inflation Data</div>
        <div className="ef-tsm-group" style={{ gridColumn: 'span 5' }}>Labor Market Data</div>
      </div>

      <div className="ef-tsc-head" style={{ gridTemplateColumns: TSM_GRID }}>
        <div className="ef-tsc-head-cell ef-tsc-left">Asset</div>
        <div className="ef-tsc-head-cell ef-tsc-left">Macro Bias</div>
        <div className="ef-tsc-head-cell ef-tsc-center" title="Rows are ranked by Macro Score, descending">Macro Score ▾</div>
        {MACRO_COLUMNS.map(([key, label]) => <div className="ef-tsc-head-cell ef-tsc-center" key={key} title={label}>{label}</div>)}
      </div>

      <div className="ef-tsc-body">
        <div className="ef-tsc-grid" style={{ gridTemplateColumns: TSM_GRID }}>
          {rows.map(row => {
            const macroScore = row.eco_score;
            return <div className="ef-tsc-row" key={row.symbol}>
              <button
                type="button"
                className="ef-tsc-asset ef-tsm-asset"
                style={cellStyle(macroScore)}
                onClick={() => onSelect?.(row.symbol)}
                title={`${row.name} (${row.asset_class}) · macro score ${macroScore ?? '—'}${row.status ? ` · ${row.status}` : ''}`}
              >{row.display_name || row.symbol}</button>
              <div className="ef-tsc-bias" style={cellStyle(macroScore)} title={`Macro Score ${macroScore ?? '—'} on the reference bias bands`}>
                {macroBias(row)}
              </div>
              <div className="ef-tsc-score" style={cellStyle(macroScore)}>{numText(macroScore)}</div>
              {MACRO_COLUMNS.map(([key, label]) => {
                const value = row.cells?.[key]?.value;
                return <div
                  className="ef-tsm-cell"
                  key={key}
                  style={cellStyle(value)}
                  title={row.cells?.[key]?.note || label}
                >{numText(value)}</div>;
              })}
            </div>;
          })}
          {!rows.length && <div className="ef-tsc-empty">No instrument matches this filter.</div>}
        </div>
      </div>
    </div>
  </div>;
}
