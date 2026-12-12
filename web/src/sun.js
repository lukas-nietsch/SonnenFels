// Sonnenstand und Zeit-Helfer. Alle Uhrzeiten der App sind Ortszeit Europe/Berlin,
// unabhängig von der Zeitzone des Browsers.
import { getPosition, getTimes } from 'suncalc';

const TZ = 'Europe/Berlin';
const partsFmt = new Intl.DateTimeFormat('en-US', {
  timeZone: TZ, hourCycle: 'h23',
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', second: '2-digit',
});
const timeFmt = new Intl.DateTimeFormat('de-DE', { timeZone: TZ, hour: '2-digit', minute: '2-digit' });

/** Versatz Berlin−UTC in Minuten zum Zeitpunkt `ms`. */
function berlinOffset(ms) {
  const p = Object.fromEntries(partsFmt.formatToParts(new Date(ms)).map((x) => [x.type, x.value]));
  const asUtc = Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute, +p.second);
  return Math.round((asUtc - Math.floor(ms / 1000) * 1000) / 60000);
}

/** Datum 'YYYY-MM-DD' + Minuten seit Mitternacht (Berliner Ortszeit) → Date. */
export function berlinDate(isoDay, minutes) {
  const [y, m, d] = isoDay.split('-').map(Number);
  const guess = Date.UTC(y, m - 1, d, 0, minutes);
  let t = guess - berlinOffset(guess) * 60000;
  t = guess - berlinOffset(t) * 60000; // Sommerzeitwechsel absichern
  return new Date(t);
}

/** Date → Minuten seit Mitternacht in Berliner Ortszeit. */
export function berlinMinutes(date) {
  const p = Object.fromEntries(partsFmt.formatToParts(date).map((x) => [x.type, x.value]));
  return +p.hour * 60 + +p.minute;
}

/** Heutiges Datum (Berlin) als 'YYYY-MM-DD'. */
export function berlinToday() {
  const p = Object.fromEntries(partsFmt.formatToParts(new Date()).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}

export const fmtTime = (date) => (date ? timeFmt.format(date) : '–');
export const fmtMinutes = (min) =>
  `${String(Math.floor(min / 60)).padStart(2, '0')}:${String(Math.round(min % 60)).padStart(2, '0')}`;

/** Sonnenstand: azimuth (Grad ab N, im Uhrzeigersinn), altitude (Grad, inkl. Refraktion). */
export function sunPosition(date, lat, lon) {
  const { azimuth, altitude } = getPosition(date, lat, lon);
  return { azimuth, altitude };
}

/** Sonnenauf-/-untergang und Mittag des Tages (Berlin). */
export function sunTimes(isoDay, lat, lon) {
  const noon = berlinDate(isoDay, 12 * 60);
  const t = getTimes(noon, lat, lon);
  return { sunrise: t.sunrise, sunset: t.sunset, noon: t.solarNoon };
}

/** Bahn der Sonne über den Tag (für das Polardiagramm), in Schritten von `step` Minuten. */
export function sunPath(isoDay, lat, lon, step = 10) {
  const pts = [];
  for (let m = 0; m <= 1440; m += step) {
    const p = sunPosition(berlinDate(isoDay, m), lat, lon);
    if (p.altitude > -1) pts.push({ minutes: m, ...p });
  }
  return pts;
}

export const COMPASS16 = ['N', 'NNO', 'NO', 'ONO', 'O', 'OSO', 'SO', 'SSO',
  'S', 'SSW', 'SW', 'WSW', 'W', 'WNW', 'NW', 'NNW'];
export const compass16 = (deg) => COMPASS16[Math.round(((deg % 360) + 360) % 360 / 22.5) % 16];
