/* Render the Asset Scorecard canvas to static markup and report, per pack, what
 * a DOM assertion can see: every macro row (label, economy tag, chip, printed
 * cells, row tooltip) and the score-history chart (bars, bands, stored count).
 *
 * Usage: node scripts/render_asset_scorecard.mjs <payload-dir>
 *   <payload-dir> holds one <SYMBOL>.json scorecard pack per asset.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_asset_scorecard.mjs <payload-dir>');
  process.exit(2);
}

const text = value => value
  .replace(/<[^>]+>/g, ' ')
  .replace(/&#x27;/g, "'").replace(/&quot;/g, '"')
  .replace(/&gt;/g, '>').replace(/&lt;/g, '<')
  .replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();
const attr = (chunk, name) => {
  const match = chunk.match(new RegExp(`\\s${name}="([^"]*)"`));
  return match ? text(match[1]) : null;
};

function extract(html) {
  const rows = [];
  for (const match of html.matchAll(/<div class="ef-row"([^>]*)>([\s\S]*?)<\/div>/g)) {
    const inner = match[2];
    const label = inner.match(/<span class="ef-row-label">([\s\S]*?)<\/span>/);
    if (!label) continue;
    const region = label[1].match(/<i class="ef-region"[^>]*>([^<]*)<\/i>/);
    const cells = [...inner.matchAll(/<span class="ef-cell([^"]*)"[^>]*>([\s\S]*?)<\/span>/g)].map(cell => text(cell[2]));
    const chip = inner.match(/<span class="ef-cell ef-sentiment ([^"]*)"/);
    rows.push({
      label: text(label[1].replace(/<i[\s\S]*?<\/i>/g, '')),
      region: region ? text(region[1]) : null,
      chip: cells[0] ?? null,
      chipTone: chip ? chip[1] : null,
      cells: cells.slice(1),
      title: attr(`<div${match[1]}>`, 'title'),
    });
  }
  const chart = (html.match(/<div class="ef-chart ef-score-history"[\s\S]*?<\/svg>/) || [''])[0];
  const bars = [...chart.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" fill="#bdbdbd" stroke="#d9d9d9"[^>]*><title>([\s\S]*?)<\/title>/g)]
    .map(match => ({ y: Number(match[2]), height: Number(match[4]), title: text(match[5]) }));
  const bands = [...chart.matchAll(/<rect x="21" y="([\d.]+)" width="433" height="([\d.]+)" fill="(#3f48cc|#ee6262)"/g)]
    .map(match => ({ fill: match[3], top: Number(match[1]), height: Number(match[2]) }));
  const stored = (chart.match(/(\d+) of (\d+) sessions stored/) || []).slice(1).map(Number);
  return { rows, bars, bands, stored, symbolTitle: text((html.match(/aria-label="Symbol"[^>]*>[\s\S]*?<option[^>]*selected[^>]*>([^<]*)/) || [])[1] || '') };
}

const server = await createServer({ server: { middlewareMode: true }, appType: 'custom', logLevel: 'error' });
try {
  const module = await server.ssrLoadModule('/src/Scorecard.jsx');
  const Canvas = module.default;
  const result = {};
  for (const file of fs.readdirSync(payloadDir).filter(name => name.endsWith('.json')).sort()) {
    const pack = JSON.parse(fs.readFileSync(path.join(payloadDir, file), 'utf8'));
    const html = renderToStaticMarkup(React.createElement(Canvas, { pack, history: null, onSelect: () => {} }));
    result[path.basename(file, '.json')] = extract(html);
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
