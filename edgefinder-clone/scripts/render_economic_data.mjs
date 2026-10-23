/* Render the Economic Data pages to static markup and report what a DOM
 * assertion can see: headline cards, captured rows, live rows, the
 * reconciliation panel and the absence of loading/fallback states.
 *
 * Usage: node scripts/render_economic_data.mjs <payload-dir>
 *   <payload-dir> holds index.json plus <slug>.json for each rendered page.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_economic_data.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const pages = await server.ssrLoadModule('/src/EconomicData.jsx');
  const cases = [
    ['index', pages.EconomicDataIndexPage, { data: read('index'), navigate: () => {} }],
    ['nfp', pages.EconomicDataPage, { data: read('nfp'), navigate: () => {} }],
    ['cpi', pages.EconomicDataPage, { data: read('cpi'), navigate: () => {} }],
    ['interest-rates', pages.EconomicDataPage, { data: read('interest_rates'), navigate: () => {} }],
    ['global-housing-prices', pages.EconomicDataPage, { data: read('global_housing_prices'), navigate: () => {} }],
    ['credit-spreads', pages.EconomicDataPage, { data: read('credit_spreads'), navigate: () => {} }],
    ['adp', pages.EconomicDataPage, { data: read('adp'), navigate: () => {} }],
    ['gdp-growth-forecast', pages.EconomicDataPage, { data: read('gdp_growth_forecast'), navigate: () => {} }],
  ];
  const result = {};
  for (const [name, Component, props] of cases) {
    const html = renderToStaticMarkup(React.createElement(Component, props));
    const count = pattern => (html.match(pattern) || []).length;
    result[name] = {
      bytes: html.length,
      rows: count(/<tr/g),
      tables: count(/<table/g),
      headlineCards: count(/class="econ-headline-card/g),
      indexCards: count(/class="econ-index-card"/g),
      storePanels: count(/Store series/g),
      reconciliation: html.includes('Captured × store'),
      loading: html.includes('macro-loading'),
      placeholder: html.includes('coming soon'),
      hasTitle: html.includes('class="macro-title"'),
      text: html.replace(/<[^>]+>/g, ' ')
        .replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&')
        .replace(/&#215;/g, '×').replace(/\s+/g, ' ').trim(),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
