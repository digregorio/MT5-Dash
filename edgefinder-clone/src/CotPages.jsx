/* Reference COT pages — 1:1 replicas of
 *   `pages/ … Latest COT Report / COT Data History / COT Trends / COT Velocity …`
 *
 * All four are views of the same CFTC dataset, so they share one canvas
 * language (reverse-engineered from the snapshots):
 *   canvas #2e2d33 · header row #4b4952 · text #bdbdbd · white-on-fill #f9f9f9
 *   bullish/blue rgb(63,72,204) · bearish/red rgb(238,98,98) · Roboto, 18px
 * The four pages carry the reference's own widgets: the eleven-column board,
 * three velocity panels (weekly / monthly / quarterly), the "Long % over time"
 * multi-series trend chart, and the per-contract history chart with its
 * Last Update / Next update pair.
 *
 * Cell shading is the reference's rule, not an invention. Each column carries a
 * `tone` from the API and the same formula the reference's Looker canvas uses:
 *   sign-net-pct    blue/red by sign,      alpha = min(1, |v| / 5)
 *   blue-relative   blue,  alpha = 0.04 + 0.96 · v / column max
 *   red-relative    red,   alpha = 0.04 + 0.96 · v / column max
 *   blue-minmax     blue,  alpha = 0.04 + 0.96 · (v − min) / (max − min)
 *   red-minmax      red,   same ramp
 *   blue-absolute   blue,  alpha = min(1, |v| / scale_max)
 *   sign-solid      full blue/red by sign
 * Verified against the reference board: e.g. Gold Long % 88.95 → alpha 1.000,
 * NZD Net % Change 8.26 → solid, DOW Net % Change 2.50 → 0.500.
 */
import { useMemo } from 'react';

const BLUE = '63,72,204';
const RED = '238,98,98';

const fmtInt = value => value == null ? '—'
  : Number(value).toLocaleString('en-US', { maximumFractionDigits: 0 });
/* The reference prints `8.26%`, `2.5%`, `0.1%` — two decimals at most and no
   trailing zeros, so `Number.toLocaleString`'s fixed width would be wrong. */
const trimNum = value => {
  const fixed = Number(value).toFixed(2);
  return fixed.replace(/\.?0+$/, '') || '0';
};
const fmtPct = value => value == null ? '—' : `${value > 0 ? '+' : ''}${trimNum(value)}%`;
const fmtShare = value => value == null ? '—' : `${trimNum(value)}%`;
/* History table: the print always shows two decimals (4.00%, -0.50%, 36.9→36.90). */
const fmtFixed2 = value => value == null ? '—' : `${value > 0 ? '+' : ''}${Number(value).toFixed(2)}%`;
const fmtCompact = value => {
  if (value == null) return '—';
  const abs = Math.abs(value);
  if (abs >= 1_000_000) return `${(value / 1_000_000).toFixed(abs >= 10_000_000 ? 0 : 1)}M`;
  if (abs >= 1_000) return `${Math.round(value / 1_000)}K`;
  return fmtInt(value);
};

/* `2026-09-04 4:12:24` — the reference prints the report timestamp this way:
   ISO date, space, h:m:s with no zero padding on the hour. */
const fmtStamp = value => {
  if (!value) return '—';
  const date = new Date(`${value.length <= 10 ? `${value}T00:00:00Z` : value}`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}-${String(date.getUTCDate()).padStart(2, '0')} `
    + `${date.getUTCHours()}:${String(date.getUTCMinutes()).padStart(2, '0')}:${String(date.getUTCSeconds()).padStart(2, '0')}`;
};

const fmtDay = value => value ? value.slice(5).replace('-', '/') : '—';
const netTone = value => value == null ? 'cot-zero' : value > 0 ? 'cot-pos' : value < 0 ? 'cot-neg' : 'cot-zero';

/* `Sep 11, 2026` — the COT Data History table's Date cell format. */
const fmtTableDate = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).length <= 10 ? `${value}T00:00:00Z` : value}`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })} ${date.getUTCDate()}, ${date.getUTCFullYear()}`;
};

/* `105:46:39` — hours:minutes:seconds until the CFTC's next publication. */
const fmtCountdown = hours => {
  if (hours == null) return '—';
  const total = Math.max(0, Math.round(hours * 3600));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
};

const alphaOf = (value, tone, scale) => {
  if (value == null) return 0;
  const abs = Math.abs(value);
  switch (tone) {
    /* `sign-pct5` is the API's name for the ±5% scale the Symbol and Net %
       Change cells share; `sign-net-pct` is accepted too so either spelling
       works. Without this the column fell through to alpha 0 and rendered
       transparent, which is how the bug showed up in the DOM audit. */
    case 'sign-pct5':
    case 'sign-net-pct': return Math.min(1, abs / 5);
    case 'sign-solid': return 1;
    case 'blue-absolute': {
      const max = typeof scale === 'number' ? scale : 1;
      return Math.min(1, abs / max);
    }
    case 'blue-relative':
    case 'red-relative':
    case 'blue-minmax':
    case 'red-minmax': {
      const { max, min } = scale || {};
      if (tone.endsWith('relative')) {
        if (!max) return 0.04;
        return Math.min(1, 0.04 + 0.96 * (abs / max));
      }
      if (max == null || min == null || max === min) return 0.04;
      return Math.min(1, Math.max(0.04, 0.04 + 0.96 * ((value - min) / (max - min))));
    }
    default: return 0;
  }
};

const isRed = (value, tone) => {
  if (value == null) return false;
  if (tone.startsWith('red')) return true;
  if (tone === 'sign-pct5' || tone === 'sign-net-pct' || tone === 'sign-solid') return value < 0;
  return false;
};

/* Column scales come from the column itself: the reference normalizes each
   column against its own max (and min, for the signed Δ columns). */
function columnScales(rows, columns) {
  const scales = {};
  for (const column of columns) {
    const values = rows.map(row => row[column.key]).filter(value => value != null);
    if (!values.length) { scales[column.key] = { max: null, min: null }; continue; }
    scales[column.key] = { max: Math.max(...values), min: Math.min(...values) };
  }
  return scales;
}

function cellValue(row, column) {
  const value = row[column.key];
  if (value == null) return '—';
  if (column.key === 'net_pct_change') return fmtPct(value);
  if (column.unit === '%') return fmtShare(value);
  // The reference prints Open Interest compact (`107K`) but its Δ as a full
  // figure (`18,310`), so the two columns do not share a formatter.
  if (column.key === 'open_interest') return fmtCompact(value);
  return fmtInt(value);
}

function CotShell({ title, data, subtitle, children }) {
  return <div className="cot-page">
    <div className="cot-head">
      <div className="cot-head-main">
        <h1>{title}</h1>
        {subtitle ? <span className="cot-sub">{subtitle}</span> : null}
      </div>
      <div className="cot-stamps">
        <div className="cot-stamp"><span>Last Update</span><strong>{fmtStamp(data?.last_update)}</strong></div>
        <div className="cot-stamp"><span>Next update</span><strong>{fmtCountdown(data?.next_update?.hours_remaining)}</strong></div>
      </div>
    </div>
    {children}
    <div className="cot-foot">
      <span>{data?.source || 'CFTC Commitments of Traders'}</span>
      {data?.report_date ? <span>Report week: {data.report_date}</span> : null}
      <span>Net Position = noncommercial long − short · Long %/Short % are the contract&rsquo;s own shares of reported gross positions.</span>
    </div>
  </div>;
}

/* ---------------- Latest COT Report ---------------- */

export function LatestCotReport({ data }) {
  const rows = data?.rows || [];
  const columns = data?.columns || [];
  const scales = useMemo(() => columnScales(rows, columns), [rows, columns]);
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT board…</div></div>;
  return <CotShell title="Latest COT Report" data={data} subtitle={data.coverage?.live
    ? `${data.coverage.live} of ${data.coverage.contracts} contracts reported`
    : `No contract reported${data.coverage?.reason ? ` (${data.coverage.reason})` : ''}`}>
    <div className="cot-table-wrap">
      <table className="cot-table">
        <thead>
          <tr>{columns.map(column => <th key={column.key}>{column.label}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(row => <tr key={row.symbol}>
            {columns.map(column => {
              const value = row[column.key];
              const tone = column.tone;
              const signTone = tone === 'sign-solid' || tone === 'sign-pct5' || tone === 'sign-net-pct';
              const scale = signTone
                ? (typeof column.scale_max === 'number' ? column.scale_max : null)
                : scales[column.key];
              const alpha = alphaOf(column.key === 'symbol' ? row.net_pct_change : value, tone, scale);
              const red = isRed(column.key === 'symbol' ? row.net_pct_change : value, tone);
              const background = value == null && column.key !== 'symbol' ? 'transparent'
                : alpha >= 0.999 ? `rgb(${red ? RED : BLUE})` : `rgba(${red ? RED : BLUE},${alpha.toFixed(3)})`;
              return <td key={column.key}
                className={`cot-cell ${column.key === 'symbol' ? 'cot-symbol' : ''} ${alpha >= 0.55 ? 'on-fill' : ''}`}
                style={{ background }}
                title={row.status !== 'live' ? (row.missing_reason || 'No report for this contract') : undefined}>
                {column.key === 'symbol' ? row.symbol : cellValue(row, column)}
              </td>;
            })}
          </tr>)}
        </tbody>
      </table>
    </div>
  </CotShell>;
}

/* ---------------- COT Velocity ---------------- */

const velocityTone = value => value == null ? 'cot-zero' : value > 0 ? 'cot-pos' : value < 0 ? 'cot-neg' : 'cot-zero';

function VelocityBars({ panel }) {
  const values = panel.values || [];
  const peak = Math.max(0.0001, ...values.map(item => Math.abs(item.value)));
  return <section className="cot-panel">
    <div className="cot-panel-head">
      <span className="cot-panel-title">{panel.label}</span>
      <span className="cot-panel-note">{values.length} contracts · ordered by change</span>
    </div>
    <div className="cot-bars" style={{ '--bars': values.length }}>
      {values.map(item => <div className="cot-bar-slot" key={item.symbol} title={`${item.symbol}: ${fmtPct(item.value)}`}>
        <span className={`cot-bar-value ${velocityTone(item.value)}`}>{fmtPct(item.value)}</span>
        <div className="cot-bar-track">
          <div className={`cot-bar ${velocityTone(item.value)}`} style={{ height: `${Math.max(1, (Math.abs(item.value) / peak) * 100)}%` }} />
        </div>
        <span className="cot-bar-label">{item.symbol}</span>
      </div>)}
    </div>
  </section>;
}

export function CotVelocityPage({ data }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT velocity…</div></div>;
  return <CotShell title="COT Velocity" data={data} subtitle="Net positioning change · weekly / monthly (4w) / quarterly (13w)">
    <div className="cot-panels">
      {(data.panels || []).map(panel => <VelocityBars key={panel.key} panel={panel} />)}
    </div>
  </CotShell>;
}

/* ---------------- COT Trends ---------------- */

const TREND_SERIES = [
  { color: '#669df6' }, { color: '#f9c74f' }, { color: '#ef6261' }, { color: '#43aa8b' },
  { color: '#b388eb' }, { color: '#f9844a' }, { color: '#90be6d' }, { color: '#9ad1f5' },
];

export function CotTrendsPage({ data, selected, onToggle }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT trends…</div></div>;
  const contracts = (data.contracts || []).filter(contract => contract.points.length);
  const dates = contracts[0]?.points.map(point => point.date) || [];
  const width = 1160, height = 380, padL = 56, padR = 18, padT = 18, padB = 44;
  const values = contracts.flatMap(contract => contract.points.map(point => point.long_pct)).filter(v => v != null);
  const minY = 0, maxY = Math.max(10, Math.ceil(Math.max(...values, 10) / 10) * 10);
  const x = index => padL + (index / Math.max(1, dates.length - 1)) * (width - padL - padR);
  const y = value => height - padB - ((value - minY) / Math.max(0.0001, maxY - minY)) * (height - padT - padB);
  const yTicks = [0, 0.25, 0.5, 0.75, 1].map(t => Math.round((minY + t * (maxY - minY)) / 10) * 10);
  let seriesIndex = -1;
  return <CotShell title="COT Trends (Long % over time)" data={data} subtitle="Noncommercial long share, weekly CFTC reports">
    <div className="cot-legend">
      {(data.available || []).map(name => {
        const on = (data.selected || []).includes(name);
        if (on) seriesIndex += 1;
        return <button key={name}
          className={`cot-legend-chip ${on ? 'on' : ''}`}
          style={on ? { borderColor: TREND_SERIES[seriesIndex % TREND_SERIES.length].color } : undefined}
          onClick={() => onToggle?.(name)}>
          {on ? <i style={{ background: TREND_SERIES[seriesIndex % TREND_SERIES.length].color }} /> : null}{name}
        </button>;
      })}
    </div>
    <div className="cot-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="COT long percentage over time">
        {yTicks.map(tick => <g key={tick}>
          <line x1={padL} x2={width - padR} y1={y(tick)} y2={y(tick)} stroke="#4b4952" strokeWidth="1" strokeDasharray="3 5" />
          <text x={padL - 10} y={y(tick) + 4} textAnchor="end" fontSize="13" fill="#bdbdbd">{tick}%</text>
        </g>)}
        {dates.map((date, index) => (index % 2 === 0 || index === dates.length - 1) ? <text
          key={date} x={x(index)} y={height - padB + 20} textAnchor="middle" fontSize="13" fill="#bdbdbd">{fmtDay(date)}</text> : null)}
        {contracts.map((contract, index) => {
          const points = contract.points
            .map((point, position) => point.long_pct == null ? null : `${x(position)},${y(point.long_pct)}`)
            .filter(Boolean).join(' ');
          const color = TREND_SERIES[index % TREND_SERIES.length].color;
          const last = contract.points.at(-1);
          return <g key={contract.symbol}>
            <polyline points={points} fill="none" stroke={color} strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
            {last?.long_pct != null && <circle cx={x(contract.points.length - 1)} cy={y(last.long_pct)} r="3.5" fill={color} />}
          </g>;
        })}
      </svg>
    </div>
  </CotShell>;
}

/* ---------------- COT Data History ---------------- */

export function CotHistoryPage({ data, onSelect }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT history…</div></div>;
  const points = data.points || [];
  // Reference layout: stacked Long (blue, bottom) / Short (red, top) bars on a
  // contracts axis, with the Long % line (yellow) on its own 0–100% axis.
  const width = 1160, height = 340, padL = 62, padR = 62, padT = 18, padB = 40;
  const plotW = width - padL - padR, plotH = height - padT - padB;
  const maxY = Math.max(1, ...points.map(point => point.long_contracts + point.short_contracts));
  const bandWidth = plotW / Math.max(1, points.length);
  const barWidth = Math.max(2, bandWidth * 0.72);
  const yContracts = value => height - padB - (value / maxY) * plotH;
  const yShare = value => padT + (100 - value) / 100 * plotH;
  const shareLine = points.map((point, index) =>
    `${padL + bandWidth * (index + 0.5)},${yShare(point.long_pct ?? 0)}`).join(' ');
  const latest = points.at(-1);
  const rows = [...points].reverse(); // newest first, like the reference table
  return <CotShell title="COT Data History" data={data} subtitle={`${data.symbol} · ${data.weeks} weekly reports`}>
    <div className="cot-symbol-row">
      <label className="cot-picker">
        <span>Symbol :</span>
        <select value={data.symbol} onChange={event => onSelect?.(event.target.value)}>
          {(data.available || []).map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
      <div className="cot-mini-cards">
        <div className="cot-mini"><span>Noncommercial long</span><strong className="cot-pos">{fmtInt(latest?.long_contracts)}</strong></div>
        <div className="cot-mini"><span>Noncommercial short</span><strong className="cot-neg">{fmtInt(latest?.short_contracts)}</strong></div>
        <div className="cot-mini"><span>Long %</span><strong>{fmtShare(latest?.long_pct)}</strong></div>
        <div className="cot-mini"><span>Open interest</span><strong>{fmtInt(latest?.open_interest)}</strong></div>
      </div>
    </div>
    <div className="cot-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${data.symbol} COT history`}>
        {[0, 0.25, 0.5, 0.75, 1].map(t => <g key={t}>
          <line x1={padL} x2={width - padR} y1={padT + t * plotH} y2={padT + t * plotH}
            stroke="#4b4952" strokeWidth="1" strokeDasharray="3 5" />
          <text x={padL - 10} y={padT + t * plotH + 4} textAnchor="end" fontSize="13" fill="#bdbdbd">{100 - t * 100}%</text>
          <text x={width - padR + 8} y={padT + t * plotH + 4} fontSize="13" fill="#bdbdbd">{fmtCompact(maxY * (1 - t))}</text>
        </g>)}
        {points.map((point, index) => {
          const cx = padL + bandWidth * (index + 0.5);
          const longTop = yContracts(point.long_contracts);
          const shortTop = yContracts(point.long_contracts + point.short_contracts);
          return <g key={point.date}>
            <rect x={cx - barWidth / 2} y={longTop} width={barWidth} height={height - padB - longTop} fill={`rgba(${BLUE},0.85)`} />
            <rect x={cx - barWidth / 2} y={shortTop} width={barWidth} height={longTop - shortTop} fill={`rgba(${RED},0.85)`} />
            {index % Math.max(1, Math.floor(points.length / 12)) === 0 || index === points.length - 1
              ? <text x={cx} y={height - padB + 20} textAnchor="middle" fontSize="12" fill="#bdbdbd">{fmtDay(point.published_date || point.date)}</text>
              : null}
          </g>;
        })}
        <polyline points={shareLine} fill="none" stroke="#ffd400" strokeWidth="2.5" vectorEffect="non-scaling-stroke" />
      </svg>
    </div>
    <div className="cot-series-key">
      <span><i style={{ background: `rgb(${BLUE})` }} />Long Positions</span>
      <span><i style={{ background: `rgb(${RED})` }} />Short Positions</span>
      <span><i style={{ background: '#ffd400' }} />Long %</span>
    </div>
    <div className="cot-table-wrap">
      <table className="cot-table">
        <thead>
          <tr>
            {['Date', 'Net Change %', 'Long Contracts', 'Short Contracts', 'Δ Long Contracts', 'Δ Short Contracts', 'Long %', 'Short %', 'Net Position']
              .map(label => <th key={label}>{label}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map(point => <tr key={point.date}>
            <td className="cot-symbol">{fmtTableDate(point.published_date || point.date)}</td>
            <td className={netTone(point.net_change)}>{fmtFixed2(point.net_change)}</td>
            <td className="cot-pos">{fmtInt(point.long_contracts)}</td>
            <td className="cot-neg">{fmtInt(point.short_contracts)}</td>
            <td className={netTone(point.delta_long)}>{fmtInt(point.delta_long)}</td>
            <td className={netTone(-point.delta_short ?? null)}>{fmtInt(point.delta_short)}</td>
            <td className="cot-pos">{point.long_pct == null ? '—' : `${Number(point.long_pct).toFixed(2)}%`}</td>
            <td className="cot-neg">{point.short_pct == null ? '—' : `${Number(point.short_pct).toFixed(2)}%`}</td>
            <td className={netTone(point.net_position)}>{fmtInt(point.net_position)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  </CotShell>;
}
