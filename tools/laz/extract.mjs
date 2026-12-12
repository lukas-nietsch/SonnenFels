// LAZ-Kachel(n) lesen und Punkte in Rechteck-Ausschnitten als Binärdatei ausgeben.
//
// Aufruf: node tools/laz/extract.mjs <jobs.json>
//   jobs.json: [{ "out": "pfad.bin", "xmin":…, "ymin":…, "xmax":…, "ymax":…, "files": ["a.laz", …] }, …]
// Ausgabe je Job: <out> mit Datensätzen (float64 x, float64 y, float32 z, uint8 klasse,
//   uint8 returnNr, uint8 anzahlReturns, uint8 0) = 24 Byte, little endian; dazu <out>.json mit Anzahl.
import { readFileSync, writeFileSync } from 'node:fs';
import { create } from 'laz-perf';

const jobs = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const lp = await create();

function header(buf) {
  const dv = new DataView(buf.buffer, buf.byteOffset);
  const verMinor = dv.getUint8(25);
  const fmt = dv.getUint8(104) & 0x3f;
  const n = verMinor >= 4 ? Number(dv.getBigUint64(247, true)) : dv.getUint32(107, true);
  const f = (o) => dv.getFloat64(o, true);
  return {
    fmt, n, recLen: dv.getUint16(105, true),
    scale: [f(131), f(139), f(147)], offset: [f(155), f(163), f(171)],
    bbox: { xmax: f(179), xmin: f(187), ymax: f(195), ymin: f(203) },
  };
}

const files = [...new Set(jobs.flatMap((j) => j.files))];
const out = new Map(jobs.map((j) => [j, []]));
for (const file of files) {
  const buf = readFileSync(file);
  const h = header(buf);
  const mine = jobs.filter((j) => j.files.includes(file));
  console.error(`${file}: Format ${h.fmt}, ${h.n} Punkte`);
  const fp = lp._malloc(buf.length);
  lp.HEAPU8.set(buf, fp);
  const laz = new lp.LASZip();
  laz.open(fp, buf.length);
  const len = laz.getPointLength();
  const pp = lp._malloc(len);
  const ext = h.fmt >= 6; // LAS 1.4 Punktformate 6–10
  for (let i = 0; i < h.n; i++) {
    laz.getPoint(pp);
    const dv = new DataView(lp.HEAPU8.buffer, pp, len);
    const x = dv.getInt32(0, true) * h.scale[0] + h.offset[0];
    const y = dv.getInt32(4, true) * h.scale[1] + h.offset[1];
    for (const j of mine) {
      if (x < j.xmin || x > j.xmax || y < j.ymin || y > j.ymax) continue;
      const z = dv.getInt32(8, true) * h.scale[2] + h.offset[2];
      const rb = dv.getUint8(14);
      const cls = ext ? dv.getUint8(16) : dv.getUint8(15) & 0x1f;
      const ret = ext ? rb & 0x0f : rb & 0x07;
      const nret = ext ? rb >> 4 : (rb >> 3) & 0x07;
      out.get(j).push(x, y, z, cls, ret, nret);
    }
  }
  laz.delete();
  lp._free(pp);
  lp._free(fp);
}

for (const [j, arr] of out) {
  const n = arr.length / 6;
  const b = Buffer.alloc(n * 24);
  for (let i = 0; i < n; i++) {
    const o = i * 24, a = i * 6;
    b.writeDoubleLE(arr[a], o);
    b.writeDoubleLE(arr[a + 1], o + 8);
    b.writeFloatLE(arr[a + 2], o + 16);
    b.writeUInt8(arr[a + 3], o + 20);
    b.writeUInt8(arr[a + 4], o + 21);
    b.writeUInt8(arr[a + 5], o + 22);
  }
  writeFileSync(j.out, b);
  writeFileSync(`${j.out}.json`, JSON.stringify({ n, ...j }));
  console.error(`${j.out}: ${n} Punkte`);
}
