import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { transformWithOxc } from 'vite';
import { cohortRows, createVpDiagnosticController, progressView } from '../src/ict/vpDiagnostic.js';

const read = path => fs.readFileSync(path, 'utf8').replace(/\r\n/g, '\n');

test('Value Profile has a dedicated tab and render branch', () => {
  const source = read('src/main.jsx');
  assert.match(source, /vp:\s*\{\s*label:\s*'Value Profile'/);
  assert.match(source, /case 'vp':\s*return\s*<ValueProfile\b/);
});

test('Alerts ICT no longer renders ValueProfileDiagnostic and restores its run from the session helper', () => {
  const source = read('src/pages/IctAlerts.jsx');
  assert.doesNotMatch(source, /ValueProfileDiagnostic/);
  assert.match(source, /import\s*\{\s*loadVpRunId\s*\}\s*from\s*'\.\.\/ict\/vpRunSession\.js'/);
  assert.match(source, /useState\(loadVpRunId\)/);
});

test('VP run session is null-safe and round-trips the selected run under ict_vp_run_id', async t => {
  const path = 'src/ict/vpRunSession.js';
  assert.ok(fs.existsSync(path), `${path} must provide the VP session helpers`);
  const { loadVpRunId, saveVpRunId } = await import(`../${path}`);
  const originalWindow = globalThis.window;
  t.after(() => {
    if (originalWindow === undefined) delete globalThis.window;
    else globalThis.window = originalWindow;
  });

  delete globalThis.window;
  assert.equal(loadVpRunId(), null);
  assert.doesNotThrow(() => saveVpRunId('run-without-storage'));

  const values = new Map();
  globalThis.window = {
    sessionStorage: {
      getItem: key => values.has(key) ? values.get(key) : null,
      setItem: (key, value) => values.set(key, String(value)),
      removeItem: key => values.delete(key),
    },
  };
  assert.equal(loadVpRunId(), null);
  saveVpRunId('run / A');
  assert.equal(values.get('ict_vp_run_id'), 'run / A');
  assert.equal(loadVpRunId(), 'run / A');
  saveVpRunId(null);
  assert.equal(loadVpRunId(), null);
});

test('observation navigation opens the encoded ICT idea hash and keeps saveVpRunId as the run callback', async () => {
  const path = 'src/pages/ValueProfile.jsx';
  assert.ok(fs.existsSync(path), `${path} must provide the dedicated VP page`);
  const source = read(path)
    .replace(/^import .*;\r?\n/gm, '')
    .replace('export default function ValueProfile', 'function ValueProfile');
  const { code } = await transformWithOxc(`${source}\nglobalThis.ValueProfile = ValueProfile;`, 'value-profile-page.jsx', {
    jsx: { runtime: 'classic' },
  });
  const saveVpRunId = () => {};
  const loadVpRunId = () => 'run-older';
  const ValueProfileDiagnostic = () => null;
  const window = { location: { hash: '#vp' } };
  const context = vm.createContext({ React, ValueProfileDiagnostic, loadVpRunId, saveVpRunId, window });
  vm.runInContext(code, context);

  const page = context.ValueProfile({});
  assert.equal(page.type, ValueProfileDiagnostic);
  assert.equal(page.props.initialRunId, 'run-older');
  assert.equal(page.props.onRunChange, saveVpRunId);
  page.props.onOpenIdea('desk/A #1');
  assert.equal(window.location.hash, '#ict/desk%2FA%20%231');
});

test('diagnostic mount restores the saved run before its initial load and persistence callback', async () => {
  const source = read('src/ict/ValueProfileDiagnostic.jsx')
    .replace(/^import .*;\r?\n/gm, '')
    .replace('export default function ValueProfileDiagnostic', 'function ValueProfileDiagnostic');
  const { code } = await transformWithOxc(`${source}\nglobalThis.ValueProfileDiagnostic = ValueProfileDiagnostic;`, 'value-profile-restore.jsx', {
    jsx: { runtime: 'classic' },
  });
  const effects = [], requests = [], persisted = [];
  const context = vm.createContext({
    React,
    useEffect(fn) { effects.push(fn); },
    useState(initial) { return [typeof initial === 'function' ? initial() : initial, () => {}]; },
    useSyncExternalStore(_subscribe, getSnapshot) { return getSnapshot(); },
    api(url) { requests.push(url); return new Promise(() => {}); },
    createVpDiagnosticController,
    cohortRows, progressView,
    local: value => value || '—', pct: value => String(value ?? '—'), r: value => String(value ?? '—'),
    Panel: () => null,
    Badge: () => null,
    Table: () => null,
  });
  vm.runInContext(code, context);

  context.ValueProfileDiagnostic({
    health: null,
    initialRunId: 'run-older',
    onRunChange: runId => persisted.push(runId),
  });
  assert.equal(effects.length, 2);
  const cleanup = effects[0]();
  effects[1]();
  cleanup();

  assert.deepEqual(persisted, ['run-older'], 'The first persistence callback must not erase the restored run');
  assert.ok(requests[0].includes('run_id=run-older'), 'The initial diagnostic load must request the restored run');
});

test('VP keeps the primary workflow visible and starts secondary and history details closed', async () => {
  const source = read('src/ict/ValueProfileDiagnostic.jsx')
    .replace(/^import .*;\r?\n/gm, '')
    .replace('export default function ValueProfileDiagnostic', 'function ValueProfileDiagnostic');
  const { code } = await transformWithOxc(`${source}\nglobalThis.ValueProfileDiagnostic = ValueProfileDiagnostic;`, 'value-profile-structure.jsx', {
    jsx: { runtime: 'classic' },
  });
  const current = {
    run_id: 'run-current', status: 'completed', processed: 10, total: 10,
    included: 8, excluded: 2, failed: 0, heartbeat_at: '2026-12-01T10:05:00Z', summary: null,
  };
  const snapshot = {
    selectedRunId: current.run_id, source: 'live', kind: 'limit', run: current,
    runs: [current, { run_id: 'run-previous', status: 'failed' }], summary: null,
    roadmap: { phase_a: { status: 'completed' } }, effectiveStatus: 'completed',
    workerHeartbeat: { status: 'fresh' }, observations: [], observationTotal: 7,
    observationStatus: '', observationGroup: '', observationsStale: false,
    loading: false, startPending: false, startDisabled: false, error: '', partial: false,
  };
  const context = vm.createContext({
    React,
    useEffect() {},
    useState() { return [context.controller, () => {}]; },
    useSyncExternalStore(_subscribe, getSnapshot) { return getSnapshot(); },
    api() { throw new Error('render must not call the API'); },
    createVpDiagnosticController() { return context.controller; },
    cohortRows, progressView,
    local: value => value || '—', pct: value => String(value ?? '—'), r: value => String(value ?? '—'),
    Panel: ({ title, action, children, className }) => React.createElement('section', { className },
      React.createElement('h1', null, title), action, children),
    Badge: ({ children }) => React.createElement('span', null, children),
    Table: ({ empty }) => React.createElement('div', { className: 'table' }, empty || ''),
  });
  context.controller = { subscribe: () => () => {}, getSnapshot: () => snapshot };
  vm.runInContext(code, context);

  const html = renderToStaticMarkup(React.createElement(context.ValueProfileDiagnostic, {
    health: { worker_heartbeat: { status: 'fresh' } },
  }));
  const firstDetails = html.indexOf('<details');
  const mainFlow = firstDetails >= 0 ? html.slice(0, firstDetails) : html;
  for (const landmark of [
    'aria-label="Execução e progresso"', 'class="vp-counts"',
    'aria-label="Seleção de execução e coorte"', 'aria-label="Execução do diagnóstico"',
    'aria-label="Fonte da coorte"', 'aria-label="Braço da coorte"',
    'aria-label="Comparação primária dentro e fora da value area"',
    'aria-label="Conclusão e continuações"',
  ]) assert.ok(mainFlow.includes(landmark), `Primary workflow must stay outside details: ${landmark}`);

  const details = [...html.matchAll(/<details\b([^>]*)>([\s\S]*?)<\/details>/g)];
  assert.equal(details.length, 3, 'Observations, secondary diagnostics and history need native details');
  for (const [, attributes] of details) assert.doesNotMatch(attributes, /\bopen(?:=|\s|$)/, 'Secondary details start closed');
  assert.match(details[0][2], /<summary>Observações e exclusões/);
  assert.match(details[0][2], /7 no filtro/);
  assert.ok(details[0][2].includes('vp-exclusions') && details[0][2].includes('aria-label="Filtrar observações"'));
  assert.match(details[1][2], /<summary>Diagnósticos secundários/);
  assert.ok(details[1][2].includes('POC em relação ao alvo') && details[1][2].includes('Nível mais próximo do sweep'));
  assert.match(details[2][2], /<summary>Execuções anteriores e continuações/);
  assert.ok(details[2][2].includes('run-previous') && details[2][2].includes('Fase B') && details[2][2].includes('Fase C'));
});
