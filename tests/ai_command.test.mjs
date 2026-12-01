import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { transformWithOxc } from 'vite';

const page = fs.readFileSync('src/pages/AiCommand.jsx', 'utf8');
const lib = fs.readFileSync('src/lib.jsx', 'utf8');
async function render(data, error = '') {
  const shared = (await transformWithOxc(lib.replace(/^import .*;$/mg, '').replace(/export /g, ''), 'lib.jsx', { jsx: { runtime: 'classic' } })).code;
  const source = page.replace(/^import .*;$/mg, '').replace('export default function AiCommand', 'function AiCommand');
  const code = (await transformWithOxc(source, 'AiCommand.jsx', { jsx: { runtime: 'classic' } })).code;
  let slot = 0;
  const element = vm.runInNewContext(`${shared}\n${code}\nAiCommand()`, {
    React, useState: () => [slot++ === 0 ? data : error, () => {}], useEffect() {},
  });
  return renderToStaticMarkup(element);
}

test('unknown context and sample never render a healthy operational signal', async () => {
  const html = await render({ reviewer: {}, models: [], budget: {}, gate: {} });
  assert.match(html, /[Cc]ontexto/);
  assert.match(html, /desconhecido|indisponível/);
  assert.doesNotMatch(html, /breakers fechados|decidir o vencedor|vencedor:|🟢/);
});

test('units distinguish UTC attempts, reviews, unique ideas and Drex pairing', async () => {
  const html = await render({ reviewer: {}, budget: { client_calls_today: 3, daily_limit: 15000 },
    models: [{ model: 'drex-max-finance', operate: {}, health: 'sem amostra' }],
    context: { usable: false, reason: 'missing' }, gate: { labelled_total: 2, min_labelled: 100 },
    promotion: { groups: [{ model: 'drex-max-finance', pairing: 'not_applicable', reasons: [] }] } });
  assert.match(html, /UTC/);
  assert.match(html, /tentativas/);
  assert.match(html, /ideias únicas/);
  assert.match(html, /Drex/);
  assert.match(html, /não aplicável/);
  assert.doesNotMatch(html, /Kimi|StepFun/);
});

test('refresh failure retains the last command centre with a visible stale warning', async () => {
  const html = await render({ reviewer: {}, models: [{ model: 'minimaxai/minimax-m3.1-flash', operate: {} }] }, 'offline');
  assert.match(html, /MiniMax/);
  assert.match(html, /offline/);
  assert.match(html, /desatualizad|atualização/i);
});

test('success denominators are reviews, never transport retries', async () => {
  const html = await render({ reviewer: {}, current_tech: [{ model: 'drex-max-finance', status: 'operando',
    valid_24h: 2, reviews_24h: 4, attempts_24h: 9, success_rate: .5 }],
    tech_ranking: [{ model: 'drex-max-finance', valid: 2, review_total: 4, attempts: 9, success_rate: .5 }] });
  assert.match(html, /2\/4/);
  assert.doesNotMatch(html, /2\/9/);
});

test('latest overlapping poll wins; cleanup ignores late responses', async () => {
  const effects = [], timers = [], requests = [], states = [];
  vm.runInNewContext(page.slice(page.indexOf('  const [data,'), page.indexOf('  if (error')), {
    useState(initial) { const i = states.length; states.push([]); return [initial, v => states[i].push(v)]; },
    useEffect(f) { effects.push(f); },
    api() { return new Promise((resolve, reject) => requests.push({ resolve, reject })); },
    setInterval(f) { timers.push(f); return 1; }, clearInterval() {},
  });
  const cleanup = effects[0]();
  timers[0]();
  requests[1].resolve({ version: 2 });
  await Promise.resolve(); await Promise.resolve();
  requests[0].resolve({ version: 1 });
  await Promise.resolve(); await Promise.resolve();
  assert.equal(states[0].at(-1).version, 2);
  timers[0](); cleanup();
  requests[2].resolve({ version: 3 });
  await Promise.resolve(); await Promise.resolve();
  assert.equal(states[0].at(-1).version, 2);
});
