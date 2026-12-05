import test from 'node:test';
import assert from 'node:assert/strict';
import { operations, buildPayload, jobState, isActive, researchError, loadResearch, requestWithDeadline } from './research.js';

test('only six offline operations are exposed; stale fields never enter requests', () => {
  assert.deepEqual(Object.keys(operations), ['g5-prepare', 'acquire-plan', 'audit', 'freeze', 'run', 'report']);
  const catalog = { configs: ['configs/run.toml'], datasets: ['datasets/a'], bundles: ['results/a'] };
  assert.deepEqual(buildPayload('run', { config: 'configs/run.toml', dataset: 'datasets/a', bundle: 'results/a' }, catalog),
    { operation: 'run', config: 'configs/run.toml', dataset: 'datasets/a' });
  assert.deepEqual(buildPayload('report', { config: 'stale', bundle: 'results/a' }, catalog),
    { operation: 'report', bundle: 'results/a' });
});

test('missing, arbitrary, and disappeared selections cannot be submitted', () => {
  for (const [operation, values] of [['acquire', {}], ['run', {}], ['run', { config: '../secret', dataset: 'a' }]]) {
    assert.throws(() => buildPayload(operation, values, { configs: [], datasets: [] }));
  }
});

test('technical completion, partial and blocked states are not statistical approval', () => {
  assert.deepEqual(jobState('succeeded'), { label: 'Concluída (técnica)', tone: 'ok' });
  assert.deepEqual(jobState('partial'), { label: 'Parcial — diagnóstico', tone: 'warn' });
  assert.deepEqual(jobState('failed'), { label: 'Falhou / bloqueada', tone: 'bad' });
  assert.equal(isActive({ state: 'running' }), true);
  assert.equal(isActive({ state: 'queued' }), true);
  assert.equal(isActive({ state: 'partial' }), false);
  assert.equal(jobState('future').tone, 'muted');
});

test('safe actionable errors explain authentication, contention and unconfirmed submission', () => {
  assert.match(researchError({ status: 401 }), /autenticação/i);
  assert.match(researchError({ status: 409 }), /tarefa/i);
  assert.match(researchError(new Error('server secret')), /API/i);
  assert.doesNotMatch(researchError(new Error('server secret')), /secret/);
});

test('refresh loads real task detail with cancellation, not fabricated progress', async () => {
  const signal = new AbortController().signal;
  const calls = [];
  const request = async (path, options) => {
    calls.push([path, options.signal]);
    if (path.endsWith('/catalog')) return { configs: [] };
    if (path.endsWith('/jobs')) return { items: [{ id: 'a b', state: 'running' }] };
    return { id: 'a b', state: 'running', result: null };
  };
  const data = await loadResearch(request, '', signal);
  assert.equal(data.selected.id, 'a b');
  assert.deepEqual(calls.map(c => c[0]), ['/api/research/catalog', '/api/research/jobs', '/api/research/jobs/a%20b']);
  assert.ok(calls.every(c => c[1] === signal));
  await assert.rejects(() => loadResearch(async () => { throw Error('offline'); }, '', signal), /offline/);
});

test('hanging read or POST is aborted at deadline without automatic retry', async () => {
  for (const method of ['GET', 'POST']) {
    let calls = 0;
    let signal;
    const request = (_path, options) => {
      calls++;
      signal = options.signal;
      return new Promise((_resolve, reject) => {
        signal.addEventListener('abort', () => reject(signal.reason), { once: true });
      });
    };
    await assert.rejects(requestWithDeadline(request, '/api/research/jobs', { method }, 5), { name: 'TimeoutError' });
    assert.equal(signal.aborted, true);
    assert.equal(calls, 1);
  }
});

test('deadline wrapper respects unmount/manual cancellation and allows the next read', async () => {
  const controller = new AbortController();
  let signal;
  const pending = requestWithDeadline((_path, options) => {
    signal = options.signal;
    return new Promise(() => {});
  }, '/api/research/jobs', { signal: controller.signal });
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
  assert.equal(signal.aborted, true);
  await assert.rejects(requestWithDeadline(() => { throw Error('must not start'); }, '/api/research/jobs', { signal: controller.signal }), { name: 'AbortError' });
  assert.deepEqual(await requestWithDeadline(async () => ({ items: [] }), '/api/research/jobs'), { items: [] });
});
