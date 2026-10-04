/* CPI Year x Year (prints/NEW prints/CPI_yearxyear*.png, eight countries).
 *
 * The reference chart is a monthly CPI YoY series: solid blue bars for the
 * published prints, a red "CPI Forecast" line that also covers the months not
 * yet released, and a white dashed target line (the central bank's goal — 2%
 * on all eight reference prints). A country selector sits top-right and a
 * date-range selector under the title.
 *
 * The data is the unified investing.com release store mined by the regional
 * pipeline, so this page reads the same numbers the heatmaps and scorecards do
 * (`/api/cpi/{currency}/year-x-year`). Months between releases carry the last
 * reading forward — that is why a quarterly country (NZD/AUD) still paints a
 * full bar series — and the forecast line keeps going past the last bar exactly
 * as the print shows.
 */
const CPI_BLUE = '47,111,235';
const CPI_RED = '#e5534b';
const CPI_TARGET = '#ffffff';

const fmtValue = value => (value == null ? '—' : `${Number(value).toFixed(1)}%`);

export function CpiYearXYearPage({ data, currency, onSelect, countries }) {
  if (!data) {
    return <div className="cpi-page"><div className="cpi-loading">Loading CPI series…</div></div>;
  }
  const series = data.series || [];
  if (!series.length) {
    return <div className="cpi-page">
      <div className="cpi-head">
        <h1>CPI Year x Year — {data.name}</h1>
      </div>
      <div className="cpi-loading">{data.source || 'No CPI store for this country yet.'}</div>
    </div>;
  }

  /* Chart geometry (viewBox units; the SVG scales to the container). */
  const width = 1000;
  const height = 420;
  const padL = 54;
  const padR = 18;
  const padT = 18;
  const padB = 46;
  const plotW = width - padL - padR;
  const plotH = height - padT - padB;

  const values = [];
  series.forEach(point => {
    if (point.cpi != null) values.push(point.cpi);
    if (point.cpi_forecast != null) values.push(point.cpi_forecast);
  });
  if (data.target_inflation_rate != null) values.push(data.target_inflation_rate);
  const rawMin = Math.min(...values, 0);
  const rawMax = Math.max(...values, 1);
  const span = Math.max(1, rawMax - rawMin);
  const axisMin = Math.max(-2, Math.floor(rawMin * 2) / 2 - 0.5);
  const axisMax = Math.ceil((rawMax + span * 0.08) * 2) / 2;

  const xAt = index => padL + (series.length === 1 ? plotW / 2 : (index / (series.length - 1)) * plotW);
  const yAt = value => padT + plotH - ((value - axisMin) / (axisMax - axisMin)) * plotH;
  const zeroY = yAt(Math.max(axisMin, 0));
  const bandWidth = Math.max(4, (plotW / series.length) * 0.62);

  /* Four or five rounded gridlines, like the reference's own axis. */
  const tickCount = 5;
  const ticks = Array.from({ length: tickCount + 1 }, (_, index) =>
    axisMin + ((axisMax - axisMin) * index) / tickCount);

  const forecastPoints = series
    .map((point, index) => (point.cpi_forecast == null ? null : `${xAt(index)},${yAt(point.cpi_forecast)}`))
    .filter(Boolean)
    .join(' ');

  /* Show a date label every 4th month (the print labels sparsely). */
  const labelEvery = Math.ceil(series.length / 7);

  return <div className="cpi-page">
    <div className="cpi-head">
      <div className="cpi-title">
        <h1>CPI Year x Year</h1>
        <small>
          {series[0]?.label} – {series[series.length - 1]?.label}
          {data.last_release_value != null ? ` · last release ${fmtValue(data.last_release_value)} (${data.last_release_date || 'n/a'})` : ''}
        </small>
      </div>
      <div className="cpi-controls">
        <label className="cpi-select-label">
          Country
          <select
            className="cpi-select"
            aria-label="Country"
            value={currency}
            onChange={event => onSelect?.(event.target.value)}
          >
            {(countries || []).map(item => <option key={item.currency} value={item.currency}>{`${item.currency} — ${item.name}`}</option>)}
          </select>
        </label>
        <span className="cpi-range">
          {series[0]?.label} – {series[series.length - 1]?.label}
        </span>
      </div>
    </div>

    <div className="cpi-chart-wrap">
      <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label={`${data.name} CPI year over year`}>
        {ticks.map(tick => <g key={tick}>
          <line x1={padL} x2={width - padR} y1={yAt(tick)} y2={yAt(tick)} stroke="rgba(255,255,255,0.10)" strokeWidth="1" />
          <text x={padL - 8} y={yAt(tick) + 4} textAnchor="end" fill="#9aa0a6" fontSize="12">{tick.toFixed(1)}%</text>
        </g>)}

        {/* Published bars, tinted stronger once the reading is above target. */}
        {series.map((point, index) => {
          if (point.cpi == null) return null;
          const target = point.target_inflation_rate;
          const above = target != null && point.cpi > target;
          const y = yAt(point.cpi);
          const top = Math.min(y, zeroY);
          const barHeight = Math.max(1, Math.abs(zeroY - y));
          return <rect
            key={point.month}
            x={xAt(index) - bandWidth / 2}
            y={top}
            width={bandWidth}
            height={barHeight}
            fill={`rgba(${CPI_BLUE},${above ? 0.95 : 0.55})`}
          >
            <title>{`${point.label}: ${point.cpi}%${point.released ? '' : ' (carried forward)'}`}</title>
          </rect>;
        })}

        {/* Forecast line — red, markers on each point, like the print. */}
        {forecastPoints && <polyline points={forecastPoints} fill="none" stroke={CPI_RED} strokeWidth="2.5" vectorEffect="non-scaling-stroke" />}
        {series.map((point, index) => point.cpi_forecast == null ? null :
          <circle key={`f-${point.month}`} cx={xAt(index)} cy={yAt(point.cpi_forecast)} r="3.2" fill={CPI_RED}>
            <title>{`${point.label} forecast: ${point.cpi_forecast}%`}</title>
          </circle>)}

        {/* Target line (dashed white). */}
        {data.target_inflation_rate != null && <g>
          <line
            x1={padL} x2={width - padR}
            y1={yAt(data.target_inflation_rate)} y2={yAt(data.target_inflation_rate)}
            stroke={CPI_TARGET} strokeWidth="2" strokeDasharray="7 5"
          />
          <text x={width - padR - 4} y={yAt(data.target_inflation_rate) - 6} textAnchor="end" fill="#ffffff" fontSize="12">
            {`Target ${data.target_inflation_rate}%`}
          </text>
        </g>}

        {series.map((point, index) => index % labelEvery === 0 ? <text
          key={`x-${point.month}`}
          x={xAt(index)} y={height - padB + 20} textAnchor="middle" fill="#9aa0a6" fontSize="12"
        >{point.label}</text> : null)}
      </svg>
    </div>

    <div className="cpi-legend">
      <span><i style={{ background: `rgb(${CPI_BLUE})` }} /> CPI YoY (published)</span>
      <span><i style={{ background: CPI_RED }} /> CPI Forecast</span>
      <span><i className="cpi-dash" /> Target</span>
      <span className="cpi-source">{data.source}</span>
    </div>
  </div>;
}
