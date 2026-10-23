/* Economic Data pages — rebuilt from `pages/Economic Data/<section>/<page>.html`
 * (captured 21/10/2026).
 *
 * The snapshots print their headline table as text and the rest of the page as
 * chart SVG with no readable values. These pages therefore render, in this
 * order: the captured headline, the captured table cell by cell, and — when the
 * release store has the same series — a dated live overlay plus a reconciliation
 * of the captured print against the store. The captured numbers are never
 * replaced by newer ones; a difference is shown as a divergence.
 */
import { useState } from 'react';

/* ``captured_at`` is the snapshot's printed wall clock (naive ISO, no zone).
   Treat it as UTC so formatting it cannot shift the hour by the viewer's
   timezone — the page must show the same stamp the export printed. */
const stamp = value => {
  if (!value) return '—';
  const naive = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(String(value));
  const date = naive
    ? new Date(Date.UTC(+naive[1], +naive[2] - 1, +naive[3], +naive[4], +naive[5], +(naive[6] || 0)))
    : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return new Intl.DateTimeFormat('en-US', {
    timeZone: 'UTC', year: 'numeric', month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit', hour12: true,
  }).format(date);
};

const STATUS = {
  live: ['live', 'Live store'],
  partial: ['partial', 'Captured + live overlay'],
  reference: ['reference', 'Snapshot only'],
};

const liveValue = (value, unit) => {
  if (value == null) return '—';
  const digits = Math.abs(Number(value)) >= 100 ? 0 : 2;
  return `${Number(value).toLocaleString('en-US', { maximumFractionDigits: digits })}${unit === '%' ? '%' : unit || ''}`;
};
const signed = (value, unit) => {
  if (value == null) return '—';
  const digits = Math.abs(Number(value)) >= 100 ? 0 : 2;
  return `${value > 0 ? '+' : ''}${Number(value).toLocaleString('en-US', { maximumFractionDigits: digits })}${unit === '%' ? '%' : unit || ''}`;
};

function Chip({ children, tone }) {
  return <span className={`macro-chip ${tone || ''}`}>{children}</span>;
}

function Table({ columns, rows, empty = 'No captured rows.' }) {
  if (!rows?.length) return <p className="macro-empty">{empty}</p>;
  return <div className="econ-table-wrap">
    <table className="macro-table econ-table">
      <thead><tr>{columns.map(column => <th key={column.key}>{column.label}</th>)}</tr></thead>
      <tbody>
        {rows.map((row, index) => <tr key={row.key ?? index}>
          {columns.map(column => <td key={column.key} className={column.align === 'num' ? 'num' : undefined}>
            {column.render ? column.render(row, index) : row[column.key] ?? '—'}
          </td>)}
        </tr>)}
      </tbody>
    </table>
  </div>;
}

function Reconciliation({ reconciliation }) {
  if (!reconciliation) return null;
  const tone = reconciliation.status === 'match' ? 'bullish'
    : reconciliation.status === 'revised' ? 'bearish' : 'neutral';
  const label = reconciliation.status === 'match' ? 'Matches the store'
    : reconciliation.status === 'revised' ? 'Revised at source'
      : 'Not in the store';
  return <section className="macro-card">
    <h2>Captured × store</h2>
    <p className="macro-card-note">
      Captured {reconciliation.captured_date || 'without a printed date'} · store {reconciliation.live_date}.
      {' '}<span className={`econ-status ${tone}`}>{label}</span>
    </p>
    <Table columns={[
      { key: 'field', label: 'Field' },
      { key: 'printed', label: 'Captured', align: 'num' },
      { key: 'live', label: 'Store', align: 'num', render: row => liveValue(row.live) },
      { key: 'match', label: 'Result', render: row => row.match ? 'equal' : 'revised' },
    ]} rows={(reconciliation.fields || []).map((field, index) => ({ ...field, key: index }))} />
  </section>;
}

export function EconomicDataIndexPage({ data, navigate }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Economic Data…</div></div>;
  return <div className="macro-page">
    <header className="macro-top">
      <div>
        <h1 className="macro-title">Economic Data</h1>
        <p className="macro-subtitle">
          {data.counts?.pages} pages in six sections, captured from the reference
          dashboard. Each page serves the numbers its snapshot prints; live release
          series are an additive overlay, never a silent replacement.
        </p>
      </div>
      <div className="macro-filters">
        <Chip tone="partial">{data.counts?.with_table} with a table</Chip>
        <Chip>{data.counts?.cross_section} cross-section</Chip>
        <Chip>{data.counts?.notes_only} chart-only</Chip>
        <Chip>{data.counts?.placeholders} “coming soon”</Chip>
      </div>
    </header>
    {data.sections.map(section => <section className="macro-card" key={section.section}>
      <h2>{section.section}</h2>
      <div className="econ-index-grid">
        {section.pages.map(page => <button type="button" key={page.slug} className="econ-index-card"
          onClick={() => navigate?.(page.slug)}>
          <strong>{page.title}</strong>
          <span>{page.kind === 'store' ? 'Store series' : page.kind === 'table' ? 'Captured table'
            : page.kind === 'cross' ? 'Cross-section' : page.kind === 'chart' ? 'Chart series'
            : page.kind === 'svg' ? 'Chart values (decoded)'
            : 'Chart only'} · {page.snapshot}</span>
          {page.placeholder ? <em>reference prints “coming soon”</em> : null}
        </button>)}
      </div>
    </section>)}
  </div>;
}

export function EconomicDataPage({ data, navigate }) {
  const [showAll, setShowAll] = useState(false);
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Economic Data page…</div></div>;
  const [tone, statusLabel] = STATUS[data.status] || STATUS.reference;
  const table = data.table;
  const rows = table?.rows || [];
  // Keep the snapshot's chronological order (the reference prints oldest →
  // newest); the long exports show their latest 14 rows behind “show all”.
  const visible = showAll ? rows : rows.slice(-14);
  const headline = table?.headline;
  const latest = data.live?.latest;
  const unit = latest?.unit || '';

  return <div className="macro-page">
    <header className="macro-top">
      <div>
        <p className="econ-eyebrow">{data.section}{data.placeholder ? ' · reference prints “coming soon”' : ''}</p>
        <h1 className="macro-title">{data.title}</h1>
        <p className="macro-subtitle">
          Captured from <code>{data.captured?.source_page}</code> on {stamp(data.captured?.captured_at)}.
          {data.live ? ` Live overlay: ${data.live.key} (${data.live.published_count} published prints).` : ' No live series is mapped for this page.'}
        </p>
      </div>
      <div className="macro-filters">
        <Chip tone={tone}>{statusLabel}</Chip>
        <Chip>snapshot {data.captured?.snapshot}</Chip>
        {data.coverage?.rows ? <Chip>{data.coverage.rows} rows · {data.coverage.dated_rows} dated</Chip> : null}
        <button type="button" className="macro-chip" onClick={() => navigate?.('economic-data')}>All Economic Data</button>
      </div>
    </header>

    {data.placeholder ? <p className="macro-note">
      The reference page itself says “coming soon” for its chart. Its table is still
      captured below, so the page is complete for the data it actually prints.
    </p> : null}

    {headline ? <div className="econ-headline">
      {headline.columns.map((column, index) => <div className="econ-headline-card" key={column}>
        <span>{column}</span>
        <strong>{headline.values[index] ?? '—'}</strong>
      </div>)}
      <div className="econ-headline-card muted">
        <span>Captured row</span>
        <strong>{headline.date || 'undated'}</strong>
      </div>
      {latest ? <div className="econ-headline-card live">
        <span>Store latest · {latest.date}</span>
        <strong>{liveValue(latest.actual, unit)}</strong>
        <small>forecast {liveValue(latest.forecast, unit)}</small>
      </div> : null}
    </div> : null}

    <Reconciliation reconciliation={data.reconciliation} />

    {table ? <section className="macro-card">
      <h2>Captured table{headline?.date ? ` · latest ${headline.date}` : ''}</h2>
      <Table columns={[
        ...(table.dated ? [{ key: 'date', label: 'Date' }] : []),
        ...table.columns.map((column, index) => ({
          key: `value-${index}`, label: column, align: 'num',
          render: row => row.values[index] ?? '—',
        })),
      ]} rows={visible.map((row, index) => ({ ...row, key: `${row.date || 'row'}-${index}` }))} />
      {rows.length > 14 ? <button type="button" className="econ-more" onClick={() => setShowAll(value => !value)}>
        {showAll ? 'Show the latest 14 rows' : `Show all ${rows.length} rows`}
      </button> : null}
      <p className="macro-source">
        Values and column labels are exactly as printed in the snapshot (including
        its “Forecast” / “Revisions” wording). {table.dated ? 'Dates come from the page’s printed axis.' : 'This export prints no usable date axis, so rows are listed without dates.'}
      </p>
    </section> : null}

    {data.cross_section ? <section className="macro-card">
      <h2>Captured cross-section</h2>
      <Table columns={data.cross_section.columns.map((column, index) => ({
        key: `cross-${index}`, label: column, align: index === 0 ? undefined : 'num',
        render: row => index === 0 ? row.label : row.values[index - 1] ?? '—',
      }))} rows={data.cross_section.rows.map((row, index) => ({ ...row, key: `${row.label}-${index}` }))} />
      <p className="macro-source">QoQ and multi-year changes as printed for the ten currencies in the snapshot.</p>
    </section> : null}

    {data.svg_charts?.length ? <section className="macro-card">
      <h2>Decoded chart values</h2>
      {data.svg_charts.map(chart => <div key={chart.chart}>
        <h3>Chart {chart.chart + 1} · {chart.kind === 'bar' ? 'quarterly bars' : 'quarterly lines'}
          {chart.unit ? ` (${chart.unit})` : ''}</h3>
        <Table
          columns={[
            { key: 'label', label: 'Period' },
            ...chart.series.map(series => ({ key: series.name, label: series.name, align: 'num' })),
          ]}
          rows={chart.categories.map((category, index) => ({
            key: `${chart.chart}-${index}`,
            label: category,
            ...Object.fromEntries(chart.series.map(series => [series.name, series.values[index] ?? '—'])),
          }))}
        />
      </div>)}
      <p className="macro-source">
        Values decoded from the export’s chart geometry — bars between the zero line and their
        value, line vertices read against the printed ticks — and locked by test. The drawing
        itself is not reproduced.
      </p>
    </section> : null}

    {data.live ? <section className="macro-card">
      <h2>Store series · {data.live.key}</h2>
      <Table columns={[
        { key: 'date', label: 'Release' },
        { key: 'reference_period', label: 'Period' },
        { key: 'actual', label: 'Actual', align: 'num', render: row => liveValue(row.actual, row.unit) },
        { key: 'forecast', label: 'Forecast', align: 'num', render: row => liveValue(row.forecast, row.unit) },
        { key: 'surprise', label: 'Surprise', align: 'num', render: row => signed(row.surprise, row.unit) },
      ]} rows={[...data.live.points].reverse().slice(0, 12).map((row, index) => ({ ...row, key: index }))} />
      {data.live.next ? <p className="macro-card-note">
        Next scheduled release {data.live.next.date}: forecast {liveValue(data.live.next.forecast, data.live.next.unit)}.
      </p> : null}
      <p className="macro-source">Source: release store · published prints on or before {data.as_of}.</p>
    </section> : null}

    {data.not_reproduced ? <section className="macro-card econ-gap">
      <h2>Not reproduced</h2>
      <p className="macro-card-note">{data.not_reproduced}</p>
    </section> : null}

    {data.notes?.length ? <section className="macro-card">
      <h2>Page notes (as printed)</h2>
      <ul className="econ-notes">{data.notes.map((note, index) => <li key={index}>{note}</li>)}</ul>
    </section> : null}
  </div>;
}
