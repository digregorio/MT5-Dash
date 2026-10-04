import { ReportMissing } from './ui.jsx';
import { fmtDate, statusLabel } from './utils.js';

export function ReportDataPage({ config, data, rows, symbol, onSelect }) {
  const payloadRows = data?.items || data?.rows || data?.series || data?.observations || data?.outcomes
    || data?.momentum_rows || data?.volatility_rows || [];
  // The reference pages carry a working Symbol picker; a dead text chip stood
  // in for it. Real select wired to the app selection, listing the instrument
  // catalog (fallback: the currently selected symbol alone).
  const options = rows?.length ? rows.map(row => row.instrument.symbol) : [symbol];
  return <div className="report-page"><div className="report-heading"><div><h1>{config.label}</h1><span>Reference page structure · current system data</span></div><span>{data?.status ? statusLabel(data.status) : 'Missing'}</span></div><div className="report-controls"><span className="report-symbol-control"><b>Symbol</b> <select className="ef-select ef-select-inline" aria-label="Symbol" value={symbol} onChange={event => onSelect?.(event.target.value)}>{options.map(item => <option key={item} value={item}>{item}</option>)}</select></span><span><b>Updated</b> {fmtDate(data?.generated_at || data?.retrieved_at, true)}</span><span><b>Source</b> {data?.source || data?.provider || 'Unavailable'}</span></div><section className="report-widget"><h2>{config.label}</h2>{payloadRows.length ? <table><thead><tr>{Object.keys(payloadRows[0]).slice(0, 8).map(key => <th key={key}>{key.replaceAll('_', ' ')}</th>)}</tr></thead><tbody>{payloadRows.slice(0, 50).map((row, index) => <tr key={index}>{Object.keys(payloadRows[0]).slice(0, 8).map(key => <td key={key}>{typeof row[key] === 'object' ? JSON.stringify(row[key]) : String(row[key] ?? '—')}</td>)}</tr>)}</tbody></table> : <ReportMissing text={config.note || 'No source data returned'} />}</section>{config.note && <p className="report-disclaimer">{config.note}</p>}</div>;
}
