import React, { useEffect, useRef, useState } from 'react';
import { createChart, CandlestickSeries, createSeriesMarkers } from 'lightweight-charts';
import { IctOverlay } from './overlay.js';
import { digitsOf, killzoneName, price as fmtPrice, serverToEpoch } from './format.js';
import { DEFAULT_LAYERS, LAYER_LABELS } from './layers.js';
import { valueProfileShapes } from './vpChart.js';

const UP = '#62e2a2', DOWN = '#ff7777', GOLD = '#f2c879', BLUE = '#76b7ff', TEXT = '#dce6ea';
const TF_SECONDS = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 };
const KZ_FILL = { asia_kz: 'rgba(118,183,255,.07)', london_kz: 'rgba(242,200,121,.08)', ny_am_kz: 'rgba(98,226,162,.07)', ny_pm_kz: 'rgba(98,226,162,.045)' };

export { LAYER_LABELS as LAYERS, DEFAULT_LAYERS };

const alpha = (hex, a) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};

function tickFormatter(t, type) {
  const d = new Date(t * 1000);
  if (type === 0) return String(d.getFullYear());
  if (type === 1) return d.toLocaleDateString('pt-BR', { month: 'short' });
  if (type === 2) return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

/** Last bar opening at or before ``t`` (markers must sit on a bar). */
function snap(times, t) {
  if (t == null || !times.length) return null;
  let lo = 0, hi = times.length - 1, best = null;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (times[mid] <= t) { best = times[mid]; lo = mid + 1; } else hi = mid - 1; }
  return best;
}

function buildCandles(data, offset) {
  const out = [];
  const seen = new Set();
  const rows = [...(data.bars || [])];
  if (data.forming && (!rows.length || String(data.forming.time) > String(rows[rows.length - 1].time))) rows.push({ ...data.forming, forming: true });
  for (const b of rows) {
    const t = serverToEpoch(b.time, offset);
    const o = +b.open, h = +b.high, l = +b.low, c = +b.close;
    if (t == null || seen.has(t) || ![o, h, l, c].every(Number.isFinite)) continue;
    seen.add(t);
    out.push(b.forming ? { time: t, open: o, high: h, low: l, close: c, color: alpha(c >= o ? UP : DOWN, 0.45), wickColor: alpha(c >= o ? UP : DOWN, 0.45) }
      : { time: t, open: o, high: h, low: l, close: c });
  }
  return out.sort((a, b) => a.time - b.time);
}

function ideaShapes(idea, times, barSeconds, offset, layers, digits) {
  const boxes = [], lines = [], labels = [], markers = [];
  if (!idea) return { boxes, lines, labels, markers, range: null };
  const ep = iso => serverToEpoch(iso, offset);
  const long = idea.direction === 'long';
  const color = long ? UP : DOWN;
  const last = times[times.length - 1];
  const end = idea.resolved_at ? ep(idea.resolved_at) : last + barSeconds * 8;
  const zone = idea.zone || {};
  const lv = idea.levels || {};
  const zoneFrom = ep(zone.time) ?? ep(idea.detected_at);
  if (zone.top != null && zone.bottom != null) {
    boxes.push({ from: zoneFrom, to: end, top: +zone.top, bottom: +zone.bottom, fill: alpha(color, 0.16), stroke: alpha(color, 0.75),
      width: 1.5, label: `${zone.kind || 'zona'} ${idea.timeframe}`, text: color });
  }
  const conf = idea.confirmation;
  const entryPrice = conf?.price != null && ['confirmada', 'alvo', 'stop', 'tempo'].includes(idea.state) ? +conf.price : +lv.entry_ref;
  const entryAt = conf?.at && ['confirmada', 'alvo', 'stop', 'tempo'].includes(idea.state) ? ep(conf.at)
    : idea.zone_entry?.at ? ep(idea.zone_entry.at) : ep(idea.detected_at);
  if (layers.position && Number.isFinite(entryPrice)) {
    const target = +lv.target, stop = +lv.stop;
    boxes.push({ from: entryAt, to: end, top: Math.max(entryPrice, target), bottom: Math.min(entryPrice, target), fill: 'rgba(98,226,162,.10)' });
    boxes.push({ from: entryAt, to: end, top: Math.max(entryPrice, stop), bottom: Math.min(entryPrice, stop), fill: 'rgba(255,119,119,.12)' });
    const rr = Math.abs(target - entryPrice) / Math.abs(entryPrice - stop || 1);
    lines.push({ price: target, from: entryAt, to: end, color: UP, width: 1.5, label: `Alvo ${lv.target_name || ''} ${fmtPrice(target, digits)} · ${rr.toFixed(1).replace('.', ',')}R` });
    lines.push({ price: stop, from: entryAt, to: end, color: DOWN, width: 1.5, label: `Stop ${fmtPrice(stop, digits)}` });
    lines.push({ price: entryPrice, from: entryAt, to: end, color: TEXT, width: 1, dash: [4, 3], label: `${conf?.price != null && entryPrice === +conf.price ? 'Entrada M5' : 'Entrada (borda)'} ${fmtPrice(entryPrice, digits)}` });
    if (conf?.level != null) lines.push({ price: +conf.level, from: ep(idea.zone_entry?.at) ?? entryAt, to: ep(conf.at), color: GOLD, dash: [2, 3], label: 'quebra M5', labelAt: 'start' });
  }
  for (const e of idea.events || []) {
    const t = snap(times, ep(e.at));
    if (t == null) continue;
    if (e.state === 'na_zona') markers.push({ time: t, position: long ? 'belowBar' : 'aboveBar', color: GOLD, shape: 'circle', text: 'zona' });
    else if (e.state === 'confirmada') markers.push({ time: t, position: long ? 'belowBar' : 'aboveBar', color: color, shape: long ? 'arrowUp' : 'arrowDown', text: 'M5 ✓' });
    else if (e.state === 'alvo') markers.push({ time: t, position: long ? 'aboveBar' : 'belowBar', color: UP, shape: 'circle', text: 'alvo' });
    else if (e.state === 'stop') markers.push({ time: t, position: long ? 'belowBar' : 'aboveBar', color: DOWN, shape: 'square', text: 'stop' });
    else if (e.state !== 'armada') markers.push({ time: t, position: 'aboveBar', color: '#82909a', shape: 'square', text: e.state });
  }
  // Marker de ENTRADA — sempre desenhado, independente do estado da ideia.
  if (Number.isFinite(entryPrice) && entryAt != null && last != null) {
    markers.push({
      time: snap(times, entryAt) ?? last,
      position: long ? 'belowBar' : 'aboveBar',
      color: color,
      shape: long ? 'arrowUp' : 'arrowDown',
      text: 'ENTRADA',
      size: 2,
    });
    // Linha horizontal de preço de entrada (sombra da entrada em aberto).
    lines.push({
      price: entryPrice,
      from: entryAt,
      to: end,
      color: color,
      width: 2,
      dash: [6, 4],
      label: `Entrada ${fmtPrice(entryPrice, digits)}`,
      labelAt: 'end',
    });
  }
  const sweepT = snap(times, ep(idea.sweep?.time));
  if (sweepT != null) markers.push({ time: sweepT, position: long ? 'belowBar' : 'aboveBar', color: GOLD, shape: 'circle', text: `sweep ${idea.sweep.pool}` });
  const mssT = snap(times, ep(idea.mss?.time));
  if (mssT != null) markers.push({ time: mssT, position: long ? 'aboveBar' : 'belowBar', color: color, shape: long ? 'arrowUp' : 'arrowDown', text: idea.mss.type || 'MSS' });
  const prices = [+lv.stop, +lv.target, +zone.top, +zone.bottom].filter(Number.isFinite);
  return { boxes, lines, labels, markers, range: prices.length ? { min: Math.min(...prices), max: Math.max(...prices) } : null };
}

/**
 * Candles with the ICT reading drawn on them. ``data`` is /api/ict/chart; ``idea`` the
 * idea in focus (zone box, position tool, M5 confirmation, timeline markers).
 *
 * Reset contract: the PARENT remounts this component via its `key` (nonce in
 * the key). A fresh lightweight-charts instance always draws with the default
 * framing — the reset is structural, independent of effect timing.
 */
export default function IctChart({ data, idea, layers, height = 480 }) {
  // Reset contract: the PARENT remounts this component via its `key` (nonce in
  // the key) — no resetSignal prop here by design; a nonce inside the component
  // was dead code after the remount switch.
  const hostRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef(null);
  const markersRef = useRef(null);
  const overlayRef = useRef(null);
  const rangeRef = useRef(null);
  const framedRef = useRef('');
  const [error, setError] = useState('');
  const vpShapes = valueProfileShapes(data?.value_profile, { serverToEpoch, enabled: Boolean(layers.valueProfile) });

  useEffect(() => {
    if (!hostRef.current || chartRef.current) return undefined;
    let chart;
    try {
      chart = createChart(hostRef.current, {
        height,
        layout: { background: { color: 'transparent' }, textColor: '#91a0aa', fontFamily: 'ui-monospace, Consolas, monospace', attributionLogo: true },
        grid: { vertLines: { color: 'rgba(41,54,64,.35)' }, horzLines: { color: 'rgba(41,54,64,.35)' } },
        crosshair: { vertLine: { color: '#466070' }, horzLine: { color: '#466070' } },
        rightPriceScale: { borderColor: '#293640' },
        timeScale: { borderColor: '#293640', timeVisible: true, secondsVisible: false, rightOffset: 8, tickMarkFormatter: tickFormatter },
        localization: { locale: 'pt-BR', timeFormatter: t => new Date(t * 1000).toLocaleString('pt-BR', { weekday: 'short', day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' }) },
      });
    } catch (e) { setError(`Falha ao criar o gráfico: ${e?.message || e}`); return undefined; }
    const series = chart.addSeries(CandlestickSeries, { upColor: UP, downColor: DOWN, wickUpColor: UP, wickDownColor: DOWN, borderVisible: false });
    const overlay = new IctOverlay();
    overlay.autoscaleInfo = () => (rangeRef.current ? { priceRange: { minValue: rangeRef.current.min, maxValue: rangeRef.current.max } } : null);
    series.attachPrimitive(overlay);
    chartRef.current = chart;
    seriesRef.current = series;
    overlayRef.current = overlay;
    try { markersRef.current = createSeriesMarkers(series, []); } catch { markersRef.current = null; }
    const ro = new ResizeObserver(entries => {
      const w = entries[0]?.contentRect?.width;
      if (w && chartRef.current) { try { chartRef.current.applyOptions({ width: Math.max(280, Math.floor(w)) }); } catch { /* resize race */ } }
    });
    ro.observe(hostRef.current);
    return () => {
      ro.disconnect();
      try { markersRef.current?.detach(); } catch { /* already detached */ }
      chart.remove();
      chartRef.current = null; seriesRef.current = null; markersRef.current = null; overlayRef.current = null;
    };
  }, [height]);

  useEffect(() => {
    const series = seriesRef.current, overlay = overlayRef.current, chart = chartRef.current;
    if (!series || !overlay || !chart) return;
    try {
      if (!data) {
        rangeRef.current = null;
        framedRef.current = null;
        series.setData([]);
        markersRef.current?.setMarkers([]);
        overlay.setData([], 900, { bands: [], boxes: [], lines: [], labels: [] });
        setError('');
        return;
      }
      const offset = data.server_utc_offset_hours ?? 0;
      const barSeconds = TF_SECONDS[data.timeframe] || 900;
      const candles = buildCandles(data, offset);
      const times = candles.map(c => c.time);
      // Per-asset precision: the focused idea's digits, else the chart payload's
      // (`data.digits`, derived from the instrument by the API), else the heuristic.
      const digits = digitsOf(idea, data.digits ?? candles[candles.length - 1]?.close);
      series.applyOptions({ priceFormat: { type: 'price', precision: digits, minMove: 1 / 10 ** digits } });
      series.setData(candles);
      const last = times[times.length - 1];
      const ep = iso => serverToEpoch(iso, offset);
      const bands = [], boxes = [], lines = [];
      if (layers.sessions) {
        for (const k of data.killzones || []) {
          const from = ep(k.start), to = ep(k.end);
          if (from != null && to != null) bands.push({ from, to: to + barSeconds, fill: KZ_FILL[k.name] || 'rgba(145,160,170,.05)', label: killzoneName(k.name) });
        }
      }
      if (layers.zones) {
        const focusId = idea?.zone?.zone_id;
        for (const z of (data.zones || []).filter(z => z.zone_id !== focusId).slice(0, 8)) {
          const c = z.bias === 'bullish' ? UP : DOWN;
          boxes.push({ from: ep(z.time ?? z.created_bar_time), to: last + barSeconds * 6, top: +z.top, bottom: +z.bottom, fill: alpha(c, 0.06),
            stroke: alpha(c, 0.3), dash: [3, 3], label: `${z.kind} ${z.score ?? ''}`, text: alpha(c, 0.8) });
        }
      }
      if (layers.liquidity) {
        for (const p of data.intact_liquidity || []) {
          const c = p.side === 'buy_side' ? GOLD : BLUE;
          lines.push({ price: +p.price, from: ep(p.time), to: null, color: alpha(c, 0.85), dash: [6, 4], label: p.name });
        }
      }
      const shaped = ideaShapes(idea, times, barSeconds, offset, layers, digits);
      boxes.push(...shaped.boxes, ...vpShapes.bands);
      lines.push(...shaped.lines, ...vpShapes.lines);
      if (vpShapes.prices.length) {
        const prices = [...vpShapes.prices, ...(shaped.range ? [shaped.range.min, shaped.range.max] : [])];
        rangeRef.current = { min: Math.min(...prices), max: Math.max(...prices) };
      } else rangeRef.current = shaped.range;
      overlay.setData(times, barSeconds, { bands, boxes, lines, labels: shaped.labels });

      const markers = [...shaped.markers];
      if (layers.structure) {
        for (const e of (data.structure?.events || []).slice(-8)) {
          const t = snap(times, ep(e.time));
          if (t == null) continue;
          const bull = e.direction === 'bullish';
          markers.push({ time: t, position: bull ? 'belowBar' : 'aboveBar', color: alpha(bull ? UP : DOWN, 0.7), shape: bull ? 'arrowUp' : 'arrowDown', text: e.type });
        }
        for (const s of (data.sweeps || []).slice(-6)) {
          const t = snap(times, ep(s.time));
          if (t == null) continue;
          markers.push({ time: t, position: s.side === 'buy_side' ? 'aboveBar' : 'belowBar', color: alpha(GOLD, 0.8), shape: 'circle', text: s.pool });
        }
      }
      if (layers.ideas) {
        // Stored ideas of this symbol+timeframe (API `ideas` payload), newest first;
        // the focused idea is skipped — its full drawing already exists above.
        const seenIdeas = new Set();
        for (const it of data.ideas || []) {
          if (!it.idea_id || it.idea_id === idea?.idea_id || seenIdeas.has(it.idea_id)) continue;
          seenIdeas.add(it.idea_id);
          const t = snap(times, ep(it.detected_at));
          if (t == null) continue;
          const long = it.direction === 'long';
          const color = it.state === 'alvo' ? UP : it.state === 'stop' ? DOWN : GOLD;
          const active = !['alvo', 'stop', 'tempo', 'cancelada', 'expirada', 'invalidada'].includes(it.state);
          markers.push({ time: t, position: long ? 'belowBar' : 'aboveBar', color: alpha(color, active ? 0.95 : 0.55),
            shape: long ? 'arrowUp' : 'arrowDown', text: `ideia ${it.tier ?? ''} ${it.score ?? ''}`.trim() });
        }
      }
      markers.sort((a, b) => a.time - b.time);
      try { markersRef.current?.setMarkers(markers.slice(-80)); } catch { /* invalid marker */ }

      // Default framing: first draw of a frame. Re-framing on idea/timeframe
      // change; a reset re-frames structurally because the PARENT remounts this
      // component via `key` (a fresh instance always frames by default).
      const frameKey = `${data.symbol}|${data.timeframe}|${idea?.idea_id || ''}`;
      if (framedRef.current !== frameKey && times.length) {
        framedRef.current = frameKey;
        const startT = idea ? Math.min(...[ep(idea.zone?.time), ep(idea.sweep?.time), ep(idea.detected_at)].filter(v => v != null)) : null;
        let from = Math.max(0, times.length - 160);
        if (startT != null && Number.isFinite(startT)) from = Math.max(0, times.findIndex(t => t >= startT) - 25);
        const endT = idea?.resolved_at ? ep(idea.resolved_at) : null;
        const toIdx = endT != null ? Math.min(times.length - 1, Math.max(from + 30, times.findIndex(t => t >= endT) + 12)) : times.length - 1;
        chart.timeScale().setVisibleLogicalRange({ from, to: (toIdx < 0 ? times.length - 1 : toIdx) + 6 });
      }
      setError('');
    } catch (e) {
      setError(`Falha ao desenhar o gráfico: ${e?.message || e}`);
    }
  }, [data, idea, layers]);

  const empty = !data ? 'Selecione uma ideia para ver o gráfico.' : !data.bars?.length ? 'Sem barras para este timeframe.' : null;
  return (
    <div className="ict-chart-wrap">
      <div ref={hostRef} className="ict-lwc" style={{ height }} role="img" aria-label={data ? `Gráfico ${data.symbol} ${data.timeframe}` : 'Gráfico'} />
      {empty && !error && <div className="ict-chart-empty">{empty}</div>}
      {error && <div className="error">{error}</div>}
      {vpShapes.note && <p className="ict-chart-note ict-vp-note">{vpShapes.note}</p>}
    </div>
  );
}
