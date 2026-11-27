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
const requests = [], exceptions = [];
let failedFeed = false, failedChunk = true;
const fixtureItems = Array.from({ length: 125 }, (_, i) => ({ id: 125 - i, type: 'IDEA_ARMED', created_at: '2026-11-27T10:00:00Z', message: `Fixture ideia ${125 - i}` }));
const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://localhost');
  requests.push(url.pathname + url.search);
  if (req.method !== 'GET') { res.writeHead(403); res.end('Read-only fixture'); return; }
  if (/\/assets\/IctAlerts-/.test(url.pathname) && failedChunk) {
    failedChunk = false; res.writeHead(503); res.end('Synthetic chunk load failure'); return;
  }
  if (url.pathname === '/health' || url.pathname.startsWith('/api/')) {
    let value = {};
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
  const result = await evaluate(`(async () => { const deadline = Date.now() + 10000; while (Date.now() < deadline) { if (${expression}) return true; await new Promise(r => setTimeout(r, 50)); } return false; })()`);
  if (!result) console.error(JSON.stringify({ body: await evaluate('document.body.innerText'), exceptions, requests }, null, 2));
  assert.ok(result, `Timed out: ${expression}`);
}
async function click(text, selector = 'button') {
  assert.ok(await evaluate(`(() => { const element = [...document.querySelectorAll(${JSON.stringify(selector)})].find(e => e.textContent.trim() === ${JSON.stringify(text)}); if (!element || element.disabled) return false; element.click(); return true; })()`), `Clickable: ${text}`);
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
  await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: false });
  const mobileOverflow = await evaluate(`document.documentElement.scrollWidth > window.innerWidth`);
  if (mobileOverflow) console.error(JSON.stringify(await evaluate(`[...document.querySelectorAll('body *')].map(e => ({tag:e.tagName, cls:e.className, x:e.getBoundingClientRect().x, right:e.getBoundingClientRect().right, width:e.getBoundingClientRect().width})).filter(e => e.right > innerWidth + 1).slice(0,30)`), null, 2));
  assert.equal(mobileOverflow, false, 'No horizontal viewport overflow on 390px fixture');
  assert.equal(exceptions.length, 0, JSON.stringify(exceptions));
  console.log(JSON.stringify({ ok: true, browser: executable, fixtures_only: true, assertions: ['lazy-navigation', 'failed-chunk-reload-recovery', 'feed-125-items-3-pages', 'snapshot-query', 'category-filter', 'failure-retry', 'mobile-390px-no-overflow', 'zero-runtime-exceptions'], api_requests: requests.filter(url => url.startsWith('/api/ict/alerts')) }, null, 2));
} finally {
  if (socket?.readyState === WebSocket.OPEN) { try { await send('Browser.close', {}, null); } catch { /* owned browser already closed */ } socket.close(); }
  browser?.kill(); // Only this invocation's isolated child, never an existing browser.
  server.closeAllConnections(); server.close();
  // Chrome may hold profile files briefly on Windows; leave temp artifacts if locked.
  try { await fs.rm(directory, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 }); } catch { /* temp profile retained */ }
}
