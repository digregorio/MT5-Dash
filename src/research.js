export const operations = {
  'g5-prepare': { label: 'Preparar G5', fields: ['config'], help: 'Valida entradas offline e gera um recibo de pendências. Não autoriza aquisição.' },
  'acquire-plan': { label: 'Planejar aquisição (dry-run)', fields: ['config'], help: 'Planeja os blocos de histórico sem importar o provedor, conectar ao terminal ou baixar dados.' },
  audit: { label: 'Auditar arquivo histórico', fields: ['config', 'archive'], help: 'Verifica cobertura e integridade do arquivo selecionado com a configuração de dataset.' },
  freeze: { label: 'Congelar dataset', fields: ['config', 'archive'], help: 'Publica um dataset imutável no destino definido pelo administrador. Não permite dados parciais.' },
  run: { label: 'Executar pesquisa offline', fields: ['config', 'dataset'], help: 'Reproduz estratégias sobre um dataset congelado. Exige baseline aprovada; conclusão técnica não comprova vantagem estatística.' },
  report: { label: 'Inspecionar relatório verificado', fields: ['bundle'], help: 'Verifica o bundle publicado e apresenta o relatório como texto, sem replay nem alteração dos artefatos.' },
};

export const fieldCatalog = { config: 'configs', archive: 'archives', dataset: 'datasets', bundle: 'bundles' };
export const fieldLabels = { config: 'Configuração TOML', archive: 'Arquivo histórico SQLite', dataset: 'Dataset congelado', bundle: 'Bundle de resultado' };

export function buildPayload(operation, values, catalog) {
  if (!Object.hasOwn(operations, operation)) throw Error('Selecione uma operação offline.');
  const payload = { operation };
  for (const field of operations[operation].fields) {
    const value = values[field];
    if (!value || !catalog?.[fieldCatalog[field]]?.includes(value)) throw Error(`Selecione ${fieldLabels[field]}.`);
    payload[field] = value;
  }
  return payload;
}

export const isActive = job => ['queued', 'running'].includes(job?.state);
export const jobState = state => ({
  queued: { label: 'Na fila', tone: 'muted' },
  running: { label: 'Em execução', tone: 'warn' },
  succeeded: { label: 'Concluída (técnica)', tone: 'ok' },
  partial: { label: 'Parcial — diagnóstico', tone: 'warn' },
  failed: { label: 'Falhou / bloqueada', tone: 'bad' },
})[state] || { label: 'Estado desconhecido', tone: 'muted' };

export function researchError(error) {
  if (error?.name === 'TimeoutError') return 'A API de pesquisa excedeu o prazo de resposta. Atualize para tentar a consulta novamente.';
  if (error?.status === 401) return 'A API exige autenticação para iniciar tarefas. Use o acesso autenticado configurado pelo administrador.';
  if (error?.status === 409) return 'Já existe uma tarefa de pesquisa ativa neste processo da API. Atualize e aguarde sua conclusão.';
  if (error?.status === 422) return 'A API recusou a seleção ou a configuração. Atualize o catálogo e confira os arquivos administrados no servidor.';
  if (error?.status === 404) return 'Tarefa não encontrada: o histórico pode ter expirado ou a API reiniciou. Atualize a lista.';
  return 'Não foi possível consultar a API de pesquisa. Confira a conexão e atualize a lista.';
}

export async function requestWithDeadline(request, path, options = {}, timeoutMs = 15000) {
  const controller = new AbortController();
  const external = options.signal;
  const cancel = () => controller.abort(external.reason);
  let rejectAbort;
  const aborted = new Promise((_resolve, reject) => { rejectAbort = reject; });
  const onAbort = () => rejectAbort(controller.signal.reason);
  controller.signal.addEventListener('abort', onAbort, { once: true });
  external?.addEventListener('abort', cancel, { once: true });
  const timer = setTimeout(() => controller.abort(new DOMException('Research API deadline', 'TimeoutError')), timeoutMs);
  try {
    if (external?.aborted) cancel();
    if (controller.signal.aborted) return await aborted;
    return await Promise.race([request(path, { ...options, signal: controller.signal }), aborted]);
  } finally {
    clearTimeout(timer);
    external?.removeEventListener('abort', cancel);
    controller.signal.removeEventListener('abort', onAbort);
  }
}

export async function loadResearch(request, selectedId, signal) {
  const [catalog, jobs] = await Promise.all([
    request('/api/research/catalog', { signal }),
    request('/api/research/jobs', { signal }),
  ]);
  const id = jobs.items.some(j => j.id === selectedId) ? selectedId : jobs.items[0]?.id;
  const selected = id ? await request(`/api/research/jobs/${encodeURIComponent(id)}`, { signal }) : null;
  return { catalog, jobs: jobs.items, selected };
}
