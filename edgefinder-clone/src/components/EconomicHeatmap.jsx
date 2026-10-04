import { useState } from 'react';
import { PageHeader, Loading, Chip } from './ui.jsx';
import { fmt, statusLabel } from './utils.js';

const REGIONS = [['US', 'United States'], ['AU', 'Australia'], ['CN', 'China'], ['EU', 'Euro area'], ['JP', 'Japan'], ['UK', 'United Kingdom'], ['CA', 'Canada'], ['NZ', 'New Zealand'], ['CH', 'Switzerland']];

export function EconomicHeatmap({ heatmap, region, setRegion }) {
  if (!heatmap) return <Loading />;
  // Light Google-blue ramp for sequential read (DESIGN_VALIDATION §4.4). The
  // ink has to follow the *cell*, not the page theme: with one fixed ink the
  // low end and the high end cannot both be read (that is how the dark theme
  // ended up printing white text on a near-white cell). Contrast is decided
  // from the same normalized value that paints the background.
  /* Fill and ink are theme tokens mixed in the browser: the tint follows the
     active theme's heat ramp, and the ink follows that tint's strength. The
     previous hardcoded rgb() ramp stayed light in the dark theme, where the
     light body text printed on it was unreadable. */
  const cellFill = normalized => {
    const n = Math.round(Math.max(0, Math.min(1, normalized)) * 100);
    return {
      '--heat-bg': `color-mix(in srgb, var(--heat-high) ${n}%, var(--heat-low))`,
      '--heat-ink': n > 55 ? 'var(--heat-ink-strong)' : 'var(--heat-ink-soft)',
    };
  };
  const regionLabel = REGIONS.find(([code]) => code === heatmap.region)?.[1] || heatmap.region;
  return <div className="page">
    <PageHeader eyebrow="Macro" title="Economic Heatmap" description="Recent observations per approved FRED series. Color is a within-row window normalization — it shows relative level, not direction."
      action={<Chip status={heatmap.rows[0]?.status || 'fixture'} />} />
    <div className="filter-tabs" role="group" aria-label="Heatmap region" style={{ marginBottom: 14 }}>
      {REGIONS.map(([code, label]) => <button key={code} className={region === code ? 'pill-btn active' : 'pill-btn'} aria-pressed={region === code} onClick={() => setRegion(code)}>{label}</button>)}
    </div>
    <section className="card">
      <div className="card-header"><div><span className="caption">Region {regionLabel} · {heatmap.window}</span><h2>Indicator matrix</h2></div><span className="caption">{heatmap.periods.length} periods</span></div>
      <div className="table-wrap" style={{ padding: '10px 8px 6px' }}>
        <table className="heat-table">
          <thead><tr><th className="row-label">Series</th>{heatmap.periods.map(period => <th key={period}>{period.slice(5)}</th>)}</tr></thead>
          <tbody>{heatmap.rows.map(row => <tr key={row.series_id}>
            <th className="row-label"><span className="asset-cell"><strong>{row.label}</strong><span>{row.series_id}</span></span></th>
            {row.cells.map(cell => <td key={cell.period}>
              <div className="heat-cell" style={cellFill(cell.normalized)} title={`${row.label} · ${cell.period} · ${fmt(cell.value)}${row.unit === '%' ? '%' : ''} · ${statusLabel(cell.status)}`}>
                {fmt(cell.value, cell.value > 100 ? 0 : 2)}
              </div>
            </td>)}
          </tr>)}</tbody>
        </table>
      </div>
      <div className="heat-legend"><span>low</span><i /><span>high (window-normalized)</span><span style={{ marginLeft: 16 }}>Status</span><Chip status={heatmap.rows[0]?.status} /></div>
    </section>
    {heatmap.coverage_note && <div className="note amber"><strong>Coverage</strong><span>{heatmap.coverage_note}</span></div>}
    <div className="note amber"><strong>Consensus not available</strong><span>{heatmap.consensus_note}</span></div>
  </div>;
}
