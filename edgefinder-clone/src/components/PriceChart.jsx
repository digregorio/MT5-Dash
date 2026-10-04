import { fmtDate } from './utils.js';

export function PriceChart({ bars }) {
  if (!bars.length) return <div className="empty-state">No chart data available.</div>;
  const width = 960, height = 300, padX = 18, padTop = 14, padBottom = 26;
  const values = bars.map(bar => bar.close);
  const min = Math.min(...values), max = Math.max(...values);
  const x = index => padX + (index / Math.max(1, values.length - 1)) * (width - padX * 2);
  const y = value => height - padBottom - ((value - min) / Math.max(0.00001, max - min)) * (height - padTop - padBottom);
  const line = values.map((value, index) => `${x(index)},${y(value)}`).join(' ');
  const gridLines = [0, 0.5, 1].map(t => ({ y: padTop + t * (height - padTop - padBottom), value: max - t * (max - min) }));
  return <div className="chart-box">
    <svg viewBox={`0 0 ${width} ${height}`} role="img" aria-label="Price history chart">
      {gridLines.map(grid => <g key={grid.y}>
        <line x1={padX} x2={width - padX} y1={grid.y} y2={grid.y} stroke="var(--axis)" strokeWidth="1" />
        <text x={width - padX + 2} y={grid.y + 4} fontSize="10" fill="var(--tick)" fontFamily="Roboto Mono">{fmt(grid.value, 0)}</text>
      </g>)}
      <polyline points={`${padX},${height - padBottom} ${line} ${width - padX},${height - padBottom}`} fill="rgba(26,115,232,.10)" stroke="none" />
      <polyline points={line} fill="none" stroke="var(--blue)" strokeWidth="2" vectorEffect="non-scaling-stroke" />
    </svg>
    <div className="chart-labels"><span>{fmtDate(bars[0].timestamp)}</span><span>{fmtDate(bars.at(-1).timestamp)}</span></div>
  </div>;
}

export function OfflineState() {
  return <div className="page"><section className="offline">
    <span className="caption" style={{ color: 'var(--muted)', fontSize: 12 }}>Independent app</span>
    <h1>Start the market intelligence API</h1>
    <p>The frontend is ready, but the read-only API is not responding on port 8174.</p>
    <code>py -m uvicorn api.main:app --host 127.0.0.1 --port 8174</code>
    <small>Run it from the <strong>edgefinder-clone</strong> directory, then reload this page.</small>
  </section></div>;
}
