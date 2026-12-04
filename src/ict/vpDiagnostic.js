const ACTIVE = new Set(['queued', 'running', 'stalled']);
const TERMINAL = new Set(['completed', 'completed_with_errors']);

const number = (value, fallback = 0) => {
  const parsed = Number(value);
  return value != null && Number.isFinite(parsed) ? parsed : fallback;
};

const CONCLUSIONS = {
  inconclusive: 'Conclusão: inconclusiva — evidência insuficiente nesta execução.',
  no_measured_effect: 'Conclusão: nenhum efeito medido nesta execução; isso não prova inexistência de efeito.',
  candidate_for_phase_c: 'Conclusão: candidata à revisão humana da Fase C; nenhuma automação foi habilitada.',
};

/** Accessible text and real processed/total progress for one persisted run. */
export function progressView(run, effectiveStatus, effectivePartial = Boolean(run?.summary?.partial)) {
  const status = run ? (effectiveStatus || run.status || 'unknown') : 'not_started';
  const processed = Math.max(0, number(run?.processed));
  const total = Math.max(0, number(run?.total ?? run?.summary?.coverage?.total));
  const percent = total > 0 ? Math.min(100, Math.round(processed / total * 100)) : 0;
  const excluded = Math.max(0, number(run?.excluded ?? run?.summary?.coverage?.excluded));
  const failed = Math.max(0, number(run?.failed));
  const counts = `${processed}/${total} ideias processadas (${percent}%)`;
  let label = 'Não iniciado';
  let text = 'Nenhuma execução. Inicie o diagnóstico para medir a value area.';

  if (status === 'queued') {
    label = 'Na fila';
    text = `Na fila — ${counts}. O worker ainda não iniciou esta execução.`;
  } else if (status === 'running') {
    label = 'Em execução';
    text = `Em execução — ${counts}.`;
  } else if (status === 'stalled') {
    label = 'Heartbeat expirado';
    text = `Possivelmente paralisada — ${counts}. O heartbeat expirou.`;
  } else if (TERMINAL.has(status) || status === 'failed') {
    label = status === 'completed_with_errors' ? 'Concluída com erros'
      : status === 'failed' ? 'Falhou' : excluded > 0 ? 'Concluída com exclusões' : 'Concluída';
    text = `${status === 'completed_with_errors' ? 'Concluída com erros' : status === 'failed' ? 'Falhou' : 'Concluída'} — ${counts}`;
    if (excluded > 0) text += ` · ${excluded} exclusões`;
    if (failed > 0) text += ` · ${failed} ${failed === 1 ? 'falha' : 'falhas'}`;
    text += '.';
    const conclusion = CONCLUSIONS[run?.summary?.conclusion];
    if (conclusion && TERMINAL.has(status) && !effectivePartial) text += ` ${conclusion}`;
    else if (TERMINAL.has(status) && effectivePartial && !run?.summary?.partial) {
      text += ' Dados preservados após falha de atualização; nenhuma conclusão final é anunciada.';
    }
  } else if (run) {
    label = status;
    text = `${status} — ${counts}.`;
  }

  return {
    status, label, text, processed, total, percent,
    current: run?.current_idea_id || '—', heartbeat: run?.heartbeat_at || '—',
  };
}

/** Table view-model for the selected, never-pooled source/arm comparison. */
export function cohortRows(summary, source, kind, effectivePartial = Boolean(summary?.partial)) {
  const comparison = summary?.cohorts?.[source]?.[kind];
  if (!comparison) return [];
  const row = (key, label, stats) => ({
    key, label, n: stats?.n ?? 0, decided: stats?.decided ?? 0,
    winRate: stats?.win_rate ?? null, expRNet: stats?.exp_r_net ?? null, ci95: null,
  });
  return [
    row('inside', 'Dentro da value area', comparison.inside),
    row('outside', 'Fora da value area', comparison.outside),
    {
      key: 'delta', label: 'Diferença (dentro − fora)', n: null, decided: null,
      winRate: null, expRNet: comparison.delta_exp_r_net ?? null,
      ci95: effectivePartial ? null : comparison.delta_ci95 || null,
    },
  ];
}

/**
 * Owns diagnostic requests and polling. The requester has the same signature
 * as src/lib.jsx api(). Optional timers keep Node tests deterministic;
 * initialRunId restores the session selection before the first load/effect.
 */
export function createVpDiagnosticController(requester, timers = {}) {
  const setTimer = timers.setTimeout || ((fn, delay) => globalThis.setTimeout(fn, delay));
  const clearTimer = timers.clearTimeout || (timer => globalThis.clearTimeout(timer));
  const listeners = new Set();
  const observationCache = new Map();
  const observationKey = (runId, status, group) => JSON.stringify([runId || '', status || '', group || '']);
  let sequence = 0, controller = null, pollTimer = null, destroyed = false;
  let lastSettledObservation = null;
  let snapshot = {
    selectedRunId: timers.initialRunId || null, source: 'live', kind: 'limit', run: null, runs: [],
    summary: null, roadmap: null, effectiveStatus: 'not_started', workerHeartbeat: null,
    observations: [], observationTotal: 0, observationStatus: '', observationGroup: '',
    observationDataKey: null, observationsStale: false,
    loading: false, startPending: false, startDisabled: false, error: '', partial: false,
  };

  const publish = patch => {
    if (destroyed) return;
    const next = { ...snapshot, ...patch };
    const anotherActive = next.runs.some(item => item?.status === 'queued' || item?.status === 'running');
    next.startDisabled = Boolean(next.startPending || anotherActive || ACTIVE.has(next.effectiveStatus));
    snapshot = next;
    for (const listener of [...listeners]) listener();
  };

  const invalidate = () => {
    sequence += 1;
    controller?.abort();
    controller = new AbortController();
    if (pollTimer != null) clearTimer(pollTimer);
    pollTimer = null;
    return sequence;
  };

  const schedule = () => {
    if (destroyed) return;
    const delay = ACTIVE.has(snapshot.effectiveStatus) ? 5000 : 60000;
    pollTimer = setTimer(() => { pollTimer = null; void load(); }, delay);
  };

  const diagnosticUrl = () => {
    const params = new URLSearchParams();
    if (snapshot.selectedRunId) params.set('run_id', snapshot.selectedRunId);
    params.set('source', snapshot.source);
    params.set('kind', snapshot.kind);
    return `/api/ict/vp/diagnostic?${params}`;
  };

  const observationsUrl = runId => {
    const params = new URLSearchParams({ run_id: runId, limit: '50' });
    if (snapshot.observationStatus) params.set('status', snapshot.observationStatus);
    if (snapshot.observationGroup) params.set('group', snapshot.observationGroup);
    return `/api/ict/vp/diagnostic/observations?${params}`;
  };

  const recoverObservations = fallback => {
    const runId = snapshot.run?.run_id || snapshot.selectedRunId;
    const requestedKey = observationKey(runId, snapshot.observationStatus, snapshot.observationGroup);
    const cached = observationCache.get(requestedKey);
    if (cached) {
      return {
        observations: cached.items, observationTotal: cached.total,
        observationDataKey: requestedKey, observationsStale: true,
      };
    }
    const fallbackKey = fallback && observationKey(fallback.runId, fallback.status, fallback.group);
    if (fallback && fallback.runId === runId && fallback.key === fallbackKey) {
      return {
        observationStatus: fallback.status, observationGroup: fallback.group,
        observations: fallback.observations, observationTotal: fallback.observationTotal,
        observationDataKey: fallback.key, observationsStale: true,
      };
    }
    return { observations: [], observationTotal: 0, observationDataKey: null, observationsStale: false };
  };

  async function load({ observationFallback = null } = {}) {
    if (destroyed) return null;
    const requestSequence = invalidate();
    const signal = controller.signal;
    publish({ loading: true, startPending: false, error: '' });
    let body;
    try {
      body = await requester(diagnosticUrl(), { signal });
      if (destroyed || requestSequence !== sequence) return null;
      const selected = body.run || null;
      const previousRunId = snapshot.run?.run_id || snapshot.selectedRunId;
      const sameRun = previousRunId === selected?.run_id;
      publish({
        selectedRunId: selected?.run_id || null, run: selected, runs: body.runs || [],
        summary: body.summary || null, roadmap: body.roadmap || null,
        effectiveStatus: body.effective_status || selected?.status || 'not_started',
        workerHeartbeat: body.worker_heartbeat || null,
        partial: Boolean(body.summary?.partial),
        ...(!sameRun ? { observations: [], observationTotal: 0, observationDataKey: null, observationsStale: false } : {}),
      });
      if (!selected) {
        publish({ observations: [], observationTotal: 0, observationDataKey: null, observationsStale: false, loading: false });
        schedule();
        return body;
      }
    } catch (error) {
      if (destroyed || requestSequence !== sequence || error?.name === 'AbortError') return null;
      publish({
        loading: false, error: error?.message || 'Falha ao carregar o diagnóstico.',
        partial: Boolean(snapshot.run || snapshot.summary || snapshot.observations.length),
        ...recoverObservations(observationFallback),
      });
      schedule();
      return null;
    }

    try {
      const observations = await requester(observationsUrl(body.run.run_id), { signal });
      if (destroyed || requestSequence !== sequence) return null;
      const items = observations.items || [];
      const total = number(observations.total);
      const dataKey = observationKey(body.run.run_id, snapshot.observationStatus, snapshot.observationGroup);
      observationCache.set(dataKey, { items, total });
      lastSettledObservation = {
        runId: body.run.run_id, status: snapshot.observationStatus, group: snapshot.observationGroup,
        key: dataKey, observations: items, observationTotal: total,
      };
      publish({
        observations: items, observationTotal: total, observationDataKey: dataKey, observationsStale: false,
        loading: false, error: '', partial: Boolean(body.summary?.partial),
      });
      schedule();
      return body;
    } catch (error) {
      if (destroyed || requestSequence !== sequence || error?.name === 'AbortError') return null;
      publish({
        loading: false, error: error?.message || 'Falha ao carregar as observações.', partial: true,
        ...recoverObservations(observationFallback),
      });
      schedule();
      return body;
    }
  }

  function selectRun(runId) {
    if (destroyed) return Promise.resolve(null);
    const selected = snapshot.runs.find(item => item.run_id === runId) || null;
    publish({
      selectedRunId: runId || null, run: selected, summary: selected?.summary || null,
      roadmap: null, effectiveStatus: selected?.status || 'not_started',
      observations: [], observationTotal: 0, observationDataKey: null, observationsStale: false,
      error: '', partial: Boolean(selected?.summary?.partial),
    });
    return load();
  }

  function selectCohort(source, kind) {
    if (destroyed) return Promise.resolve(null);
    if (source && typeof source === 'object') {
      kind = source.kind ?? snapshot.kind;
      source = source.source ?? snapshot.source;
    }
    publish({ source: source || snapshot.source, kind: kind || snapshot.kind });
    return load();
  }

  function selectObservations({ status = '', group = '' } = {}) {
    if (destroyed) return Promise.resolve(null);
    const observationFallback = lastSettledObservation;
    const sameFilter = status === snapshot.observationStatus && group === snapshot.observationGroup;
    publish({
      observationStatus: status, observationGroup: group,
      ...(!sameFilter ? { observations: [], observationTotal: 0, observationDataKey: null, observationsStale: false } : {}),
    });
    return load({ observationFallback });
  }

  async function startRun() {
    if (destroyed || snapshot.startDisabled) return null;
    const requestSequence = invalidate();
    const signal = controller.signal;
    publish({ startPending: true, loading: false, error: '' });
    try {
      const queued = await requester('/api/ict/vp/diagnostic/runs', {
        method: 'POST', signal, body: JSON.stringify({ days: 90, sources: ['live', 'replay'] }),
      });
      if (destroyed || requestSequence !== sequence) return null;
      publish({
        selectedRunId: queued.run_id, run: queued,
        runs: [queued, ...snapshot.runs.filter(item => item.run_id !== queued.run_id)],
        summary: queued.summary || null, roadmap: null,
        effectiveStatus: queued.status || 'queued', observations: [], observationTotal: 0,
        observationDataKey: null, observationsStale: false,
        startPending: false, partial: Boolean(queued.summary?.partial),
      });
      return await load();
    } catch (error) {
      if (destroyed || requestSequence !== sequence || error?.name === 'AbortError') return null;
      publish({
        startPending: false, loading: false, error: error?.message || 'Falha ao enfileirar o diagnóstico.',
        partial: Boolean(snapshot.run || snapshot.summary || snapshot.observations.length),
      });
      schedule();
      return null;
    }
  }

  function destroy() {
    if (destroyed) return;
    destroyed = true;
    sequence += 1;
    controller?.abort();
    if (pollTimer != null) clearTimer(pollTimer);
    pollTimer = null;
    listeners.clear();
  }

  return {
    subscribe(listener) {
      if (destroyed) return () => {};
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    getSnapshot: () => snapshot,
    load, selectRun, selectCohort, selectObservations, startRun, destroy,
  };
}
