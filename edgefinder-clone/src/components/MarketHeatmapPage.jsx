import { PageHeader, Loading, Chip, ReportMissing } from './ui.jsx';
import { fmt } from './utils.js';

/* Market / Momentum / Volatility Heatmap: one symbol picker over a
   symbol × window grid. Rows carry per-window cells with a within-row
   normalized value that paints the tint — same encoding as the economic
   heatmap, so the ink follows the tint strength (readable on both themes). */
export function MarketHeatmapPage({ data, config, rows, symbol, onSelect }) {
  if (!data) return <Loading />;
  const options = rows?.length ? rows.map(row => row.instrument.symbol) : [symbol];
  const momentum = data.momentum_rows || [];
  const volatility = data.volatility_rows || [];
  // The payload's per-cell `normalized` can saturate on wide-range rows (realized
  // vol), which would paint one flat block. The tint is decided from a within-row
  // min-max spread of the raw values — the same sequential encoding the economic
  // heatmap prints — while the cell keeps showing the raw number.
  const rowTint = gridRow => {
    const nums = (gridRow.cells || []).map(cell => cell.value).filter(v => v != null);
    const min = Math.min(...nums), max = Math.max(...nums);
    const span = max - min || 1;
    return cell => {
      const n = Math.round(Math.max(0, Math.min(1, (cell.value - min) / span)) * 100);
      return {
        '--heat-bg': `color-mix(in srgb, var(--heat-high) ${n}%, var(--heat-low))`,
        '--heat-ink': n > 55 ? 'var(--heat-ink-strong)' : 'var(--heat-ink-soft)',
      };
    };
  };
  const Grid = ({ title, gridRows }) => gridRows.length ? <section className="card">
    <div className="card-header"><div><span className="caption">{data.window || 'window'}</span><h2>{title}</h2></div><span className="caption">{gridRows[0]?.cells?.length || 0} windows</span></div>
    <div className="table-wrap" style={{ padding: '10px 8px 6px' }}>
      <table className="heat-table">
        <thead><tr><th className="row-label">Series</th>{(gridRows[0]?.cells || []).map(cell => <th key={cell.period}>{cell.period}</th>)}</tr></thead>
        <tbody>{gridRows.map(row => { const tint = rowTint(row); return <tr key={row.series_id}>
          <th className="row-label"><span className="asset-cell"><strong>{row.label}</strong><span>{row.unit}</span></span></th>
          {row.cells.map(cell => <td key={cell.period}>
            <div className="heat-cell" style={tint(cell)} title={`${row.label} · ${cell.period} · ${fmt(cell.value)}${row.unit === '%' ? '%' : ''}`}>
              {fmt(cell.value, Math.abs(cell.value ?? 0) > 100 ? 0 : 2)}
            </div>
          </td>)}
        </tr>; })}</tbody>
      </table>
    </div>
  </section> : null;
  return <div className="page">
    <PageHeader eyebrow="Market scanners" title={config.label}
      description="Percent-change grid over lookback windows, mined from the same daily store the scorecards read. Color is a within-row normalization — relative level, not a signal."
      action={<div className="report-symbol-control"><span className="caption">Symbol</span><select className="ef-select ef-select-inline" aria-label="Symbol" value={symbol} onChange={event => onSelect?.(event.target.value)}>{options.map(item => <option key={item} value={item}>{item}</option>)}</select><Chip status={data.status} /></div>} />
    {momentum.length ? <Grid title="Momentum" gridRows={momentum} /> : <div className="empty-state">No momentum rows for {symbol}.</div>}
    {volatility.length ? <Grid title="Volatility" gridRows={volatility} /> : null}
  </div>;
}
