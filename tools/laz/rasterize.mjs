// Eine LAZ-Kachel (1 × 1 km) in Raster (Standard 0,5 m) überführen.
//
// Aufruf: node tools/laz/rasterize.mjs <kachel.laz> <ausgabe.bin> <x0> <y0> [res=0.5] [size=1000]
//   x0/y0 = linke untere Ecke der Kachel (m, EPSG:25832).
// Ausgabe: N×N Float32-Raster hintereinander (Zeile 0 = Norden), little endian:
//   0 ground  höchster Bodenpunkt (Kl. 2)                         (NaN = leer)
//   1 rock    höchster Kl.-20-Punkt mit genau einer Rückstrahlung (Fels-Kandidat)
//   2 dsm     höchster Punkt überhaupt (Oberflächenmodell inkl. Vegetation)
//   3 last20  höchste letzte Rückstrahlung Kl. 20 (Fels unter Kronendach)
//   4 nsingle Anzahl Kl.-20-Einzelrückstrahlungen
//   5 nmulti  Anzahl Kl.-20-Punkte aus Mehrfachrückstrahlungen, nicht letzte (Vegetation)
//   6 nbuild  Anzahl Gebäudepunkte (Kl. 6)
//   7 nlast20 Anzahl letzte Rückstrahlungen Kl. 20 (inkl. Einzel)
//   8 nground Anzahl Bodenpunkte (Kl. 2)
// Python (pipeline/lidar_raster.py) macht daraus GeoTIFFs.
import { readFileSync, writeFileSync } from 'node:fs';
import { create } from 'laz-perf';

const [file, out, x0s, y0s, ress, sizes] = process.argv.slice(2);
const x0 = Number(x0s), y0 = Number(y0s);
const res = Number(ress ?? 0.5), size = Number(sizes ?? 1000);
const N = Math.round(size / res);

const buf = readFileSync(file);
const hv = new DataView(buf.buffer, buf.byteOffset);
const verMinor = hv.getUint8(25);
const fmt = hv.getUint8(104) & 0x3f;
const n = verMinor >= 4 ? Number(hv.getBigUint64(247, true)) : hv.getUint32(107, true);
const sc = [131, 139, 147].map((o) => hv.getFloat64(o, true));
const of = [155, 163, 171].map((o) => hv.getFloat64(o, true));
const ext = fmt >= 6;

const NN = N * N;
const ground = new Float32Array(NN).fill(-Infinity);
const rock = new Float32Array(NN).fill(-Infinity);
const dsm = new Float32Array(NN).fill(-Infinity);
const last20 = new Float32Array(NN).fill(-Infinity);
const nlast20 = new Float32Array(NN);
const nground = new Float32Array(NN);
const nsingle = new Float32Array(NN);
const nmulti = new Float32Array(NN);
const nbuild = new Float32Array(NN);

const lp = await create();
const fp = lp._malloc(buf.length);
lp.HEAPU8.set(buf, fp);
const laz = new lp.LASZip();
laz.open(fp, buf.length);
const len = laz.getPointLength();
const pp = lp._malloc(len);
const dv = new DataView(lp.HEAPU8.buffer); // Heap wächst nach den mallocs nicht mehr
const xMax = x0 + size, yMax = y0 + size;
for (let i = 0; i < n; i++) {
  laz.getPoint(pp);
  const x = dv.getInt32(pp, true) * sc[0] + of[0];
  const y = dv.getInt32(pp + 4, true) * sc[1] + of[1];
  if (x < x0 || x >= xMax || y < y0 || y >= yMax) continue;
  const z = dv.getInt32(pp + 8, true) * sc[2] + of[2];
  const rb = dv.getUint8(pp + 14);
  const cls = ext ? dv.getUint8(pp + 16) : dv.getUint8(pp + 15) & 0x1f;
  const nret = ext ? rb >> 4 : (rb >> 3) & 0x07;
  const ret = ext ? rb & 0x0f : rb & 0x07;
  const col = Math.floor((x - x0) / res);
  const row = N - 1 - Math.floor((y - y0) / res);
  const k = row * N + col;
  if (z > dsm[k]) dsm[k] = z;
  if (cls === 2) {
    nground[k]++;
    if (z > ground[k]) ground[k] = z;
  } else if (cls === 20) {
    if (nret <= 1) {
      nsingle[k]++;
      if (z > rock[k]) rock[k] = z;
    }
    if (ret >= nret) {
      nlast20[k]++;
      if (z > last20[k]) last20[k] = z;
    } else nmulti[k]++;
  } else if (cls === 6) nbuild[k]++;
}
laz.delete();
lp._free(pp);
lp._free(fp);

for (const a of [ground, rock, dsm, last20]) for (let k = 0; k < NN; k++) if (a[k] === -Infinity) a[k] = NaN;
const outBuf = Buffer.alloc(9 * NN * 4);
[ground, rock, dsm, last20, nsingle, nmulti, nbuild, nlast20, nground].forEach((a, b) =>
  Buffer.from(a.buffer).copy(outBuf, b * NN * 4));
writeFileSync(out, outBuf);
console.error(`${file}: Format ${fmt}, ${n} Punkte → ${N}×${N}`);
