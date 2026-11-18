import React, { useMemo, useRef, useState } from 'react';
import { money, dateTime, shortDate, Panel } from '../lib.jsx';
import { springBouncy, springDefault } from '../motion.js';
import { animate } from 'framer-motion';

// Apple rubber-band: progressive resistance past a bound (Designing Fluid Interfaces)
function rubberband(overshoot, dimension, constant = 0.55) {
  return (overshoot * dimension * constant) / (dimension + constant * Math.abs(overshoot));
}
const GREEN = '#62e2a2';
const RED = '#ff7777';

export default function ProfitChart({ history = [], cycle, currency = 'USD' }) {
  const [mode, setMode] = useState('profit');
  const [tip, setTip] = useState(null);
  const [showFull, setShowFull] = useState(false);
  const pointerHistory = useRef([]); // {x,t} for velocity at release
  const rafRef = useRef(0);
  const tipAnim = useRef(null);

  // Readings that belong to the current operation cycle (or the whole history
  // when the operator asks for it).
  const cycleReadings = useMemo(() => {
    if (showFull || !cycle?.started_at) return history;
    return history.filter(x => {
      const ts = x.timestamp || x.at || '';
      const a = Date.parse(ts), b = Date.parse(cycle.started_at);
      if (Number.isFinite(a) && Number.isFinite(b)) return a >= b;
      return String(ts) >= String(cycle.started_at);
    });
  }, [history, cycle, showFull]);

  // A cycle that just started has no readings yet. Blanking the panel made the
  // chart look deleted; fall back to the full history and say so instead.
  const fellBack = !showFull && cycleReadings.length === 0 && history.length > 0;

  const points = useMemo(() => (fellBack ? history : cycleReadings)
    // /api/history returns newest-first; the curve must read oldest→newest, left→right.
    .map(x => ({ value: Number(x[mode] || x.profit || 0), time: x.timestamp || x.at }))
    .filter(x => Number.isFinite(x.value) && Number.isFinite(Date.parse(x.time)))
    .reverse(), [fellBack, cycleReadings, history, mode]);

  if (!points.length) {
    return (
      <Panel title="Curva operacional">
        <div className="chart-empty" role="status">
          <strong>Sem leituras para desenhar a curva</strong>
          <span>
            {cycle?.started_at
              ? `A operação atual começou em ${dateTime(cycle.started_at)} e ainda não gerou nenhuma leitura.`
              : 'O worker ainda não publicou leituras de profit e equity.'}
          </span>
          <span className="muted">
            A curva é gravada pelo monitor de notificações do worker a cada mudança de posição ou de profit.
          </span>
        </div>
      </Panel>
    );
  }

  const max = Math.max(1, ...points.map(x => Math.abs(x.value)));
  const w = 1600, h = 470, p = { l: 78, r: 28, t: 24, b: 42 };
  // Snapshots arrive at an irregular cadence (~6s live, hours between cycles):
  // x proportional to time keeps idle gaps from masquerading as activity.
  const t0 = Date.parse(points[0].time), t1 = Date.parse(points.at(-1).time);
  const span = Math.max(1, t1 - t0);
  const px = time => p.l + ((Date.parse(time) - t0) / span) * (w - p.l - p.r);
  const py = v => h / 2 - (v / max) * (h / 2 - p.t - p.b);
  const zero = h / 2;

  const segments = [];
  points.slice(0, -1).forEach((point, i) => {
    const next = points[i + 1];
    if (!next) return;
    const x1 = px(point.time), y1 = py(point.value), x2 = px(next.time), y2 = py(next.value);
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
          <span className="stale-badge">Operação desde {dateTime(cycle.started_at)}{cycle.status === 'closed' ? ' · encerrada' : ''}</span>
        )}
        {fellBack && <span className="stale-badge">Operação ainda sem leituras · exibindo histórico completo</span>}
        <span>{points.length} leituras · escala ±{money(max, currency)}</span>
      </div>
      <div className="profit-chart">
        <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={`Gráfico de ${mode} com gain e loss diferenciados`}>
          <line x1={p.l} x2={w - p.r} y1={zero} y2={zero} stroke="#82909a" strokeDasharray="6 6" />
          <line x1={p.l} x2={p.l} y1={p.t} y2={h - p.b} stroke="#293640" />
          <line x1={p.l} x2={w - p.r} y1={p.t} y2={p.t} stroke="#293640" />
          <line x1={p.l} x2={w - p.r} y1={h - p.b} y2={h - p.b} stroke="#293640" />
          <text x="10" y={p.t + 4} className="axis-label">+{money(max, currency)}</text>
          <text x="10" y={py(max / 2) + 4} className="axis-label">+{money(max / 2, currency)}</text>
          <text x="44" y={zero + 4} className="axis-label">0</text>
          <text x="10" y={py(-max / 2) + 4} className="axis-label">-{money(max / 2, currency)}</text>
          <text x="10" y={h - p.b + 4} className="axis-label">-{money(max, currency)}</text>
          <text x={p.l} y={h - 10} className="axis-label">{shortDate(points[0].time)}</text>
          <text x={w - p.r} y={h - 10} textAnchor="end" className="axis-label">{shortDate(points.at(-1).time)}</text>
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
            style={{ touchAction: 'none' }}
            onPointerDown={e => {
              e.currentTarget.setPointerCapture(e.pointerId);
              pointerHistory.current = [{ x: e.clientX, t: performance.now() }];
              tipAnim.current?.stop?.();
            }}
            onPointerMove={e => {
              const now = performance.now();
              pointerHistory.current.push({ x: e.clientX, t: now });
              if (pointerHistory.current.length > 6) pointerHistory.current.shift();
              const rect = e.currentTarget.getBoundingClientRect();
              const rel = (e.clientX - rect.left) / Math.max(1, rect.width);
              // Rubber-band past edges instead of hard clamp
              const clamped = Math.max(0, Math.min(1, rel));
              const overshoot = rel < 0 ? rel : rel > 1 ? rel - 1 : 0;
              const eased = overshoot ? rubberband(overshoot * rect.width, rect.width) / rect.width : 0;
              const ratio = Math.max(-0.05, Math.min(1.05, clamped + eased));
              // x is time-proportional: snap to the reading nearest in time, not nearest in index
              const target = t0 + ratio * span;
              let i = points.findIndex(pt => Date.parse(pt.time) >= target);
              if (i === -1) i = points.length - 1;
              else if (i > 0 && target - Date.parse(points[i - 1].time) < Date.parse(points[i].time) - target) i -= 1;
              cancelAnimationFrame(rafRef.current);
              rafRef.current = requestAnimationFrame(() => {
                if (points[i]) setTip({ x: px(points[i].time), y: py(points[i].value), ...points[i] });
              });
            }}
            onPointerUp={() => {
              const hist = pointerHistory.current;
              if (hist.length >= 2) {
                const a = hist[0], b = hist[hist.length - 1];
                const dt = Math.max(1, b.t - a.t) / 1000;
                const velocity = (b.x - a.x) / dt; // px/s
                // Hand off velocity to spring — no seam between drag and settle
                const from = tip?.x ?? px(points[0].time);
                tipAnim.current = animate(from, from + velocity * 0.08, {
                  ...springBouncy,
                  velocity,
                  onUpdate: x => setTip(prev => prev ? { ...prev, x } : prev),
                });
              }
              pointerHistory.current = [];
            }}
            onPointerLeave={() => { cancelAnimationFrame(rafRef.current); setTip(null); }}
          />
        </svg>
      </div>
    </Panel>
  );
}
