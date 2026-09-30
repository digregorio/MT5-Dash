import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api, num, shortDate, dateTime, Panel, Table, Badge } from '../lib.jsx';

const SEV = { high: 'bad', warning: 'warn', info: 'muted' };
const TYPE_LABEL = { ZONE_CREATED: 'Zona criada', PRICE_APPROACHING: 'Preço se aproximando', PRICE_IN_ZONE: 'Preço na zona', PRICE_AT_CE: 'Preço no CE', SWEEP_DETECTED: 'Sweep de liquidez', MSS_CONFIRMED: 'MSS confirmado', ZONE_INVALIDATED: 'Zona invalidada', KILLZONE_OPEN: 'Killzone aberta', SETUP_READY: 'Setup pronto' };
const KIND_COLOR = { OB: 'rgba(118,183,255,', BREAKER: 'rgba(242,200,121,', FVG: 'rgba(98,226,162,' };

const tierLabel = setup => setup.tier || (setup.score >= 80 ? 'A+' : setup.score >= 70 ? 'A' : 'WATCH');
const alertTimeLabel = value => value ? dateTime(value) : 'Horário não informado';

function Chart({ data }) {
  if (!data) return <div className="empty small">Selecione um setup ou alerta para desenhar o gráfico.</div>;
  const bars = data.bars.slice(-160);
  if (!bars.length) return <div className="empty small">Sem barras.</div>;
  const w = 1100, h = 460, p = { l: 10, r: 90, t: 16, b: 34 };
  const zones = (data.zones || []).filter(z => ['active', 'mitigated', 'partial'].includes(z.status));
  const rng = data.dealing_range;
  const hi = Math.max(...bars.map(b => b.high), ...zones.map(z => z.top), rng ? rng.high : -Infinity);
  const lo = Math.min(...bars.map(b => b.low), ...zones.map(z => z.bottom), rng ? rng.low : Infinity);
  const pad = (hi - lo) * 0.04 || 1;
  const yMax = hi + pad, yMin = lo - pad;
  const px = i => p.l + (i + 0.5) * ((w - p.l - p.r) / bars.length), py = v => p.t + (yMax - v) / (yMax - yMin) * (h - p.t - p.b);
  const bw = Math.max(2, (w - p.l - p.r) / bars.length * 0.65);
  const idx = t => bars.findIndex(b => b.time === t);
  const level = (y, label, color, dash) => <g><line x1={p.l} x2={w - p.r} y1={py(y)} y2={py(y)} stroke={color} strokeDasharray={dash || '4 4'} opacity=".8" /><text x={w - p.r + 4} y={py(y) + 4} className="axis-label" fill={color}>{label} {num(y, 5)}</text></g>;
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="chart-svg ict-chart" role="img" aria-label={`${data.symbol} ${data.timeframe}`}>
      {rng && <>
        <rect x={p.l} y={py(rng.high)} width={w - p.l - p.r} height={Math.max(0, py(rng.equilibrium) - py(rng.high))} fill="rgba(255,119,119,.05)" />
        <rect x={p.l} y={py(rng.equilibrium)} width={w - p.l - p.r} height={Math.max(0, py(rng.low) - py(rng.equilibrium))} fill="rgba(98,226,162,.05)" />
        <rect x={p.l} y={py(rng.ote_top)} width={w - p.l - p.r} height={Math.max(0, py(rng.ote_bottom) - py(rng.ote_top))} fill="rgba(242,200,121,.10)" />
        {level(rng.equilibrium, 'EQ 50%', '#c8d1d6')}{level(rng.ote_top, 'OTE 62%', '#f2c879', '2 4')}{level(rng.ote_bottom, 'OTE 79%', '#f2c879', '2 4')}
      </>}
      {zones.map(z => { const k = idx(z.time); if (k < 0) return null; const start = k; const x = px(start) - bw / 2; const color = KIND_COLOR[z.kind] || 'rgba(200,200,200,'; return <g key={z.zone_id}>
        <rect x={x} y={py(z.top)} width={w - p.r - x} height={Math.max(1, py(z.bottom) - py(z.top))} fill={`${color}${z.setup ? '.28' : '.16'})`} stroke={`${color}.9)`} strokeWidth={z.setup ? 1.5 : 0.8} />
        {z.kind === 'FVG' && <line x1={x} x2={w - p.r} y1={py(z.ce)} y2={py(z.ce)} stroke={`${color}.9)`} strokeDasharray="2 3" />}
        <text x={x + 4} y={py(z.top) + 11} className="axis-label" fill={`${color}1)`}>{z.kind} {z.bias === 'bullish' ? '▲' : '▼'} {z.score}</text>
      </g>; })}
      {(data.liquidity || []).filter(l => ['PDH', 'PDL', 'PWH', 'PWL', 'EQH', 'EQL'].includes(l.kind)).map((l, i) => <g key={`${l.kind}-${i}`}>{level(l.price, l.kind, l.side === 'buy_side' ? '#ff9f9f' : '#8fe3bd', '1 5')}</g>)}
      {bars.map((b, i) => { const up = b.close >= b.open; const c = up ? '#62e2a2' : '#ff7777'; return <g key={b.time}>
        <line x1={px(i)} x2={px(i)} y1={py(b.high)} y2={py(b.low)} stroke={c} />
        <rect x={px(i) - bw / 2} y={py(Math.max(b.open, b.close))} width={bw} height={Math.max(1, Math.abs(py(b.open) - py(b.close)))} fill={c} />
      </g>; })}
      {(data.structure?.events || []).map((e, i) => { const k = idx(e.time); if (k < 0) return null; return <text key={i} x={px(k)} y={e.direction === 'bullish' ? py(e.price) - 6 : py(e.price) + 14} textAnchor="middle" className="axis-label" fill={e.direction === 'bullish' ? '#62e2a2' : '#ff7777'}>{e.type}</text>; })}
      {(data.sweeps || []).map((s, i) => { const k = idx(s.time); if (k < 0) return null; return <text key={i} x={px(k)} y={s.side === 'buy_side' ? py(s.pool_price) - 18 : py(s.pool_price) + 26} textAnchor="middle" className="axis-label" fill="#f2c879">⚡ {s.pool}</text>; })}
      <text x={p.l} y={h - 8} className="axis-label">{shortDate(bars[0].time)}</text><text x={w - p.r} y={h - 8} textAnchor="end" className="axis-label">{shortDate(bars.at(-1).time)} · {data.timeframe} · ATR {num(data.atr, 5)} · viés {data.bias || '—'}</text>
    </svg>
  );
}

export default function IctAlerts({ health: apiHealth }) {
  const [health, setHealth] = useState(null);
  const [setups, setSetups] = useState([]);
  const [setupIntegrity, setSetupIntegrity] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [hit, setHit] = useState(null);
  const [minScore, setMinScore] = useState(60);
  const [type, setType] = useState('');
  const [symbol, setSymbol] = useState('');
  const [chart, setChart] = useState(null);
  const [chartSel, setChartSel] = useState(null);
  const [onlyOte, setOnlyOte] = useState(false);
  const [onlyDisp, setOnlyDisp] = useState(false);
  const [onlyKz, setOnlyKz] = useState(false);
  const [hideSuppressed, setHideSuppressed] = useState(true);
  const [error, setError] = useState('');
  const [chartError, setChartError] = useState('');

  const load = useCallback(async () => {
    try {
      const [h, s, a] = await Promise.all([api('/api/ict/health'), api(`/api/ict/setups?min_score=${minScore}&limit=100`), api(`/api/ict/alerts?limit=200&min_score=0${type ? `&type=${type}` : ''}${symbol ? `&symbol=${encodeURIComponent(symbol)}` : ''}`)]);
       setHealth(h); setSetups(s.items || []); setSetupIntegrity(s.integrity || null); setAlerts(a.items || []); setError('');
    } catch (e) { setError(e.message); }
  }, [minScore, type, symbol]);
  const loadHit = useCallback(async () => {
    try { setHit(await api('/api/ict/hit-rate')); } catch (e) { /* skeleton keeps panel usable */ }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  useEffect(() => { loadHit(); }, [loadHit]);

  useEffect(() => {
    if (!chartSel) return;
    const ctrl = new AbortController();
    setChartError('');
    setChart(null);
    api(`/api/ict/chart?symbol=${encodeURIComponent(chartSel.symbol)}&timeframe=${chartSel.timeframe}&count=200`, { signal: ctrl.signal }).then(d => setChart(d)).catch(e => { if (e.name !== 'AbortError') setChartError(e.message || 'Não foi possível carregar as barras deste ativo.'); });
    return () => ctrl.abort();
  }, [chartSel]);

  const w = health?.worker || {};
  const symbols = useMemo(() => (health?.symbols || []).slice().sort((a, b) => (b.best_score || 0) - (a.best_score || 0)), [health]);
  const tone = w.state === 'RUNNING' ? 'ok' : w.state === 'WAITING_WORKER' || w.state === 'DEGRADED' ? 'warn' : 'bad';
  const visibleAlerts = alerts.filter(a => a.symbol !== '*');
  const alertCounts = useMemo(() => ({
    total: alerts.length,
    high: alerts.filter(a => a.severity === 'high').length,
    warning: alerts.filter(a => a.severity === 'warning').length,
    setups: setups.filter(s => !s.suppressed && s.score >= 70).length,
  }), [alerts, setups]);

  return <>
    {error && <div className="error" role="alert">{error}</div>}
    <Panel title="Motor ICT/SMC" action={<Badge tone={tone}>{w.state || 'NUNCA INICIADO'}</Badge>}>
      <div className="facts">
        <span>Worker MT5 <Badge tone={health?.mt5_ticks_fresh ? 'ok' : health?.mt5_worker_ready ? 'warn' : 'bad'}>{health?.mt5_ticks_fresh ? 'conectado (full)' : health?.mt5_worker_ready ? 'degradado (só estrutural)' : 'indisponível'}</Badge></span><span>Modo ICT <b>{health?.worker_mode || health?.worker?.mode || '—'}</b></span>
        <span>Ciclos <b>{w.cycles ?? 0}</b> · última atualização <b>{w.updated_at ? dateTime(w.updated_at) : '—'}</b></span>
        <span>Universo <b>{w.universe?.mapped ?? 0}</b> mapeados · <b>{w.universe?.unmapped ?? 0}</b> sem símbolo na corretora</span>
        <span>Timeframes <b>{(w.timeframes || []).join(', ')}</b> · HTF <b>{w.htf}</b></span>
        <span>Zonas <b>{w.stats?.zones ?? 0}</b> · setups <b>{w.stats?.setups ?? 0}</b> · alertas <b>{w.stats?.alerts ?? 0}</b></span>
        <span>Contexto EdgeFinder <Badge tone={health?.context?.status === 'live' ? 'ok' : 'muted'}>{health?.context?.status || '—'}</Badge></span>
        <span>Score mínimo <b>{w.config?.min_setup_score}</b> · proximidade <b>{w.config?.proximity_atr} ATR</b> · cooldown <b>{w.config?.cooldown_seconds ? `${w.config.cooldown_seconds / 60} min` : '—'}</b></span>
      </div>
      {w.error && <div className="warning">{w.error}</div>}
      {(w.recent_errors || []).length > 0 && <details className="details"><summary>{w.recent_errors.length} erro(s) recente(s)</summary><ul>{w.recent_errors.map((e, i) => <li key={i}>{e}</li>)}</ul></details>}
      <p className="helper">Alertas são identificação, não execução: este processo só envia comandos de leitura (GET_RATES/GET_TICKS) ao worker MT5 e nunca deriva alertas de dados fixture ou stale. Alertas <b>PRICE_*</b> exigem tick fresco.</p>
    </Panel>

    <section className="ict-command-center" aria-label="Resumo dos alertas ICT e SMC">
      <div className="ict-command-copy">
        <span className="eyebrow">CENTRAL DE DECISÃO</span>
        <h2>O que merece atenção agora</h2>
        <p>Comece pelos setups operáveis. Use o feed para entender o evento que mudou o estado do mercado.</p>
      </div>
      <div className="ict-summary-grid">
        <div className="ict-summary ict-summary-primary"><span>Setups operáveis</span><strong>{alertCounts.setups}</strong><small>Score 70+ sem supressão</small></div>
        <div className="ict-summary ict-summary-danger"><span>Alta prioridade</span><strong>{alertCounts.high}</strong><small>Requer leitura imediata</small></div>
        <div className="ict-summary ict-summary-warning"><span>Atenção</span><strong>{alertCounts.warning}</strong><small>Confirme o próximo gate</small></div>
        <div className="ict-summary"><span>Eventos recentes</span><strong>{alertCounts.total}</strong><small>Últimos 200 eventos</small></div>
      </div>
    </section>

    <div className="dashboard-grid">
      <section>
        <Panel title="Fila de alta probabilidade (gates ICT)" action={<label className="inline"><span>Score ≥</span><input type="number" min="0" max="100" value={minScore} onChange={e => setMinScore(Number(e.target.value) || 0)} /></label>}>
          <div className="inline-filters"><label className="inline"><input type="checkbox" checked={onlyOte} onChange={e => setOnlyOte(e.target.checked)} /> OTE</label><label className="inline"><input type="checkbox" checked={onlyDisp} onChange={e => setOnlyDisp(e.target.checked)} /> Displacement+FVG</label><label className="inline"><input type="checkbox" checked={onlyKz} onChange={e => setOnlyKz(e.target.checked)} /> Killzone ativa</label><label className="inline"><input type="checkbox" checked={hideSuppressed} onChange={e => setHideSuppressed(e.target.checked)} /> Ocultar suprimidos</label></div>
           <p className="helper">Índice de confluência (heurístico, não probabilidade). Tier <b>A+ ≥80</b> (todos gates + OTE) · <b>A 70–79</b> · <b>Watch 55–69</b> (1 gate âmbar ou sem FVG) · Suprimidos por notícia ficam em cinza com motivo.{setupIntegrity?.excluded_invalid ? ` ${setupIntegrity.excluded_invalid} registro(s) inválido(s) foram ocultados por integridade.` : ''}</p>
          {(() => { const vis = setups.filter(s => (!onlyOte || s.gates?.ote) && (!onlyDisp || s.gates?.displacement_fvg) && (!onlyKz || s.gates?.killzone_active) && (!hideSuppressed || !s.suppressed)); const aplus = vis.filter(s => (s.tier === 'A+' || s.score >= 80) && !s.suppressed); const a = vis.filter(s => !(s.tier === 'A+' || s.score >= 80) && s.score >= 70 && !s.suppressed); const watch = vis.filter(s => s.score < 70 && !s.suppressed); const supp = vis.filter(s => s.suppressed);
           const row = s => [<div className="ict-asset-cell"><b>{s.symbol}</b><small>{s.timeframe} · {s.zone_kind || 'zona'}</small></div>, <span><Badge tone={s.direction === 'long' ? 'ok' : 'bad'}>{s.direction === 'long' ? 'COMPRA' : 'VENDA'}</Badge><span className="ict-tier">{tierLabel(s)}</span>{s.suppressed ? <Badge tone="muted">suprimido</Badge> : null}</span>, <div className="ict-score-cell"><b className={s.score >= 75 ? 'positive' : ''}>{s.score}</b><small>/ 100</small></div>, <div className="ict-levels"><span><b>Entrada</b> {num(s.entry, 5)}</span><span><b>Stop</b> {num(s.sl, 5)}</span><span><b>Alvos</b> {num(s.tp1, 5)} / {num(s.tp2, 5)}</span><small>R {s.r_multiple ?? '—'} · {(s.confluences || []).slice(0, 2).join(' · ') || 'Sem confluência adicional'}</small></div>, <button className="ict-row-action" onClick={() => setChartSel({ symbol: s.symbol, timeframe: s.timeframe })}>Abrir gráfico</button>];
           const T = ({t, rows}) => rows.length ? <><h3 className="ict-group-heading">{t} <span>{rows.length}</span></h3><Table h={['Ativo', 'Direção', 'Score', 'Níveis e contexto', '']} empty="—" r={rows.map(row)} /></> : null;
          return <><T t="A+ / A — operáveis" rows={[...aplus, ...a]} /><T t="Watch — aguardar gate" rows={watch} /><T t="Suprimidos (notícia/cooldown)" rows={supp} />{!vis.length && <div className="empty small">Nenhum setup nos filtros. Alivie OTE/Displacement ou baixe o score.</div>}</>; })()}
        </Panel>
        <Panel title="Hit-rate de zonas × trades executados">
          {hit && <div className="facts"><span>Trades avaliados <b>{hit.trades_considered}</b></span><span>Entradas dentro de zona <b>{hit.entries_in_zone}</b></span><span>Alinhadas ao viés da zona <b>{hit.entries_aligned_with_zone_bias}</b></span><span>Win rate na zona <b>{hit.sample_warning ? '—' : (hit.win_rate_in_zone ?? '—')}{!hit.sample_warning && hit.win_rate_in_zone != null ? '%' : ''}</b> · fora <b>{hit.sample_warning ? '—' : (hit.win_rate_outside_zone ?? '—')}{!hit.sample_warning && hit.win_rate_outside_zone != null ? '%' : ''}</b></span></div>}
          {hit?.sample_warning && <div className="warning">Amostra abaixo do mínimo (n&lt;{hit.min_n ?? 20}): taxas ocultadas. A nota abaixo explica o corte.</div>}
          <p className="helper">{hit?.note}</p>
        </Panel>
      </section>
      <section>
        <Panel title="Alertas recentes" action={<div className="inline-filters"><select aria-label="Filtrar tipo de alerta" value={type} onChange={e => setType(e.target.value)}><option value="">Todos os tipos</option>{Object.entries(TYPE_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select><input aria-label="Filtrar símbolo" placeholder="Símbolo" value={symbol} onChange={e => setSymbol(e.target.value.toUpperCase())} /></div>}>
          <div className="ict-feed-intro"><span>Feed cronológico</span><small>{visibleAlerts.length} alertas com ativo · atualização automática a cada 15s</small></div>
          <div className="alert-feed">
            {alerts.length === 0 && <div className="empty small">Nenhum alerta ainda.</div>}
            {alerts.map(a => <div key={a.id} className={`alert-item sev-${a.severity}`} onClick={() => a.symbol !== '*' && setChartSel({ symbol: a.symbol, timeframe: a.timeframe })} onKeyDown={e => { if (a.symbol !== '*' && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); setChartSel({ symbol: a.symbol, timeframe: a.timeframe }); } }} role={a.symbol !== '*' ? 'button' : undefined} tabIndex={a.symbol !== '*' ? 0 : undefined}>
              <div className="alert-item-top"><div className="alert-item-title"><span className={`ict-severity-dot ${a.severity}`} /><b>{a.symbol}</b><span className="muted">{a.timeframe || '—'}</span></div><small className="muted">{alertTimeLabel(a.created_at)}</small></div>
              <div className="alert-item-meta"><Badge tone={SEV[a.severity] || 'muted'}>{TYPE_LABEL[a.type] || a.type}</Badge>{a.score != null ? <span className="score">Score {a.score}</span> : null}</div>
              <div className="alert-msg">{a.message}</div>
              {(a.explanation || []).length > 0 && <div className="alert-expl">{a.explanation.slice(0, 3).join(' · ')}</div>}
            </div>)}
          </div>
        </Panel>
      </section>
    </div>

    <Panel title={chartSel ? `Gráfico · ${chartSel.symbol} ${chartSel.timeframe}` : 'Gráfico'} action={chartSel && <div className="inline-filters">{['M15', 'H1', 'H4', 'D1'].map(tf => <button key={tf} className={chartSel.timeframe === tf ? 'selected' : ''} onClick={() => setChartSel({ ...chartSel, timeframe: tf })}>{tf}</button>)}</div>}>
       {chartError && <div className="error">{chartError}. O setup pode estar antigo, sem barras persistidas, ou o símbolo pode ter mudado na corretora.</div>}
      <Chart data={chart} />
      {chart && <div className="chart-legend ict-legend"><span style={{ color: '#76b7ff' }}>■ Order Block (PRE_BREAK_OPPOSITE_CANDLE)</span><span style={{ color: '#f2c879' }}>■ Breaker / OTE</span><span style={{ color: '#62e2a2' }}>■ FVG (linha = CE)</span><span style={{ color: '#ff9f9f' }}>— liquidez buy-side</span><span style={{ color: '#8fe3bd' }}>— liquidez sell-side</span><span>⚡ sweep · BOS/CHOCH = quebra de estrutura · fundo verde = discount, vermelho = premium {chart.htf_bias ? `· viés HTF ${chart.htf_bias} (${chart.htf_bias_source})` : ''}</span></div>}
    </Panel>

    <Panel title="Universo monitorado (data-health por ativo)">
      <Table h={['Símbolo corretora', 'Canônico', 'Status', 'Viés HTF', 'Melhor score', 'Última barra', 'Analisado em', '']} empty="Universo ainda não resolvido (o alert worker precisa do worker MT5 conectado)."
        r={symbols.map(s => [s.symbol || '—', s.canonical_symbol, <Badge tone={s.status === 'mapped' ? 'ok' : s.status === 'error' ? 'bad' : 'warn'}>{s.status}{s.status === 'unmapped' ? ' · sem símbolo na corretora' : ''}</Badge>, s.bias || '—', s.best_score ?? '—', s.last_bar_time ? Object.entries(s.last_bar_time).map(([tf, t]) => `${tf} ${shortDate(t)}`).join(' · ') : '—', s.analyzed_at ? dateTime(s.analyzed_at) : '—', s.status === 'mapped' && s.symbol ? <button onClick={() => setChartSel({ symbol: s.symbol, timeframe: 'M15' })}>Gráfico</button> : null])} />
    </Panel>
  </>;
}
