import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import vm from 'node:vm';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { transformWithOxc } from 'vite';

// Render the actual StatusBar and Badge, without starting the page's effects.
const page = fs.readFileSync('src/pages/IctAlerts.jsx', 'utf8');
const lib = fs.readFileSync('src/lib.jsx', 'utf8');
const badge = lib.split('\n').find(line => line.startsWith('export const Badge =')).replace('export ', '');
const status = page.slice(page.indexOf('function StatusBar('), page.indexOf('\nfunction Feed('));
const { code } = await transformWithOxc(badge + '\n' + status, 'status.jsx', { jsx: { runtime: 'classic' } });
const context = vm.createContext({ React, ACTIVE: [] });
vm.runInContext(code, context);
const render = heartbeat => renderToStaticMarkup(React.createElement(context.StatusBar, {
  health: { worker: { state: 'RUNNING' }, worker_heartbeat: heartbeat },
}));

test('expired heartbeat is visible and recorded RUNNING is not green liveness', () => {
  const html = render({ status: 'stale', age_seconds: 7200 });
  assert.match(html, /heartbeat expirado/);
  assert.match(html, /RUNNING/); // Preserve the last recorded state, not a fabricated STOPPED.
  assert.doesNotMatch(html, /badge-ok[^>]*>RUNNING/);
});

test('fresh and unknown heartbeats are distinct from the recorded process state', () => {
  assert.match(render({ status: 'fresh', age_seconds: 0 }), /heartbeat recente/);
  const unknown = render(undefined);
  assert.match(unknown, /heartbeat desconhecido/);
  assert.doesNotMatch(unknown, /badge-ok[^>]*>RUNNING/);
});
