import 'leaflet/dist/leaflet.css';
import './style.css';
import L from 'leaflet';
import { cragClosure } from './closures.js';
import { Panel } from './panel.js';
import { SunTable, segmentState, shareColor } from './solar.js';
import { berlinDate, berlinMinutes, berlinToday, compass16, fmtMinutes, fmtTime, sunPosition, sunTimes } from './sun.js';

const DATA = `${import.meta.env.BASE_URL}data`;
// Fels-Datensätze: DAV Felsinfo (Standard, veröffentlicht) und frankenjura.com (nur lokal unter data/fj,
// der Umschalter erscheint nur, wenn diese Daten vorhanden sind).
const DATASETS = { dav: { dir: DATA, label: 'DAV Felsinfo' }, fj: { dir: `${DATA}/fj`, label: 'frankenjura.com' } };
const dataDir = () => DATASETS[state.dataset]?.dir ?? DATA;
const NO_DATA_COLOR = '#a8a29e';
const SEG_COLOR = { sun: '#f59e0b', canopy: '#84cc16', forest: '#15803d', terrain: '#7c3aed', away: '#1e3a8a', night: '#1e3a8a' };

// ------------------------------------------------------------------ Karte
const map = L.map('map', { zoomControl: false, preferCanvas: true }).setView([49.75, 11.35], 11);
L.control.zoom({ position: 'topright' }).addTo(map);
L.control.scale({ imperial: false, position: 'bottomright' }).addTo(map);

const BY = '© <a href="https://geodaten.bayern.de">Bayerische Vermessungsverwaltung</a> (CC BY 4.0)';
const base = {
  'OpenTopoMap': L.tileLayer('https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png', {
    maxZoom: 17, maxNativeZoom: 17,
    attribution: '© <a href="https://openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende, SRTM | © <a href="https://opentopomap.org">OpenTopoMap</a> (CC-BY-SA)',
  }),
  'OpenStreetMap': L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom: 19, attribution: '© <a href="https://openstreetmap.org/copyright">OpenStreetMap</a>-Mitwirkende',
  }),
  'basemap.de': L.tileLayer('https://sgx.geodatenzentrum.de/wmts_basemapde/tile/1.0.0/de_basemapde_web_raster_farbe/default/GLOBAL_WEBMERCATOR/{z}/{y}/{x}.png', {
    maxZoom: 19, maxNativeZoom: 18, attribution: '© <a href="https://basemap.de">basemap.de</a> / BKG',
  }),
  'Luftbild (Bayern)': L.tileLayer.wms('https://geoservices.bayern.de/od/wms/dop/v1/dop40', {
    layers: 'by_dop40c', format: 'image/jpeg', maxZoom: 20, attribution: BY,
  }),
};
const overlays = {
  'Geländerelief (Bayern)': L.tileLayer.wms('https://geoservices.bayern.de/od/wms/dgm/v1/relief', {
    layers: 'by_relief_schraeglicht', format: 'image/png', transparent: true, opacity: 0.45,
    maxZoom: 20, attribution: BY,
  }),
};
base['OpenTopoMap'].addTo(map);
L.control.layers(base, overlays, { position: 'topright' }).addTo(map);

const legend = L.control({ position: 'bottomleft' });
legend.onAdd = () => {
  const div = L.DomUtil.create('div', 'map-legend');
  div.innerHTML = '<b>Wand besonnt</b>' +
    '<div class="grad"></div><div class="grad-labels"><span>0 %</span><span>100 %</span></div>' +
    `<span><i style="background:${NO_DATA_COLOR}"></i>noch keine Auswertung</span>` +
    '<span><i class="ring"></i>gesperrt (am gewählten Tag)</span>' +
    '<span><i class="ring partial"></i>teilweise gesperrt</span>';
  L.DomEvent.disableClickPropagation(div);
  return div;
};
legend.addTo(map);

// ------------------------------------------------------------------ Zustand
const state = {
  day: berlinToday(),
  minutes: Math.round(berlinMinutes(new Date()) / 5) * 5,
  crags: [],
  selected: null,   // Detail-JSON
  playing: false,
  sunTable: null,
  closures: {},       // Fels-ID → Sperrungen (IG Klettern)
  closureDay: null,
  forest: localStorage.getItem('sonnenfels.forest') !== '0',   // Wald (DOM) berücksichtigen
  dataset: localStorage.getItem('sonnenfels.dataset') || 'dav',
};

const $ = (sel) => document.querySelector(sel);
const ui = {
  date: $('#date'), slider: $('#time'), time: $('#time-label'), play: $('#play'),
  today: $('#today'), sunInfo: $('#sun-info'), track: $('#time-track'),
  search: $('#search'), names: $('#crag-names'), forest: $('#forest'), dataset: $('#dataset'),
  day: $('#day'), dayLabel: $('#day-label'), dayTrack: $('#day-track'),
};

const panel = new Panel($('#panel'), { onClose: () => select(null) });
const markers = new Map();
const segLayer = L.layerGroup().addTo(map);
const sunLayer = L.layerGroup().addTo(map);

// ------------------------------------------------------------------ Felsen laden
async function loadCrags() {
  // Vorherigen Datensatz entfernen (beim Umschalten)
  for (const m of markers.values()) m.remove();
  markers.clear();
  state.closureDay = null;
  const dir = dataDir();
  const [{ meta, crags }, table, closures] = await Promise.all([
    fetch(`${dir}/crags.json`).then((r) => r.json()),
    fetch(`${dir}/sun_table.bin`).then((r) => r.arrayBuffer()),
    fetch(`${dir}/closures.json`).then((r) => (r.ok ? r.json() : { closures: {} })).catch(() => ({ closures: {} })),
  ]);
  state.closures = closures.closures;
  state.closureMeta = { source: closures.source, fetched: closures.fetched };
  state.crags = crags;
  state.sunTable = new SunTable(new Uint8Array(table), meta.sunTable);
  for (const c of crags) {
    const m = L.circleMarker([c.lat, c.lon], {
      radius: c.sunRow != null ? 6 : 4,
      color: '#fff', weight: 1.2,
      fillColor: NO_DATA_COLOR, fillOpacity: 0.95,
    }).addTo(map);
    m.bindTooltip(() => {
      const st = c.closure?.status;
      return `${c.name}${st === 'closed' ? ' (gesperrt)' : st === 'partial' ? ' (teilweise gesperrt)' : ''}`;
    }, { direction: 'top', offset: [0, -6] });
    m.on('click', () => select(c.id));
    markers.set(c.id, m);
  }
  ui.names.innerHTML = crags.map((c) => `<option value="${c.name.replace(/"/g, '&quot;')}"></option>`).join('');
}

async function select(id) {
  if (state.selected) {
    const prev = state.crags.find((c) => c.id === state.selected.id);
    markers.get(state.selected.id)?.setStyle({ radius: prev?.sunRow != null ? 6 : 4 });
  }
  segLayer.clearLayers();
  if (id == null) {
    state.selected = null;
    panel.hide();
    update();
    return;
  }
  const detail = await (await fetch(`${dataDir()}/crags/${id}.json`)).json();
  state.selected = detail;
  markers.get(id)?.setStyle({ radius: 9 }).bringToFront();
  panel.show(detail, { closures: state.closures[id] || [], meta: state.closureMeta });
  focusOn([detail.lat, detail.lon], Math.max(map.getZoom(), 17));
  update();
}

/** Karte so verschieben, dass der Punkt neben (Desktop) bzw. über (Mobil) dem Panel liegt. */
function focusOn(latlng, zoom) {
  const mobile = window.matchMedia('(max-width: 760px)').matches;
  const panelEl = document.querySelector('#panel');
  const shift = mobile ? L.point(0, panelEl.offsetHeight / 2) : L.point((panelEl.offsetWidth + 12) / 2, 0);
  const target = map.unproject(map.project(latlng, zoom).add(shift), zoom);
  map.flyTo(target, zoom, { duration: 0.8 });
}

// ------------------------------------------------------------------ Geometrie
function offset([lat, lon], azDeg, meters) {
  const a = (azDeg * Math.PI) / 180;
  return [lat + (meters * Math.cos(a)) / 111320, lon + (meters * Math.sin(a)) / (111320 * Math.cos((lat * Math.PI) / 180))];
}

function drawSegments(sun) {
  segLayer.clearLayers();
  if (!state.selected) return;
  for (const s of state.selected.segments) {
    const color = SEG_COLOR[segmentState(s, sun, 1, state.forest)];
    const p0 = [s.lat, s.lon];
    L.polyline([p0, offset(p0, s.aspect, 7)], { color, weight: 3, opacity: 0.9, interactive: false }).addTo(segLayer);
    L.circleMarker(p0, { radius: 2.5, color, weight: 1, fillOpacity: 1, interactive: false }).addTo(segLayer);
  }
}

/** Sperrstatus der Pins für den gewählten Tag (nur bei Tageswechsel neu). */
const CLOSURE_STYLE = {
  closed: { color: '#dc2626', weight: 2.8, dashArray: null },
  partial: { color: '#ea580c', weight: 2.4, dashArray: '3 2' },
  open: { color: '#fff', weight: 1.2, dashArray: null },
};
function updateClosures() {
  if (state.closureDay === state.day) return;
  state.closureDay = state.day;
  for (const c of state.crags) {
    c.closure = cragClosure(state.closures[c.id], state.day);
    markers.get(c.id)?.setStyle(CLOSURE_STYLE[c.closure.status]);
  }
}

/** Pins nach besonntem Wandanteil einfärben (Sonnenstand am Kartenmittelpunkt genügt). */
function colorPins(sun) {
  if (!state.sunTable) return;
  for (const c of state.crags) {
    if (c.sunRow == null) continue;
    markers.get(c.id).setStyle({ fillColor: shareColor(state.sunTable.share(c.sunRow, sun, state.forest ? 1 : 0)) });
  }
}

function drawSunRay(center, sun) {
  sunLayer.clearLayers();
  if (sun.altitude <= 0) return;
  const b = map.getBounds();
  const len = Math.min(map.distance(b.getNorthWest(), b.getNorthEast()), map.distance(b.getNorthWest(), b.getSouthWest())) * 0.35;
  const end = offset(center, sun.azimuth, len);
  L.polyline([center, end], { color: '#f59e0b', weight: 2, dashArray: '6 6', interactive: false }).addTo(sunLayer);
  L.marker(end, {
    interactive: false,
    icon: L.divIcon({ className: 'sun-icon', html: '☀', iconSize: [26, 26], iconAnchor: [13, 13] }),
  }).addTo(sunLayer);
}

// ------------------------------------------------------------------ Aktualisierung
function refPoint() {
  if (state.selected) return [state.selected.lat, state.selected.lon];
  const c = map.getCenter();
  return [c.lat, c.lng];
}

function updateTrack([lat, lon]) {
  const t = sunTimes(state.day, lat, lon);
  if (!t.sunrise || !t.sunset) return t;
  const rise = (berlinMinutes(t.sunrise) / 1440) * 100, set = (berlinMinutes(t.sunset) / 1440) * 100;
  ui.track.style.background = `linear-gradient(90deg, var(--night) ${rise - 1}%, var(--day) ${rise + 1}%, var(--day) ${set - 1}%, var(--night) ${set + 1}%)`;
  return t;
}

// ------------------------------------------------------------------ Tage-Slider
const DAY_MS = 86400000;
const yearStart = (y) => Date.UTC(y, 0, 1);
const daysInYear = (y) => (yearStart(y + 1) - yearStart(y)) / DAY_MS;
const dayIndex = (iso) => Math.round((Date.parse(`${iso}T00:00:00Z`) - yearStart(+iso.slice(0, 4))) / DAY_MS);
const isoFromIndex = (y, i) => new Date(yearStart(y) + i * DAY_MS).toISOString().slice(0, 10);
const shortDate = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString('de-DE', { day: 'numeric', month: 'short', timeZone: 'UTC' });

/** Hintergrund des Tage-Sliders: Tageslänge über das Jahr (dunkel = kurze, hell = lange Tage). */
let dayTrackKey = '';
function updateDayTrack(year, [lat, lon]) {
  const key = `${year}-${lat.toFixed(1)}-${lon.toFixed(1)}`;
  if (key === dayTrackKey) return;
  dayTrackKey = key;
  const n = daysInYear(year), stops = [];
  for (let i = 0; i <= 24; i++) {
    const idx = Math.min(n - 1, Math.round((i / 24) * (n - 1)));
    const t = sunTimes(isoFromIndex(year, idx), lat, lon);
    const len = t.sunrise && t.sunset ? (t.sunset - t.sunrise) / 3600000 : 12;
    const f = Math.max(0, Math.min(1, (len - 8) / 8.5));
    stops.push(`color-mix(in srgb, var(--day) ${Math.round(f * 100)}%, var(--night)) ${((i / 24) * 100).toFixed(1)}%`);
  }
  ui.dayTrack.style.background = `linear-gradient(90deg, ${stops.join(', ')})`;
}

function update() {
  const center = refPoint();
  const date = berlinDate(state.day, state.minutes);
  const sun = sunPosition(date, ...center);
  const times = updateTrack(center);

  ui.date.value = state.day;
  const year = +state.day.slice(0, 4);
  ui.day.max = daysInYear(year) - 1;
  ui.day.value = dayIndex(state.day);
  ui.dayLabel.textContent = shortDate(state.day);
  updateDayTrack(year, center);
  ui.forest.setAttribute('aria-pressed', String(state.forest));
  ui.forest.title = state.forest ? 'Schatten von Gelände und Wald (DOM20)' : 'Nur Geländeschatten (ohne Bäume)';
  ui.slider.value = state.minutes;
  ui.time.textContent = fmtMinutes(state.minutes);
  ui.sunInfo.innerHTML = sun.altitude > 0
    ? `☀ ${compass16(sun.azimuth)} ${Math.round(sun.azimuth)}° · Höhe ${sun.altitude.toFixed(1)}°`
    : '☾ Sonne unter dem Horizont';
  ui.sunInfo.title = `Aufgang ${fmtTime(times.sunrise)} · Mittag ${fmtTime(times.noon)} · Untergang ${fmtTime(times.sunset)}`;
  $('#sun-times').textContent = `↑ ${fmtTime(times.sunrise)}   ↓ ${fmtTime(times.sunset)}`;

  updateClosures();
  drawSunRay(center, sun);
  drawSegments(sun);
  const c = map.getCenter();
  colorPins(state.selected ? sun : sunPosition(date, c.lat, c.lng));
  if (state.selected) panel.update({ day: state.day, minutes: state.minutes, sun, forest: state.forest });
}

// ------------------------------------------------------------------ Bedienung
ui.slider.addEventListener('input', () => { state.minutes = +ui.slider.value; update(); });
ui.day.addEventListener('input', () => { state.day = isoFromIndex(+state.day.slice(0, 4), +ui.day.value); update(); });
const about = $('#about');
$('#about-btn').addEventListener('click', () => about.showModal());
about.querySelector('[data-about-close]').addEventListener('click', () => about.close());
about.addEventListener('click', (e) => { if (e.target === about) about.close(); });   // Klick auf den Hintergrund
ui.date.addEventListener('change', () => { if (ui.date.value) { state.day = ui.date.value; update(); } });
ui.today.addEventListener('click', () => {
  state.day = berlinToday();
  state.minutes = Math.round(berlinMinutes(new Date()) / 5) * 5;
  update();
});
for (const btn of document.querySelectorAll('[data-day-step]')) {
  btn.addEventListener('click', () => {
    const d = new Date(`${state.day}T12:00:00Z`);
    d.setUTCDate(d.getUTCDate() + Number(btn.dataset.dayStep));
    state.day = d.toISOString().slice(0, 10);
    update();
  });
}
ui.forest.addEventListener('click', () => {
  state.forest = !state.forest;
  localStorage.setItem('sonnenfels.forest', state.forest ? '1' : '0');
  update();
});
ui.search.addEventListener('change', () => {
  const c = state.crags.find((x) => x.name.toLowerCase() === ui.search.value.trim().toLowerCase());
  if (c) { select(c.id); ui.search.blur(); }
});

let last = 0;
function tick(ts) {
  if (!state.playing) return;
  if (ts - last > 70) {
    last = ts;
    const [lat, lon] = refPoint();
    const t = sunTimes(state.day, lat, lon);
    const start = t.sunrise ? berlinMinutes(t.sunrise) - 30 : 0;
    const end = t.sunset ? berlinMinutes(t.sunset) + 30 : 1440;
    state.minutes = state.minutes + 5 > end || state.minutes < start ? Math.floor(start / 5) * 5 : state.minutes + 5;
    update();
  }
  requestAnimationFrame(tick);
}
ui.play.addEventListener('click', () => {
  state.playing = !state.playing;
  ui.play.textContent = state.playing ? '❚❚' : '▶';
  ui.play.setAttribute('aria-label', state.playing ? 'Pause' : 'Abspielen');
  if (state.playing) requestAnimationFrame(tick);
});
map.on('moveend', () => { if (!state.selected) update(); });
document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && state.selected && !about.open) select(null); });

// Höhe der Zeitleiste als CSS-Variable (mobil sitzt das Dashboard darüber)
const timebar = document.querySelector('.timebar');
new ResizeObserver(() => document.body.style.setProperty('--tb-h', `${timebar.offsetHeight}px`)).observe(timebar);

/** Datensatz-Umschalter nur zeigen, wenn der lokale frankenjura.com-Export existiert. */
async function initDatasets() {
  // Vite liefert für fehlende Dateien index.html (200) aus → Inhaltstyp prüfen
  const ok = await fetch(`${DATASETS.fj.dir}/crags.json`, { method: 'HEAD' })
    .then((r) => r.ok && (r.headers.get('content-type') || '').includes('json')).catch(() => false);
  if (!ok) { state.dataset = 'dav'; return; }
  ui.dataset.hidden = false;
  ui.dataset.value = state.dataset;
  ui.dataset.addEventListener('change', async () => {
    state.dataset = ui.dataset.value;
    localStorage.setItem('sonnenfels.dataset', state.dataset);
    await select(null);
    await loadCrags();
    update();
  });
}

initDatasets().then(loadCrags).then(update);
