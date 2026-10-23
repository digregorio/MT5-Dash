/* Top Setups Indicator — daily OHLC vs. the persisted EdgeFinder score.
 *
 * Reference: pages/ … Top Setups Indicator ….html.  The original embeds an
 * external OHLC chart ("EURUSD daily chart vs. EdgeFinder Score") with:
 *   45 instruments, ranges 1M/3M/6M/1Y/All,
 *   SMA 3/14/20/50/100/200 toggles and ±4 score flip lines.
 *
 * Every mark here is derived from the payload returned by
 * `/api/assets/{symbol}/indicator`: stored daily bars, SMAs computed from those
 * closes, and score snapshots that were actually persisted.  Days without a
 * stored score are blank — the page never interpolates a synthetic score.
 */
import { useEffect, useMemo, useState } from 'react';

const RANGES = ['1M', '3M', '6M', '1Y', 'ALL'];
const MA_WINDOWS = [3, 14, 20, 50, 100, 200];
const MA_COLORS = {
  3: '#f9ab45',
  14: '#669df6',
  20: '#73d29a',
  50: '#c58af9',
  100: '#f7d774',
  200: '#ef6f6f',
};
const DAY = 86400000;

const fmtDate = (iso, withYear = false) => {
  if (!iso) return '—';
  const stamp = new Date(`${String(iso).slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(stamp.getTime())) return String(iso).slice(0, 10);
  return stamp.toLocaleDateString('en-US', {
    month: 'short', day: 'numeric', ...(withYear ? { year: 'numeric' } : {}), timeZone: 'UTC',
  });
};

const decimalsFor = close => {
  if (!Number.isFinite(close)) return 2;
  if (close >= 1000) return 2;
  if (close >= 100) return 3;
  if (close >= 10) return 4;
  return 5;
};

const toneForScore = value => (value == null ? '#8f8d96' : value >= 4 ? '#8ea8f5' : value <= -4 ? '#ee6262' : '#bdbdbd');

function Chart({ data, visibleMas, showFlips }) {
  const [hover, setHover] = useState(null);
  const bars = data.bars || [];

  useEffect(() => { setHover(null); }, [data.symbol, data.range, visibleMas.join(','), showFlips]);

  const geom = useMemo(() => {
    const width = 1240;
    const height = 680;
    const margin = { left: 18, right: 92, top: 18, bottom: 26 };
    const priceHeight = 432;
    const gap = 36;
    const scoreHeight = 156;
    const scoreTop = margin.top + priceHeight + gap;
    const plotWidth = width - margin.left - margin.right;

    const prices = [];
    bars.forEach(bar => {
      prices.push(bar.low, bar.high);
      visibleMas.forEach(window => {
        const value = bar.moving_averages?.[String(window)];
        if (value != null) prices.push(value);
      });
    });
    const minPrice = Math.min(...prices);
    const maxPrice = Math.max(...prices);
    const padding = (maxPrice - minPrice || Math.abs(maxPrice) * 0.01 || 1) * 0.045;
    const priceMin = minPrice - padding;
    const priceMax = maxPrice + padding;
    const step = plotWidth / Math.max(1, bars.length);
    const x = index => margin.left + (index + 0.5) * step;
    const y = value => margin.top + ((priceMax - value) / (priceMax - priceMin || 1)) * priceHeight;
    const scoreY = value => scoreTop + ((10 - value) / 20) * scoreHeight;

    return {
      width, height, margin, priceHeight, scoreTop, scoreHeight, plotWidth,
      priceMin, priceMax, step, x, y, scoreY,
    };
  }, [bars, visibleMas]);

  if (bars.length < 2) {
    return <div className="ef-ind-empty">Not enough stored daily bars to draw this range.</div>;
  }

  const { width, height, margin, priceHeight, scoreTop, scoreHeight, plotWidth, priceMin, priceMax, step, x, y, scoreY } = geom;
  const scoreByDate = new Map((data.score_series || []).map(point => [point.date, point.score]));
  const dateIndex = new Map(bars.map((bar, index) => [bar.date, index]));
  const scorePoints = (data.score_series || [])
    .map(point => ({ ...point, index: dateIndex.get(point.date) }))
    .filter(point => point.index != null);
  const last = bars[bars.length - 1];
  const precision = decimalsFor(last.close);
  const fmt = value => (value == null ? '—' : Number(value).toFixed(precision));
  const bodyWidth = Math.max(1, Math.min(9, step * 0.62));

  const priceTicks = Array.from({ length: 5 }, (_, index) => priceMin + ((priceMax - priceMin) * index) / 4);
  const scoreTicks = [-10, -4, 0, 4, 10];
  const xTickIndexes = Array.from({ length: 6 }, (_, index) => Math.round(((bars.length - 1) * index) / 5));
  /* Only join snapshots that are at most a weekend apart.  A straight line
     across a longer gap (or across a missing session) would imply observations
     the store does not have; the gap stays visibly empty instead. */
  const scoreSegments = scorePoints.reduce((segments, point, index) => {
    const previous = scorePoints[index - 1];
    const gapDays = previous ? (Date.parse(point.date) - Date.parse(previous.date)) / DAY : Infinity;
    if (!previous || gapDays > 3 || segments.length === 0) segments.push([point]);
    else segments[segments.length - 1].push(point);
    return segments;
  }, []);
  const hovered = hover == null ? null : bars[hover];

  const move = event => {
    const rect = event.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const relative = ((event.clientX - rect.left) / rect.width) * width;
    const index = Math.round((relative - margin.left) / step - 0.5);
    setHover(Math.max(0, Math.min(bars.length - 1, index)));
  };

  return <div className="ef-ind-chart-wrap">
    <svg
      className="ef-ind-chart"
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label={`${data.symbol} daily candlestick chart with EdgeFinder score, ${data.range} range`}
      onMouseMove={move}
      onMouseLeave={() => setHover(null)}
    >
      <title>{data.symbol} daily OHLC and EdgeFinder score</title>
      <desc>Stored daily candles, selected simple moving averages, and score snapshots with ±4 flip thresholds.</desc>
      <rect x="0" y="0" width={width} height={height} fill="#33323a" />

      {/* price grid + right axis */}
      {priceTicks.map(value => <g key={`p-${value}`}>
        <line x1={margin.left} x2={width - margin.right} y1={y(value)} y2={y(value)} stroke="#46444c" strokeWidth="1" />
        <text x={width - margin.right + 8} y={y(value) + 4} fill="#8f8d96" fontSize="10" fontFamily="Roboto Mono, monospace">{fmt(value)}</text>
      </g>)}
      <text x={margin.left} y={margin.top - 5} fill="#6f6d77" fontSize="10" letterSpacing=".8">PRICE</text>

      {/* score panel background, zero line and reference thresholds */}
      <rect x={margin.left} y={scoreTop} width={plotWidth} height={scoreHeight} fill="#2e2d33" />
      {scoreTicks.map(value => <g key={`s-${value}`}>
        <line
          x1={margin.left}
          x2={width - margin.right}
          y1={scoreY(value)}
          y2={scoreY(value)}
          stroke={value === 0 ? '#5a5862' : Math.abs(value) === 4 && showFlips ? (value > 0 ? 'rgba(102,157,246,.62)' : 'rgba(238,98,98,.62)') : '#3f3d45'}
          strokeDasharray={Math.abs(value) === 4 && showFlips ? '5 5' : undefined}
        />
        <text x={width - margin.right + 8} y={scoreY(value) + 4} fill="#8f8d96" fontSize="10" fontFamily="Roboto Mono, monospace">{value > 0 ? `+${value}` : value}</text>
      </g>)}
      <text x={margin.left} y={scoreTop - 8} fill="#6f6d77" fontSize="10" letterSpacing=".8">EDGEFINDER SCORE · −10 TO +10</text>

      {/* score flip markers (stored-snapshot crossings only) */}
      {showFlips && (data.flips || []).map(flip => {
        const index = dateIndex.get(flip.date);
        if (index == null) return null;
        const color = flip.direction === 'bullish' ? '#669df6' : '#ef6261';
        return <g key={`flip-${flip.date}-${flip.threshold}`}>
          <line x1={x(index)} x2={x(index)} y1={scoreTop} y2={scoreTop + scoreHeight} stroke={color} strokeWidth="1" strokeDasharray="2 4" opacity=".7" />
          <circle cx={x(index)} cy={scoreY(flip.score)} r="2.4" fill={color} />
        </g>;
      })}

      {/* candles */}
      {bars.map((bar, index) => {
        const openY = y(bar.open);
        const closeY = y(bar.close);
        const color = bar.close >= bar.open ? '#669df6' : '#ef6261';
        return <g key={bar.date}>
          <line x1={x(index)} x2={x(index)} y1={y(bar.high)} y2={y(bar.low)} stroke={color} strokeWidth="1" opacity=".88" />
          <rect
            x={x(index) - bodyWidth / 2}
            y={Math.min(openY, closeY)}
            width={bodyWidth}
            height={Math.max(1, Math.abs(closeY - openY))}
            fill={bar.close >= bar.open ? color : '#2e2d33'}
            stroke={color}
            strokeWidth={bodyWidth < 2 ? 0.8 : 1}
          />
        </g>;
      })}

      {/* moving averages */}
      {visibleMas.map(window => {
        const points = bars
          .map((bar, index) => ({ value: bar.moving_averages?.[String(window)], index }))
          .filter(item => item.value != null);
        if (points.length < 2) return null;
        const path = points.map((item, index) => `${index === 0 ? 'M' : 'L'}${x(item.index).toFixed(2)},${y(item.value).toFixed(2)}`).join(' ');
        return <path key={`ma-${window}`} d={path} fill="none" stroke={MA_COLORS[window]} strokeWidth="1.35" opacity=".95" />;
      })}

      {/* latest close tag */}
      {(() => {
        const color = last.close >= last.open ? '#669df6' : '#ef6261';
        return <g>
          <line x1={margin.left} x2={width - margin.right} y1={y(last.close)} y2={y(last.close)} stroke={color} strokeDasharray="3 4" opacity=".55" />
          <rect x={width - margin.right + 2} y={y(last.close) - 8} width={78} height="16" fill={color} rx="1" />
          <text x={width - margin.right + 41} y={y(last.close) + 3.5} textAnchor="middle" fill="#fff" fontSize="10" fontFamily="Roboto Mono, monospace">{fmt(last.close)}</text>
        </g>;
      })()}

      {/* score line segments + snapshot dots; long gaps stay blank */}
      {scoreSegments.map(segment => {
        if (segment.length < 2) return null;
        const path = segment.map((point, index) => `${index === 0 ? 'M' : 'L'}${x(point.index).toFixed(2)},${scoreY(point.score).toFixed(2)}`).join(' ');
        return <path key={`seg-${segment[0].date}`} d={path} fill="none" stroke="#e8eaed" strokeWidth="1.4" />;
      })}
      {scorePoints.map(point => <circle
        key={`dot-${point.date}`}
        cx={x(point.index)}
        cy={scoreY(point.score)}
        r="2.5"
        fill={toneForScore(point.score)}
        stroke="#33323a"
        strokeWidth=".7"
      />)}

      {/* x labels */}
      {xTickIndexes.map(index => <text
        key={`x-${index}`}
        x={x(index)}
        y={height - 7}
        textAnchor={index === 0 ? 'start' : index === bars.length - 1 ? 'end' : 'middle'}
        fill="#8f8d96"
        fontSize="10"
      >{fmtDate(bars[index]?.date)}</text>)}

      {/* crosshair */}
      {hover != null && hovered && <g pointerEvents="none">
        <line x1={x(hover)} x2={x(hover)} y1={margin.top} y2={scoreTop + scoreHeight} stroke="#f9f9f9" strokeDasharray="3 4" opacity=".45" />
        <line x1={margin.left} x2={width - margin.right} y1={y(hovered.close)} y2={y(hovered.close)} stroke="#f9f9f9" strokeDasharray="2 4" opacity=".28" />
        <circle cx={x(hover)} cy={scoreY(scoreByDate.get(hovered.date) ?? 0)} r="3.3" fill="#fff" />
      </g>}
    </svg>

    {hovered && <div
      className="ef-ind-tooltip"
      style={{ left: `${Math.min(76, Math.max(2, (x(hover) / width) * 100))}%` }}
    >
      <strong>{fmtDate(hovered.date, true)}</strong>
      <span>O {fmt(hovered.open)} · H {fmt(hovered.high)}</span>
      <span>L {fmt(hovered.low)} · C {fmt(hovered.close)}</span>
      {visibleMas.map(window => hovered.moving_averages?.[String(window)] != null &&
        <span key={`tip-ma-${window}`} style={{ color: MA_COLORS[window] }}>SMA {window}: {fmt(hovered.moving_averages[String(window)])}</span>)}
      <span style={{ color: toneForScore(scoreByDate.get(hovered.date)) }}>
        Score: {scoreByDate.get(hovered.date) == null ? 'no stored snapshot' : `${scoreByDate.get(hovered.date) > 0 ? '+' : ''}${scoreByDate.get(hovered.date)}`}
      </span>
    </div>}
    <div className="ef-ind-axis-note">Source: stored daily bars + score snapshots · {bars.length} sessions · hover for values</div>
  </div>;
}

export default function TopSetupsIndicator({
  data, error, onRetry, range, setRange, rows, symbol, setSymbol,
}) {
  const [visibleMas, setVisibleMas] = useState([20, 50]);
  const [showFlips, setShowFlips] = useState(true);

  const symbols = (rows || [])
    .map(row => ({ symbol: row.instrument.symbol, name: row.instrument.name, assetClass: row.instrument.asset_class }))
    .sort((a, b) => a.symbol.localeCompare(b.symbol));

  if (!data) {
    return <div className="ef-ind-page">
      <header className="ef-ind-head">
        <div className="ef-ind-title"><h1>Top Setups Indicator</h1><small>{symbol} · daily chart vs. EdgeFinder Score</small></div>
        <div className="ef-ind-controls">
          <label className="ef-ind-field">Symbol
            <select value={symbol} onChange={event => setSymbol(event.target.value)}>
              {symbols.length === 0 && <option value={symbol}>{symbol}</option>}
              {symbols.map(item => <option key={item.symbol} value={item.symbol}>{item.symbol} · {item.name}</option>)}
            </select>
          </label>
          <div className="ef-ind-ranges" role="group" aria-label="Date range">
            {RANGES.map(item => <button key={item} type="button" className={item === range ? 'active' : ''} onClick={() => setRange(item)}>{item}</button>)}
          </div>
        </div>
      </header>
      <div className={`ef-ind-status${error ? ' error' : ''}`} role={error ? 'alert' : 'status'} aria-live="polite">
        <strong>{error ? 'Top Setups Indicator unavailable' : 'Loading daily chart…'}</strong>
        <span>{error || `Reading stored daily bars and score snapshots for ${symbol}.`}</span>
        {error && <button type="button" onClick={onRetry}>Retry</button>}
      </div>
    </div>;
  }

  const toggleMa = window => setVisibleMas(current => current.includes(window)
    ? current.filter(item => item !== window)
    : [...current, window].sort((a, b) => a - b));
  const scoreTone = toneForScore(data.latest_score);
  const latestFlip = (data.flips || [])[data.flips.length - 1];
  const coverage = data.coverage || {};

  return <div className="ef-ind-page">
    <header className="ef-ind-head">
      <div className="ef-ind-title">
        <h1>Top Setups Indicator</h1>
        <small>{data.name} ({data.symbol}) · daily OHLC vs. persisted EdgeFinder Score</small>
      </div>
      <div className="ef-ind-controls">
        <label className="ef-ind-field">Symbol
          <select value={data.symbol} onChange={event => setSymbol(event.target.value)}>
            {symbols.length === 0 && <option value={data.symbol}>{data.symbol}</option>}
            {symbols.map(item => <option key={item.symbol} value={item.symbol}>{item.symbol} · {item.name}</option>)}
          </select>
        </label>
        <div className="ef-ind-ranges" role="group" aria-label="Date range">
          {RANGES.map(item => <button key={item} type="button" className={item === range ? 'active' : ''} onClick={() => setRange(item)}>{item}</button>)}
        </div>
      </div>
    </header>

    <section className="ef-ind-controlbar" aria-label="Chart controls">
      <div className="ef-ind-ma-group">
        <span>Moving averages</span>
        {MA_WINDOWS.map(window => <button
          key={window}
          type="button"
          className={visibleMas.includes(window) ? 'on' : ''}
          aria-pressed={visibleMas.includes(window)}
          onClick={() => toggleMa(window)}
        ><i style={{ background: MA_COLORS[window] }} />SMA {window}</button>)}
      </div>
      <label className="ef-ind-switch">
        <input type="checkbox" checked={showFlips} onChange={event => setShowFlips(event.target.checked)} />
        <span>Score Flip Lines ±4</span>
      </label>
      <span className="ef-ind-asof">As of {fmtDate(data.updated_at, true)} · {data.status.toUpperCase()}</span>
    </section>

    <section className="ef-ind-card">
      <div className="ef-ind-card-head">
        <div>
          <h2>{data.symbol} daily chart vs. EdgeFinder Score</h2>
          <span>Score {data.latest_score == null ? '—' : `${data.latest_score > 0 ? '+' : ''}${data.latest_score}`} · {data.latest_bias || 'No stored score'}</span>
        </div>
        <div className="ef-ind-legend" aria-label="Score legend">
          <span style={{ color: '#8ea8f5' }}>▲ Bullish ≥ +4</span>
          <span style={{ color: '#ee6262' }}>▼ Bearish ≤ −4</span>
          <span>Blank = no stored snapshot</span>
        </div>
      </div>
      <Chart data={data} visibleMas={visibleMas} showFlips={showFlips} />
      <div className="ef-ind-card-foot">
        <span>{coverage.note}</span>
        <span>{coverage.first_bar} → {coverage.last_bar}</span>
      </div>
    </section>

    <section className="ef-ind-stats" aria-label="Indicator summary">
      <div><span>Latest close</span><strong>{Number(data.latest_close).toFixed(decimalsFor(data.latest_close))}</strong><small>{fmtDate(coverage.last_bar, true)}</small></div>
      <div><span>EdgeFinder score</span><strong style={{ color: scoreTone }}>{data.latest_score == null ? '—' : `${data.latest_score > 0 ? '+' : ''}${data.latest_score}`}</strong><small>{data.latest_bias || 'No stored snapshot'}</small></div>
      <div><span>Stored snapshots</span><strong>{coverage.score_snapshots ?? 0}</strong><small>{data.range} range</small></div>
      <div><span>Last flip</span><strong style={{ color: latestFlip ? (latestFlip.direction === 'bullish' ? '#8ea8f5' : '#ee6262') : '#bdbdbd' }}>{latestFlip ? (latestFlip.direction === 'bullish' ? 'Bullish' : 'Bearish') : '—'}</strong><small>{latestFlip ? `${fmtDate(latestFlip.date, true)} · score ${latestFlip.score > 0 ? '+' : ''}${latestFlip.score}` : 'No ±4 crossing stored'}</small></div>
    </section>

    <p className="ef-ind-method"><strong>Method.</strong> {data.method_note}</p>
  </div>;
}
