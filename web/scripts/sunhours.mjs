// Sonnenstunden aller Felsen eines exportierten Datensatzes – mit genau derselben Rechnung wie die
// Web-App (src/solar.js), damit der Datensatz-Vergleich (pipeline/compare_datasets.py) die Werte
// verwendet, die man auch im Dashboard sieht.
//
// Aufruf (aus dem Repo-Wurzelordner):
//   node web/scripts/sunhours.mjs web/public/data      data/sunhours_dav.csv
//   node web/scripts/sunhours.mjs web/public/data/fj   data/fj/sunhours_fj.csv
//
// Ausgabe-CSV je Fels: id, dann für jeden Stichtag (21.3., 21.6., 21.12.) und jede Variante
// (g = nur Gelände, w = mit Wald) die Sonnenstunden im Flächenmittel (alle Höhenstufen) und am Wandfuß.
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { dayCurve, daySummary, prepareDetail } from '../src/solar.js';

const [dir, out] = process.argv.slice(2);
if (!dir || !out) {
  console.error('Aufruf: node web/scripts/sunhours.mjs <datenordner> <ausgabe.csv>');
  process.exit(1);
}

const DAYS = [['mar', '2026-03-21'], ['jun', '2026-06-21'], ['dec', '2026-12-21']];
const VARIANTS = [['g', false], ['w', true]];
const STEP = 10;                       // Minuten; ±5 min Genauigkeit genügt für den Vergleich

const { crags } = JSON.parse(readFileSync(join(dir, 'crags.json'), 'utf8'));
const cols = ['id'];
for (const [d] of DAYS) for (const [v] of VARIANTS) cols.push(`${d}_${v}`, `${d}_${v}_foot`);
const lines = [cols.join(',')];

let n = 0;
for (const c of crags) {
  if (c.sunRow == null) continue;      // ohne Horizont keine Besonnungsrechnung
  const detail = prepareDetail(JSON.parse(readFileSync(join(dir, 'crags', `${c.id}.json`), 'utf8')));
  const row = [c.id];
  for (const [, iso] of DAYS) {
    for (const [, forest] of VARIANTS) {
      const curve = dayCurve(detail, iso, forest, STEP);
      row.push(daySummary(curve, STEP).hours.toFixed(2), daySummary(curve, STEP, 0.1, 0).hours.toFixed(2));
    }
  }
  lines.push(row.join(','));
  if (++n % 100 === 0) console.error(`${n} Felsen …`);
}
writeFileSync(out, lines.join('\n') + '\n');
console.error(`${n} Felsen -> ${out}`);
