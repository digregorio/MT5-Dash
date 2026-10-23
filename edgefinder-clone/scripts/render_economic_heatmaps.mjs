/* Render the recreated Economic Heatmap pages to static markup and report what
 * a DOM assertion can see: gauge cards, table rows, the printed statuses and
 * the absence of loading/fallback panels.  Used by
 * tests/test_economic_heatmaps_render.py.
 *
 * Usage: node scripts/render_economic_heatmaps.mjs <payload-dir>
 *   <payload-dir> holds <region>.json, each the /releases payload.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_economic_heatmaps.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const page = await server.ssrLoadModule('/src/components/EconomicHeatmap.jsx');
  const regions = ['us', 'uk', 'cn', 'ca'];
  const result = {};
  for (const name of regions) {
    const payload = read(name);
    const html = renderToStaticMarkup(React.createElement(page.EconomicHeatmap, {
      reference: payload,
      heatmap: null,
      region: payload.region,
      setRegion: () => {},
    }));
    const count = pattern => (html.match(pattern) || []).length;
    result[name] = {
      bytes: html.length,
      gauges: count(/class="macro-gauge"/g),
      tables: count(/<table/g),
      rows: count(/<tr/g),
      heatRows: count(/class="heat-row/g),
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
