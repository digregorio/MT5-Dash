import test from 'node:test';
import assert from 'node:assert/strict';
import { serverToEpoch } from '../src/ict/format.js';
import { DEFAULT_LAYERS, LAYER_LABELS } from '../src/ict/layers.js';
import { valueProfileShapes } from '../src/ict/vpChart.js';

const EMPTY = { bands: [], lines: [], prices: [], note: '' };

function profile(overrides = {}) {
  return {
    schema_version: 1,
    algorithm_version: 'range_uniform_v1',
    session_start_utc: '2026-11-30T22:00:00Z',
    session_end_utc: '2026-12-01T21:00:00Z',
    valid_from_utc: '2026-12-01T21:00:00Z',
    valid_until_utc: '2026-12-02T22:00:00Z',
    timeframe: 'M15',
    price_step: 1,
    expected_bars: 96,
    observed_bars: 96,
    coverage: 1,
    total_volume: 960,
    poc: 100.5,
    vah: 102,
    val: 99,
    bins: [{ index: 100, low: 100, high: 101, price: 100.5, volume: 960, in_value: true }],
    run_id: 'run-a',
    run_status: 'completed',
    partial: false,
    diagnostics: { zone_in_value: true },
    ...overrides,
  };
}

test('valueProfile layer is labelled and opt-in', () => {
  assert.equal(LAYER_LABELS.valueProfile, 'VP anterior');
  assert.equal(DEFAULT_LAYERS.valueProfile, false);
});

test('disabled, missing and excluded profiles produce no shapes, autoscale prices or note', () => {
  const disabled = valueProfileShapes(profile(), { serverToEpoch, enabled: false });
  assert.deepEqual(disabled, EMPTY);
  assert.deepEqual(valueProfileShapes(null, { serverToEpoch, enabled: true }), EMPTY);
  assert.deepEqual(valueProfileShapes(undefined, { serverToEpoch, enabled: true }), EMPTY);
  assert.deepEqual(valueProfileShapes(profile({ status: 'excluded', exclusion_reason: 'insufficient_coverage' }), {
    serverToEpoch, enabled: true,
  }), EMPTY);
});

test('included profile draws one value-area band and exactly POC/VAH/VAL during validity', () => {
  const result = valueProfileShapes(profile(), { serverToEpoch, enabled: true });
  const from = Date.parse('2026-12-01T21:00:00Z') / 1000;
  const to = Date.parse('2026-12-02T22:00:00Z') / 1000;

  assert.equal(result.bands.length, 1);
  const [band] = result.bands;
  assert.equal(band.from, from);
  assert.equal(band.to, to);
  assert.equal(band.top, 102);
  assert.equal(band.bottom, 99);
  assert.match(band.label, /value area/i);
  assert.ok(band.fill);

  assert.deepEqual(result.lines.map(({ label, price, from: lineFrom, to: lineTo }) => ({
    label, price, from: lineFrom, to: lineTo,
  })), [
    { label: 'POC', price: 100.5, from, to },
    { label: 'VAH', price: 102, from, to },
    { label: 'VAL', price: 99, from, to },
  ]);
  assert.ok(result.lines.every(line => line.color && line.width));
  assert.deepEqual(result.prices, [100.5, 102, 99]);
  assert.match(result.note, /tick volume proporcional/i);
  assert.match(result.note, /diagnóstico/i);
  assert.match(result.note, /não liquidez de book/i);
});

for (const level of ['poc', 'vah', 'val']) {
  for (const value of [null, undefined]) {
    test(`${level} ${String(value)} is rejected instead of becoming an autoscale price`, () => {
      assert.deepEqual(valueProfileShapes(profile({ [level]: value }), { serverToEpoch, enabled: true }), EMPTY);
    });
  }

  test(`${level} malformed values are rejected before numeric conversion`, () => {
    for (const value of ['', '   ', 'not-a-number', true, false, [], {}, [100]]) {
      assert.deepEqual(valueProfileShapes(profile({ [level]: value }), { serverToEpoch, enabled: true }), EMPTY);
    }
  });
}

test('failed partial profile retains its shapes with failed/preserved wording', () => {
  const result = valueProfileShapes(profile({ run_status: 'failed', partial: true }), {
    serverToEpoch, enabled: true,
  });

  assert.equal(result.bands.length, 1);
  assert.deepEqual(result.lines.map(line => line.label), ['POC', 'VAH', 'VAL']);
  assert.match(result.note, /falhou/i);
  assert.match(result.note, /dados parciais preservados/i);
  assert.doesNotMatch(result.note, /em andamento/i);
});

test('running partial profile keeps its validity shapes and identifies the provisional diagnostic', () => {
  const result = valueProfileShapes(profile({ run_status: 'running', partial: true, observed_bars: 41, coverage: 0.43 }), {
    serverToEpoch, enabled: true,
  });
  assert.equal(result.bands.length, 1);
  assert.deepEqual(result.lines.map(line => line.label), ['POC', 'VAH', 'VAL']);
  assert.match(result.note, /parcial/i);
  assert.match(result.note, /em andamento/i);
  assert.match(result.note, /tick volume proporcional/i);
  assert.match(result.note, /diagnóstico/i);
  assert.match(result.note, /não liquidez de book/i);
});
