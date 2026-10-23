/* Asset Scorecard — 1:1 replica of `pages/ … Asset Scorecard ….html`.
 *
 * Every widget below exists in the reference snapshot with the same order,
 * label and position. The geometry (left/top/width/height in reference
 * coordinates) and the palette were reverse-engineered from that snapshot and
 * confirmed against prints/standartforassetscorecard.png:
 *   canvas #2e2d33 · panels #4b4952 · text #bdbdbd · value text #c8d5e9
 *   bullish blue #3f48cc / #669df6 · bearish red #ef6261
 *
 * Three deliberate departures from the raw snapshot, all requested:
 *   1. The Looker chrome (logo widget, "Asset Scorecard" title, the
 *      a1trading.com source line, the bottom legal paragraph) is not part of
 *      the report, so it is dropped — which is also what lets the canvas match
 *      a normal screen's aspect ratio instead of leaving blank side margins.
 *   2. The reference paints a section band *over* the first third of the
 *      headline widget next to it, so the headline's own name was never
 *      visible. Here one bar carries the band title and the reading/verdict,
 *      so nothing prints over anything else.
 *   3. Each macro row carries the red/blue hourglass mark the reference table
 *      shows; the reference's trailing status column is not part of the page
 *      and is gone.
 *
 * Readings come from the live pack (`/api/assets/{symbol}/scorecard-pack`) and
 * the stored score history; nothing is invented to fill a slot. Inside the
 * Top Setups universe the score, the three sections and every chip are the
 * asset's Top Setups row (`score_split.score_source = top_setups_row`) — the
 * reference's own identity (its 07/09 GOLD scorecard printed 3 = −2 + 1 + 4,
 * the GOLD row of the Top Setups export 80 s earlier) — and the history chart
 * plots that same score per stored session (`history.daily`).
 */
import { useEffect, useRef, useState } from 'react';

/* Cropped canvas: reference coordinates run 61…1585 horizontally and 83…1010
   vertically once the header and the legal footnote are removed. */
const EF_OFF_X = 61;
const EF_OFF_Y = 83;
const EF_W = 1524;
const EF_H = 925;
const EF_BLUE = '63,72,204';

/* Macro table columns, shared by every card: the row's own verdict chip (the
   coloured block the reference paints with the Bullish/Bearish/Neutral word),
   then Actual · Forecast · Surprise · Date.

   The reference's row is exactly that: chart, chip, values — no separate icon
   column. An earlier revision drew a red/blue hourglass beside the chip, which
   the reference never had (its snapshot carries no such mark); the chip itself
   is the reading, and it carries the word as well as the colour.

   The label column only has to hold the longest label the reference carries
   ("2 Yr Yield (21 day SMA)") — the reference's own 319px left 100px of
   empty space in every one of the 14 rows and pushed the Date column past the
   canvas. Explicit grid tracks keep every reading inside its own column. */
const NO_CONSENSUS = 'No consensus source is connected, so this column stays empty. Source of every other reading: econ calendar via FRED (see docs/DATA_AUDIT_SCORECARD.md).';
const EF_COLS = [
  // The row's verdict chip (coloured block + word) sits between the chart and
  // the numbers, exactly where the reference paints it.
  ['chip', 122, ''],
  ['actual', 152, 'Actual'],
  ['forecast', 158, 'Forecast', 'Forecast = market consensus. ' + NO_CONSENSUS],
  ['surprise', 150, 'Surprise', 'Surprise = Actual − Forecast, nothing else. With no Forecast it is empty by definition; the Bullish/Bearish mark comes from the change against the previous release.'],
  ['date', 143, 'Date', 'Observation period at the series\u2019 own granularity (daily / monthly / quarterly). Rows the series no longer publishes are flagged stale.'],
];
const EF_ROW_LEFT = 545;
const EF_LABEL_WIDTH = 250;
const EF_VALUES_LEFT = EF_ROW_LEFT + EF_LABEL_WIDTH;
const EF_ROW_WIDTH = EF_LABEL_WIDTH + EF_COLS.reduce((sum, [, width]) => sum + width, 0);
const EF_GRID = [EF_LABEL_WIDTH, ...EF_COLS.map(([, width]) => width)].map(width => `${width}px`).join(' ');
const EF_GRID_VALUES = EF_COLS.map(([, width]) => `${width}px`).join(' ');

const BAR_NAME_WIDTH = 300;

const place = (top, left, width, height) => ({ position: 'absolute', top: top - EF_OFF_Y, left: left - EF_OFF_X, width, height });

const tone = value => {
  if (value == null) return 'ef-missing';
  const text = String(value).toLowerCase();
  if (text.includes('bull')) return 'ef-bull';
  if (text.includes('bear')) return 'ef-bear';
  if (text.includes('neutral') || text.includes('mixed')) return 'ef-neutral';
  return 'ef-missing';
};

/* Reference verdict bands: [-12,-7) Very Bearish · [-7,-4) Bearish · [-4,4) Neutral · [4,7) Bullish · [7,12] Very Bullish. */
const verdict = value => value == null ? null
  : value >= 7 ? 'Very Bullish'
    : value >= 4 ? 'Bullish'
      : value > -4 ? 'Neutral'
        : value > -7 ? 'Bearish' : 'Very Bearish';

const number = (value, digits) => Number(value).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });

const cell = (value, unit) => {
  if (value == null) return 'No data';
  const digits = Math.abs(value) >= 1000 ? 0 : 2;
  const text = number(value, digits);
  return unit === '%' ? `${text}%` : unit === 'k' ? `${text}k` : text;
};

/* Whole numbers stay whole: the reference never prints a trailing ".0". */
const signed = value => value == null ? 'No data'
  : `${value > 0 ? '+' : ''}${Number.isInteger(value) ? String(value) : number(value, 1)}`;  /* Score cells use the reference's own intensity ramp. The section rows
   saturate as soon as they are directional: GOLD prints a *solid* red −3
   Technical block and solid blue 2 / 3 blocks for Macro / Sentiment, so their
   ramp tops out at |2| (the gauge's 12 is a different scale). Floor at 0.55 so a
   ±1 block still carries readable white text on the dark canvas. */
const SCORE_FILL_MAX = 2;
/* The EdgeFinder score row is the sum, and the print prints it *on the panel*:
   no block at all while the verdict is Neutral (GOLD's 2), and the tone only
   once the sum itself is directional — so its ramp runs on the gauge's own ±7
   verdict bands instead of the section scale. */
const SCORE_TOTAL_FILL_MAX = 7;
const scoreFill = (value, scale = SCORE_FILL_MAX) => {
  if (value == null) return 'transparent';
  const strength = Math.max(0.55, Math.min(1, Math.abs(value) / scale));
  if (value < 0) return `rgba(239,98,97,${strength.toFixed(2)})`;
  return `rgba(${EF_BLUE},${strength.toFixed(2)})`;
};

const barTone = value => value == null ? 'ef-missing' : value > 0 ? 'ef-bull' : value < 0 ? 'ef-bear' : 'ef-neutral';

function Band({ top, left, width, height, children }) {
  return <div className="ef-band" style={place(top, left, width, height)}>{children}</div>;
}

function Chip({ top, left, width, height, small, children }) {
  return <div className={`ef-chip${small ? ' ef-chip-sm' : ''}`} style={place(top, left, width, height)}>{children}</div>;
}

/* One section bar, laid out as the reference prints it: the verdict chip first
   (a coloured block carrying the word), then the section title. The reference
   has no reading cell in that row — an earlier revision printed "No data" there
   in every one of the six bars, which is what made the page look empty. */
function Bar({ top, left, width, height = 36, name, tone: valueTone, verdictText, nameWidth = BAR_NAME_WIDTH, title, note }) {
  const word = verdictText || 'No data';
  /* The tone class must never be built from undefined: `${undefined}` prints a
     literal "undefined" class. Fall back to the word's own tone. */
  const tone_ = valueTone || tone(word);
  return <div className="ef-bar" style={place(top, left, width, height)} title={title || undefined}>
    <span className={`ef-bar-chip ${tone_}`}>{word}</span>
    <span className="ef-bar-name" style={{ flexBasis: nameWidth }}>{name}</span>
    {note ? <span className="ef-bar-note">{note}</span> : null}
    <span className="ef-bar-fill" />
  </div>;
}

/* Two-column reference list: caption on the left, reading on the right,
   optionally followed by that reading's verdict band. */
function Def({ label, display, tone: valueTone, verdictText, title, showEmpty = true }) {
  return <div className="ef-def" title={title || undefined}>
    <span>{label}</span>
    {/* Rows the reference prints as caption + chip only (the two COT rows)
        must not gain a reading cell: "No data" beside a Bullish chip read as a
        data failure although the section had its numbers. */}
    {display == null && !showEmpty
      ? null
      : <b className={valueTone}>{display ?? 'No data'}</b>}
    {verdictText ? <i className={`ef-def-verdict ${valueTone}`}>{verdictText}</i> : null}
  </div>;
}

function MacroHeader({ top }) {
  return <div className="ef-macro-header" style={{ ...place(top, EF_VALUES_LEFT, EF_ROW_WIDTH - EF_LABEL_WIDTH, 22), gridTemplateColumns: EF_GRID_VALUES }}>
    {EF_COLS.map(([key, , label, title]) => <span key={key} title={title || undefined} className={title ? 'ef-col-tip' : undefined}>{label}</span>)}
  </div>;
}

/* Readings that are not live observations carry a visible mark: `fx` for a
   labeled development fixture, `stale` for an observation the series has not
   refreshed (FRED stamps monthly/quarterly series on the 1st, which used to
   look like current readings). */
/* The reference prints one macro row as a sentence instead of numbers —
   "The 2yr yield is rising (hawkish)" across the value columns, with its own
   chip. The numeric fields stay in the payload as provenance and are shown on
   the row's tooltip. */
/* Reference "*" — "signals that new data is expected in the next few days".
   The hourglass is drawn as an inline SVG (a font glyph for it is not part of
   Roboto and rendered as a box) and tinted by the row's own mark, so a Neutral
   row carries a neutral grey hourglass instead of a colour that would read as a
   call. The date cell of the same row carries the reference's own asterisk. */
function PendingMark({ row }) {
  if (!row.pending) return null;
  return <i
    className={`ef-hourglass ${tone(chipWord(row))}`}
    title={`New data expected${row.next_release ? ` ${String(row.next_release).replace('T', ' ').slice(0, 16)} UTC` : ' in the next few days'} — the row keeps its ${row.date || 'last'} reading until then.`}
  >
    <svg viewBox="0 0 12 16" width="9" height="12" aria-hidden="true">
      <path d="M1 1h10M1 15h10M2 1c0 3 3 4 4 7 1-3 4-4 4-7M2 15c0-3 3-4 4-7 1 3 4 4 4 7" fill="none" stroke="currentColor" strokeWidth="1.6" />
    </svg>
  </i>;
}

function RowFlag({ row }) {
  if (row.status === 'fixture') return <i className="ef-flag ef-flag-fixture" title={`Development fixture — ${row.source || 'no live source'}`}>fx</i>;
  if (row.is_stale) return <i className="ef-flag ef-flag-stale" title={`Last observation ${row.period_label || row.period} (${row.age_days} days ago) — ${row.source || 'source'}`}>stale</i>;
  if (row.status === 'missing') return <i className="ef-flag ef-flag-missing" title={`No value: ${row.source || 'source unavailable'}`}>n/a</i>;
  return null;
}

/* A macro chip is the asset's Top Setups cell for that column (the mark the
   score adds up), so the chip and the Macroeconomic score cannot disagree; the
   pack's own direction word is the fallback outside the Top Setups universe. */
const chipWord = row => row.edgefinder_sentiment ?? row.sentiment ?? 'Neutral';

/* Two rows can share a label and not a value: EURUSD's "CPI YoY" is the
   euro-area HICP on its base leg and the US CPI on its quote leg (3.8% and
   3.7% on 22/10), and DAX's is the euro-area release, not the US one. Each row
   names the economy of the release it prints and lists every leg behind its
   chip (`row.legs`, the Top Setups cell's own evidence). */
const legText = leg => (!['missing', 'not_published'].includes(leg.status)
  ? `${leg.region || leg.currency} — ${leg.series || leg.source || 'release'}: ${leg.actual ?? '—'}${leg.unit || ''} vs ${leg.forecast ?? '—'}${leg.unit || ''}${leg.period ? ` (${leg.period})` : ''}`
  : `${leg.region || leg.currency || '—'} — ${leg.reason || 'no release'}`);
const legsNote = row => (row.legs || []).map(legText).join(' · ');

function RegionTag({ row }) {
  const live = (row.legs || []).filter(leg => !['missing', 'not_published'].includes(leg.status));
  const regions = live.length > 1 ? live.map(leg => leg.region || leg.currency).join('·') : row.region;
  if (!regions) return null;
  return <i className="ef-region" title={legsNote(row) || undefined}>{regions}</i>;
}

function MacroRow({ top, height, row }) {
  const mark = tone(chipWord(row));
  if (row.display === 'statement') {
    return <div className="ef-row" style={{ ...place(top, EF_ROW_LEFT, EF_ROW_WIDTH, height), gridTemplateColumns: EF_GRID }}>
      <span className="ef-row-label">{row.label}<RegionTag row={row} /><RowFlag row={row} /></span>
      <span className={`ef-cell ef-sentiment ${mark}`} title={legsNote(row) ? `Vote: ${legsNote(row)}` : undefined}>{chipWord(row)}</span>
      <span
        className="ef-cell ef-statement"
        style={{ gridColumn: '3 / -1' }}
        title={`${row.statement || ''} — reading ${row.actual ?? '—'}${row.unit || ''} vs previous ${row.change_vs_previous ?? '—'}; source ${row.source || 'n/a'}; basis ${row.asset_macro_basis || 'asset direction'}${legsNote(row) ? `. The chip votes ${legsNote(row)}` : ''}`}
      >
        {row.statement || '—'}
      </span>
    </div>;
  }
  return <div className="ef-row" style={{ ...place(top, EF_ROW_LEFT, EF_ROW_WIDTH, height), gridTemplateColumns: EF_GRID }} title={legsNote(row) || undefined}>
    <span className="ef-row-label">{row.label}<RegionTag row={row} /><PendingMark row={row} /><RowFlag row={row} /></span>
    {/* The reference always prints a chip word: a row with no comparable local
        reading is Neutral, never blank, and the score is unaffected because an
        absent reading casts no mark. The row flag still names the gap. */}
    <span className={`ef-cell ef-sentiment ${mark}`}>{chipWord(row)}</span>
    <span className="ef-cell">{row.standalone_empty ? '0' : cell(row.actual, row.unit)}</span>
    {/* Forecast comes from the release calendar. `next_release` marks a
        consensus whose actual is not out yet, so it is never paired with the
        previous reading inside Surprise. */}
    <span className="ef-cell ef-cell-forecast" title={row.forecast_note || undefined}>
      {row.standalone_empty ? '0' : cell(row.forecast, row.unit)}
      {row.forecast_basis === 'next_release' && row.forecast != null
        ? <i className="ef-basis">next</i>
        : null}
    </span>
    <span className={`ef-cell ${barTone(row.surprise)}`} title={row.surprise == null ? (row.surprise_reason || `Surprise = Actual − Forecast of one release; mark basis: ${row.mark_basis_kind || 'n/a'} (${row.change_vs_previous ?? '—'})`) : undefined}>{row.standalone_empty ? '0' : row.surprise == null ? 'No data' : `${row.surprise > 0 ? '+' : ''}${cell(row.surprise, row.unit)}`}</span>
    {/* The reference prints the *release* date here ("Aug 26", "Sep 04"), not
        the observation period the series covers — period_label ("Q3 2026") was
        printed instead and every row read as a period. */}
    {/* The reference marks a row whose next release is due within the week with
        an asterisk on the *release date* itself ("Aug 14*"), not with a month
        or a period. */}
    <span className="ef-cell ef-cell-date" title={row.period ? `Release ${row.date || '—'} · observation period ${row.period_label || row.period}${row.pending ? ` · next release ${String(row.next_release || '').replace('T', ' ').slice(0, 16)} UTC` : ''}` : undefined}>{row.date || row.period_label || '—'}{row.pending ? <b className="ef-pending-star" aria-label="new data expected in the next few days">*</b> : null}</span>
  </div>;
}

/* One macro card: outlined 931px panel + section bar + column titles + rows. */
function MacroCard({ top, height, title, headlineVerdict, rows }) {
  const rowsTop = top + 80;
  const rowHeight = Math.max(22, Math.floor((height - 84) / Math.max(1, rows.length)));
  return <>
    <div className="ef-box" style={place(top, 545, 931, height)} />
    <Bar top={top + 2} left={549} width={923} name={title} verdictText={headlineVerdict} />
    <MacroHeader top={top + 42} />
    {rows.map((row, index) => <MacroRow key={row.label} top={rowsTop + index * rowHeight} height={rowHeight - 1} row={row} />)}
  </>;
}

/* Reference score panel carries the compass between its header and the four
   score rows: one arc with three zones — bearish red on the left, a neutral grey
   band in the middle, bullish blue on the right — and a needle on the score's
   own position. The zones are the verdict bands themselves (|score| < 4 is
   neutral, ±4 and beyond directional, ±7 the "very" ends), so the needle and
   the verdict word above it can never disagree.

   The vote split an earlier revision plotted here (the count of bullish /
   neutral / bearish inputs) is still the pack's own number: it rides in the
   gauge's tooltip instead of taking the compass' place. */
function ScoreGauge({ top, left, width, height, score, verdictText, split }) {
  const MIN = -12, MAX = 12, NEUTRAL = 4;
  const value = Math.max(MIN, Math.min(MAX, score ?? 0));
  const cx = width / 2, cy = height - 6, r = Math.min(width / 2 - 6, height - 14);
  const angle = value => (value / MAX) * 90;
  const point = (deg, radius) => {
    const rad = (deg - 90) * Math.PI / 180;
    return [cx + radius * Math.cos(rad), cy + radius * Math.sin(rad)];
  };
  const arc = (from, to) => {
    const [x0, y0] = point(angle(from), r);
    const [x1, y1] = point(angle(to), r);
    return `M ${x0} ${y0} A ${r} ${r} 0 0 1 ${x1} ${y1}`;
  };
  const [nx, ny] = point(angle(value), r - 10);
  const votes = `Bullish ${split.bullish ?? '—'} · Neutral ${split.neutral ?? '—'} · Bearish ${split.bearish ?? '—'} of ${(split.bullish ?? 0) + (split.neutral ?? 0) + (split.bearish ?? 0)} inputs`;
  return <div className="ef-gauge" style={place(top, left, width, height)} title={`${verdictText || 'Neutral'} — EdgeFinder score ${score ?? '—'} on the −12…12 scale (${votes}).`}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`EdgeFinder score ${score ?? 'n/a'} of 12 — ${verdictText || 'Neutral'}`}>
      <path d={arc(MIN, -NEUTRAL)} stroke="#ef6261" strokeWidth="16" fill="none" />
      <path d={arc(-NEUTRAL, NEUTRAL)} stroke="#bdbdbd" strokeWidth="16" fill="none" />
      <path d={arc(NEUTRAL, MAX)} stroke="#3f48cc" strokeWidth="16" fill="none" />
      {[-12, -10, -8, -7, -4, -2, 0, 2, 4, 7, 8, 10, 12].map(tick => {
        const [x0, y0] = point(angle(tick), r + 8);
        const [x1, y1] = point(angle(tick), r + ([-12, 12].includes(tick) ? 2 : 5));
        return <line key={tick} x1={x0} y1={y0} x2={x1} y2={y1} stroke="#8a8890" strokeWidth="1" />;
      })}
      <line x1={cx} y1={cy} x2={nx} y2={ny} stroke="#ffffff" strokeWidth="2.5" />
      <circle cx={cx} cy={cy} r="6" fill="#ffffff" stroke="#2e2d33" strokeWidth="2" />
    </svg>
  </div>;
}

/* Reference "Score history" chart, at the reference's own scale (widget
   486×227): 60 daily bars of the stored EdgeFinder score, grey with a light
   outline, over the reference's bands — Bullish 4…7 (blue, 0.7 opacity) and
   7…12 (blue), Bearish mirrored in red — on a ±12 axis (19 px per 3 points,
   zero at y 96.5, plot x 21…454), a date label every sixth bar. The series is
   `pack.score_history`: the 60 UTC days before the table's day, the same
   stored score the Forex Scorecard and Score History plot; a day without a
   snapshot is a gap, never interpolated. */
const HIST = { left: 21, right: 454, top: 20.5, bottom: 172.5, zero: 96.5, perPoint: 19 / 3 };

function ScoreHistory({ top, left, width, height, history }) {
  const points = history?.points || [];
  const days = history?.days || points.length || 60;
  const stored = history?.stored ?? points.filter(point => point.score != null).length;
  const slot = (HIST.right - HIST.left) / Math.max(1, days);
  const y = value => HIST.zero - value * HIST.perPoint;
  const span = HIST.right - HIST.left;
  const day = date => new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const summary = `EdgeFinder score history: ${stored} of ${days} sessions stored${points.length ? ` between ${day(points[0].date)} and ${day(points.at(-1).date)}` : ''}.`;
  return <div className="ef-chart ef-score-history" style={place(top, left, width, height)} title={history?.basis || undefined}>
    <svg viewBox="0 0 486 227" role="img" aria-label={summary}>
      <rect x={HIST.left} y={y(7)} width={span} height={y(4) - y(7)} fill="#3f48cc" fillOpacity="0.7" />
      <rect x={HIST.left} y={y(12)} width={span} height={y(7) - y(12)} fill="#3f48cc" />
      <rect x={HIST.left} y={y(-4)} width={span} height={y(-7) - y(-4)} fill="#ee6262" fillOpacity="0.7" />
      <rect x={HIST.left} y={y(-7)} width={span} height={y(-12) - y(-7)} fill="#ee6262" />
      {[4, 7, 12, -4, -7, -12].map(level => <path key={level} d={`M${HIST.left},${y(level)}L${HIST.right},${y(level)}`}
        stroke="#bdbdbd" strokeWidth="1" strokeDasharray="1,5" fill="none" />)}
      {points.map((point, index) => {
        if (point.score == null) return null;
        const x = HIST.left + index * slot + 0.5;
        const barTop = point.score >= 0 ? Math.max(2, y(point.score)) : HIST.zero + 0.5;
        const barHeight = point.score === 0 ? 0.5 : Math.min(Math.abs(point.score) * HIST.perPoint, 225 - barTop);
        return <rect key={point.date} x={x} y={point.score >= 0 ? HIST.zero - barHeight : barTop} width={Math.max(2, slot - 0.2)}
          height={barHeight} fill="#bdbdbd" stroke="#d9d9d9" strokeWidth="1">
          <title>{`${day(point.date)}: ${point.score > 0 ? '+' : ''}${point.score}`}</title>
        </rect>;
      })}
      <rect x={HIST.left} y={172} width={span} height={1} fill="#bdbdbd" />
      {points.map((point, index) => (index % 6 === 0
        ? <text key={`label-${point.date}`} x={HIST.left + (index + 0.5) * slot} y={190} textAnchor="middle" fontSize="12" fill="#bdbdbd">{day(point.date)}</text>
        : null))}
      {stored === 0 ? <text x={(HIST.left + HIST.right) / 2} y={HIST.zero - 8} textAnchor="middle" fontSize="13" fill="#bdbdbd">No stored session yet</text> : null}
      <text x={HIST.right} y={212} textAnchor="end" fontSize="11" fontStyle="italic" fill="#8a8890">{`${stored} of ${days} sessions stored`}</text>
    </svg>
  </div>;
}

/* Reference "Econ. surprise index" widget. Readings are indexed on −1…+1:
   each release's change against the previous release, relative to that
   previous level, so series reported in different units stay comparable. */
function SurpriseChart({ top, left, width, height, rows }) {
  const series = rows
    .map(row => ({ ...row, index: indexOfChange(row) }))
    .filter(row => row.index != null)
    .sort((a, b) => String(a.period || '').localeCompare(String(b.period || '')));
  if (!series.length) return <div className="ef-chart" style={place(top, left, width, height)}>
    <div className="ef-chart-empty">No surprise readings available for this symbol yet.</div>
  </div>;
  const mid = Math.round(height / 2) + 6;
  const step = series.length > 1 ? (width - 48) / (series.length - 1) : 0;
  const y = value => mid - value * (mid - 26);
  return <div className="ef-chart" style={place(top, left, width, height)}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Econ. surprise index">
      <line x1="16" x2={width - 16} y1={mid} y2={mid} stroke="#55535b" strokeWidth="1" />
      {series.length > 1 && <polyline fill="none" stroke="#669df6" strokeWidth="2" points={series.map((row, index) => `${22 + index * step},${y(row.index)}`).join(' ')} />}
      {series.map((row, index) => <circle key={row.label} cx={22 + index * step} cy={y(row.index)} r="4" fill={row.index >= 0 ? '#3f48cc' : '#ef6261'} stroke="#2e2d33" />)}
      <text x="16" y={mid - 10} fill="#bdbdbd" fontSize="13">+1</text>
      <text x="16" y={mid + 18} fill="#bdbdbd" fontSize="13">-1</text>
    </svg>
    <div className="ef-legend">
      <span><i style={{ background: '#3f48cc' }} />Reading above its previous release</span>
      <span><i style={{ background: '#ef6261' }} />Below its previous release</span>
    </div>
  </div>;
}

/* Indexed change of one release: (actual − previous) / |previous|, clamped to ±1. */
function indexOfChange(row) {
  if (row.actual == null || row.previous == null) return null;
  const reference = Math.abs(row.previous);
  if (reference < 1e-9) return null;
  return Math.max(-1, Math.min(1, (row.actual - row.previous) / reference));
}

/* Reference "Crowd sentiment signal" split: caption, Long/Short bar, values.
   Shares come from the sentiment provider; nothing is re-derived here. */
function CrowdSplit({ top, left, width, height, longShare, shortShare, bias, note }) {
  const hasData = longShare != null && shortShare != null;
  const trackWidth = width - 16;
  const longWidth = hasData ? Math.round(Math.max(0, Math.min(1, longShare / 100)) * trackWidth) : 0;
  return <div className="ef-split-block" style={place(top, left, width, height)}>
    <div className="ef-split">
      <span>Bullish sentiment</span>
      <span>Bearish sentiment</span>
    </div>
    <div className="ef-split-track">
      <i className="ef-split-bull" style={{ width: longWidth }} />
      <i className="ef-split-bear" style={{ width: hasData ? trackWidth - longWidth : 0 }} />
    </div>
    {/* Bias rides on the block's tooltip rather than a third cell: the reference
        block holds exactly two values and the section bar already prints the
        crowd verdict from the API summary. */}
    <div className="ef-split-values" title={note || undefined}>
      <span className={hasData ? 'ef-bull' : 'ef-missing'}>{hasData ? `${number(longShare, 2)}%` : 'No data'}</span>
      <span className={hasData ? 'ef-bear' : 'ef-missing'}>{hasData ? `${number(shortShare, 2)}%` : 'No data'}</span>
    </div>
  </div>;
}

export default function Scorecard({ pack, history, onSelect, error, onRetry }) {
  const wrap = useRef(null);
  const [scale, setScale] = useState(1);

  /* The fit has to run again once the pack arrives: the canvas only exists with
     data, so a one-shot effect measured the empty report box and left the
     report at 1:1 — the canvas then overflowed its container and the
     right/bottom of every reading was clipped. */
  useEffect(() => {
    const node = wrap.current;
    if (!node) return undefined;
    const fit = () => {
      const rect = node.getBoundingClientRect();
      if (!rect.width) return;
      // A zero-height box would make the canvas taller than the viewport.
      const height = rect.height || Math.max(320, window.innerHeight - 54);
      setScale(Math.min(rect.width / EF_W, height / EF_H));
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
      <span className="ef-status-title">{error ? 'Asset Scorecard unavailable' : 'Loading Asset Scorecard…'}</span>
      <span className="ef-status-detail">
        {error
          ? `The scorecard pack did not load (${error}). The API answered slowly, was unreachable, or returned an error.`
          : 'Fetching the reference layout, the macro tables and the positioning readings…'}
      </span>
      {error && <button type="button" className="ef-status-btn" onClick={onRetry}>Retry</button>}
    </div>
  </div>;

  const macroRows = pack.macro_groups?.rows || [];
  const groupRows = group => macroRows.filter(row => row.group === group);
  const ecoRows = groupRows('eco_growth');
  const inflationRows = groupRows('inflation');
  const jobsRows = groupRows('jobs_market');
  const split = pack.score_split || {};
  const cot = pack.cot || {};
  const crowd = pack.crowd_sentiment || {};
  const technical = pack.technical_signal || {};
  /* When the provider will not serve the instrument itself, the reading is
     computed from a named stand-in (e.g. an index priced through its ETF). The
     chip keeps that visible on the canvas instead of only in the tooltip. */
  const proxyLabel = technical.proxy
    ? `via ${String(technical.proxy).replace(/^proxy\s+/, '').split(' for ')[0]}`
    : null;
  const seasonal = pack.seasonality_signal || {};
  const sources = pack.sources || {};
  const summary = pack.summary_verdict?.rows || [];
  const summaryRow = label => summary.find(row => row.label === label) || null;
  /* Headline readings and their verdict band come from the API's own summary,
     never from a locally re-derived vote. */
  const summaryOf = label => summaryRow(label)?.value ?? null;
  const verdictOf = label => summaryRow(label)?.verdict ?? null;
  /* One row's own chip: the section verdict is the sum of its rows, so the two
     COT rows can read differently — the prints show "Net Bullish" beside a
     "Latest Change Bearish" (USOIL, −0.03%) and both Bullish on GOLD (+1.04%).
     The chip is the reading's own sign, exactly as the reference paints it; the
     *vote* that enters the Sentiment score keeps a dead zone for a weekly move
     at rounding level (see _COT_CHANGE_BAND), which is why a Bearish chip can
     sit on a row that casts no mark. */
  const signWord = value => value == null ? null : value > 0 ? 'Bullish' : value < 0 ? 'Bearish' : 'Neutral';
  /* Each COT row prints its own *mark's* word, not the raw long/short sign: the
     BITCOIN print shows "COT - Net Positioning: Neutral" beside a 52.26/47.74
     book because the spread sits inside its neutral band, while "Latest Change:
     Bullish" follows +1.18 p.p. Reading the raw sign here printed "Bullish" on
     that Neutral row. */
  const cotMarkWord = label => {
    if (label === 'COT - Net Positioning') return signWord((split.marks?.sentiment || {})['COT - Net Positioning']);
    if (label === 'COT - Latest Change') return signWord((split.marks?.sentiment || {})['COT - Latest Change']);
    return verdictOf('Institutional activity');
  };
  /* The history chart reads `pack.score_history` (60 dated sessions of the
     stored EdgeFinder score, gaps kept); `history` (the /score-history call)
     is no longer a second source for it. */
  const symbols = pack.symbol_selector?.symbols || [pack.symbol];
  const country = pack.summary_verdict?.country_selector || { value: 'USD, EUR, JPY', count: 3 };
  const updated = pack.date_widget?.data_last_updated;

  /* Reference score widget: four stacked readings, blue ramp / solid red.
     The reference prints whole numbers there (3, -2 …), so the scale is
     rounded the same way instead of carrying decimals. */
  const whole = value => value == null ? null : Math.round(value);
  /* The reference's own labels and its own arithmetic: Technical + Sentiment +
     Macroeconomic = EdgeFinder score. Labels were "Total Score / ECO Score"
     before, which named neither the sum nor the macro table. */
  const totalVerdict = split.verdict?.verdict || verdict(split.total);
  const scoreRows = [
    // `total` rows only take a fill when their own verdict is directional.
    ['EdgeFinder score', whole(split.total), 'total'],
    ['Technical score', whole(split.technical), 'section'],
    ['Sentiment score', whole(split.sentiment), 'section'],
    ['Macroeconomic score', whole(split.macro), 'section'],
  ];

  /* Every score component names the live readings it averages, so the number on
     screen can be traced instead of trusted. */
  const coverage = split.coverage || {};
  const marksBreakdown = split.marks || {};
  const componentNote = {
    'EdgeFinder score': `Technical + Sentiment + Macroeconomic = ${whole(split.total) ?? '—'} — ${split.score_source === 'top_setups_row' ? "the asset's Top Setups row, the score the Top Setups pages, the Score History and the Forex Scorecard print" : "the pack's own reference marks (this asset has no Top Setups row)"}.`,
    'Technical score': `Trend mark ${marksBreakdown.technical?.['4H / Daily Chart Trend'] ?? '—'} (${technical.source || 'daily bars'}: ${technical.method || technical.signal || 'no reading'}) + seasonality mark ${marksBreakdown.technical?.['Seasonality Trend'] ?? '—'}. ${(split.missing_legs || []).join(' ') || ''}`,
    'Sentiment score': `CFTC positioning mark ${marksBreakdown.sentiment?.['COT - Net Positioning'] ?? '—'} (${cot.long_share_pct ?? '—'}% long / ${cot.short_share_pct ?? '—'}% short) + weekly change vote ${marksBreakdown.sentiment?.['COT - Latest Change'] ?? '—'} (chip is the sign of ${cot.change_pct ?? '—'} p.p., a move at rounding level casts no mark) + ${sources.crowd || 'crowd'} mark ${marksBreakdown.sentiment?.['Crowd sentiment signal'] ?? '—'} (${crowd.long_pct ?? '—'}% long / ${crowd.short_pct ?? '—'}% short).`,
    'Macroeconomic score': `Sum of the macro rows' marks (${((split.marks?.macro_rows && Object.values(split.marks.macro_rows).filter(v => v != null)) || []).join(' ') || '—'}) across ${Object.keys(split.marks?.macro_rows || {}).length} rows. ${sources.macro || ''}`,
  };

  const cotLong = cot.long_share_pct;
  const cotShort = cot.short_share_pct;
  /* The provider leaves change_pct empty, so the widget falls back to the
     weekly change in net positioning relative to that same net reading. */
  const cotLatest = cot.buys_sells?.[0] || {};
  const cotChange = cot.change_pct ?? (cotLatest.net_noncommercial ? Math.round(cotLatest.wow_delta / Math.abs(cotLatest.net_noncommercial) * 10000) / 100 : null);

  return <div className="ef-report" ref={wrap}>
    <div className="ef-canvas" style={{ width: EF_W * scale, height: EF_H * scale }}>
      <div className="ef-stage" style={{ width: EF_W, height: EF_H, transform: `scale(${scale})` }}>

        {/* ---- symbol filter ---- */}
        <select
          className="ef-chip ef-select"
          style={place(92, 83, 441, 45)}
          aria-label="Symbol"
          value={pack.symbol}
          onChange={event => onSelect?.(event.target.value)}
        >
          {/* Reference control reads "Symbol : GOLD (1) ▼" — the reading's
              symbol plus the number of symbols available in the filter. That
              label belongs to the *selected* option: repeating it on all 39
              rows made the open menu 39 near-identical lines, so the other
              rows list the symbol on its own. */}
          {symbols.map(symbol => <option key={symbol} value={symbol}>
            {symbol === pack.symbol
              ? `Symbol : ${symbol} (${pack.symbol_selector?.count ?? symbols.length}) ▼`
              : symbol}
          </option>)}
        </select>

        {/* ---- left column: score panel, score history, econ. surprise index ---- */}
        <div className="ef-box" style={place(129, 83, 441, 424)} />
        {/* Reference panel header: the overall verdict word, centred on the
            bar. The reference prints nothing else there, so the "No data" value
            cell an earlier revision put beside it is gone. */}
        <div className="ef-panel-headline" style={place(136, 86, 437, 45)}>
          <span className={`ef-ph-verdict ${barTone(split.total)}`}>{split.verdict?.verdict || verdict(split.total) || 'No data'}</span>
        </div>
        <div className="ef-chip ef-shadowless" style={place(180, 364, 157, 35)}>{updated ? `${new Date(updated).toLocaleString('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', timeZone: 'UTC' })}` : '—'}</div>
        <div className="ef-label" style={place(222, 434, 87, 26)}>UTC Time</div>

        <ScoreGauge top={232} left={92} width={286} height={134} score={split.total} verdictText={totalVerdict} split={split} />

        {scoreRows.map(([label, value, kind], index) => {
          /* Neutral = no block: the value prints on the panel's own dark surface
             (white text), which is the reference's neutral signal. Section rows
             fill by their own sign, so a 0 there is unfilled too. */
          const filled = kind === 'total'
            ? totalVerdict !== 'Neutral' && value != null
            : value != null && value !== 0;
          return <div className="ef-score-row" key={label} style={place(397 + index * 38, 101, 421, 36)} title={componentNote[label]}>
            <span className="ef-score-label">{label}</span>
            <span
              className={`ef-score-value ${kind === 'total' ? 'ef-score-total' : barTone(value)}`}
              style={{ background: filled ? scoreFill(value, kind === 'total' ? SCORE_TOTAL_FILL_MAX : SCORE_FILL_MAX) : 'transparent' }}
            >{value == null ? 'No data' : String(value)}</span>
          </div>;
        })}

        <ScoreHistory top={571} left={68} width={486} height={227} history={pack.score_history} />
        {/* The reference stacks the title over the chart's top margin; drawn
            after the chart so it stays on top. */}
        <Band top={558} left={82} width={441} height={37}>Score history</Band>

        <Band top={800} left={84} width={228} height={37}>Econ. surprise index</Band>
        <Chip top={800} left={317} width={207} height={37} small>Country : {country.value} ({country.count}) ▼</Chip>
        <SurpriseChart top={840} left={62} width={483} height={162} rows={macroRows} />

        {/* ---- row 1: Technicals + Crowd sentiment signal ---- */}
        <div className="ef-box" style={place(92, 545, 931, 120)} />
        {/* The bar carries the *section's* verdict, not the raw daily-trend word:
            the reference prints "Technicians Very Bearish" for a −3 section whose
            row chip is only "Bearish". */}
        <Bar top={96} left={551} width={459} name="Technicals" tone={tone(verdictOf('Technicals') || technical.signal)} verdictText={verdictOf('Technicals') || technical.signal} nameWidth={223} title={technical.method || technical.source} note={proxyLabel} />
        <Bar top={96} left={1016} width={456} name="Crowd sentiment signal" tone={tone(verdictOf('Crowd sentiment signal'))} verdictText={verdictOf('Crowd sentiment signal')} nameWidth={220} title={`${sources.crowd || 'crowd'} — retail book ${crowd.long_pct ?? '—'}% long / ${crowd.short_pct ?? '—'}% short; the card is the Top Setups crowd mark: the book read contrarian under the 60/40 rule (≥ 60 % long → Bearish, ≤ 40 % long → Bullish, between → Neutral).`} />

        <div className="ef-defs" style={place(140, 551, 459, 66)}>
          {/* Each chip is the word of that row's own mark (−1 → Bearish), the same
              reading that enters the section sum — so "Seasonality Trend" can no
              longer print a magnitude the mark never carried. */}
          <Def label="4H / Daily Chart Trend" display={signWord(marksBreakdown.technical?.['4H / Daily Chart Trend']) || seasonal.trend_reading || null} tone={tone(signWord(marksBreakdown.technical?.['4H / Daily Chart Trend']) || seasonal.trend_reading)} title={technical.method || technical.source} />
          <Def label="Seasonality Trend" display={signWord(marksBreakdown.technical?.['Seasonality Trend']) || seasonal.seasonality_signal || null} tone={tone(signWord(marksBreakdown.technical?.['Seasonality Trend']) || seasonal.seasonality_signal)} title={seasonal.seasonality_source} />
        </div>
        <CrowdSplit
          top={138}
          left={1016}
          width={456}
          height={72}
          longShare={crowd.long_pct ?? null}
          shortShare={crowd.short_pct ?? null}
          bias={crowd.bias ?? null}
          note={crowd.status === 'live'
            ? `${crowd.source} — retail positioning; the bias is the same book read contrarian under the 60/40 rule, as on the Top Setups crowd column and the Retail Sentiment page. Observed ${String(crowd.observed_at || '').slice(0, 16)}.`
            : (crowd.source || 'No crowd sentiment source connected.')}
        />

        {/* ---- row 2: Institutional activity ---- */}
        <div className="ef-box" style={place(213, 545, 931, 114)} />
        <Bar top={217} left={551} width={921} name="Institutional activity" tone={tone(verdictOf('Institutional activity'))} verdictText={verdictOf('Institutional activity')} title={`${cot.source || 'CFTC'} — ${cot.contract || ''} report ${cot.report_date || ''}; non-commercial book ${cot.long_share_pct ?? '—'}% long / ${cot.short_share_pct ?? '—'}% short.`} />
        {/* The reference prints "No data" beside these two captions; the section
            verdict comes from the API summary, so no locally re-derived number
            is printed here. */}
        <div className="ef-defs" style={place(261, 551, 459, 60)}>
          <Def label="COT - Net Positioning" showEmpty={false} tone={tone(cotMarkWord('COT - Net Positioning'))} verdictText={cotMarkWord('COT - Net Positioning')} title={`${cot.source || 'CFTC'}; net non-commercial position ${cot.net_noncommercial ?? '—'} on report ${cot.report_date || '—'}.`} />
          <Def label="COT - Latest Change" showEmpty={false} tone={tone(cotMarkWord('COT - Latest Change'))} verdictText={cotMarkWord('COT - Latest Change')} title={cot.change_pct != null ? `Week-over-week change in the long share of the book: ${cot.change_pct > 0 ? '+' : ''}${number(cot.change_pct, 2)} p.p. on report ${cot.report_date || '—'}.` : undefined} />
        </div>
        {/* Reference shows these four side by side, captions over readings; the
            last column is the report's publication date (Sep 11 on the print),
            not the position date the report covers. */}
        <div className="ef-cot-table" style={place(259, 1016, 456, 66)}>
          <span>Long %</span><span>Short %</span><span>Change %</span><span>Date</span>
          <b className="ef-bull">{cotLong == null ? 'No data' : `${number(cotLong, 2)}%`}</b>
          <b className="ef-bear">{cotShort == null ? 'No data' : `${number(cotShort, 2)}%`}</b>
          <b className={barTone(cotChange)}>{cotChange == null ? 'No data' : `${cotChange > 0 ? '+' : ''}${number(cotChange, 2)}%`}</b>
          <b className={cot.published_at || cot.report_date ? undefined : 'ef-missing'}>{
            cot.published_at || cot.report_date
              ? new Date(`${cot.published_at || cot.report_date}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' })
              : '—'}</b>
        </div>

        {/* ---- rows 3-5: Economic growth / Inflation / Jobs market ---- */}
        <MacroCard top={327} height={229} title="Economic growth" headlineVerdict={verdictOf('Economic growth')} rows={ecoRows} />
        <MacroCard top={556} height={204} title="Inflation" headlineVerdict={verdictOf('Inflation')} rows={inflationRows} />
        <MacroCard top={760} height={231} title="Jobs market" headlineVerdict={verdictOf('Jobs market')} rows={jobsRows} />
      </div>
    </div>
  </div>;
}
