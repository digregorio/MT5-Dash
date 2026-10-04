import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { api, num, shortDate, dateTime, Panel, Table, Badge } from '../lib.jsx';
import IctChart from '../ict/IctChart.jsx';

const SEV = { high: 'bad', warning: 'warn', info: 'muted' };
const TYPE_LABEL = { ZONE_CREATED: 'Zona criada', PRICE_APPROACHING: 'Preço se aproximando', PRICE_IN_ZONE: 'Preço na zona', PRICE_AT_CE: 'Preço no CE', SWEEP_DETECTED: 'Sweep de liquidez', MSS_CONFIRMED: 'MSS confirmado', ZONE_INVALIDATED: 'Zona invalidada', KILLZONE_OPEN: 'Killzone aberta', SETUP_READY: 'Setup pronto' };
const STRUCTURAL = new Set(['SETUP_READY', 'MSS_CONFIRMED', 'SWEEP_DETECTED', 'ZONE_CREATED', 'ZONE_INVALIDATED', 'KILLZONE_OPEN']);
const PRICE_STATE = { PRICE_APPROACHING: 'aproximando', PRICE_IN_ZONE: 'DENTRO', PRICE_AT_CE: 'NO CE' };
const ARTIFICIAL_SCORE = new Set(['MSS_CONFIRMED', 'SWEEP_DETECTED']);

const tierOf = s => s.tier || (s.score >= 80 ? 'A+' : s.score >= 70 ? 'A' : s.score >= 55 ? 'Watch' : 'Filtrado');
const isOperable = s => !s.suppressed && (s.tier === 'A+' || s.tier === 'A' || s.score >= 70);
const tsTitle = v => v ? `local ${dateTime(v)} · bruto ${v}` : 'Horário não informado';

function GateChips({ setup }) {
  const g = setup.gates || {};
  const chips = [
    g.ote && 'OTE', g.displacement_fvg ? 'Disp+FVG' : g.displacement ? 'Disp' : null,
    g.killzone_active ? 'KZ' : null, g.news_clear === false ? 'NOTÍCIA' : null,
  ].filter(Boolean);
  if (!chips.length) return <small className="muted">sem gates extras</small>;
  return <span className="ict-chips">{chips.map(c => <span key={c} className={c === 'NOTÍCIA' ? 'ict-chip ict-chip-bad' : 'ict-chip'}>{c}</span>)}</span>;
}

export default function IctAlerts({ health: apiHealth }) {
  const [health, setHealth] = useState(null);
  const [setups, setSetups] = useState([]);
  const [setupIntegrity, setSetupIntegrity] = useState(null);
  const [alerts, setAlerts] = useState([]);
  const [zones, setZones] = useState([]);
  const [hit, setHit] = useState(null);
  const [minScore, setMinScore] = useState(60);
  const [tf, setTf] = useState('');
  const [sev, setSev] = useState('');
  const [type, setType] = useState('');
  const [symbol, setSymbol] = useState('');
  const [tier, setTier] = useState('');
  const [showPrice, setShowPrice] = useState(false);
  const [sinceVisit, setSinceVisit] = useState(false);
  const [onlyOte, setOnlyOte] = useState(false);
  const [onlyDisp, setOnlyDisp] = useState(false);
  const [onlyKz, setOnlyKz] = useState(false);
  const [hideSuppressed, setHideSuppressed] = useState(true);
  const [universeQuery, setUniverseQuery] = useState('');
  const [error, setError] = useState('');
  const [chartSel, setChartSel] = useState(null);
  const [chart, setChart] = useState(null);
  const [chartError, setChartError] = useState('');
  const [flash, setFlash] = useState(false);
  const chartPanelRef = useRef(null);
  const visitRef = useRef(null);
  if (visitRef.current === null) {
    try {
      visitRef.current = localStorage.getItem('ict-last-visit');
      localStorage.setItem('ict-last-visit', new Date().toISOString());
    } catch { visitRef.current = null; }
  }

  const load = useCallback(async () => {
    try {
      const [h, s, a, z] = await Promise.all([
        api('/api/ict/health'),
        api(`/api/ict/setups?min_score=${minScore}&limit=100`),
        api('/api/ict/alerts?limit=500&min_score=0'),
        api(`/api/ict/zones?status=active&limit=500&min_score=${minScore}`),
      ]);
      setHealth(h); setSetups(s.items || []); setSetupIntegrity(s.integrity || null);
      setAlerts(a.items || []); setZones(z.items || []); setError('');
    } catch (e) { setError(e.message); }
  }, [minScore]);
  const loadHit = useCallback(async () => {
    try { setHit(await api('/api/ict/hit-rate')); } catch { /* painel segue utilizável */ }
  }, []);

  useEffect(() => { load(); const t = setInterval(load, 15000); return () => clearInterval(t); }, [load]);
  useEffect(() => { loadHit(); }, [loadHit]);

  useEffect(() => {
    if (!chartSel) return;
    const ctrl = new AbortController();
    setChartError('');
    setChart(null);
    api(`/api/ict/chart?symbol=${encodeURIComponent(chartSel.symbol)}&timeframe=${chartSel.timeframe}&count=200`, { signal: ctrl.signal })
      .then(d => setChart(d))
      .catch(e => { if (e.name !== 'AbortError') setChartError(e.message || 'Não foi possível carregar as barras deste ativo.'); });
    return () => ctrl.abort();
  }, [chartSel]);

  useEffect(() => {
    if (!chartSel || !chartPanelRef.current) return;
    chartPanelRef.current.scrollIntoView({ behavior: 'smooth', block: 'center' });
    setFlash(true);
    const t = setTimeout(() => setFlash(false), 1600);
    return () => clearTimeout(t);
  }, [chartSel]);

  const openChart = (symbol, timeframe, zoneId) => setChartSel({ symbol, timeframe, zoneId: zoneId || null });

  const w = health?.worker || {};
  const structural = useMemo(() => alerts.filter(a => STRUCTURAL.has(a.type) && a.symbol !== '*'), [alerts]);
  const priceByZone = useMemo(() => {
    const m = new Map();
    for (const a of alerts) {
      if (!PRICE_STATE[a.type] || !a.zone_id) continue;
      const cur = m.get(a.zone_id);
      if (!cur || String(a.created_at) > String(cur.latest.created_at)) {
        m.set(a.zone_id, { latest: a, count: (cur?.count || 0) + 1, first: cur?.first || a.created_at });
      } else {
        cur.count += 1;
      }
    }
    return m;
  }, [alerts]);
  const liveZones = useMemo(() => {
    const rows = zones
      .filter(z => !tf || z.timeframe === tf)
      .filter(z => !symbol || (z.symbol || '').toUpperCase().includes(symbol.toUpperCase()))
      .map(z => ({ zone: z, price: priceByZone.get(z.zone_id) }));
    rows.sort((a, b) => (b.zone.score || 0) - (a.zone.score || 0));
    return rows;
  }, [zones, tf, symbol, priceByZone]);
  const feed = useMemo(() => {
    let rows = showPrice ? alerts.filter(a => a.symbol !== '*') : structural;
    if (type) rows = rows.filter(a => a.type === type);
    if (sev) rows = rows.filter(a => a.severity === sev);
    if (symbol) rows = rows.filter(a => (a.symbol || '').toUpperCase().includes(symbol.toUpperCase()));
    if (sinceVisit && visitRef.current) rows = rows.filter(a => String(a.created_at) > visitRef.current);
    return rows;
  }, [alerts, structural, showPrice, type, sev, symbol, sinceVisit]);
  const newSinceVisit = useMemo(() => visitRef.current ? structural.filter(a => String(a.created_at) > visitRef.current).length : 0, [structural]);
  const operable = useMemo(() => setups.filter(isOperable), [setups]);
  const highPriority = useMemo(() => alerts.filter(a => a.type === 'PRICE_IN_ZONE' || a.type === 'PRICE_AT_CE').length, [alerts]);
  const symbols = useMemo(() => {
    const rows = (health?.symbols || []).slice();
    const rank = s => (s.status === 'mapped' ? 0 : s.status === 'error' ? 1 : 2);
    rows.sort((a, b) => rank(a) - rank(b) || (b.best_score || 0) - (a.best_score || 0));
    const q = universeQuery.trim().toUpperCase();
    return q ? rows.filter(s => (s.symbol || '').toUpperCase().includes(q) || (s.canonical_symbol || '').toUpperCase().includes(q)) : rows;
  }, [health, universeQuery]);
  const tone = w.state === 'RUNNING' ? 'ok' : w.state === 'WAITING_WORKER' || w.state === 'DEGRADED' ? 'warn' : 'bad';

  const queue = setups.filter(s =>
    (!onlyOte || s.gates?.ote) && (!onlyDisp || s.gates?.displacement_fvg) && (!onlyKz || s.gates?.killzone_active) &&
    (!hideSuppressed || !s.suppressed) && (!tier || tierOf(s) === tier) && (!tf || s.timeframe === tf) &&
    (!symbol || (s.symbol || '').toUpperCase().includes(symbol.toUpperCase())));
  const groups = [
    ['A+ / A — operáveis', queue.filter(s => isOperable(s)).sort((a, b) => b.score - a.score || (b.r_multiple || 0) - (a.r_multiple || 0))],
    ['Watch — aguardar gate', queue.filter(s => !s.suppressed && !isOperable(s))],
    ['Suprimidos (notícia/cooldown)', queue.filter(s => s.suppressed)],
  ];

  return <>
    {error && <div className="error" role="alert">{error}</div>}
    <Panel title="Motor ICT/SMC" action={<Badge tone={tone}>{w.state || 'NUNCA INICIADO'}</Badge>}>
      <div className="facts">
        <span>Worker MT5 <Badge tone={health?.mt5_ticks_fresh ? 'ok' : health?.mt5_worker_ready ? 'warn' : 'bad'}>{health?.mt5_ticks_fresh ? 'conectado (full)' : health?.mt5_worker_ready ? 'degradado (só estrutural)' : 'indisponível'}</Badge></span><span>Modo ICT <b>{health?.worker_mode || health?.worker?.mode || '—'}</b></span>
        <span>Ciclos <b>{w.cycles ?? 0}</b> · última atualização <b title={w.updated_at || ''}>{w.updated_at ? dateTime(w.updated_at) : '—'}</b></span>
        <span>Universo <b>{w.universe?.mapped ?? 0}</b> mapeados · <b>{w.universe?.unmapped ?? 0}</b> sem símbolo na corretora</span>
        <span>Timeframes <b>{(w.timeframes || []).join(', ')}</b> · HTF <b>{w.htf}</b></span>
        <span>Zonas <b>{w.stats?.zones ?? 0}</b> · setups <b>{w.stats?.setups ?? 0}</b> · alertas <b>{w.stats?.alerts ?? 0}</b></span>
        <span>Contexto EdgeFinder <Badge tone={health?.context?.status === 'live' ? 'ok' : 'muted'}>{health?.context?.status || '—'}</Badge></span>
        <span>Score mínimo <b>{w.config?.min_setup_score}</b> · proximidade <b>{w.config?.proximity_atr} ATR</b> · cooldown <b>{w.config?.cooldown_seconds ? `${w.config.cooldown_seconds / 60} min` : '—'}</b></span>
      </div>
      {w.error && <div className="warning">{w.error}</div>}
      {(w.recent_errors || []).length > 0 && <details className="details"><summary>{w.recent_errors.length} erro(s) recente(s)</summary><ul>{w.recent_errors.map((e, i) => <li key={i}>{e}</li>)}</ul></details>}
      <p className="helper">Alertas são identificação, não execução: este processo só envia comandos de leitura (GET_RATES/GET_TICKS) ao worker MT5 e nunca deriva alertas de dados fixture ou stale. Alertas <b>PRICE_*</b> exigem tick fresco. <b>Alertas em hora local; gráfico em hora do servidor (MT5).</b></p>
    </Panel>

    <section className="ict-command-center" aria-label="Resumo dos alertas ICT e SMC">
      <div className="ict-command-copy">
        <span className="eyebrow">CENTRAL DE DECISÃO</span>
        <h2>O que merece atenção agora</h2>
        <p>Comece pelos setups operáveis. Zonas vivas mostram o estado atual; o feed conta o evento que mudou o estado.</p>
      </div>
      <div className="ict-summary-grid">
        <div className="ict-summary ict-summary-primary"><span>Setups operáveis</span><strong>{operable.length}</strong><small>A+/A sem supressão (score ≥70)</small></div>
        <div className="ict-summary"><span>Zonas vivas</span><strong>{liveZones.length}</strong><small>Ativas/mitigadas no filtro atual</small></div>
        <div className="ict-summary ict-summary-warning"><span>Desde última visita</span><strong>{newSinceVisit}</strong><small>Eventos estruturais novos</small></div>
        <div className="ict-summary ict-summary-danger"><span>Preço em zona</span><strong>{highPriority}</strong><small>IN_ZONE + NO CE (últimos 500)</small></div>
      </div>
    </section>

    <Panel title="Fila Agora — setups por tier" action={<label className="inline"><span>Score ≥</span><input type="number" min="0" max="100" value={minScore} onChange={e => setMinScore(Number(e.target.value) || 0)} /></label>}>
      <div className="inline-filters">
        <label className="inline"><input type="checkbox" checked={onlyOte} onChange={e => setOnlyOte(e.target.checked)} /> OTE</label>
        <label className="inline"><input type="checkbox" checked={onlyDisp} onChange={e => setOnlyDisp(e.target.checked)} /> Displacement+FVG</label>
        <label className="inline"><input type="checkbox" checked={onlyKz} onChange={e => setOnlyKz(e.target.checked)} /> Killzone ativa</label>
        <label className="inline"><input type="checkbox" checked={hideSuppressed} onChange={e => setHideSuppressed(e.target.checked)} /> Ocultar suprimidos</label>
        <select aria-label="Filtrar tier" value={tier} onChange={e => setTier(e.target.value)}><option value="">Todos tiers</option><option>A+</option><option>A</option><option>Watch</option><option>Filtrado</option></select>
        <select aria-label="Filtrar timeframe" value={tf} onChange={e => setTf(e.target.value)}><option value="">Todos TFs</option><option>M15</option><option>H1</option><option>H4</option><option>D1</option></select>
        <input aria-label="Filtrar símbolo" placeholder="Símbolo" value={symbol} onChange={e => setSymbol(e.target.value.toUpperCase())} />
      </div>
      <p className="helper">Índice de confluência (heurístico, não probabilidade). Tier <b>A+ ≥80</b> (todos gates + OTE) · <b>A 70–79</b> · <b>Watch 55–69</b> · Suprimidos por notícia ficam em cinza com motivo.{setupIntegrity?.excluded_invalid ? ` ${setupIntegrity.excluded_invalid} registro(s) inválido(s) foram ocultados por integridade.` : ''}</p>
      {groups.map(([t, rows]) => rows.length ? <div key={t}><h3 className="ict-group-heading">{t} <span>{rows.length}</span></h3><Table h={['Ativo', 'Direção', 'Score', 'Níveis, gates e contexto', '']}
        empty="—" r={rows.map(s => [<div className="ict-asset-cell"><b>{s.symbol}</b><small>{s.timeframe} · {s.zone_kind || 'zona'}</small></div>,
          <span><Badge tone={s.direction === 'long' ? 'ok' : 'bad'}>{s.direction === 'long' ? 'COMPRA' : 'VENDA'}</Badge><span className="ict-tier">{tierOf(s)}</span>{s.suppressed ? <Badge tone="muted">suprimido</Badge> : null}</span>,
          <div className="ict-score-cell"><b className={s.score >= 75 ? 'positive' : ''}>{s.score}</b><small>/ 100</small></div>,
          <div className="ict-levels"><span><b>Entrada</b> {num(s.entry, 5)}</span><span><b>Stop</b> {num(s.sl, 5)}</span><span><b>Alvos</b> {num(s.tp1, 5)} / {num(s.tp2, 5)}</span><GateChips setup={s} /><small>R {s.r_multiple ?? '—'} · {(s.confluences || []).slice(0, 2).join(' · ') || 'Sem confluência adicional'}</small></div>,
          <button className="ict-row-action" onClick={() => openChart(s.symbol, s.timeframe, s.zone_id)}>Abrir gráfico</button>])} /></div> : null)}
      {!queue.length && <div className="empty small">Nenhum setup nos filtros. Alivie OTE/Displacement ou baixe o score.</div>}
    </Panel>

    <div className="dashboard-grid">
      <section>
        <Panel title="Zonas vivas" action={<span className="muted">{liveZones.length} no filtro</span>}>
          <p className="helper">Uma linha por zona: estado atual + repetições de proximidade (antes eram cards repetidos no feed).</p>
          <div className="ict-feed-intro"><span>Estado · zona · repetições</span><small>clique abre o gráfico com a zona destacada</small></div>
          <div className="alert-feed ict-zones">
            {liveZones.length === 0 && <div className="empty small">Nenhuma zona no filtro atual.</div>}
            {liveZones.slice(0, 60).map(({ zone: z, price }) => {
              const state = price ? PRICE_STATE[price.latest.type] : 'monitorada';
              return <div key={z.zone_id} className="alert-item" role="button" tabIndex={0}
                onClick={() => openChart(z.symbol || z.broker_symbol, z.timeframe, z.zone_id)}
                onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openChart(z.symbol || z.broker_symbol, z.timeframe, z.zone_id); } }}>
                <div className="alert-item-top"><div className="alert-item-title"><b>{z.symbol || z.broker_symbol}</b><span className="muted">{z.timeframe} · {z.kind} {z.bias === 'bullish' ? '▲' : '▼'}</span></div>
                  <small className="muted" title={tsTitle(z.updated_at)}>{z.updated_at ? shortDate(z.updated_at) : '—'}</small></div>
                <div className="alert-item-meta"><Badge tone={state === 'DENTRO' || state === 'NO CE' ? 'bad' : state === 'aproximando' ? 'warn' : 'muted'}>{state}</Badge>
                  <span className="score">Score {z.score}</span>{price && <span className="muted">{price.count}× desde {shortDate(price.first)}</span>}{z.setup ? <Badge tone="ok">setup</Badge> : null}</div>
                <div className="alert-msg">{num(z.bottom, 5)} – {num(z.top, 5)}{z.ce != null ? ` · CE ${num(z.ce, 5)}` : ''}</div>
                {(z.confluences || []).length > 0 && <div className="alert-expl">{z.confluences.join(' · ')}</div>}
              </div>;
            })}
          </div>
        </Panel>
        <Panel title="Hit-rate de zonas × trades executados">
          {hit && <div className="facts"><span>Trades avaliados <b>{hit.trades_considered}</b></span><span>Entradas dentro de zona <b>{hit.entries_in_zone}</b></span><span>Alinhadas ao viés da zona <b>{hit.entries_aligned_with_zone_bias}</b></span><span>Win rate na zona <b>{hit.sample_warning ? '—' : (hit.win_rate_in_zone ?? '—')}{!hit.sample_warning && hit.win_rate_in_zone != null ? '%' : ''}</b> · fora <b>{hit.sample_warning ? '—' : (hit.win_rate_outside_zone ?? '—')}{!hit.sample_warning && hit.win_rate_outside_zone != null ? '%' : ''}</b></span></div>}
          {hit?.sample_warning && <div className="warning">Amostra abaixo do mínimo (n&lt;{hit.min_n ?? 20}): taxas ocultadas. A nota abaixo explica o corte.</div>}
          <p className="helper">{hit?.note}</p>
        </Panel>
      </section>
      <section>
        <Panel title="Eventos estruturais" action={<div className="inline-filters">
          <select aria-label="Filtrar tipo" value={type} onChange={e => setType(e.target.value)}><option value="">Todos os tipos</option>{Object.entries(TYPE_LABEL).filter(([k]) => showPrice || STRUCTURAL.has(k)).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <select aria-label="Filtrar severidade" value={sev} onChange={e => setSev(e.target.value)}><option value="">Todas severidades</option><option value="high">high</option><option value="warning">warning</option><option value="info">info</option></select>
        </div>}>
          <div className="inline-filters">
            <label className="inline"><input type="checkbox" checked={showPrice} onChange={e => setShowPrice(e.target.checked)} /> Incluir PRICE_* (ruído)</label>
            <label className="inline"><input type="checkbox" checked={sinceVisit} onChange={e => setSinceVisit(e.target.checked)} /> Só novos desde última visita</label>
          </div>
          <div className="ict-feed-intro"><span>Feed cronológico (só estrutura)</span><small title="Alertas em hora local">{feed.length} eventos · hora local</small></div>
          <div className="alert-feed">
            {feed.length === 0 && <div className="empty small">Nenhum evento no filtro.</div>}
            {feed.slice(0, 200).map(a => <div key={a.id} className={`alert-item sev-${a.severity}`}
              onClick={() => a.symbol !== '*' && a.zone_id && openChart(a.symbol, a.timeframe, a.zone_id)}
              onKeyDown={e => { if (a.symbol !== '*' && a.zone_id && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); openChart(a.symbol, a.timeframe, a.zone_id); } }}
              role={a.symbol !== '*' && a.zone_id ? 'button' : undefined} tabIndex={a.symbol !== '*' && a.zone_id ? 0 : undefined}>
              <div className="alert-item-top"><div className="alert-item-title"><span className={`ict-severity-dot ${a.severity}`} /><b>{a.symbol}</b><span className="muted">{a.timeframe || '—'}</span></div><small className="muted" title={tsTitle(a.created_at)}>{a.created_at ? dateTime(a.created_at) : 'Horário não informado'}</small></div>
              <div className="alert-item-meta"><Badge tone={SEV[a.severity] || 'muted'}>{TYPE_LABEL[a.type] || a.type}</Badge>
                {!ARTIFICIAL_SCORE.has(a.type) && a.score != null ? <span className="score">Score {a.score}</span> : null}
                {a.type === 'SWEEP_DETECTED' ? <span className="muted">{a.zone_kind || ''}</span> : null}</div>
              <div className="alert-msg">{a.message}</div>
              {(a.explanation || []).length > 0 && <div className="alert-expl">{a.explanation.join(' · ')}</div>}
            </div>)}
          </div>
        </Panel>
      </section>
    </div>

    <div ref={chartPanelRef}>
    <Panel title={chartSel ? `Gráfico · ${chartSel.symbol} ${chartSel.timeframe}` : 'Gráfico'} className={flash ? 'ict-flash' : ''}
      action={chartSel && <div className="inline-filters">{['M15', 'H1', 'H4', 'D1'].map(tfrm => <button key={tfrm} className={chartSel.timeframe === tfrm ? 'selected' : ''} onClick={() => setChartSel({ ...chartSel, timeframe: tfrm })}>{tfrm}</button>)}</div>}>
      {chartError && <div className="error">{chartError}. O setup pode estar antigo, sem barras persistidas, ou o símbolo pode ter mudado na corretora.</div>}
      <IctChart data={chart} focusZoneId={chartSel?.zoneId} />
      {chart && <div className="chart-legend ict-legend"><span style={{ color: '#62e2a2' }}>■ compra / suporte</span><span style={{ color: '#ff7777' }}>■ venda / resistência</span><span style={{ color: '#f2c879' }}>— OTE 62–79% · ⚡ sweep</span><span style={{ color: '#82909a' }}>┄ EQ 50%</span><span>Eixo em hora do servidor (MT5){chart.htf_bias ? ` · viés HTF ${chart.htf_bias} (${chart.htf_bias_source})` : ''}</span></div>}
      <p className="helper">Gráficos: <a href="https://www.tradingview.com/" target="_blank" rel="noreferrer">TradingView Lightweight Charts</a> · eixo em hora do servidor; alertas acima em hora local.</p>
    </Panel>
    </div>

    <Panel title="Universo monitorado (data-health por ativo)" action={<input aria-label="Buscar ativo" placeholder="Buscar" value={universeQuery} onChange={e => setUniverseQuery(e.target.value.toUpperCase())} />}>
      <Table h={['Símbolo corretora', 'Canônico', 'Status', 'Viés HTF', 'Melhor score', 'Última barra', 'Analisado em', '']} empty="Universo ainda não resolvido (o alert worker precisa do worker MT5 conectado)."
        r={symbols.filter(s => s.status !== 'unmapped').map(s => [s.symbol || '—', s.canonical_symbol, <Badge tone={s.status === 'mapped' ? 'ok' : s.status === 'error' ? 'bad' : 'warn'}>{s.status}</Badge>, s.bias || '—', s.best_score ?? '—', s.last_bar_time ? Object.entries(s.last_bar_time).map(([tfrm, t]) => `${tfrm} ${shortDate(t)}`).join(' · ') : '—', s.analyzed_at ? dateTime(s.analyzed_at) : '—', s.status === 'mapped' && s.symbol ? <button onClick={() => openChart(s.symbol, 'M15', null)}>Gráfico</button> : null])} />
      {symbols.some(s => s.status === 'unmapped') && <details className="details"><summary>{symbols.filter(s => s.status === 'unmapped').length} sem símbolo na corretora (unmapped)</summary>
        <Table h={['Símbolo corretora', 'Canônico', 'Status', '']} empty="—" r={symbols.filter(s => s.status === 'unmapped').map(s => [s.symbol || '—', s.canonical_symbol, <Badge tone="warn">unmapped · sem símbolo na corretora</Badge>, null])} /></details>}
    </Panel>
  </>;
}
