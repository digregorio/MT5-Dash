import test from 'node:test';
import assert from 'node:assert/strict';

import { compareRuns, diffRows, fmtRate, fmtNum, runLabel } from '../src/backtestCompare.js';

const run = (over = {}) => ({
  run_id: 'abc12345ffff', strategy: 'DST', symbol: 'EURUSD', timeframe: 'M15',
  unit: 'R', input_hash: 'h1',
  canonical_stats: { closed_trades: 10, win_rate: 0.5, profit_factor: 2, total_r: 5 },
  ...over,
});

test('formats rates as fractions to percent and keeps nulls as dash', () => {
  assert.equal(fmtRate(0.5), '50.0%');
  assert.equal(fmtRate(null), '—');
  assert.equal(fmtNum(2.345, 2), (2.345).toLocaleString('pt-BR', { maximumFractionDigits: 2 }));
});

test('compares canonical stats and computes deltas', () => {
  const a = run();
  const b = run({ canonical_stats: { closed_trades: 12, win_rate: 0.25, profit_factor: 1, total_r: 1 } });
  const cmp = compareRuns(a, b);
  assert.equal(cmp.comparable, true);
  assert.equal(cmp.sameWindow, true);
  const win = cmp.rows.find((r) => r.key === 'win_rate');
  assert.equal(win.delta, -0.25);
  assert.equal(diffRows(cmp).length > 0, true);
});

test('refuses comparison when units differ', () => {
  const cmp = compareRuns(run(), run({ unit: 'USD' }));
  assert.equal(cmp.comparable, false);
  assert.deepEqual(diffRows(cmp), []);
});

test('window equivalence requires the same snapshot hash', () => {
  assert.equal(compareRuns(run(), run({ input_hash: 'h2' })).sameWindow, false);
});

test('labels runs with strategy, symbol, timeframe and short id', () => {
  assert.equal(runLabel(run()), 'DST · EURUSD · M15 · abc12345');
});