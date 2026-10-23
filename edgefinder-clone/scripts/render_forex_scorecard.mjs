/* Render the Forex Scorecard canvas to static markup and report what a DOM
 * assertion can see, per pack: the six headline cards (title, word, tone), the
 * seven lighthouse gauges (label, value, ring colours, dash offsets), every
 * label/word table, the EdgeFinder Bias cell, the volatility table, the score
 * chart's bars and date labels, the Symbol control and the UTC TIME cell.
 *
 * Usage: node scripts/render_forex_scorecard.mjs <payload-dir>
 *   <payload-dir> holds one <SYMBOL>.json scorecard pack per pair.
 */
import fs from 'node:fs';
import path from 'node:path';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { createServer } from 'vite';

const payloadDir = process.argv[2];
if (!payloadDir) {
  console.error('usage: node scripts/render_forex_scorecard.mjs <payload-dir>');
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
const tone = classes => (classes.match(/fx-tone-([a-z]+)/) || [])[1] || null;

function extract(html) {
  const headlines = [...html.matchAll(/<h2 class="fx-head-title">([\s\S]*?)<\/h2><div class="fx-head-word ([^"]*)">([\s\S]*?)<\/div>/g)]
    .map(match => ({ title: text(match[1]), word: text(match[3]), tone: tone(match[2]) }));
  const gauges = [...html.matchAll(/<div class="fx-gauge"[^>]*>([\s\S]*?)<\/div>/g)].map(match => {
    const open = match[0].slice(0, match[0].indexOf('>') + 1);
    const circles = [...match[1].matchAll(/<circle[^>]*>/g)].map(circle => ({
      stroke: attr(circle[0], 'stroke'),
      radius: Number(attr(circle[0], 'r')),
      dasharray: Number(attr(circle[0], 'stroke-dasharray')),
      dashoffset: Number(attr(circle[0], 'stroke-dashoffset')),
    }));
    const value = (match[1].match(/<span class="fx-gauge-value[^"]*"[^>]*>([\s\S]*?)<\/span>/) || [])[1];
    return { label: attr(open, 'aria-label'), value: value == null ? null : text(value), circles };
  });
  const tables = {};
  for (const match of html.matchAll(/<table class="fx-rows[^"]*"[^>]*>([\s\S]*?)<\/table>/g)) {
    const caption = text((match[1].match(/<caption[^>]*>([\s\S]*?)<\/caption>/) || [])[1] || '');
    tables[caption] = [...match[1].matchAll(/<tr[^>]*>\s*<th[^>]*>([\s\S]*?)<\/th>\s*<td class="([^"]*)">([\s\S]*?)<\/td>/g)]
      .map(row => ({ label: text(row[1]), word: text(row[3]), tone: tone(row[2]) }));
  }
  const bias = html.match(/<div class="fx-bias-word ([^"]*)">([\s\S]*?)<\/div>/);
  const chart = (html.match(/<div class="fx-chart"[\s\S]*?<\/svg>/) || [''])[0];
  const bars = [...chart.matchAll(/<rect x="([\d.]+)" y="([\d.]+)" width="([\d.]+)" height="([\d.]+)" fill="#ffffff" stroke="#000000"[^>]*><title>([\s\S]*?)<\/title>/g)]
    .map(match => ({ x: Number(match[1]), y: Number(match[2]), width: Number(match[3]), height: Number(match[4]), title: text(match[5]) }));
  const bands = [...chart.matchAll(/<rect x="25" y="([\d.]+)" width="358" height="([\d.]+)" fill="(#ee6262|#3f48cc)" fill-opacity="0.5"/g)]
    .map(match => ({ fill: match[3], top: Number(match[1]), height: Number(match[2]) }));
  const dateLabels = [...chart.matchAll(/<text[^>]*text-anchor="end"[^>]*>([^<]*)<\/text>/g)].map(match => text(match[1]));
  const button = html.match(/<button[^>]*class="fx-symbol"[^>]*>([\s\S]*?)<\/button>/);
  const utc = html.match(/<div class="fx-utc"[^>]*>([\s\S]*?)<\/div>/);
  return {
    headlines,
    gauges,
    tables,
    bias: bias ? { word: text(bias[2]), tone: tone(bias[1]) } : null,
    bars,
    bands,
    dateLabels,
    chartCount: text((html.match(/<span class="fx-chart-count">([\s\S]*?)<\/span>/) || [])[1] || ''),
    symbolButton: button ? { text: text(button[1]), expanded: attr(button[0], 'aria-expanded'), popup: attr(button[0], 'aria-haspopup') } : null,
    listbox: html.includes('role="listbox"'),
    utc: utc ? text(utc[1]) : null,
    status: text((html.match(/<span class="ef-status-title">([\s\S]*?)<\/span>/) || [])[1] || ''),
    hasTargets: /Target 1/.test(html),
    text: text(html),
  };
}

const server = await createServer({
  server: { middlewareMode: true },
  appType: 'custom',
  logLevel: 'error',
});

try {
  const module = await server.ssrLoadModule('/src/ForexScorecard.jsx');
  const Canvas = module.default;
  const result = {};
  for (const file of fs.readdirSync(payloadDir).filter(name => name.endsWith('.json')).sort()) {
    const pack = JSON.parse(fs.readFileSync(path.join(payloadDir, file), 'utf8'));
    const html = renderToStaticMarkup(React.createElement(Canvas, { pack, symbols: ['EURUSD', 'GBPUSD'], onSelect: () => {} }));
    result[path.basename(file, '.json')] = extract(html);
  }
  console.log(JSON.stringify(result));
} finally {
  await server.close();
}
