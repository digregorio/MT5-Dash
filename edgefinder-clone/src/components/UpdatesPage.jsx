import { PageHeader, Chip } from './ui.jsx';
import { fmtDate } from './utils.js';

export function UpdatesPage({ data }) {
  const entries = data?.entries || [];
  return <div className="page">
    <PageHeader eyebrow="System transparency" title="Data Updates Log" description="Append-only record of provider ingestions: what was fetched, when, with which status. This is the audit trail behind last-good caching and score history."
      action={<Chip status={data?.status || 'fixture'} />} />
    <section className="card">
      <div className="card-header"><div><span className="caption">ingest_log.jsonl</span><h2>Recent ingestions</h2></div><span className="caption">{data?.total_entries ?? entries.length} entries</span></div>
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Retrieved (UTC)</th><th>Provider</th><th>Symbol</th><th>Capability</th><th className="num">Records</th><th>Status</th></tr></thead>
        <tbody>{entries.map((entry, index) => <tr key={index} style={{ cursor: 'default' }}>
          <td>{fmtDate(entry.retrieved_at, true)}</td>
          <td><span className="asset-cell"><strong>{entry.provider}</strong>{entry.source ? <span>{entry.source}</span> : null}</span></td>
          <td>{entry.symbol || '—'}</td>
          <td>{entry.capability}</td>
          <td className="num">{entry.record_count ?? 0}</td>
          <td><Chip status={entry.status} /></td>
        </tr>)}</tbody>
      </table>{!entries.length && <div className="empty-state">No ingestions recorded yet. Enable a live provider key or run the app to build the log.</div>}</div>
      <div className="table-foot">Append-only: entries are never edited or deleted. Failed calls are recorded with their error code without erasing the last-good snapshot.</div>
    </section>
  </div>;
}
