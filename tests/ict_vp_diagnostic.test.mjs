import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { transformWithOxc } from 'vite';
import { local, pct, r } from '../src/ict/format.js';
import {
  cohortRows,
  createVpDiagnosticController,
  progressView,
} from '../src/ict/vpDiagnostic.js';

const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
const deferred = () => {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
};

function comparison(overrides = {}) {
  const stats = (n, expRNet) => ({
    n_observations: n, unresolved: 0, decided: n, n, wins: n, losses: 0,
    timeouts: 0, win_rate: n ? 1 : null, ci95: n ? [0.5, 1] : null,
    exp_r: expRNet, exp_r_net: expRNet, cost_r: 0, total_r: expRNet * n,
    avg_rr: 2, breakeven_win_rate: 0.33,
  });
  return {
    source: 'live', kind: 'limit', inside: stats(4, 0.45), outside: stats(2, -0.05),
    delta_exp_r_net: 0.5, delta_ci95: [0.1, 0.9],
    bootstrap: { requested: 1000, valid: 1000, seed: 20261202, clusters: 6, unit: 'canonical_symbol+detected_at[:10]' },
    descriptive: {
      poc: { ahead: stats(2, 0.4), behind: stats(1, -0.2), at: stats(0, null) },
      stop: { poc: stats(1, 0.3), vah: stats(1, 0.1), val: stats(1, -0.1) },
      sweep: { poc: stats(1, 0.2), vah: stats(1, 0.4), val: stats(1, 0.1) },
    },
    ...overrides,
  };
}

function summary(overrides = {}) {
  return {
    partial: false,
    coverage: { total: 6, included: 5, excluded: 1, included_rate: 0.8333, profile_min: 0.9, profile_mean: 0.95 },
    exclusions: { insufficient_coverage: 1 },
    cohorts: {
      live: { limit: comparison(), m5: comparison({ kind: 'm5' }) },
      replay: { limit: comparison({ source: 'replay' }), m5: comparison({ source: 'replay', kind: 'm5' }) },
    },
    conclusion: 'inconclusive',
    ...overrides,
  };
}

function run(id = 'run-a', overrides = {}) {
  const reportSummary = summary();
  return {
    run_id: id, status: 'completed', created_at: '2026-12-01T10:00:00Z', days: 90,
    sources: ['live', 'replay'], cutoff_at: '2026-12-01T09:00:00Z',
    idea_ids: ['idea-1', 'idea-2'], total: 10, processed: 10, included: 8,
    excluded: 2, failed: 0, current_idea_id: null,
    heartbeat_at: '2026-12-01T10:05:00Z', summary: reportSummary, error: null,
    ...overrides,
  };
}

function report(value = run(), overrides = {}) {
  return {
    run: value, runs: value ? [value] : [], summary: value?.summary || null,
    roadmap: {
      phase_a: { status: value?.status || 'not_started', conclusion: value?.summary?.conclusion || null },
      phase_b: { implemented: false, requires_human_review: true },
      phase_c: { implemented: false, candidate: false, requires_human_approval: true },
    },
    effective_status: value?.status || 'not_started',
    worker_heartbeat: { status: 'fresh', at: '2026-12-01T10:05:00Z', age_seconds: 2, max_age_seconds: 120 },
    source: 'live', kind: 'limit', ...overrides,
  };
}

const panelSource = `${fs.readFileSync('src/ict/ValueProfileDiagnostic.jsx', 'utf8')
  .replace(/^import .*;\r?\n/gm, '')
  .replace('export default function ValueProfileDiagnostic', 'function ValueProfileDiagnostic')}\nglobalThis.ValueProfileDiagnostic = ValueProfileDiagnostic;`;
const { code: panelCode } = await transformWithOxc(panelSource, 'value-profile-panel.jsx', {
  jsx: { runtime: 'classic' },
});
const panelContext = vm.createContext({
  React,
  useEffect() {},
  useState() { return [panelContext.controller, () => {}]; },
  useSyncExternalStore(_subscribe, getSnapshot) { return getSnapshot(); },
  api() { throw new Error('panel test must not call the API during render'); },
  createVpDiagnosticController() { return panelContext.controller; },
  cohortRows,
  progressView,
  local,
  pct,
  r,
  Panel: ({ title, action, children }) => React.createElement('section', null,
    React.createElement('h1', null, title), action, children),
  Badge: ({ children }) => React.createElement('span', null, children),
  Table: ({ empty }) => React.createElement('div', null, empty || ''),
});
vm.runInContext(panelCode, panelContext);

function renderPanel(value, { effectiveStatus = value.status, partial = Boolean(value.summary?.partial) } = {}) {
  const body = report(value, { effective_status: effectiveStatus });
  const snapshot = {
    selectedRunId: value.run_id,
    source: 'live',
    kind: 'limit',
    run: value,
    runs: [value],
    summary: value.summary,
    roadmap: body.roadmap,
    effectiveStatus,
    workerHeartbeat: body.worker_heartbeat,
    observations: [],
    observationTotal: 0,
    observationStatus: '',
    observationGroup: '',
    observationDataKey: null,
    observationsStale: false,
    loading: false,
    startPending: false,
    startDisabled: false,
    error: '',
    partial,
  };
  panelContext.controller = {
    subscribe: () => () => {},
    getSnapshot: () => snapshot,
  };
  return renderToStaticMarkup(React.createElement(panelContext.ValueProfileDiagnostic, {
    health: null,
    onOpenIdea: null,
    onRunChange: null,
  }));
}

function observation(id = 'idea-1', overrides = {}) {
  return {
    run_id: 'run-a', idea_id: id, source: 'live', symbol: 'GOLD', canonical_symbol: 'XAUUSD',
    timeframe: 'M15', direction: 'long', detected_at: '2026-12-01T12:00:00Z', status: 'included',
    exclusion_reason: null, profile_id: `profile-${id}`, profile: null,
    diagnostics: { zone_in_value: true, zone_poc_ahead_atr: 0.25, sweep_nearest_value_atr: 0.5,
      sweep_nearest_value_level: 'poc', stop_nearest_value_atr: 1.5, stop_nearest_value_level: 'val' },
    idea_hash: `hash-${id}`,
    outcomes: { m5: { outcome: null, result_r: null, trade: null }, limit: { outcome: 'alvo', result_r: 2, trade: { rr: 2 } } },
    ...overrides,
  };
}

function harness() {
  const requests = [], timers = [], listeners = [];
  const requester = (url, options = {}) => {
    const next = deferred();
    requests.push({ url, options, ...next });
    return next.promise;
  };
  const controller = createVpDiagnosticController(requester, {
    setTimeout(fn, delay) { const timer = { fn, delay, cleared: false }; timers.push(timer); return timer; },
    clearTimeout(timer) { if (timer) timer.cleared = true; },
  });
  controller.subscribe(() => listeners.push(controller.getSnapshot()));
  const request = fragment => {
    const found = requests.findLast(item => item.url.includes(fragment));
    assert.ok(found, `Missing request: ${fragment}; got ${requests.map(item => item.url).join(', ')}`);
    return found;
  };
  const settleReport = async (requestItem, body, observations = { items: [], total: 0, limit: 50 }) => {
    requestItem.resolve(body);
    await flush();
    if (body.run) {
      const obs = request('/observations?');
      obs.resolve(observations);
      await flush();
    }
  };
  return { controller, requests, request, timers, listeners, settleReport };
}

const progressCases = [
  ['empty', null, 'not_started', 'Não iniciado', 'Nenhuma execução. Inicie o diagnóstico para medir a value area.', 0],
  ['queued', run('q', { status: 'queued', processed: 0 }), 'queued', 'Na fila', 'Na fila — 0/10 ideias processadas (0%). O worker ainda não iniciou esta execução.', 0],
  ['running uses processed, not included', run('r', { status: 'running', processed: 4, included: 1, total: 8 }), 'running', 'Em execução', 'Em execução — 4/8 ideias processadas (50%).', 50],
  ['stalled', run('s', { status: 'running', processed: 3 }), 'stalled', 'Heartbeat expirado', 'Possivelmente paralisada — 3/10 ideias processadas (30%). O heartbeat expirou.', 30],
  ['completed with exclusions', run('c'), 'completed', 'Concluída com exclusões', 'Concluída — 10/10 ideias processadas (100%) · 2 exclusões. Conclusão: inconclusiva — evidência insuficiente nesta execução.', 100],
  ['completed with errors', run('e', { status: 'completed_with_errors', excluded: 0, failed: 1, summary: summary({ conclusion: 'no_measured_effect' }) }), 'completed_with_errors', 'Concluída com erros', 'Concluída com erros — 10/10 ideias processadas (100%) · 1 falha. Conclusão: nenhum efeito medido nesta execução; isso não prova inexistência de efeito.', 100],
  ['inconclusive', run('i', { excluded: 0 }), 'completed', 'Concluída', 'Concluída — 10/10 ideias processadas (100%). Conclusão: inconclusiva — evidência insuficiente nesta execução.', 100],
  ['no measured effect', run('n', { excluded: 0, summary: summary({ conclusion: 'no_measured_effect' }) }), 'completed', 'Concluída', 'Concluída — 10/10 ideias processadas (100%). Conclusão: nenhum efeito medido nesta execução; isso não prova inexistência de efeito.', 100],
];
for (const [name, value, effectiveStatus, label, text, percent] of progressCases) {
  test(`progressView: ${name}`, () => {
    const view = progressView(value, effectiveStatus);
    assert.equal(view.label, label);
    assert.equal(view.text, text);
    assert.equal(view.percent, percent);
    assert.equal(view.processed, value?.processed || 0);
    assert.equal(view.total, value?.total || 0);
  });
}

test('panel marks a failed partial run as failed and preserved, never still processing', () => {
  const failed = run('failed-partial', {
    status: 'failed', processed: 4, total: 10,
    summary: summary({ partial: true }), error: 'synthetic fatal error',
  });

  const html = renderPanel(failed);

  assert.match(html, /Falhou/);
  assert.match(html, /dados parciais preservados/i);
  assert.match(html, /não há conclusão final/i);
  assert.doesNotMatch(html, /dados ainda em processamento/i);
});

test('panel keeps active partial wording for a running partial run', () => {
  const active = run('active-partial', {
    status: 'running', processed: 4, total: 10,
    summary: summary({ partial: true }),
  });

  const html = renderPanel(active);

  assert.match(html, /Prévia parcial: dados ainda em processamento/i);
  assert.doesNotMatch(html, /Execução falhou: dados parciais preservados/i);
});

test('cohortRows keeps inside, complement and net delta with its CI explicit', () => {
  assert.deepEqual(cohortRows(summary(), 'live', 'limit'), [
    { key: 'inside', label: 'Dentro da value area', n: 4, decided: 4, winRate: 1, expRNet: 0.45, ci95: null },
    { key: 'outside', label: 'Fora da value area', n: 2, decided: 2, winRate: 1, expRNet: -0.05, ci95: null },
    { key: 'delta', label: 'Diferença (dentro − fora)', n: null, decided: null, winRate: null, expRNet: 0.5, ci95: [0.1, 0.9] },
  ]);
  assert.equal(cohortRows(summary({ partial: true }), 'live', 'limit')[2].ci95, null);
  assert.deepEqual(cohortRows(null, 'live', 'limit'), []);
});

test('empty report enables start, renders empty state and polls slowly', async () => {
  const h = harness();
  const loading = h.controller.load();
  assert.equal(h.requests[0].url, '/api/ict/vp/diagnostic?source=live&kind=limit');
  await h.settleReport(h.requests[0], report(null));
  await loading;
  const state = h.controller.getSnapshot();
  assert.equal(state.run, null);
  assert.equal(state.startDisabled, false);
  assert.equal(state.partial, false);
  assert.equal(progressView(state.run, state.effectiveStatus).label, 'Não iniciado');
  assert.equal(h.timers.at(-1).delay, 60000);
  h.controller.destroy();
});

test('start POST only queues while worker is offline; active queue disables another start', async () => {
  const h = harness();
  const initial = h.controller.load();
  await h.settleReport(h.requests[0], report(null, { worker_heartbeat: { status: 'stale', at: null, age_seconds: 400, max_age_seconds: 120 } }));
  await initial;
  const starting = h.controller.startRun();
  assert.equal(h.controller.getSnapshot().startPending, true);
  assert.equal(h.controller.getSnapshot().startDisabled, true);
  const post = h.request('/runs');
  assert.equal(post.options.method, 'POST');
  assert.equal(post.options.body, JSON.stringify({ days: 90, sources: ['live', 'replay'] }));
  const queued = run('queued-offline', { status: 'queued', processed: 0, included: 0, excluded: 0, total: 12, summary: null });
  post.resolve(queued);
  await flush();
  const loading = h.request('run_id=queued-offline');
  await h.settleReport(loading, report(queued, {
    effective_status: 'queued', worker_heartbeat: { status: 'stale', at: null, age_seconds: 400, max_age_seconds: 120 },
  }));
  await starting;
  const state = h.controller.getSnapshot();
  assert.equal(state.run.status, 'queued');
  assert.equal(state.effectiveStatus, 'queued');
  assert.equal(state.startPending, false);
  assert.equal(state.startDisabled, true);
  assert.equal(progressView(state.run, state.effectiveStatus).label, 'Na fila');
  assert.equal(h.timers.at(-1).delay, 5000);
  const count = h.requests.length;
  assert.equal(await h.controller.startRun(), null);
  assert.equal(h.requests.length, count);
  h.controller.destroy();
});

for (const lateFailure of [false, true]) {
  test(`overlapping loads ignore late ${lateFailure ? 'error' : 'success'} and abort the old request`, async () => {
    const h = harness();
    h.controller.load();
    const old = h.requests[0];
    const newest = h.controller.load();
    assert.equal(old.options.signal.aborted, true);
    const current = run('new');
    await h.settleReport(h.requests[1], report(current));
    await newest;
    lateFailure ? old.reject(new Error('late failure')) : old.resolve(report(run('old')));
    await flush();
    assert.equal(h.controller.getSnapshot().run.run_id, 'new');
    assert.equal(h.controller.getSnapshot().error, '');
    h.controller.destroy();
  });
}

test('run/source/kind/filter switches invalidate old observations without mixing cohorts', async () => {
  const h = harness();
  const a = run('run-a'), b = run('run-b');
  const first = h.controller.load();
  h.requests[0].resolve(report(a, { runs: [a, b] }));
  await flush();
  h.request('/observations?').resolve({ items: [observation()], total: 1, limit: 50 });
  await first;

  h.controller.load();
  const old = h.requests.at(-1);
  h.controller.selectRun('run-b');
  assert.equal(old.options.signal.aborted, true);
  assert.equal(h.controller.getSnapshot().selectedRunId, 'run-b');
  assert.deepEqual(h.controller.getSnapshot().observations, []);
  const selected = h.request('run_id=run-b');
  assert.ok(selected.url.includes('source=live&kind=limit'));
  selected.resolve(report(b, { runs: [a, b] }));
  await flush();
  const selectedObs = h.request('/observations?');
  selectedObs.resolve({ items: [observation('idea-b', { run_id: 'run-b' })], total: 1, limit: 50 });
  await flush();
  old.resolve(report(a, { runs: [a, b] }));
  await flush();
  assert.equal(h.controller.getSnapshot().run.run_id, 'run-b');
  assert.equal(h.controller.getSnapshot().observations[0].idea_id, 'idea-b');

  h.controller.selectCohort('replay', 'm5');
  const cohort = h.requests.at(-1);
  assert.ok(cohort.url.includes('run_id=run-b'));
  assert.ok(cohort.url.includes('source=replay&kind=m5'));
  cohort.resolve(report(b, { runs: [a, b], source: 'replay', kind: 'm5' }));
  await flush();
  h.request('/observations?').resolve({ items: [], total: 0, limit: 50 });
  await flush();
  assert.equal(h.controller.getSnapshot().source, 'replay');
  assert.equal(h.controller.getSnapshot().kind, 'm5');

  h.controller.selectObservations({ status: 'excluded', group: 'insufficient_coverage' });
  const filteredReport = h.requests.at(-1);
  filteredReport.resolve(report(b, { runs: [a, b], source: 'replay', kind: 'm5' }));
  await flush();
  const filtered = h.request('/observations?');
  assert.ok(filtered.url.includes('run_id=run-b'));
  assert.ok(filtered.url.includes('status=excluded'));
  assert.ok(filtered.url.includes('group=insufficient_coverage'));
  assert.ok(filtered.url.includes('limit=50'));
  filtered.resolve({ items: [observation('excluded', { status: 'excluded', exclusion_reason: 'insufficient_coverage', diagnostics: null })], total: 1, limit: 50 });
  await flush();
  assert.equal(h.controller.getSnapshot().observations[0].exclusion_reason, 'insufficient_coverage');
  h.controller.destroy();
});

test('transient report failure preserves last good data, labels partial and retry recovers', async () => {
  const h = harness();
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(run()), { items: [observation()], total: 1, limit: 50 });
  await loading;
  const good = h.controller.getSnapshot();
  const failed = h.controller.load();
  h.requests.at(-1).reject(new Error('temporary unavailable'));
  await failed;
  const retained = h.controller.getSnapshot();
  assert.equal(retained.run.run_id, good.run.run_id);
  assert.equal(retained.summary, good.summary);
  assert.equal(retained.observations, good.observations);
  assert.equal(retained.partial, true);
  assert.match(retained.error, /temporary unavailable/);

  const retry = h.controller.load();
  await h.settleReport(h.requests.at(-1), report(run('recovered')));
  await retry;
  assert.equal(h.controller.getSnapshot().run.run_id, 'recovered');
  assert.equal(h.controller.getSnapshot().error, '');
  assert.equal(h.controller.getSnapshot().partial, false);
  h.controller.destroy();
});

test('observation failure keeps the new report and prior same-run rows visibly partial', async () => {
  const h = harness();
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(run()), { items: [observation()], total: 1, limit: 50 });
  await loading;
  const rows = h.controller.getSnapshot().observations;
  const refresh = h.controller.load();
  h.requests.at(-1).resolve(report(run()));
  await flush();
  h.request('/observations?').reject(new Error('observations unavailable'));
  await refresh;
  assert.equal(h.controller.getSnapshot().observations, rows);
  assert.equal(h.controller.getSnapshot().partial, true);
  assert.match(h.controller.getSnapshot().error, /observations unavailable/);
  h.controller.destroy();
});

function assertRetainedFinalIsEffectivelyPartial(state) {
  const progress = progressView(state.run, state.effectiveStatus, state.partial);
  assert.equal(state.partial, true);
  assert.equal(state.summary.partial, false);
  assert.ok(!progress.text.includes('Conclusão:'), progress.text);
  assert.match(progress.text, /Dados preservados após falha de atualização; nenhuma conclusão final é anunciada\./);
  assert.equal(cohortRows(state.summary, state.source, state.kind, state.partial)[2].ci95, null);
}

test('retained final report after report failure shares effective partial across progress and table', async () => {
  const h = harness();
  const finalRun = run('final-report', { summary: summary({ conclusion: 'no_measured_effect' }) });
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(finalRun), { items: [observation()], total: 1, limit: 50 });
  await loading;
  assert.deepEqual(cohortRows(h.controller.getSnapshot().summary, 'live', 'limit')[2].ci95, [0.1, 0.9]);
  const failed = h.controller.load();
  h.requests.at(-1).reject(new Error('report refresh failed'));
  await failed;
  assertRetainedFinalIsEffectivelyPartial(h.controller.getSnapshot());
  h.controller.destroy();
});

test('retained final report after observation failure shares effective partial across progress and table', async () => {
  const h = harness();
  const finalRun = run('final-observation', { summary: summary({ conclusion: 'no_measured_effect' }) });
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(finalRun), { items: [observation()], total: 1, limit: 50 });
  await loading;
  const refresh = h.controller.load();
  h.requests.at(-1).resolve(report(finalRun));
  await flush();
  h.request('/observations?').reject(new Error('observation refresh failed'));
  await refresh;
  assertRetainedFinalIsEffectivelyPartial(h.controller.getSnapshot());
  h.controller.destroy();
});

for (const failureStage of ['report', 'observations']) {
  test(`filter ${failureStage} rejection restores the prior same-run filter with provenance`, async () => {
    const h = harness();
    const loading = h.controller.load();
    await h.settleReport(h.requests[0], report(run()), { items: [observation()], total: 1, limit: 50 });
    await loading;
    const goodRows = h.controller.getSnapshot().observations;
    const switching = h.controller.selectObservations({ status: 'excluded', group: 'insufficient_coverage' });
    assert.equal(h.controller.getSnapshot().observationStatus, 'excluded');
    assert.deepEqual(h.controller.getSnapshot().observations, [], 'pending target filter must not claim old-filter rows');
    if (failureStage === 'report') {
      h.requests.at(-1).reject(new Error('filter report failure'));
    } else {
      h.requests.at(-1).resolve(report(run()));
      await flush();
      h.request('/observations?').reject(new Error('filter observation failure'));
    }
    await switching;
    const retained = h.controller.getSnapshot();
    assert.equal(retained.observationStatus, '');
    assert.equal(retained.observationGroup, '');
    assert.equal(retained.observations, goodRows);
    assert.equal(retained.observationTotal, 1);
    assert.equal(retained.observationsStale, true);
    assert.equal(retained.observationDataKey, JSON.stringify(['run-a', '', '']));
    assert.match(retained.error, /filter .* failure/);
    h.controller.destroy();
  });
}

test('two consecutive pending filter changes restore the last settled same-run rows after uncached rejection', async () => {
  const h = harness();
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(run()), { items: [observation()], total: 1, limit: 50 });
  await loading;
  const goodRows = h.controller.getSnapshot().observations;

  const firstSwitch = h.controller.selectObservations({ status: 'included', group: 'inside' });
  const firstReport = h.requests.at(-1);
  assert.deepEqual(h.controller.getSnapshot().observations, [], 'first pending filter must not claim settled rows');
  const secondSwitch = h.controller.selectObservations({ status: 'excluded', group: 'insufficient_coverage' });
  const secondReport = h.requests.at(-1);
  assert.equal(firstReport.options.signal.aborted, true);
  assert.deepEqual(h.controller.getSnapshot().observations, [], 'second pending filter must not claim settled rows');
  assert.equal(h.controller.getSnapshot().observationDataKey, null);

  secondReport.resolve(report(run()));
  await flush();
  h.request('/observations?').reject(new Error('second uncached filter failure'));
  await secondSwitch;
  const retained = h.controller.getSnapshot();
  assert.equal(retained.observationStatus, '');
  assert.equal(retained.observationGroup, '');
  assert.equal(retained.observations, goodRows);
  assert.equal(retained.observationTotal, 1);
  assert.equal(retained.observationsStale, true);
  assert.equal(retained.observationDataKey, JSON.stringify(['run-a', '', '']));
  assert.match(retained.error, /second uncached filter failure/);

  firstReport.resolve(report(run()));
  await firstSwitch;
  assert.equal(h.controller.getSnapshot().observations, goodRows, 'late first filter cannot replace restored rows');
  h.controller.destroy();
});

test('stalled heartbeat uses fast polling and blocks start without rewriting queued/running state', async () => {
  const h = harness();
  const stalled = run('stalled', { status: 'running', processed: 2 });
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(stalled, { effective_status: 'stalled' }));
  await loading;
  assert.equal(h.controller.getSnapshot().run.status, 'running');
  assert.equal(h.controller.getSnapshot().effectiveStatus, 'stalled');
  assert.equal(h.controller.getSnapshot().startDisabled, true);
  assert.equal(h.timers.at(-1).delay, 5000);
  h.controller.destroy();
});

test('active poll switches to slow poll after completion', async () => {
  const h = harness();
  const loading = h.controller.load();
  await h.settleReport(h.requests[0], report(run('active', { status: 'running', processed: 2 }), { effective_status: 'running' }));
  await loading;
  const activeTimer = h.timers.at(-1);
  assert.equal(activeTimer.delay, 5000);
  activeTimer.fn();
  await h.settleReport(h.requests.at(-1), report(run('active', { status: 'completed', processed: 10 })));
  assert.equal(h.timers.at(-1).delay, 60000);
  h.controller.destroy();
});

test('selecting a run invalidates a pending start and ignores its late result', async () => {
  const h = harness();
  const initial = h.controller.load();
  const old = run('old');
  await h.settleReport(h.requests[0], report(old));
  await initial;
  h.controller.startRun();
  const post = h.request('/runs');
  h.controller.selectRun('old');
  assert.equal(post.options.signal.aborted, true);
  assert.equal(h.controller.getSnapshot().startPending, false);
  post.resolve(run('late-queue', { status: 'queued' }));
  await flush();
  assert.equal(h.controller.getSnapshot().selectedRunId, 'old');
  assert.equal(h.controller.getSnapshot().startPending, false);
  h.controller.destroy();
});

test('destroy aborts and clears timers; late success/error and retry cannot publish', async () => {
  const h = harness();
  const loading = h.controller.load();
  const request = h.requests[0];
  h.controller.destroy();
  assert.equal(request.options.signal.aborted, true);
  const before = h.controller.getSnapshot();
  const notifications = h.listeners.length;
  request.resolve(report(run('late')));
  await flush();
  request.reject(new Error('late error'));
  await flush();
  await loading;
  assert.equal(h.controller.getSnapshot(), before);
  assert.equal(h.listeners.length, notifications);
  assert.equal(await h.controller.load(), null);
  assert.equal(await h.controller.startRun(), null);
  assert.equal(h.requests.length, 1);
});
