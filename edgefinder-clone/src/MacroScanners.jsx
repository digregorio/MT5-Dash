/* Macro Scanners pages — rebuilt from
 *   `pages/Macro Scanners/ … Eco Strength / Eco Surprise / Stock Surprise /
 *    Real Yield History / Carry Trade Scanner`
 *
 * Geometry transcribed from the snapshots (see
 * `docs/MACRO_SCANNERS_PARITY_PLAN.md`):
 *
 *   Eco Strength     line chart 1231x589, plot 52..1179 × 50..524, y 0..100
 *                    every 20, 8 series in the reference's colours.
 *   Eco Surprise     gauge canvas 202x202 (ring r 77/57.75, 0 at the left,
 *                    1 at the right) and a step chart 1403x405 with a
 *                    0..120 % ladder every 20.
 *   Stock Surprise   the same gauge at 234x234, eight markets plus AVG.
 *   Real Yield       1422x777 combo: interest rate and CPI YoY on the left
 *                    axis 0..8, real-yield bars on the right axis −4..3.
 *   Carry Trade      the reference's twenty pair rows and its explanation.
 *
 * Every number comes from the API, which labels each row with its source
 * (release store vs reference capture) and never carries a value backwards.
 */
const INK = '#bdbdbd';
const GRID = '#5a5860';
const FILLS = {
  USD: '#1976d2', CHF: '#ad1457', JPY: '#f4511e', AUD: '#5c6bc0',
  GBP: '#004d40', NZD: '#b71c1c', EUR: '#9e9d24', CAD: '#00838f',
};

const num = (value, digits = 2) => value == null || Number.isNaN(Number(value))
  ? '—'
  : Number(value).toFixed(digits);
const pct = (value, digits = 2) => value == null ? '—' : `${num(value, digits)}%`;
const signed = (value, digits = 2) => value == null ? '—' : `${value > 0 ? '+' : ''}${num(value, digits)}`;
const stamp = value => {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', year: 'numeric', month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit', hour12: true,
  }).format(date);
};
const shortDate = value => {
  if (!value) return '';
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
};

function MacroShell({ title, description, chips, note, children }) {
  return <div className="macro-page">
    <header className="macro-top">
      <div>
        <h1 className="macro-title">{title}</h1>
        {description ? <p className="macro-subtitle">{description}</p> : null}
      </div>
      {chips ? <div className="macro-filters">{chips}</div> : null}
    </header>
    {note ? <p className="macro-note">{note}</p> : null}
    {children}
  </div>;
}

function Chip({ children, tone }) {
  return <span className={`macro-chip ${tone || ''}`}>{children}</span>;
}

/* ---------------- gauge (looker lighthouse-gauge) ---------------- */

function polar(cx, cy, r, degrees) {
  const angle = (degrees - 90) * Math.PI / 180;
  return [cx + r * Math.cos(angle), cy + r * Math.sin(angle)];
}

function ringSegment(cx, cy, outer, inner, start, end) {
  const [x1, y1] = polar(cx, cy, outer, start);
  const [x2, y2] = polar(cx, cy, outer, end);
  const [x3, y3] = polar(cx, cy, inner, end);
  const [x4, y4] = polar(cx, cy, inner, start);
  const large = end - start > 180 ? 1 : 0;
  return `M${x1},${y1}A${outer},${outer},0,${large},1,${x2},${y2}L${x3},${y3}A${inner},${inner},0,${large},0,${x4},${y4}Z`;
}

export function Gauge({ label, value, printed, size = 202, source, footnote }) {
  const share = Math.max(0, Math.min(100, Number(value) || 0));
  const cx = size / 2 + 0.5, cy = size / 2 + 0.5;
  const outer = size * 0.381, inner = size * 0.286;
  const start = 135, sweep = 270;
  const needle = start + share / 100 * sweep;
  const [nx, ny] = polar(cx, cy, inner - 4, needle);
  return <figure className="macro-gauge" title={`${label}: ${num(value)}% (${source})`}>
    <figcaption className="macro-gauge-label">{label}</figcaption>
    <svg viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`${label} ${num(value)} percent`}>
      <circle cx={cx} cy={cy} r={size * 0.45} fill="#cccccc" stroke="#333333" strokeWidth="1" />
      <circle cx={cx} cy={cy} r={size * 0.401} fill="#f7f7f7" stroke="#e0e0e0" strokeWidth="2" />
      <path d={ringSegment(cx, cy, outer, inner, start, start + sweep * 0.25)} fill="#3f48cc" />
      <path d={ringSegment(cx, cy, outer, inner, start + sweep * 0.25, start + sweep * 0.75)} fill="#ffffff" />
      <path d={ringSegment(cx, cy, outer, inner, start + sweep * 0.75, start + sweep)} fill="#ff4e42" />
      <text x={cx} y={cy - size * 0.1} textAnchor="middle" fontSize={size * 0.099} fill="#333333">{label}</text>
      <text x={cx - size * 0.195} y={cy + size * 0.215} fontSize={size * 0.055} fill="#333333">0</text>
      <text x={cx + size * 0.195} y={cy + size * 0.215} textAnchor="end" fontSize={size * 0.055} fill="#333333">1</text>
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="#c63310" strokeWidth={size * 0.012} />
      <circle cx={cx} cy={cy} r={size * 0.022} fill="#c63310" />
      <text x={cx} y={cy + size * 0.325} textAnchor="middle" fontSize={size * 0.099} fill="#000000">{printed ?? Math.round(share)}%</text>
    </svg>
    <span className={`macro-source-tag ${source === 'release store' || source === 'computed' ? 'live' : ''}`}>
      {source === 'reference' ? 'snapshot' : source}
    </span>
    {footnote ? <span className="macro-gauge-foot">{footnote}</span> : null}
  </figure>;
}

/* ---------------- Eco Strength line chart ---------------- */

function MacroLineChart({ history, height = 589, width = 1231, min = 0, max = 100, step = 20, colors = FILLS }) {
  const dates = history?.dates || [];
  const series = history?.series || {};
  const left = 52, right = width - 52, top = 50, bottom = height - 65;
  const x = index => dates.length <= 1 ? left : left + index / (dates.length - 1) * (right - left);
  const y = value => bottom - (value - min) / (max - min) * (bottom - top);
  const ticks = [];
  for (let value = min; value <= max; value += step) ticks.push(value);
  const labelEvery = Math.max(1, Math.ceil(dates.length / 10));
  return <div className="macro-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Economic score history">
      <rect x={left} y={top} width={right - left} height={bottom - top} fill="#2e2d33" />
      {ticks.map(value => <g key={value}>
        <line x1={left} y1={y(value)} x2={right} y2={y(value)} stroke={GRID} strokeWidth="1" strokeDasharray="3 5" />
        <text x={left - 11} y={y(value) + 6} textAnchor="end" fontSize="16" fill={INK}>{value}</text>
      </g>)}
      {Object.entries(series).map(([currency, values]) => {
        const points = values.map((value, index) => value == null ? null : `${x(index)},${y(value)}`).filter(Boolean);
        if (!points.length) return null;
        return <polyline key={currency} points={points.join(' ')} fill="none" stroke={colors[currency] || '#fff'} strokeWidth="2.4" />;
      })}
      {dates.map((date, index) => index % labelEvery === 0
        ? <text key={date} x={x(index)} y={bottom + 24} textAnchor="middle" fontSize="14" fill={INK}>{shortDate(date)}</text>
        : null)}
    </svg>
    <div className="macro-legend">
      {Object.keys(series).map(currency => <span key={currency}><i style={{ background: colors[currency] }} />{currency}</span>)}
    </div>
  </div>;
}

/* ---------------- Eco Surprise step chart ---------------- */

function SurpriseChart({ history }) {
  const dates = history?.dates || [];
  const series = history?.series || {};
  const width = 1403, height = 405, left = 57, right = 1354, top = 50, bottom = 346;
  const max = 120;
  const x = index => dates.length <= 1 ? left : left + index / (dates.length - 1) * (right - left);
  const y = value => bottom - (value / max) * (bottom - top);
  const ticks = [0, 20, 40, 60, 80, 100, 120];
  const labelEvery = Math.max(1, Math.ceil(dates.length / 10));
  return <div className="macro-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Economic surprise history">
      <rect x={left} y={top} width={right - left} height={bottom - top} fill="#2e2d33" />
      {ticks.map(value => <g key={value}>
        <line x1={left} y1={y(value)} x2={right} y2={y(value)} stroke={GRID} strokeWidth="1" strokeDasharray="3 5" />
        <text x={left - 7} y={y(value) + 6} textAnchor="end" fontSize="15" fill={INK}>{value}%</text>
      </g>)}
      {Object.entries(series).map(([currency, values]) => {
        const points = [];
        values.forEach((value, index) => {
          if (value == null) return;
          if (points.length) points.push(`${x(index)},${y(value)}`);
          points.push(`${x(index)},${y(value)}`);
        });
        if (!points.length) return null;
        return <polyline key={currency} points={points.join(' ')} fill="none" stroke={FILLS[currency] || '#fff'} strokeWidth="2.2" />;
      })}
      {dates.map((date, index) => index % labelEvery === 0
        ? <text key={date} x={x(index)} y={bottom + 24} textAnchor="middle" fontSize="13" fill={INK}>{shortDate(date)}</text>
        : null)}
    </svg>
    <div className="macro-legend">
      {Object.keys(series).map(currency => <span key={currency}><i style={{ background: FILLS[currency] }} />{currency}</span>)}
    </div>
  </div>;
}

/* ---------------- Real Yield combo ---------------- */

function RealYieldChart({ points }) {
  const rows = points || [];
  const width = 1422, height = 777, left = 50, right = 1355, top = 50, bottom = 700;
  const leftMax = 8, rightMin = -4, rightMax = 3;
  const pitch = rows.length > 1 ? (right - left) / rows.length : 0;
  const barW = Math.max(14, Math.min(21, pitch * 0.68));
  const x = index => left + pitch * (index + 0.5);
  const yLeft = value => bottom - value / leftMax * (bottom - top);
  const yRight = value => bottom - (value - rightMin) / (rightMax - rightMin) * (bottom - top);
  const labelEvery = Math.max(1, Math.ceil(rows.length / 25));
  const path = key => rows
    .map((row, index) => row[key] == null ? null : `${index === 0 ? 'M' : 'L'}${x(index)},${yLeft(row[key])}`)
    .filter(Boolean).join(' ');
  return <div className="macro-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Real yield history">
      <rect x={left} y={top} width={right - left} height={bottom - top} fill="#2e2d33" />
      {[0, 1, 2, 3, 4, 5, 6, 7, 8].map(value => <g key={`l${value}`}>
        <line x1={left} y1={yLeft(value)} x2={right} y2={yLeft(value)} stroke={GRID} strokeWidth="1" />
        <text x={left - 12} y={yLeft(value) + 6} textAnchor="end" fontSize="16" fill={INK}>{value}%</text>
      </g>)}
      {[-4, -3, -2, -1, 0, 1, 2, 3].map(value => <text key={`r${value}`} x={right + 14}
        y={yRight(value) + 6} fontSize="16" fill={INK}>{value}%</text>)}
      {rows.map((row, index) => {
        if (row.real_yield == null) return null;
        const zero = yRight(0);
        const valueY = yRight(row.real_yield);
        return <rect key={row.period} x={x(index) - barW / 2} y={Math.min(zero, valueY)}
          width={barW} height={Math.max(1, Math.abs(zero - valueY))} fill="#ffb300" opacity="0.9" />;
      })}
      <path d={path('interest_rate')} fill="none" stroke="#1976d2" strokeWidth="3" />
      <path d={path('cpi_yoy')} fill="none" stroke="#b71c1c" strokeWidth="3" />
      {rows.map((row, index) => index % labelEvery === 0
        ? <text key={row.period} x={x(index)} y={bottom + 26} textAnchor="end" fontSize="13" fill={INK}
            transform={`rotate(-30 ${x(index)} ${bottom + 26})`}>{row.label}</text>
        : null)}
    </svg>
    <div className="macro-legend">
      <span><i style={{ background: '#1976d2' }} />Interest rate</span>
      <span><i style={{ background: '#b71c1c' }} />CPI YoY</span>
      <span><i style={{ background: '#ffb300' }} />Real Yield</span>
    </div>
  </div>;
}

/* ---------------- tables ---------------- */

function MacroTable({ columns, rows, empty = 'No data', compact }) {
  return <div className={`macro-table-wrap ${compact ? 'compact' : ''}`}>
    <table className="macro-table">
      <thead><tr>{columns.map(column => <th key={column.key} className={column.align || ''}>{column.label}</th>)}</tr></thead>
      <tbody>
        {rows.length ? rows.map((row, index) => <tr key={row.__key || index}>
          {columns.map(column => <td key={column.key} className={column.align || ''}>
            {column.render ? column.render(row) : row[column.key] ?? '—'}
          </td>)}
        </tr>) : <tr><td colSpan={columns.length} className="macro-empty">{empty}</td></tr>}
      </tbody>
    </table>
  </div>;
}

/* ---------------- Eco Strength ---------------- */

const INDICATOR_SHORT = { gdp: 'GDP', unemployment: 'Unemployment', interest_rate: 'Rate', cpi: 'CPI' };

function ReconciliationNote({ data }) {
  const rows = data.rows || [];
  const differing = rows.filter(row => row.level_divergences?.length);
  if (!differing.length) return null;
  const details = differing.map(row => `${row.currency} (${row.level_divergences
    .map(item => `${INDICATOR_SHORT[item.indicator]} ${item.live} vs ${item.reference}`)
    .join(', ')}) — ${row.reference_delta > 0 ? '+' : ''}${row.reference_delta} pts vs snapshot`);
  const basis = data.reconciliation?.basis?.CAD;
  return <p className="macro-card-note macro-recon">
    <strong>Snapshot reconciliation:</strong> {details.join('; ')}.{basis ? ` CAD: ${basis}` : ''}
  </p>;
}

export function EcoStrengthPage({ data }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Eco Strength…</div></div>;
  const rows = data.rows || [];
  const fundamental = (data.fundamental || []).slice(0, 20);
  const longTerm = data.long_term_reference || [];
  return <MacroShell
    title={data.title}
    description={data.description}
    chips={<>
      <Chip>{data.coverage?.currencies || 0} currencies</Chip>
      <Chip>{data.coverage?.live_points ? `${data.coverage.live_points} live point${data.coverage.live_points === 1 ? '' : 's'}` : 'reference history'}</Chip>
      <Chip>snapshot {stamp(data.snapshot)}</Chip>
    </>}
    note={data.method_note}
  >
    <MacroLineChart history={data.history} />
    <section className="macro-card">
      <h2>Long-term score — reference capture</h2>
      <p className="macro-card-note">{data.long_term_note}</p>
      <MacroTable compact columns={[
        { key: 'currency', label: 'Currency' },
        { key: 'bias', label: 'Bias' },
        { key: 'total', label: 'Total Score', align: 'num' },
        { key: 'gdp', label: 'GDP Score', align: 'num' },
        { key: 'unemployment', label: 'Unemployment Score', align: 'num' },
        { key: 'cpi', label: 'CPI Score', align: 'num' },
        { key: 'interest', label: 'InterestRate Score', align: 'num' },
      ]} rows={longTerm} />
    </section>
    <section className="macro-card">
      <h2>Fundamental strength — top 20 of {data.fundamental_total_rows}</h2>
      <MacroTable columns={[
        { key: 'currency', label: 'Currency' },
        { key: 'indicator', label: 'Indicator' },
        { key: 'actual', label: 'Actual', align: 'num', render: row => pct(row.actual) },
        { key: 'score', label: 'Fundamental Strength Score', align: 'num' },
      ]} rows={fundamental} />
    </section>
    <div className="macro-grid-2">
      <section className="macro-card">
        <h2>Latest readings</h2>
        <MacroTable compact columns={[
          { key: 'currency', label: 'Currency' },
          { key: 'bias', label: 'Bias' },
          { key: 'total', label: 'Total Score', align: 'num' },
          { key: 'reference_total', label: 'Snapshot', align: 'num' },
          { key: 'reference_delta', label: 'Δ snap', align: 'num', render: row => signed(row.reference_delta, 0) },
          { key: 'gdp', label: 'GDP Growth', align: 'num', render: row => pct(row.levels?.gdp) },
          { key: 'unemployment', label: 'Unemployment', align: 'num', render: row => pct(row.levels?.unemployment) },
          { key: 'interest_rate', label: 'Interest Rate', align: 'num', render: row => pct(row.levels?.interest_rate) },
          { key: 'cpi', label: 'CPI YoY', align: 'num', render: row => pct(row.levels?.cpi) },
          { key: 'real_yield', label: 'Real Yield', align: 'num', render: row => pct(row.real_yield) },
        ]} rows={rows} />
        <ReconciliationNote data={data} />
      </section>
      <section className="macro-card">
        <h2>Relative strength</h2>
        <MacroTable compact columns={[
          { key: 'currency', label: 'Currency' },
          { key: 'bias', label: 'Bias' },
          { key: 'total', label: 'Score', align: 'num' },
          { key: 'delta', label: 'Δ', align: 'num', render: row => signed(row.delta, 0) },
          { key: 'gdp_score', label: 'GDP', align: 'num', render: row => row.scores?.gdp },
          { key: 'unemployment_score', label: 'Unemp.', align: 'num', render: row => row.scores?.unemployment },
          { key: 'interest_rate_score', label: 'Rate', align: 'num', render: row => row.scores?.interest_rate },
          { key: 'cpi_score', label: 'CPI', align: 'num', render: row => row.scores?.cpi },
        ]} rows={rows} />
      </section>
    </div>
    <p className="macro-source">Source: {data.source} · retrieved {stamp(data.retrieved_at)}</p>
  </MacroShell>;
}

/* ---------------- Eco Surprise ---------------- */

export function EcoSurprisePage({ data }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Eco Surprise…</div></div>;
  const gauges = data.gauges || [];
  return <MacroShell
    title={data.title}
    description={data.description}
    chips={<>
      <Chip>{data.window_days}-day window</Chip>
      <Chip>{data.coverage?.live_gauges || 0} live · {data.coverage?.reference_gauges || 0} snapshot</Chip>
      <Chip>snapshot {stamp(data.snapshot)}</Chip>
    </>}
    note={data.method_note}
  >
    <div className="macro-gauge-grid">
      {gauges.map(gauge => <Gauge key={gauge.label} label={gauge.label} value={gauge.value}
        printed={gauge.printed} source={gauge.source}
        footnote={gauge.releases
          ? `${gauge.beats}/${gauge.releases} prints = ${pct(gauge.value, 1)}`
          : 'snapshot · weighted index'} />)}
      <Gauge label="AVG" value={data.average?.value} printed={data.average?.printed}
        source={data.average?.source || 'computed'} />
    </div>
    <p className="macro-card-note">{data.global_note}</p>
    <SurpriseChart history={data.history} />
    <section className="macro-card">
      <h2>Latest score</h2>
      <MacroTable columns={[
        { key: 'label', label: 'Currency' },
        { key: 'value', label: 'Score', align: 'num', render: row => pct(row.value) },
        { key: 'beats', label: 'Beats / prints', align: 'num', render: row => row.beats == null ? '—' : `${row.beats}/${row.releases}` },
        { key: 'source', label: 'Source' },
      ]} rows={data.ranking || []} />
    </section>
    <p className="macro-source">Source: {data.source} · retrieved {stamp(data.retrieved_at)}</p>
  </MacroShell>;
}

/* ---------------- Stock Surprise ---------------- */

export function StockSurprisePage({ data }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Stock Surprise…</div></div>;
  return <MacroShell
    title={data.title}
    description={data.source_label}
    chips={<Chip>snapshot {stamp(data.snapshot)}</Chip>}
    note={data.method_note}
  >
    <div className="macro-gauge-grid stock">
      {(data.gauges || []).map(item => <Gauge key={item.symbol} label={item.symbol}
        value={item.value} printed={item.printed} source={item.source} size={234}
        footnote={item.market} />)}
      <Gauge label="AVG" value={data.average?.value} printed={Math.round(data.average?.value)}
        source="reference" size={234} />
    </div>
    <div className="macro-grid-2">
      <section className="macro-card">
        <h2>About this chart</h2>
        <p className="macro-card-note">{data.about}</p>
      </section>
      <section className="macro-card">
        <h2>Average</h2>
        <p className="macro-card-note">{data.average_note}</p>
      </section>
    </div>
    <p className="macro-source">Source: {data.source} · retrieved {stamp(data.retrieved_at)}</p>
  </MacroShell>;
}

/* ---------------- Real Yield History ---------------- */

export function RealYieldHistoryPage({ data, strength }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Real Yield History…</div></div>;
  const usd = (strength?.rows || []).find(row => row.currency === 'USD');
  const usdLongTerm = (strength?.long_term_reference || []).find(row => row.currency === 'USD');
  return <MacroShell
    title={data.title}
    description="Interest rate, CPI YoY and the real yield they imply, monthly."
    chips={<>
      <Chip>{data.complete_months} complete months</Chip>
      <Chip>snapshot {stamp(data.snapshot)}</Chip>
    </>}
    note={data.method_note}
  >
    {usdLongTerm ? <section className="macro-card">
      <h2>Long-term score — USD</h2>
      <MacroTable compact columns={[
        { key: 'currency', label: 'Currency' },
        { key: 'bias', label: 'Bias' },
        { key: 'total', label: 'Total Score', align: 'num' },
        { key: 'gdp', label: 'GDP Score', align: 'num' },
        { key: 'unemployment', label: 'Unemployment Score', align: 'num' },
        { key: 'cpi', label: 'CPI Score', align: 'num' },
        { key: 'interest', label: 'InterestRate Score', align: 'num' },
      ]} rows={[usdLongTerm]} />
    </section> : null}
    {usd ? <section className="macro-card">
      <h2>Latest reading — USD</h2>
      <MacroTable compact columns={[
        { key: 'currency', label: 'Currency' },
        { key: 'bias', label: 'Bias' },
        { key: 'total', label: 'Total Score', align: 'num' },
        { key: 'gdp', label: 'GDP Growth', align: 'num', render: row => pct(row.levels?.gdp) },
        { key: 'unemployment', label: 'Unemployment Rate', align: 'num', render: row => pct(row.levels?.unemployment) },
        { key: 'rate', label: 'Interest Rate', align: 'num', render: row => pct(row.levels?.interest_rate) },
        { key: 'cpi', label: 'CPI YoY', align: 'num', render: row => pct(row.levels?.cpi) },
        { key: 'real', label: 'Real Yield', align: 'num', render: row => pct(row.real_yield) },
      ]} rows={[usd]} />
    </section> : null}
    <p className="macro-card-note">Policy rate minus CPI YoY. CPI is keyed by the month it was published, as the reference plots it; its first two labels (Oct/Nov '22) sit one month before the print they show, which is recorded as a divergence.</p>
    <RealYieldChart points={data.points} />
    <section className="macro-card">
      <h2>Monthly readings</h2>
      <MacroTable compact columns={[
        { key: 'label', label: 'Month' },
        { key: 'interest_rate', label: 'Interest rate', align: 'num', render: row => pct(row.interest_rate) },
        { key: 'cpi_yoy', label: 'CPI YoY', align: 'num', render: row => <>{pct(row.cpi_yoy)}{row.cpi_carried_forward ? <em className="macro-carry"> carried</em> : null}</> },
        { key: 'real_yield', label: 'Real Yield', align: 'num', render: row => pct(row.real_yield) },
      ]} rows={data.points || []} />
    </section>
    <p className="macro-source">Source: {data.source} · retrieved {stamp(data.retrieved_at)}</p>
  </MacroShell>;
}

/* ---------------- Carry Trade ---------------- */

export function CarryTradePage({ data }) {
  if (!data) return <div className="macro-page"><div className="macro-loading">Loading Carry Trade Scanner…</div></div>;
  const rows = data.rows || [];
  return <MacroShell
    title={data.title}
    description="Policy-rate differential per pair, the reference's twenty-pair universe."
    chips={<>
      <Chip>{rows.length} pairs</Chip>
      <Chip>{data.status === 'partial' ? '8 live · 2 captured rates' : 'live rates'}</Chip>
      <Chip>snapshot {stamp(data.snapshot)}</Chip>
    </>}
    note={data.method_note}
  >
    <div className="macro-carry-layout">
      <MacroTable columns={[
        { key: 'symbol', label: 'Symbol' },
        { key: 'base_rate', label: 'Base Currency Rate', align: 'num', render: row => pct(row.base_rate) },
        { key: 'quote_rate', label: 'Quote Currency Rate', align: 'num', render: row => pct(row.quote_rate) },
        { key: 'divergence', label: 'Interest Rate Divergence', align: 'num', render: row => `${signed(row.divergence)}%` },
        { key: 'direction', label: 'Carry Direction', render: row => <span className={`macro-direction ${row.direction.toLowerCase()}`}>{row.direction}</span> },
      ]} rows={rows.map((row, index) => ({ ...row, __key: `${row.symbol}-${index}` }))} />
      <aside className="macro-card">
        <h2>Carry Trade Explained</h2>
        <p className="macro-card-note">{data.explained}</p>
        <p className="macro-card-note">{data.broker_note}</p>
        <h3>Policy rates</h3>
        <MacroTable compact columns={[
          { key: 'currency', label: 'Currency' },
          { key: 'rate', label: 'Rate', align: 'num', render: row => pct(row.rate) },
          { key: 'source', label: 'Source', render: row => row.source === 'reference' ? 'snapshot' : 'store' },
        ]} rows={data.rates || []} />
      </aside>
    </div>
    <p className="macro-source">Source: {data.source} · retrieved {stamp(data.retrieved_at)}</p>
  </MacroShell>;
}

/* re-exported for tests that need the reference geometry */
export const MACRO_GEOMETRY = {
  gauge: { canvas: 202, outerR: 77, innerR: 57.75, startDeg: 135, sweepDeg: 270 },
  ecoStrength: { canvas: '1231x589', plot: [52, 50, 1179, 524], axis: [0, 100, 20] },
  ecoSurprise: { canvas: '1403x405', plot: [57, 50, 1354, 346], axis: [0, 120, 20] },
  realYield: { canvas: '1422x777', plot: [50, 50, 1355, 700], left: [0, 8, 1], right: [-4, 3, 1] },
};
