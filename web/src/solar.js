// Besonnung der Wandsegmente mit Horizontprofilen (Gelände / Wald ab 25 m / Kronendach, 3 Höhenstufen).
import { berlinDate, sunPosition } from './sun.js';

export const LEVELS = ['Wandfuß', 'Mitte', 'Oben'];
const NL = LEVELS.length;

/**
 * Horizont eines Segments dekodieren: Base64 [Varianten][3 Stufen][n] uint8 (v/2 − 10°) für die
 * Azimute h0 + step·k → hor[v][l] = Float32Array(360), 1°-Raster linear interpoliert
 * (abgewandte Richtungen = 90°, spielen keine Rolle).
 */
export function decodeHorizon(b64, h0, step, n) {
  const bin = atob(b64);
  const out = [];
  const nv = bin.length / (NL * n);       // 0 Gelände, 1 Wald (ab 25 m), 2 inkl. Kronendach
  for (let v = 0; v < nv; v++) {
    const lv = [];
    for (let l = 0; l < NL; l++) {
      const a = new Float32Array(360).fill(90);
      const off = (v * NL + l) * n;
      for (let k = 0; k < n - 1; k++) {
        const y0 = bin.charCodeAt(off + k) / 2 - 10, y1 = bin.charCodeAt(off + k + 1) / 2 - 10;
        for (let j = 0; j < step; j++) a[(h0 + k * step + j) % 360] = y0 + ((y1 - y0) * j) / step;
      }
      a[(h0 + (n - 1) * step) % 360] = bin.charCodeAt(off + n - 1) / 2 - 10;
      lv.push(a);
    }
    out.push(lv);
  }
  return out;
}

/** Horizonte im Detail-JSON einmalig dekodieren. */
export function prepareDetail(detail) {
  for (const s of detail.segments) {
    if (s.h && !s.hor) s.hor = decodeHorizon(s.h, s.h0, detail.horStep, detail.horN);
  }
  detail.totalArea = detail.segments.reduce((a, s) => a + s.area, 0) || 1;
  return detail;
}

const angDiff = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

/**
 * Zustand eines Segments in Höhenstufe `lvl`: 'sun' | 'canopy' (nur gefiltert durch das Kronendach
 * direkt vor der Wand, Sonnenflecken) | 'forest' (Schatten durch Wald/Gebäude ab 25 m) | 'terrain'
 * (Geländeschatten) | 'away' (Sonne hinter der Wand) | 'night'. Wald/Kronendach nur wenn `forest`.
 * Wand senkrecht angenommen.
 */
export function segmentState(seg, sun, lvl = 1, forest = true) {
  if (sun.altitude <= 0) return 'night';
  if (angDiff(sun.azimuth, seg.aspect) >= 90) return 'away';
  if (!seg.hor) return 'sun';
  const a = Math.round(sun.azimuth) % 360;
  if (sun.altitude <= seg.hor[0][lvl][a]) return 'terrain';
  if (forest && sun.altitude <= seg.hor[1][lvl][a]) return 'forest';
  if (forest && seg.hor[2] && sun.altitude <= seg.hor[2][lvl][a]) return 'canopy';
  return 'sun';
}

/** Flächenanteile je Zustand, gemittelt über die drei Höhenstufen. */
export function shares(detail, sun, forest) {
  const acc = { sun: 0, canopy: 0, terrain: 0, forest: 0, away: 0, night: 0 };
  for (const s of detail.segments) {
    for (let l = 0; l < NL; l++) acc[segmentState(s, sun, l, forest)] += s.area / NL;
  }
  for (const k in acc) acc[k] /= detail.totalArea;
  return acc;
}

/** Flächenanteile je Höhenstufe [Wandfuß, Mitte, Oben]: sun = direkt besonnt, canopy = gefiltert. */
export function levelSplit(detail, sun, forest) {
  const out = { sun: [0, 0, 0], canopy: [0, 0, 0] };
  if (sun.altitude <= 0) return out;
  for (const s of detail.segments) {
    for (let l = 0; l < NL; l++) {
      const st = segmentState(s, sun, l, forest);
      if (st === 'sun' || st === 'canopy') out[st][l] += s.area / detail.totalArea;
    }
  }
  return out;
}

/** Direkt besonnter Flächenanteil je Höhenstufe → [Wandfuß, Mitte, Oben]. */
export const levelShares = (detail, sun, forest) => levelSplit(detail, sun, forest).sun;

const mean = (a) => a.reduce((t, v) => t + v, 0) / a.length;

/**
 * Tagesverlauf: share = direkt besonnter Anteil (Mittel über Fläche × Höhenstufen), levels = je Stufe;
 * canopy/canopyLevels = Anteil nur gefiltert durchs Kronendach.
 */
export function dayCurve(detail, isoDay, forest, step = 5) {
  const pts = [];
  for (let m = 0; m <= 1440; m += step) {
    const sun = sunPosition(berlinDate(isoDay, m), detail.lat, detail.lon);
    const sp = levelSplit(detail, sun, forest);
    pts.push({
      minutes: m, share: mean(sp.sun), levels: sp.sun, canopy: mean(sp.canopy), canopyLevels: sp.canopy,
      altitude: sun.altitude, azimuth: sun.azimuth,
    });
  }
  return pts;
}

/** Stunden „gefilterte Sonne“ (Kronendach) – Mittel oder Höhenstufe `key`. */
export function canopyHours(curve, step = 5, key = null) {
  return curve.reduce((t, p) => t + ((key == null ? p.canopy : p.canopyLevels[key]) * step) / 60, 0);
}

/**
 * Kennzahlen eines Tages (key: Höhenstufe 0–2, sonst Mittel):
 *  hours   – Sonnenstunden im Flächenmittel (Σ Anteil · Δt)
 *  from/to – erste/letzte Zeit, zu der ≥ minShare besonnt ist
 *  peak    – maximaler Anteil und Zeitpunkt
 */
export function daySummary(curve, step = 5, minShare = 0.1, key = null) {
  let hours = 0, from = null, to = null, peak = { share: 0, minutes: null };
  for (const p of curve) {
    const sh = key == null ? p.share : p.levels[key];
    hours += (sh * step) / 60;
    if (sh >= minShare) {
      if (from == null) from = p.minutes;
      to = p.minutes;
    }
    if (sh > peak.share) peak = { share: sh, minutes: p.minutes };
  }
  return { hours, from, to, peak };
}

/** Sonnenstunden für jeden Tag eines Jahres (10-min-Schritte): hours = Mittel, foot = Wandfuß. */
export function yearSeries(detail, year, forest, step = 10) {
  const out = [];
  const d = new Date(Date.UTC(year, 0, 1, 12));
  while (d.getUTCFullYear() === year) {
    const iso = d.toISOString().slice(0, 10);
    let hours = 0, foot = 0;
    for (let m = 3 * 60; m <= 22 * 60; m += step) {
      const sun = sunPosition(berlinDate(iso, m), detail.lat, detail.lon);
      if (sun.altitude > 0) {
        const lv = levelShares(detail, sun, forest);
        hours += (mean(lv) * step) / 60;
        foot += (lv[0] * step) / 60;
      }
    }
    out.push({ iso, hours, foot });
    d.setUTCDate(d.getUTCDate() + 1);
  }
  return out;
}

// ------------------------------------------------------------- Pins (Besonnungstabelle)
export class SunTable {
  constructor(bytes, meta) {
    this.b = bytes;
    this.m = meta;
    this.block = meta.nAz * meta.nAlt;
  }

  /** Besonnter Anteil (0–1) für Fels-Zeile `row`, Variante (0 Gelände, 1 Wald), Sonnenstand (bilinear). */
  share(row, sun, variant = 1) {
    if (row == null || sun.altitude <= 0) return 0;
    const { azStep, nAz, altStep, nAlt, scale } = this.m;
    const fa = (((sun.azimuth % 360) + 360) % 360) / azStep;
    const fh = Math.min(sun.altitude / altStep, nAlt - 1);
    const a0 = Math.floor(fa) % nAz, a1 = (a0 + 1) % nAz, ta = fa - Math.floor(fa);
    const h0 = Math.floor(fh), h1 = Math.min(h0 + 1, nAlt - 1), th = fh - h0;
    const base = (row * 2 + variant) * this.block;
    const v = (h, a) => this.b[base + h * nAz + a];
    const top = v(h0, a0) * (1 - ta) + v(h0, a1) * ta;
    const bot = v(h1, a0) * (1 - ta) + v(h1, a1) * ta;
    return (top * (1 - th) + bot * th) / scale;
  }
}

// Farbskala für den besonnten Anteil
const STOPS = [[0, [51, 65, 85]], [0.35, [180, 83, 9]], [0.7, [245, 158, 11]], [1, [253, 224, 71]]];
export function shareColor(t) {
  for (let i = 1; i < STOPS.length; i++) {
    const [t1, c1] = STOPS[i];
    if (t <= t1) {
      const [t0, c0] = STOPS[i - 1];
      const f = (t - t0) / (t1 - t0);
      const c = c0.map((v, k) => Math.round(v + (c1[k] - v) * f));
      return `rgb(${c.join(',')})`;
    }
  }
  return 'rgb(253,224,71)';
}
