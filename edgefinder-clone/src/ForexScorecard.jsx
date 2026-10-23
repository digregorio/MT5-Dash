/* Forex Scorecard — replica of `pages/Forex Scorecard` (29 captures, 22/10/2026).
 *
 * What the reference page is (decoded by scripts/extract_forex_scorecard_reference.py,
 * locked by tests/test_forex_scorecard_reference.py): six comparison cards that
 * are the six group sums of the pair's Top Setups row, an EdgeFinder Bias gauge
 * that is their total, a Symbol list that prints the same total for every pair,
 * the 7-day / 90-day average daily move and a 30-day bar chart of the score.
 *
 * This canvas renders `pack.fx_scorecard` and nothing else. Every number, word,
 * gauge fill and colour class is computed once, by api/fx_scorecard_service.py,
 * from the pair's row of the shared Top Setups table — so this page, the Top
 * Setups / Compact / Macro Only tables and the Asset Scorecard cannot print two
 * values for the same pair. Nothing here derives a reading.
 *
 * Geometry is the reference's own, in reference pixels: the report occupies
 * x 58…1533, y 15…857 of the vendor's 1600×900 page. The vendor's Target 1/2/3
 * table sits at y 1078, below the page, where its report area clips it
 * (`.reportArea{overflow:hidden}`), so it is not drawn here either.
 *
 * Deliberate departures, each so that no text prints over another:
 * - the reference hides each table label under an opaque shape and prints a
 *   caption on top ("Current month's 10yr seasonality" over "Seasonality");
 *   the clone prints the visible caption once, as the row label;
 * - the reference floats the "Crowd Bias" label 34 px left of its card frame;
 *   the clone keeps the value cell where it is and the label inside the card;
 * - the UTC TIME cell (the reference's query time; here the response's
 *   `generated_at`) is trimmed 8 px so it does not cover the Technical Signal
 *   headline, and also names the time the Top Setups table was computed, since
 *   the vendor's "data last updated" footer is page chrome the clone does not
 *   draw.
 */
import { useEffect, useId, useRef, useState } from 'react';

const FX_OFF_X = 58;
const FX_OFF_Y = 15;
const FX_W = 1475;
const FX_H = 842;

const place = (top, left, width, height) => ({
  position: 'absolute', top: top - FX_OFF_Y, left: left - FX_OFF_X, width, height,
});

/* Word classes. Bullish blue / Bearish red everywhere; Neutral is a grey block
   on the headline cards and the EdgeFinder Bias, plain text inside the
   sub-row tables — exactly as the captures colour them. */
const wordTone = word => {
  if (!word || word === 'No data') return 'missing';
  if (/bull/i.test(word)) return 'bull';
  if (/bear/i.test(word)) return 'bear';
  return 'neutral';
};

/* Lighthouse-gauge palette read from the captures: [280° track, value arc]. */
const GAUGE_PALETTE = {
  bull: ['#c5cae9', '#3f48cc'],
  bear: ['#ef6261', '#f4c7c3'],
  neutral: ['#4b4952', '#4b4952'],
  over: ['#ffffff', '#b7b7b7'],
  missing: ['#3b3941', '#3b3941'],
};

const utcStamp = stamp => {
  if (!stamp) return null;
  const date = new Date(stamp);
  if (Number.isNaN(date.getTime())) return null;
  return date.toLocaleString('en-US', {
    month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', second: '2-digit', timeZone: 'UTC',
  });
};

const signed = value => (value > 0 ? `+${value}` : `${value}`);

/* Looker `lighthouse` gauge: a 280° track opening at the bottom, filled from
   the left end by (value + range) / 2·range. The bias gauge is drawn with the
   reference's thicker ring (r 47.5, stroke 25), the cards with r 50, stroke 20. */
function FxGauge({ top, left, size, value, fraction, tone, range, label, big = false }) {
  const radius = big ? 47.5 : 50;
  const stroke = big ? 25 : 20;
  const circumference = 2 * Math.PI * radius;
  const track = (circumference * 280) / 360;
  const fill = typeof fraction === 'number' ? Math.max(0, Math.min(1, fraction)) : 0;
  const [background, arc] = GAUGE_PALETTE[tone] || GAUGE_PALETTE.missing;
  const description = value == null
    ? `${label}: no data`
    : `${label}: ${signed(value)} on the −${range}…+${range} gauge${tone === 'over' ? ' (beyond the gauge maximum)' : ''}`;
  return <div className="fx-gauge" style={place(top, left, size, size)} role="img" aria-label={description} title={description}>
    <svg viewBox="0 0 120 120" aria-hidden="true" focusable="false">
      <circle cx="60" cy="60" r={radius} fill="none" stroke={background} strokeWidth={stroke}
        strokeDasharray={circumference} strokeDashoffset={circumference - track} transform="rotate(130 60 60)" />
      {fill > 0 ? <circle cx="60" cy="60" r={radius} fill="none" stroke={arc} strokeWidth={stroke}
        strokeDasharray={circumference} strokeDashoffset={circumference - track * fill} transform="rotate(130 60 60)" /> : null}
    </svg>
    <span className={`fx-gauge-value${value == null ? ' fx-gauge-empty' : ''}`} style={{ fontSize: value == null ? 14 : big ? 34 : 30 }} aria-hidden="true">
      {value == null ? 'No data' : value}
    </span>
  </div>;
}

/* Headline card (reference 321×76): the title band over the solid word cell. */
function FxHeadline({ top, left, width, height, title, word, note }) {
  const tone = wordTone(word);
  return <div className="fx-head" style={place(top, left, width, height)} title={note || undefined}>
    <h2 className="fx-head-title">{title}</h2>
    <div className={`fx-head-word fx-tone-${tone}`}>{word || 'No data'}</div>
  </div>;
}

/* Label / word table. `rows` carry their visible label, the printed word (or a
   sentence for "Crowd Bias") and the provenance note shown as a tooltip. */
function FxRows({ top, left, width, height, labelWidth, rows, caption }) {
  const rowHeight = height / Math.max(1, rows.length);
  return <table className="fx-rows" style={place(top, left, width, height)}>
    {caption ? <caption className="fx-sr">{caption}</caption> : null}
    <tbody>
      {rows.map(row => {
        const tone = row.text != null ? 'text' : wordTone(row.word);
        return <tr key={row.key} style={{ height: rowHeight }} title={row.note || undefined}>
          <th scope="row" style={{ width: labelWidth }}>{row.label}</th>
          <td className={`fx-cell fx-tone-${tone}`}>{row.text ?? row.word ?? 'No data'}</td>
        </tr>;
      })}
    </tbody>
  </table>;
}

/* The Symbol control. On the reference its drop-down IS the leaderboard: every
   pair with its EdgeFinder score, in the table's ranking order (37 px rows). */
function FxSymbolControl({ symbol, items, onSelect }) {
  const [open, setOpen] = useState(false);
  const [active, setActive] = useState(0);
  const buttonRef = useRef(null);
  const listRef = useRef(null);
  const listId = useId();
  const selectedIndex = Math.max(0, items.findIndex(item => item.symbol === symbol));

  useEffect(() => {
    if (!open) return undefined;
    setActive(selectedIndex);
    listRef.current?.focus();
    const close = event => {
      if (!listRef.current?.contains(event.target) && !buttonRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener('mousedown', close);
    return () => document.removeEventListener('mousedown', close);
    // The active row resets only when the list opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  useEffect(() => {
    if (!open) return;
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView?.({ block: 'nearest' });
  }, [open, active]);

  const choose = index => {
    const item = items[index];
    setOpen(false);
    buttonRef.current?.focus();
    if (item && item.symbol !== symbol) onSelect?.(item.symbol);
  };
  const onButtonKey = event => {
    if (['ArrowDown', 'ArrowUp', 'Enter', ' '].includes(event.key)) {
      event.preventDefault();
      setOpen(true);
    }
  };
  const onListKey = event => {
    const last = items.length - 1;
    const moves = { ArrowDown: index => Math.min(last, index + 1), ArrowUp: index => Math.max(0, index - 1), Home: () => 0, End: () => last };
    if (moves[event.key]) {
      event.preventDefault();
      setActive(moves[event.key]);
    } else if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      choose(active);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
      buttonRef.current?.focus();
    } else if (event.key === 'Tab') {
      setOpen(false);
    }
  };

  return <>
    <button
      ref={buttonRef}
      type="button"
      className="fx-symbol"
      style={place(83, 79, 365, 39)}
      aria-haspopup="listbox"
      aria-expanded={open}
      aria-controls={open ? listId : undefined}
      aria-label={`Symbol: ${symbol}. Open the list of ${items.length} pairs ranked by EdgeFinder score`}
      onClick={() => setOpen(value => !value)}
      onKeyDown={onButtonKey}
    >
      <span className="fx-symbol-text">Symbol : {symbol} (1)</span>
      <span className="fx-symbol-caret" aria-hidden="true">▼</span>
    </button>
    {open ? <ul
      ref={listRef}
      id={listId}
      role="listbox"
      tabIndex={-1}
      className="fx-symbol-list"
      style={place(122, 79, 365, Math.min(items.length, 12) * 37)}
      aria-label="EdgeFinder score per pair"
      aria-activedescendant={items.length ? `${listId}-${active}` : undefined}
      onKeyDown={onListKey}
    >
      {items.map((item, index) => <li
        key={item.symbol}
        id={`${listId}-${index}`}
        data-index={index}
        role="option"
        aria-selected={item.symbol === symbol}
        className={`fx-symbol-item${index === active ? ' fx-active' : ''}${item.symbol === symbol ? ' fx-selected' : ''}`}
        onMouseEnter={() => setActive(index)}
        onClick={() => choose(index)}
      >
        <span>{item.symbol}</span>
        <b>{item.score ?? '—'}</b>
      </li>)}
    </ul> : null}
  </>;
}

/* "EdgeFinder score over time" — the reference chart drawn at its own scale:
   plot x 25…383, y 37…239 of a 417×288 widget, zero at y 138, 8.375 px per
   point (±12 at the dashed lines), Bullish / Bearish bands from ±5 to ±12,
   white bars with a black outline, a date label every fourth bar. */
const PLOT = { left: 25, right: 383, zero: 138, perPoint: 100.5 / 12 };

function FxScoreChart({ top, left, width, height, history }) {
  const points = history?.points || [];
  const days = history?.days || points.length || 30;
  const stored = history?.stored ?? points.filter(point => point.score != null).length;
  const slot = (PLOT.right - PLOT.left) / Math.max(1, days);
  const y = value => PLOT.zero - value * PLOT.perPoint;
  const label = date => new Date(`${date}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' });
  const first = points[0]?.date;
  const last = points.at(-1)?.date;
  const summary = `EdgeFinder score over time: ${stored} of ${days} sessions stored${first ? ` between ${label(first)} and ${label(last)}` : ''}.`;
  return <div className="fx-chart" style={place(top, left, width, height)} title={history?.basis || undefined}>
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={summary}>
      <rect x={PLOT.left} y={y(-5)} width={PLOT.right - PLOT.left} height={y(-12) - y(-5)} fill="#ee6262" fillOpacity="0.5" />
      <rect x={PLOT.left} y={y(12)} width={PLOT.right - PLOT.left} height={y(5) - y(12)} fill="#3f48cc" fillOpacity="0.5" />
      {points.map((point, index) => {
        if (point.score == null) return null;
        const x = PLOT.left + index * slot + 1;
        const barTop = Math.max(2, Math.min(y(point.score), PLOT.zero));
        const barBottom = Math.min(height - 2, Math.max(y(point.score), PLOT.zero));
        return <rect key={point.date} x={x} y={barTop} width={Math.max(2, slot - 1)} height={Math.max(0.5, barBottom - barTop)}
          fill="#ffffff" stroke="#000000" strokeWidth="1">
          <title>{`${label(point.date)}: ${signed(point.score)}`}</title>
        </rect>;
      })}
      <rect x={PLOT.left} y={238} width={PLOT.right - PLOT.left} height={1} fill="#bdbdbd" />
      <path d={`M${PLOT.left},${PLOT.zero}L${PLOT.right},${PLOT.zero}`} stroke="#ffffff" strokeWidth="4" fill="none" />
      {[-5, -12, 5, 12].map(level => <path key={level} d={`M${PLOT.left},${y(level)}L${PLOT.right},${y(level)}`}
        stroke="#ffffff" strokeWidth="1" strokeDasharray="10,2" fill="none" />)}
      {points.map((point, index) => (index % 4 === 0
        ? <text key={`label-${point.date}`} x={PLOT.left + (index + 0.5) * slot + 3.3} y={256.85} textAnchor="end" fontSize="16"
          fill="#bdbdbd" transform={`rotate(-30 ${PLOT.left + (index + 0.5) * slot + 3.3} 256.85)`}>{label(point.date)}</text>
        : null))}
      <rect x={PLOT.left} y={220.5} width={46} height={15} rx="1" fill="#ee6262" fillOpacity="0.6" />
      <text x={29} y={231.85} fontSize="11" fill="#000000">Bearish</text>
      <rect x={PLOT.left} y={40.5} width={42} height={15} rx="1" fill="#3f48cc" fillOpacity="0.6" />
      <text x={29} y={51.85} fontSize="11" fill="#000000">Bullish</text>
      <text x={18.1} y={PLOT.zero} textAnchor="middle" fontSize="16" fontStyle="italic" fill="#bdbdbd"
        transform={`rotate(-90 18.1 ${PLOT.zero})`}>Score</text>
      {stored === 0 ? <text x={(PLOT.left + PLOT.right) / 2} y={PLOT.zero - 14} textAnchor="middle" fontSize="13" fill="#bdbdbd">
        No stored session yet
      </text> : null}
    </svg>
    <span className="fx-chart-count">{`${stored} of ${days} sessions stored`}</span>
  </div>;
}

/* Recent realized volatility (reference 365×108, a transposed table): the band
   word, the 7-day move on blue (above the 90-day one) or red, the 90-day move. */
function FxVolatility({ volatility }) {
  const vol = volatility || {};
  const live = vol.status === 'live';
  const percent = value => (value == null ? 'No data' : `${value}%`);
  const sevenTone = !live ? 'missing' : vol.seven_day_above ? 'bull' : 'bear';
  const note = live ? `${vol.method} Ratio ${vol.ratio_pct}% on the closes to ${vol.sample_end}.` : (vol.reason || 'No daily closes stored.');
  return <table className="fx-rows fx-vol" style={place(438, 77, 365, 108)} title={note}>
    <caption className="fx-sr">Recent realized volatility</caption>
    <tbody>
      <tr style={{ height: 35 }}><th scope="row" style={{ width: 239 }}>Recent realized volatility</th>
        <td className={`fx-cell fx-tone-${live ? 'text' : 'missing'}`}>{live ? vol.band : 'No data'}</td></tr>
      <tr style={{ height: 35 }}><th scope="row">Avg. daily move (7 days)</th>
        <td className={`fx-cell fx-tone-${sevenTone}`}>{percent(vol.avg_move_7d_pct)}</td></tr>
      <tr style={{ height: 38 }}><th scope="row">Avg. daily move (90 days)</th>
        <td className={`fx-cell fx-tone-${live ? 'text' : 'missing'}`}>{percent(vol.avg_move_90d_pct)}</td></tr>
    </tbody>
  </table>;
}

function FxUtcTime({ servedAt, computedAt, stale }) {
  const served = utcStamp(servedAt);
  const computed = utcStamp(computedAt);
  return <div className="fx-utc" style={place(15, 545, 176, 68)}
    title={`Served ${served || '—'} UTC. The Top Setups table these readings come from was computed ${computed || '—'} UTC${stale ? ' and is past its refresh window' : ''}.`}>
    <span className="fx-utc-label">UTC TIME</span>
    <span className="fx-utc-value">{served || 'No data'}</span>
    <span className={`fx-utc-data${stale ? ' fx-utc-stale' : ''}`}>{stale ? 'Stale table · ' : 'Data '}{computed || '—'}</span>
  </div>;
}

function Status({ wrap, title, detail, error, onRetry }) {
  return <div className="ef-report" ref={wrap}>
    <div className={`ef-status${error ? ' ef-status-error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
      <span className="ef-status-title">{title}</span>
      <span className="ef-status-detail">{detail}</span>
      {error && onRetry ? <button type="button" className="ef-status-btn" onClick={onRetry}>Retry</button> : null}
    </div>
  </div>;
}

/* Sub-row → table row. The visible label is the reference's caption. */
const asRows = (subrows = []) => subrows.map(row => ({
  key: row.key, label: row.caption || row.label, word: row.word, text: row.text, note: row.note,
}));

const cardNote = (card, extra = '') => card
  ? `${card.title}: ${card.mark == null ? 'no data' : signed(card.mark)} = ${card.columns.join(' + ')} of the pair's Top Setups row (gauge range ±${card.gauge_range}).${extra}`
  : '';

export default function ForexScorecard({ pack, symbols = [], onSelect, error, onRetry }) {
  const wrap = useRef(null);
  const [scale, setScale] = useState(1);
  const fx = pack?.fx_scorecard || null;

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

  if (!pack) {
    return <Status wrap={wrap} error={error} onRetry={onRetry}
      title={error ? 'Forex Scorecard unavailable' : 'Loading Forex Scorecard…'}
      detail={error
        ? `The scorecard pack did not load (${error}). The API answered slowly, was unreachable, or returned an error.`
        : 'Fetching the pair’s row of the Top Setups table…'} />;
  }
  if (!fx) {
    return <div className="ef-report" ref={wrap}>
      <div className="ef-status" role="status" aria-live="polite">
        <span className="ef-status-title">{`No Forex Scorecard for ${pack.symbol}`}</span>
        <span className="ef-status-detail">
          The Forex Scorecard prints the currency pairs of the Top Setups table, and {pack.symbol} has no forex row in it
          (or the table could not be read). Pick a pair:
        </span>
        <label className="fx-fallback">
          <span className="fx-sr">Currency pair</span>
          <select className="ef-status-btn" value="" onChange={event => event.target.value && onSelect?.(event.target.value)}>
            <option value="">Choose a pair…</option>
            {symbols.map(symbol => <option key={symbol} value={symbol}>{symbol}</option>)}
          </select>
        </label>
      </div>
    </div>;
  }

  const { cards, subrows, bias } = fx;
  const crowd = fx.inputs?.crowd;
  const crowdFlag = crowd && crowd.status && crowd.status !== 'live' ? ` Crowd source status: ${crowd.status}.` : '';
  const identity = fx.identity?.six_card_sum == null
    ? 'One card has no reading, so the six-card sum is not printed.'
    : `Six cards ${Object.values(cards).map(card => signed(card.mark)).join(' ')} = ${signed(fx.identity.six_card_sum)}; Top Setups score ${bias.total == null ? '—' : signed(bias.total)}.`;

  return <div className="ef-report" ref={wrap}>
    <div className="ef-canvas" style={{ width: FX_W * scale, height: FX_H * scale }}>
      <div className="ef-stage fx-stage" style={{ width: FX_W, height: FX_H, transform: `scale(${scale})` }}
        data-symbol={fx.symbol} data-source={fx.source}>
        <h1 className="fx-sr">{`Forex Scorecard — ${fx.symbol}`}</h1>

        {/* ---- panels: the left column and the six card frames ---- */}
        <div className="fx-panel" style={place(73, 58, 401, 784)} />
        {[[73, 476], [73, 834], [74, 1192], [474, 476], [474, 834], [474, 1192]].map(([top, left]) =>
          <div key={`${top}-${left}`} className="fx-panel fx-panel-card" style={place(top, left, 341, 383)} />)}

        <FxUtcTime servedAt={pack.generated_at} computedAt={fx.computed_at} stale={fx.stale} />

        {/* ---- left column: EdgeFinder Bias, realized volatility, score history ---- */}
        <FxGauge top={143} left={160} size={204} big value={bias.total} fraction={bias.gauge_fraction} tone={bias.tone}
          range={bias.gauge_range} label="EdgeFinder Bias" />
        <div className="fx-bias" style={place(350, 79, 365, 84)} title={`${identity} The verdict is the five-band reading of the score (|score| ≤ 3 Neutral, 4…6 directional, ≥ 7 Very).`}>
          <h2 className="fx-bias-title">EdgeFinder Bias</h2>
          <div className={`fx-bias-word fx-tone-${wordTone(bias.word)}`}>{bias.word || 'No data'}</div>
        </div>
        <FxVolatility volatility={fx.volatility} />
        <h2 className="fx-chart-title" style={place(555, 83, 359, 43)}>EdgeFinder score over time</h2>
        <FxScoreChart top={562} left={58} width={417} height={288} history={fx.history} />

        {/* ---- Technical ---- */}
        <FxHeadline top={83} left={485} width={321} height={76} title="Technical Signal" word={cards.technical.word} note={cardNote(cards.technical)} />
        <FxGauge top={191} left={576} size={140} value={cards.technical.mark} fraction={cards.technical.gauge_fraction}
          tone={cards.technical.tone} range={cards.technical.gauge_range} label="Technical Signal" />
        <FxRows top={361} left={487} width={321} height={84} labelWidth={184} rows={asRows(subrows.technical)} caption="Technical Signal readings" />

        {/* ---- Institutional activity (COT) ---- */}
        <FxHeadline top={83} left={843} width={321} height={76} title="Institutional Activity (COT)" word={cards.cot.word} note={cardNote(cards.cot)} />
        <FxGauge top={191} left={940} size={137} value={cards.cot.mark} fraction={cards.cot.gauge_fraction}
          tone={cards.cot.tone} range={cards.cot.gauge_range} label="Institutional Activity (COT)" />
        <FxRows top={363} left={833} width={332} height={35} labelWidth={130} rows={asRows(subrows.cot.slice(0, 1))} caption="COT net positioning" />
        <FxRows top={398} left={836} width={329} height={32} labelWidth={131} rows={asRows(subrows.cot.slice(1, 2))} caption="COT weekly change" />

        {/* ---- Sentiment ---- */}
        <FxHeadline top={83} left={1203} width={320} height={76} title="Sentiment Bias" word={cards.sentiment.word} note={cardNote(cards.sentiment, crowdFlag)} />
        <FxGauge top={191} left={1294} size={137} value={cards.sentiment.mark} fraction={cards.sentiment.gauge_fraction}
          tone={cards.sentiment.tone} range={cards.sentiment.gauge_range} label="Sentiment Bias" />
        <FxRows top={363} left={1202} width={321} height={39} labelWidth={171} rows={asRows(subrows.sentiment.slice(0, 1))} caption="Retail sentiment" />
        <FxRows top={407} left={1202} width={321} height={35} labelWidth={164} rows={asRows(subrows.sentiment.slice(1, 2))} caption="Crowd bias" />

        {/* ---- Eco growth ---- */}
        <FxHeadline top={486} left={486} width={320} height={76} title="Eco Growth Comparison" word={cards.eco.word} note={cardNote(cards.eco)} />
        <FxGauge top={570} left={577} size={130} value={cards.eco.mark} fraction={cards.eco.gauge_fraction}
          tone={cards.eco.tone} range={cards.eco.gauge_range} label="Eco Growth Comparison" />
        <FxRows top={691} left={485} width={321} height={166} labelWidth={196} rows={asRows(subrows.eco)} caption="Eco growth readings" />

        {/* ---- Jobs market ---- */}
        <FxHeadline top={486} left={844} width={320} height={76} title="Jobs Market Comparison" word={cards.jobs.word} note={cardNote(cards.jobs)} />
        <FxGauge top={570} left={939} size={130} value={cards.jobs.mark} fraction={cards.jobs.gauge_fraction}
          tone={cards.jobs.tone} range={cards.jobs.gauge_range} label="Jobs Market Comparison" />
        <FxRows top={690} left={831} width={341} height={167} labelWidth={258} rows={asRows(subrows.jobs)} caption="Jobs market readings" />

        {/* ---- Inflation ---- */}
        <FxHeadline top={486} left={1203} width={320} height={76} title="Inflation Data Comparison" word={cards.inflation.word} note={cardNote(cards.inflation)} />
        <FxGauge top={570} left={1296} size={130} value={cards.inflation.mark} fraction={cards.inflation.gauge_fraction}
          tone={cards.inflation.tone} range={cards.inflation.gauge_range} label="Inflation Data Comparison" />
        <FxRows top={714} left={1203} width={321} height={135} labelWidth={195} rows={asRows(subrows.inflation)} caption="Inflation readings" />

        {/* Drawn last so the open list covers the panels below it. */}
        <FxSymbolControl symbol={fx.symbol} items={fx.leaderboard || []} onSelect={onSelect} />
      </div>
    </div>
  </div>;
}
