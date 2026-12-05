import React, { useCallback, useEffect, useRef, useState } from 'react';
import { api, Badge, dateTime, Panel } from '../lib.jsx';
import { operations, fieldCatalog, fieldLabels, buildPayload, isActive, jobState, researchError, loadResearch, requestWithDeadline } from '../research.js';
import '../research.css';

function State({ state }) {
  const info = jobState(state);
  return <Badge tone={info.tone}>{info.label}</Badge>;
}

const workerErrors = {
  validation_failed: 'Validação recusada ou pesquisa bloqueada. Confira a configuração, a baseline aprovada e os diagnósticos disponíveis.',
  execution_timeout: 'Limite de uma hora excedido. Confira os artefatos antes de tentar novamente.',
  execution_failed: 'O processo de pesquisa falhou. Detalhes internos não são expostos pela API.',
  invalid_worker_output: 'O processo retornou uma resposta inválida ou maior que o limite. Não foi considerada um resultado válido.',
};

const researchRequest = (path, options) => requestWithDeadline(api, path, options);

export default function Research() {
  const [data, setData] = useState({ catalog: null, jobs: [], selected: null });
  const [operation, setOperation] = useState('g5-prepare');
  const [values, setValues] = useState({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [submitError, setSubmitError] = useState('');
  const [needsReconcile, setNeedsReconcile] = useState(false);
  const selection = useRef('');
  const mounted = useRef(false);
  const query = useRef(null);
  const mutation = useRef(null);
  const sending = useRef(false);

  const refresh = useCallback(async (id) => {
    if (id !== undefined) selection.current = id;
    query.current?.abort();
    const controller = new AbortController();
    query.current = controller;
    setLoading(true);
    try {
      const next = await loadResearch(researchRequest, selection.current, controller.signal);
      if (mounted.current && !controller.signal.aborted) {
        selection.current = next.selected?.id || '';
        setData(next);
        setError('');
        setNeedsReconcile(false);
      }
    } catch (e) {
      if (mounted.current && !controller.signal.aborted) setError(researchError(e));
    } finally {
      if (mounted.current && !controller.signal.aborted) {
        setLoading(false);
        query.current = null;
      }
    }
  }, []);

  useEffect(() => {
    mounted.current = true;
    refresh();
    const tick = setInterval(() => {
      if (document.visibilityState === 'visible' && !query.current) refresh();
    }, 4000);
    const visible = () => { if (document.visibilityState === 'visible') refresh(); };
    document.addEventListener('visibilitychange', visible);
    return () => {
      mounted.current = false;
      clearInterval(tick);
      document.removeEventListener('visibilitychange', visible);
      query.current?.abort();
      mutation.current?.abort();
    };
  }, [refresh]);

  const fields = operations[operation].fields;
  const busy = data.jobs.some(isActive);
  const missing = fields.some(field => !data.catalog?.[fieldCatalog[field]]?.includes(values[field]));

  async function submit(event) {
    event.preventDefault();
    if (sending.current || busy || loading || error || missing || needsReconcile) return;
    const payload = buildPayload(operation, values, data.catalog);
    sending.current = true;
    setSubmitting(true);
    setSubmitError('');
    const controller = new AbortController();
    mutation.current = controller;
    try {
      const job = await researchRequest('/api/research/jobs', { method: 'POST', body: JSON.stringify(payload), signal: controller.signal });
      if (mounted.current) await refresh(job.id);
    } catch (e) {
      if (mounted.current && !controller.signal.aborted) {
        setSubmitError(`${researchError(e)} Se o envio perdeu a conexão, a tarefa pode ter iniciado: atualize antes de reenviar.`);
        setNeedsReconcile(true);
        await refresh();
      }
    } finally {
      sending.current = false;
      if (mounted.current) setSubmitting(false);
    }
  }

  const selected = data.selected;
  const result = selected?.result;
  const { report, ...details } = result || {};
  return (
    <div className="research-page">
      <header className="research-heading">
        <div><p className="research-eyebrow">LABORATÓRIO OFFLINE</p><h1>Pesquisa histórica</h1>
          <p className="muted">Do arquivo auditado à evidência reproduzível. Separado do Backtest operacional.</p></div>
        <Badge tone="warn">Aquisição real não autorizada</Badge>
      </header>
      <div className="research-boundary">
        <b>Sem conexão ao MT5 e sem ordens.</b> Esta área apenas prepara G5 e executa etapas offline.
        Preparação não concede autorização; conclusão técnica não demonstra vantagem estatística.
      </div>
      {error && <div className="research-error" role="alert">{error} Os dados abaixo podem estar desatualizados.</div>}
      <div className="research-layout">
        <Panel title="Nova tarefa" action={<Badge tone="muted">1 ativa por processo</Badge>}>
          <form onSubmit={submit} className="research-form">
            <label htmlFor="research-operation">Etapa de pesquisa</label>
            <select id="research-operation" value={operation} disabled={submitting} aria-describedby="research-operation-help" onChange={e => { setOperation(e.target.value); setSubmitError(''); }}>
              {Object.entries(operations).map(([key, op]) => <option key={key} value={key}>{op.label}</option>)}
            </select>
            <p className="muted" id="research-operation-help">{operations[operation].help}</p>
            {fields.map(field => {
              const options = data.catalog?.[fieldCatalog[field]] || [];
              return <div className="research-field" key={field}>
                <label htmlFor={`research-${field}`}>{fieldLabels[field]}</label>
                <select id={`research-${field}`} value={options.includes(values[field]) ? values[field] : ''} required
                  disabled={submitting || !options.length} aria-describedby={`research-${field}-help`}
                  onChange={e => setValues(current => ({ ...current, [field]: e.target.value }))}>
                  <option value="">Selecione no catálogo…</option>
                  {options.map(value => <option key={value} value={value}>{value}</option>)}
                </select>
                <small className="muted" id={`research-${field}-help`}>{options.length ? 'ID relativo ao diretório de pesquisa do servidor.' : 'Nenhum item disponível. O administrador deve preparar os arquivos no servidor.'}</small>
              </div>;
            })}
            <div className="research-actions">
              <button type="submit" disabled={submitting || loading || !!error || busy || missing || needsReconcile}>{submitting ? 'Enviando…' : 'Iniciar tarefa offline'}</button>
              <button type="button" disabled={submitting} onClick={() => refresh()}>{loading ? 'Reiniciar consulta' : 'Atualizar catálogo e tarefas'}</button>
            </div>
            {busy && <p role="status">Uma tarefa está ativa. Aguarde a conclusão para iniciar outra.</p>}
            {submitError && <p className="research-error" role="alert">{submitError}</p>}
            {needsReconcile && <p role="status">Confirme a lista de tarefas antes de iniciar outra execução. O envio não será repetido automaticamente.</p>}
            {data.catalog?.truncated && <p className="research-error">Catálogo limitado. Organize o diretório no servidor para exibir todos os itens.</p>}
          </form>
          <details className="research-setup"><summary>Como disponibilizar entradas</summary>
            <p>O administrador configura <code>RESEARCH_DASHBOARD_ROOT</code> (padrão <code>data/research</code>), com TOML em <code>configs/</code>. Referências e destinos devem permanecer dentro desse diretório.</p>
            <p>Escolha o TOML correspondente à etapa: wrapper G5, aquisição, dataset ou execução. A API valida o conteúdo no processo isolado.</p>
          </details>
        </Panel>
        <Panel title="Tarefas reais" action={<span className="muted">{data.jobs.length} no histórico</span>}>
          <p className="muted">Até 100 tarefas em memória. Reiniciar a API limpa esta lista, não os artefatos. Sem percentuais estimados.</p>
          <div className="research-jobs">
            {data.jobs.map(job => <button type="button" className={`research-job ${selected?.id === job.id ? 'selected' : ''}`}
              aria-pressed={selected?.id === job.id} key={job.id} onClick={() => refresh(job.id)}>
              <span><b>{operations[job.operation]?.label || job.operation}</b><small>{dateTime(job.created_at)}</small></span>
              <State state={job.state} />
            </button>)}
            {!data.jobs.length && <div className="empty">{loading ? 'Consultando tarefas…' : 'Nenhuma tarefa neste processo. Selecione uma etapa e as entradas para começar.'}</div>}
          </div>
        </Panel>
      </div>
      <Panel title="Resultado e evidências" action={selected ? <State state={selected.state} /> : null}>
        {!selected ? <div className="empty">Selecione uma tarefa para consultar seu resultado real.</div> : <>
          <div className="research-facts"><span>Tarefa <code>{selected.id}</code></span><span>Saída <b>{selected.exit_code ?? '—'}</b></span><span>Fim <b>{dateTime(selected.finished_at)}</b></span></div>
          {isActive(selected) && <p role="status">Processo {selected.state === 'queued' ? 'na fila' : 'em execução'}. O resultado será consultado automaticamente enquanto esta aba estiver visível.</p>}
          {selected.error && <p className="research-error" role="alert">{workerErrors[selected.error] || 'A tarefa não produziu um resultado válido.'}</p>}
          {result?.authorization && <p><b>Autorização: {result.authorization}</b> — nenhuma aprovação é concedida por esta tela.</p>}
          {result?.pending_checks?.length > 0 && <section><h3>Verificações ainda pendentes</h3><ul>{result.pending_checks.map(item => <li key={item}><code>{item}</code></li>)}</ul></section>}
          <details><summary>Entradas da tarefa</summary><pre className="research-output">{JSON.stringify(selected.inputs, null, 2)}</pre></details>
          {result && <pre className="research-output" aria-label="Resultado estruturado">{JSON.stringify(details, null, 2)}</pre>}
          {typeof report === 'string' && <section><h3>Relatório verificado · texto não executável</h3><pre className="research-output research-report">{report}</pre></section>}
        </>}
      </Panel>
    </div>
  );
}
