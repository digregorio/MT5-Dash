/* Render the Scenario Backtests page to static markup and report what a DOM
 * assertion can see: the printed matrix cells (value + inline fill), the live
 * columns, the per-row status chips and the parity summary.
 *
 * Usage: node scripts/render_scenario_backtests.mjs <payload-dir>
 *   <payload-dir> holds sp500.json and gold.json: the API payloads for US500 and
 *   XAUUSD.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_scenario_backtests.mjs <payload-dir>');
  process.exit(2);
}

const read = name => JSON.parse(fs.readFileSync(path.join(payloadDir, `${name}.json`), 'utf8'));
const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

const strip = value => value
  .replace(/&#x27;/g, "'").replace(/&quot;/g, '"')
  .replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&#215;/g, '×')
  .replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

try {
  const { default: ScenarioBacktestsPage } = await server.ssrLoadModule('/src/ScenarioBacktests.jsx');
  const result = {};
  const cases = [
    ['sp500', read('sp500'), 'US500'],
    ['gold', read('gold'), 'XAUUSD'],
  ];
  for (const [name, data, symbol] of cases) {
    const html = renderToStaticMarkup(React.createElement(ScenarioBacktestsPage, {
      data,
      symbols: [{ symbol: data.symbol, page_symbol: data.page_symbol }],
      symbol,
      onSelectSymbol: () => {},
      category: '',
      setCategory: () => {},
      scenarioKey: '',
      setScenarioKey: () => {},
    }));
    const rows = html.split('<tr').slice(1).map(chunk => chunk.split('</tr>')[0]);
    const parsedRows = rows.map(chunk => [...chunk.matchAll(/<td([^>]*)>([\s\S]*?)<\/td>/g)].map(match => {
      const attrs = match[1];
      const style = (attrs.match(/style="([^"]*)"/) || [])[1] || '';
      return { value: strip(match[2].replace(/<[^>]+>/g, ' ')), style };
    })).filter(cells => cells.length);
    result[name] = {
      tables: (html.match(/<table/g) || []).length,
      rows: parsedRows.length,
      matrixRows: (html.split('</table>')[0].match(/<tr/g) || []).length - 1,
      statuses: (html.match(/class="sb-entry sb-entry-[a-z-]+"/g) || []),
      printedCells: parsedRows.slice(0, 18).map(cells => cells.slice(0, 7)),
      loading: html.includes('sb-loading'),
      summary: strip((html.match(/<summary>([\s\S]*?)<\/summary>/) || [])[1] || ''),
      text: strip(html.replace(/<[^>]+>/g, ' ')),
    };
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
