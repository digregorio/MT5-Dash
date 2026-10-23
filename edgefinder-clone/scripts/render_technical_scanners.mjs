/* Render the two Technical Scanners pages to static markup and report what a
 * DOM assertion can see: the printed momentum matrix (values + fills), the live
 * SMA chips, the redrawn volatility bars/labels and both parity summaries.
 *
 * Usage: node scripts/render_technical_scanners.mjs <payload-dir>
 *   <payload-dir> holds momentum.json and volatility.json (API payloads).
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_technical_scanners.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const strip = value => value
  .replace(/&#x27;/g, "'").replace(/&quot;/g, '"')
  .replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&#215;/g, '×')
  .replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const pages = await server.ssrLoadModule('/src/TechnicalScanners.jsx');
  const result = {};
  for (const [name, Component] of [['momentum', pages.MomentumHeatmapPage], ['volatility', pages.VolatilityHeatmapPage]]) {
    const html = renderToStaticMarkup(React.createElement(Component, { data: read(name) }));
    const rows = html.split('<tr').slice(1).map(chunk => chunk.split('</tr>')[0]);
    const parsedRows = rows.map(chunk => [...chunk.matchAll(/<td([^>]*)>([\s\S]*?)<\/td>/g)].map(match => {
      const attrs = match[1];
      const style = (attrs.match(/style="([^"]*)"/) || [])[1] || '';
      return { value: strip(match[2].replace(/<[^>]+>/g, ' ')), style };
    })).filter(cells => cells.length);
    result[name] = {
      tables: (html.match(/<table/g) || []).length,
      rows: parsedRows.length,
      printedRows: parsedRows.slice(0, 24),
      bars: (html.match(/class="ts-bar(?: ts-bar-labelled)?"/g) || []).length,
      labels: (html.match(/class="ts-bar-label"/g) || []).length,
      ticks: (html.match(/class="ts-tick"/g) || []).length,
      band: html.includes('class="ts-band"'),
      liveSma: (html.match(/class="ts-sma ts-sma-/g) || []).length,
      statuses: (html.match(/class="sb-entry sb-entry-[a-z-]+"/g) || []),
      loading: html.includes('macro-loading'),
      summary: strip((html.match(/<summary>([\s\S]*?)<\/summary>/) || [])[1] || ''),
      text: strip(html.replace(/<[^>]+>/g, ' ')),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
