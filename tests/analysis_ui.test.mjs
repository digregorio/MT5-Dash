import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { transformWithOxc } from 'vite';
import * as periods from '../src/pages/analysisPeriods.js';

const source = fs.readFileSync('src/pages/Analysis.jsx', 'utf8');
const lib = fs.readFileSync('src/lib.jsx', 'utf8');
const shared = (await transformWithOxc(lib.replace(/^import .*;$/mg, '').replace(/export /g, ''), 'lib.jsx', { jsx: { runtime: 'classic' } })).code;
const code = (await transformWithOxc(source.replace(/^import .*;$/mg, '').replace('export default function Analysis', 'function Analysis'), 'Analysis.jsx', { jsx: { runtime: 'classic' } })).code;
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };
const same = (a, b) => a && a.length === b.length && b.every((v, i) => Object.is(a[i], v));

// Real component and event handlers; fake only hook scheduling, clock and HTTP.
function harness() {
  const slots = [], effects = [], timers = new Map(), requests = [];
  let index = 0, timerId = 0;
  const context = {
    React, ...periods, AbortController,
    window: { confirm: () => true },
    Date: class extends Date { constructor(...args) { super(...(args.length ? args : [2026, 11, 5, 12])); } },
    useState(initial) {
      const i = index++;
      if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial;
      return [slots[i], value => { slots[i] = typeof value === 'function' ? value(slots[i]) : value; }];
    },
    useRef(initial) { const i = index++; return slots[i] ??= { current: initial }; },
    useMemo(fn, deps) {
      const i = index++;
      if (!same(slots[i]?.deps, deps)) slots[i] = { deps, value: fn() };
      return slots[i].value;
    },
    useCallback(fn, deps) { return context.useMemo(() => fn, deps); },
    useEffect(fn, deps) {
      const i = index++;
      if (!same(slots[i]?.deps, deps)) {
        slots[i]?.cleanup?.(); slots[i] = { deps };
        effects.push(() => { slots[i].cleanup = fn(); });
      }
    },
    setTimeout(fn) { timers.set(++timerId, fn); return timerId; },
    clearTimeout(id) { timers.delete(id); },
    fetch(url, options) { return new Promise((resolve, reject) => requests.push({ url, options, resolve: body => resolve({ ok: true, json: async () => body }), reject })); },
  };
  // Use fixed local clock also inside the imported date helper's default argument.
  context.periodDates = (key, now = new context.Date()) => periods.periodDates(key, now);
  const render = vm.runInNewContext(`${shared}\n${code}\n(props) => Analysis(props)`, context);
  return {
    requests,
    render() { index = 0; const tree = render({ health: { commands_enabled: true }, busy: false }); while (effects.length) effects.shift()(); return tree; },
    tick() { const queued = [...timers.values()]; timers.clear(); queued.forEach(fn => fn()); },
    unmount() { slots.forEach(slot => slot?.cleanup?.()); },
    finishBatch(start, report = { status: 'empty', coverage: {}, summary: {} }, items = []) {
      requests.slice(start, start + 4).forEach(req => req.resolve(req.url.includes('/filters') ? { accounts: [] } : req.url.includes('/periods') ? {} : req.url.includes('/trade-history?') ? { items } : report));
    },
  };
}

function nodes(tree) {
  if (!tree || typeof tree !== 'object') return [];
  if (Array.isArray(tree)) return tree.flatMap(nodes);
  return [tree, ...nodes(tree.props?.children), ...nodes(tree.props?.action)];
}
const button = (tree, label) => nodes(tree).find(n => n.type === 'button' && n.props.children === label);
const periodSelect = tree => nodes(tree).find(n => n.type === 'select' && n.props['aria-label'] === 'Período do gráfico');
const dates = tree => nodes(tree).filter(n => n.type === 'input' && n.props.type === 'date');
const change = (node, value) => { assert.ok(node, 'interactive control exists'); node.props.onChange({ target: { value } }); };
const query = request => new URL(request.url, 'http://local').searchParams;
const contains = (tree, text) => nodes(tree).some(n => [n.props?.children, n.props?.title].flat(Infinity).some(value => typeof value === 'string' && value.includes(text)));

test('default queries use inclusive last 30 days and both consumers share every shortcut', () => {
  const h = harness(); let tree = h.render(); h.tick();
  for (const r of [h.requests[1], h.requests[2]]) {
    assert.equal(query(r).get('date_from'), '2026-11-06'); assert.equal(query(r).get('date_to'), '2026-12-05');
  }
  change(nodes(tree).find(n => n.type === 'select' && n.props.value === ''), 'demo');
  tree = h.render();
  for (const [label, start] of [['Últimos 7 dias', '2026-11-29'], ['10 dias', '2026-11-26'], ['30 dias', '2026-11-06'], ['Mês atual', '2026-12-01']]) {
    button(tree, label).props.onClick(); tree = h.render(); h.tick();
    for (const r of h.requests.slice(-3, -1)) {
      assert.equal(query(r).get('date_from'), start); assert.equal(query(r).get('broker'), 'demo');
    }
    assert.equal(button(tree, label).props['aria-pressed'], true);
  }
});

test('chart selector shares filters, manual dates activate custom and invalid range is not fetched', () => {
  const h = harness(); let tree = h.render(); h.tick();
  change(periodSelect(tree), 'month'); tree = h.render(); h.tick();
  assert.equal(dates(tree)[0].props.value, '2026-12-01');
  change(dates(tree)[0], '2026-12-06'); tree = h.render();
  assert.equal(periodSelect(tree).props.value, 'custom');
  assert.ok(contains(tree, 'data inicial')); const count = h.requests.length; h.tick();
  assert.equal(h.requests.length, count);
  change(dates(tree)[1], '2026-12-07'); h.render(); h.tick();
  assert.equal(query(h.requests.at(-3)).get('date_to'), '2026-12-07');
});

test('empty and mixed currency states retain the chart selector without a consolidated curve', async () => {
  for (const status of ['empty', 'mixed_currency']) {
    const h = harness(); h.render(); h.tick();
    h.finishBatch(0, { status, coverage: { currencies: ['USD', 'BRL'], duplicates_removed: 0 }, summary: { trades: 2 }, by_currency: [] });
    await flush(); const tree = h.render();
    assert.ok(periodSelect(tree));
    assert.equal(nodes(tree).some(n => n.type?.name === 'EquityLine'), false);
  }
});

for (const fail of [false, true]) {
  test(`late ${fail ? 'failure' : 'success'} cannot overwrite new selection or finish its loading`, async () => {
    const h = harness(); let tree = h.render(); h.tick();
    button(tree, 'Últimos 7 dias').props.onClick(); tree = h.render(); h.tick();
    fail ? h.requests[1].reject(new Error('old error')) : h.finishBatch(0);
    await flush(); tree = h.render();
    assert.equal(contains(tree, 'old error'), false);
    assert.ok(nodes(tree).some(n => n.props?.role === 'status' && String(n.props.children).includes('Carregando')));
    h.finishBatch(4); await flush(); tree = h.render();
    assert.equal(contains(tree, 'Carregando'), false);
  });
}

test('manual refresh wins over older automatic fetch and cancels pending automatic timer', async () => {
  const h = harness(); let tree = h.render();
  button(tree, 'Atualizar').props.onClick(); h.tick();
  assert.equal(h.requests.length, 4, 'pending debounce does not replace manual request');
  h.finishBatch(0); await flush(); tree = h.render();
  button(tree, 'Atualizar').props.onClick(); button(tree, 'Atualizar').props.onClick();
  h.finishBatch(8); await flush();
  h.requests[5].reject(new Error('outdated refresh')); await flush(); tree = h.render();
  assert.equal(contains(tree, 'outdated refresh'), false);
  h.unmount();
});

test('changing dates hides old result immediately and failures do not relabel old trades', async () => {
  const h = harness(); h.render(); h.tick();
  h.finishBatch(0, undefined, [{ exit_time: '2026-12-01', broker_symbol: 'OLD_SYMBOL', account: {}, outcome: 'WIN' }]);
  await flush(); let tree = h.render();
  assert.ok(contains(tree, 'Trades históricos (1'));
  button(tree, '10 dias').props.onClick(); tree = h.render();
  assert.ok(contains(tree, 'Trades históricos (0'));
  h.tick(); h.requests[5].reject(new Error('current failure')); await flush(); tree = h.render();
  assert.ok(contains(tree, 'current failure'));
  assert.ok(contains(tree, 'Trades históricos (0'));
});

test('ready result highlights API net profit and has one period-bound curve before diagnostics', async () => {
  const h = harness(); h.render(); h.tick();
  const curve = [{ time: '2026-11-06T12:00:00', cumulative_profit: 120, drawdown: 0 }, { time: '2026-12-05T12:00:00', cumulative_profit: 80, drawdown: -40 }];
  const report = {
    status: 'ready', summary: { trades: 2, net_profit: 80 },
    coverage: { currency: 'USD', accounts: [], brokers: [], assets: [], multi_account_assets: [] },
    equity_curve: curve, edge_candidates: [], loss_clusters: [], by_asset: [], by_session: [], by_broker_symbol: [],
  };
  h.finishBatch(0, report); await flush(); const tree = h.render();
  const all = nodes(tree), chart = all.filter(n => n.type?.name === 'EquityLine');
  assert.equal(chart.length, 1);
  assert.equal(chart[0].props.dateFrom, '2026-11-06');
  assert.equal(chart[0].props.dateTo, '2026-12-05');
  assert.deepEqual(chart[0].props.points, curve);
  const panel = all.find(n => n.props?.title === 'Evolução do resultado no período');
  assert.ok(contains(panel, 'Resultado líquido'));
  assert.ok(contains(panel, '80,00'));
  assert.ok(contains(panel, '06/11/2026'));
  assert.ok(contains(panel, '05/12/2026'));
  assert.ok(contains(panel, 'Resultado dos trades fechados; não representa o saldo da conta.'));
  assert.ok(all.indexOf(chart[0]) < all.findIndex(n => n.props?.title === 'Resumo do recorte (filtros aplicados)'));
});

test('sync completion refreshes the latest period after filters change while the worker is running', async () => {
  const h = harness(); h.render(); h.tick(); h.finishBatch(0); await flush();
  let tree = h.render();
  const syncDone = button(tree, 'Sincronizar histórico MT5').props.onClick();
  assert.equal(h.requests[4].options.method, 'POST');
  h.requests[4].resolve({ job_id: 'sync-job-123' }); await flush();
  h.render(); h.tick(); await flush();
  assert.equal(h.requests[5].url, '/api/trade-history/sync/sync-job-123');

  tree = h.render(); button(tree, 'Últimos 7 dias').props.onClick();
  h.render(); h.tick(); h.finishBatch(6); await flush(); tree = h.render();
  assert.equal(contains(tree, 'Carregando'), false, 'new selection finished before sync');

  h.requests[5].resolve({ status: 'completed', result: { trades_imported: 2, deals_seen: 2 } });
  await flush(); tree = h.render();
  assert.equal(h.requests.length, 14, 'worker completion must refresh current selection');
  for (const req of [h.requests[11], h.requests[12]]) {
    assert.equal(query(req).get('date_from'), '2026-11-29');
    assert.equal(query(req).get('date_to'), '2026-12-05');
  }
  assert.ok(contains(tree, 'Carregando análise'));
  h.finishBatch(10, undefined, [{ exit_time: '2026-12-01', broker_symbol: 'NEW_SYMBOL', account: {}, outcome: 'WIN' }]);
  await syncDone; await flush(); tree = h.render();
  assert.ok(contains(tree, 'Histórico sincronizado: 2 trades'));
  const table = nodes(tree).find(n => n.type?.name === 'Table' && n.props.h[0] === 'Saída');
  assert.equal(table.props.r[0][2], 'NEW_SYMBOL', 'post-sync response is published for latest selection');
  assert.equal(contains(tree, 'Carregando'), false);
  h.unmount();
});
