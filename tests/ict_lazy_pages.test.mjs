import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

test('secondary tabs have dynamic import boundaries and an accessible Suspense inside error isolation', () => {
  const source = fs.readFileSync('src/main.jsx', 'utf8');
  for (const name of ['Analysis', 'IctAlerts', 'ValueProfile', 'Strategies', 'Context', 'NewsCalendar', 'SoundSettings', 'AiCommand']) {
    assert.ok(source.includes(`lazy(() => import('./pages/${name}.jsx'))`), name);
    assert.ok(!source.includes(`import ${name} from`), name);
  }
  assert.match(source, /<TabErrorBoundary key=\{tab\}>\s*<Suspense fallback=\{<div role="status"/);
  assert.match(source, /<\/Suspense>\s*<\/TabErrorBoundary>/);
});
