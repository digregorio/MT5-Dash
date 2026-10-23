/* Render the five Others pages to static markup and report what a DOM
 * assertion can see: the 54 heatmap cards and bars, the 38 day-cards with 44
 * events, the 18 metric rows and 12 quotes, the 28 decoded risk points and the
 * 24 + 6 printed AI rows.
 *
 * Usage: node scripts/render_others.mjs <payload-dir>
 *   <payload-dir> holds market-heatmap.json, economic-calendar.json,
 *   data-updates-log.json, geopolitical-risk.json and ai-news.json.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_others.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const strip = value => value
  .replace(/&#x27;/g, "'").replace(/&quot;/g, '"')
  .replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&#215;/g, '×')
  .replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const count = (html, pattern) => (html.match(pattern) || []).length;
const allTables = (html, className) => [...html.matchAll(new RegExp(`<table class="[^"]*${className}[^"]*">[\\s\\S]*?</table>`, 'g'))];
const tableRows = (html, className) => {
  const match = allTables(html, className)[0];
  return match ? count(match[0], /<tr/g) - 1 : 0;
};
/* The AI News page has two tables with the same class: asset rows then news. */
const newsTableRows = html => {
  const tables = allTables(html, 'ow-news-table');
  return tables[1] ? count(tables[1][0], /<tr/g) - 1 : 0;
};

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const pages = await server.ssrLoadModule('/src/OthersPages.jsx');
  const result = {};
  const cases = [
    ['market', pages.OthersMarketHeatmapPage, read('market-heatmap'), {}],
    ['calendar', pages.OthersEconomicCalendarPage, read('economic-calendar'), {}],
    ['updates', pages.OthersUpdatesLogPage, read('data-updates-log'), {}],
    ['geopolitical', pages.OthersGeopoliticalRiskPage, read('geopolitical-risk'),
      { onGenerate: () => {}, busy: false, error: '' }],
    ['ai', pages.OthersAiNewsPage, read('ai-news'), { onGenerate: () => {}, busy: false, error: '' }],
  ];
  for (const [name, Component, data, extra] of cases) {
    const html = renderToStaticMarkup(React.createElement(Component, { data, ...extra }));
    result[name] = {
      cards: count(html, /class="ow-card ow-status-/g),
      bars: count(html, /class="ow-bar"/g),
      days: count(html, /class="ow-day/g),
      today: count(html, /ow-today/g),
      events: count(html, /class="ow-event"/g),
      tones: count(html, /class="ow-tone-/g),
      storeChips: count(html, /class="ow-store ow-store-/g),
      ages: count(html, /class="ow-age ow-age-/g),
      metricRows: tableRows(html, 'ow-log-table'),
      quoteRows: tableRows(html, 'ow-quote-table'),
      points: count(html, /class="ow-point"/g),
      thresholdLines: count(html, /class="ow-threshold /g),
      assetRows: tableRows(html, 'ow-news-table'),
      newsRows: newsTableRows(html),
      aiButtons: count(html, /<button[^>]*>Generate/g),
      disabledButtons: count(html, /<button[^>]*disabled=""/g),
      loading: html.includes('macro-loading'),
      // The parity Notes block is the last <details> on every page.
      summary: strip([...html.matchAll(/<summary>([\s\S]*?)<\/summary>/g)].at(-1)?.[1] || ''),
      text: strip(html.replace(/<[^>]+>/g, ' ')),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
