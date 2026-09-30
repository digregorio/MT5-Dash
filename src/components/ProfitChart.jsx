import React, { useMemo, useState } from 'react';
import { money, dateTime, Panel } from '../lib.jsx';
const GREEN = '#62e2a2';
const RED = '#ff7777';

export default function ProfitChart({ history = [], cycle, currency = 'USD' }) {
  const [mode, setMode] = useState('profit');
  const [tip, setTip] = useState(null);
  const [showFull, setShowFull] = useState(false);

  const points = useMemo(() => {
    const src = (!showFull && cycle?.started_at)
      ? history.filter(x => {
          const ts = x.timestamp || x.at || '';
          const a = Date.parse(ts), b = Date.parse(cycle.started_at);
          if (Number.isFinite(a) && Number.isFinite(b)) return a >= b;
          return String(ts) >= String(cycle.started_at);
        })
      : history;
    return src.map(x => ({ value: Number(x[mode] || x.profit || 0), time: x.timestamp || x.at }))
      .filter(x => Number.isFinite(x.value));
  }, [history, mode, cycle, showFull]);

  if (!history.length) return null;

  const max = Math.max(1, ...points.map(x => Math.abs(x.value)));
  const w = 1600, h = 470, p = { l: 78, r: 28, t: 24, b: 42 };
  const px = i => p.l + (i / Math.max(1, points.length - 1)) * (w - p.l - p.r);
  const py = v => h / 2 - (v / max) * (h / 2 - p.t - p.b);
  const zero = h / 2;

  const segments = [];
  points.slice(0, -1).forEach((point, i) => {
    const next = points[i + 1];
    if (!next) return;
    const x1 = px(i), y1 = py(point.value), x2 = px(i + 1), y2 = py(next.value);
    const color = point.value >= 0 && next.value >= 0
      ? GREEN
      : point.value < 0 && next.value < 0
      ? RED
      : '#c8d1d6';
    segments.push(<line key={i} x1={x1} y1={y1} x2={x2} y2={y2} stroke={color} strokeWidth="5" strokeLinecap="round" />);
  });

  return (
    <Panel title="Curva operacional">
      <div className="chart-toolbar">
        <div>
          <button type="button" className={mode === 'profit' ? 'selected' : ''} onClick={() => setMode('profit')}>Profit</button>
          <button type="button" className={mode === 'equity' ? 'selected' : ''} onClick={() => setMode('equity')}>Equity</button>
          <button type="button" className={showFull ? '' : 'selected'} onClick={() => setShowFull(v => !v)} title="O ciclo reinicia sozinho a cada nova operação">
            {showFull ? 'Histórico completo' : 'Ciclo atual'}
          </button>
        </div>
        <div className="chart-legend">
          <span className="gain-key">Gain</span>
          <span className="loss-key">Loss</span>
        </div>
        {cycle?.started_at && !showFull && (
          <span className="stale-badge">Ciclo desde {dateTime(cycle.started_at)}{cycle.reason ? ` · ${cycle.reason}` : ''}</span>
        )}
        <span>{points.length} leituras · escala ±{money(max, currency)}</span>
      </div>
      <div className="profit-chart">
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Gráfico de ${mode} com gain e loss diferenciados`}>
          <line x1={p.l} x2={w - p.r} y1={zero} y2={zero} stroke="#82909a" strokeDasharray="6 6" />
          <line x1={p.l} x2={p.l} y1={p.t} y2={h - p.b} stroke="#293640" />
          <line x1={p.l} x2={w - p.r} y1={p.t} y2={p.t} stroke="#293640" />
          <line x1={p.l} x2={w - p.r} y1={h - p.b} y2={h - p.b} stroke="#293640" />
          <text x="10" y={p.t + 4} className="axis-label">+{money(max, currency)}</text>
          <text x="44" y={zero + 4} className="axis-label">0</text>
          <text x="10" y={h - p.b + 4} className="axis-label">-{money(max, currency)}</text>
          {segments}
          {tip && (
            <g className="chart-tip">
              <line x1={tip.x} x2={tip.x} y1={p.t} y2={h - p.b} stroke="#c8d1d6" strokeDasharray="4 4" />
              <circle cx={tip.x} cy={tip.y} r="7" fill={tip.value >= 0 ? GREEN : RED} stroke="#edf3f5" strokeWidth="2" />
              <rect x={Math.min(tip.x + 14, w - 250)} y={Math.max(8, tip.y - 58)} width="235" height="48" />
              <text x={Math.min(tip.x + 26, w - 238)} y={Math.max(28, tip.y - 34)}>
                {money(tip.value, currency)}
              </text>
              <text x={Math.min(tip.x + 26, w - 238)} y={Math.max(46, tip.y - 16)}>
                {dateTime(tip.time)}
              </text>
            </g>
          )}
          <rect
            x={p.l} y={p.t}
            width={w - p.l - p.r}
            height={h - p.t - p.b}
            fill="transparent"
            onMouseMove={e => {
              const rect = e.currentTarget.getBoundingClientRect();
              const i = Math.max(0, Math.min(points.length - 1, Math.round(((e.clientX - rect.left) / rect.width) * (points.length - 1))));
              if (points[i]) setTip({ x: px(i), y: py(points[i].value), ...points[i] });
            }}
            onMouseLeave={() => setTip(null)}
          />
        </svg>
      </div>
    </Panel>
  );
}
