import React from 'react';
import { apiErrorMessage } from './apiError.js';

export const api = async (u, o = {}) => {
  const attempt = () => fetch(u, { cache: 'no-store', ...o, headers: { 'Content-Type': 'application/json', ...(o.headers || {}) } });
  let r = await attempt();
  // Proxy 502 = backend momentarily unreachable (watchdog restart); retry
  // GETs once after a short wait instead of flashing an error.
  if (r.status === 502 && (o.method || 'GET').toUpperCase() === 'GET' && !o.signal?.aborted) {
    await new Promise(resolve => setTimeout(resolve, 2500));
    if (!o.signal?.aborted) r = await attempt();
  }
  const b = await r.json().catch(() => ({}));
  if (!r.ok) {
    const detail = b.detail;
    const text = apiErrorMessage(r.status, b);
    const e = Error(text);
    e.status = r.status;
    e.detail = detail;
    throw e;
  }
  return b;
};

export const money = (v, c = 'USD') => {
  const normalized = String(c || 'USD').trim().toUpperCase();
  if (/^[A-Z]{3}$/.test(normalized)) {
    return new Intl.NumberFormat('pt-BR', { style: 'currency', currency: normalized }).format(Number(v || 0));
  }
  const value = v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: 2 });
  return `${value} ${normalized || 'moeda não informada'}`;
};
export const dateTime = v => v ? new Date(v).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'medium' }) : 'Sem registro';
export const shortDate = v => v ? new Date(v).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—';
export const num = (v, d = 2) => v == null || !Number.isFinite(Number(v)) ? '—' : Number(v).toLocaleString('pt-BR', { maximumFractionDigits: d });
export const pct = v => v == null ? '—' : `${Number(v).toFixed(1)}%`;

export const Panel = ({ title, action, children, className = '' }) => (
  <section className={`panel ${className}`}><div className="panel-head"><h2>{title}</h2>{action}</div>{children}</section>
);
export const Table = ({ h, r, empty = 'Sem dados' }) => (
  <div className="table"><table><thead><tr>{h.map(x => <th key={x}>{x}</th>)}</tr></thead>
    <tbody>{r.length ? r.map((a, i) => <tr key={i}>{a.map((x, j) => <td key={j}>{x}</td>)}</tr>) : <tr><td colSpan={h.length} className="muted">{empty}</td></tr>}</tbody></table></div>
);
export const Badge = ({ tone = 'muted', children }) => <span className={`badge badge-${tone}`}>{children}</span>;

const GREEN = '#62e2a2', RED = '#ff7777', BLUE = '#76b7ff', MUTED = '#4c5b66';

/** Divergent horizontal bars: positive to the right, negative to the left. */
export function DivergentBars({ rows, labelKey, valueKey = 'net_profit', countKey = 'trades', currency = 'USD', max = 14 }) {
  const items = rows.slice(0, max);
  if (!items.length) return <div className="empty small">Sem dados</div>;
  const scale = Math.max(1e-9, ...items.map(r => Math.abs(Number(r[valueKey] || 0))));
  const w = 900, rowH = 30, labelW = 150, mid = labelW + (w - labelW) / 2;
  return (
    <svg viewBox={`0 0 ${w} ${items.length * rowH + 8}`} className="chart-svg" role="img" aria-label="P/L por categoria">
      <line x1={mid} x2={mid} y1={0} y2={items.length * rowH} stroke={MUTED} />
      {items.map((r, i) => {
        const v = Number(r[valueKey] || 0), len = Math.abs(v) / scale * ((w - labelW) / 2 - 90), y = i * rowH + 4;
        return <g key={r[labelKey]}>
          <text x={labelW - 8} y={y + 15} textAnchor="end" className="axis-label">{String(r[labelKey]).slice(0, 22)}</text>
          <rect x={v >= 0 ? mid : mid - len} y={y} width={Math.max(2, len)} height={rowH - 10} fill={v >= 0 ? GREEN : RED} rx="3" />
          <text x={v >= 0 ? mid + len + 6 : mid - len - 6} y={y + 15} textAnchor={v >= 0 ? 'start' : 'end'} className="axis-label">{money(v, currency)}{r[countKey] != null ? ` · ${r[countKey]}` : ''}</text>
        </g>;
      })}
    </svg>
  );
}

/** Vertical bars over an ordered category axis (hours, weekdays, sessions). */
export function CategoryBars({ rows, labelKey, valueKey = 'net_profit', currency = 'USD', secondaryKey = 'win_rate' }) {
  if (!rows.length) return <div className="empty small">Sem dados</div>;
  const w = 900, h = 260, p = { l: 60, r: 20, t: 20, b: 40 };
  const scale = Math.max(1e-9, ...rows.map(r => Math.abs(Number(r[valueKey] || 0))));
  const bw = (w - p.l - p.r) / rows.length, zero = p.t + (h - p.t - p.b) / 2, half = (h - p.t - p.b) / 2;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart-svg" role="img" aria-label="P/L por categoria">
      <line x1={p.l} x2={w - p.r} y1={zero} y2={zero} stroke="#82909a" strokeDasharray="6 6" />
      <text x={p.l - 8} y={p.t + 4} textAnchor="end" className="axis-label">{money(scale, currency)}</text>
      <text x={p.l - 8} y={h - p.b + 4} textAnchor="end" className="axis-label">-{money(scale, currency)}</text>
      {rows.map((r, i) => {
        const v = Number(r[valueKey] || 0), len = Math.abs(v) / scale * half, x = p.l + i * bw + bw * 0.15;
        return <g key={r[labelKey]}>
          <rect x={x} y={v >= 0 ? zero - len : zero} width={bw * 0.7} height={Math.max(1, len)} fill={v >= 0 ? GREEN : RED} rx="2" />
          {secondaryKey && r[secondaryKey] != null && <circle cx={x + bw * 0.35} cy={p.t + (1 - Number(r[secondaryKey]) / 100) * (h - p.t - p.b)} r="3" fill={BLUE} />}
          <text x={x + bw * 0.35} y={h - p.b + 16} textAnchor="middle" className="axis-label">{String(r[labelKey]).replace(':00', 'h').slice(0, 9)}</text>
        </g>;
      })}
      <text x={w - p.r} y={p.t - 6} textAnchor="end" className="axis-label" fill={BLUE}>● win rate (0–100%)</text>
    </svg>
  );
}

/** Weekday × hour heatmap of net P/L. */
export function Heatmap({ cells, currency = 'USD' }) {
  if (!cells.length) return <div className="empty small">Sem dados</div>;
  const days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'].filter(d => cells.some(c => c.weekday === d));
  const labels = { Monday: 'Seg', Tuesday: 'Ter', Wednesday: 'Qua', Thursday: 'Qui', Friday: 'Sex', Saturday: 'Sáb', Sunday: 'Dom' };
  const scale = Math.max(1e-9, ...cells.map(c => Math.abs(Number(c.net_profit || 0))));
  const cw = 34, ch = 30, l = 46, t = 22;
  return (
    <svg viewBox={`0 0 ${l + 24 * cw + 10} ${t + days.length * ch + 10}`} className="chart-svg" role="img" aria-label="heatmap hora × dia">
      {Array.from({ length: 24 }, (_, hIdx) => <text key={hIdx} x={l + hIdx * cw + cw / 2} y={14} textAnchor="middle" className="axis-label">{hIdx}</text>)}
      {days.map((d, di) => <g key={d}>
        <text x={l - 6} y={t + di * ch + ch / 2 + 4} textAnchor="end" className="axis-label">{labels[d]}</text>
        {Array.from({ length: 24 }, (_, hIdx) => {
          const c = cells.find(x => x.weekday === d && x.hour === hIdx);
          const v = c ? Number(c.net_profit) : 0, a = c ? 0.15 + 0.85 * Math.abs(v) / scale : 0;
          return <rect key={hIdx} x={l + hIdx * cw + 1} y={t + di * ch + 1} width={cw - 2} height={ch - 2} rx="3"
            fill={c ? (v >= 0 ? `rgba(98,226,162,${a})` : `rgba(255,119,119,${a})`) : '#111a22'} stroke="#293640">
            {c && <title>{`${labels[d]} ${hIdx}h · ${c.trades} trades · ${money(v, currency)} · win ${c.win_rate}%`}</title>}
          </rect>;
        })}
      </g>)}
    </svg>
  );
}

/** Cumulative P/L line with drawdown shading. */
export function EquityLine({ points, currency = 'USD', dateFrom, dateTo }) {
  if (!points.length) return <div className="empty small">Sem dados</div>;
  // Empty date strings are intentional open analysis bounds; omitted props
  // preserve the legacy chart contract for other callers.
  const bounded = dateFrom !== undefined || dateTo !== undefined;
  // Date-only selections are local calendar days, not UTC instants.
  const start = dateFrom ? `${dateFrom}T00:00:00` : points[0].time;
  const end = dateTo ? `${dateTo}T23:59:59.999` : points.at(-1).time;
  const plot = bounded ? [
    { time: start, cumulative_profit: 0, drawdown: 0 },
    ...points,
    { ...points.at(-1), time: end },
  ] : points;
  const w = 900, h = 280, p = { l: 70, r: 20, t: 16, b: 30 };
  const vals = plot.flatMap(x => bounded
    ? [Number(x.cumulative_profit || 0), Number(x.cumulative_profit || 0) - Number(x.drawdown || 0)]
    : [Number(x.cumulative_profit || 0)]);
  const min = Math.min(0, ...vals), max = Math.max(0, ...vals), range = Math.max(1e-9, max - min);
  const from = new Date(start).getTime(), span = new Date(end).getTime() - from;
  const px = i => {
    const time = new Date(plot[i].time).getTime();
    const ratio = bounded && span > 0 && Number.isFinite(time)
      ? Math.max(0, Math.min(1, (time - from) / span))
      : i / Math.max(1, plot.length - 1);
    return p.l + ratio * (w - p.l - p.r);
  };
  const py = v => p.t + (max - v) / range * (h - p.t - p.b);
  const line = plot.map((x, i) => `${i ? 'L' : 'M'}${px(i)},${py(Number(x.cumulative_profit || 0))}`).join(' ');
  const dd = plot.map((x, i) => `${i ? 'L' : 'M'}${px(i)},${py(Number(x.cumulative_profit || 0) - Number(x.drawdown || 0))}`).join(' ');
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart-svg" role="img" aria-label="curva acumulada">
      <line x1={p.l} x2={w - p.r} y1={py(0)} y2={py(0)} stroke="#82909a" strokeDasharray="6 6" />
      <text x={p.l - 8} y={p.t + 4} textAnchor="end" className="axis-label">{money(max, currency)}</text>
      <text x={p.l - 8} y={h - p.b + 4} textAnchor="end" className="axis-label">{money(min, currency)}</text>
      <path d={dd} fill="none" stroke={RED} strokeWidth="1" strokeDasharray="3 4" opacity=".8" />
      <path d={line} fill="none" stroke={GREEN} strokeWidth="2.5" />
      <text x={w - p.r} y={p.t + 4} textAnchor="end" className="axis-label">— pico (drawdown = distância até a linha verde)</text>
      <text x={p.l} y={h - 8} className="axis-label">{shortDate(bounded ? start : points[0].time)}</text>
      <text x={w - p.r} y={h - 8} textAnchor="end" className="axis-label">{shortDate(bounded ? end : points.at(-1).time)}</text>
    </svg>
  );
}
