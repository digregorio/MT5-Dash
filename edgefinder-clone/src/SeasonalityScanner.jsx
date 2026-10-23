/* Seasonality Scanners — rebuilt from `pages/Seasonility Scanners/*.html`
 * (captured 21/10/2026).
 *
 * The two reference pages print their numbers: the monthly table is DOM text
 * and every chart carries an accessibility table. The pages below render those
 * values unchanged (the printed string is what the reference shows) and add a
 * computed overlay from stored daily bars when the store has the same symbol.
 * A difference is named row by row; the capture is never rewritten.
 */
/* ``captured_at`` is the snapshot's printed wall clock (naive ISO). Treat it as
   UTC so formatting cannot shift the hour by the viewer's timezone. */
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

const pct = value => value == null ? '—' : `${value > 0 ? '+' : ''}${Number(value).toFixed(2)}%`;
const price = value => value == null ? '—' : Number(value).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/* The export prints the literal word ``null`` for a month that has not
   happened yet; it is shown muted with the reason instead of being hidden. */
const printed = (text, note) => {
  if (text == null) return <span className="season-null" title={note}>null</span>;
  return text;
};

const STATUS = {
  match: ['match', 'Match'],
  differs: ['differs', 'Differs'],
  missing: ['missing', 'No live sample'],
  'printed-null': ['null', 'Printed null'],
};

function Status({ status }) {
  const [tone, label] = STATUS[status] || ['missing', status || '—'];
  return <span className={`season-status ${tone}`}>{label}</span>;
}

function Coverage({ counts, label }) {
  if (!counts) return null;
  const order = ['match', 'differs', 'missing', 'printed-null'];
  return <p className="macro-note">{label}: {order.filter(key => counts[key]).map(key => `${counts[key]} ${STATUS[key]?.[1] || key}`).join(' · ') || 'no rows'}</p>;
}

/* Grouped bars of the printed 10-year average and this year, per month. */
function MonthBars({ rows }) {
  const width = 760, height = 220, pad = { left: 42, right: 12, top: 12, bottom: 30 };
  const values = rows.flatMap(row => [row.ten_year_avg_pct, row.this_year_pct]).filter(value => value != null);
  const bound = Math.max(1, ...values.map(value => Math.abs(value)));
  const inner = width - pad.left - pad.right;
  const band = inner / rows.length;
  const scale = value => (height - pad.top - pad.bottom) / (bound * 2);
  const zero = pad.top + (height - pad.top - pad.bottom) / 2;
  return <div className="season-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Printed 10 year average and this year return by month">
      <line x1={pad.left} x2={width - pad.right} y1={zero} y2={zero} stroke="#615f6b" strokeWidth="1" />
      {rows.map((row, index) => {
        const x = pad.left + band * index;
        const bar = (value, offset, fill) => {
          if (value == null) return null;
          const top = value >= 0 ? zero - value * scale(1) : zero;
          return <rect key={fill} x={x + offset} y={top} width={band * 0.3} height={Math.abs(value) * scale(1)} fill={fill} />;
        };
        return <g key={row.month}>
          {bar(row.ten_year_avg_pct, band * 0.1, '#1976d2')}
          {bar(row.this_year_pct, band * 0.48, '#ffffff')}
          <text x={x + band / 2} y={height - 10} textAnchor="middle" fontSize="9" fill="#bdbdbd">{row.month.slice(0, 3)}</text>
        </g>;
      })}
    </svg>
    <p className="season-legend"><i style={{ background: '#1976d2' }} /> 10 Year Avg <i style={{ background: '#ffffff' }} /> This Year</p>
  </div>;
}

function MonthlyPage({ data }) {
  const rows = data.monthly.rows;
  const weekly = data.weekly.rows;
  const liveByWeek = new Map((data.weekly_live || []).map(row => [row.week, row]));
  const coverage = data.reconciliation?.monthly?.counts;
  return <>
    <section className="macro-card">
      <h2>Average returns by month — {data.asset?.value}</h2>
      <p className="macro-card-note">Printed table, cell by cell. The export's own column headers read “{data.monthly.printed_headers.slice(2).join('”, “')}”, which do not describe the values they carry (D-30); the labels below are the ones the values actually hold.</p>
      <div className="macro-table-wrap">
        <table className="macro-table">
          <thead><tr>{data.monthly.columns.map((column, index) => <th key={column} className={index ? 'num' : undefined}>{column}</th>)}</tr></thead>
          <tbody>
            {rows.map(row => <tr key={row.month}>
              <td>{row.index}.</td>
              <td>{row.month}</td>
              <td className="num">{printed(row.this_year, 'The export prints null for a month that has not happened yet.')}</td>
              <td className="num">{row.ten_year_avg}</td>
              <td className="num">{row.five_year_avg}</td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <p className="econ-table-foot">{data.monthly.pagination} · captured {stamp(data.captured_at)}</p>
    </section>

    <section className="macro-card">
      <h2>Average return by month (redrawn)</h2>
      <p className="macro-card-note">Bars come from the printed table above; the Looker styling is not reproduced.</p>
      <MonthBars rows={rows} />
    </section>

    <section className="macro-card">
      <h2>Weekly curve · {data.weekly.label}</h2>
      <p className="macro-card-note">{data.series_note}</p>
      <div className="econ-table-wrap">
        <table className="macro-table">
          <thead><tr><th>Week</th><th className="num">Printed value</th><th className="num">YTD close</th><th className="num">Live cumulative</th><th>Entry</th></tr></thead>
          <tbody>
            {weekly.map(row => {
              const live = liveByWeek.get(row.week);
              return <tr key={row.week}>
                <td>{row.week}</td>
                <td className="num">{row.value}</td>
                <td className="num">{row.ytd_close || '—'}</td>
                <td className="num">{pct(live?.live_cumulative_pct)}</td>
                <td><Status status={live?.status || 'missing'} /></td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <p className="econ-table-foot">YTD closes are printed for {weekly.filter(row => row.ytd_close).length} of 52 weeks (2026 to date); no comparison is attempted for them.</p>
    </section>

    <section className="macro-card">
      <h2>Captured × store</h2>
      <p className="macro-card-note">{data.expected}</p>
      <div className="macro-table-wrap">
        <table className="macro-table">
          <thead><tr><th>Month</th><th className="num">Captured 10 Year Avg</th><th className="num">Live average</th><th className="num">Years</th><th>Entry</th></tr></thead>
          <tbody>
            {(data.monthly_live || []).map(row => <tr key={row.month}>
              <td>{row.month}</td>
              <td className="num">{pct(row.captured_ten_year_avg_pct)}</td>
              <td className="num">{pct(row.live_avg_pct)}</td>
              <td className="num">{row.live_years ? `${row.live_years} / ${row.expected_years}` : '—'}</td>
              <td><Status status={row.status} /></td>
            </tr>)}
          </tbody>
        </table>
      </div>
      <Coverage counts={coverage} label="Monthly overlay" />
      <Coverage counts={data.reconciliation?.weekly?.counts} label="Weekly overlay" />
      {data.store_note && <p className="macro-note">{data.store_note}</p>}
      {data.coverage_note && <p className="macro-note">{data.coverage_note}</p>}
    </section>
  </>;
}

function AnnualPage({ data }) {
  const change = data.weekly_change.rows;
  const cumulative = data.weekly_cumulative.rows;
  const liveChange = new Map((data.weekly_change_live || []).map(row => [row.week, row]));
  const liveCumulative = new Map((data.weekly_cumulative_live || []).map(row => [row.week, row]));
  return <>
    <section className="macro-card">
      <h2>Full year, week by week</h2>
      <p className="macro-card-note">{data.series_note}</p>
      <div className="econ-table-wrap">
        <table className="macro-table">
          <thead><tr>
            <th>Week</th><th className="num">{data.weekly_change.label}</th><th className="num">{data.weekly_cumulative.label}</th>
            <th className="num">YTD close</th><th className="num">Live weekly</th><th className="num">Live cumulative</th><th>Entry</th>
          </tr></thead>
          <tbody>
            {change.map((row, index) => {
              const liveRow = liveChange.get(row.week);
              const liveCum = liveCumulative.get(row.week);
              return <tr key={row.week}>
                <td>{row.week}</td>
                <td className="num">{row.value}</td>
                <td className="num">{cumulative[index]?.value ?? '—'}</td>
                <td className="num">{row.ytd_close || '—'}</td>
                <td className="num">{pct(liveRow?.live_value_pct)}</td>
                <td className="num">{pct(liveCum?.live_value_pct)}</td>
                <td><Status status={liveRow?.status || 'missing'} /></td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <p className="econ-table-foot">YTD closes are printed for {change.filter(row => row.ytd_close).length} of 52 weeks; the remaining weeks print only the 10-year series.</p>
    </section>

    <section className="macro-card">
      <h2>Captured × store</h2>
      <p className="macro-card-note">{data.expected}</p>
      <div className="macro-table-wrap">
        <table className="macro-table">
          <thead><tr><th>Week</th><th className="num">Captured weekly</th><th className="num">Live weekly</th><th className="num">Captured cumulative</th><th className="num">Live cumulative</th><th>Entry</th></tr></thead>
          <tbody>
            {(data.weekly_change_live || []).map((row, index) => {
              const cum = (data.weekly_cumulative_live || [])[index];
              return <tr key={row.week}>
                <td>{row.week}</td>
                <td className="num">{pct(row.captured_value_pct)}</td>
                <td className="num">{pct(row.live_value_pct)}</td>
                <td className="num">{pct(cum?.captured_value_pct)}</td>
                <td className="num">{pct(cum?.live_value_pct)}</td>
                <td><Status status={row.status} /></td>
              </tr>;
            })}
          </tbody>
        </table>
      </div>
      <Coverage counts={data.reconciliation?.weekly_change?.counts} label="Weekly overlay" />
      <Coverage counts={data.reconciliation?.weekly_cumulative?.counts} label="Cumulative overlay" />
      {data.store_note && <p className="macro-note">{data.store_note}</p>}
      {data.coverage_note && <p className="macro-note">{data.coverage_note}</p>}
    </section>
  </>;
}

export function SeasonalityScannerPage({ data }) {
  if (!data?.slug) return <div className="macro-page"><p className="macro-loading">Loading the captured page…</p></div>;
  const isMonthly = data.kind === 'monthly';
  return <div className="macro-page">
    <header className="macro-top">
      <div>
        <p className="econ-eyebrow">Seasonality Scanners</p>
        <h1 className="macro-title">{data.title}</h1>
        <p className="macro-subtitle">{data.header} · www.a1trading.com</p>
      </div>
      <div className="macro-filters">
        <span className="macro-chip">{data.asset?.label}: {data.asset?.value}{data.asset?.count ? ` (${data.asset.count})` : ''}</span>
        <span className="macro-chip">snapshot {stamp(data.captured_at)}</span>
        <span className="macro-chip">{data.status === 'partial' ? 'captured + live overlay' : 'snapshot only'}</span>
      </div>
    </header>

    <p className="macro-note">{data.method_note}</p>
    {data.data_updated && <p className="macro-note">Data Last Updated: {data.data_updated}</p>}
    {isMonthly && data.freshness && <p className="macro-note">{data.freshness.columns.join(' · ')}: {data.freshness.rows.map(row => row.join(' — ')).join(' · ')}</p>}

    {isMonthly ? <MonthlyPage data={data} /> : <AnnualPage data={data} />}

    <div className="note amber"><strong>Captured, not rebuilt.</strong> {data.not_reproduced[0]}</div>
    <p className="report-disclaimer">{data.not_reproduced[1]} Source: {data.source}.</p>
  </div>;
}
