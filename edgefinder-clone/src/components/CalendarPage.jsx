import { PageHeader, Chip } from './ui.jsx';
import { fmtDate } from './utils.js';

export function CalendarPage({ calendar }) {
  const events = calendar?.items || [];
  return <div className="page">
    <PageHeader eyebrow="Scheduled context" title="Economic Calendar" description="Upcoming releases with actual, forecast, and previous values when the source provides them. Fixture times are flagged as estimates."
      action={<Chip status={calendar?.source === 'development_fixture' ? 'fixture' : 'live'} />} />
    <section className="card">
      <div className="table-wrap"><table className="data-table">
        <thead><tr><th>Date (UTC)</th><th>Impact</th><th>Event</th><th>Currency</th><th className="num">Actual</th><th className="num">Forecast</th><th className="num">Previous</th><th>Status</th></tr></thead>
        <tbody>{events.map(event => <tr key={event.event_id} style={{ cursor: 'default' }}>
          <td>{fmtDate(event.scheduled_at, true)}</td>
          <td><span className={`event-dot ${event.impact}`} title={event.impact} /><span style={{ marginLeft: 6, fontSize: 12, color: 'var(--muted)' }}>{event.impact === 'high' ? 'High' : event.impact === 'medium' ? 'Medium' : 'Low'}</span></td>
          <td><span className="asset-cell"><strong>{event.title}</strong><span>{event.country}</span></span></td>
          <td>{event.currency || '—'}</td>
          <td className="num">{event.actual ?? '—'}</td>
          <td className="num">{event.forecast ?? '—'}</td>
          <td className="num">{event.previous ?? '—'}</td>
          <td><Chip status={event.status} /></td>
        </tr>)}</tbody>
      </table>{!events.length && <div className="empty-state">No events available for this window.</div>}</div>
    </section>
    <div className="note amber"><strong>Labeled fixture</strong><span>Scheduled times and consensus values come from a development fixture; a licensed calendar provider replaces it behind the same contract in a later phase.</span></div>
  </div>;
}
