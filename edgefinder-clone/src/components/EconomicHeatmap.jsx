/* Economic Heatmaps — rebuilt from
 *   `pages/Economic Heatmaps/ … {US,EU,UK,JP,CA,AU,NZ,CH,CN} Economic Heatmap`
 *
 * The reference is a release-impact dashboard, not a series matrix:
 *
 *   header   "US Economic Data" / "US Economic Heatmap", data clock
 *   gauges   eco surprise (currency) and stock surprise (market)
 *   table    Rank · Indicator · Weight · Date · Surprise · Actual · Forecast ·
 *            Previous · {CCY} Impact · Stocks Impact
 *   scores   asset/FX table, US only
 *
 * The capture is the page, so the printed cells are shown verbatim and locked
 * by `tests/test_economic_heatmaps_parity.py`.  The `Store` column is the newest
 * reading of the same release in the investing.com store, with its own date; a
 * revised or missing vintage is named rather than silently substituted.
 */
import { Chip } from './ui.jsx';
import { Gauge } from '../MacroScanners.jsx';
import { fmt } from './utils.js';

const REGIONS = [
  ['US', 'United States'], ['AU', 'Australia'], ['CN', 'China'], ['EU', 'Euro area'],
  ['JP', 'Japan'], ['UK', 'United Kingdom'], ['CA', 'Canada'], ['NZ', 'New Zealand'],
  ['CH', 'Switzerland'],
];

const STATUS_LABEL = {
  match: 'store matches',
  revised: 'revised in store',
  vintage: 'store behind',
  newer: 'newer print',
  missing: 'not in store',
  unmapped: 'no store series',
  empty: 'empty in capture',
};

function storeValue(value, unit) {
  if (value == null) return '—';
  const number = Number(value);
  if (Number.isNaN(number)) return '—';
  const text = Number.isInteger(number) ? String(number) : String(Math.round(number * 100) / 100);
  return `${text}${unit === '%' ? '%' : ''}`;
}

function Impact({ value }) {
  const tone = String(value || 'neutral').toLowerCase();
  return <span className={`heat-impact ${tone}`}>{value || '—'}</span>;
}

function Stat({ label, value, note }) {
  return <div className="heat-stat">
    <span className="heat-stat-label">{label}</span>
    <strong>{value}</strong>
    {note ? <span className="heat-stat-note">{note}</span> : null}
  </div>;
}

export function EconomicHeatmap({ reference, heatmap, region, setRegion }) {
  if (reference === undefined) {
    return <div className="macro-page"><div className="macro-loading">Loading Economic Heatmap…</div></div>;
  }
  if (!reference) {
    return <div className="macro-page">
      <div className="macro-loading">No release table returned for {region}.</div>
    </div>;
  }

  const rows = reference.rows || [];
  const coverage = reference.coverage || {};
  const reconciliation = reference.reconciliation || {};
  const gauges = reference.gauges || [];
  const impacts = reference.impacts || [];
  const scores = reference.scores || [];
  const fields = reconciliation.fields || [];
  const regionLabel = REGIONS.find(([code]) => code === reference.region)?.[1] || reference.region;
  const divergentRows = rows.filter(row => row.divergences?.length);

  /* The clone-only FRED matrix stays available without pretending to be the
     reference page: it is a different model and lives behind a disclosure. */
  const cellFill = normalized => {
    const n = Math.round(Math.max(0, Math.min(1, normalized)) * 100);
    return {
      '--heat-bg': `color-mix(in srgb, var(--heat-high) ${n}%, var(--heat-low))`,
      '--heat-ink': n > 55 ? 'var(--heat-ink-strong)' : 'var(--heat-ink-soft)',
    };
  };

  return <div className="macro-page heat-page">
    <header className="macro-top">
      <div>
        <p className="heat-eyebrow">{reference.region} Economic Data</p>
        <h1 className="macro-title">{regionLabel} Economic Heatmap</h1>
        <p className="macro-subtitle">{reference.description}</p>
      </div>
      <div className="macro-filters">
        <Chip>{rows.length} releases</Chip>
        <Chip>{coverage.rows_with_store || 0}/{coverage.rows || rows.length} re-read</Chip>
        <Chip>snapshot {reference.snapshot}</Chip>
      </div>
    </header>

    <div className="heat-region-tabs" role="group" aria-label="Heatmap region">
      {REGIONS.map(([code, label]) => <button key={code} type="button"
        className={region === code ? 'macro-chip active' : 'macro-chip'}
        aria-pressed={region === code} onClick={() => setRegion(code)}>{label}</button>)}
    </div>

    <p className="macro-note">{reference.method_note}</p>

    <div className="heat-stats">
      <Stat label="Snapshot rows" value={coverage.rows || rows.length}
        note={`${coverage.rows_matching || 0} match · ${coverage.rows_revised || 0} revised`} />
      <Stat label="Store vintage" value={coverage.rows_vintage || 0}
        note="prints the store has not captured" />
      <Stat label="Impacts verified" value={`${coverage.impact_pairs_verified || 0}/${coverage.impact_pairs || 0}`}
        note="recomputed from the printed surprise" />
      <Stat label="Gauges reproduced" value={`${coverage.gauges_reproduced || 0}/${coverage.gauges || 0}`}
        note="equal to the table's beats/rows" />
      {scores.length ? <Stat label="Score table" value={scores.length} note="reference capture" /> : null}
    </div>

    <div className="macro-gauge-grid heat-gauges">
      {gauges.map(gauge => <Gauge key={gauge.label} label={gauge.label}
        value={gauge.value} printed={gauge.printed} source={gauge.source}
        footnote={`${gauge.table_beats}/${gauge.table_rows} table beats${gauge.matches_table ? ' · matches' : ' · weighted index'}`} />)}
    </div>
    <p className="macro-card-note">{reconciliation.gauge_note}</p>

    <section className="macro-card heat-section">
      <h2>Economic releases — ranked by the reference's weight</h2>
      <div className="macro-table-wrap">
        <table className="macro-table heat-table-clean">
          <thead><tr>
            <th className="num">Rank</th>
            <th>Indicator</th>
            <th className="num">Weight</th>
            <th>Date</th>
            <th className="num">Surprise</th>
            <th className="num">Actual</th>
            <th className="num">Forecast</th>
            <th className="num">Previous</th>
            <th>{reference.impact_column} Impact</th>
            <th>Stocks Impact</th>
            <th className="num">Store</th>
            <th>Status</th>
          </tr></thead>
          <tbody>
            {rows.map(row => <tr key={`${row.rank}-${row.indicator}`} className={`heat-row ${row.status}`}>
              <td className="num">{row.rank}</td>
              <td>{row.indicator}</td>
              <td className="num">{row.weight ?? '—'}</td>
              <td>{row.date ?? '—'}</td>
              <td className="num">{row.surprise ?? '—'}</td>
              <td className="num">{row.actual ?? '—'}</td>
              <td className="num">{row.forecast ?? '—'}</td>
              <td className="num">{row.previous ?? '—'}</td>
              <td><Impact value={row.usd_impact} /></td>
              <td><Impact value={row.stocks_impact} /></td>
              <td className="num" title={row.live ? `${row.key} · ${row.live.date}` : 'no store series'}>
                {row.live ? storeValue(row.live.actual, row.live.unit) : '—'}
              </td>
              <td><span className={`heat-status ${row.status}`}>{STATUS_LABEL[row.status] || row.status}</span></td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className="macro-card-note">
        Surprise is actual minus forecast. The Impact columns follow from its sign:
        activity surprises move the currency and stocks together, an inflation
        surprise is bullish for the currency and bearish for stocks, and a higher
        unemployment or claims print is bearish for both. {coverage.impact_pairs_verified}
        {' '}of {coverage.impact_pairs} captured pairs reproduce; the rest sit on a rank
        the page does not print and are served from the capture.
      </p>
    </section>

    <div className="macro-grid-2">
      <section className="macro-card">
        <h2>Snapshot × release store</h2>
        <p className="macro-card-note">
          {divergentRows.length
            ? `${divergentRows.length} of ${rows.length} rows diverge from the store. The page keeps the captured value; the store reading is shown beside it, never substituted.`
            : `All ${rows.length} printed rows reproduce the store at the printed precision.`}
        </p>
        {fields.length ? <div className="macro-table-wrap compact">
          <table className="macro-table">
            <thead><tr><th className="num">Rank</th><th>Indicator</th><th>Field</th><th>Snapshot</th><th>Store</th><th className="num">Δ</th></tr></thead>
            <tbody>{fields.map((field, index) => <tr key={`${field.rank}-${field.field}-${index}`}>
              <td className="num">{field.rank}</td>
              <td>{field.indicator}</td>
              <td>{field.field}</td>
              <td>{field.reference ?? '—'}</td>
              <td>{field.store ?? '—'}</td>
              <td className="num">{field.difference == null ? '—' : fmt(field.difference, 2)}</td>
            </tr>)}</tbody>
          </table>
        </div> : null}
        {(reconciliation.notes || []).map(note => <p key={note} className="macro-card-note">{note}</p>)}
      </section>

      <section className="macro-card">
        <h2>Impacts by rank</h2>
        <div className="macro-table-wrap compact">
          <table className="macro-table">
            <thead><tr><th className="num">Rank</th><th>Indicator</th><th>{reference.impact_column}</th><th>Stocks</th><th>Source</th></tr></thead>
            <tbody>{impacts.map(item => <tr key={item.rank}>
              <td className="num">{item.rank}</td>
              <td>{item.indicator ?? '—'}</td>
              <td><Impact value={item.usd} /></td>
              <td><Impact value={item.stocks} /></td>
              <td>{item.verified ? 'computed' : 'capture'}</td>
            </tr>)}</tbody>
          </table>
        </div>
        <p className="macro-card-note">{reconciliation.impact_rule}</p>
      </section>
    </div>

    {scores.length ? <section className="macro-card">
      <h2>Assets and pairs — reference capture</h2>
      <div className="macro-table-wrap compact">
        <table className="macro-table">
          <thead><tr><th>Symbol</th><th className="num">Score</th><th>Source</th></tr></thead>
          <tbody>{scores.map(score => <tr key={score.symbol}>
            <td>{score.symbol}</td>
            <td className="num">{fmt(score.value, 2)}</td>
            <td>snapshot</td>
          </tr>)}</tbody>
        </table>
      </div>
      <p className="macro-card-note">{reconciliation.score_note}</p>
    </section> : null}

    {heatmap?.rows?.length ? <details className="macro-card heat-matrix">
      <summary>Clone-only FRED series matrix — a different model, kept for reference</summary>
      <p className="macro-card-note">
        The clone's original reading: recent observations per approved FRED series,
        color = within-row window normalization. It is not the page above and does
        not carry forecast, previous or impacts.
      </p>
      <div className="macro-table-wrap compact">
        <table className="macro-table heat-matrix-table">
          <thead><tr><th>Series</th>{heatmap.periods.map(period => <th key={period} className="num">{period.slice(5)}</th>)}</tr></thead>
          <tbody>{heatmap.rows.map(row => <tr key={row.series_id}>
            <td>{row.label} <span className="heat-series-id">{row.series_id}</span></td>
            {row.cells.map(cell => <td key={cell.period} className="num" style={cellFill(cell.normalized)}
              title={`${row.label} · ${cell.period} · ${fmt(cell.value)}${row.unit === '%' ? '%' : ''}`}>
              {fmt(cell.value, cell.value > 100 ? 0 : 2)}
            </td>)}
          </tr>)}</tbody>
        </table>
      </div>
    </details> : null}

    <p className="macro-source">
      Source: {reference.source} · captured {reference.captured_at || reference.snapshot} ·
      store read as of {reference.as_of}
    </p>
  </div>;
}
