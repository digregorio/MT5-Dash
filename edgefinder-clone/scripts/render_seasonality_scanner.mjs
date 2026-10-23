/* Render the Seasonality Scanners pages to static markup and report what a DOM
 * assertion can see: the printed rows, the live overlay columns, the chart and
 * the declared gaps.
 *
 * Usage: node scripts/render_seasonality_scanner.mjs <payload-dir>
 *   <payload-dir> holds monthly-seasonality.json and annual-seasonality.json.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_seasonality_scanner.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const { SeasonalityScannerPage } = await server.ssrLoadModule('/src/SeasonalityScanner.jsx');
  const result = {};
  for (const name of ['monthly-seasonality', 'annual-seasonality']) {
    const html = renderToStaticMarkup(React.createElement(SeasonalityScannerPage, { data: read(name) }));
    const count = pattern => (html.match(pattern) || []).length;
    result[name] = {
      title: (html.match(/class="macro-title">([^<]+)</) || [])[1] || null,
      rows: count(/<tr>/g),
      tables: count(/<table/g),
      charts: count(/class="season-chart"/g),
      statusChips: count(/class="season-status/g),
      loading: html.includes('macro-loading'),
      declaresGap: html.includes('Captured, not rebuilt.'),
      text: html.replace(/<[^>]+>/g, ' ')
        .replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&')
        .replace(/&#215;/g, '×').replace(/\s+/g, ' ').trim(),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
