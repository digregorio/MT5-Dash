import React, { useEffect, useRef, useState } from 'react';
import { createChart, CandlestickSeries, LineStyle, createSeriesMarkers } from 'lightweight-charts';

/** "2026-10-04T07:30:00" (hora do SERVIDOR, naive) -> epoch cujo rótulo UTC == parede do servidor. */
export function serverWallToUtcEpoch(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?/.exec(String(iso || ''));
  if (!m) return null;
  return Math.floor(Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0)) / 1000);
}

const UP = '#62e2a2', DOWN = '#ff7777', GOLD = '#f2c879', BLUE = '#76b7ff', MUTED = '#82909a';

/**
 * Candles + marcadores de estrutura/sweep + price-lines da zona em foco.
 * `data` = payload de /api/ict/chart. `focusZoneId` = chart_ref.zone_id a destacar.
 */
export default function IctChart({ data, focusZoneId }) {
  const hostRef = useRef(null);
  const chartRef = useRef(null);
  const seriesRef = useRef(null);
  const markersRef = useRef(null);
  const linesRef = useRef([]);
  const [internalError, setInternalError] = useState('');

  useEffect(() => {
    if (!hostRef.current || chartRef.current) return;
    let chart;
    try {
      chart = createChart(hostRef.current, {
        height: 460,
        layout: { background: { color: 'transparent' }, textColor: '#91a0aa', attributionLogo: true },
        grid: { vertLines: { color: 'rgba(41,54,64,.5)' }, horzLines: { color: 'rgba(41,54,64,.5)' } },
        crosshair: { vertLine: { color: '#466070' }, horzLine: { color: '#466070' } },
        rightPriceScale: { borderColor: '#293640' },
        timeScale: { borderColor: '#293640', timeVisible: true, secondsVisible: false },
      });
    } catch (e) { setInternalError(`Falha ao criar o gráfico: ${e?.message || e}`); return; }
    const series = chart.addSeries(CandlestickSeries, {
      upColor: UP, downColor: DOWN, wickUpColor: UP, wickDownColor: DOWN, borderVisible: false,
    });
    chartRef.current = chart;
    seriesRef.current = series;
    try { markersRef.current = createSeriesMarkers(series, []); } catch { markersRef.current = null; }
    const ro = new ResizeObserver(entries => {
      const w = entries[0]?.contentRect?.width;
      if (w && chartRef.current) { try { chartRef.current.applyOptions({ width: Math.max(280, Math.floor(w)) }); } catch { /* redimensão */ } }
    });
    ro.observe(hostRef.current);
    return () => { ro.disconnect(); try { markersRef.current?.detach(); } catch { /* detach */ } chart.remove(); chartRef.current = null; seriesRef.current = null; markersRef.current = null; };
  }, []);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series || !data) return;
    try {
      const bars = (data.bars || []).slice(-400);
      const candles = [];
      const byTime = new Map();
      for (const b of bars) {
        const t = serverWallToUtcEpoch(b.time);
        if (t == null || byTime.has(t)) continue;
        const o = +b.open, h = +b.high, l = +b.low, c = +b.close;
        if (![o, h, l, c].every(Number.isFinite)) continue;
        byTime.set(t, b);
        candles.push({ time: t, open: o, high: h, low: l, close: c });
      }
      candles.sort((a, b) => a.time - b.time);
      series.setData(candles);

      const markers = [];
      for (const e of (data.structure?.events || []).slice(-24)) {
        const t = serverWallToUtcEpoch(e.time);
        if (t == null || !byTime.has(t)) continue;
        const bull = e.direction === 'bullish';
        markers.push({ time: t, position: bull ? 'belowBar' : 'aboveBar', color: bull ? UP : DOWN,
          shape: bull ? 'arrowUp' : 'arrowDown', text: e.type || '' });
      }
      for (const s of (data.sweeps || []).slice(-12)) {
        const t = serverWallToUtcEpoch(s.time);
        if (t == null || !byTime.has(t)) continue;
        markers.push({ time: t, position: s.side === 'buy_side' ? 'aboveBar' : 'belowBar', color: GOLD,
          shape: 'circle', text: s.pool || '' });
      }
      markers.sort((a, b) => a.time - b.time);
      try { markersRef.current?.setMarkers(markers.slice(-40)); } catch { /* marcadores */ }

      for (const l of linesRef.current) { try { series.removePriceLine(l); } catch { /* já removida */ } }
      linesRef.current = [];
      const line = opts => {
        if (!Number.isFinite(+opts.price)) return;
        try { linesRef.current.push(series.createPriceLine(opts)); } catch { /* preço inválido */ }
      };
      const focus = (data.zones || []).find(z => z.zone_id === focusZoneId);
      if (focus) {
        const c = focus.bias === 'bullish' ? UP : focus.bias === 'bearish' ? DOWN : BLUE;
        line({ price: focus.top, color: c, lineWidth: 2, lineStyle: LineStyle.Solid, axisLabelVisible: true, title: `${focus.kind} topo` });
        line({ price: focus.bottom, color: c, lineWidth: 2, lineStyle: LineStyle.Solid, axisLabelVisible: true, title: `${focus.kind} fundo` });
        if (focus.ce != null) line({ price: focus.ce, color: c, lineWidth: 1, lineStyle: LineStyle.Dashed, axisLabelVisible: true, title: 'CE 50%' });
      }
      const rng = data.dealing_range;
      if (rng) {
        line({ price: rng.equilibrium, color: MUTED, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: 'EQ 50%' });
        line({ price: rng.ote_top, color: GOLD, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: 'OTE' });
        line({ price: rng.ote_bottom, color: GOLD, lineWidth: 1, lineStyle: LineStyle.Dotted, axisLabelVisible: true, title: 'OTE' });
      }
      try { chartRef.current?.timeScale().scrollToRealTime(); } catch { /* sem dados */ }
      setInternalError('');
    } catch (e) {
      // Nunca derrubar a página: erro de render vira mensagem no painel.
      setInternalError(`Falha ao desenhar o gráfico: ${e?.message || e}`);
    }
  }, [data, focusZoneId]);

  // O container do gráfico é SEMPRE renderizado: o efeito de criação roda no
  // mount e aplicar dados depois. Retornar cedo aqui impedia o gráfico de
  // nascer (host inexistente no mount -> createChart nunca executado).
  const emptyMsg = !data ? 'Selecione um setup, zona ou alerta para desenhar o gráfico.'
    : !data.bars?.length ? 'Sem barras.' : null;
  return (
    <div style={{ position: 'relative' }}>
      <div ref={hostRef} className="ict-lwc" role="img" aria-label={data ? `Gráfico ${data.symbol} ${data.timeframe}` : 'Gráfico'} />
      {emptyMsg && !internalError && <div className="empty small" style={{ position: 'absolute', inset: 0, display: 'grid', placeItems: 'center', pointerEvents: 'none', background: 'transparent' }}>{emptyMsg}</div>}
      {internalError && <div className="error">{internalError}</div>}
    </div>
  );
}
