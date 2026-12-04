import React, { useEffect, useState, useSyncExternalStore } from 'react';
import { api, Badge, Panel, Table } from '../lib.jsx';
import { local, pct, r } from './format.js';
import { cohortRows, createVpDiagnosticController, progressView } from './vpDiagnostic.js';

const EXCLUSION_LABELS = {
  missing_symbol_config: 'configuração do ativo ausente',
  insufficient_coverage: 'cobertura insuficiente',
  too_many_bins: 'limite de bins excedido',
  invalid_bars: 'barras inválidas',
  missing_bars: 'barras ausentes',
  invalid_session: 'sessão inválida',
  unknown: 'motivo não informado',
};

const CONCLUSION_TEXT = {
  inconclusive: 'Inconclusiva: amostra, intervalo ou replicação insuficiente. Nenhuma promoção automática.',
  no_measured_effect: 'Nenhum efeito medido nesta execução. O intervalo inclui zero; isso não prova inexistência de efeito.',
  candidate_for_phase_c: 'Candidata à revisão humana da Fase C: associação medida, sem automação ou promoção.',
};

const toneFor = status => status === 'running' ? 'ok'
  : status === 'queued' || status === 'stalled' || status === 'completed_with_errors' ? 'warn'
    : status === 'failed' ? 'bad' : status === 'completed' ? 'ok' : 'muted';

function DeltaChart({ comparison, partial }) {
  if (!comparison) return <div className="empty small">Sem coorte para o gráfico.</div>;
  const delta = comparison.delta_exp_r_net;
  const ci = partial ? null : comparison.delta_ci95;
  const description = `Diferença de E[R] líquido, dentro menos fora da value area: ${r(delta)}. IC 95%: ${ci ? `${r(ci[0])} a ${r(ci[1])}` : 'indisponível'}.`;
  if (delta == null) return <div className="empty small" role="img" aria-label={description}>Diferença de E[R] líquido indisponível.</div>;
  const extent = Math.max(0.1, Math.abs(delta), ...(ci || []).map(value => Math.abs(value)));
  const x = value => 320 + Math.max(-1, Math.min(1, value / extent)) * 240;
  return (
    <svg className="vp-delta-chart" viewBox="0 0 640 122" role="img" aria-label={description}>
      <title>{description}</title>
      <text x="320" y="17" textAnchor="middle" className="vp-chart-title">Dentro − fora · E[R] líquido</text>
      <line x1="70" x2="570" y1="51" y2="51" className="vp-chart-axis" />
      <line x1={x(0)} x2={x(0)} y1="35" y2="68" className="vp-chart-zero" />
      <text x={x(0)} y="82" textAnchor="middle" className="axis-label">0R</text>
      {ci && <>
        <line x1={x(ci[0])} x2={x(ci[1])} y1="51" y2="51" className="vp-chart-ci" />
        <line x1={x(ci[0])} x2={x(ci[0])} y1="43" y2="59" className="vp-chart-ci" />
        <line x1={x(ci[1])} x2={x(ci[1])} y1="43" y2="59" className="vp-chart-ci" />
      </>}
      <circle cx={x(delta)} cy="51" r="6" className="vp-chart-point" />
      <text x="320" y="108" textAnchor="middle" className="vp-chart-value">
        {`Δ ${r(delta)} · IC 95% ${ci ? `${r(ci[0])} a ${r(ci[1])}` : 'indisponível na prévia parcial'}`}
      </text>
    </svg>
  );
}

function DescriptiveTable({ title, groups, labels }) {
  const rows = Object.entries(labels).map(([key, label]) => {
    const stats = groups?.[key];
    return [label, stats?.n ?? 0, stats?.decided ?? 0, r(stats?.exp_r_net)];
  });
  return <div><h4>{title}</h4><Table h={['Grupo', 'n', 'Decididos', 'E[R] líquido']} r={rows} /></div>;
}

function observationFilter(snapshot, status, group) {
  return snapshot.observationStatus === status && snapshot.observationGroup === group;
}

export default function ValueProfileDiagnostic({ health, onOpenIdea, onRunChange, initialRunId }) {
  const [controller] = useState(() => createVpDiagnosticController(api, { initialRunId }));
  const snapshot = useSyncExternalStore(controller.subscribe, controller.getSnapshot, controller.getSnapshot);

  useEffect(() => {
    void controller.load();
    return () => controller.destroy();
  }, [controller]);
  useEffect(() => { onRunChange?.(snapshot.selectedRunId || null); }, [onRunChange, snapshot.selectedRunId]);

  const run = snapshot.run;
  const summary = snapshot.summary;
  const partial = Boolean(snapshot.partial || summary?.partial);
  const retainedFinal = Boolean(partial && run && !summary?.partial && ['completed', 'completed_with_errors'].includes(snapshot.effectiveStatus));
  const failedPartial = Boolean(partial && snapshot.effectiveStatus === 'failed');
  const view = progressView(run, snapshot.effectiveStatus, partial);
  const rows = cohortRows(summary, snapshot.source, snapshot.kind, partial);
  const comparison = summary?.cohorts?.[snapshot.source]?.[snapshot.kind];
  const coverage = summary?.coverage || {};
  const included = run?.included ?? coverage.included ?? 0;
  const excluded = run?.excluded ?? coverage.excluded ?? 0;
  const failed = run?.failed ?? 0;
  const pending = Math.max(0, view.total - view.processed);
  const heartbeat = health?.worker_heartbeat || snapshot.workerHeartbeat;
  const workerOffline = heartbeat?.status !== 'fresh';
  const runOptions = snapshot.runs.length ? snapshot.runs : run ? [run] : [];
  const previousRuns = runOptions.filter(item => item.run_id !== snapshot.selectedRunId);
  const activeObservation = (status, group) => observationFilter(snapshot, status, group);
  const observationProvenance = `${snapshot.selectedRunId || '—'} · status ${snapshot.observationStatus || 'todos'} · grupo ${snapshot.observationGroup || 'todos'}`;

  return (
    <Panel title="Diagnóstico Value Profile — Fase A" className="vp-diagnostic"
      action={<Badge tone={toneFor(snapshot.effectiveStatus)}>{view.label}</Badge>}>
      <section className="vp-run-section" aria-label="Execução e progresso">
        <div className="vp-run-actions">
          <button type="button" className="reset-btn" onClick={() => void controller.startRun()} disabled={snapshot.startDisabled}>
            {snapshot.startPending ? 'Enfileirando…' : 'Iniciar diagnóstico'}
          </button>
          {snapshot.error && <button type="button" onClick={() => void controller.load()}>Tentar novamente</button>}
          {snapshot.loading && <span className="muted" role="status">{run ? 'Atualizando… último relatório válido preservado.' : 'Carregando diagnóstico…'}</span>}
        </div>
        <div className="vp-progress-copy" aria-live="polite" aria-atomic="true">{view.text}</div>
        <div className="vp-progress-line">
          <progress max="100" value={view.percent} aria-label="Progresso do diagnóstico"
            aria-valuetext={`${view.processed} de ${view.total} ideias processadas, ${view.percent}%`} />
          <span><b>{view.processed}/{view.total}</b> ideias · {view.percent}%</span>
        </div>
        <div className="vp-run-meta">
          <span>Item atual: <code>{view.current}</code></span>
          <span>Heartbeat da execução: <time dateTime={run?.heartbeat_at || undefined}>{local(view.heartbeat)}</time></span>
          <span>Heartbeat do worker: <Badge tone={workerOffline ? 'warn' : 'ok'}>{workerOffline ? 'ausente ou expirado' : 'recente'}</Badge></span>
        </div>
        {workerOffline && <p className="vp-worker-note">Worker ICT sem heartbeat recente. Novas execuções podem ser enfileiradas; trabalho em fila não está em execução e será retomado quando o heartbeat voltar.</p>}
        {snapshot.effectiveStatus === 'stalled' && <p className="warning">A execução continua registrada como {run?.status}; o heartbeat velho indica possível paralisia, não conclusão.</p>}
        {run?.error && <p className="warning" role="alert">Erro persistido na execução: {run.error}</p>}
        {snapshot.error && <p className="warning" role="alert">{snapshot.error} Os últimos dados válidos foram preservados.</p>}
      </section>

      <section className="vp-coverage" aria-label="Cobertura e exclusões">
        <dl className="vp-counts">
          <div><dt>Incluídas</dt><dd>{included}</dd></div>
          <div><dt>Excluídas</dt><dd>{excluded}</dd></div>
          <div><dt>Pendentes</dt><dd>{pending}</dd></div>
          <div><dt>Falhas</dt><dd>{failed}</dd></div>
        </dl>
      </section>

      <section className="vp-cohort" aria-label="Seleção de execução e coorte">
        <div className="vp-selectors">
          <label>Execução
            <select aria-label="Execução do diagnóstico" value={snapshot.selectedRunId || ''} disabled={!runOptions.length}
              onChange={event => void controller.selectRun(event.target.value)}>
              {!runOptions.length && <option value="">Nenhuma execução</option>}
              {runOptions.map(item => <option key={item.run_id} value={item.run_id}>{item.run_id} · {item.status}</option>)}
            </select>
          </label>
          <label>Fonte
            <select aria-label="Fonte da coorte" value={snapshot.source} onChange={event => void controller.selectCohort(event.target.value, snapshot.kind)}>
              <option value="live">live</option><option value="replay">replay</option>
            </select>
          </label>
          <label>Braço
            <select aria-label="Braço da coorte" value={snapshot.kind} onChange={event => void controller.selectCohort(snapshot.source, event.target.value)}>
              <option value="limit">limit (primário)</option><option value="m5">M5 (secundário)</option>
            </select>
          </label>
          <Badge tone={partial ? 'warn' : summary ? 'ok' : 'muted'}>{partial ? failedPartial ? 'prévia parcial · execução falhou · dados preservados' : retainedFinal ? 'prévia parcial · dados preservados' : 'prévia parcial' : summary ? 'resultado final' : 'sem relatório'}</Badge>
        </div>
      </section>

      <section className="vp-primary" aria-label="Comparação primária dentro e fora da value area">
        <div className="vp-section-heading"><h3>Value area × resultado</h3><span>{snapshot.source} · {snapshot.kind} · M15</span></div>
        <div className="vp-primary-grid">
          <Table h={['Coorte', 'n', 'Decididos', 'Acerto', 'E[R] líquido', 'IC 95% da diferença']} empty="Sem resultados nesta coorte."
            r={rows.map(row => [row.label, row.n ?? '—', row.decided ?? '—', pct(row.winRate), r(row.expRNet), row.ci95 ? `${r(row.ci95[0])} a ${r(row.ci95[1])}` : '—'])} />
          <DeltaChart comparison={comparison} partial={partial} />
        </div>
        <p className="helper">A diferença usa dentro menos o complemento fora da value area, sem misturar live/replay ou limit/M5. O IC 95% por cluster bootstrap aparece somente no resultado final.</p>
      </section>

      <section className="vp-conclusion" aria-label="Conclusão e continuações">
        <h3>Conclusão</h3>
        <p>{failedPartial ? 'Execução falhou: dados parciais preservados; não há conclusão final nem processamento em andamento.'
          : retainedFinal ? 'Dados preservados de uma execução concluída: a atualização falhou; nenhuma conclusão final é anunciada e nenhum processamento novo foi iniciado.'
            : partial ? 'Prévia parcial: dados ainda em processamento; não há conclusão final nem promoção.'
            : summary ? CONCLUSION_TEXT[summary.conclusion] || 'Conclusão não informada nesta execução.'
              : 'A conclusão aparecerá após uma execução final.'}</p>
        <p className="helper">Somente leitura sobre ideias existentes. Tick volume proporcional não representa volume real nem liquidez de book.</p>
      </section>

      <section className="vp-secondary" aria-label="Diagnósticos secundários e observações">
        <details className="vp-details vp-observations">
          <summary>Observações e exclusões <span className="muted">{snapshot.observationTotal} no filtro · {excluded} excluídas</span></summary>
          <div className="vp-details-body">
            <div className="vp-exclusions">
              <h3>Principais exclusões</h3>
              {Object.entries(summary?.exclusions || {}).length ? <div className="vp-reason-list">
                {Object.entries(summary.exclusions).slice(0, 5).map(([reason, count]) => (
                  <button type="button" key={reason} onClick={() => void controller.selectObservations({ status: 'excluded', group: reason })}>
                    {EXCLUSION_LABELS[reason] || reason} <b>{count}</b>
                  </button>
                ))}
              </div> : <span className="muted">Nenhuma exclusão registrada.</span>}
            </div>
            <div className="vp-observation-head">
              <h3>Observações <span className="muted">{snapshot.observationTotal} no filtro · até 50 exibidas</span></h3>
              <div className="vp-observation-filters" role="group" aria-label="Filtrar observações">
                <button type="button" aria-pressed={activeObservation('', '')} onClick={() => void controller.selectObservations()}>Todas</button>
                <button type="button" aria-pressed={activeObservation('included', '')} onClick={() => void controller.selectObservations({ status: 'included' })}>Incluídas</button>
                <button type="button" aria-pressed={activeObservation('excluded', '')} onClick={() => void controller.selectObservations({ status: 'excluded' })}>Excluídas</button>
                <button type="button" aria-pressed={activeObservation('included', 'inside')} onClick={() => void controller.selectObservations({ status: 'included', group: 'inside' })}>Dentro da VA</button>
                <button type="button" aria-pressed={activeObservation('included', 'outside')} onClick={() => void controller.selectObservations({ status: 'included', group: 'outside' })}>Fora da VA</button>
              </div>
            </div>
            {snapshot.observationsStale && <p className="warning" role="status">Exibindo a última resposta válida preservada para {observationProvenance}. A atualização falhou; estes dados não são uma resposta nova do servidor.</p>}
            <Table h={['Ideia', 'Fonte', 'Status / grupo', 'Detectada', 'Exclusão']} empty="Nenhuma observação neste filtro."
              r={snapshot.observations.map(item => [
                <button type="button" className="vp-idea-link" onClick={() => onOpenIdea?.(item.idea_id)} title={`Abrir ideia ${item.idea_id}`}>{item.idea_id}</button>,
                `${item.source} · ${item.timeframe}`,
                `${item.status}${item.diagnostics ? item.diagnostics.zone_in_value ? ' · dentro da VA' : ' · fora da VA' : ''}`,
                local(item.detected_at), item.exclusion_reason ? (EXCLUSION_LABELS[item.exclusion_reason] || item.exclusion_reason) : '—',
              ])} />
          </div>
        </details>
        <details className="vp-details vp-secondary-diagnostics">
          <summary>Diagnósticos secundários <span className="muted">exploratórios; não decidem a conclusão primária</span></summary>
          <div className="vp-details-body">
            <div className="vp-secondary-grid">
              <DescriptiveTable title="POC em relação ao alvo" groups={comparison?.descriptive?.poc} labels={{ ahead: 'À frente', behind: 'Atrás', at: 'Na zona' }} />
              <DescriptiveTable title="Nível mais próximo do stop" groups={comparison?.descriptive?.stop} labels={{ poc: 'POC', vah: 'VAH', val: 'VAL' }} />
              <DescriptiveTable title="Nível mais próximo do sweep" groups={comparison?.descriptive?.sweep} labels={{ poc: 'POC', vah: 'VAH', val: 'VAL' }} />
            </div>
          </div>
        </details>
      </section>

      <details className="vp-details vp-history">
        <summary>Execuções anteriores e continuações <span className="muted">{previousRuns.length} {previousRuns.length === 1 ? 'execução anterior' : 'execuções anteriores'}</span></summary>
        <div className="vp-details-body">
          <div>
            <h3>Execuções anteriores</h3>
            {previousRuns.length ? <ul className="vp-run-history">
              {previousRuns.map(item => <li key={item.run_id}><code>{item.run_id}</code><span>{item.status}</span></li>)}
            </ul> : <p className="muted">Nenhuma execução anterior.</p>}
          </div>
          <div>
            <h3>Continuações</h3>
            <ol className="vp-roadmap">
              <li><b>Fase A — diagnóstico:</b> {snapshot.roadmap?.phase_a?.status || snapshot.effectiveStatus}.</li>
              <li><b>Fase B — não implementada:</b> exige revisão humana; nenhuma origem nova de sweep foi ativada.</li>
              <li><b>Fase C — não implementada:</b> exige aprovação humana explícita; notificações e modelo permanecem inalterados.</li>
            </ol>
          </div>
        </div>
      </details>
    </Panel>
  );
}
