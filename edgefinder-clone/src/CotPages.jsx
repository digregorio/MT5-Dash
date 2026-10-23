/* Reference COT pages — rebuilt 1:1 from
 *   `pages/ … Latest COT Report / COT Data History / COT Trends / COT Velocity …`
 *
 * Everything visible here is read off the snapshots (see
 * `docs/COT_PARITY_PLAN.md`): the widget order, the pixel geometry of every
 * chart, the axis ladders, the series colours, the number formats and the two
 * header stamps. The canvas is the reference's own palette — page #2e2d33,
 * table header #4b4952, text #bdbdbd.
 *
 * Data rules:
 *   - every cell comes from the API, which derives it from the CFTC row of the
 *     same contract (never from a sibling);
 *   - "Net % Change" is the movement of the long share in p.p., which is also
 *     the COT Velocity metric (`Weekly/Monthly/Quarterly change`);
 *   - Open Interest prints in whole thousands (`1948K`), Δ Open Interest prints
 *     as an integer (`2,705`) — the reference does not share a formatter.
 *
 * Chart geometry is transcribed from the reference SVGs, not re-invented:
 *   Latest    1571x457, plot 140..1551 x 32..388, 23 bars 49px wide, 100 %
 *             stacked long/short, labels on two alternating rows;
 *   Velocity  3 x 472x774, plot 92..427 x 43..724, 23 horizontal bars 24px
 *             tall, one colour per panel, titles inside the SVG;
 *   Trends    1401x696, plot 73..1361 x 50..617, step lines, legend inside the
 *             SVG, x-axis on publication dates every four days;
 *   History   1494x600, plot 60..1437 x 39..540, stacked long/short bars and a
 *             yellow long-% step line on the same canvas, one 50 % gridline.
 */
import { useMemo } from 'react';

const BLUE = '63,72,204';
const RED = '238,98,98';
const LONG_FILL = '#3f48cc';
const SHORT_FILL = '#ee6262';
const SERIES_LONG_PCT = '#ffff00';

const fmtInt = value => value == null ? '—'
  : Number(value).toLocaleString('en-US', { maximumFractionDigits: 0 });

/* `8.26%`, `2.5%`, `0.1%` — two decimals at most, no trailing zeros. */
const trimNum = value => {
  const fixed = Number(value).toFixed(2);
  return fixed.replace(/\.?0+$/, '') || '0';
};
/* The reference never prints a plus sign: `10.91%`, `0.11%`, `-0.7%`. */
const fmtPct = value => value == null ? '—' : `${trimNum(value)}%`;
const fmtShare = value => value == null ? '—' : `${trimNum(value)}%`;
const fmtFixed2 = value => value == null ? '—' : `${Number(value).toFixed(2)}%`;

/* The board's Open Interest column: whole thousands, rounded, no separator. */
const fmtThousands = value => value == null ? '—' : `${Math.round(Number(value) / 1000)}K`;

/* `2026-10-16 4:10:31` — the header stamp prints the ET wall clock as a
   12-hour time *without* AM/PM (the table row below it prints `4:10:31 PM`). */
const fmtStamp = value => {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true,
  }).formatToParts(date).reduce((acc, part) => ({ ...acc, [part.type]: part.value }), {});
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}:${parts.second}`;
};

/* `Oct 16, 2026, 4:10:31 PM` — the board's own "Last update:" row. */
const fmtTableStamp = value => {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', month: 'short', day: 'numeric', year: 'numeric',
    hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true,
  }).format(date);
};

/* `105:46:39` — hours:minutes:seconds until the next publication. */
const fmtCountdown = hours => {
  if (hours == null) return '—';
  const total = Math.max(0, Math.round(hours * 3600));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
};

/* History rows print `Oct 16, 2026`; the chart prints `10/16/26`. */
const fmtTableDate = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).length <= 10 ? `${value}T00:00:00Z` : value}`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })} ${date.getUTCDate()}, ${date.getUTCFullYear()}`;
};
const fmtAxisDate = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).length <= 10 ? `${value}T00:00:00Z` : value}`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.getUTCMonth() + 1}/${date.getUTCDate()}/${String(date.getUTCFullYear()).slice(2)}`;
};
/* Trends prints `Jul 31` on a continuous date axis. */
const fmtShortDate = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).length <= 10 ? `${value}T00:00:00Z` : value}`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })} ${date.getUTCDate()}`;
};

const netTone = value => value == null ? 'cot-zero' : value > 0 ? 'cot-pos' : value < 0 ? 'cot-neg' : 'cot-zero';

const alphaOf = (value, tone, scale) => {
  if (value == null) return 0;
  const abs = Math.abs(value);
  switch (tone) {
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
  if (column.key === 'open_interest') return fmtThousands(value);
  if (column.unit === '%') return fmtShare(value);
  return fmtInt(value);
}

/* ---------------- shared shell ---------------- */

function StampTable({ data }) {
  return <table className="cot-stamps">
    <thead><tr><th>Last Update</th><th>Next update</th></tr></thead>
    <tbody><tr>
      <td>{fmtStamp(data?.last_update)}</td>
      <td>{fmtCountdown(data?.next_update?.hours_remaining)}</td>
    </tr></tbody>
  </table>;
}

function CotShell({ title, data, filters, children }) {
  return <div className="cot-page">
    <div className="cot-top">
      <h1 className="cot-title">{title || data?.title || ''}</h1>
      <div className="cot-top-right">
        {filters}
        <StampTable data={data} />
      </div>
    </div>
    {children}
  </div>;
}

/* ---------------- Latest COT Report ---------------- */

/* The reference's first chart is a 100 % stacked bar per contract — blue long
   at the bottom, red short on top, both summing to the full 356 px plot. It is
   *not* an absolute-contract bar chart: the tallest bar is always the contract
   whose short book is the largest share (US10T at 71.6 % short). Bars run left
   to right in ascending long-share order (GBP 22.6 % … Gold 86.8 %), and the
   symbols sit on two alternating rows (y 416.5 / 442.5 at 20 px). */
function LongShortChart({ chart }) {
  if (!chart?.rows?.length) return null;
  const width = 1571, height = 457;
  const plotX = 140, plotY = 32, plotW = 1411, plotH = 356;
  const rows = [...chart.rows].sort((a, b) => (a.long_pct ?? 0) - (b.long_pct ?? 0));
  const band = plotW / rows.length;
  const barW = 49;
  return <div className="cot-chart">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Long and short share by symbol">
      <rect x={plotX} y={10} width="32" height="16" fill={LONG_FILL} />
      <text x={plotX + 38} y="23.6" fontSize="16" fill="#bdbdbd">Long</text>
      <rect x={plotX + 100} y={10} width="32" height="16" fill={SHORT_FILL} />
      <text x={plotX + 138} y="23.6" fontSize="16" fill="#bdbdbd">Short</text>
      {rows.map((row, index) => {
        const longShare = row.long_pct ?? (row.long / Math.max(1, row.long + row.short) * 100);
        const shortShare = row.short_pct ?? (100 - longShare);
        const longH = (longShare / 100) * plotH;
        const shortH = (shortShare / 100) * plotH;
        const x = plotX + band * index + (band - barW) / 2;
        const longTop = plotY + plotH - longH;
        const shortTop = longTop - shortH;
        return <g key={row.symbol}>
          <rect x={x} y={longTop} width={barW} height={longH} fill={LONG_FILL}>
            <title>{`${row.symbol} long ${fmtShare(longShare)}`}</title>
          </rect>
          <rect x={x} y={shortTop} width={barW} height={shortH} fill={SHORT_FILL}>
            <title>{`${row.symbol} short ${fmtShare(shortShare)}`}</title>
          </rect>
          <text x={x + barW / 2} y={index % 2 === 0 ? 416.5 : 442.5}
            textAnchor="middle" fontSize="20" fill="#bdbdbd">{row.symbol}</text>
        </g>;
      })}
    </svg>
  </div>;
}

export function LatestCotReport({ data }) {
  const rows = data?.rows || [];
  const columns = data?.columns || [];
  const scales = useMemo(() => columnScales(rows, columns), [rows, columns]);
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT board…</div></div>;
  return <CotShell title={data.title || 'Latest COT Report (Non-Commercial)'} data={data}>
    <LongShortChart chart={data.chart} />
    <div className="cot-table-wrap">
      <table className="cot-table cot-board-table">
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
        <tfoot>
          <tr>
            <td className="cot-stamp-cell" colSpan={columns.length - 1} />
            <td className="cot-stamp-cell">
              <span>Last update:</span> {fmtTableStamp(data.last_update)}
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
    {/* The reference files its disclosure as a footnote under the table. */}
    {data.note ? <p className="cot-note">{data.note}</p> : null}
  </CotShell>;
}

/* ---------------- COT Velocity ---------------- */

/* One panel = one 472x774 SVG. The reference draws everything inside it: the
   32x16 colour chip and title at y 17 / 30.6, the zero line from y 43 to 724,
   the 23 horizontal bars (24 px tall, one colour per panel), the symbol column
   right-aligned at x 87.5, and the percentage ladder on the bottom edge. */
function VelocityPanel({ panel }) {
  const values = panel.values || [];
  if (!values.length) return null;
  const width = 472, height = 774;
  const plotX = 92, plotW = 335, plotTop = 43, plotH = 681;
  const ticks = panel.ticks?.length ? panel.ticks : [-10, -5, 0, 5, 10, 15];
  const min = Math.min(...ticks), max = Math.max(...ticks);
  const scale = value => plotX + ((value - min) / (max - min)) * plotW;
  const zero = scale(0);
  const band = plotH / values.length;
  const barH = 24;
  return <section className="cot-panel">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={panel.label}>
      <rect x={plotX} y="17" width="32" height="16" fill={panel.color} />
      <text x={plotX + 38} y="30.6" fontSize="16" fill="#bdbdbd">{panel.label}</text>
      {values.map((item, index) => {
        const mid = plotTop + band * index + band / 2;
        const end = scale(item.value);
        const left = Math.min(zero, end);
        const barWidth = Math.max(0.6, Math.abs(end - zero));
        return <g key={item.symbol}>
          <text x="87.5" y={mid + 5.6} textAnchor="end" fontSize="16" fill="#bdbdbd">{item.symbol}</text>
          <rect x={left} y={mid - barH / 2} width={barWidth} height={barH} fill={panel.color}>
            <title>{`${item.symbol}: ${fmtPct(item.value)}`}</title>
          </rect>
        </g>;
      })}
      <rect x={zero - 0.5} y={plotTop} width="1" height={plotH} fill="#bdbdbd" />
      {ticks.map(tick => <text key={tick} x={scale(tick)} y="747.6" textAnchor="middle" fontSize="16" fill="#bdbdbd">
        {`${trimNum(tick)}%`}
      </text>)}
    </svg>
  </section>;
}

export function CotVelocityPage({ data }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT velocity…</div></div>;
  return <CotShell title={data.title || 'COT Velocity'} data={data}>
    <div className="cot-panels">
      {(data.panels || []).map(panel => <VelocityPanel key={panel.key} panel={panel} />)}
    </div>
  </CotShell>;
}

/* ---------------- COT Trends ---------------- */

const day = value => new Date(`${String(value).slice(0, 10)}T00:00:00Z`).getTime();

/* The reference's legend is part of the chart SVG: a 40 px line swatch at
   y 29 followed by the contract name at y 36 (font 20). The seven default
   contracts keep the reference's own x positions so the legend never reflows
   when the data refreshes. */
const REFERENCE_LEGEND_X = { Gold: 73, USD: 194, NASDAQ: 312, JPY: 471, EUR: 587, SPX: 704, GBP: 821 };

export function CotTrendsPage({ data, selected, onToggle }) {
  const contracts = (data?.contracts || []).filter(contract => contract.points.length);
  const allDates = useMemo(() => {
    const set = new Set();
    for (const contract of contracts) for (const point of contract.points) set.add(point.published_date || point.date);
    return [...set].sort();
  }, [contracts]);
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT trends…</div></div>;
  const width = 1401, height = 696;
  const padL = 73, padR = 40, padT = 50, plotH = 567;
  const plotW = width - padL - padR;
  const start = allDates.length ? day(allDates[0]) : 0;
  const end = allDates.length ? day(allDates.at(-1)) : 1;
  const spanDays = Math.max(1, Math.round((end - start) / 86_400_000));
  const x = value => padL + ((day(value) - start) / Math.max(1, end - start)) * plotW;
  const y = value => padT + plotH - (value / 100) * plotH;
  const yTicks = [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100];
  const tickStep = Math.max(1, Math.ceil(spanDays / 20));
  const xTicks = [];
  for (let offset = 0; offset <= spanDays; offset += tickStep) {
    xTicks.push(new Date(start + offset * 86_400_000).toISOString().slice(0, 10));
  }
  const available = data.available || [];
  const chosen = selected || data.selected || [];
  // The reference filter lists its seven contracts in this order, which is not
  // the chart legend's order (`docs/COT_PARITY_PLAN.md` §1).
  const filterOrder = ['USD', 'EUR', 'GBP', 'JPY', 'Gold', 'SPX', 'NASDAQ'];
  const filterNames = [
    ...filterOrder.filter(name => chosen.includes(name)),
    ...chosen.filter(name => !filterOrder.includes(name)),
  ];
  // Legend metrics measured on the reference: 40 px swatch, 8 px gap, 20 px text.
  let flowX = padL;
  const legend = contracts.map(contract => {
    const at = REFERENCE_LEGEND_X[contract.symbol] ?? flowX;
    flowX = at + 48 + contract.symbol.length * 11 + 24;
    return { ...contract, legendX: at };
  });
  return <CotShell title={data.title || 'COT Trends (Long % over time)'} data={data}
    filters={<span className="cot-filter-text">Symbol : {filterNames.join(', ')}</span>}>
    <div className="cot-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="COT long percentage over time">
        {legend.map(contract => <g key={contract.symbol}>
          <path d={`M${contract.legendX},29L${contract.legendX + 40},29`} fill="none"
            stroke={contract.color || '#bdbdbd'} strokeWidth="3" />
          <text x={contract.legendX + 48} y="36" fontSize="20" fill="#bdbdbd">{contract.symbol}</text>
        </g>)}
        <rect x={padL} y={padT} width="1" height={plotH} fill="#bdbdbd" />
        <rect x={padL} y={padT + plotH - 1} width={plotW} height="1" fill="#bdbdbd" />
        {yTicks.map(tick => <text key={tick} x={padL - 7.5} y={y(tick) + 7.9}
          textAnchor="end" fontSize="24" fill="#bdbdbd">{`${tick}%`}</text>)}
        {xTicks.map((tick, index) => <text key={tick} x={x(tick)}
          y={index % 2 === 0 ? 649.4 : 680.4} textAnchor="middle" fontSize="24" fill="#bdbdbd">
          {fmtShortDate(tick)}
        </text>)}
        {contracts.map(contract => {
          const points = contract.points;
          const segments = [];
          points.forEach((point, index) => {
            const next = points[index + 1];
            const px = x(point.published_date || point.date);
            const py = y(point.long_pct ?? 0);
            if (next) {
              segments.push(`M${px},${py}L${x(next.published_date || next.date)},${py}`);
              segments.push(`L${x(next.published_date || next.date)},${y(next.long_pct ?? 0)}`);
            }
          });
          return <path key={contract.symbol} d={segments.join('')} fill="none"
            stroke={contract.color || '#bdbdbd'} strokeWidth="3" vectorEffect="non-scaling-stroke" />;
        })}
      </svg>
    </div>
    {/* The clone's selection affordance: the reference has a filter widget for
        the same job, so the chips stay out of the chart canvas. */}
    <div className="cot-contract-picker">
      <span>Contracts:</span>
      {available.map(name => {
        const on = chosen.includes(name);
        return <button key={name} type="button"
          className={`cot-contract-chip ${on ? 'on' : ''}`}
          onClick={() => onToggle?.(name)}>{name}</button>;
      })}
    </div>
  </CotShell>;
}

/* ---------------- COT Data History ---------------- */

export function CotHistoryPage({ data, onSelect }) {
  if (!data) return <div className="cot-page"><div className="cot-loading">Loading COT history…</div></div>;
  const points = data.points || [];
  const width = 1494, height = 600;
  const padL = 60, padR = 57, padT = 39, plotH = 501;
  const plotW = width - padL - padR;
  const axisMax = data.chart?.axis_max_contracts || 10000;
  const contractStep = axisMax / 6;
  const band = plotW / Math.max(1, points.length);
  const barWidth = Math.max(2, Math.min(14, band * 0.8));
  const yContracts = value => padT + plotH - (value / axisMax) * plotH;
  const yShare = value => padT + plotH - (value / 100) * plotH;
  const labelEvery = Math.max(1, Math.ceil(points.length / 27));
  const rows = [...points].reverse(); // newest first, like the reference table
  const latest = points.at(-1);
  const window = data.window || {};
  const shareTicks = data.chart?.share_axis || [0, 25, 50, 75, 100];
  return <CotShell title={data.title || 'COT Data History'} data={data}
    filters={<>
      <span className="cot-filter-text">
        {fmtTableDate(window.filter_start || '2025-04-01')} - {fmtTableDate(window.filter_end || '2026-12-31')}
      </span>
      <label className="cot-picker">
        <span>Symbol :</span>
        <select value={data.symbol} onChange={event => onSelect?.(event.target.value)}>
          {(data.available || []).map(name => <option key={name} value={name}>{name}</option>)}
        </select>
      </label>
    </>}>
    <div className="cot-chart">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${data.symbol} COT history`}>
        <rect x={padL} y="13" width="36" height="18" fill={LONG_FILL} />
        <text x={padL + 43} y="28.3" fontSize="18" fill="#bdbdbd">Long Positions</text>
        <rect x={padL + 191} y="13" width="36" height="18" fill={SHORT_FILL} />
        <text x={padL + 234} y="28.3" fontSize="18" fill="#bdbdbd">Short Positions</text>
        <path d={`M${padL + 386},22L${padL + 422},22`} fill="none" stroke={SERIES_LONG_PCT} strokeWidth="4" />
        <text x={padL + 429} y="28.3" fontSize="18" fill="#bdbdbd">Long %</text>
        {/* The reference draws a single solid gridline at 50 %, not a ladder. */}
        <path d={`M${padL},${yShare(50)}L${width - padR},${yShare(50)}`} fill="none"
          stroke="#bdbdbd" strokeWidth="2" />
        {shareTicks.map(tick => <text key={tick} x={padL - 8} y={yShare(tick) + 5.8}
          textAnchor="end" fontSize="18" fill="#bdbdbd">{`${tick}%`}</text>)}
        {[0, 1, 2, 3, 4, 5, 6].map(index => {
          const value = contractStep * (6 - index);
          return <text key={index} x={width - padR + 12.5} y={padT + (plotH / 6) * index + 6.8}
            fontSize="18" fill="#bdbdbd">
            {value ? fmtThousands(value) : '0'}
          </text>;
        })}
        {points.map((point, index) => {
          const cx = padL + band * (index + 0.5);
          const longTop = yContracts(point.long_contracts);
          const shortTop = yContracts(point.long_contracts + point.short_contracts);
          return <g key={point.date}>
            <rect x={cx - barWidth / 2} y={longTop} width={barWidth} height={padT + plotH - longTop} fill={LONG_FILL}>
              <title>{`${fmtTableDate(point.published_date || point.date)} long ${fmtInt(point.long_contracts)}`}</title>
            </rect>
            <rect x={cx - barWidth / 2} y={shortTop} width={barWidth} height={Math.max(0, longTop - shortTop)} fill={SHORT_FILL}>
              <title>{`${fmtTableDate(point.published_date || point.date)} short ${fmtInt(point.short_contracts)}`}</title>
            </rect>
            {/* Every third report, plus the newest one: the reference's own
                snapshot lands its last label on a multiple of three, the live
                feed (81 reports) does not, so the last date is forced. */}
            {index % labelEvery === 0 || index === points.length - 1
              ? <text x={cx} y="557.5" textAnchor="end" fontSize="18" fill="#bdbdbd">
                {fmtAxisDate(point.published_date || point.date)}
              </text>
              : null}
          </g>;
        })}
        {/* Long % is a step line in the reference, like the Trends chart. */}
        <path fill="none" stroke={SERIES_LONG_PCT} strokeWidth="4" vectorEffect="non-scaling-stroke"
          d={points.map((point, index) => {
            const px = padL + band * (index + 0.5);
            const py = yShare(point.long_pct ?? 0);
            if (index === 0) return `M${px},${py}`;
            const before = points[index - 1];
            return `L${px},${yShare(before.long_pct ?? 0)}L${px},${py}`;
          }).join('')} />
      </svg>
    </div>
    <div className="cot-table-wrap cot-history-scroll">
      <table className="cot-table cot-history-table">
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
            <td className={netTone(point.delta_short == null ? null : -point.delta_short)}>{fmtInt(point.delta_short)}</td>
            <td className="cot-pos">{point.long_pct == null ? '—' : `${Number(point.long_pct).toFixed(2)}%`}</td>
            <td className="cot-neg">{point.short_pct == null ? '—' : `${Number(point.short_pct).toFixed(2)}%`}</td>
            <td className={netTone(point.net_position)}>{fmtInt(point.net_position)}</td>
          </tr>)}
        </tbody>
      </table>
    </div>
  </CotShell>;
}
