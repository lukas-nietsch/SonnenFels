// Polardiagramm: Wandfläche je 10°-Ausrichtung, gestapelt nach Steilheit,
// dazu Tagesbahn der Sonne und aktuelle Sonnenrichtung.
const NS = 'http://www.w3.org/2000/svg';
const LABELS = ['N', 'NO', 'O', 'SO', 'S', 'SW', 'W', 'NW'];

function el(name, attrs = {}, parent) {
  const e = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
}

// Bildschirmkoordinaten für Azimut (0 = oben/Nord, im Uhrzeigersinn) und Radius
const pt = (az, r) => {
  const a = (az * Math.PI) / 180;
  return [r * Math.sin(a), -r * Math.cos(a)];
};

function wedge(az0, az1, r0, r1) {
  const [x0, y0] = pt(az0, r0), [x1, y1] = pt(az0, r1);
  const [x2, y2] = pt(az1, r1), [x3, y3] = pt(az1, r0);
  return `M${x0},${y0} L${x1},${y1} A${r1},${r1} 0 0 1 ${x2},${y2} L${x3},${y3} A${r0},${r0} 0 0 0 ${x0},${y0} Z`;
}

/**
 * @param {number[][]} polar   36 × nKlassen Flächen (m²)
 * @param {object} opts { slopeClasses, sunPath: [{azimuth, altitude}], sun: {azimuth, altitude} }
 */
export function renderPolar(polar, opts = {}) {
  const R = 100, R0 = 14;
  const svg = el('svg', { viewBox: '-128 -128 256 256', class: 'polar', role: 'img',
    'aria-label': 'Ausrichtung und Steilheit der Wandflächen' });

  // Raster
  const grid = el('g', { class: 'polar-grid' }, svg);
  for (const f of [0.25, 0.5, 0.75, 1]) el('circle', { r: R0 + (R - R0) * f }, grid);
  for (let i = 0; i < 8; i++) {
    const [x, y] = pt(i * 45, R);
    el('line', { x1: 0, y1: 0, x2: x, y2: y }, grid);
    const [lx, ly] = pt(i * 45, R + 15);
    const t = el('text', { x: lx, y: ly, class: 'polar-label' }, svg);
    t.textContent = LABELS[i];
  }

  // Tagesbahn der Sonne: Bogen am Außenrand von Aufgang bis Untergang
  const path = (opts.sunPath || []).filter((p) => p.altitude > 0);
  if (path.length > 1) {
    const d = path.map((p, i) => {
      const [x, y] = pt(p.azimuth, R + 5);
      return `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`;
    }).join(' ');
    el('path', { d, class: 'polar-sunpath' }, svg);
  }

  // Balken
  const totals = polar.map((row) => row.reduce((a, b) => a + b, 0));
  const max = Math.max(...totals, 1e-9);
  const bars = el('g', { class: 'polar-bars' }, svg);
  polar.forEach((row, i) => {
    let acc = 0;
    row.forEach((v, k) => {
      if (v <= 0) return;
      // Fläche ∝ Wert: Radius über Wurzel skalieren
      const r0 = R0 + (R - R0) * Math.sqrt(acc / max);
      acc += v;
      const r1 = R0 + (R - R0) * Math.sqrt(acc / max);
      const p = el('path', { d: wedge(i * 10 + 0.6, i * 10 + 9.4, r0, r1), class: `bar bar-s${k}` }, bars);
      el('title', {}, p).textContent = `${i * 10}–${i * 10 + 10}°: ${Math.round(v)} m²`;
    });
  });

  // aktuelle Sonnenrichtung
  if (opts.sun && opts.sun.altitude > 0) {
    const [x, y] = pt(opts.sun.azimuth, R + 5);
    el('line', { x1: 0, y1: 0, x2: x, y2: y, class: 'polar-sunray' }, svg);
    el('circle', { cx: x, cy: y, r: 7, class: 'polar-sun' }, svg);
  }
  el('circle', { r: R0 - 2, class: 'polar-center' }, svg);
  return svg;
}
