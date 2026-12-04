import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { api, Badge, Panel, Table } from '../lib.jsx';
import IctChart, { LAYERS, DEFAULT_LAYERS } from '../ict/IctChart.jsx';
import IctFeed from '../ict/IctFeed.jsx';
import ValueProfileDiagnostic from '../ict/ValueProfileDiagnostic.jsx';
import { ACTIVE, STATE, SIDE, digitsOf, killzoneName, local, pct, price, probabilityText, prosCons, r, stateLine } from '../ict/format.js';

const GROUPS = [
  ['confirmada', 'Em operação', 'Confirmadas no M5: entrada no fechamento que quebrou a estrutura.'],
  ['na_zona', 'Na zona', 'O preço chegou na zona. Falta o fechamento M5 que confirma.'],
  ['armada', 'Armadas', 'Setup válido aguardando a retração até a zona.'],
];
const TFS = ['M5', 'M15', 'H1', 'H4'];
const ALERT_LABEL = {
  IDEA_ARMED: 'Ideia armada', IDEA_IN_ZONE: 'Preço na zona', IDEA_CONFIRMED: 'Confirmada M5', IDEA_TARGET: 'Alvo', IDEA_STOP: 'Stop',
  IDEA_TIMEOUT: 'Tempo', IDEA_CANCELLED: 'Cancelada', MSS_CONFIRMED: 'MSS', SWEEP_DETECTED: 'Sweep', KILLZONE_OPEN: 'Killzone',
};

const ideaFromHash = () => {
  const m = /^#ict\/(.+)$/.exec(window.location.hash || '');
  return m ? decodeURIComponent(m[1]) : null;
};

function chips(idea) {
  const f = idea.features || {};
  const out = [];
  if (f.htf_bias_source === 'htf') out.push(['H4', 'Viés do H4 a favor']);
  if (f.pool_class === 'htf') out.push(['PD/PW', 'Sweep de liquidez diária/semanal']);
  else if (f.pool_class === 'session') out.push(['Sessão', 'Sweep de máxima/mínima de sessão']);
  if (f.disp_fvg) out.push(['Disp+FVG', 'Displacement com FVG']);
  if (f.in_ote) out.push(['OTE', 'Zona no OTE da perna']);
  if (f.killzone_at_mss) out.push([killzoneName(f.killzone_at_mss), 'MSS dentro da killzone']);
  if ((idea.confluent || []).length) out.push([`+${idea.confluent.length}`, 'Setups sobrepostos na mesma área']);
  return out;
}

function ProbabilityPill({ p }) {
  if (!p || p.p == null) return <span className="ict-prob muted">sem histórico</span>;
  const exp = p.exp_r;
  return <span className={`ict-prob ${exp != null && exp > 0 ? 'positive' : exp != null && exp < 0 ? 'negative' : ''}`}
    title={probabilityText(p).detail}>{pct(p.p)}{p.source === 'group' ? ' grupo' : ''}{exp != null ? ` · E[R] ${r(exp)}` : ''}</span>;
}

function IdeaCard({ idea, selected, onSelect, now }) {
  const d = digitsOf(idea);
  const lv = idea.levels || {};
  const zone = idea.zone || {};
  const st = STATE[idea.state] || {};
  return (
    <button type="button" className={`ict-card ict-card-${idea.direction} ${selected ? 'is-selected' : ''}`} onClick={() => onSelect(idea.idea_id)} aria-pressed={selected}>
      <div className="ict-card-top">
        <span className={`ict-side ict-side-${idea.direction}`}>{SIDE[idea.direction]}</span>
        <b>{idea.symbol}</b><span className="muted">{idea.timeframe}</span>
        <span className="ict-card-tier">{idea.tier} {idea.score}</span>
        {(idea.notified || []).length > 0 && <span className="ict-bell" title={`Notificada: ${idea.notified.join(', ')}`}>●</span>}
      </div>
      <div className="ict-card-levels">
        <span>Zona {zone.kind} {price(zone.bottom, d)}–{price(zone.top, d)}</span>
        <span>Alvo {lv.target_name} {price(lv.target, d)} <em>{idea.rr != null ? `${Number(idea.rr).toFixed(1).replace('.', ',')}R` : ''}</em></span>
      </div>
      <div className="ict-card-foot">
        {ACTIVE.includes(idea.state) ? <ProbabilityPill p={idea.probability} /> : <Badge tone={st.tone === 'info' ? 'muted' : st.tone}>{st.short}</Badge>}
        <small>{ACTIVE.includes(idea.state) ? stateLine(idea, now) : `${idea.outcome ? r(idea.result_r) : ''} ${local(idea.resolved_at_utc)}`}</small>
      </div>
      {ACTIVE.includes(idea.state) && <div className="ict-chips">{chips(idea).map(([c, t]) => <span key={c} className="ict-chip" title={t}>{c}</span>)}</div>}
    </button>
  );
}

function Levels({ idea }) {
  const d = digitsOf(idea);
  const lv = idea.levels || {};
  const conf = idea.confirmation;
  const trade = idea.trade || {};
  const limit = idea.limit_trade || {};
  const riskAtr = lv.atr ? Math.abs(lv.entry_ref - lv.stop) / lv.atr : null;
  const cells = [
    ['Entrada na borda', price(lv.entry_ref, d)],
    ['Stop', price(lv.stop, d), `${riskAtr != null ? riskAtr.toFixed(2).replace('.', ',') : '—'} ATR de risco`],
    [`Alvo ${lv.target_name || ''}`, price(lv.target, d), `${lv.target_class || ''} · ${idea.rr != null ? `${Number(idea.rr).toFixed(2).replace('.', ',')}R` : ''}`],
    ['Zona', `${price(idea.zone?.bottom, d)}–${price(idea.zone?.top, d)}`, `${idea.zone?.kind || ''} ${idea.timeframe}`],
  ];
  if (conf) cells.push(['Entrada M5', price(conf.price, d), `${Number(conf.rr || 0).toFixed(2).replace('.', ',')}R até o alvo · ${local(idea.events?.find(e => e.state === 'confirmada')?.at_utc)}`]);
  if (trade.status) cells.push(['Trade M5', trade.status === 'open' ? `aberto ${idea.live?.open_r != null ? r(idea.live.open_r) : ''}` : r(trade.r), `MFE ${r(trade.mfe_r)} · MAE ${r(-Math.abs(trade.mae_r || 0))}`]);
  if (limit.status) cells.push(['Ordem na borda (sombra)', limit.status === 'open' ? 'aberta' : `${limit.status} ${r(limit.r)}`, 'mesma zona, stop e alvo; sem M5']);
  return <div className="ict-levels-grid">{cells.map(([k, v, s]) => <div key={k}><small>{k}</small><b>{v}</b>{s && <span>{s}</span>}</div>)}</div>;
}

function IdeaDetail({ idea, chart, chartTf, setChartTf, layers, setLayers, chartError, now, resetSignal, onResetChart }) {
  // DEFAULT_LAYERS imported at module scope — NOT the parent's state constant
  // (that reference was a TDZ crash that silently killed the reset button).
  if (!idea) return <Panel title="Ideia"><div className="empty small">Selecione uma ideia na lista para ver o gráfico, os níveis e o histórico do grupo.</div></Panel>;
  const prob = probabilityText(idea.probability);
  const { pros, cons } = prosCons(idea);
  const st = STATE[idea.state] || {};
  const tf = chartTf || idea.timeframe;
  return (
    <Panel title={<span className="ict-detail-title"><span className={`ict-side ict-side-${idea.direction}`}>{SIDE[idea.direction]}</span>{idea.symbol} · {idea.timeframe} <small>{idea.tier} {idea.score}</small></span>}
      action={<Badge tone={st.tone === 'info' ? 'muted' : st.tone}>{st.label}</Badge>}>
      <p className="ict-detail-sub">
        {idea.state_reason || stateLine(idea, now, false)} · detectada {local(idea.detected_at_utc)}
        {idea.deadline ? ` · ${idea.deadline.label}${idea.deadline.remaining_label ? `: restam ${idea.deadline.remaining_label}` : ''}` : ''}
      </p>
      <div className="ict-chart-toolbar">
        <div className="ict-seg" role="group" aria-label="Timeframe do gráfico">
          {TFS.map(t => <button key={t} type="button" className={tf === t ? 'selected' : ''} onClick={() => setChartTf(t === idea.timeframe ? null : t)}>{t}</button>)}
        </div>
        <div className="ict-seg" role="group" aria-label="Camadas do gráfico">
          {Object.entries(LAYERS).map(([k, label]) => <button key={k} type="button" className={layers[k] ? 'selected' : ''} aria-pressed={!!layers[k]}
            onClick={() => setLayers(l => ({ ...l, [k]: !l[k] }))}>{label}</button>)}
        </div>
        <div className="ict-seg" role="group" aria-label="Reset gráfico">
          <button key="reset" type="button" title="Voltar ao timeframe, camadas e enquadramento originais"
            onClick={() => { setChartTf(null); setLayers({ ...DEFAULT_LAYERS }); onResetChart(); }}>↺</button>
        </div>
      </div>
      {chartError && <div className="warning">{chartError}</div>}
      {/* key remounts the whole chart on reset: a fresh chart instance ALWAYS
          draws with the default framing — structural reset, no nonce race. */}
      <IctChart key={`ict-chart-${idea.idea_id}-${resetSignal}`} data={chart} idea={idea} layers={layers} height={460} />
      <p className="ict-chart-note">Hora local. {chart?.source === 'worker' ? 'Barras ao vivo do worker MT5.' : 'Barras do cache local (MT5 fora ou ideia passada).'} Faixas: killzones Ásia, Londres e NY. Linhas tracejadas: liquidez ainda não tomada.</p>
      <Levels idea={idea} />
      <div className="ict-prob-block">
        <div><small>Chance histórica</small><b>{prob.main}</b><span>{prob.detail}</span></div>
        {prob.expR != null && <div><small>Expectativa por trade</small><b className={prob.expR > 0 ? 'positive' : 'negative'}>{r(prob.expR)}</b><span>p × RR − (1 − p), entrada na borda da zona</span></div>}
      </div>
      <div className="ict-proscons">
        <div><h3>A favor</h3><ul>{pros.map(p => <li key={p}>{p}</li>)}</ul></div>
        <div><h3>Contra</h3><ul>{cons.length ? cons.map(c => <li key={c}>{c}</li>) : <li className="muted">nada relevante</li>}</ul></div>
      </div>
      <h3 className="ict-h3">Linha do tempo</h3>
      <ol className="ict-timeline">
        {(idea.events || []).map((e, i) => <li key={`${e.state}-${i}`} className={`ict-tl-${STATE[e.state]?.tone || 'muted'}`}><time>{local(e.at_utc)}</time><span>{e.text}</span></li>)}
      </ol>
      {(idea.confluent || []).length > 0 && <>
        <h3 className="ict-h3">Setups sobrepostos</h3>
        <Table h={['Timeframe', 'Zona', 'Score', 'Detectado']} r={idea.confluent.map(c => [c.timeframe, c.zone_kind, `${c.tier || ''} ${c.score ?? ''}`, c.detected_at ? String(c.detected_at).replace('T', ' ').slice(0, 16) : '—'])} />
      </>}
      {(idea.symbol_history || []).length > 0 && <>
        <h3 className="ict-h3">Ideias anteriores em {idea.symbol}</h3>
        <Table h={['Detectada', 'TF', 'Lado', 'Resultado', 'Borda']} r={idea.symbol_history.map(h => [local(h.detected_at_utc), h.timeframe, SIDE[h.direction],
          h.outcome ? `${STATE[h.outcome]?.short} ${r(h.result_r)}` : STATE[h.state]?.short, h.limit_outcome ? `${STATE[h.limit_outcome]?.short} ${r(h.limit_r)}` : '—'])} />
      </>}
    </Panel>
  );
}

function StatRow({ label, s }) {
  if (!s || !s.n) return [label, '—', '—', '—', '—', '—'];
  const ci = s.ci95 ? `${pct(s.ci95[0])}–${pct(s.ci95[1])}` : '—';
  return [label, s.n, `${pct(s.win_rate)} (${ci})`, <span className={s.n < 20 ? 'muted' : s.exp_r > 0 ? 'positive' : 'negative'}>{r(s.exp_r)}{s.n < 20 && ' · amostra insuficiente'}</span>,
    s.avg_rr != null ? `${String(s.avg_rr).replace('.', ',')}R` : '—', r(s.total_r)];
}

// DST-parity row for the per-asset tables: how many trades happened (n + W/L)
// and what they returned, instead of a bare win-rate.
function SymbolStatRow({ label, s }) {
  if (!s || !s.n) return [label, '—', '—', '—', '—', '—'];
  const ci = s.ci95 ? `${pct(s.ci95[0])}–${pct(s.ci95[1])}` : '—';
  const wl = `${s.wins}W / ${s.losses}L${s.timeouts ? ` / ${s.timeouts}T` : ''}`;
  return [label, s.n, wl, `${pct(s.win_rate)} (${ci})`,
    <span className={s.n < 20 ? 'muted' : s.exp_r > 0 ? 'positive' : 'negative'}>{r(s.exp_r)}{s.n < 20 && ' · amostra insuficiente'}</span>,
    <b className={s.total_r > 0 ? 'positive' : s.total_r < 0 ? 'negative' : ''}>{r(s.total_r)}</b>];
}

function TrackRecord({ record }) {
  if (!record) return null;
  const live = record.live || {}, replay = record.replay || {};
  const models = record.calibration || {};
  const model = models.m5?.ship ? models.m5 : models.limit;
  const head = ['', 'n', 'Acerto (IC 95%)', 'E[R] por trade', 'RR médio', 'R total'];
  const symbolHead = ['Ativo · TF', 'Trades', 'W / L', 'Acerto (IC 95%)', 'E[R] por trade', 'R total'];
  const assetHead = ['Ativo', 'Trades', 'W / L', 'Acerto (IC 95%)', 'E[R] por trade', 'R total'];
  return (
    <Panel title="Resultado medido" action={<span className="muted">sucesso = alvo de liquidez antes do stop</span>}>
      <div className="ict-record-grid">
        <div>
          <h3 className="ict-h3">Ao vivo (últimos {record.days} dias)</h3>
          <Table h={head} r={[StatRow({ label: 'Entrada M5', s: live.m5?.all }), StatRow({ label: 'Ordem na borda', s: live.limit?.all })]} />
        </div>
        <div>
          <h3 className="ict-h3">Histórico reconstruído (replay causal)</h3>
          <Table h={head} r={[StatRow({ label: 'Ordem na borda', s: replay.limit?.all }), StatRow({ label: 'Entrada M5', s: replay.m5?.all })]} />
        </div>
      </div>
      {record.comparison && <>
        <h3 className="ict-h3">Comparação pareada M5 × borda · {record.comparison.paired.n} mesmas ideias</h3>
        <Table h={['Entrada', 'n', 'E[R]', 'IC 95% de E[R]', 'Mediana', 'Média podada']} r={[
          ['M5', record.comparison.paired.m5], ['Borda', record.comparison.paired.limit],
          ['Diferença M5 − borda', record.comparison.paired.delta_m5_minus_limit],
        ].map(([label, s]) => [label, s.n, r(s.exp_r), s.exp_r_ci95 ? s.exp_r_ci95.map(r).join(' a ') : '—', r(s.median_r), r(s.trimmed_exp_r)])} />
        <p className="helper">IC por bootstrap de trades (95%, 1.000 reamostragens); pressupõe independência. Média podada remove 10% de cada cauda. Vantagem exige n ≥ 30, limite inferior do IC acima de zero e PF &gt; 1,2.</p>
        <p>Funil: {record.comparison.funnel.detected} detectadas → {record.comparison.funnel.zone} na zona → {record.comparison.funnel.confirmed} confirmadas → {record.comparison.funnel.resolved} resolvidas.</p>
        <Table h={['População', 'Em aberto', 'Maior idade (h)', 'Resultados', 'E[R]', 'Mediana']} r={Object.entries(record.comparison.strategies).map(([name, s]) => [
          name, s.open_count, s.oldest_open_hours?.toFixed(1) ?? '—', s.summary.n, r(s.summary.exp_r), r(s.summary.median_r),
        ])} />
      </>}
      {record.performance && <details className="details">
        <summary>Desempenho M5 por ativo e sequência recente</summary>
        <Table h={['Ativo', 'n', 'E[R]', 'Último resultado', 'Alvos consecutivos']} r={(record.performance.by_symbol || []).map(s => [s.label, s.n, r(s.exp_r), s.last_outcome || '—', s.win_streak])} />
      </details>}
      <h3 className="ict-h3">Por ativo × timeframe (ao vivo, {record.days} dias)</h3>
      <div className="ict-record-grid">
        <div>
          <h3 className="ict-h3">Entrada M5</h3>
          <Table h={symbolHead} empty="Nenhuma ideia M5 resolvida no período." r={(live.m5?.by_symbol_timeframe || []).map(g => SymbolStatRow({ label: g.group, s: g }))} />
        </div>
        <div>
          <h3 className="ict-h3">Ordem na borda</h3>
          <Table h={symbolHead} empty="Nenhuma ideia na borda resolvida no período." r={(live.limit?.by_symbol_timeframe || []).map(g => SymbolStatRow({ label: g.group, s: g }))} />
        </div>
      </div>
      <details className="details">
        <summary>Por ativo — totais (ao vivo, {record.days} dias)</summary>
        <div className="ict-record-grid">
          <Table h={assetHead} empty="Sem ideia M5 resolvida." r={(live.m5?.by_symbol || []).map(g => SymbolStatRow({ label: g.group, s: g }))} />
          <Table h={assetHead} empty="Sem ideia na borda resolvida." r={(live.limit?.by_symbol || []).map(g => SymbolStatRow({ label: g.group, s: g }))} />
        </div>
      </details>
      <details className="details">
        <summary>Por timeframe e tier (replay, ordem na borda)</summary>
        <div className="ict-record-grid">
          <Table h={head} r={(replay.limit?.by_timeframe || []).map(g => StatRow({ label: g.group, s: g }))} />
          <Table h={head} r={(replay.limit?.by_tier || []).map(g => StatRow({ label: g.group, s: g }))} />
        </div>
        <div className="ict-record-grid">
          <Table h={head} r={(replay.limit?.by_pool || []).map(g => StatRow({ label: `sweep ${g.group}`, s: g }))} />
          <Table h={head} r={(replay.limit?.by_zone || []).map(g => StatRow({ label: g.group, s: g }))} />
        </div>
      </details>
      <div className="ict-model">
        <b>Calibração</b>{' '}
        {model ? (model.ship
          ? <span>probabilidade validada fora da amostra ({model.kind === 'm5' ? 'entrada M5' : 'entrada na borda'}, n={model.n}): Brier {pct(model.validation?.skill, 1)} melhor que a taxa única
            {model.validation?.skill_prior_only != null ? ` (só a distância até o alvo já explica ${pct(model.validation.skill_prior_only, 1)})` : ''}.
            {' '}{model.gate_ready ? <span className="positive">Também separa ganhadores: decide as notificações.</span>
              : <span className="muted">O melhor quinto por E[R] ainda perde {r(model.validation?.top_fifth_r)} fora da amostra; o tier permanece descritivo, sem bloquear notificações.</span>}</span>
          : <span className="muted">usando taxas por grupo. {model.reason}</span>) : <span className="muted">ainda não treinada.</span>}
        {model?.validation?.reliability?.length > 0 && <div className="ict-reliability" aria-label="Previsto versus observado">
          {model.validation.reliability.map(b => <div key={b.lo} title={`previsto ${pct(b.predicted)} · observado ${pct(b.observed)} · n=${b.n}`}>
            <i style={{ height: `${Math.round(b.observed * 100)}%` }} /><span>{Math.round(b.lo * 100)}</span></div>)}
        </div>}
      </div>
      <p className="helper">Os níveis e o score ficam congelados na detecção. E[R] inclui alvo, stop e tempo esgotado quando há resultado registrado; o acerto usa apenas alvo e stop. Trades abertos e ideias sem entrada ficam fora do E[R]. A ordem na borda usa todas as ideias que chegaram à zona; a entrada M5 exige confirmação, por isso os totais têm populações diferentes. Uma ideia encerrada pode continuar em acompanhamento enquanto seu trade na borda estiver aberto. As janelas contam minutos cobertos por barras; pausas de mercado não consomem esse tempo. Células com menos de 20 resultados têm amostra insuficiente para comparação.</p>
    </Panel>
  );
}

function StatusBar({ health, board, record }) {
  const w = health?.worker || {};
  const n = w.notifications || {};
  const heartbeat = health?.worker_heartbeat?.status || 'unknown';
  const tone = heartbeat !== 'fresh' ? 'warn' : w.state === 'RUNNING' ? 'ok' : w.state === 'DEGRADED' || w.state === 'WAITING_WORKER' || w.state === 'STARTING' ? 'warn' : 'bad';
  const model = record?.calibration?.m5?.ship ? record.calibration.m5 : record?.calibration?.limit;
  const inProgress = (board?.items || []).filter(i => ACTIVE.includes(i.state)).length;
  return (
    <div className="ict-status">
      <Badge tone={tone}>{w.state || 'NUNCA INICIADO'}</Badge>
      <span title="Heartbeat mede a idade da publicação; o estado ao lado é o último registrado, não uma prova de processo vivo.">
        <Badge tone={heartbeat === 'fresh' ? 'ok' : heartbeat === 'stale' ? 'bad' : 'warn'}>
          {heartbeat === 'fresh' ? 'heartbeat recente' : heartbeat === 'stale' ? 'heartbeat expirado' : 'heartbeat desconhecido'}
        </Badge>
      </span>
      <span>{health?.mt5_ticks_fresh ? 'MT5 ao vivo' : health?.mt5_worker_ready ? 'MT5 degradado: só estrutura' : 'MT5 indisponível'}</span>
      <span>atualizado <b>{w.updated_at ? new Date(w.updated_at).toLocaleTimeString('pt-BR') : '—'}</b></span>
      {health?.watermarks && <span title="Watermark por símbolo/TF (progresso real de mercado, separado do estado do processo)">mercado: <b>{health.watermarks.fresh ?? 0}</b> frescos{health.watermarks.stale ? ` · **${health.watermarks.stale} parados**` : ''}{health.watermarks.waiting ? ` · ${health.watermarks.waiting} aguardando` : ''}</span>}
      {health?.drift && <span title="Drift live vs baseline por (símbolo, TF); a regra só muta com ICT_PROT_DRIFT_ENABLED=true">drift: {health.drift.groups ?? 0} grupos{health.drift.kill_candidates?.length ? ` · **${health.drift.kill_candidates.join(', ')}**` : ''}{health.drift.rule_enabled ? ' · regra ativa' : ' · só diagnóstico'}</span>}
      <span><b>{inProgress}</b> ideias em andamento</span>
      <span>notificações hoje <b>{n.sent ?? 0}/{n.budget ?? '—'}</b>{n.dropped ? ` (${n.dropped} seguradas pelo limite)` : ''}</span>
      <span>{model?.ship ? 'probabilidade calibrada' : 'probabilidade: taxa do grupo'} · {model?.gate_ready ? 'notifica por E[R]' : 'tier sem gate até validar calibração'}</span>
      <span className="muted">{w.engine_version ? `motor ${w.engine_version}` : ''}</span>
      {(w.recent_errors || []).length > 0 && <details className="details"><summary>{w.recent_errors.length} erro(s) recente(s)</summary><ul>{w.recent_errors.map((e, i) => <li key={i}>{e}</li>)}</ul></details>}
    </div>
  );
}

function Feed() {
  return <IctFeed labels={ALERT_LABEL} />;
}

function Universe({ health }) {
  const [q, setQ] = useState('');
  const rows = (health?.symbols || []).filter(s => s.status !== 'unmapped' && (!q || `${s.symbol} ${s.canonical_symbol}`.toUpperCase().includes(q)));
  return (
    <details className="ict-section">
      <summary>Universo monitorado <span className="muted">{health?.mapped ?? 0} ativos · {health?.unmapped ?? 0} sem símbolo na corretora</span></summary>
      <input className="ict-search" aria-label="Buscar ativo" placeholder="Buscar ativo" value={q} onChange={e => setQ(e.target.value.toUpperCase())} />
      <Table h={['Corretora', 'Canônico', 'Status', 'Viés H4', 'Melhor score', 'Analisado']} empty="Universo ainda não resolvido."
        r={rows.map(s => [s.symbol || '—', s.canonical_symbol, <Badge tone={s.status === 'mapped' ? 'ok' : 'bad'}>{s.status}</Badge>, s.bias || '—', s.best_score ?? '—',
          s.analyzed_at ? new Date(s.analyzed_at).toLocaleTimeString('pt-BR') : '—'])} />
    </details>
  );
}

function DrexQuery({ symbols = [] }) {
  const [symbol, setSymbol] = useState(symbols[0] || '');
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');

  const analyze = async () => {
    if (!symbol) return;
    setLoading(true); setError(''); setResult(null);
    try {
      const r = await api('/api/ict/ai/drex-query', {
        method: 'POST', body: JSON.stringify({ symbol }),
      });
      setResult(r);
    } catch (e) { setError(e.message || 'Falha ao consultar Drex'); }
    finally { setLoading(false); }
  };

  const tone = (result?.verdict || '') === 'comprar' ? 'ok'
    : (result?.verdict || '') === 'vender' ? 'bad' : 'muted';

  return (
    <Panel title="Drex — decisão por ativo (Nace AI)" action={<Badge tone={tone}>{result?.verdict || '—'}</Badge>}>
      <div className="facts" style={{ marginBottom: 8 }}>
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
          Ativo
          <select value={symbol} onChange={e => setSymbol(e.target.value)}>
            {symbols.map(s => <option key={s} value={s}>{s}</option>)}
          </select>
          <button type="button" className="reset-btn" onClick={analyze} disabled={loading}>Analisar com Drex</button>
        </label>
        {loading && <span className="muted"> consultando…</span>}
        {error && <span className="negative">{error}</span>}
      </div>
      {result ? (
        <div className="ict-board-note">
          <span><b>{result.symbol}</b> → {result.verdict}</span>
          <span>confiança <Badge tone={tone}>{result.conviction}</Badge></span>
          <span>prob: {result.probabilities ? Object.entries(result.probabilities).map(([k, v]) => `${k}: ${(Number(v) * 100).toFixed(0)}%`).join(' · ') : '—'}</span>
          <span>latência {result.latency_ms} ms</span>
          {result.state?.h3_bias && <span>bias H4 {result.state.h3_bias}</span>}
        </div>
      ) : (
        <div className="empty small">Selecione um ativo e clique em "Analisar com Drex". O Drex Max Finance devolve comprar / vender / aguardar com probabilidades calibradas.</div>
      )}
    </Panel>
  );
}

function DrexScan({ symbols = [], onPick }) {
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [elapsed, setElapsed] = useState(0);

  useEffect(() => {
    if (!running) return undefined;
    const started = Date.now();
    const t = setInterval(() => setElapsed(Math.round((Date.now() - started) / 1000)), 500);
    return () => clearInterval(t);
  }, [running]);

  const run = async () => {
    setRunning(true); setError(''); setResult(null); setElapsed(0);
    try {
      const r = await api('/api/ict/ai/drex-scan', { method: 'POST', body: JSON.stringify({ symbols }) });
      setResult(r);
    } catch (e) { setError(e.message || 'Falha na varredura Drex'); }
    finally { setRunning(false); }
  };

  const groups = result?.groups || {};
  const GROUP_META = [
    ['comprar', 'COMPRAR', 'ok'],
    ['vender', 'VENDER', 'bad'],
    ['aguardar', 'AGUARDAR', 'muted'],
  ];
  const tfPill = (tf) => {
    const d = (result && tf) || null;
    return d;
  };

  return (
    <Panel title="Drex — varredura do universo (Nace AI · M15 · H1 · H4)"
      action={<button type="button" className="reset-btn" onClick={run} disabled={running || !symbols.length}>
        {running ? `Analisando… ${elapsed}s` : `Analisar ${symbols.length} ativos`}
      </button>}>
      <div className="facts" style={{ marginBottom: 10 }}>
        <span>Uma chamada Drex por ativo · 3 timeframes por ativo · agrupado pelo viés H4 (estrutura principal)</span>
        {result && <span>Concluído em <b>{result.took_s}s</b> · {result.ok}/{result.scanned} ok · {new Date(result.generated_at).toLocaleTimeString('pt-BR')}</span>}
        {(result?.errors || []).length > 0 && <span className="negative">{result.errors.length} falha(s): {result.errors.map(e => e.symbol).join(', ')}</span>}
        {error && <span className="negative">{error}</span>}
        {running && <span className="muted">Varredura em andamento — uma chamada por ativo, ~20–60s no total. A página segue utilizável.</span>}
      </div>

      {!result && !running && <div className="empty small">Clique em "Analisar" para o Drex Max Finance avaliar os 3 timeframes de cada ativo e separar o universo entre comprar, vender e aguardar — em ordem de confiança.</div>}

      {result && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: 12 }}>
          {GROUP_META.map(([key, label, tone]) => {
            const rows = groups[key] || [];
            return (
              <section key={key} style={{ border: '1px solid var(--border, #22303c)', borderRadius: 10, padding: '10px 12px', background: 'rgba(255,255,255,0.02)' }}>
                <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
                  <Badge tone={tone}>{label}</Badge>
                  <b>{rows.length}</b>
                </div>
                {rows.length === 0 && <div className="empty small">nenhum ativo</div>}
                <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                  {rows.map(it => {
                    const tfs = it.timeframes || {};
                    const pctOf = (tf) => {
                      const p = (tfs[tf] || {}).probabilities || {};
                      const v = (tfs[tf] || {}).verdict || 'aguardar';
                      return `${Math.round(Number(p[v] || 0) * 100)}%`;
                    };
                    const st = it.state || {};
                    const tfsData = st.timeframes || {};
                    const chg = (tfsData.m15 || {}).change_pct_window;
                    const rng = (tfsData.m15 || {}).range_position_pct;
                    return (
                      <button key={it.symbol} type="button" onClick={() => onPick && onPick(it.symbol)}
                        title="Filtrar o quadro de ideias por este ativo"
                        style={{ textAlign: 'left', border: '1px solid var(--border, #22303c)', borderRadius: 8, padding: '8px 10px', background: 'transparent', cursor: 'pointer', color: 'inherit' }}>
                        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 8 }}>
                          <b>{it.symbol}</b>
                          <span className="muted" style={{ fontSize: 11 }}>conf {(Number(it.confidence || 0) * 100).toFixed(0)}%</span>
                        </div>
                        <div style={{ display: 'flex', gap: 6, margin: '6px 0', flexWrap: 'wrap' }}>
                          {['m15', 'h1', 'h4'].map(tf => {
                            const v = (tfs[tf] || {}).verdict || 'aguardar';
                            const t = v === 'comprar' ? 'ok' : v === 'vender' ? 'bad' : 'muted';
                            return <Badge key={tf} tone={t}>{tf.toUpperCase()} {v} {pctOf(tf)}</Badge>;
                          })}
                        </div>
                        {it.factors && (
                          <div style={{ display: 'flex', gap: 6, margin: '0 0 6px', flexWrap: 'wrap' }}>
                            {it.factors.regime && <Badge tone={it.factors.regime === 'caotico' ? 'warn' : 'muted'}>regime {it.factors.regime}</Badge>}
                            {it.factors.sweep_quality != null && <Badge tone={it.factors.sweep_quality >= 2 ? 'ok' : 'muted'}>sweep {Math.round(it.factors.sweep_quality)}/3</Badge>}
                            {it.factors.displacement_strength != null && <Badge tone={it.factors.displacement_strength >= 0.4 ? 'ok' : 'muted'}>disp {Number(it.factors.displacement_strength).toFixed(2)}</Badge>}
                            {it.factors.news_risk != null && <Badge tone={it.factors.news_risk >= 0.7 ? 'bad' : 'muted'}>notícia {Number(it.factors.news_risk).toFixed(2)}</Badge>}
                          </div>
                        )}
                        {it.policy && (
                          <div style={{ display: 'flex', gap: 6, margin: '0 0 6px', flexWrap: 'wrap' }}>
                            <Badge tone={it.policy.action === 'SETUP_A' ? 'ok' : it.policy.action === 'SETUP_B' ? 'warn' : 'bad'}>{it.policy.action}</Badge>
                            {(it.policy.reasons || []).slice(0, 2).map((r, i) => <span key={i} className="muted" style={{ fontSize: 11 }}>{r}</span>)}
                          </div>
                        )}
                        <div style={{ display: 'flex', gap: 10, fontSize: 11 }} className="muted">
                          <span>conv. <b>{it.conviction}</b></span>
                          {chg != null && <span>24h {Number(chg) > 0 ? '+' : ''}{Number(chg).toFixed(2)}%</span>}
                          {rng != null && <span>range {Number(rng).toFixed(0)}%</span>}
                          <span>zonas {st.active_zones ?? 0}</span>
                          <span>sweeps 12h {st.sweeps_last_12h ?? 0}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}
    </Panel>
  );
}

export default function IctAlerts() {
  const [board, setBoard] = useState(null);
  const [health, setHealth] = useState(null);
  const [record, setRecord] = useState(null);
  const [vpRunId, setVpRunId] = useState(null);
  const [error, setError] = useState('');
  const [selectedId, setSelectedId] = useState(ideaFromHash);
  const [detail, setDetail] = useState(null);
  const [chart, setChart] = useState(null);
  const [chartError, setChartError] = useState('');
const [chartTfs, setChartTfs] = useState({});
const [layersMaps, setLayersMaps] = useState({});
const defaultLayers = DEFAULT_LAYERS;   // module scope (layers.js) — the TDZ fix for the reset button
  const [filters, setFilters] = useState({ tf: '', side: '', tier: '', q: '', eligible: false });
  const [showClosed, setShowClosed] = useState(false);
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    let alive = true;
    let seq = 0, ctrl;
    const load = async () => {
      const request = ++seq;
      ctrl?.abort();
      ctrl = new AbortController();
      try {
        const [b, h] = await Promise.allSettled([
          api('/api/ict/ideas?scope=board&days=3', { signal: ctrl.signal }),
          api('/api/ict/health', { signal: ctrl.signal }),
        ]);
        if (!alive || request !== seq) return;
        if (b.status === 'fulfilled') { setBoard(b.value); setNow(Date.now()); }
        if (h.status === 'fulfilled') setHealth(h.value);
        setError([b, h].filter(result => result.status === 'rejected' && result.reason.name !== 'AbortError')
          .map(result => result.reason.message).join(' · '));
      } catch (e) { if (alive && request === seq && e.name !== 'AbortError') setError(e.message); }
    };
    load();
    const t = setInterval(load, 15000);
    return () => { alive = false; ctrl?.abort(); clearInterval(t); };
  }, []);
  useEffect(() => {
    let alive = true;
    let seq = 0, ctrl;
    const load = async () => {
      const request = ++seq;
      ctrl?.abort();
      ctrl = new AbortController();
      try {
        const [record, comparison, performance] = await Promise.allSettled([
          api('/api/ict/track-record?days=90', { signal: ctrl.signal }),
          api('/api/strategy-performance?days=90', { signal: ctrl.signal }),
          api('/api/ict/performance?days=90&kind=m5', { signal: ctrl.signal }),
        ]);
        if (alive && request === seq) setRecord(previous => {
          const base = record.status === 'fulfilled' ? record.value : previous;
          if (!base) return previous;
          return { ...base,
            comparison: comparison.status === 'fulfilled' ? comparison.value : previous?.comparison,
            performance: performance.status === 'fulfilled' ? performance.value : previous?.performance };
        });
      } catch { /* keep the last complete report */ }
    };
    load();
    const t = setInterval(load, 120000);
    return () => { alive = false; ctrl?.abort(); clearInterval(t); };
  }, []);
  useEffect(() => {
    const onHash = () => { const id = ideaFromHash(); if (id) setSelectedId(id); };
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);

  const items = board?.items || [];
  useEffect(() => {
    if (!selectedId && items.length) setSelectedId(items[0].idea_id);
  }, [items, selectedId]);

  const select = id => {
    setSelectedId(id);
    try { window.history.replaceState(null, '', `#ict/${encodeURIComponent(id)}`); } catch { /* sandboxed */ }
  };

  const listed = items.find(i => i.idea_id === selectedId);
  const stamp = listed ? `${listed.state}|${listed.updated_at}|${listed.live?.price ?? ''}` : '';
  useEffect(() => {
    if (!selectedId) return undefined;
    const ctrl = new AbortController();
    setDetail(null);
    api(`/api/ict/ideas/${encodeURIComponent(selectedId)}`, { signal: ctrl.signal })
      .then(data => { if (!ctrl.signal.aborted) setDetail(data); })
      .catch(e => { if (!ctrl.signal.aborted && e.name !== 'AbortError') setDetail(null); });
    return () => ctrl.abort();
  }, [selectedId, stamp]);
  // P1-13: detail is rendered only for the selected idea; on switch clear stale.
  const detailForDisplay = detail && detail.idea_id === selectedId ? detail : null;

  const currentTf = detailForDisplay ? chartTfs[detailForDisplay.idea_id] ?? null : null;
  const tfForDetail = currentTf || detailForDisplay?.timeframe;
  const chartKey = detailForDisplay ? `${detailForDisplay.idea_id}|${tfForDetail}|${detailForDisplay.state}|${stamp}|${ACTIVE.includes(detailForDisplay.state) ? Math.floor(now / 60000) : ''}|${vpRunId || ''}` : '';
  useEffect(() => {
    setChart(null);
    setChartError('');
    if (!detailForDisplay) return undefined;
    const ctrl = new AbortController();
    const tf = tfForDetail;
    const reqKey = chartKey;
    const vpQuery = vpRunId ? `&vp_run_id=${encodeURIComponent(vpRunId)}` : '';
    api(`/api/ict/chart?symbol=${encodeURIComponent(detailForDisplay.symbol)}&timeframe=${tf}&count=300&idea_id=${encodeURIComponent(detailForDisplay.idea_id)}${vpQuery}`, { signal: ctrl.signal })
      .then(data => { if (!ctrl.signal.aborted) setChart({ ...data, _reqKey: reqKey }); })
      .catch(e => { if (!ctrl.signal.aborted && e.name !== 'AbortError') { setChart(null); setChartError(e.status === 404 ? `Sem barras ${tf} em cache para ${detailForDisplay.symbol}.` : e.message); } });
    return () => ctrl.abort();
  }, [chartKey]); // eslint-disable-line react-hooks/exhaustive-deps
  // Only render the chart whose request key matches the current selection.
  const chartForDisplay = chart && chart._reqKey === chartKey ? chart : null;

  const visible = useMemo(() => items.filter(i => (!filters.tf || i.timeframe === filters.tf) && (!filters.side || i.direction === filters.side)
    && (!filters.tier || i.tier === filters.tier) && (!filters.q || `${i.symbol} ${i.canonical_symbol}`.toUpperCase().includes(filters.q))
    && (!filters.eligible || i.eligible)), [items, filters]);
  const closed = visible.filter(i => !ACTIVE.includes(i.state));
  const counts = board?.counts || {};
  const set = (k, v) => setFilters(f => ({ ...f, [k]: v }));

  const setChartTfForDetail = useCallback((v) => setChartTfs(m => ({ ...m, [detail?.idea_id ?? selectedId]: v })), [detail, selectedId]);
  const setLayersForDetail = useCallback((v) => setLayersMaps(m => {
    const id = detail?.idea_id ?? selectedId;
    const previous = m[id] ?? defaultLayers;
    return { ...m, [id]: typeof v === 'function' ? v(previous) : v };
  }), [detail, selectedId]);
  // Reset nonce per idea: bumping it forces IctChart to re-frame the default
  // view even when timeframe/layers were already at their defaults (the
  // operator's pan/zoom is otherwise sticky and nothing visibly changes).
  const [chartResets, setChartResets] = useState({});
  const onResetChart = useCallback(() => {
    const id = detail?.idea_id ?? selectedId;
    if (!id) return;
    setChartResets(m => ({ ...m, [id]: (m[id] || 0) + 1 }));
  }, [detail, selectedId]);

  return <>
    {error && <div className="error" role="alert">{error}</div>}
    <StatusBar health={health} board={board} record={record} />
    <ValueProfileDiagnostic health={health} onOpenIdea={select} onRunChange={setVpRunId} />
    <DrexQuery symbols={(health?.symbols || []).filter(s => s.status === 'mapped').map(s => s.symbol)} />
    <DrexScan symbols={(health?.symbols || []).filter(s => s.status === 'mapped').map(s => s.symbol)}
      onPick={sym => set('q', String(sym || '').toUpperCase())} />
    <div className="ict-layout">
      <section className="ict-board" aria-label="Ideias">
        <div className="ict-filters">
          <input aria-label="Filtrar ativo" placeholder="Ativo" value={filters.q} onChange={e => set('q', e.target.value.toUpperCase())} />
          <select aria-label="Timeframe" value={filters.tf} onChange={e => set('tf', e.target.value)}><option value="">TF</option><option>M15</option><option>H1</option><option>H4</option></select>
          <select aria-label="Direção" value={filters.side} onChange={e => set('side', e.target.value)}><option value="">Lado</option><option value="long">Compra</option><option value="short">Venda</option></select>
          <select aria-label="Tier" value={filters.tier} onChange={e => set('tier', e.target.value)}><option value="">Tier</option><option>A+</option><option>A</option><option value="watch">watch</option></select>
          <label className="ict-check"><input type="checkbox" checked={filters.eligible} onChange={e => set('eligible', e.target.checked)} /> só notificáveis</label>
        </div>
        {GROUPS.map(([state, title, hint]) => {
          const rows = visible.filter(i => i.state === state);
          return <div key={state} className="ict-group">
            <h3 className="ict-group-title">{title} <span>{rows.length}</span></h3>
            {rows.length ? rows.map(i => <IdeaCard key={i.idea_id} idea={i} selected={i.idea_id === selectedId} onSelect={select} now={now} />)
              : <p className="ict-group-empty">{hint}</p>}
          </div>;
        })}
        <div className="ict-group">
          <button type="button" className="ict-group-toggle" onClick={() => setShowClosed(s => !s)} aria-expanded={showClosed}>
            Encerradas nos últimos 3 dias <span>{closed.length}</span>
          </button>
          {showClosed && closed.map(i => <IdeaCard key={i.idea_id} idea={i} selected={i.idea_id === selectedId} onSelect={select} now={now} />)}
        </div>
        <p className="ict-board-note">
          Total registrado: {Object.entries(counts).map(([k, v]) => `${STATE[k]?.short || k} ${v}`).join(' · ') || 'nenhuma ideia ainda'}.
          Uma ideia nasce de um setup com score ≥55 e é seguida até alvo, stop ou prazo. Só A/A+ (ou E[R] positivo, com modelo validado) notificam.
        </p>
      </section>
      <section className="ict-detail">
        {detailForDisplay && <IdeaDetail idea={detailForDisplay} chart={chartForDisplay} chartTf={currentTf} setChartTf={setChartTfForDetail} layers={detail ? layersMaps[detail.idea_id] ?? defaultLayers : defaultLayers} setLayers={setLayersForDetail} chartError={chartError} now={now} resetSignal={detail ? chartResets[detail.idea_id] || 0 : 0} onResetChart={onResetChart} />}
      </section>
    </div>
    <TrackRecord record={record} />
    <Feed />
    <Universe health={health} />
  </>;
}
