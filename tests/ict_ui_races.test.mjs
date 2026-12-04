import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import { digitsOf, killzoneName, price as fmtPrice, serverToEpoch } from '../src/ict/format.js';
import { valueProfileShapes } from '../src/ict/vpChart.js';
import { loadVpRunId } from '../src/ict/vpRunSession.js';

const page = fs.readFileSync('src/pages/IctAlerts.jsx', 'utf8').replace(/\r\n/g, '\n');
const chart = fs.readFileSync('src/ict/IctChart.jsx', 'utf8').replace(/\r\n/g, '\n');
const flush = async () => { for (let i = 0; i < 10; i++) await Promise.resolve(); };

// Persistent hook slots and dependency cleanup execute the page's real parent
// callbacks, including re-renders after selection/timeframe changes. The API
// deliberately ignores abort so late responses exercise the callback guards.
function detailHarness(initialVpRunId = null) {
  const slots = [], pending = [], requests = [];
  let index = 0;
  const context = {
    useState(initial) {
      const i = index++;
      if (!(i in slots)) slots[i] = typeof initial === 'function' ? initial() : initial;
      return [slots[i], v => { slots[i] = typeof v === 'function' ? v(slots[i]) : v; }];
    },
    useEffect(f, deps) {
      const i = index++, old = slots[i];
      if (!old || deps.some((v, j) => !Object.is(v, old.deps[j]))) {
        old?.cleanup?.();
        slots[i] = { deps };
        pending.push(() => { slots[i].cleanup = f(); });
      }
    },
    useMemo: f => f(), useCallback: f => f,
    ideaFromHash: () => 'A', loadVpRunId: () => initialVpRunId, DEFAULT_LAYERS: {}, ACTIVE: ['armada'], Date, AbortController,
    api(url, options) { return new Promise((resolve, reject) => requests.push({ url, options, resolve, reject })); },
    setInterval: () => 1, clearInterval() {},
    window: {
      addEventListener() {}, removeEventListener() {}, history: { replaceState() {} },
      sessionStorage: { getItem: key => key === 'ict_vp_run_id' ? initialVpRunId : null },
    },
  };
  const source = page.slice(page.indexOf('  const [board,'), page.indexOf('\n  return <>', page.indexOf('export default function IctAlerts')));
  const renderPage = vm.runInNewContext(`(function() { ${source}; return { select, setVpRunId, setChartTfForDetail, setLayersForDetail, layersMaps, detailForDisplay, chartForDisplay, chartError }; })`, context);
  return {
    requests,
    render() { index = 0; const view = renderPage(); while (pending.length) pending.shift()(); return view; },
    request(fragment) { const request = requests.findLast(r => r.url.includes(fragment)); assert.ok(request, fragment); return request; },
  };
}

const idea = id => ({ idea_id: id, symbol: id === 'A' ? 'GOLD' : 'EURUSD', timeframe: 'M15', state: 'armada' });

for (const lateFailure of [false, true]) {
  test(`detail A→B: late ${lateFailure ? 'failure' : 'success'} cannot replace B`, async () => {
    const h = detailHarness();
    const a = h.render();
    const old = h.request('/ideas/A');
    a.select('B');
    assert.equal(h.render().detailForDisplay, null);
    assert.equal(old.options.signal.aborted, true);
    h.request('/ideas/B').resolve(idea('B'));
    await flush();
    assert.equal(h.render().detailForDisplay.idea_id, 'B');
    lateFailure ? old.reject(new Error('late A')) : old.resolve(idea('A'));
    await flush();
    assert.equal(h.render().detailForDisplay.idea_id, 'B');
  });
}

for (const lateFailure of [false, true]) {
  test(`chart timeframe switch: late ${lateFailure ? '404' : 'success'} cannot replace current canvas resource`, async () => {
    const h = detailHarness();
    h.render();
    h.request('/ideas/A').resolve(idea('A'));
    await flush();
    let view = h.render();
    const m15 = h.request('timeframe=M15');
    view.setChartTfForDetail('H1');
    assert.equal(h.render().chartForDisplay, null);
    assert.equal(m15.options.signal.aborted, true);
    h.request('timeframe=H1').resolve({ version: 'H1' });
    await flush();
    view = h.render();
    assert.equal(view.chartForDisplay.version, 'H1');
    lateFailure ? m15.reject(Object.assign(new Error('old cache missing'), { status: 404 })) : m15.resolve({ version: 'M15' });
    await flush();
    view = h.render();
    assert.equal(view.chartForDisplay.version, 'H1');
    assert.equal(view.chartError, '');
  });
}

test('chart A→B clears the old resource before B detail arrives; current error clears canvas', async () => {
  const h = detailHarness();
  h.render();
  h.request('/ideas/A').resolve(idea('A'));
  await flush();
  h.render();
  h.request('idea_id=A').resolve({ version: 'A' });
  await flush();
  let view = h.render();
  assert.equal(view.chartForDisplay.version, 'A');
  view.select('B');
  view = h.render();
  assert.equal(view.detailForDisplay, null);
  assert.equal(view.chartForDisplay, null);
  h.request('/ideas/B').resolve(idea('B'));
  await flush();
  h.render();
  h.request('idea_id=B').reject(Object.assign(new Error('missing'), { status: 404 }));
  await flush();
  view = h.render();
  assert.equal(view.chartForDisplay, null);
  assert.match(view.chartError, /Sem barras M15.*EURUSD/);
});

test('layer toolbar functional updates preserve the other switches', async () => {
  const h = detailHarness();
  h.render();
  h.request('/ideas/A').resolve(idea('A'));
  await flush();
  let view = h.render();
  view.setLayersForDetail({ sessions: true, valueProfile: false });
  view = h.render();
  view.setLayersForDetail(previous => ({ ...previous, valueProfile: true }));
  view = h.render();
  assert.equal(view.layersMaps.A?.sessions, true);
  assert.equal(view.layersMaps.A?.valueProfile, true);
});

test('chart request restores the session VP run on mount without a setter update', async () => {
  const h = detailHarness('run / restored');
  h.render();
  h.request('/ideas/A').resolve(idea('A'));
  await flush();
  h.render();
  const restored = h.request('vp_run_id=');
  assert.ok(restored.url.includes(`vp_run_id=${encodeURIComponent('run / restored')}`));
});

test('chart request follows the selected VP run without retaining a stale run response', async () => {
  const h = detailHarness();
  h.render();
  h.request('/ideas/A').resolve(idea('A'));
  await flush();
  let view = h.render();
  const withoutRun = h.request('idea_id=A');
  assert.ok(!withoutRun.url.includes('vp_run_id='));
  withoutRun.resolve({ version: 'without-run' });
  await flush();
  assert.equal(h.render().chartForDisplay.version, 'without-run');

  view.setVpRunId('run / A');
  view = h.render();
  assert.equal(view.chartForDisplay, null);
  assert.equal(withoutRun.options.signal.aborted, true);
  const withRun = h.request('vp_run_id=');
  assert.ok(withRun.url.includes(`vp_run_id=${encodeURIComponent('run / A')}`));
  withRun.resolve({ version: 'with-run' });
  await flush();
  assert.equal(h.render().chartForDisplay.version, 'with-run');

  view.setVpRunId(null);
  view = h.render();
  assert.equal(view.chartForDisplay, null);
  assert.equal(withRun.options.signal.aborted, true);
  const clearedRun = h.request('idea_id=A');
  assert.ok(!clearedRun.url.includes('vp_run_id='));
});

function pollingHarness() {
  const effects = [], timers = [], requests = [], states = [];
  const context = {
    useState(initial) { const index = states.length; states.push([]); return [initial, value => states[index].push(typeof value === 'function' ? value(states[index].at(-1) ?? initial) : value)]; },
    useCallback: f => f,
    useEffect: f => effects.push(f),
    useRef: value => ({ current: value }),
    ideaFromHash: () => null, loadVpRunId, DEFAULT_LAYERS: {}, Date, AbortController,
    api(url, options) { return new Promise((resolve, reject) => requests.push({ url, options, resolve, reject })); },
    setInterval(f) { timers.push(f); return timers.length; }, clearInterval() {},
    window: { addEventListener() {}, removeEventListener() {} },
  };
  vm.runInNewContext(page.slice(page.indexOf('  const [board,'), page.indexOf('  const items = board')), context);
  return { effects, timers, requests, states };
}

for (const [name, effectIndex, stateIndex, batchSize] of [['board/health', 0, 0, 2], ['track record', 1, 2, 3]]) {
  test(`${name}: newest overlapping poll wins; cleanup prevents late writes`, async () => {
    const h = pollingHarness();
    const cleanup = h.effects[effectIndex]();
    h.timers[0]();
    for (const r of h.requests.slice(batchSize)) r.resolve({ version: 2 });
    await flush();
    for (const r of h.requests.slice(0, batchSize)) r.resolve({ version: 1 });
    await flush();
    assert.equal(h.states[stateIndex].at(-1)?.version, 2);
    const count = h.states[stateIndex].length;
    h.timers[0]();
    cleanup();
    for (const r of h.requests.slice(batchSize * 2)) r.resolve({ version: 3 });
    await flush();
    assert.equal(h.states[stateIndex].length, count);
  });
}

test('health failure does not discard a successful board refresh', async () => {
  const h = pollingHarness();
  h.effects[0]();
  h.requests[0].resolve({ version: 7 });
  h.requests[1].reject(new Error('health unavailable'));
  await flush();
  assert.equal(h.states[0].at(-1)?.version, 7);
});

test('comparison failure does not discard a successful track-record refresh', async () => {
  const h = pollingHarness();
  h.effects[1]();
  h.requests[0].resolve({ version: 7 });
  h.requests[1].reject(new Error('comparison unavailable'));
  h.requests[2].resolve({ version: 9 });
  await flush();
  assert.equal(h.states[2].at(-1)?.version, 7);
  assert.equal(h.states[2].at(-1)?.performance?.version, 9);
});

test('null chart resource clears candles, markers, overlay and framing', () => {
  const start = chart.indexOf('  useEffect(() => {\n    const series = seriesRef.current');
  const end = chart.indexOf('  }, [data, idea, layers]);', start);
  assert.ok(start >= 0 && end > start);
  const candles = [], markers = [], overlays = [], effects = [];
  const ref = current => ({ current });
  const framedRef = ref('old'), rangeRef = ref({ from: 1 });
  vm.runInNewContext(chart.slice(start, end) + '  }, []);', {
    useEffect: f => effects.push(f), data: null,
    seriesRef: ref({ setData: value => candles.push(value) }),
    overlayRef: ref({ setData: (...args) => overlays.push(args) }), chartRef: ref({}),
    markersRef: ref({ setMarkers: value => markers.push(value) }), framedRef, rangeRef,
    setError() {},
  });
  effects[0]();
  assert.equal(candles.length, 1);
  assert.equal(candles[0].length, 0);
  assert.equal(markers[0].length, 0);
  assert.equal(overlays[0][0].length, 0);
  assert.equal(framedRef.current, null);
  assert.equal(rangeRef.current, null);
});

test('same chart instance draws A, clears null, then draws and re-frames B/H1 without old shapes', () => {
  const candles = [], markers = [], overlays = [], frames = [], errors = [];
  const ref = current => ({ current });
  const context = {
    digitsOf, killzoneName, fmtPrice, serverToEpoch, valueProfileShapes,
    seriesRef: ref({ setData: v => candles.push(v), applyOptions() {} }),
    markersRef: ref({ setMarkers: v => markers.push(v) }),
    overlayRef: ref({ setData: (...v) => overlays.push(v) }),
    chartRef: ref({ timeScale: () => ({ setVisibleLogicalRange: v => frames.push(v) }) }),
    rangeRef: ref(null), framedRef: ref(null), setError: e => errors.push(e),
    get vpShapes() { return valueProfileShapes(this.data?.value_profile, { serverToEpoch, enabled: Boolean(this.layers.valueProfile) }); },
    useEffect: f => { context.draw = f; },
    layers: { position: true },
  };
  vm.createContext(context);
  const helpers = chart.slice(chart.indexOf('const UP ='), chart.indexOf('/**\n * Candles with'))
    .replace('export { LAYER_LABELS as LAYERS, DEFAULT_LAYERS };', '');
  const start = chart.indexOf('  useEffect(() => {\n    const series = seriesRef.current');
  const end = chart.indexOf('  }, [data, idea, layers]);', start);
  const resource = (id, tf, close) => ({ symbol: id, timeframe: tf, bars: [
    { time: '2026-11-27T12:00:00', open: close, high: close + 1, low: close - 1, close },
  ] });
  const focused = (id, close) => ({ ...idea(id), detected_at: '2026-11-27T12:00:00', direction: 'long',
    zone: { time: '2026-11-27T12:00:00', bottom: close - 1, top: close + 1 },
    levels: { entry_ref: close, stop: close - 2, target: close + 4 } });
  context.data = resource('A', 'M15', 100);
  context.idea = focused('A', 100);
  vm.runInContext(helpers + chart.slice(start, end) + '  }, []);', context);
  context.draw();
  assert.equal(candles.at(-1)[0].close, 100);
  assert.ok(markers.at(-1).length && overlays.at(-1)[2].boxes.length);
  assert.equal(frames.length, 1);
  context.data = null;
  context.draw();
  assert.equal(candles.at(-1).length, 0);
  assert.equal(markers.at(-1).length, 0);
  assert.equal(overlays.at(-1)[2].boxes.length, 0);
  assert.equal(context.rangeRef.current, null);
  context.data = resource('B', 'H1', 200);
  context.idea = focused('B', 200);
  context.draw();
  assert.equal(candles.at(-1)[0].close, 200);
  assert.equal(overlays.at(-1)[1], 3600);
  assert.ok(overlays.at(-1)[2].boxes.every(b => b.bottom >= 198));
  assert.equal(context.framedRef.current, 'B|H1|B');
  assert.equal(frames.length, 2);
  assert.ok(errors.every(e => e === ''), errors.join('; '));
});

test('VP toggle adds only validity-limited value shapes and enabled autoscale prices', () => {
  const overlays = [], frames = [], errors = [];
  const ref = current => ({ current });
  const context = {
    digitsOf, killzoneName, fmtPrice, serverToEpoch, valueProfileShapes,
    seriesRef: ref({ setData() {}, applyOptions() {} }),
    markersRef: ref({ setMarkers() {} }),
    overlayRef: ref({ setData: (...v) => overlays.push(v) }),
    chartRef: ref({ timeScale: () => ({ setVisibleLogicalRange: v => frames.push(v) }) }),
    rangeRef: ref(null), framedRef: ref(null), setError: e => errors.push(e),
    get vpShapes() { return valueProfileShapes(this.data?.value_profile, { serverToEpoch, enabled: Boolean(this.layers.valueProfile) }); },
    useEffect: f => { context.draw = f; },
    layers: { position: true, zones: true, valueProfile: false },
  };
  vm.createContext(context);
  const helpers = chart.slice(chart.indexOf('const UP ='), chart.indexOf('/**\n * Candles with'))
    .replace('export { LAYER_LABELS as LAYERS, DEFAULT_LAYERS };', '');
  const start = chart.indexOf('  useEffect(() => {\n    const series = seriesRef.current');
  const end = chart.indexOf('  }, [data, idea, layers]);', start);
  const data = {
    symbol: 'A', timeframe: 'M15', value_profile: null,
    bars: [{ time: '2026-11-27T12:00:00', open: 200, high: 201, low: 199, close: 200 }],
    zones: [{ zone_id: 'other-zone', time: '2026-11-27T12:00:00', top: 203, bottom: 202, bias: 'bullish', kind: 'OB', score: 80 }],
  };
  context.data = data;
  context.idea = {
    ...idea('A'), detected_at: '2026-11-27T12:00:00', direction: 'long',
    zone: { zone_id: 'focus-zone', time: '2026-11-27T12:00:00', bottom: 199, top: 201 },
    levels: { entry_ref: 200, stop: 198, target: 204 },
  };
  vm.runInContext(helpers + chart.slice(start, end) + '  }, []);', context);
  context.draw();

  const plain = value => JSON.parse(JSON.stringify(value));
  const withoutValueShapes = shapes => ({
    ...shapes,
    boxes: shapes.boxes.filter(box => box.label !== 'Value area'),
    lines: shapes.lines.filter(line => !['POC', 'VAH', 'VAL'].includes(line.label)),
  });
  const baseline = plain(overlays.at(-1)[2]);
  const baselineRange = plain(context.rangeRef.current);
  assert.deepEqual(baselineRange, { min: 198, max: 204 });

  context.layers = { ...context.layers, valueProfile: true };
  context.data = {
    ...data,
    value_profile: {
      valid_from_utc: '2026-12-01T21:00:00Z', valid_until_utc: '2026-12-02T22:00:00Z',
      poc: 196, vah: 206, val: 194, run_status: 'completed', partial: false,
    },
  };
  context.draw();
  const enabled = overlays.at(-1)[2];
  assert.deepEqual(plain(withoutValueShapes(enabled)), plain(withoutValueShapes(baseline)));
  const valueBands = enabled.boxes.filter(box => box.label === 'Value area');
  assert.equal(valueBands.length, 1);
  assert.deepEqual(plain(enabled.lines.filter(line => ['POC', 'VAH', 'VAL'].includes(line.label)).map(line => ({
    label: line.label, price: line.price, from: line.from, to: line.to,
  }))), [
    { label: 'POC', price: 196, from: Date.parse('2026-12-01T21:00:00Z') / 1000, to: Date.parse('2026-12-02T22:00:00Z') / 1000 },
    { label: 'VAH', price: 206, from: Date.parse('2026-12-01T21:00:00Z') / 1000, to: Date.parse('2026-12-02T22:00:00Z') / 1000 },
    { label: 'VAL', price: 194, from: Date.parse('2026-12-01T21:00:00Z') / 1000, to: Date.parse('2026-12-02T22:00:00Z') / 1000 },
  ]);
  assert.deepEqual(plain(context.rangeRef.current), { min: 194, max: 206 });

  context.layers = { ...context.layers, valueProfile: false };
  context.draw();
  assert.deepEqual(plain(overlays.at(-1)[2]), baseline);
  assert.deepEqual(plain(context.rangeRef.current), baselineRange);

  context.layers = { ...context.layers, valueProfile: true };
  context.data = data;
  context.draw();
  assert.deepEqual(plain(overlays.at(-1)[2]), baseline, 'enabled layer with no profile leaves every shape unchanged');
  assert.deepEqual(plain(context.rangeRef.current), baselineRange, 'enabled layer with no profile leaves autoscale unchanged');
  assert.equal(frames.length, 1, 'VP toggles and run payloads do not re-frame the existing idea');
  assert.ok(errors.every(e => e === ''), errors.join('; '));
});
