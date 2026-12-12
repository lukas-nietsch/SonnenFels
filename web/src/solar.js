// Besonnung der Wandsegmente mit Horizontprofilen (Geländeschatten).
import { berlinDate, sunPosition } from './sun.js';

/** Base64 (360 × uint8) → Float32Array Horizontwinkel in Grad (v/2 − 10). */
export function decodeHorizon(b64) {
  const bin = atob(b64);
  const out = new Float32Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i) / 2 - 10;
  return out;
}

/** Horizonte im Detail-JSON einmalig dekodieren. */
export function prepareDetail(detail) {
  for (const s of detail.segments) if (s.h && !s.hor) s.hor = decodeHorizon(s.h);
  detail.totalArea = detail.segments.reduce((a, s) => a + s.area, 0) || 1;
  return detail;
}

const angDiff = (a, b) => Math.abs(((a - b + 540) % 360) - 180);

/**
 * Zustand eines Segments: 'sun' | 'terrain' (zur Sonne gewandt, aber Geländeschatten)
 * | 'away' (Sonne hinter der Wand) | 'night'. Wand senkrecht angenommen.
 */
export function segmentState(seg, sun) {
  if (sun.altitude <= 0) return 'night';
  if (angDiff(sun.azimuth, seg.aspect) >= 90) return 'away';
  if (seg.hor && sun.altitude <= seg.hor[Math.round(sun.azimuth) % 360]) return 'terrain';
  return 'sun';
}

/** Flächenanteile je Zustand. */
export function shares(detail, sun) {
  const acc = { sun: 0, terrain: 0, away: 0, night: 0 };
  for (const s of detail.segments) acc[segmentState(s, sun)] += s.area;
  for (const k in acc) acc[k] /= detail.totalArea;
  return acc;
}

function litShare(detail, sun) {
  if (sun.altitude <= 0) return 0;
  let lit = 0;
  for (const s of detail.segments) if (segmentState(s, sun) === 'sun') lit += s.area;
  return lit / detail.totalArea;
}

/** Tagesverlauf des besonnten Wandanteils. */
export function dayCurve(detail, isoDay, step = 5) {
  const pts = [];
  for (let m = 0; m <= 1440; m += step) {
    const sun = sunPosition(berlinDate(isoDay, m), detail.lat, detail.lon);
    pts.push({ minutes: m, share: litShare(detail, sun), altitude: sun.altitude, azimuth: sun.azimuth });
  }
  return pts;
}

/**
 * Kennzahlen eines Tages:
 *  hours   – Sonnenstunden der Wand im Flächenmittel (Σ Anteil · Δt)
 *  from/to – erste/letzte Zeit, zu der ≥ minShare der Wand besonnt ist
 *  peak    – maximaler Anteil und Zeitpunkt
 */
export function daySummary(curve, step = 5, minShare = 0.1) {
  let hours = 0, from = null, to = null, peak = { share: 0, minutes: null };
  for (const p of curve) {
    hours += (p.share * step) / 60;
    if (p.share >= minShare) {
      if (from == null) from = p.minutes;
      to = p.minutes;
    }
    if (p.share > peak.share) peak = { share: p.share, minutes: p.minutes };
  }
  return { hours, from, to, peak };
}

/** Sonnenstunden der Wand für jeden Tag eines Jahres (10-min-Schritte). */
export function yearSeries(detail, year, step = 10) {
  const out = [];
  const d = new Date(Date.UTC(year, 0, 1, 12));
  while (d.getUTCFullYear() === year) {
    const iso = d.toISOString().slice(0, 10);
    let hours = 0;
    for (let m = 3 * 60; m <= 22 * 60; m += step) {
      const sun = sunPosition(berlinDate(iso, m), detail.lat, detail.lon);
      if (sun.altitude > 0) hours += (litShare(detail, sun) * step) / 60;
    }
    out.push({ iso, hours });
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

  /** Besonnter Anteil (0–1) für Fels-Zeile `row` bei Sonnenstand `sun` (bilinear). */
  share(row, sun) {
    if (row == null || sun.altitude <= 0) return 0;
    const { azStep, nAz, altStep, nAlt, scale } = this.m;
    const fa = (((sun.azimuth % 360) + 360) % 360) / azStep;
    const fh = Math.min(sun.altitude / altStep, nAlt - 1);
    const a0 = Math.floor(fa) % nAz, a1 = (a0 + 1) % nAz, ta = fa - Math.floor(fa);
    const h0 = Math.floor(fh), h1 = Math.min(h0 + 1, nAlt - 1), th = fh - h0;
    const base = row * this.block;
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
