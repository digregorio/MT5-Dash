import React, { useEffect, useState } from 'react';
import { api, Badge, Panel, Table, num, pct, dateTime } from '../lib.jsx';

const HEALTH = {
  ok: { tone: 'ok', label: 'Operando' },
  degradado: { tone: 'warn', label: 'Degradado' },
  falhando: { tone: 'bad', label: 'Falhando' },
  pausado: { tone: 'muted', label: 'Pausado (breaker)' },
  'sem amostra': { tone: 'muted', label: 'Sem amostra' },
};

const VERDICT = { operar: 'ok', aguardar: 'warn', descartar: 'bad' };

const MODEL_SHORT = name => {
  try {
    const n = String(name || '?');
    if (n.includes('minimax')) return 'MiniMax';
    if (n.includes('kimi') || n.includes('moonshot')) return 'Kimi';
    if (n.includes('stepfun') || n.includes('step-')) return 'StepFun';
    if (n.includes('hy4')) return 'HY4';
    // GPT arms share the family name — keep the variant (terra/sol/luna) so
    // they are distinguishable in the technical-health ranking.
    if (n.includes('gpt')) {
      const variant = n.split(/[-_.]/).filter(p => !/^(gpt|v\d+|preview)$/i.test(p) && p.length > 1).pop();
      return variant ? `GPT ${variant[0].toUpperCase()}${variant.slice(1)}` : 'GPT';
    }
    return n.slice(0, 18);
  } catch { return String(name || '?'); }
};

function BudgetGauge({ budget }) {
  const used = Number(budget?.client_calls_today || 0);
  const limit = Number(budget?.daily_limit || 1);
  const ratio = Math.min(1, used / limit);
  const tone = ratio > 0.9 ? 'var(--red, #ff7777)' : ratio > 0.7 ? 'var(--yellow, #ffcc66)' : 'var(--green, #62e2a2)';
  return (
    <div className="aic-gauge">
      <div className="aic-gauge-head"><span>Budget do dia</span><b>{num(used, 0)} / {num(limit, 0)} chamadas</b></div>
      <div className="aic-gauge-track"><div className="aic-gauge-fill" style={{ width: `${ratio * 100}%`, background: tone }} /></div>
      <small>{num(budget?.reviews_today || 0, 0)} revisões gravadas · cap de {num(budget?.max_per_hour || 0, 0)}/h</small>
    </div>
  );
}

function ModelCard({ arm, leader }) {
  const h = HEALTH[arm.health] || HEALTH['sem amostra'];
  const op = arm.operate || {};
  const exp = op.exp_r;
  const isLeader = leader === arm.model;
  return (
    <div className={`aic-model aic-${arm.health}`}>
      <div className="aic-model-head">
        <b>{MODEL_SHORT(arm.model)}</b>
        <span className="aic-model-sub">{arm.model}</span>
        <Badge tone={h.tone}>{h.label}</Badge>
        {isLeader && <span className="aic-leader" title="Melhor E[R] dos 'operar' com n ≥ 10">★ líder</span>}
      </div>
      <div className="aic-model-metric">
        <small>E[R] dos “operar” {op.score != null && <span className="muted">(score {op.score > 0 ? '+' : ''}{op.score.toFixed(2).replace('.', ',')})</span>}</small>
        <strong className={exp == null ? '' : exp > 0 ? 'positive' : 'negative'}>
          {exp == null ? '—' : `${exp > 0 ? '+' : ''}${exp.toFixed(2).replace('.', ',')}R`}
        </strong>
        {op.ci95 && <small className="muted">IC95 [{op.ci95[0].toFixed(2).replace('.', ',')}, {op.ci95[1].toFixed(2).replace('.', ',')}] · n {op.n} · acerto {op.hit_rate != null ? `${(op.hit_rate * 100).toFixed(0)}%` : '—'}</small>}
        {!op.ci95 && <small className="muted">aguardando rotulagem (n {op.n || 0})</small>}
      </div>
      <div className="aic-model-grid">
        <div><small>Revisões válidas</small><b>{num(arm.valid, 0)}</b></div>
        <div><small>Operar / Aguardar</small><b>{op.n || 0} / {arm.skip?.n || 0}</b></div>
        <div><small>Inválidas</small><b>{num(arm.invalid, 0)} <em className="muted">({num((arm.invalid_rate || 0) * 100, 1)}%)</em></b></div>
        <div><small>Falhas</small><b className={arm.failed ? 'negative' : ''}>{num(arm.failed, 0)}</b></div>
        <div><small>Skips E[R]</small><b className={arm.skip?.exp_r == null ? '' : arm.skip.exp_r <= 0 ? 'positive' : 'negative'} title="Média R das ideias puladas: negativo = bom filtro">{arm.skip?.exp_r != null ? `${arm.skip.exp_r > 0 ? '+' : ''}${arm.skip.exp_r.toFixed(2).replace('.', ',')}R` : '—'}</b></div>
        <div><small>Brier</small><b title="Calibração da conviction (menor = melhor)">{op.brier != null ? op.brier.toFixed(2).replace('.', ',') : '—'}</b></div>
        <div><small>Latência média</small><b>{arm.latency_ms_avg != null ? `${num(arm.latency_ms_avg, 0)} ms` : '—'}</b></div>
        <div><small>Tokens (7d)</small><b>{num(arm.tokens, 0)}</b></div>
      </div>
      {arm.last_error && <div className="aic-model-error" title={arm.last_error}>⚠ {arm.last_error}</div>}
      <small className="muted">Última resposta: {arm.last_review_at ? dateTime(arm.last_review_at) : 'nunca'}</small>
    </div>
  );
}

function AgreementMatrix({ agreement, models }) {
  const names = models.map(m => m.model);
  if (names.length < 2) return <div className="empty small">A corrida precisa de 2+ modelos.</div>;
  const cell = (a, b) => {
    if (a === b) return <td className="aic-own">—</td>;
    const key = [a, b].sort().join('|');
    const v = agreement[key];
    const rate = v?.rate;
    const tone = rate == null ? 'muted' : rate >= 0.8 ? 'positive' : rate >= 0.6 ? '' : 'negative';
    return <td className={tone}>{rate == null ? `n=${v?.shared || 0}` : `${(rate * 100).toFixed(0)}%`}
      <small className="muted"> n={v?.shared || 0}</small></td>;
  };
  return (
    <div className="table"><table>
      <thead><tr><th>Concordância de veredito</th>{names.map(n => <th key={n}>{MODEL_SHORT(n)}</th>)}</tr></thead>
      <tbody>{names.map(a => <tr key={a}><th>{MODEL_SHORT(a)}</th>{names.map(b => <React.Fragment key={b}>{cell(a, b)}</React.Fragment>)}</tr>)}</tbody>
    </table></div>
  );
}

export default function AiCommand() {
  const [data, setData] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    const load = async () => {
      try {
        const payload = await api('/api/ict/ai/command');
        if (active) { setData(payload); setError(''); }
      } catch (e) { if (active) setError(e.message); }
    };
    load();
    const timer = setInterval(load, 10000);
    return () => { active = false; clearInterval(timer); };
  }, []);

  if (error) return <div className="error" role="alert">{error}</div>;
  if (!data) return <div className="empty small">Carregando centro de comando…</div>;
  const r = data.reviewer || {};
  const labelled = data?.gate?.labelled_total || 0;
  const gateRatio = Math.min(1, labelled / (data?.gate?.min_labelled || 100));

  return (
    <div className="aic">
      <div className="aic-topline">
        <Panel title="Estado do revisor" className="aic-panel">
          <div className="aic-state-row">
            <Badge tone={r.state === 'running' ? 'ok' : r.state === 'error' ? 'bad' : 'muted'}>{r.state || '—'}</Badge>
            <span className="muted">
              {(() => {
                const br = r.breaker || {};
                const open = Object.values(br).filter(b => b?.open);
                return open.length > 0
                  ? `breaker aberto (${open.length} provedor${open.length > 1 ? 'es' : ''})`
                  : 'breakers fechados';
              })()}
            </span>
            <span className="muted">prompt {r.prompt?.version}{r.prompt?.ab?.paused_for_model_race ? ' · A/B de prompt pausado (corrida de modelos)' : ''}</span>
            <span className="muted">{num(r.cycles || 0, 0)} ciclos</span>
          </div>
          {(r.errors || []).length > 0 && (
            <ul className="aic-errors">{r.errors.slice(-3).map((e, i) => <li key={i} className="negative">{e}</li>)}</ul>
          )}
        </Panel>
        <Panel title="Budget compartilhado" className="aic-panel"><BudgetGauge budget={data.budget} /></Panel>
        <Panel title="Rumo ao gate" className="aic-panel">
          <div className="aic-gauge">
            <div className="aic-gauge-head"><span>Rotuladas p/ decidir o vencedor</span><b>{num(labelled, 0)} / {data?.gate?.min_labelled || 100}</b></div>
            <div className="aic-gauge-track"><div className="aic-gauge-fill" style={{ width: `${gateRatio * 100}%`, background: 'var(--blue, #76b7ff)' }} /></div>
            <small>Gate de filtragem {data.gate?.enabled ? 'ligado' : 'desligado (modo sombra)'} · vencedor: E[R] dos “operar” com IC95 superior, n ≥ 100</small>
          </div>
        </Panel>
      </div>

      <Panel title="Corrida de modelos — resultados parciais (modo sombra)" className="aic-panel">
        <div className="aic-models">
          {(data.models || []).map(arm => <ModelCard key={arm.model} arm={arm} leader={data.leader} />)}
        </div>
        <p className="helper">
          Cada braço avalia os mesmos payloads de forma independente; o resultado de cada ideia (alvo/stop/tempo) rotula os vereditos.
          Líder provisório: <b>{data.leader ? MODEL_SHORT(data.leader) : 'nenhum ainda (n < 10 ou amostra insuficiente)'}</b>.
          A decisão final exige n ≥ 100 por braço e IC95 do E[R] estritamente acima dos demais.
        </p>
      </Panel>

      <Panel title="Sombra prospectiva — promoção e pares v2×v3" className="aic-panel">
        <div className="aic-state-row">
          <Badge tone={data.promotion?.ready_for_human_approval ? 'ok' : 'muted'}>
            {data.promotion?.ready_for_human_approval ? 'pronto p/ aprovação humana' : 'aguardando evidência'}
          </Badge>
          <span className="muted">critérios: {data.promotion?.criteria || '—'}</span>
          <span className="muted">{data.shadow?.labelled ?? 0} rotuladas</span>
          <span className="muted">pares v2×v3: {data.paired_v2v3?.pairs ?? 0}</span>
        </div>
        {(data.promotion?.reasons || []).length > 0 && (
          <ul className="aic-errors">{data.promotion.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>
        )}
        <p className="helper">
          Promoção nunca é automática: mesmo pronto, o gate só liga por decisão humana explícita.
          {data.paired_v2v3?.pairs > 0 && ` Concordância v2×v3: ${Math.round((data.paired_v2v3.agreement_rate || 0) * 100)}% dos pares; ΔE[R] (v3−v2) dos “operar”: ${data.paired_v2v3.exp_r_diff_v3_minus_v2 ?? '—'}R.`}
        </p>
      </Panel>

      <Panel title="Saúde operacional agora (últimas 24 horas)" className="aic-panel">
        <CurrentHealth rows={data.current_tech || []} />
        <p className="helper">
          Mostra a última condição observada e a taxa de sucesso com denominador explícito. Uma recuperação por
          fallback é saudável agora, mas continua documentada no histórico técnico.
        </p>
      </Panel>

      <Panel title="Histórico técnico — últimos 7 dias" className="aic-panel">
        <TechHealth ranking={data.tech_ranking || []} providers={data.provider_health || []} />
        <p className="helper">
          Histórico de diagnóstico, não um alarme atual. Timeout = sem resposta no limite; vazio = resposta sem
          conteúdo; JSON ruim = resposta fora do contrato. P50/P95 expõem cauda de latência sem esconder os casos lentos.
        </p>
      </Panel>

      <div className="aic-split">
        <Panel title="Concordância entre modelos (7 dias)" className="aic-panel">
          <AgreementMatrix agreement={data.agreement || {}} models={data.models || []} />
          <p className="helper">Concordância alta (acima de 80%) = os modelos veem o mesmo; baixa (abaixo de 60%) = discordância informativa — as células de discordância tendem a ter E[R] distintos e podem virar sinal da calibração.</p>
        </Panel>
        <Panel title="Revisões recentes" className="aic-panel">
          <Table
            h={['Quando', 'Modelo', 'Ideia', 'Veredito', 'Status']}
            r={(data.recent || []).filter(Boolean).map(rv => [
              <span className="muted">{short(rv.created_at)}</span>,
              MODEL_SHORT(rv.model || '?'),
              <span>{rv.symbol || rv.canonical_symbol || '—'} <small className="muted">{rv.timeframe || ''}</small></span>,
              rv.status === 'valid'
                ? <Badge tone={VERDICT[rv.verdict] || 'muted'}>{rv.verdict}</Badge>
                : <Badge tone="bad">{rv.status?.startsWith('error') ? 'falha' : rv.status}</Badge>,
              <span className="muted aic-summary">{(rv.summary || rv.error || '').slice(0, 70)}…</span>,
            ])}
            empty="Nenhuma revisão nos últimos 7 dias."
          />
        </Panel>
      </div>

      <DrexCalibration report={data.drex_calibration} />
    </div>
  );
}

/** Drex calibration panel: the real probabilities scored against realized R.
 *  Additive — renders only when a calibration report exists. */
function DrexCalibration({ report }) {
  if (!report) return null;
  return (
    <Panel title="Calibração Drex (probabilidade real × R realizado)" className="aic-panel"
      action={report.ready
        ? <span className="muted">n={report.sample} · gerado {String(report.generated_at || '').replace('T', ' ').slice(0, 16)}</span>
        : <Badge tone="muted">{report.reason || 'sem amostra'}</Badge>}>
      {report.ready && <>
        <div className="metrics metrics-6">
          {[['Brier', num(report.brier, 3)], ['ECE', num(report.ece, 3)], ['Amostra', report.sample],
            ['Sem prob.', report.skipped_no_prob ?? 0], ['Custo base', '0 (log local)'], ['Gate', report.sample >= 100 ? 'elegível p/ Platt' : 'n < 100']]
            .map(([k, v]) => <div className="metric" key={k}><small>{k}</small><strong>{v}</strong></div>)}
        </div>
        <Table
          h={['Faixa de probabilidade', 'Previsto', 'Observado', 'n']}
          r={(report.reliability || []).map(b => [
            <span className="muted">{b.bucket}</span>,
            pct(b.predicted * 100),
            <b className={Math.abs(b.observed - b.predicted) <= 0.1 ? 'positive' : 'negative'}>{pct(b.observed * 100)}</b>,
            b.n,
          ])}
          empty="Sem buckets."
        />
        <p className="helper">Curva de confiabilidade do p(operar) do Drex contra o desfecho real das ideias (alvo=1, stop=0). Previsto ≈ observado = probabilidade confiável; desvio grande → Platt scaling no policy layer antes de qualquer uso de sizing.</p>
      </>}
    </Panel>
  );
}

const TECH = {
  ok: { tone: 'ok', label: 'Saudável' },
  degradado: { tone: 'warn', label: 'Degradado' },
  falhando: { tone: 'bad', label: 'Falhando' },
  pausado: { tone: 'bad', label: 'Pausado' },
};

const CURRENT = {
  operando: { tone: 'ok', label: 'Operando' },
  falhando: { tone: 'bad', label: 'Falhando' },
  pausado: { tone: 'bad', label: 'Pausado' },
  'sem amostra': { tone: 'muted', label: 'Sem amostra' },
};

function age(seconds) {
  if (seconds == null) return '—';
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}min`;
  return `${Math.floor(seconds / 3600)}h`;
}

function CurrentHealth({ rows }) {
  if (!rows.length) return <div className="empty small">Sem tentativas nas últimas 24 horas.</div>;
  return <Table
    h={['Estado atual', 'Modelo', 'Provedor', 'Sucesso (24h)', 'Tentativas', 'Última resposta', 'Classe / recuperação']}
    r={rows.map(a => {
      const t = CURRENT[a.status] || CURRENT['sem amostra'];
      const rate = a.success_rate == null ? '—' : `${(a.success_rate * 100).toFixed(0)}%`;
      return [
        <Badge tone={t.tone}>{t.label}</Badge>,
        <b title={a.model}>{MODEL_SHORT(a.model)}</b>,
        <span className="muted">{a.provider}</span>,
        <span>{rate} <small className="muted">{a.valid_24h}/{a.attempts_24h}</small></span>,
        <span>{a.attempts_24h} <small className="muted">vál. {a.valid_24h} · inv. {a.invalid_24h} · falhas {a.failed_24h}</small></span>,
        <span className="muted" title={a.last_review_at || ''}>{a.last_review_at ? `${age(a.age_seconds)} atrás` : 'nunca'}</span>,
        a.fallback_recovered
          ? <Badge tone="ok">↺ recuperado via fallback</Badge>
          : a.failure_class
            ? <span className="negative" title={a.last_error || ''}>{a.failure_class}</span>
            : <span className="muted">—</span>,
      ];
    })}
  />;
}

/** Explicit technical-health ranking: models and providers failing mechanically. */
function TechHealth({ ranking, providers }) {
  if (!ranking.length) return <div className="empty small">Sem dados técnicos ainda.</div>;
  return (
    <>
      <div className="aic-provider-strip">
        {providers.map(p => (
          <span key={p.base_url} className={`aic-provider ${p.breaker_open ? 'down' : ''}`}
                title={`${p.base_url} · fallback disponível para ${p.fallback_models} braço(s)`}>
            {p.breaker_open ? '⛔' : '🟢'} {p.provider}
            <small className="muted"> {p.fail_total} falhas · {p.models.length} braço(s)</small>
          </span>
        ))}
      </div>
      <Table
        h={['Estado', 'Modelo', 'Provedor', 'Sucesso (7d)', 'Timeout', 'Vazio', 'JSON ruim', 'Falhas', 'P50 / P95', 'Último erro']}
        r={ranking.map(a => {
          const t = TECH[a.tech_status] || TECH.ok;
          return [
            <Badge tone={t.tone}>{t.label}</Badge>,
            <b title={a.model}>{MODEL_SHORT(a.model)}</b>,
            <span className="muted">{a.provider}</span>,
            <span>{a.success_rate != null ? `${(a.success_rate * 100).toFixed(0)}%` : '—'} <small className="muted">{a.valid}/{a.attempts}</small></span>,
            a.timeout ? <b className="negative">{a.timeout}</b> : <span className="muted">0</span>,
            a.empty_content ? <b className="negative">{a.empty_content}</b> : <span className="muted">0</span>,
            a.bad_json ? <b className="negative">{a.bad_json}</b> : <span className="muted">0</span>,
            <b className={a.fail_total ? 'negative' : ''}>{a.fail_total}{a.breaker_open ? ' ⛔breaker' : a.fallback_ready ? ' ↺fallback' : ''}</b>,
            a.latency_ms_p50 != null ? `${num(a.latency_ms_p50, 0)} / ${num(a.latency_ms_p95, 0)} ms` : '—',
            a.last_error
              ? <span className="muted" title={`${a.last_error} (${a.last_error_at || '?'})`}>{short(a.last_error_at)} — {a.last_error.slice(0, 50)}</span>
              : <span className="muted">—</span>,
          ];
        })}
      />
    </>
  );
}

const short = v => {
  try { return v ? new Date(String(v).replace(' ', 'T')).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' }) : '—'; }
  catch { return '—'; }
};
