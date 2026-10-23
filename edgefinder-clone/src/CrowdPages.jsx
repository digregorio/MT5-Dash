/* Crowd Sentiment pages — rebuilt from
 *   `pages/Crowd Sentiment/ … Retail Sentiment / Retail Sent. History / AAII …`
 *
 * As with the COT pages, the geometry is transcribed from the snapshots (see
 * `docs/CROWD_SENTIMENT_PARITY_PLAN.md`), not re-invented:
 *
 *   Retail Sentiment   1437x763, names right-aligned at x 113 (18 px), one
 *                      100 % stacked bar per row from x 132 to 1331 (row pitch
 *                      36.26, bar 29 px), the long share labelled at its own
 *                      edge and the short share right-aligned at x 1375, plus
 *                      the 222x782 *Contrarian Signal* stripe at the left
 *                      (red 60 %+, blue 40 %-, grey between).
 *   Retail History     combo 1457x435 — net positioning bars on a 3 px/% scale
 *                      around y 234.8 and the price line on the right axis
 *                      (0.01 per 61.67 px) — over stacked Long/Short bars
 *                      1452x311 with a 0..100 % ladder and labels every other
 *                      session, rotated -30°.
 *   AAII               stacked 1376x725 (Bullish #3f48cc / Neutral #d1d1d1 /
 *                      Bearish #ee6262, 0..100 % every 10) over two line charts
 *                      (Bullish 20..60, Bearish 20..70) with the value printed
 *                      at every point.
 *
 * Data rules: every number comes from the API, which labels each row with its
 * own source (FXSSI live vs the reference capture) and never interpolates a
 * session that has no observation.
 */
const LONG_FILL = '#3f48cc';
const SHORT_FILL = '#ee6262';
const NEUTRAL_FILL = '#d1d1d1';
const INK = '#bdbdbd';
const SIGNAL_FILL = { red: '#e63607', grey: '#767676', blue: '#3f48cc' };

const fmtShare = value => value == null ? '—' : `${Number(value).toFixed(2)}%`;
const trimShare = value => value == null ? '—'
  : `${Number(value).toFixed(2).replace(/\.?0+$/, '')}%`;

const fmtLongDate = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return `${date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })} ${date.getUTCDate()}, ${date.getUTCFullYear()}`;
};

/* AAII's own label prints the whole Monday-to-Sunday range. */
const fmtWeekEnd = value => {
  if (!value) return '—';
  const date = new Date(`${String(value).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  date.setUTCDate(date.getUTCDate() + 6);
  return `${date.toLocaleString('en-US', { month: 'short', timeZone: 'UTC' })} ${date.getUTCDate()}, ${date.getUTCFullYear()}`;
};

const fmtStamp = value => {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', {
    timeZone: 'America/New_York', year: 'numeric', month: 'short', day: 'numeric',
    hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true,
  }).format(date);
};

function CrowdShell({ title, note, filters, children }) {
  return <div className="crowd-page">
    <header className="crowd-top">
      <h1 className="crowd-title">{title}</h1>
      <div className="crowd-filters">{filters}</div>
    </header>
    {note ? <p className="crowd-note">{note}</p> : null}
    {children}
  </div>;
}

/* ---------------- Retail Sentiment ---------------- */

/* The stripe column of the reference canvas: one solid block per row, painted
   red when the crowd is long (fade it), blue when it is short, grey in the
   neutral band. It sits left of the names on the original, which is exactly
   where the 222x782 widget lives. */
/* The two widgets of the reference canvas (222 px stripe + 1437 px chart) are
   composed into one SVG: they are separate Looker widgets there, but they share
   the row pitch, and laying them out in one coordinate system is what keeps the
   stripe aligned with its bar at every width. */
const STRIPE_W = 222;

function ContrarianStripe({ rows, pitch, barH }) {
  return <g aria-label="Contrarian signal">
    <text x="21" y="16" fontSize="15" fill={INK}>Contrarian Signal</text>
    {rows.map((row, index) => <rect key={row.symbol} x="21" y={24 + index * pitch}
      width="180" height={barH} fill={SIGNAL_FILL[row.signal]}>
      <title>{`${row.symbol}: ${row.bias} (${trimShare(row.long_pct)} long)`}</title>
    </rect>)}
  </g>;
}

export function RetailSentimentPage({ data }) {
  if (!data) return <div className="crowd-page"><div className="crowd-loading">Loading retail sentiment…</div></div>;
  if (data.error) {
    return <CrowdShell title="Retail Sentiment">
      <p className="crowd-empty">The retail book could not be read: {data.error}</p>
    </CrowdShell>;
  }
  const rows = data.rows || [];
  const chartW = 1437, height = 763;
  const width = STRIPE_W + chartW;
  const plotX = STRIPE_W + 132, plotW = 1199;
  const pitch = Math.min(36.26, (height - 40) / Math.max(1, rows.length));
  const barH = 29;
  const live = new Set(data.coverage?.live_symbols || []);
  return <CrowdShell
    title={data.title}
    filters={<>
      <span className="crowd-filter">{data.filter}</span>
      <span className="crowd-chip">{data.coverage?.live || 0} live · {data.coverage?.reference || 0} snapshot</span>
    </>}
  >
    <div className="crowd-retail">
      <div className="crowd-retail-chart">
        <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Retail long and short share by instrument">
          <ContrarianStripe rows={rows} pitch={pitch} barH={barH} />
          {rows.map((row, index) => {
            const y = 24 + index * pitch;
            const longW = plotW * (row.long_pct ?? 0) / 100;
            const shortW = plotW * (row.short_pct ?? 0) / 100;
            const longRight = plotX + longW;
            return <g key={row.symbol}>
              <text x={STRIPE_W + 113} y={y + barH * 0.72} fontSize="18" textAnchor="end"
                fill="#ffffff">{row.symbol}</text>
              <rect x={plotX} y={y} width={longW} height={barH} fill={LONG_FILL}>
                <title>{`${row.symbol} long ${fmtShare(row.long_pct)}`}</title>
              </rect>
              <rect x={longRight} y={y} width={shortW} height={barH} fill={SHORT_FILL}>
                <title>{`${row.symbol} short ${fmtShare(row.short_pct)}`}</title>
              </rect>
              <text x={Math.max(longRight - 6, plotX + 6)} y={y + barH * 0.7} fontSize="16"
                textAnchor="end" fill="#ffffff">{trimShare(row.long_pct)}</text>
              <text x={STRIPE_W + 1375} y={y + barH * 0.7} fontSize="16" textAnchor="end"
                fill="#ffffff">{trimShare(row.short_pct)}</text>
              {live.has(row.symbol)
                ? <circle cx={plotX + plotW + 10} cy={y + barH / 2} r="3" fill="#7bd88f">
                    <title>live reading</title>
                  </circle>
                : null}
            </g>;
          })}
        </svg>
      </div>
    </div>
    <div className="crowd-table-note">
      <span className="crowd-table-note-stamp">{data.note_stamp}</span>
      <span>{data.note}</span>
    </div>
    <p className="crowd-source">
      <strong>Source</strong> {data.coverage?.live_source} for {data.coverage?.live || 0} rows ·
      reference snapshot {fmtStamp(data.coverage?.reference_snapshot)} for {data.coverage?.reference || 0}
      {' '}· www.a1trading.com/edgefinder/
    </p>
    <p className="crowd-note">{data.source_note}</p>
    {data.coverage?.unavailable?.length
      ? <p className="crowd-note">
          No approved multi-asset retail feed covers {data.coverage.unavailable.map(item => item.symbol).join(', ')} —
          those rows keep the reference capture and are labelled as such in the tooltip.
        </p>
      : null}
  </CrowdShell>;
}

/* ---------------- Retail Sent. History ---------------- */

const COMBO = { width: 1457, height: 435, left: 68, top: 43, plotW: 1323, plotH: 371, zeroY: 234.8, pxPerPct: 3 };
const STACK = { width: 1452, height: 311, left: 70, top: 40, bottom: 223, plotW: 1322 };

function RetailHistoryCombo({ points }) {
  const priced = points.filter(point => point.price != null);
  const netMax = Math.max(10, ...points.map(point => Math.abs(point.net_pct ?? 0)));
  const netTop = COMBO.zeroY - netMax * COMBO.pxPerPct;
  const netBottom = COMBO.zeroY + netMax * COMBO.pxPerPct;
  const priceValues = priced.map(point => point.price);
  const priceMin = priceValues.length ? Math.min(...priceValues) : 0;
  const priceMax = priceValues.length ? Math.max(...priceValues) : 1;
  const priceSpan = priceMax - priceMin || 1;
  const priceY = value => COMBO.top + 15 + (1 - (value - priceMin) / priceSpan) * (COMBO.plotH - 30);
  const band = COMBO.plotW / Math.max(1, points.length);
  const barW = Math.max(4, band * 0.78);
  const netTicks = [];
  for (let value = Math.ceil(-netMax / 10) * 10; value <= netMax; value += 10) netTicks.push(value);
  const priceTicks = [priceMin, priceMin + priceSpan / 2, priceMax];
  const line = priced.map((point, index) => {
    const realIndex = points.indexOf(point);
    return `${index === 0 ? 'M' : 'L'}${(COMBO.left + band * realIndex + band / 2).toFixed(2)},${priceY(point.price).toFixed(2)}`;
  }).join('');
  return <svg viewBox={`0 0 ${COMBO.width} ${COMBO.height}`} role="img"
    aria-label="Net retail positioning against price">
    <path d={`M68,25L100,25`} fill="none" stroke="#ffffff" strokeWidth="5" />
    <text x="106" y="30.6" fontSize="16" fill={INK}>Price</text>
    <rect x="168" y="17" width="32" height="16" fill="#1976d2" />
    <text x="206" y="30.6" fontSize="16" fill={INK}>Net Retail Positioning(Long%-Short%)</text>
    {netTicks.map(value => <g key={value}>
      <line x1={COMBO.left} x2={COMBO.left + COMBO.plotW}
        y1={COMBO.zeroY - value * COMBO.pxPerPct} y2={COMBO.zeroY - value * COMBO.pxPerPct}
        stroke="#3f3d45" strokeWidth="1" />
      <text x={COMBO.left - 15} y={COMBO.zeroY - value * COMBO.pxPerPct + 6} fontSize="18"
        textAnchor="end" fill={INK}>{`${value}%`}</text>
    </g>)}
    {priceTicks.map((value, index) => <text key={index} x={COMBO.left + COMBO.plotW + 5}
      y={priceY(value) + 6} fontSize="18" fill={INK}>{value.toFixed(4)}</text>)}
    <line x1={COMBO.left} x2={COMBO.left + COMBO.plotW} y1={COMBO.zeroY} y2={COMBO.zeroY}
      stroke="#bdbdbd" strokeWidth="1" />
    {points.map((point, index) => {
      const value = point.net_pct ?? 0;
      const top = value >= 0 ? COMBO.zeroY - value * COMBO.pxPerPct : COMBO.zeroY;
      const height = Math.max(1, Math.abs(value) * COMBO.pxPerPct);
      return <rect key={point.date} x={COMBO.left + band * index + (band - barW) / 2} y={top}
        width={barW} height={Math.min(height, netBottom - COMBO.zeroY)}
        fill="#1976d2">
        <title>{`${fmtLongDate(point.date)} · net ${fmtShare(value)}`}</title>
      </rect>;
    })}
    {line ? <path d={line} fill="none" stroke="#ffffff" strokeWidth="5" /> : null}
    <title>{`net range ${netTop.toFixed(0)}..${netBottom.toFixed(0)}`}</title>
  </svg>;
}

function RetailHistoryStack({ points }) {
  const band = STACK.plotW / Math.max(1, points.length);
  const barW = Math.max(4, band * 0.8);
  const height = STACK.bottom - STACK.top;
  const labelStep = Math.max(1, Math.ceil(points.length / 22));
  return <svg viewBox={`0 0 ${STACK.width} ${STACK.height}`} role="img"
    aria-label="Retail long and short share per session">
    <rect x="70" y="16" width="30" height="15" fill="#0088ff" />
    <text x="106" y="28.75" fontSize="15" fill={INK}>RetailSentiment Long</text>
    <rect x="273" y="16" width="30" height="15" fill={SHORT_FILL} />
    <text x="309" y="28.75" fontSize="15" fill={INK}>RetailSentiment Short</text>
    {[0, 20, 40, 60, 80, 100].map(value => <g key={value}>
      <text x="57" y={STACK.bottom - (value / 100) * height + 6} fontSize="18"
        textAnchor="end" fill={INK}>{`${value}%`}</text>
    </g>)}
    {points.map((point, index) => {
      const longH = (point.long_pct ?? 0) / 100 * height;
      const shortH = height - longH;
      const x = STACK.left + band * index + (band - barW) / 2;
      return <g key={point.date}>
        <rect x={x} y={STACK.bottom - longH} width={barW} height={longH} fill="#0088ff">
          <title>{`${fmtLongDate(point.date)} long ${fmtShare(point.long_pct)}`}</title>
        </rect>
        <rect x={x} y={STACK.top} width={barW} height={shortH} fill={SHORT_FILL}>
          <title>{`${fmtLongDate(point.date)} short ${fmtShare(point.short_pct)}`}</title>
        </rect>
        {index % labelStep === 0
          ? <text x={x + barW / 2} y="247" fontSize="18" textAnchor="end" fill={INK}
              transform={`rotate(-30 ${x + barW / 2} 247)`}>{fmtLongDate(point.date)}</text>
          : null}
      </g>;
    })}
  </svg>;
}

export function RetailHistoryPage({ data, onSelect }) {
  if (!data) return <div className="crowd-page"><div className="crowd-loading">Loading retail history…</div></div>;
  if (data.error) {
    return <CrowdShell title="Historical Retail Sentiment">
      <p className="crowd-empty">No retail history for {data.symbol || 'this instrument'}: {data.error}</p>
    </CrowdShell>;
  }
  const points = data.points || [];
  const symbols = data.symbols || ['EURUSD'];
  const first = points[0]?.date, last = points.at(-1)?.date;
  return <CrowdShell
    title={data.title}
    filters={<>
      <span className="crowd-filter">{first ? `${fmtLongDate(first)} – ${fmtLongDate(last)}` : 'No sessions'}</span>
      <label className="crowd-picker">
        <select value={data.symbol} onChange={event => onSelect?.(event.target.value)} aria-label="Asset">
          {symbols.map(symbol => <option key={symbol} value={symbol}>{symbol}</option>)}
        </select>
      </label>
    </>}
  >
    {points.length === 0
      ? <p className="crowd-empty">No observation collected yet for {data.symbol}.</p>
      : <>
        <div className="crowd-chart"><RetailHistoryCombo points={points} /></div>
        <div className="crowd-chart"><RetailHistoryStack points={points} /></div>
      </>}
    <p className="crowd-source">
      <strong>Source</strong> {data.coverage?.live_sessions || 0} live sessions ·{' '}
      {data.coverage?.reference_sessions || 0} from the reference capture
      {data.seeded_from ? ` (${fmtStamp(data.seeded_from)})` : ''} · www.a1trading.com/edgefinder/
    </p>
    <p className="crowd-note">{data.source_note}</p>
  </CrowdShell>;
}

/* ---------------- AAII Sentiment ---------------- */

function AaiiStacked({ data }) {
  const width = 1376, height = 725;
  const plot = { left: 56, right: 1320, top: 62, bottom: 644 };
  const plotW = plot.right - plot.left;
  const plotH = plot.bottom - plot.top;
  const band = plotW / Math.max(1, data.weeks.length);
  const barW = Math.min(70, band * 0.9);
  return <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="AAII survey shares per week">
    <rect x="63" y="20" width="48" height="24" fill={LONG_FILL} />
    <text x="120" y="40.4" fontSize="24" fill={INK}>Bullish</text>
    <rect x="230" y="20" width="48" height="24" fill={NEUTRAL_FILL} />
    <text x="287" y="40.4" fontSize="24" fill={INK}>Neutral</text>
    <rect x="403" y="20" width="48" height="24" fill={SHORT_FILL} />
    <text x="460" y="40.4" fontSize="24" fill={INK}>Bearish</text>
    {[0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100].map(value => (
      <text key={value} x="55.5" y={plot.bottom - (value / 100) * plotH + 6} fontSize="20"
        textAnchor="end" fill={INK}>{`${value}%`}</text>
    ))}
    {data.weeks.map((week, index) => {
      const x = plot.left + band * index + (band - barW) / 2;
      const bullH = (week.bullish / 100) * plotH;
      const neutralH = (week.neutral / 100) * plotH;
      const bearH = (week.bearish / 100) * plotH;
      const neutralY = plot.bottom - bullH - neutralH;
      return <g key={week.week_start}>
        <rect x={x} y={plot.bottom - bullH} width={barW} height={bullH} fill={LONG_FILL}>
          <title>{`${fmtLongDate(week.week_start)} bullish ${fmtShare(week.bullish)}`}</title>
        </rect>
        <rect x={x} y={neutralY} width={barW} height={neutralH} fill={NEUTRAL_FILL}>
          <title>{`${fmtLongDate(week.week_start)} neutral ${fmtShare(week.neutral)}`}</title>
        </rect>
        <rect x={x} y={neutralY - bearH} width={barW} height={bearH} fill={SHORT_FILL}>
          <title>{`${fmtLongDate(week.week_start)} bearish ${fmtShare(week.bearish)}`}</title>
        </rect>
        <text x={x + barW / 2} y={plot.bottom - bullH / 2 + 7} fontSize="20" textAnchor="middle"
          fill="#ffffff">{trimShare(week.bullish)}</text>
        <text x={x + barW / 2} y="656" fontSize="20" textAnchor="end" fill={INK}
          transform={`rotate(-30 ${x + barW / 2} 656)`}>{`${fmtLongDate(week.week_start)}…`}</text>
      </g>;
    })}
  </svg>;
}

function AaiiLine({ weeks, keyName, colour, title, min, max, height }) {
  const width = 1376;
  const plot = { left: 104, right: 1313, top: 46, bottom: height - 100 };
  const plotW = plot.right - plot.left;
  const plotH = plot.bottom - plot.top;
  const band = plotW / Math.max(1, weeks.length);
  const y = value => plot.bottom - ((value - min) / (max - min)) * plotH;
  const ticks = [];
  for (let value = min; value <= max; value += 10) ticks.push(value);
  const line = weeks.map((week, index) => {
    const x = plot.left + band * index;
    return `${index === 0 ? 'M' : 'L'}${x.toFixed(2)},${y(week[keyName]).toFixed(2)}`;
  }).join('');
  return <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={title}>
    <path d="M63,22.5L93,22.5" fill="none" stroke={colour} strokeWidth="5" />
    <text x="99" y="27.75" fontSize="15" fill={INK}>{title}</text>
    {ticks.map(value => <text key={value} x="51" y={y(value) + 6} fontSize="12"
      textAnchor="end" fill={INK}>{`${value}%`}</text>)}
    <path d={line} fill="none" stroke={colour} strokeWidth="5" />
    {weeks.map((week, index) => {
      const x = plot.left + band * index;
      return <g key={week.week_start}>
        <text x={x} y={y(week[keyName]) - 8} fontSize="15" textAnchor="middle"
          fill={colour}>{trimShare(week[keyName])}</text>
        <text x={x} y={plot.bottom + 30} fontSize="12" textAnchor="end" fill={INK}
          transform={`rotate(-30 ${x} ${plot.bottom + 30})`}>
          {`${fmtLongDate(week.week_start)} to ${fmtWeekEnd(week.week_start)}`}
        </text>
      </g>;
    })}
  </svg>;
}

export function AaiiSentimentPage({ data }) {
  if (!data) return <div className="crowd-page"><div className="crowd-loading">Loading the AAII survey…</div></div>;
  if (data.error) {
    return <CrowdShell title="AAII Investor Sentiment Survey">
      <p className="crowd-empty">The AAII survey could not be read: {data.error}</p>
    </CrowdShell>;
  }
  const current = data.current;
  return <CrowdShell
    title={data.title}
    filters={current ? <span className="crowd-filter">
      Week ending {fmtLongDate(current.week_ending)}
    </span> : null}
  >
    <div className="crowd-kpis">
      {[['bullish', 'Bullish', LONG_FILL], ['neutral', 'Neutral', NEUTRAL_FILL], ['bearish', 'Bearish', SHORT_FILL]]
        .map(([key, label, colour]) => <div className="crowd-kpi" key={key}>
          <span className="crowd-kpi-label">{label}</span>
          <strong style={{ color: colour }}>{trimShare(current?.[key] ?? data.weeks.at(-1)?.[key])}</strong>
          <span className="crowd-kpi-avg">Avg {trimShare(data.averages?.[key])}</span>
        </div>)}
      {current?.spread != null
        ? <div className="crowd-kpi">
            <span className="crowd-kpi-label">Bull–Bear spread</span>
            <strong>{`${current.spread > 0 ? '+' : ''}${current.spread.toFixed(1)} pp`}</strong>
          </div>
        : null}
    </div>
    <div className="crowd-chart"><AaiiStacked data={data} /></div>
    <div className="crowd-chart">
      <AaiiLine weeks={data.weeks} keyName="bullish" colour="#1976d2" title="Bullish Sentiment"
        min={20} max={60} height={390} />
    </div>
    <div className="crowd-chart">
      <AaiiLine weeks={data.weeks} keyName="bearish" colour={SHORT_FILL} title="Bearish Sentiment"
        min={20} max={70} height={426} />
    </div>
    <p className="crowd-source">
      <strong>Source</strong> {data.source} · {data.weeks.length} weeks ·{' '}
      {fmtStamp(data.retrieved_at)} · www.a1trading.com/edgefinder/
    </p>
    <p className="crowd-note">{data.description}</p>
    <p className="crowd-note">{data.method_note}</p>
  </CrowdShell>;
}

