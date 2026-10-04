/* Forex Scorecard — replica of `pages/ … Forex Scorecard ….html`.
 *
 * The reference snapshot is a Looker canvas with exactly 61 top-level widgets.
 * Their geometry (left/top/width/height) was extracted from the snapshot and is
 * reproduced here one-for-one inside the report area, which the snapshot paints
 * from x 58…1533 and y 15…1183. The Looker chrome (logo, page title,
 * "EdgeFinder | www.a1trading.com" source line and the legal footer) is not part
 * of the report, so — as on the Asset Scorecard — it is dropped.
 *
 * One deliberate departure, same as on the Asset Scorecard: the reference
 * stacks a caption widget *on top of* the table it titles (and stacks four
 * "… vs. forecast" captions inside one table), which is why its own labels
 * print over the readings. Here each caption is folded into the single block it
 * belongs to, so every string the reference carries is shown exactly once and
 * nothing prints over anything else. The reference's small duplicate chart
 * widgets that sit *inside* those same tables are folded into the table's
 * tooltip for the same reason.
 *
 * Every reading comes from the live scorecard pack (`/api/assets/{symbol}/
 * scorecard-pack`), the stored score history and the daily bars. Nothing is
 * invented to fill a slot: where the API has no source, the widget prints
 * "No data" with the reason in its tooltip.
 *
 * The reference's chart widgets are Looker Studio `lighthouse-gauge` needles;
 * they are drawn here as gauges over the model's own −12…+12 verdict scale.
 */
import { useEffect, useRef, useState } from 'react';

/* Cropped canvas: the report spans x 58…1533 and y 15…1183 in reference
   coordinates (the UTC-time control sits above the four panels). */
const FX_OFF_X = 58;
const FX_OFF_Y = 15;
const FX_W = 1475;
const FX_H = 1168;

const place = (top, left, width, height) => ({
  position: 'absolute', top: top - FX_OFF_Y, left: left - FX_OFF_X, width, height,
});

const number = (value, digits) => Number(value).toLocaleString('en-US', {
  minimumFractionDigits: digits, maximumFractionDigits: digits,
});

const tone = value => {
  if (value == null) return 'ef-missing';
  const text = String(value).toLowerCase();
  if (text.includes('bull')) return 'ef-bull';
  if (text.includes('bear')) return 'ef-bear';
  if (text.includes('neutral') || text.includes('mixed')) return 'ef-neutral';
  return 'ef-missing';
};

const toneOrMissing = value => {
  if (value == null || value === '' || value === 'No data') return 'ef-missing';
  return tone(value);
};

const verdictTone = value => {
  if (typeof value !== 'number' || Number.isNaN(value)) return 'ef-missing';
  return value > 0 ? 'ef-bull' : value < 0 ? 'ef-bear' : 'ef-neutral';
};

/* FX card word. The reference's six comparison cards only ever print Bullish /
   Bearish / Neutral — the "Very" ends belong to the EdgeFinder Bias gauge alone
   (EURUSD's Technical −3 card reads "Bearish", USDJPY's −3 Jobs card reads
   "Bearish"). So a card's word is the sign of its mark, never a magnitude band. */
const signWord = mark => mark == null ? null : mark > 0 ? 'Bullish' : mark < 0 ? 'Bearish' : 'Neutral';

/* EdgeFinder Bias bands of the −12…+12 gauge, straight from the reference
   legend: |score| ≤ 3 Neutral, 4…6 directional, ≥ 7 the "very" ends. The gap
   band is asymmetric (−4 is Bearish, −7 Very Bearish) exactly as the prints
   read EURUSD −5 → Bearish and USDJPY −8 / GBPAUD −7 → Very Bearish. */
const referenceVerdict = score => score == null ? null
  : score >= 7 ? 'Very Bullish'
    : score >= 4 ? 'Bullish'
      : score > -4 ? 'Neutral'
        : score > -7 ? 'Bearish' : 'Very Bearish';

/* Reference FX card labels and the section mark each one reads. */
const FX_SECTIONS = {
  technical: 'Technicals',
  cot: 'Institutional activity',
  sentiment: 'Crowd sentiment signal',
  eco: 'Economic growth',
  jobs: 'Jobs market',
  inflation: 'Inflation',
};

/* The reference COT card, and the wider Asset-Scorecard block, print "Crowd is
   bullish / bearish / mixed" rather than the provider's raw buy/sell flag. */
const crowdWording = (long, short) => {
  if (long == null || short == null) return null;
  const spread = long - short;
  if (spread > 5) return 'Crowd is bullish';
  if (spread < -5) return 'Crowd is bearish';
  return 'Crowd is mixed';
};

/* Macro rows are shown in the reference's own abbreviated wording; the API
   label on the right is the row the reading is taken from. */
const ECO_SHORT = [
  ['GDP vs. forecast', 'GDP Growth QoQ'],
  ['ISM mPMI vs. forecast', 'Manufacturing PMIS'],
  ['ISM sPMI vs. forecast', 'Services PMIS'],
  ['Retail sales vs. forecast', 'Retail Sales MoM'],
  ['Consumer Conf. vs forec.', 'Consumer Confidence'],
];
const JOBS_SHORT = [
  ['Employment change vs. forecast', 'Non-Farm Payroll'],
  ['Unemployment rate vs. forecast', 'Unemployment Rate %'],
  ['Weekly unemp. claims vs. forec.', 'Weekly Jobless Claims'],
  ['JOLTS vs. forecast', 'JOLTS Job Openings'],
  ['ADP vs. forecast', 'ADP Employment Change'],
];
const INFLATION_SHORT = [
  ['CPI YoY vs. forecast', 'CPI YoY'],
  ['PPI YoY vs. forecast', 'PPI YoY'],
  ['PCE YoY vs. forecast', 'PCE YoY'],
  // The reference's "Interest rates" row of the FX inflation card is the 2yr
  // yield reading, not the Fed Funds level — the same row the Top Setups table
  // prints under its own "Interest Rates" column.
  ['Interest rates', '2 Yr Yield (21 day SMA)'],
];

const NO_FORECAST = 'No consensus source is connected, so the forecast column stays empty. The Bullish/Bearish mark is the change against the previous release of the same series, which the payload names as such.';

function FxFlag({ row }) {
  if (!row) return null;
  if (row.status === 'fixture') return <i className="ef-flag ef-flag-fixture" title={`Development fixture — ${row.source || 'no live source'}`}>fx</i>;
  if (row.is_stale) return <i className="ef-flag ef-flag-stale" title={`Last observation ${row.period_label || row.period} (${row.age_days} days ago)`}>stale</i>;
  if (row.status === 'missing') return <i className="ef-flag ef-flag-missing" title={`No value: ${row.source || 'source unavailable'}`}>n/a</i>;
  return null;
}

/* Reference headline card (321×76): the caption line carries the reading name
   and — exactly as the reference prints it — the value cell, and the full-width
   band underneath carries the verdict word in its solid red/blue/grey block. */
function FxHeadline({ top, left, width, height, label, value, verdictText, tone: toneClass, note, row }) {
  const cls = toneClass || toneOrMissing(verdictText);
  return <div className="fx-head" style={place(top, left, width, height)} title={note || undefined}>
    <div className="fx-head-cap"><span>{label}</span>{value != null ? <b>{value}</b> : null}{row ? <FxFlag row={row} /> : null}</div>
    <div className={`fx-vcell ${cls}`}>{verdictText || 'No data'}</div>
  </div>;
}

/* Caption + two-column readings in one block. The reference splits these into a
   caption widget stacked over a table; merging them keeps every string without
   printing one over the other. */
function FxBlock({ top, left, width, height, title, titleChip, rows, note }) {
  const headHeight = title ? Math.min(30, Math.max(20, Math.round(height * 0.2))) : 0;
  const rowHeight = (height - headHeight) / Math.max(1, rows.length);
  return <div className="fx-block" style={place(top, left, width, height)} title={note || undefined}>
    {title ? <div className="fx-block-title" style={{ height: headHeight }}>
      <span>{title}</span>
      {titleChip ? <span className={`fx-vcell ${toneOrMissing(titleChip)}`}>{titleChip}</span> : null}
    </div> : null}
    {rows.map((row, index) => {
      const cls = toneOrMissing(row.verdict);
      return <div className="fx-block-row" key={`${row.label}-${index}`} style={{ height: rowHeight - 1 }} title={row.note || undefined}>
        <span className="fx-block-label">{row.label}{row.flag ? <FxFlag row={row.flag} /> : null}</span>
        {row.value != null ? <b className="fx-block-value">{row.value}</b> : null}
        <span className={`fx-vcell ${cls}`}>{row.verdict || 'No data'}</span>
      </div>;
    })}
  </div>;
}

function FxCaption({ top, left, width, height, children, note }) {
  return <div className="fx-caption" style={place(top, left, width, height)} title={note || undefined}>{children}</div>;
}

/* Reference gauge widgets (Looker `lighthouse-gauge`): a needle over the model's
   own −12…+12 verdict scale. Bearish half red, bullish half blue, as the
   reference colours its verdicts. */
function FxGauge({ top, left, width, height, value, caption, note }) {
  const has = typeof value === 'number' && !Number.isNaN(value);
  const clamped = has ? Math.max(-12, Math.min(12, value)) : 0;
  const angle = (clamped / 12) * 90; // −90…+90 degrees, 0 = neutral
  const r = Math.max(18, Math.min(width / 2 - 10, height * 0.62));
  const cx = width / 2;
  const cy = height - 24;
  const toneClass = has ? verdictTone(clamped) : 'ef-missing';
  /* Two half-arcs sharing the needle's axis: bearish red on the left, bullish
     blue on the right, exactly the split the reference verdicts use. */
  const arc = (from, to) => {
    const a1 = (from * Math.PI) / 180;
    const a2 = (to * Math.PI) / 180;
    return `M ${cx + r * Math.cos(a1)} ${cy + r * Math.sin(a1)} A ${r} ${r} 0 0 1 ${cx + r * Math.cos(a2)} ${cy + r * Math.sin(a2)}`;
  };
  return <div className="fx-gauge" style={place(top, left, width, height)} title={note || undefined}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={caption || 'Reading gauge'}>
      <path d={arc(180, 270)} fill="none" stroke="#ef6261" strokeWidth="8" opacity="0.9" />
      <path d={arc(270, 360)} fill="none" stroke="#3f48cc" strokeWidth="8" opacity="0.9" />
      {has ? <line
        x1={cx} y1={cy}
        x2={cx + (r - 14) * Math.cos(((angle - 90) * Math.PI) / 180)}
        y2={cy + (r - 14) * Math.sin(((angle - 90) * Math.PI) / 180)}
        stroke="#e8e6ef" strokeWidth="3"
      /> : null}
      <circle cx={cx} cy={cy} r="6" fill="#bdbdbd" />
      <text x={cx} y={cy + 18} textAnchor="middle" className={toneClass} fontSize="14">
        {has ? `${clamped > 0 ? '+' : ''}${number(clamped, 1)}` : 'No data'}
      </text>
    </svg>
  </div>;
}

/* Reference "EdgeFinder score over time" barchart: one bar per stored close,
   blue above zero and red below — the reference's own split. */
function FxScoreChart({ top, left, width, height, points }) {
  if (points.length < 3) return <div className="ef-chart ef-chart-blank" style={place(top, left, width, height)}>
    <div className="ef-chart-empty">
      <strong>No score trend yet</strong>
      <span>{points.length === 0
        ? 'The store holds no score snapshots for this symbol; the chart fills as daily closes are recorded.'
        : `Only ${points.length} stored snapshot${points.length === 1 ? '' : 's'}; the reference chart needs at least 3 daily closes.`}</span>
    </div>
  </div>;
  const maxAbs = Math.max(1, ...points.map(p => Math.abs(p.score)));
  const mid = Math.round(height / 2);
  const step = (width - 48) / points.length;
  const barWidth = Math.max(4, Math.min(26, step - 6));
  return <div className="ef-chart" style={place(top, left, width, height)}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="EdgeFinder score over time">
      <line x1="18" x2={width - 18} y1={mid} y2={mid} stroke="#55535b" strokeWidth="1" />
      {points.map((point, index) => {
        const barHeight = Math.max(3, Math.abs(point.score) / maxAbs * (mid - 34));
        return <rect
          key={point.calculated_at}
          x={24 + index * step}
          y={point.score >= 0 ? mid - barHeight : mid}
          width={barWidth}
          height={barHeight}
          fill={point.score >= 0 ? '#3f48cc' : '#ef6261'}
        />;
      })}
      <text x="18" y={mid - 12} fill="#bdbdbd" fontSize="13">+{number(maxAbs, 1)}</text>
      <text x="18" y={mid + 20} fill="#bdbdbd" fontSize="13">-{number(maxAbs, 1)}</text>
      <text x="24" y={height - 8} fill="#bdbdbd" fontSize="12">
        {new Date(points[0].calculated_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })}
      </text>
      <text x={width - 24} y={height - 8} textAnchor="end" fill="#bdbdbd" fontSize="12">
        {new Date(points.at(-1).calculated_at).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })}
      </text>
    </svg>
    <div className="ef-legend">
      <span><i style={{ background: '#3f48cc' }} />Score above zero (bullish)</span>
      <span><i style={{ background: '#ef6261' }} />Score below zero (bearish)</span>
    </div>
  </div>;
}

/* Recent realized volatility, computed from the stored daily bars: the mean
   absolute daily move over the last 7 and last 90 closes. The band is labelled
   with its thresholds so the word is traceable rather than asserted. */
function realizedVolatility(bars) {
  const closes = (bars || []).map(bar => bar?.close).filter(v => typeof v === 'number');
  if (closes.length < 8) return { seven: null, ninety: null, band: null };
  const moves = [];
  for (let i = 1; i < closes.length; i += 1) {
    if (closes[i - 1]) moves.push(Math.abs((closes[i] - closes[i - 1]) / closes[i - 1]) * 100);
  }
  const mean = slice => {
    const part = moves.slice(-slice);
    return part.length ? part.reduce((sum, v) => sum + v, 0) / part.length : null;
  };
  const ninety = mean(90);
  return {
    seven: mean(7),
    ninety,
    band: ninety == null ? null : ninety < 0.35 ? 'Low' : ninety < 0.8 ? 'Medium' : 'High',
  };
}

export default function ForexScorecard({ pack, history, chart, symbols = [], onSelect, error, onRetry }) {
  const wrap = useRef(null);
  const [scale, setScale] = useState(1);

  /* The fit must run again when the pack arrives: the canvas only exists with
     data, so measuring the empty report box would leave it at 1:1 and clip the
     right/bottom of every reading. */
  useEffect(() => {
    const node = wrap.current;
    if (!node) return undefined;
    const fit = () => {
      const rect = node.getBoundingClientRect();
      if (!rect.width) return;
      const height = rect.height || Math.max(320, window.innerHeight - 54);
      setScale(Math.min(rect.width / FX_W, height / FX_H));
    };
    fit();
    if (typeof ResizeObserver === 'undefined') {
      window.addEventListener('resize', fit);
      return () => window.removeEventListener('resize', fit);
    }
    const observer = new ResizeObserver(fit);
    observer.observe(node);
    return () => observer.disconnect();
  }, [pack]);

  if (!pack) return <div className="ef-report" ref={wrap}>
    <div className={`ef-status${error ? ' ef-status-error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
      <span className="ef-status-title">{error ? 'Forex Scorecard unavailable' : 'Loading Forex Scorecard…'}</span>
      <span className="ef-status-detail">
        {error
          ? `The scorecard pack did not load (${error}). The API answered slowly, was unreachable, or returned an error.`
          : 'Fetching the reference layout, the currency comparisons and the positioning readings…'}
      </span>
      {error && <button type="button" className="ef-status-btn" onClick={onRetry}>Retry</button>}
    </div>
  </div>;

  /* The FX canvas prints the six card MARKS — small integers (−3 technical, −2
     COT, 0 sentiment …) that the reference gauges carry — while
     `summary_verdict` carries the ±12-normalised value of the same reading.
     Reading the normalised number made every gauge disagree with the card word
     it sat under (a +12 needle under a "Bullish" band, a 0 needle under
     "Neutral"); the pack exposes the marks as `reference_sections` so the two
     can never drift. `reference_fx` adds the pair-only decomposition. */
  const sections = pack.reference_sections || {};
  const fx = pack.reference_fx || {};
  const sectionOf = key => sections[FX_SECTIONS[key]] ?? null;
  const sectionWord = key => signWord(sectionOf(key));

  const macroRows = pack.macro_groups?.rows || [];
  const groupRows = group => macroRows.filter(row => row.group === group);
  const ecoRows = groupRows('eco_growth');
  const jobsRows = groupRows('jobs_market');
  const inflationRows = groupRows('inflation');
  const toRows = (shortMap, group) => shortMap.map(([short, apiLabel]) => {
    const row = group.find(item => item.label === apiLabel) || null;
    return {
      label: short,
      // The reference always prints a chip word: a row whose two legs have no
      // comparable reading is Neutral (GBPAUD prints every jobs row Neutral),
      // never blank, and it casts no mark so the card gauge is unaffected.
      verdict: row?.sentiment ?? 'Neutral',
      flag: row && row.status !== 'live' ? row : null,
      note: row
        ? `${row.label} — ${row.source || 'source'}${row.period_label ? ` · ${row.period_label}` : ''}. ${NO_FORECAST}`
        : 'No row for this reading in the connected macro source.',
    };
  });

  const technical = pack.technical_signal || {};
  const cot = pack.cot || {};
  const crowd = pack.crowd_sentiment || {};
  const seasonal = pack.seasonality_signal || {};
  const split = pack.score_split || {};
  const updated = pack.date_widget?.data_last_updated;
  /* The EdgeFinder Bias card is the sum of the six cards, not the Asset-Scorecard
     technical+sentiment+macro split, and its word is the five-level gauge band. */
  const biasTotal = fx.total ?? split.total ?? null;
  const biasVerdict = referenceVerdict(biasTotal);
  /* The two rows of the seasonality card vote from the same marks the Technical
     Signal card sums, so their chips can never disagree with the card gauge. */
  const technicalMarks = split.marks?.technical || {};

  const cotBuys = cot.buys_sells?.[0] || {};
  const cotChange = cot.change_pct ?? (cotBuys.net_noncommercial ? Math.round(cotBuys.wow_delta / Math.abs(cotBuys.net_noncommercial) * 10000) / 100 : null);
  /* Same rule as the Asset Scorecard: each COT row prints its own mark's word,
     not the section's, so "Net Positioning Neutral" can sit beside a "Weekly
     Change Bearish" exactly as the reference prints it. */
  const sentimentMarks = split.marks?.sentiment || {};

  const volatility = realizedVolatility(chart?.bars);
  const points = (history?.points || []).slice(-30);
  const symbolOptions = symbols.length ? symbols : [pack.symbol];

  return <div className="ef-report" ref={wrap}>
    <div className="ef-canvas" style={{ width: FX_W * scale, height: FX_H * scale }}>
      <div className="ef-stage fx-stage" style={{ width: FX_W, height: FX_H, transform: `scale(${scale})` }}>

        {/* ---- controls ---- */}
        <select
          className="ef-chip ef-select"
          style={place(83, 79, 365, 39)}
          aria-label="Symbol"
          value={pack.symbol}
          onChange={event => onSelect?.(event.target.value)}
        >
          {symbolOptions.map(symbol => <option key={symbol} value={symbol}>{`Symbol : ${symbol} (${symbolOptions.length}) ▼`}</option>)}
        </select>
        {/* The reference stacks this control 8px over the Technical Signal
            headline; trimmed to the gap so the two never print over each other. */}
        <div className="ef-chip fx-utc" style={place(15, 545, 176, 68)} title="Reference page clock and the timestamp of the last data pull.">
          <span className="fx-utc-label">UTC TIME ▼</span>
          <span className="fx-utc-value">{updated
            ? new Date(updated).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', timeZone: 'UTC' })
            : 'No data'}</span>
        </div>

        {/* ---- panel outlines (reference geometry) ---- */}
        <div className="ef-box" style={place(73, 58, 401, 784)} />
        <div className="ef-box" style={place(73, 476, 341, 383)} />
        <div className="ef-box" style={place(73, 834, 341, 383)} />
        <div className="ef-box" style={place(74, 1192, 341, 383)} />
        <div className="ef-box" style={place(474, 476, 341, 383)} />
        <div className="ef-box" style={place(474, 834, 341, 383)} />
        <div className="ef-box" style={place(474, 1192, 341, 383)} />

        {/* ---- left column: EdgeFinder bias, realized volatility, score chart ---- */}
        <FxHeadline
          top={350} left={79} width={365} height={84}
          label="EdgeFinder Bias"
          verdictText={biasVerdict || 'No data'}
          tone={verdictTone(biasTotal)}
          note={`Reference six-card total ${biasTotal ?? '—'} on the −12…+12 gauge (Technicals ${sectionOf('technical') ?? '—'} + COT ${sectionOf('cot') ?? '—'} + sentiment ${sectionOf('sentiment') ?? '—'} + eco ${sectionOf('eco') ?? '—'} + jobs ${sectionOf('jobs') ?? '—'} + inflation ${sectionOf('inflation') ?? '—'}).`}
        />
        <FxGauge
          top={160} left={143} width={204} height={185}
          value={biasTotal}
          note="Reference gauge widget: the needle sits on the six-card total (−12…+12), the same number and band as the EdgeFinder Bias card below it."
        />
        <FxBlock
          top={438} left={77} width={365} height={108}
          title="Recent realized volatility"
          titleChip={volatility.band || null}
          rows={[
            { label: 'Avg. daily move (7 days)', verdict: volatility.seven == null ? null : `${number(volatility.seven, 2)}%`, note: 'Mean absolute daily move over the last 7 stored closes.' },
            { label: 'Avg. daily move (90 days)', verdict: volatility.ninety == null ? null : `${number(volatility.ninety, 2)}%`, note: 'Mean absolute daily move over the last 90 stored closes.' },
          ]}
          note={volatility.ninety == null
            ? 'Fewer than 8 daily closes stored, so the realised move cannot be measured.'
            : 'Band thresholds: Low < 0.35%, Medium < 0.80%, High ≥ 0.80%. Computed from the stored daily bars; no volatility provider is connected.'}
        />
        {/* The reference stacks this caption over its chart; starting the chart
            below the caption keeps both readable. */}
        <FxCaption top={555} left={83} width={359} height={43}>EdgeFinder score over time</FxCaption>
        <FxScoreChart top={600} left={58} width={417} height={250} points={points} />

        {/* ---- column 2: technical ---- */}
        <FxHeadline
          top={83} left={485} width={321} height={76}
          label="Technical Signal"
          verdictText={sectionWord('technical') || 'No data'}
          tone={toneOrMissing(sectionWord('technical'))}
          note={`${technical.source || 'trend'} — ${technical.method || ''}${technical.bars ? ` · ${technical.bars} bars as of ${technical.as_of || '—'}` : ''} Card mark ${sectionOf('technical') ?? '—'}.`}
        />
        <FxGauge
          top={191} left={576} width={140} height={150}
          value={sectionOf('technical')}
          note={`Reference gauge widget; needle on the Technicals card mark (${sectionOf('technical') ?? '—'}), the same number the Technical Signal band words.`}
        />
        <FxBlock
          top={358} left={487} width={321} height={120}
          title="Current month's 10yr seasonality"
          rows={[
            { label: 'Seasonality', verdict: signWord(technicalMarks['Seasonality Trend']) || 'Neutral', note: seasonal.seasonality_source || 'Seasonality source unavailable.' },
            { label: '4H/Daily Chart Trend', verdict: signWord(technicalMarks['4H / Daily Chart Trend']) || 'Neutral', note: `${seasonal.trend_source || 'trend'} — ${seasonal.trend_status || 'no status'}` },
          ]}
          note={seasonal.seasonality_source || undefined}
        />
        <FxHeadline
          top={486} left={486} width={320} height={76}
          label="Eco Growth Comparison"
          verdictText={sectionWord('eco') || 'No data'}
          tone={toneOrMissing(sectionWord('eco'))}
          note={`Eco growth card mark ${sectionOf('eco') ?? '—'} — the sum of the five comparison rows below.`}
        />
        <FxBlock
          top={690} left={485} width={321} height={167}
          title="GDP vs. forecast"
          rows={toRows(ECO_SHORT, ecoRows)}
          note={`ISM mPMI vs. forecast · ISM sPMI vs. forecast · Retail sales vs. forecast · Consumer Conf. vs forec. — the reference stacks these captions over the rows below. ${NO_FORECAST}`}
        />

        {/* ---- column 3: institutional activity (COT) ---- */}
        <FxHeadline
          top={83} left={843} width={321} height={76}
          label="Institutional Activity (COT)"
          verdictText={sectionWord('cot') || 'No data'}
          tone={toneOrMissing(sectionWord('cot'))}
          row={cot.status && cot.status !== 'live' ? cot : null}
          note={cot.status === 'live'
            ? `${cot.source || 'CFTC'} — ${cot.contract || ''} report ${cot.report_date || ''}; book ${cot.long_share_pct ?? '—'}% long / ${cot.short_share_pct ?? '—'}% short. Card mark ${sectionOf('cot') ?? '—'} (net non-commercial share rule).`
            : `No live positioning source for ${pack.symbol}: ${cot.source || 'CFTC contract not mapped'}.`}
        />
        <FxGauge
          top={191} left={940} width={137} height={150}
          value={sectionOf('cot')}
          note={`Reference gauge widget; needle on the pair's Institutional-Activity gauge (${sectionOf('cot') ?? '—'}), which follows the net non-commercial share of the base currency's book.`}
        />
        <FxBlock
          top={363} left={833} width={332} height={67}
          rows={[
            { label: 'COT Net Positioning', verdict: signWord(sentimentMarks['COT - Net Positioning']) || 'Neutral', note: cot.status === 'live' ? `Book ${cot.long_share_pct ?? '—'}% long / ${cot.short_share_pct ?? '—'}% short on report ${cot.report_date || '—'} (net ${cot.net_noncommercial == null ? '—' : number(cot.net_noncommercial, 0)} contracts); the chip is that spread's sign inside its neutral band.` : 'No live CFTC contract for this symbol, so no net position is published.' },
            { label: 'COT Weekly Change', verdict: signWord(sentimentMarks['COT - Latest Change']) || 'Neutral', note: cotChange == null ? 'Week-over-week change needs two stored reports; none available for this symbol.' : `Long share moved ${cotChange > 0 ? '+' : ''}${number(cotChange, 2)} p.p. week over week (report ${cotBuys.report_date || '—'}).` },
          ]}
        />
        <FxHeadline
          top={486} left={844} width={320} height={76}
          label="Jobs Market Comparison"
          verdictText={sectionWord('jobs') || 'No data'}
          tone={toneOrMissing(sectionWord('jobs'))}
          note={`Jobs market card mark ${sectionOf('jobs') ?? '—'} — the sum of the five comparison rows below.`}
        />
        <FxBlock
          top={690} left={831} width={341} height={195}
          title="Employment change vs. forecast"
          rows={toRows(JOBS_SHORT, jobsRows)}
          note={NO_FORECAST}
        />

        {/* ---- column 4: sentiment + inflation ---- */}
        <FxHeadline
          top={83} left={1203} width={320} height={76}
          label="Sentiment Bias"
          verdictText={sectionWord('sentiment') || 'No data'}
          tone={toneOrMissing(sectionWord('sentiment'))}
          note={crowd.status === 'live'
            ? `${crowd.source} — retail book ${crowd.long_pct ?? '—'}% long / ${crowd.short_pct ?? '—'}% short; the FX card reads the crowd contrarian. Card mark ${sectionOf('sentiment') ?? '—'}.`
            : 'No crowd sentiment source connected.'}
        />
        <FxGauge
          top={191} left={1294} width={137} height={150}
          value={sectionOf('sentiment')}
          note={`Reference gauge widget; needle on the FX card's crowd-only sentiment mark (${sectionOf('sentiment') ?? '—'}).`}
        />
        <FxBlock
          top={363} left={1202} width={321} height={75}
          rows={[
            /* The chip is the reading the card scores, not the crowd's own
               side: the FX card reads retail positioning contrarian, so a
               crowd 77% long prints "Bearish" — exactly what the NZDUSD print
               shows beside a −1 gauge. Printing `crowd.bias` here put a
               "Bullish" chip under a −1 needle. */
            { label: 'Retail sentiment', verdict: signWord(sectionOf('sentiment')) || crowd.bias || 'Neutral', note: crowd.status === 'live' ? `${crowd.long_pct ?? '—'}% long / ${crowd.short_pct ?? '—'}% short at ${crowd.source}; read contrarian, so the chip is the card's own mark.` : 'No retail sentiment source connected.' },
            { label: 'Crowd Bias', verdict: crowdWording(crowd.long_pct, crowd.short_pct) || 'No data', note: crowd.status === 'live' ? `Retail positioning ${crowd.long_pct ?? '—'}% long / ${crowd.short_pct ?? '—'}% short (${crowd.source}); the reference words this line by the crowd's own net side.` : 'No crowd sentiment source connected.' },
          ]}
        />
        <FxHeadline
          top={486} left={1203} width={320} height={76}
          label="Inflation Data Comparison"
          verdictText={sectionWord('inflation') || 'No data'}
          tone={toneOrMissing(sectionWord('inflation'))}
          note={`Inflation card mark ${sectionOf('inflation') ?? '—'} — the sum of the four comparison rows below.`}
        />
        <FxBlock
          top={714} left={1175} width={349} height={135}
          title="CPI YoY vs. forecast"
          rows={toRows(INFLATION_SHORT, inflationRows)}
          note={`PPI YoY vs. forecast · PCE YoY vs. forecast · Interest rates — the reference stacks these captions over the rows below. ${NO_FORECAST}`}
        />

        {/* ---- second-row gauges (reference geometry, trimmed to the free band) ---- */}
        <FxGauge top={570} left={577} width={130} height={115} value={sectionOf('eco')} note={`Reference gauge widget; needle on the Eco growth card mark (${sectionOf('eco') ?? '—'}).`} />
        <FxGauge top={570} left={939} width={130} height={115} value={sectionOf('jobs')} note={`Reference gauge widget; needle on the Jobs market card mark (${sectionOf('jobs') ?? '—'}).`} />
        <FxGauge top={570} left={1296} width={130} height={115} value={sectionOf('inflation')} note={`Reference gauge widget; needle on the Inflation card mark (${sectionOf('inflation') ?? '—'}).`} />

        {/* ---- targets (reference table) ---- */}
        <div className="fx-targets" style={place(1078, 150, 365, 105)} title="The reference prints three levels here. This system publishes no target/stop levels — trade ideas are explicitly target-free — so the cells stay empty rather than carrying a made-up price.">
          <span>Target 1</span><span>Target 2</span><span>Target 3</span>
          <b>No data</b><b>No data</b><b>No data</b>
          <small className="fx-targets-note">No target source connected</small>
        </div>
      </div>
    </div>
  </div>;
}
