/* Render the five Macro Scanners pages to static markup and report what a DOM
 * assertion can see: gauge cards, table rows, chart presence and the absence of
 * loading/fallback panels.  Used by tests/test_macro_scanners_render.py.
 *
 * Usage: node scripts/render_macro_scanners.mjs <payload-dir>
 *   <payload-dir> holds eco_strength.json, eco_surprise.json,
 *   stock_surprise.json, real_yield.json and carry.json, each the API payload.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_macro_scanners.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const pages = await server.ssrLoadModule('/src/MacroScanners.jsx');
  const cases = [
    ['eco-strength', pages.EcoStrengthPage, { data: read('eco_strength') }],
    ['eco-surprise', pages.EcoSurprisePage, { data: read('eco_surprise') }],
    ['stock-surprise', pages.StockSurprisePage, { data: read('stock_surprise') }],
    ['real-yield', pages.RealYieldHistoryPage,
      { data: read('real_yield'), strength: read('eco_strength') }],
    ['carry', pages.CarryTradePage, { data: read('carry') }],
  ];
  const result = {};
  for (const [name, Component, props] of cases) {
    const html = renderToStaticMarkup(React.createElement(Component, props));
    const count = pattern => (html.match(pattern) || []).length;
    result[name] = {
      bytes: html.length,
      gauges: count(/class="macro-gauge"/g),
      rows: count(/<tr/g),
      tables: count(/<table/g),
      charts: count(/class="macro-chart/g),
      loading: html.includes('macro-loading'),
      genericReport: html.includes('No source data returned'),
      hasTitle: html.includes('class="macro-title"'),
      text: html.replace(/<[^>]+>/g, ' ')
        .replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&')
        .replace(/\s+/g, ' ').trim(),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
