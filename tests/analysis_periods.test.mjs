import test from 'node:test';
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { periodDates, validDateRange } from '../src/pages/analysisPeriods.js';

test('recent windows include today and cross calendar boundaries', () => {
  const now = new Date(2026, 11, 5, 0, 5);
  for (const [key, start] of [['7d', '2026-11-29'], ['10d', '2026-11-26'], ['30d', '2026-11-06'], ['month', '2026-12-01']]) {
    assert.deepEqual(periodDates(key, now), { date_from: start, date_to: '2026-12-05' });
  }
  assert.deepEqual(periodDates('7d', new Date(2026, 0, 1, 23, 55)), { date_from: '2025-12-26', date_to: '2026-01-01' });
  assert.deepEqual(periodDates('7d', new Date(2024, 2, 1)), { date_from: '2024-02-24', date_to: '2024-03-01' });
  assert.deepEqual(periodDates('month', new Date(2026, 0, 1)), { date_from: '2026-01-01', date_to: '2026-01-01' });
});

test('local dates survive DST and UTC day differences', () => {
  const source = `import {periodDates} from './src/pages/analysisPeriods.js';
    console.log(JSON.stringify([
      periodDates('7d', new Date(2026, 2, 9, 0, 5)),
      periodDates('7d', new Date(2026, 10, 2, 23, 55))
    ]));`;
  const result = execFileSync(process.execPath, ['--input-type=module', '-e', source], { env: { ...process.env, TZ: 'America/New_York' }, encoding: 'utf8' });
  assert.deepEqual(JSON.parse(result), [
    { date_from: '2026-03-03', date_to: '2026-03-09' },
    { date_from: '2026-10-27', date_to: '2026-11-02' },
  ]);
});

test('date validation accepts open intervals but rejects inversions', () => {
  assert.equal(validDateRange('2026-12-05', '2026-12-04'), false);
  assert.equal(validDateRange('2026-12-05', '2026-12-05'), true);
  assert.equal(validDateRange('', '2026-12-05'), true);
  assert.equal(validDateRange('2026-12-05', ''), true);
  assert.equal(validDateRange('', ''), true);
});
