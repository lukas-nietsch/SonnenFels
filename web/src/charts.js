// Kleine SVG-Diagramme für das Dashboard (ohne externe Bibliothek).
import { shareColor } from './solar.js';

const NS = 'http://www.w3.org/2000/svg';

function el(name, attrs = {}, parent) {
  const e = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}
function text(parent, x, y, str, cls = 'ax-label', anchor = 'middle') {
  const t = el('text', { x, y, class: cls, 'text-anchor': anchor }, parent);
  t.textContent = str;
  return t;
}
function frame(w, h, label) {
  return el('svg', { viewBox: `0 0 ${w} ${h}`, class: 'chart', role: 'img', 'aria-label': label });
}
const line = (pts) => pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');

const W = 340, M = { l: 32, r: 8, t: 8, b: 20 };

/**
 * Tagesverlauf: besonnter Wandanteil über die Uhrzeit.
 * curves: [{ pts: [{minutes, share}], cls, fill }]; now: Minuten; range: [start, end] Minuten
 */
export function dayChart(curves, { now, range }) {
  const H = 150;
  const svg = frame(W, H, 'Tagesverlauf des besonnten Wandanteils');
  const [m0, m1] = range;
  const x = (m) => M.l + ((m - m0) / (m1 - m0)) * (W - M.l - M.r);
  const y = (s) => H - M.b - s * (H - M.t - M.b);
  const g = el('g', { class: 'grid' }, svg);
  for (const s of [0, 0.5, 1]) {
    el('line', { x1: M.l, x2: W - M.r, y1: y(s), y2: y(s) }, g);
    text(svg, M.l - 4, y(s) + 3.5, `${s * 100}%`, 'ax-label', 'end');
  }
  for (let h = Math.ceil(m0 / 120) * 2; h * 60 <= m1; h += 2) {
    el('line', { x1: x(h * 60), x2: x(h * 60), y1: M.t, y2: H - M.b }, g);
    text(svg, x(h * 60), H - 5, `${h}`);
  }
  for (const c of curves) {
    const pts = c.pts.filter((p) => p.minutes >= m0 && p.minutes <= m1).map((p) => [x(p.minutes), y(p.share)]);
    if (pts.length < 2) continue;
    if (c.fill) el('path', { d: `${line(pts)} L${pts.at(-1)[0]},${y(0)} L${pts[0][0]},${y(0)} Z`, class: `area ${c.cls}` }, svg);
    el('path', { d: line(pts), class: `curve ${c.cls}` }, svg);
  }
  if (now != null && now >= m0 && now <= m1) {
    el('line', { x1: x(now), x2: x(now), y1: M.t, y2: H - M.b, class: 'now-line' }, svg);
  }
  return svg;
}

/**
 * Höhenstufen-Streifen: je Stufe (oben → Wandfuß) ein Band über die Uhrzeit, gefärbt nach
 * besonntem Anteil (grün: nur gefilterte Sonne durchs Kronendach).
 * curve: [{minutes, levels:[fuß, mitte, oben], canopyLevels, altitude}], gleiche x-Achse wie dayChart.
 */
export function levelStrips(curve, { now, range, labels = ['Fuß', 'Mitte', 'oben'] }) {
  const RH = 15, GAP = 3, H = M.t + 3 * RH + 2 * GAP + 18;
  const svg = frame(W, H, 'Besonnung nach Höhenstufe im Tagesverlauf');
  const [m0, m1] = range;
  const x = (m) => M.l + ((m - m0) / (m1 - m0)) * (W - M.l - M.r);
  const pts = curve.filter((p) => p.minutes >= m0 && p.minutes <= m1);
  const dx = pts.length > 1 ? x(pts[1].minutes) - x(pts[0].minutes) : 1;
  for (let r = 0; r < 3; r++) {
    const lvl = 2 - r;                       // oben zuerst
    const y0 = M.t + r * (RH + GAP);
    el('rect', { x: M.l, y: y0, width: W - M.l - M.r, height: RH, rx: 3, class: 'strip-bg' }, svg);
    for (const p of pts) {
      if (p.altitude <= 0) continue;
      const v = p.levels[lvl], c = p.canopyLevels ? p.canopyLevels[lvl] : 0;
      const at = { x: x(p.minutes) - dx / 2, y: y0, width: dx + 0.4, height: RH };
      if (v >= 0.1 || (v > 0.005 && v >= c)) el('rect', { ...at, fill: shareColor(v) }, svg);
      else if (c > 0.02) el('rect', { ...at, class: 'strip-canopy', 'fill-opacity': (0.25 + 0.75 * c).toFixed(2) }, svg);
    }
    text(svg, M.l - 4, y0 + RH / 2 + 3.5, labels[lvl], 'ax-label', 'end');
  }
  const yb = M.t + 3 * RH + 2 * GAP;
  const g = el('g', { class: 'grid' }, svg);
  for (let h = Math.ceil(m0 / 120) * 2; h * 60 <= m1; h += 2) {
    el('line', { x1: x(h * 60), x2: x(h * 60), y1: M.t, y2: yb }, g);
    text(svg, x(h * 60), yb + 12, `${h}`);
  }
  if (now != null && now >= m0 && now <= m1) {
    el('line', { x1: x(now), x2: x(now), y1: M.t - 2, y2: yb + 2, class: 'now-line' }, svg);
  }
  return svg;
}

/**
 * Horizont & Sonnenbahn: x = Azimut, y = Höhe.
 * horizons: [{ h: Array(360) mit null-Lücken (keine Wand in diese Richtung), cls }], hinten → vorn
 * paths: [{ pts: [{azimuth, altitude}], cls }]; sun: {azimuth, altitude}
 */
export function horizonChart(horizons, paths, sun) {
  const H = 170, A0 = 30, A1 = 330, YMAX = 70;
  const svg = frame(W, H, 'Horizont und Sonnenbahn');
  const x = (a) => M.l + ((a - A0) / (A1 - A0)) * (W - M.l - M.r);
  const y = (h) => H - M.b - (Math.max(0, Math.min(h, YMAX)) / YMAX) * (H - M.t - M.b);
  const g = el('g', { class: 'grid' }, svg);
  for (const h of [0, 20, 40, 60]) {
    el('line', { x1: M.l, x2: W - M.r, y1: y(h), y2: y(h) }, g);
    text(svg, M.l - 4, y(h) + 3.5, `${h}°`, 'ax-label', 'end');
  }
  const dirs = { 45: 'NO', 90: 'O', 135: 'SO', 180: 'S', 225: 'SW', 270: 'W', 315: 'NW' };
  for (const [a, lbl] of Object.entries(dirs)) {
    el('line', { x1: x(+a), x2: x(+a), y1: M.t, y2: H - M.b }, g);
    text(svg, x(+a), H - 5, lbl);
  }
  // Richtungen ohne zugewandte Wand schraffieren, Horizonte als Flächen
  for (const [k, hz] of horizons.entries()) {
    let run = [];
    const flush = () => {
      if (run.length > 1) {
        el('path', { d: `${line(run)} L${run.at(-1)[0]},${y(0)} L${run[0][0]},${y(0)} Z`, class: hz.cls }, svg);
      }
      run = [];
    };
    for (let a = A0; a <= A1; a++) {
      const h = hz.h[a % 360];
      if (h == null) {
        flush();
        if (k === 0) el('rect', { x: x(a - 0.5), y: M.t, width: x(a + 0.5) - x(a - 0.5) + 0.3, height: H - M.t - M.b, class: 'no-wall' }, svg);
      } else run.push([x(a), y(h)]);
    }
    flush();
  }
  for (const p of paths) {
    const pts = p.pts.filter((q) => q.altitude > 0 && q.azimuth >= A0 && q.azimuth <= A1).map((q) => [x(q.azimuth), y(q.altitude)]);
    if (pts.length > 1) el('path', { d: line(pts), class: `sunpath ${p.cls}` }, svg);
  }
  if (sun && sun.altitude > 0 && sun.azimuth >= A0 && sun.azimuth <= A1) {
    el('circle', { cx: x(sun.azimuth), cy: y(sun.altitude), r: 5.5, class: 'sun-dot' }, svg);
  }
  return svg;
}

/** Jahresverlauf der Sonnenstunden der Wand. series: [{iso, hours, foot?}] */
export function yearChart(series, selectedIso) {
  const H = 130;
  const svg = frame(W, H, 'Sonnenstunden der Wand im Jahresverlauf');
  const n = series.length;
  const maxH = Math.max(2, Math.ceil(Math.max(...series.map((s) => Math.max(s.hours, s.foot ?? 0)))));
  const x = (i) => M.l + (i / (n - 1)) * (W - M.l - M.r);
  const y = (h) => H - M.b - (h / maxH) * (H - M.t - M.b);
  const g = el('g', { class: 'grid' }, svg);
  const step = maxH > 8 ? 4 : 2;
  for (let h = 0; h <= maxH; h += step) {
    el('line', { x1: M.l, x2: W - M.r, y1: y(h), y2: y(h) }, g);
    text(svg, M.l - 4, y(h) + 3.5, `${h} h`, 'ax-label', 'end');
  }
  const months = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];
  series.forEach((s, i) => {
    if (s.iso.endsWith('-01')) {
      el('line', { x1: x(i), x2: x(i), y1: M.t, y2: H - M.b }, g);
      text(svg, x(i) + 9, H - 5, months[+s.iso.slice(5, 7) - 1]);
    }
  });
  const pts = series.map((s, i) => [x(i), y(s.hours)]);
  el('path', { d: `${line(pts)} L${pts.at(-1)[0]},${y(0)} L${pts[0][0]},${y(0)} Z`, class: 'area sel' }, svg);
  el('path', { d: line(pts), class: 'curve sel' }, svg);
  if (series[0].foot != null) {
    el('path', { d: line(series.map((s, i) => [x(i), y(s.foot)])), class: 'curve foot' }, svg);
  }
  const i = series.findIndex((s) => s.iso.slice(5) === selectedIso.slice(5));
  if (i >= 0) {
    el('line', { x1: x(i), x2: x(i), y1: M.t, y2: H - M.b, class: 'now-line' }, svg);
    el('circle', { cx: x(i), cy: y(series[i].hours), r: 4, class: 'sun-dot' }, svg);
  }
  return svg;
}
