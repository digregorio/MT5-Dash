import test from 'node:test';
import assert from 'node:assert/strict';
import { toFiniteOrNull, toPoints } from '../src/profitPoints.js';

test('toFiniteOrNull keeps real zeros and drops missing/non-finite', () => {
  assert.equal(toFiniteOrNull(0), 0);
  assert.equal(toFiniteOrNull('2.5'), 2.5);
  assert.equal(toFiniteOrNull(null), null);
  assert.equal(toFiniteOrNull(undefined), null);
  assert.equal(toFiniteOrNull(''), null);
  assert.equal(toFiniteOrNull(NaN), null);
  assert.equal(toFiniteOrNull(Infinity), null);
  assert.equal(toFiniteOrNull('abc'), null);
});

test('toPoints never mixes series and reads oldest to newest', () => {
  const readings = [
    { timestamp: '2026-03-02T10:00:03', equity: 0, profit: 5 },
    { timestamp: '2026-03-02T10:00:02', equity: null, profit: 5 },
    { timestamp: '2026-03-02T10:00:01', equity: 1000, profit: 5 },
    { timestamp: '2026-03-02T10:00:00', equity: null, profit: null },
  ];
  assert.deepEqual(toPoints(readings, 'equity'), [
    { value: 1000, time: '2026-03-02T10:00:01' },
    { value: 0, time: '2026-03-02T10:00:03' },
  ]);
  // Legacy `at` timestamps keep working.
  assert.deepEqual(toPoints([{ at: '2026-03-02T10:00:00', profit: -3 }], 'profit'), [
    { value: -3, time: '2026-03-02T10:00:00' },
  ]);
  // Spool-replayed rows arrive with newer ids out of time order: toPoints
  // must sort by timestamp, not trust input order.
  const shuffled = [
    { timestamp: '2026-03-02T10:00:02', equity: 102 },
    { timestamp: '2026-03-02T10:00:00', equity: 100 },
    { timestamp: '2026-03-02T10:00:01', equity: 101 },
  ];
  assert.deepEqual(toPoints(shuffled, 'equity').map(p => p.value), [100, 101, 102]);
});
