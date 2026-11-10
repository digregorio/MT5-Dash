import React, { useEffect, useRef, useState } from 'react';
import { createChart, CandlestickSeries, LineSeries, createSeriesMarkers } from 'lightweight-charts';
import { api } from '../lib.jsx';
import { digitsOf, serverToEpoch } from '../ict/format.js';
import { IctOverlay } from '../ict/overlay.js';

const UP = '#62e2a2', DOWN = '#ff7777', DEMA_COLOR = '#f2c879';
const ZONE = '255,159,67', LEVEL = '127,29,29';   // Sweep Reversal Map colors (#FF9F43 / #7F1D1D)
const TF_SECONDS = { M5: 300, M15: 900, M30: 1800, H1: 3600, H4: 14400, D1: 86400 };

function tickFormatter(t, type) {
  const d = new Date(t * 1000);
  if (type === 0) return String(d.getFullYear());
  if (type === 1) return d.toLocaleDateString('pt-BR', { month: 'short' });
  if (type === 2) return d.toLocaleDateString('pt-BR', { day: '2-digit', month: '2-digit' });
  return d.toLocaleTimeString('pt-BR', { hour: '2-digit', minute: '2-digit' });
}

const ep = iso => serverToEpoch(iso, 0);

/** Trade entry/exit markers snapped onto the bar times (null time -> dropped). */
function tradeMarkers(trades, times) {
  const snap = t => {
    if (t == null) return null;
    let best = null;
    for (const x of times) { if (x <= t) best = x; else break; }
    return best;
  };
  const out = [];
  for (const tr of trades || []) {
    const long = tr.direction === 'long';
    const isOpen = tr.exit_price == null;
    const at = snap(ep(tr.entry_time));
    if (at != null) out.push({
      time: at, position: long ? 'belowBar' : 'aboveBar', color: long ? UP : DOWN,
      shape: long ? 'arrowUp' : 'arrowDown', text: isOpen ? 'ENTRADA (em curso)' : 'ENTRADA', size: 2,
    });
    const xt = snap(ep(tr.exit_time));
    if (xt != null) out.push({ time: xt, position: long ? 'aboveBar' : 'belowBar', color: '#82909a', shape: 'square', text: `saída ${tr.exit_reason || ''} ${tr.profit_r != null ? `${tr.profit_r > 0 ? '+' : ''}${Number(tr.profit_r).toFixed(2)}R` : ''}` });
  }
  return out.sort((a, b) => a.time - b.time);
}

/** Sweep Reversal Map shapes: zone boxes, dotted/solid level line, pivot "×". */
function sweepShapes(sweeps, times, barSeconds) {
  const boxes = [], lines = [], labels = [];
  const lastT = times[times.length - 1];
  const addZone = z => {
    if (!z || z.level == null || z.extreme == null) return;
    const from = ep(z.start_time), pivotT = ep(z.pivot_time);
    if (from == null || pivotT == null) return;
    const bear = z.side === 'bearish';
    const top = bear ? +z.extreme : +z.level;
    const bottom = bear ? +z.level : +z.extreme;
    const confT = z.confirmed ? ep(z.confirmed_time) : null;
    const to = z.confirmed && confT != null ? confT + 2 * barSeconds : lastT + barSeconds;
    boxes.push({ from, to, top, bottom, fill: `rgba(${ZONE},${z.confirmed ? 0.65 : 0.12})`,
                 stroke: `rgba(${ZONE},${z.confirmed ? 0.95 : 0.35})`, width: 1 });
    lines.push({ price: +z.level, from: pivotT, to, color: `rgba(${LEVEL},${z.confirmed ? 0.8 : 0.25})`,
                 dash: z.confirmed ? [] : [3, 3], label: z.confirmed ? 'sweep ✓' : 'sweep…' });
    labels.push({ time: pivotT, price: +z.level, text: '×', color: `rgba(${LEVEL},0.9)` });
  };
  (sweeps?.confirmed || []).forEach(addZone);
  addZone(sweeps?.developing?.bearish);
  addZone(sweeps?.developing?.bullish);
  return { boxes, lines, labels };
}

/**
 * DEMA Supertrend chart for one symbol: candles + DEMA line + Supertrend
 * (green while bullish, red while bearish) + ledger trade markers + Sweep
 * Reversal Map zones. Bars/series come from GET /api/dema-supertrend/chart.
 */
/**
 * DEMA Supertrend chart for one symbol: candles + DEMA line + Supertrend
 * (green while bullish, red while bearish) + ledger trade markers + Sweep
 * Reversal Map zones. Bars/series come from GET /api/dema-supertrend/chart.
 *
 * Reset contract (same as IctChart): the wrapper owns the nonce and remounts
 * the canvas component via `key` — a fresh chart instance always frames by
 * default, independent of effect timing.
 */
export default function DstChart({ symbol, timeframe, count = 500, trades, height = 420 }) {
  const [resetSignal, setResetSignal] = useState(0);
  if (!symbol) return <div className="empty small">Selecione um ativo no board.</div>;
  return (
    <div className="ict-chart-wrap">
      <div className="ict-chart-toolbar">
        <div className="ict-seg" role="group" aria-label="Reset gráfico DEMA">
          <button type="button" title="Voltar ao enquadramento original"
            onClick={() => setResetSignal(n => n + 1)}>↺</button>
        </div>
      </div>
      {staleNote && <div className="muted small" style={{ padding: '4px 8px' }}>{staleNote}</div>}
      <DstChartCanvas key={`dst-chart-${symbol}-${timeframe}-${resetSignal}`}
        symbol={symbol} timeframe={timeframe} count={count} trades={trades} height={height} />
    </div>
  );
}

function DstChartCanvas({ symbol, timeframe, count = 500, trades, height = 420 }) {
  const hostRef = useRef(null);
  const chartRef = useRef(null);
  const candleRef = useRef(null);
  const demaRef = useRef(null);
  const stUpRef = useRef(null);
  const stDnRef = useRef(null);
  const markersRef = useRef(null);
  const priceLinesRef = useRef([]);
  const sweepOverlayRef = useRef(null);
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [staleNote, setStaleNote] = useState('');
  const framedRef = useRef('');

  useEffect(() => {
    let alive = true;
    setLoading(true); setError(''); setData(null); setStaleNote('');
    api(`/api/dema-supertrend/chart?symbol=${encodeURIComponent(symbol)}&timeframe=${timeframe}&count=${count}`)
      .then(d => { if (alive) setData(d); })
      .catch(e => { if (alive) setError(e.message); })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [symbol, timeframe, count]);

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
        localization: { locale: 'pt-BR' },
      });
      const candle = chart.addSeries(CandlestickSeries, { upColor: UP, downColor: DOWN, wickUpColor: UP, wickDownColor: DOWN, borderVisible: false });
      const mkLine = color => chart.addSeries(LineSeries, { color, lineWidth: 1, priceLineVisible: false, lastValueVisible: false });
      chartRef.current = chart;
      candleRef.current = candle;
      demaRef.current = mkLine(DEMA_COLOR);
      stUpRef.current = mkLine(UP);
      stDnRef.current = mkLine(DOWN);
      try { markersRef.current = createSeriesMarkers(candle, []); } catch { markersRef.current = null; }
      try {
        const sweepOverlay = new IctOverlay();
        candle.attachPrimitive(sweepOverlay);
        sweepOverlayRef.current = sweepOverlay;
      } catch { sweepOverlayRef.current = null; }
      const ro = new ResizeObserver(entries => {
        const w = entries[0]?.contentRect?.width;
        if (w && chartRef.current) { try { chartRef.current.applyOptions({ width: Math.max(280, Math.floor(w)) }); } catch { /* resize race */ } }
      });
      ro.observe(hostRef.current);
      return () => {
        ro.disconnect();
        try { markersRef.current?.detach(); } catch { /* already detached */ }
        chart.remove();
        chartRef.current = null; candleRef.current = null;
        demaRef.current = null; stUpRef.current = null; stDnRef.current = null; markersRef.current = null;
        priceLinesRef.current = []; sweepOverlayRef.current = null;
      };
    } catch (e) { setError(`Falha ao criar o gráfico: ${e?.message || e}`); return undefined; }
  }, [height]);

  useEffect(() => {
    const chart = chartRef.current, candle = candleRef.current;
    if (!chart || !candle || !data) return;
    try {
      if (!data.ready) return;
      const barSeconds = TF_SECONDS[data.timeframe] || 900;
      const candles = [], seen = new Set();
      for (const b of data.bars || []) {
        const t = ep(b.time);
        const o = +b.open, h = +b.high, l = +b.low, c = +b.close;
        if (t == null || seen.has(t) || ![o, h, l, c].every(Number.isFinite)) continue;
        seen.add(t);
        candles.push({ time: t, open: o, high: h, low: l, close: c });
      }
      candles.sort((a, b) => a.time - b.time);
      const times = candles.map(c => c.time);
      candle.setData(candles);
      const dema = [];
      for (const p of data.dema || []) {
        const t = ep(p.time);
        if (t != null && p.value != null && Number.isFinite(+p.value)) dema.push({ time: t, value: +p.value });
      }
      // Split the Supertrend band into two series by trend, but duplicate each
      // flip point into BOTH series so the green and red segments meet exactly
      // at the flip bar and no false line is drawn across an opposite phase.
      const stUp = [], stDn = [];
      let prevTrend = null;
      for (const p of data.supertrend || []) {
        const t = ep(p.time);
        if (t == null || p.value == null || !Number.isFinite(+p.value)) continue;
        const point = { time: t, value: +p.value };
        const cur = p.trend === 1 ? 1 : -1;
        if (prevTrend !== null && cur !== prevTrend) {
          stUp.push(point); stDn.push(point);
        } else {
          (cur === 1 ? stUp : stDn).push(point);
        }
        prevTrend = cur;
      }
      demaRef.current?.setData(dema);
      stUpRef.current?.setData(stUp);
      stDnRef.current?.setData(stDn);
      // Sweep Reversal Map zones (boxes + level + pivot marker)
      const sweepOv = sweepOverlayRef.current;
      if (sweepOv) sweepOv.setData(times, barSeconds, { bands: [], ...sweepShapes(data.sweeps, times, barSeconds) });
      const markers = tradeMarkers(trades, times);
      try { markersRef.current?.setMarkers(markers.slice(-60)); } catch { /* invalid marker */ }
      // Open trades (entrada em curso): dashed entry + stop price lines on the
      // chart so the live trade position is unmissable.
      for (const pl of priceLinesRef.current) { try { candle.removePriceLine(pl); } catch { /* gone */ } }
      priceLinesRef.current = [];
      for (const tr of (trades || []).filter(t => t.exit_price == null)) {
        const long = tr.direction === 'long';
        if (Number.isFinite(+tr.entry_price)) {
          try {
            priceLinesRef.current.push(candle.createPriceLine({
              price: +tr.entry_price, color: long ? UP : DOWN, lineWidth: 2, lineStyle: 2,
              title: `ENTRADA ${long ? 'compra' : 'venda'} (em curso)`,
            }));
          } catch { /* invalid price */ }
        }
        if (Number.isFinite(+tr.stop)) {
          try {
            priceLinesRef.current.push(candle.createPriceLine({
              price: +tr.stop, color: DOWN, lineWidth: 1, lineStyle: 2, title: 'stop',
            }));
          } catch { /* invalid price */ }
        }
      }
      // Weekend/stale market: last bar older than 3x the bar period -> hint the date.
      const lastT = times[times.length - 1];
      const ageSec = Date.now() / 1000 - lastT;
      setStaleNote(ageSec > barSeconds * 3
        ? `dados de ${new Date(lastT * 1000).toLocaleString('pt-BR', { day: '2-digit', month: '2-digit', hour: '2-digit', minute: '2-digit' })} — mercado fechado`
        : '');
      // Per-asset precision: real digits from the payload when present (the API
      // derives them from the instrument), else the digitsOf heuristic on the last
      // close — never the string-count heuristic (personalization fix).
      const digits = digitsOf(null, data.digits ?? candles[candles.length - 1]?.close);
      candle.applyOptions({ priceFormat: { type: 'price', precision: digits, minMove: 1 / 10 ** digits } });
      // Default framing on the first draw of a frame only — the 30 s board poll
      // must NEVER yank the operator's pan/zoom back (the "keeps jumping" bug).
      // A reset re-frames structurally: the WRAPPER remounts this component via `key`.
      const frameKey = `${data.symbol || symbol}|${data.timeframe}`;
      if (framedRef.current !== frameKey && times.length) {
        framedRef.current = frameKey;
        chart.timeScale().setVisibleLogicalRange({ from: Math.max(0, times.length - 180), to: times.length - 1 + 6 });
      }
    } catch (e) {
      setError(`Falha ao desenhar o gráfico: ${e?.message || e}`);
    }
  }, [data, trades, symbol, timeframe]);

  return (
    <div className="ict-chart-wrap">
      <div ref={hostRef} className="ict-lwc" style={{ height }} role="img" aria-label={`Gráfico DEMA Supertrend ${symbol} ${timeframe}`} />
      {loading && <div className="empty small">Carregando barras…</div>}
      {!loading && error && <div className="error" role="alert">{error}</div>}
      {!loading && !error && data && !data.ready && <div className="empty small">{data.reason || 'Indicadores aquecendo (precisam ~400 barras fechadas).'}</div>}
    </div>
  );
}
