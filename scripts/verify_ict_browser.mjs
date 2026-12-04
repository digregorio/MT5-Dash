/** Isolated real-Chromium smoke test of the production build, with synthetic HTTP fixtures.
 * No MT5, operational API, browser profile, or provider is contacted.
 * Run after npm run build: node scripts/verify_ict_browser.mjs
 * Optional CHROME_PATH selects a locally installed Chromium executable.
 */
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import fs from 'node:fs/promises';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { once } from 'node:events';

const candidates = [process.env.CHROME_PATH, 'C:/Program Files/Google/Chrome/Application/chrome.exe', 'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe'].filter(Boolean);
let executable;
for (const candidate of candidates) { try { await fs.access(candidate); executable = candidate; break; } catch { /* next installed browser */ } }
assert.ok(executable, 'Set CHROME_PATH to an installed Chromium browser. No installation is performed.');
const directory = await fs.mkdtemp(path.join(os.tmpdir(), 'ict-browser-'));
const artifactDirectory = path.resolve('.superpowers/sdd/2026-12-02-ict-value-profile-diagnostic');
await fs.mkdir(artifactDirectory, { recursive: true });
const requests = [], exceptions = [], postBodies = [], screenshots = [];
let failedFeed = false, failedChunk = true, failedVpChunk = true;
const fixtureItems = Array.from({ length: 125 }, (_, i) => ({ id: 125 - i, type: 'IDEA_ARMED', created_at: '2026-11-27T10:00:00Z', message: `Fixture ideia ${125 - i}` }));

const VP_RUN_ID = 'vp-fixture';
const VP_OLD_RUN_ID = 'vp-older';
let vpPhase = 'empty', holdM5 = false, heldDiagnostic = null;
let vpFailNextReport = false, vpFailNextObservations = false;
const vpProfile = {
  schema_version: 1, algorithm_version: 'range_uniform_v1',
  session_start_utc: '2026-11-30T22:00:00Z', session_end_utc: '2026-12-01T21:00:00Z',
  valid_from_utc: '2026-12-01T21:00:00Z', valid_until_utc: '2026-12-02T22:00:00Z',
  timeframe: 'M15', price_step: 1, expected_bars: 96, observed_bars: 96, coverage: 1,
  total_volume: 960, poc: 100.5, vah: 102, val: 99,
  bins: [{ index: 100, low: 100, high: 101, price: 100.5, volume: 960, in_value: true }],
};
const vpDiagnostics = { zone_in_value: true, zone_poc_ahead_atr: 0.25, sweep_nearest_value_atr: 0.5, sweep_nearest_value_level: 'poc', stop_nearest_value_atr: 1.5, stop_nearest_value_level: 'val' };
const vpObservations = [
  { run_id: VP_RUN_ID, idea_id: 'included-idea', source: 'live', symbol: 'GOLD', canonical_symbol: 'XAUUSD', timeframe: 'M15', direction: 'long', detected_at: '2026-12-01T12:00:00Z', status: 'included', exclusion_reason: null, profile_id: 'profile-included', profile: vpProfile, diagnostics: vpDiagnostics, idea_hash: 'hash-included', outcomes: { limit: { outcome: 'alvo', result_r: 2, trade: { rr: 2 } }, m5: { outcome: null, result_r: null, trade: null } } },
  { run_id: VP_RUN_ID, idea_id: 'excluded-idea', source: 'live', symbol: 'GOLD', canonical_symbol: 'XAUUSD', timeframe: 'M15', direction: 'long', detected_at: '2026-12-01T13:00:00Z', status: 'excluded', exclusion_reason: 'insufficient_coverage', profile_id: null, profile: null, diagnostics: null, idea_hash: 'hash-excluded', outcomes: { limit: { outcome: null, result_r: null, trade: null }, m5: { outcome: null, result_r: null, trade: null } } },
];
const vpOlderObservation = {
  ...vpObservations[0], run_id: VP_OLD_RUN_ID, idea_id: 'older-idea',
  profile_id: 'profile-older', idea_hash: 'hash-older',
};
const chartBars = Array.from({ length: 109 }, (_, i) => {
  const time = new Date(Date.parse('2026-12-01T20:00:00Z') + i * 900000).toISOString().slice(0, 19);
  const open = 100 + Math.sin(i / 4) * 0.5, close = open + Math.cos(i / 3) * 0.08;
  return { time, open, high: Math.max(open, close) + 0.35, low: Math.min(open, close) - 0.35, close, tick_volume: 10 + i % 4 };
});
function chartIdea(id) {
  return {
    idea_id: id, symbol: 'GOLD', canonical_symbol: 'XAUUSD', timeframe: 'M15', direction: 'long',
    state: 'alvo', state_reason: 'Ideia histórica sintética para inspeção do Value Profile.', outcome: 'alvo', result_r: 2,
    tier: 'A', score: 80, digits: 2, detected_at: '2026-12-01T12:00:00', detected_at_utc: '2026-12-01T12:00:00Z',
    resolved_at: '2026-12-02T20:00:00', resolved_at_utc: '2026-12-02T20:00:00Z', updated_at: '2026-12-02T20:00:00Z',
    zone: { zone_id: `zone-${id}`, time: '2026-12-01T12:00:00', top: 101, bottom: 99, kind: 'order_block' },
    levels: { entry_ref: 100, target: 103, stop: 98, target_name: 'liquidez', atr: 1 },
    confirmation: null, trade: {}, limit_trade: {}, events: [], confluent: [], symbol_history: [], features: {}, live: {}, notified: [],
  };
}
function vpStats(n, expRNet) {
  return { n_observations: n, unresolved: 0, decided: n, n, wins: n, losses: 0, timeouts: 0, win_rate: n ? 1 : null, ci95: n ? [0.5, 1] : null, exp_r: expRNet, exp_r_net: expRNet, cost_r: 0, total_r: n * expRNet, avg_rr: 2, breakeven_win_rate: 0.33 };
}
function vpComparison(source, kind, delta, ci, partial) {
  const descriptive = {
    poc: { ahead: vpStats(2, 0.4), behind: vpStats(1, -0.2), at: vpStats(0, null) },
    stop: { poc: vpStats(1, 0.3), vah: vpStats(1, 0.1), val: vpStats(1, -0.1) },
    sweep: { poc: vpStats(1, 0.2), vah: vpStats(1, 0.4), val: vpStats(1, 0.1) },
  };
  return { source, kind, inside: vpStats(30, 0.45), outside: vpStats(30, -0.05), delta_exp_r_net: delta, delta_ci95: partial ? null : ci, bootstrap: { requested: partial ? 0 : 1000, valid: partial ? 0 : 1000, seed: 20261202, clusters: 10, unit: 'canonical_symbol+detected_at[:10]' }, descriptive };
}
function vpSummary(partial) {
  return {
    partial,
    coverage: { total: partial ? 4 : 10, included: partial ? 3 : 8, excluded: partial ? 1 : 2, included_rate: partial ? 0.75 : 0.8, profile_min: 0.9, profile_mean: 0.95 },
    exclusions: { insufficient_coverage: partial ? 1 : 2 },
    cohorts: {
      live: { limit: vpComparison('live', 'limit', 0.5, [0.1, 0.9], partial), m5: vpComparison('live', 'm5', 9.99, [9, 10], partial) },
      replay: { limit: vpComparison('replay', 'limit', -0.25, [-0.6, 0.1], partial), m5: vpComparison('replay', 'm5', 1.25, [0.5, 2], partial) },
    },
    conclusion: partial ? 'inconclusive' : 'no_measured_effect',
  };
}
function vpRun(runId = VP_RUN_ID) {
  const older = runId === VP_OLD_RUN_ID;
  if (!older && vpPhase === 'empty') return null;
  const completed = older || vpPhase === 'completed', running = !older && vpPhase === 'running';
  const status = completed ? 'completed' : running ? 'running' : 'queued';
  const summary = !older && vpPhase === 'queued' ? null : vpSummary(!completed);
  return {
    run_id: runId, status, created_at: older ? '2026-11-30T10:00:00Z' : '2026-12-01T10:00:00Z', days: 90, sources: ['live', 'replay'],
    cutoff_at: '2026-12-01T09:00:00Z', idea_ids: older ? [vpOlderObservation.idea_id] : vpObservations.map(item => item.idea_id), total: 10,
    processed: completed ? 10 : running ? 4 : 0, included: completed ? 8 : running ? 3 : 0,
    excluded: completed ? 2 : running ? 1 : 0, failed: 0, current_idea_id: running ? 'included-idea' : null,
    heartbeat_at: '2026-12-01T10:05:00Z', summary, error: null,
  };
}
function vpReport(url) {
  const run = url.searchParams.get('run_id') === VP_OLD_RUN_ID ? vpRun(VP_OLD_RUN_ID) : vpRun();
  const current = vpRun();
  const runs = current ? [current, vpRun(VP_OLD_RUN_ID)] : run ? [run] : [];
  const stale = vpPhase === 'empty' || vpPhase === 'queued';
  return {
    run, runs, summary: run?.summary || null,
    roadmap: { phase_a: { status: run?.status || 'not_started', conclusion: run?.summary?.conclusion || null }, phase_b: { implemented: false, requires_human_review: true }, phase_c: { implemented: false, candidate: false, requires_human_approval: true } },
    effective_status: run?.status || 'not_started',
    worker_heartbeat: { status: stale ? 'stale' : 'fresh', at: stale ? null : '2026-12-01T10:05:00Z', age_seconds: stale ? 400 : 2, max_age_seconds: 120 },
    source: url.searchParams.get('source') || 'live', kind: url.searchParams.get('kind') || 'limit',
  };
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  requests.push(url.pathname + url.search);
  if (req.method === 'POST' && url.pathname === '/api/ict/vp/diagnostic/runs') {
    let body = '';
    for await (const chunk of req) body += chunk;
    postBodies.push(JSON.parse(body));
    vpPhase = 'queued';
    res.writeHead(202, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(vpRun())); return;
  }
  if (req.method !== 'GET') { res.writeHead(403); res.end('Read-only fixture'); return; }
  if (/\/assets\/IctAlerts-/.test(url.pathname) && failedChunk) {
    failedChunk = false; res.writeHead(503); res.end('Synthetic chunk load failure'); return;
  }
  if (/\/assets\/ValueProfile-/.test(url.pathname) && failedVpChunk) {
    failedVpChunk = false; res.writeHead(503); res.end('Synthetic VP chunk load failure'); return;
  }
  if (url.pathname === '/health' || url.pathname.startsWith('/api/')) {
    let value = {};
    if (url.pathname === '/api/ict/vp/diagnostic') {
      if (vpFailNextReport) {
        vpFailNextReport = false;
        res.writeHead(503, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ detail: 'Synthetic report refresh failure' })); return;
      }
      value = vpReport(url);
      if (holdM5 && url.searchParams.get('kind') === 'm5') {
        holdM5 = false; heldDiagnostic = { res, value }; return;
      }
    }
    if (url.pathname === '/api/ict/vp/diagnostic/observations') {
      if (vpFailNextObservations) {
        vpFailNextObservations = false;
        res.writeHead(503, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ detail: 'Synthetic observation refresh failure' })); return;
      }
      let items = url.searchParams.get('run_id') === VP_OLD_RUN_ID ? [vpOlderObservation]
        : vpPhase === 'completed' ? vpObservations : vpPhase === 'running' ? vpObservations.slice(0, 1) : [];
      const status = url.searchParams.get('status'), group = url.searchParams.get('group');
      if (status) items = items.filter(item => item.status === status);
      if (group === 'inside') items = items.filter(item => item.diagnostics?.zone_in_value === true);
      else if (group === 'outside') items = items.filter(item => item.diagnostics && item.diagnostics.zone_in_value !== true);
      else if (group) items = items.filter(item => item.exclusion_reason === group);
      value = { items, total: items.length, limit: Number(url.searchParams.get('limit') || 50) };
    }
    if (url.pathname.startsWith('/api/ict/ideas/')) {
      const id = decodeURIComponent(url.pathname.slice('/api/ict/ideas/'.length));
      if (id === 'included-idea' || id === 'excluded-idea' || id === 'older-idea') value = chartIdea(id);
    }
    if (url.pathname === '/api/ict/chart') {
      const ideaId = url.searchParams.get('idea_id'), runId = url.searchParams.get('vp_run_id');
      const included = (ideaId === 'included-idea' && runId === VP_RUN_ID) || (ideaId === 'older-idea' && runId === VP_OLD_RUN_ID);
      value = {
        symbol: 'GOLD', timeframe: 'M15', bars: chartBars, server_utc_offset_hours: 0, digits: 2, source: 'sqlite_last_good',
        zones: [], killzones: [], intact_liquidity: [], structure: { events: [] }, sweeps: [], ideas: [],
        value_profile: included ? { ...vpProfile, run_id: runId, run_status: 'completed', partial: false, diagnostics: vpDiagnostics } : null,
      };
    }
    if (url.pathname === '/api/strategy-performance') value = { paired: { n: 0, m5: { n: 0 }, limit: { n: 0 }, delta_m5_minus_limit: { n: 0 } }, funnel: { detected: 0, zone: 0, confirmed: 0, resolved: 0 }, strategies: {} };
    if (url.pathname === '/api/ict/track-record') value = { days: 90, live: {}, replay: {}, calibration: {} };
    if (url.pathname === '/api/ict/alerts') {
      if (failedFeed) { failedFeed = false; res.writeHead(503, { 'Content-Type': 'application/json' }); res.end(JSON.stringify({ detail: 'Fixture temporariamente indisponível' })); return; }
      const category = url.searchParams.get('category');
      const population = category === 'structure' ? [{ id: 126, type: 'SWEEP_DETECTED', message: 'Fixture estrutura' }] : fixtureItems;
      const offset = Number(url.searchParams.get('offset') || 0), limit = Number(url.searchParams.get('limit'));
      value = { items: population.slice(offset, offset + limit), offset, limit, total: population.length, snapshot_id: Number(url.searchParams.get('snapshot_id') || 126), has_more: offset + limit < population.length };
    }
    res.writeHead(200, { 'Content-Type': 'application/json' }); res.end(JSON.stringify(value)); return;
  }
  try {
    const relative = url.pathname === '/' ? 'index.html' : url.pathname.slice(1);
    const file = path.resolve('dist', relative);
    assert.ok(file.startsWith(path.resolve('dist') + path.sep));
    const content = await fs.readFile(file);
    res.writeHead(200, { 'Content-Type': file.endsWith('.js') ? 'text/javascript' : file.endsWith('.css') ? 'text/css' : 'text/html' });
    res.end(content);
  } catch { res.writeHead(404); res.end('Not found'); }
});
server.listen(0, '127.0.0.1'); await once(server, 'listening');
const base = `http://127.0.0.1:${server.address().port}`;
let browser, socket, sessionId, serial = 0;
const waiting = new Map();
function send(method, params = {}, session = sessionId) {
  const id = ++serial;
  return new Promise((resolve, reject) => {
    waiting.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params, ...(session ? { sessionId: session } : {}) }));
  });
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
  assert.ok(!result.exceptionDetails, JSON.stringify(result.exceptionDetails));
  return result.result.value;
}
async function until(expression) {
  const result = await evaluate(`(async () => { const deadline = Date.now() + 12000; while (Date.now() < deadline) { if (${expression}) return true; await new Promise(r => setTimeout(r, 50)); } return false; })()`);
  if (!result) console.error(JSON.stringify({ body: await evaluate('document.body.innerText'), exceptions, requests }, null, 2));
  assert.ok(result, `Timed out: ${expression}`);
}
async function untilServer(predicate, label) {
  const deadline = Date.now() + 10000;
  while (Date.now() < deadline) { if (predicate()) return; await new Promise(resolve => setTimeout(resolve, 25)); }
  assert.fail(`Timed out on fixture: ${label}`);
}
async function click(text, selector = 'button') {
  assert.ok(await evaluate(`(() => { const element = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.textContent.trim() === ${JSON.stringify(text)}); if (!element || element.disabled) return false; element.click(); return true; })()`), `Clickable: ${text}`);
}
async function clickContaining(text, selector = 'button') {
  assert.ok(await evaluate(`(() => { const element = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.textContent.includes(${JSON.stringify(text)})); if (!element || element.disabled) return false; element.click(); return true; })()`), `Clickable containing: ${text}`);
}
async function select(selector, value) {
  assert.ok(await evaluate(`(() => { const element = document.querySelector(${JSON.stringify(selector)}); if (!element || element.disabled) return false; Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, 'value').set.call(element, ${JSON.stringify(value)}); element.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`), `Selectable: ${selector}=${value}`);
}
async function assertNoOverflow(width) {
  await send('Emulation.setDeviceMetricsOverride', { width, height: width === 390 ? 844 : 1000, deviceScaleFactor: 1, mobile: false });
  await evaluate('new Promise(resolve => setTimeout(resolve, 120))');
  const overflow = await evaluate('document.documentElement.scrollWidth > window.innerWidth');
  if (overflow) console.error(JSON.stringify(await evaluate(`({ viewport: innerWidth, document: document.documentElement.scrollWidth, offenders: [...document.querySelectorAll('body *')].map(e => ({tag:e.tagName, cls:e.className, inTable: !!e.closest('.table'), x:e.getBoundingClientRect().x, right:e.getBoundingClientRect().right, width:e.getBoundingClientRect().width, parents: (() => { const out = []; let p = e.parentElement; while (p && out.length < 5) { out.push({ tag: p.tagName, cls: p.className, width: p.getBoundingClientRect().width, scroll: p.scrollWidth }); p = p.parentElement; } return out; })() })).filter(e => e.right > innerWidth + 1 && !e.inTable).slice(0,20) })`), null, 2));
  assert.equal(overflow, false, `No horizontal viewport overflow on ${width}px fixture`);
}
async function captureChart(name) {
  await evaluate(`(() => { document.querySelector('.ict-chart-toolbar').scrollIntoView({ block: 'start' }); return new Promise(resolve => setTimeout(resolve, 150)); })()`);
  const clip = await evaluate(`(() => {
    const toolbar = document.querySelector('.ict-chart-toolbar').getBoundingClientRect();
    const chart = document.querySelector('.ict-chart-wrap').getBoundingClientRect();
    return { x: Math.max(0, Math.min(toolbar.left, chart.left) + scrollX), y: Math.max(0, toolbar.top + scrollY),
      width: Math.max(toolbar.right, chart.right) - Math.min(toolbar.left, chart.left), height: chart.bottom - toolbar.top, scale: 1 };
  })()`);
  const screenshot = await send('Page.captureScreenshot', { format: 'png', clip, captureBeyondViewport: true });
  const file = path.join(artifactDirectory, name);
  await fs.writeFile(file, Buffer.from(screenshot.data, 'base64'));
  screenshots.push(file);
}

try {
  browser = spawn(executable, ['--headless=new', '--remote-debugging-port=0', `--user-data-dir=${directory}`, '--no-first-run', '--no-default-browser-check', '--disable-background-networking', '--disable-extensions', '--disable-sync', 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
  const endpoint = await new Promise((resolve, reject) => {
    let logs = '';
    const timeout = setTimeout(() => reject(Error(`No DevTools endpoint: ${logs.slice(-1000)}`)), 15000);
    browser.on('error', error => { clearTimeout(timeout); reject(error); });
    browser.stderr.on('data', data => { logs += data; const match = /DevTools listening on (ws:\/\/[^\s]+)/.exec(logs); if (match) { clearTimeout(timeout); resolve(match[1]); } });
  });
  socket = new WebSocket(endpoint); await once(socket, 'open');
  socket.addEventListener('message', event => {
    const message = JSON.parse(event.data);
    if (message.method === 'Runtime.exceptionThrown') exceptions.push(message.params.exceptionDetails);
    if (!message.id) return;
    const pending = waiting.get(message.id); waiting.delete(message.id);
    if (message.error) pending?.reject(Error(JSON.stringify(message.error))); else pending?.resolve(message.result);
  });
  const target = await send('Target.createTarget', { url: 'about:blank' }, null);
  ({ sessionId } = await send('Target.attachToTarget', { targetId: target.targetId, flatten: true }, null));
  await send('Runtime.enable'); await send('Page.enable');
  await send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
    window.__vpRunKeyRemovals = 0;
    const removeItem = Storage.prototype.removeItem;
    Storage.prototype.removeItem = function(key) {
      if (key === 'ict_vp_run_id' && this === window.sessionStorage) window.__vpRunKeyRemovals += 1;
      return removeItem.call(this, key);
    };
  })();` });
  await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await send('Page.navigate', { url: base });
  await until(`document.querySelector('.nav-tabs') && [...document.querySelectorAll('button')].some(e => e.textContent.includes('Alertas ICT/SMC'))`);
  assert.ok(!requests.some(url => /\/assets\/IctAlerts-/.test(url)), 'ICT chunk must not load before navigation');
  await click('🎯 Alertas ICT/SMC');
  await until(`document.body.textContent.includes('Esta página encontrou um erro')`);
  assert.ok(await evaluate(`[...document.querySelectorAll('button')].some(e => e.textContent.includes('Recarregar página'))`), 'A rejected lazy import needs a real document reload, not only a boundary state reset');
  await click('↻ Recarregar página');
  await until(`document.querySelector('.ict-feed') && !document.querySelector('.ict-feed').getAttribute('aria-busy').includes('true')`);
  assert.ok(requests.some(url => /\/assets\/IctAlerts-/.test(url)), 'ICT chunk requested after navigation');
  assert.equal(await evaluate(`document.querySelector('.vp-diagnostic') === null`), true, 'Alerts ICT stays focused on alerts');
  assert.ok(!requests.some(url => /\/assets\/ValueProfile-/.test(url)), 'VP chunk stays lazy before direct navigation');

  await send('Page.navigate', { url: 'about:blank' });
  await until(`location.href === 'about:blank' && document.readyState === 'complete'`);
  await send('Page.navigate', { url: `${base}/#vp` });
  await until(`document.body.textContent.includes('Esta página encontrou um erro')`);
  assert.ok(requests.some(url => /\/assets\/ValueProfile-/.test(url)), 'Direct #vp navigation requests its own lazy chunk');
  await click('↻ Recarregar página');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('Nenhuma execução')`);
  assert.equal(await evaluate('location.hash'), '#vp', 'Fresh direct #vp navigation survives lazy-error recovery');
  assert.ok(requests.filter(url => /\/assets\/ValueProfile-/.test(url)).length >= 2, 'VP lazy chunk is retried by document reload');
  assert.equal(await evaluate(`document.querySelector('.vp-diagnostic .vp-run-actions button').disabled`), false);
  assert.equal(await evaluate(`(() => { const details = [...document.querySelectorAll('.vp-diagnostic details')]; return details.length === 3 && details.every(item => !item.open); })()`), true, 'Observations, secondary diagnostics and history start as native closed details');
  assert.equal(await evaluate(`['.vp-run-section', '.vp-coverage', '.vp-cohort', '.vp-primary', '.vp-conclusion'].every(selector => { const item = document.querySelector(selector); return item && !item.closest('details') && item.getBoundingClientRect().height > 0; })`), true, 'Primary workflow stays visible outside details');
  await click('Iniciar diagnóstico');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('Na fila') && document.querySelector('.vp-diagnostic')?.textContent.includes('será retomado quando o heartbeat voltar')`);
  assert.deepEqual(postBodies[0], { days: 90, sources: ['live', 'replay'] });
  assert.equal(await evaluate(`[...document.querySelectorAll('.vp-run-actions button')].find(e => e.textContent.includes('Enfileirando') || e.textContent.includes('Iniciar')).disabled`), true);
  assert.ok(!await evaluate(`document.querySelector('.vp-diagnostic').textContent.includes('Em execução — 0/10')`), 'Queued offline work is never presented as running');
  vpPhase = 'running';
  await until(`document.querySelector('.vp-progress-line')?.textContent.includes('4/10') && document.querySelector('.vp-progress-line')?.textContent.includes('40%')`);
  assert.ok(await evaluate(`document.querySelector('.vp-diagnostic').textContent.includes('prévia parcial') && document.querySelector('.vp-run-meta').textContent.includes('included-idea')`));
  vpPhase = 'completed';
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('10/10') && document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final')`);
  assert.equal(await evaluate(`document.querySelector('.vp-observations').open`), false, 'Secondary content remains closed after polling updates');
  await clickContaining('Observações e exclusões', '.vp-observations > summary');
  await until(`document.querySelector('.vp-observations')?.open`);
  assert.ok(await evaluate(`document.querySelector('.vp-reason-list').textContent.includes('cobertura insuficiente') && document.querySelector('.vp-reason-list').textContent.includes('2')`));
  assert.ok(await evaluate(`document.querySelector('.vp-delta-chart').getAttribute('aria-label').includes('+0,50R') && document.querySelector('.vp-delta-chart').getAttribute('aria-label').includes('+0,10R')`));
  assert.ok(await evaluate(`document.querySelector('.vp-primary .table').textContent.includes('+0,50R') && document.querySelector('.vp-primary .table').textContent.includes('+0,10R')`));
  await assertNoOverflow(1440);
  await clickContaining('Diagnósticos secundários', '.vp-secondary-diagnostics > summary');
  await clickContaining('Execuções anteriores e continuações', '.vp-history > summary');
  await until(`[...document.querySelectorAll('.vp-diagnostic details')].every(item => item.open)`);
  await assertNoOverflow(390);
  await assertNoOverflow(1440);

  vpFailNextReport = true;
  await select('select[aria-label="Fonte da coorte"]', 'replay');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('Synthetic report refresh failure')`);
  assert.ok(await evaluate(`!document.querySelector('.vp-progress-copy').textContent.includes('Conclusão:') && document.querySelector('.vp-progress-copy').textContent.includes('Dados preservados após falha de atualização')`));
  assert.ok(await evaluate(`document.querySelector('.vp-conclusion').textContent.includes('Dados preservados de uma execução concluída') && document.querySelector('.vp-conclusion').textContent.includes('nenhum processamento novo foi iniciado')`));
  assert.ok(await evaluate(`document.querySelector('.vp-delta-chart').getAttribute('aria-label').includes('IC 95%: indisponível')`), 'Retained final SVG must suppress CI');
  assert.equal(await evaluate(`[...document.querySelectorAll('.vp-primary tbody tr')].at(-1).lastElementChild.textContent.trim()`), '—', 'Retained final table must suppress the same CI');
  await click('Tentar novamente', '.vp-run-actions button');
  await until(`!document.querySelector('.vp-diagnostic')?.textContent.includes('Synthetic report refresh failure') && document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final')`);
  await select('select[aria-label="Fonte da coorte"]', 'live');
  await until(`document.querySelector('.vp-section-heading')?.textContent.includes('live') && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);

  holdM5 = true;
  await select('select[aria-label="Braço da coorte"]', 'm5');
  await untilServer(() => heldDiagnostic, 'held M5 report');
  await select('select[aria-label="Braço da coorte"]', 'limit');
  await until(`document.querySelector('select[aria-label="Braço da coorte"]').value === 'limit'`);
  const late = heldDiagnostic; heldDiagnostic = null;
  try { late.res.writeHead(200, { 'Content-Type': 'application/json' }); late.res.end(JSON.stringify(late.value)); } catch { /* aborted synthetic response */ }
  await evaluate('new Promise(resolve => setTimeout(resolve, 200))');
  assert.equal(await evaluate(`document.querySelector('select[aria-label="Braço da coorte"]').value`), 'limit');
  assert.ok(await evaluate(`document.querySelector('.vp-delta-chart').getAttribute('aria-label').includes('+0,50R') && !document.querySelector('.vp-delta-chart').getAttribute('aria-label').includes('9,99')`), 'Late M5 response cannot replace the current limit cohort');

  await select('select[aria-label="Fonte da coorte"]', 'replay');
  await until(`document.querySelector('.vp-section-heading')?.textContent.includes('replay') && document.querySelector('.vp-delta-chart')?.getAttribute('aria-label').includes('-0,25R')`);
  await select('select[aria-label="Braço da coorte"]', 'm5');
  await until(`document.querySelector('.vp-section-heading')?.textContent.includes('m5') && document.querySelector('.vp-delta-chart')?.getAttribute('aria-label').includes('+1,25R')`);
  assert.ok(requests.some(url => url.startsWith('/api/ict/vp/diagnostic?') && url.includes('source=replay&kind=m5')));
  await select('select[aria-label="Fonte da coorte"]', 'live');
  await select('select[aria-label="Braço da coorte"]', 'limit');
  await until(`document.querySelector('.vp-section-heading')?.textContent.includes('live') && document.querySelector('.vp-section-heading')?.textContent.includes('limit')`);

  await clickContaining('cobertura insuficiente', '.vp-reason-list button');
  await until(`document.querySelector('.vp-observations .table')?.textContent.includes('excluded-idea') && !document.querySelector('.vp-observations .table')?.textContent.includes('included-idea')`);
  assert.ok(requests.some(url => url.startsWith('/api/ict/vp/diagnostic/observations?') && url.includes('status=excluded') && url.includes('group=insufficient_coverage')));
  assert.ok(await evaluate(`document.querySelector('.vp-observations .table').textContent.includes('cobertura insuficiente')`), 'Excluded idea retains its exclusion explanation');
  await click('excluded-idea', '.vp-idea-link');
  await until(`location.hash === '#ict/excluded-idea'`);
  await until(`document.querySelector('.ict-detail-title')?.textContent.includes('GOLD') && document.querySelector('.ict-lwc canvas') && !document.querySelector('.ict-chart-empty')`);
  await untilServer(() => requests.some(url => url.startsWith('/api/ict/chart?') && url.includes('idea_id=excluded-idea') && url.includes(`vp_run_id=${VP_RUN_ID}`)), 'excluded chart with selected VP run');
  assert.equal(await evaluate(`document.querySelector('.ict-vp-note') !== null`), false);
  const excludedChartRequests = requests.filter(url => url.startsWith('/api/ict/chart?') && url.includes('idea_id=excluded-idea')).length;
  await click('VP anterior');
  await until(`[...document.querySelectorAll('.ict-chart-toolbar button')].find(e => e.textContent === 'VP anterior')?.getAttribute('aria-pressed') === 'true'`);
  await evaluate('new Promise(resolve => setTimeout(resolve, 150))');
  assert.equal(requests.filter(url => url.startsWith('/api/ict/chart?') && url.includes('idea_id=excluded-idea')).length, excludedChartRequests, 'Layer toggle does not refetch an excluded/no-profile chart');
  assert.equal(await evaluate(`document.querySelectorAll('.ict-lwc').length`), 1);
  assert.equal(await evaluate(`document.querySelector('.ict-vp-note') !== null`), false);
  await click('📊 Value Profile');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final')`);
  await clickContaining('Observações e exclusões', '.vp-observations > summary');
  await until(`document.querySelector('.vp-observations')?.open`);
  await click('Todas');
  await until(`document.querySelector('.vp-observations .table')?.textContent.includes('included-idea') && document.querySelector('.vp-observations .table')?.textContent.includes('excluded-idea') && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);
  vpFailNextObservations = true;
  await click('Fora da VA');
  await until(`document.querySelector('.vp-secondary')?.textContent.includes('última resposta válida preservada') && document.querySelector('.vp-secondary')?.textContent.includes('status todos · grupo todos')`);
  assert.ok(await evaluate(`document.querySelector('.vp-observations .table').textContent.includes('included-idea') && document.querySelector('.vp-observations .table').textContent.includes('excluded-idea')`), 'Failed target filter restores the previous valid filter rows');
  assert.equal(await evaluate(`[...document.querySelectorAll('.vp-observation-filters button')].find(e => e.textContent === 'Todas').getAttribute('aria-pressed')`), 'true');
  assert.equal(await evaluate(`[...document.querySelectorAll('.vp-observation-filters button')].find(e => e.textContent === 'Fora da VA').getAttribute('aria-pressed')`), 'false');
  await click('Tentar novamente', '.vp-run-actions button');
  await until(`!document.querySelector('.vp-secondary')?.textContent.includes('última resposta válida preservada') && document.querySelector('.vp-observations .table')?.textContent.includes('included-idea')`);
  await click('Dentro da VA');
  await until(`document.querySelector('.vp-observations .table')?.textContent.includes('included-idea') && !document.querySelector('.vp-observations .table')?.textContent.includes('excluded-idea')`);

  await click('included-idea', '.vp-idea-link');
  await until(`location.hash === '#ict/included-idea'`);
  await until(`document.querySelector('.ict-detail-title')?.textContent.includes('GOLD') && document.querySelector('.ict-lwc canvas') && !document.querySelector('.ict-chart-empty')`);
  await untilServer(() => requests.some(url => url.startsWith('/api/ict/chart?') && url.includes('idea_id=included-idea') && url.includes(`vp_run_id=${VP_RUN_ID}`)), 'included chart with selected VP run');
  assert.equal(await evaluate(`document.querySelectorAll('.ict-lwc').length`), 1, 'VP uses the existing chart instance');
  assert.equal(await evaluate(`[...document.querySelectorAll('.ict-chart-toolbar button')].find(e => e.textContent === 'VP anterior').getAttribute('aria-pressed')`), 'false');
  assert.equal(await evaluate(`document.querySelector('.ict-vp-note') !== null`), false);
  await click('VP anterior');
  await until(`document.querySelector('.ict-vp-note')?.textContent.includes('tick volume proporcional') && document.querySelector('.ict-vp-note')?.textContent.includes('diagnóstico, não liquidez de book')`);
  assert.equal(await evaluate(`[...document.querySelectorAll('.ict-chart-toolbar button')].find(e => e.textContent === 'VP anterior').getAttribute('aria-pressed')`), 'true');
  await assertNoOverflow(1440);
  await captureChart('task-8-included-desktop.png');
  await assertNoOverflow(390);
  await captureChart('task-8-included-mobile.png');

  await evaluate(`(() => { const summary = [...document.querySelectorAll('summary')].find(e => e.textContent.startsWith('Eventos')); summary.click(); })()`);
  await until(`document.querySelector('nav[aria-label="Paginação dos eventos"]').textContent.includes('1–50 de 125')`);
  await click('Próxima');
  await until(`document.querySelector('nav[aria-label="Paginação dos eventos"]').textContent.includes('51–100 de 125')`);
  assert.ok(requests.some(url => url.includes('offset=50') && url.includes('snapshot_id=126')));
  assert.equal(await evaluate(`document.querySelectorAll('.ict-feed-row').length`), 50);
  await click('Próxima');
  await until(`document.querySelector('nav[aria-label="Paginação dos eventos"]').textContent.includes('101–125 de 125')`);
  assert.equal(await evaluate(`[...document.querySelectorAll('button')].find(e => e.textContent === 'Próxima').disabled`), true);
  await click('Estrutura e outros');
  await until(`document.querySelector('.ict-feed').textContent.includes('Fixture estrutura')`);
  assert.equal(await evaluate(`document.querySelectorAll('.ict-feed-row').length`), 1);
  failedFeed = true; await click('Atualizar eventos');
  await until(`document.body.textContent.includes('Fixture temporariamente indisponível')`);
  await click('Tentar novamente');
  await until(`document.querySelector('.ict-feed').textContent.includes('Fixture estrutura')`);
  await assertNoOverflow(390);

  await click('📊 Value Profile');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final') && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);
  await evaluate('window.__vpRunKeyRemovals = 0');
  await select('select[aria-label="Execução do diagnóstico"]', VP_OLD_RUN_ID);
  await until(`document.querySelector('select[aria-label="Execução do diagnóstico"]')?.value === '${VP_OLD_RUN_ID}' && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);
  assert.equal(await evaluate('sessionStorage.getItem(\'ict_vp_run_id\')'), VP_OLD_RUN_ID);
  await clickContaining('Observações e exclusões', '.vp-observations > summary');
  await until(`document.querySelector('.vp-observations .table')?.textContent.includes('older-idea')`);
  await click('older-idea', '.vp-idea-link');
  await until(`location.hash === '#ict/older-idea'`);
  await until(`document.querySelector('.ict-detail-title')?.textContent.includes('GOLD') && document.querySelector('.ict-lwc canvas') && !document.querySelector('.ict-chart-empty')`);
  await untilServer(() => requests.some(url => url.startsWith('/api/ict/chart?') && url.includes('idea_id=older-idea') && url.includes(`vp_run_id=${VP_OLD_RUN_ID}`)), 'older observation chart with its selected VP run');

  await evaluate('window.__vpRunKeyRemovals = 0');
  await click('📊 Value Profile');
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final') && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);
  assert.deepEqual(await evaluate(`({ selected: document.querySelector('select[aria-label="Execução do diagnóstico"]').value, saved: sessionStorage.getItem('ict_vp_run_id'), removals: window.__vpRunKeyRemovals })`), {
    selected: VP_OLD_RUN_ID, saved: VP_OLD_RUN_ID, removals: 0,
  }, 'VP→ICT→VP must restore the older run without a mount-time session deletion');

  await evaluate('window.__vpRunKeyRemovals = 0');
  const beforeReload = requests.length;
  await send('Page.reload', { ignoreCache: true });
  await until(`document.querySelector('.vp-diagnostic')?.textContent.includes('resultado final') && !document.querySelector('.vp-run-actions')?.textContent.includes('Atualizando')`);
  assert.deepEqual(await evaluate(`({ hash: location.hash, selected: document.querySelector('select[aria-label="Execução do diagnóstico"]').value, saved: sessionStorage.getItem('ict_vp_run_id'), removals: window.__vpRunKeyRemovals })`), {
    hash: '#vp', selected: VP_OLD_RUN_ID, saved: VP_OLD_RUN_ID, removals: 0,
  }, 'Reloading #vp must keep the older run and never delete its session key');
  assert.ok(requests.slice(beforeReload).some(url => url.startsWith('/api/ict/vp/diagnostic?') && url.includes(`run_id=${VP_OLD_RUN_ID}`)), 'Reload requests the restored older run');
  await clickContaining('Observações e exclusões', '.vp-observations > summary');
  await clickContaining('Diagnósticos secundários', '.vp-secondary-diagnostics > summary');
  await clickContaining('Execuções anteriores e continuações', '.vp-history > summary');
  await until(`[...document.querySelectorAll('.vp-diagnostic details')].every(item => item.open)`);
  await assertNoOverflow(390);

  assert.equal(exceptions.length, 0, JSON.stringify(exceptions));
  console.log(JSON.stringify({ ok: true, browser: executable, fixtures_only: true, assertions: ['lazy-navigation', 'failed-chunk-reload-recovery', 'direct-vp-lazy-error-recovery', 'vp-empty-start-offline-queue', 'vp-secondary-details-start-closed', 'vp-active-real-progress', 'vp-completed-exclusions-and-accessible-chart', 'vp-cohort-switching', 'vp-late-response-safety', 'vp-retained-final-effective-partial', 'vp-filter-failure-provenance', 'vp-observation-filters-and-open-idea', 'included-chart-profile-fixture', 'vp-run-forwarding-and-opt-in-overlay', 'vp-excluded-chart-reason-and-no-overlay', 'vp-single-chart-desktop-mobile-captures', 'feed-125-items-3-pages', 'snapshot-query', 'category-filter', 'failure-retry', 'desktop-1440px-no-overflow', 'mobile-390px-no-overflow', 'vp-mobile-390px-open-details-no-overflow', 'vp-two-run-observation-chart-return-reload-continuity', 'vp-mount-never-deletes-saved-run', 'zero-runtime-exceptions'], api_requests: requests.filter(url => url.startsWith('/api/ict/alerts')), vp_requests: requests.filter(url => url.startsWith('/api/ict/vp/')), vp_post: postBodies, screenshots }, null, 2));
} finally {
  if (heldDiagnostic) { try { heldDiagnostic.res.end(); } catch { /* already aborted */ } }
  if (socket?.readyState === WebSocket.OPEN) { try { await send('Browser.close', {}, null); } catch { /* owned browser already closed */ } socket.close(); }
  browser?.kill(); // Only this invocation's isolated child, never an existing browser.
  server.closeAllConnections(); server.close();
  // Chrome may hold profile files briefly on Windows; leave temp artifacts if locked.
  try { await fs.rm(directory, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch { /* temp profile retained */ }
}
