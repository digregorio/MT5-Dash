/* Trade Ideas — chart + transparent research levels (Top Setups group).
 *
 * Reference: pages/ … Trade Ideas ….html.  It pairs an EURUSD price chart
 * (Close, Trend Close, Trend + / Trend − bands, Target, Stop Loss, Entry-Min,
 * Entry-Max) with a "Top Setups Algo Bias" card.  This clone keeps the layout
 * but is explicit about provenance: the levels come from
 * `/api/assets/{symbol}/setup-plan`, a deterministic ATR/SMA calculation on
 * stored daily bars.  They are research levels — not an order, target price
 * forecast, position size, or recommendation.
 */
import { useEffect, useMemo, useState } from 'react';

const fmtDate = (iso, withYear = false) => {
  if (!iso) return '—';
  const stamp = new Date(`${String(iso).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(stamp.getTime())) return String(iso).slice(0, 10);
  return stamp.toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', ...(withYear ? { year: 'numeric' } : {}), timeZone: 'UTC',
  });
};
const biasColor = bias => (bias === 'Bullish' ? '#8ea8f5' : bias === 'Bearish' ? '#ee6262' : '#bdbdbd');
const algoBias = idea => (idea?.idea_state === 'aligned_bullish'
  ? 'Bullish'
  : idea?.idea_state === 'aligned_bearish'
    ? 'Bearish'
    : 'No data');

function LevelLabel({ x, width, y, text, color }) {
  return <g>
    <rect x={x} y={y - 8} width={width} height="16" fill={color} rx="1" opacity=".92" />
    <text x={x + width / 2} y={y + 3.5} textAnchor="middle" fill="#fff" fontSize="9.5" fontFamily="Roboto Mono, monospace">{text}</text>
  </g>;
}

function TradeChart({ plan }) {
  const [hover, setHover] = useState(null);
  const bars = plan.bars || [];
  useEffect(() => { setHover(null); }, [plan.symbol, plan.as_of]);

  const geometry = useMemo(() => {
    const width = 1240;
    const height = 560;
    const margin = { left: 18, right: 126, top: 18, bottom: 30 };
    const plotWidth = width - margin.left - margin.right;
    const plotHeight = height - margin.top - margin.bottom;
    const prices = [];
    bars.forEach(bar => {
      prices.push(bar.high, bar.low);
      if (bar.trend_plus != null) prices.push(bar.trend_plus);
      if (bar.trend_minus != null) prices.push(bar.trend_minus);
    });
    if (plan.setup_available) prices.push(plan.entry_zone.min, plan.entry_zone.max, plan.stop_idea, plan.target_idea);
    const min = Math.min(...prices);
    const max = Math.max(...prices);
    const pad = (max - min || Math.abs(max) * 0.01 || 1) * 0.055;
    const priceMin = min - pad;
    const priceMax = max + pad;
    const step = plotWidth / Math.max(1, bars.length);
    const x = index => margin.left + (index + 0.5) * step;
    const y = value => margin.top + ((priceMax - value) / (priceMax - priceMin || 1)) * plotHeight;
    return { width, height, margin, plotWidth, plotHeight, priceMin, priceMax, step, x, y };
  }, [bars, plan]);

  if (bars.length < 2) {
    return <div className="ef-ti-empty">Not enough stored daily bars for this chart.</div>;
  }

  const { width, height, margin, plotWidth, plotHeight, priceMin, priceMax, step, x, y } = geometry;
  const precision = plan.precision ?? 4;
  const fmt = value => (value == null ? '—' : Number(value).toFixed(precision));
  const last = bars[bars.length - 1];
  const bodyWidth = Math.max(1.4, Math.min(10, step * 0.58));
  const ticks = Array.from({ length: 5 }, (_, index) => priceMin + ((priceMax - priceMin) * index) / 4);
  const xTicks = Array.from({ length: 5 }, (_, index) => Math.round(((bars.length - 1) * index) / 4));
  const hovered = hover == null ? null : bars[hover];

  const upper = bars.map((bar, index) => ({ value: bar.trend_plus, index })).filter(item => item.value != null);
  const lower = bars.map((bar, index) => ({ value: bar.trend_minus, index })).filter(item => item.value != null);
  const bandPath = upper.length > 1 && lower.length > 1
    ? `${upper.map((item, index) => `${index === 0 ? 'M' : 'L'}${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ')} ${[...lower].reverse().map(item => `L${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ')} Z`
    : '';
  const trendPath = bars
    .map((bar, index) => ({ value: bar.trend_close, index }))
    .filter(item => item.value != null)
    .map((item, index) => `${index === 0 ? 'M' : 'L'}${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ');

  const move = event => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const relative = ((event.clientX - rect.left) / rect.width) * width;
    setHover(Math.max(0, Math.min(bars.length - 1, Math.round((relative - margin.left) / step - 0.5))));
  };

  const entry = plan.setup_available ? plan.entry_zone : null;
  const levelRows = plan.setup_available ? [
    { value: plan.target_idea, label: `Target ${fmt(plan.target_idea)}`, color: '#2f6feb', text: '#e8f0ff' },
    { value: plan.stop_idea, label: `Stop ${fmt(plan.stop_idea)}`, color: '#b33838', text: '#ffecec' },
    { value: entry.max, label: `Entry-Max ${fmt(entry.max)}`, color: '#4b6f8f', text: '#eef7ff' },
    { value: entry.min, label: `Entry-Min ${fmt(entry.min)}`, color: '#3b5c77', text: '#eef7ff' },
  ] : [];

  return <div className="ef-ti-chart-wrap">
    <svg
      className="ef-ti-chart"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`${plan.symbol} price chart with derived research levels`}
      onMouseMove={move}
      onMouseLeave={() => setHover(null)}
    >
      <title>{plan.symbol} research chart</title>
      <desc>Daily candles, a trend channel, and deterministic entry, stop, and target research levels.</desc>
      <rect width={width} height={height} fill="#33323a" />

      {ticks.map(value => <g key={value}>
        <line x1={margin.left} x2={width - margin.right} y1={y(value)} y2={y(value)} stroke="#46444c" strokeWidth="1" />
        <text x={width - margin.right + 8} y={y(value) + 4} fill="#8f8d96" fontSize="10" fontFamily="Roboto Mono, monospace">{fmt(value)}</text>
      </g>)}
      <text x={margin.left} y={margin.top - 5} fill="#6f6d77" fontSize="10" letterSpacing=".8">PRICE</text>

      {bandPath && <path d={bandPath} fill="rgba(102,157,246,.11)" stroke="none" />}
      {bars.map((bar, index) => {
        const openY = y(bar.open);
        const closeY = y(bar.close);
        const color = bar.close >= bar.open ? '#669df6' : '#ef6261';
        return <g key={bar.date}>
          <line x1={x(index)} x2={x(index)} y1={y(bar.high)} y2={y(bar.low)} stroke={color} strokeWidth="1.1" opacity=".9" />
          <rect x={x(index) - bodyWidth / 2} y={Math.min(openY, closeY)} width={bodyWidth}
            height={Math.max(1, Math.abs(closeY - openY))} fill={bar.close >= bar.open ? color : '#2e2d33'}
            stroke={color} strokeWidth={bodyWidth < 2.5 ? 0.9 : 1.1} />
        </g>;
      })}

      {upper.length > 1 && <path d={upper.map((item, index) => `${index === 0 ? 'M' : 'L'}${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ')}
        fill="none" stroke="#669df6" strokeWidth="1" strokeDasharray="4 4" opacity=".75" />}
      {lower.length > 1 && <path d={lower.map((item, index) => `${index === 0 ? 'M' : 'L'}${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ')}
        fill="none" stroke="#669df6" strokeWidth="1" strokeDasharray="4 4" opacity=".55" />}
      {trendPath && <path d={trendPath} fill="none" stroke="#f7d774" strokeWidth="1.25" opacity=".9" />}

      {entry && <g>
        <rect x={margin.left} y={y(entry.max)} width={plotWidth} height={Math.max(1, y(entry.min) - y(entry.max))}
          fill="rgba(102,157,246,.16)" stroke="#4d7fb8" strokeWidth=".8" strokeDasharray="3 3" />
        <line x1={margin.left} x2={width - margin.right} y1={y(entry.min)} y2={y(entry.min)} stroke="#4d7fb8" strokeDasharray="4 3" />
        <line x1={margin.left} x2={width - margin.right} y1={y(entry.max)} y2={y(entry.max)} stroke="#4d7fb8" strokeDasharray="4 3" />
      </g>}
      {plan.setup_available && <g>
        <line x1={margin.left} x2={width - margin.right} y1={y(plan.target_idea)} y2={y(plan.target_idea)} stroke="#2f6feb" strokeWidth="1.4" />
        <line x1={margin.left} x2={width - margin.right} y1={y(plan.stop_idea)} y2={y(plan.stop_idea)} stroke="#b33838" strokeWidth="1.4" />
      </g>}

      {levelRows.map(row => <LevelLabel key={row.label} x={width - margin.right + 2} width={122}
        y={y(row.value)} text={row.label} color={row.color} />)}

      <g>
        <rect x={width - margin.right + 2} y={Math.max(margin.top, Math.min(height - margin.bottom - 16, y(last.close) - 8))} width="86" height="16" fill="#e8eaed" rx="1" />
        <text x={width - margin.right + 45} y={Math.max(margin.top, Math.min(height - margin.bottom - 16, y(last.close) - 8)) + 11.5}
          textAnchor="middle" fill="#232228" fontSize="10" fontFamily="Roboto Mono, monospace">{fmt(last.close)}</text>
      </g>

      {xTicks.map(index => <text key={index} x={x(index)} y={height - 9}
        textAnchor={index === 0 ? 'start' : index === bars.length - 1 ? 'end' : 'middle'}
        fill="#8f8d96" fontSize="10">{fmtDate(bars[index]?.date)}</text>)}

      {hover != null && hovered && <g pointerEvents="none">
        <line x1={x(hover)} x2={x(hover)} y1={margin.top} y2={height - margin.bottom} stroke="#fff" strokeDasharray="3 4" opacity=".42" />
        <circle cx={x(hover)} cy={y(hovered.close)} r="3.2" fill="#fff" />
      </g>}
    </svg>

    {hovered && <div className="ef-ti-tooltip" style={{ left: `${Math.min(76, Math.max(2, (x(hover) / width) * 100))}%` }}>
      <strong>{fmtDate(hovered.date, true)}</strong>
      <span>O {fmt(hovered.open)} · H {fmt(hovered.high)}</span>
      <span>L {fmt(hovered.low)} · C {fmt(hovered.close)}</span>
      <span style={{ color: '#f7d774' }}>Trend Close: {fmt(hovered.trend_close)}</span>
      <span style={{ color: '#8ea8f5' }}>Trend +: {fmt(hovered.trend_plus)} · Trend −: {fmt(hovered.trend_minus)}</span>
    </div>}
    <div className="ef-ti-chart-foot">
      <span className="ef-ti-legend"><i className="trend" /> Trend Close</span>
      <span className="ef-ti-legend"><i className="band" /> Trend ±</span>
      <span className="ef-ti-legend"><i className="entry" /> Entry zone</span>
      <span className="ef-ti-legend"><i className="target" /> Target</span>
      <span className="ef-ti-legend"><i className="stop" /> Stop</span>
      <span className="ef-ti-chart-asof">As of {fmtDate(plan.as_of, true)} · {plan.sessions} sessions · hover for values</span>
    </div>
  </div>;
}

export default function TradeIdeasPage({
  idea, plan, error, onRetry, rows, symbol, setSymbol,
}) {
  const symbols = (rows || [])
    .map(row => ({ symbol: row.instrument.symbol, name: row.instrument.name }))
    .sort((a, b) => a.symbol.localeCompare(b.symbol));
  const control = <label className="ef-ti-field">Symbol
    <select value={symbol} onChange={event => setSymbol(event.target.value)}>
      {symbols.length === 0 && <option value={symbol}>{symbol}</option>}
      {symbols.map(item => <option key={item.symbol} value={item.symbol}>{item.symbol} · {item.name}</option>)}
    </select>
  </label>;

  if (!plan) {
    return <div className="ef-ti-page">
      <header className="ef-ti-head">
        <div className="ef-ti-title"><h1>Trade Ideas</h1><small>Chart, trend context and transparent research levels</small></div>
        {control}
      </header>
      <div className={`ef-ti-status${error ? ' error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
        <strong>{error ? 'Trade Ideas unavailable' : 'Loading chart and levels…'}</strong>
        <span>{error || `Computing research levels for ${symbol} from stored daily bars.`}</span>
        {error && <button type="button" onClick={onRetry}>Retry</button>}
      </div>
    </div>;
  }

  const technical = plan.technical_bias;
  const algorithmic = algoBias(idea);
  const entry = plan.entry_zone;
  const precision = plan.precision ?? 4;
  const fmt = value => (value == null ? '—' : Number(value).toFixed(precision));
  const setupTone = plan.setup_available ? (technical === 'Bullish' ? 'bullish' : 'bearish') : 'neutral';
  const conditions = idea?.conditions || [];
  const met = conditions.filter(condition => condition.met).length;

  return <div className="ef-ti-page">
    <header className="ef-ti-head">
      <div className="ef-ti-title">
        <h1>Trade Ideas</h1>
        <small>{plan.name} ({plan.symbol}) · {fmtDate(plan.as_of, true)} · research view, not an order</small>
      </div>
      <div className="ef-ti-head-controls">
        {control}
        <span className={`ef-ti-status-chip ${plan.status}`}>{plan.status.toUpperCase()}</span>
      </div>
    </header>

    <div className="ef-ti-layout">
      <section className="ef-ti-chart-card" aria-label={`${plan.symbol} price chart`}>
        <div className="ef-ti-card-head">
          <div>
            <h2>{plan.symbol} price with trend channel</h2>
            <span>Levels are deterministic arithmetic on stored daily bars — never a recommendation.</span>
          </div>
          <div className="ef-ti-close"><span>Latest close</span><strong>{fmt(plan.latest_close)}</strong></div>
        </div>
        <TradeChart plan={plan} />
      </section>

      <aside className={`ef-ti-side ${setupTone}`} aria-label="Trade idea summary">
        <div className="ef-ti-side-head">
          <span>Technical Bias</span>
          <strong style={{ color: biasColor(technical) }}>{technical}</strong>
          <small>Daily SMA(3) vs SMA(14)</small>
        </div>
        <div className="ef-ti-algo">
          <span>Top Setups Algo Bias</span>
          <strong style={{ color: biasColor(algorithmic) }}>{algorithmic}</strong>
          <small>{idea ? (idea.headline || `idea state: ${idea.idea_state}`) : 'Waiting for the rules-based read'}</small>
        </div>

        {plan.setup_available && entry ? <div className="ef-ti-levels">
          <div className="ef-ti-level entry">
            <span>Entry Zone</span>
            <strong>{fmt(entry.min)} <em>to</em> {fmt(entry.max)}</strong>
            <small>Pullback band · {fmt(entry.max - entry.min)} wide</small>
          </div>
          <div className="ef-ti-level stop">
            <span>Stop idea</span>
            <strong>{fmt(plan.stop_idea)}</strong>
            <small>Beyond the far side of the entry band</small>
          </div>
          <div className="ef-ti-level target">
            <span>Target idea</span>
            <strong>{fmt(plan.target_idea)}</strong>
            <small>Fixed ATR multiple from entry midpoint</small>
          </div>
        </div> : <div className="ef-ti-no-setup">
          <strong>No directional setup</strong>
          <span>The SMA(3) / SMA(14) read is neutral, so no entry, stop, or target is published. The chart keeps the trend channel for context.</span>
        </div>}

        <div className="ef-ti-metrics">
          <div><span>ATR(14)</span><strong>{fmt(plan.atr)}</strong></div>
          <div><span>Reward / risk</span><strong>{plan.reward_risk == null ? '—' : `${plan.reward_risk.toFixed(2)} : 1`}</strong></div>
          <div><span>History source</span><strong>{plan.source}</strong></div>
        </div>

        <p className="ef-ti-disclaimer"><strong>Not advice.</strong> {plan.not_advice_note}</p>
      </aside>
    </div>

    <div className="ef-ti-lower">
      <section className="ef-ti-panel">
        <div className="ef-ti-panel-head">
          <div><span>Rules-based read</span><h2>Conditions</h2></div>
          <span>{met}/{conditions.length} met</span>
        </div>
        {conditions.length ? <div className="ef-ti-conditions">
          {conditions.map(condition => <div key={condition.factor} className={condition.met ? 'met' : ''}>
            <span>{condition.factor}</span>
            <strong>{condition.current}</strong>
            <small>{condition.requirement}</small>
            <i>{condition.met ? 'MET' : 'NOT MET'}</i>
          </div>)}
        </div> : <p className="ef-ti-muted">{idea ? 'No conditions were returned for this symbol.' : 'The rules-based read did not load; levels still come from stored bars.'}</p>}
      </section>

      <section className="ef-ti-panel ef-ti-method">
        <div className="ef-ti-panel-head"><div><span>Reproducible inputs</span><h2>Method & coverage</h2></div></div>
        <dl>
          <div><dt>Direction</dt><dd>{plan.inputs?.direction}</dd></div>
          <div><dt>Volatility</dt><dd>{plan.inputs?.volatility}</dd></div>
          <div><dt>Entry width</dt><dd>{plan.inputs?.entry_width_atr} × ATR</dd></div>
          <div><dt>Stop buffer</dt><dd>{plan.inputs?.stop_buffer_atr} × ATR</dd></div>
          <div><dt>Target distance</dt><dd>{plan.inputs?.target_atr} × ATR</dd></div>
          <div><dt>Trend band</dt><dd>±{plan.inputs?.band_atr} × ATR around SMA(20)</dd></div>
        </dl>
        <p>{plan.method_note}</p>
      </section>
    </div>
  </div>;
}
