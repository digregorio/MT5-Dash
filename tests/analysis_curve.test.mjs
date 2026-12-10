import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { transformWithOxc } from 'vite';

const source = fs.readFileSync('src/lib.jsx', 'utf8');
const code = (await transformWithOxc(source.replace(/^import .*;$/mg, '').replace(/export /g, ''), 'lib.jsx', { jsx: { runtime: 'classic' } })).code;
const EquityLine = vm.runInNewContext(`${code}\nEquityLine`, { React });
const render = (points, extra = {}) => renderToStaticMarkup(React.createElement(EquityLine, { points, dateFrom: '2026-11-06', dateTo: '2026-12-05', ...extra }));
const point = (time, value, drawdown = 0) => ({ time, cumulative_profit: value, drawdown });
const coordinates = html => [...html.match(/<path[^>]+d="([^"]+)"[^>]+stroke-width="2.5"/)[1].matchAll(/[ML]([\d.e+-]+),([\d.e+-]+)/g)].map(m => [Number(m[1]), Number(m[2])]);
const baseline = html => Number(html.match(/<line[^>]+y1="([^"]+)"/)[1]);

test('selected curve begins at zero without erasing first trade or its losses', () => {
  const html = render([point('2026-11-10T12:00:00', 120), point('2026-12-03T12:00:00', 80, -40)]);
  const coords = coordinates(html);
  assert.equal(coords.length, 4, 'zero origin, two trades and carry to period end');
  assert.equal(coords[0][1], baseline(html));
  assert.ok(coords[1][1] < coords[2][1], '+120 sits above +80');
  assert.ok(coords[2][1] < baseline(html), 'net +80 remains above zero');
  assert.equal(coords[2][1], coords[3][1]);
  assert.match(html, /06\/11\/2026/); assert.match(html, /05\/12\/2026/);
});

test('one losing trade has an origin, a visible descent and stays within the plot', () => {
  const html = render([point('2026-12-01T10:00:00', -40, -40)]);
  const coords = coordinates(html);
  assert.ok(coords.length >= 2);
  assert.equal(coords[0][1], baseline(html));
  assert.ok(coords[1][0] > coords[0][0]);
  assert.ok(coords[1][1] > coords[0][1]);
  assert.doesNotMatch(html, /NaN|Infinity/);
});

test('zero and single positive curves have finite geometry; empty data is explicit', () => {
  for (const value of [0, 120]) {
    const html = render([point('2026-12-05T00:00:00', value)]);
    assert.doesNotMatch(html, /NaN|Infinity/);
    assert.ok(coordinates(html).length >= 2);
  }
  assert.match(render([]), /Sem dados/);
});

test('truncated API tail retains cumulative totals, rather than re-summing or rebasing', () => {
  const html = render([point('2026-12-01T12:00:00', 4800), point('2026-12-02T12:00:00', 5000)]);
  assert.match(html, /5\.000,00/);
  const coords = coordinates(html);
  assert.equal(coords[0][1], baseline(html));
  assert.ok(coords[1][1] < coords[0][1]);
  assert.ok(coords[2][1] < coords[1][1]);
});

test('legacy callers without selected dates retain their original points and labels', () => {
  const html = render([point('2026-12-01T12:00:00', 120), point('2026-12-02T12:00:00', 80, -40)], { dateFrom: undefined, dateTo: undefined });
  assert.equal(coordinates(html).length, 2);
  assert.match(html, /01\/12\/2026/);
});

for (const value of [120, -40, 0]) {
  test(`fully open analysis interval keeps a visible zero-origin curve for one trade (${value})`, () => {
    const html = render([point('2026-12-01T12:00:00', value, Math.min(0, value))], { dateFrom: '', dateTo: '' });
    const coords = coordinates(html);
    assert.ok(coords.length >= 2, 'origin and trade must form a visible segment');
    assert.equal(coords[0][1], baseline(html));
    assert.ok(coords[1][0] > coords[0][0]);
    if (value > 0) assert.ok(coords[1][1] < baseline(html));
    if (value < 0) assert.ok(coords[1][1] > baseline(html));
    if (value === 0) assert.equal(coords[1][1], baseline(html));
    assert.doesNotMatch(html, /NaN|Infinity/);
  });
}
