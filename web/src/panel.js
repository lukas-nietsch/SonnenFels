// Dashboard-Panel für einen ausgewählten Fels.
import { dayChart, horizonChart, levelStrips, yearChart } from './charts.js';
import { closureLines, cragClosure } from './closures.js';
import { renderPolar } from './polar.js';
import { canopyHours, dayCurve, daySummary, levelSplit, prepareDetail, shares, yearSeries } from './solar.js';
import { compass16, fmtMinutes, sunPath } from './sun.js';

const CONF_LABEL = { hoch: 'hoch', mittel: 'mittel', niedrig: 'niedrig', 'kein Fels': 'kein Fels erkannt' };
const REF_DAYS = [
  { md: '03-21', label: '21. März', cls: 'ref-eq' },
  { md: '06-21', label: '21. Juni', cls: 'ref-su' },
  { md: '12-21', label: '21. Dez.', cls: 'ref-wi' },
];
const DAY_RANGE = [4 * 60, 22 * 60];

const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const fmt = (v, unit = '', digits = 0) => (v == null ? '–' : `${Number(v).toFixed(digits)}${unit}`);
const fmtH = (h) => `${h.toFixed(1).replace('.', ',')} h`;
const pct = (x) => `${Math.round(x * 100)} %`;
const deDate = (iso) => new Date(`${iso}T12:00:00Z`).toLocaleDateString('de-DE', { day: 'numeric', month: 'long', year: 'numeric' });

/** Horizont je Azimut (Variante v, Höhenstufe l) als flächengewichteter Median der Segmente,
 *  die in diese Richtung schauen. */
function facingHorizon(detail, v, l = 1) {
  const out = new Array(360).fill(null);
  for (let a = 0; a < 360; a++) {
    const cand = [];
    for (const s of detail.segments) {
      if (!s.hor) continue;
      if (Math.abs(((a - s.aspect + 540) % 360) - 180) < 90) cand.push([s.hor[v][l][a], s.area]);
    }
    if (!cand.length) continue;
    cand.sort((p, q) => p[0] - q[0]);
    const half = cand.reduce((t, c) => t + c[1], 0) / 2;
    let acc = 0;
    for (const [h, w] of cand) { acc += w; if (acc >= half) { out[a] = h; break; } }
  }
  return out;
}

export class Panel {
  constructor(root, { onClose }) {
    this.root = root;
    this.onClose = onClose;
    this.detail = null;
    this.yearCache = new Map();
  }

  show(detail, { closures = [], meta = {} } = {}) {
    const d = prepareDetail(detail);
    this.detail = d;
    this.closures = closures;
    this.closureMeta = meta;
    this.day = null;
    this.forest = null;
    this.hasH = d.hasHorizon;
    this.horizons = this.hasH ? [facingHorizon(d, 1), facingHorizon(d, 0)] : null;

    const badges = [
      `<span class="badge conf-${esc(d.confidence.replace(' ', '-'))}">Erkennung: ${esc(CONF_LABEL[d.confidence] ?? d.confidence)}</span>`,
      '<span data-closure-badge></span>',
    ].join('');
    // Datensatz frankenjura.com: Angaben der Quelle (Ausrichtung zum Vergleich mit der Erkennung, Link)
    const fjInfo = d.url ? `<div class="fj-info">frankenjura.com: Ausrichtung <b>${esc(d.fjOrientation || '–')}</b>${
      d.fjHeight ? ` · Höhe ${esc(d.fjHeight)}` : ''}${d.fjVegetation ? ` · Bewuchs ${esc(d.fjVegetation)}` : ''} ·
      <a href="${esc(d.url)}" target="_blank" rel="noopener">Seite</a></div>` : '';
    const slopeLegend = d.slopeClasses.map((lo, k) => {
      const hi = d.slopeClasses[k + 1];
      return `<span><i class="sw bar-s${k}"></i>${hi ? `${lo}–${hi}°` : `≥ ${lo}°`}</span>`;
    }).join('');
    const noHorizon = `<p class="hint warn">Für diesen Fels gibt es noch keine Geländeschatten-Berechnung
      (Wanderkennung: ${esc(CONF_LABEL[d.confidence] ?? d.confidence)}). Gezeigt wird nur, ob die Wand zur Sonne gewandt ist.</p>`;

    this.root.innerHTML = `
      <header class="panel-head">
        <div>
          <h2>${esc(d.name)}</h2>
          <div class="badges">${badges}</div>
          ${fjInfo}
        </div>
        <button class="icon-btn" data-close aria-label="Schließen">✕</button>
      </header>
      <section class="kpis">
        <div><span class="kpi-label">Hauptausrichtung</span>
             <span class="kpi-value">${d.mainAspect == null ? '–' : `${compass16(d.mainAspect)} <small>${Math.round(d.mainAspect)}°</small>`}</span></div>
        <div><span class="kpi-label">Ausrichtungen</span><span class="kpi-value small">${esc(d.ranges || '–')}</span></div>
        <div><span class="kpi-label">Wandhöhe ca.</span><span class="kpi-value">${fmt(d.maxHeight, ' m')}</span></div>
        <div><span class="kpi-label">Wandfläche ca.</span><span class="kpi-value">${fmt(d.wallArea, ' m²')}</span></div>
      </section>
      <section class="card closure-card" data-closure-card></section>
      ${this.hasH ? `
      <section class="card">
        <h3>Sonne an der Wand <span class="muted" data-day-label></span></h3>
        <div class="kpis three">
          <div><span class="kpi-label">Sonnenstunden</span><span class="kpi-value" data-hours>–</span></div>
          <div><span class="kpi-label">Zeitfenster</span><span class="kpi-value small" data-window>–</span></div>
          <div><span class="kpi-label">Maximum</span><span class="kpi-value small" data-peak>–</span></div>
        </div>
        <table class="levels" data-levels></table>
        <div data-strips></div>
        <div data-daychart></div>
        <div class="legend-row" data-day-legend></div>
        <p class="hint" data-day-hint></p>
      </section>` : noHorizon}
      <section class="card">
        <h3>Jetzt <span class="muted" data-now-time></span></h3>
        <div class="stack" data-stack>
          <i class="st-sun"></i><i class="st-canopy"></i><i class="st-forest"></i><i class="st-terrain"></i><i class="st-away"></i>
        </div>
        <div class="legend-row stack-legend" data-stack-legend></div>
        ${this.hasH ? '<div class="now-levels" data-now-levels></div>' : ''}
      </section>
      <section class="card">
        <h3>Ausrichtung &amp; Steilheit</h3>
        <div class="polar-wrap" data-polar></div>
        <div class="legend-row">${slopeLegend}<span><i class="sw sunpath"></i>Sonnenbahn</span></div>
      </section>
      ${this.hasH ? `
      <section class="card">
        <h3>Horizont &amp; Sonnenbahn</h3>
        <div data-horizon></div>
        <div class="legend-row">
          <span><i class="sw terrain"></i>Gelände</span>
          <span data-forest-only><i class="sw forest"></i>Wald</span>
          <span><i class="sw no-wall"></i>keine Wand</span>
          <span><i class="sw line sel"></i>gewählter Tag</span>
          <span><i class="sw line ref-su"></i>21.6.</span><span><i class="sw line ref-wi"></i>21.12.</span>
        </div>
      </section>
      <section class="card">
        <h3>Jahresverlauf <span class="muted">Sonnenstunden der Wand</span></h3>
        <div data-year><p class="hint">wird berechnet …</p></div>
        <div class="legend-row">
          <span><i class="sw line sel"></i>ganze Wand (Mittel)</span><span><i class="sw line foot"></i>Wandfuß</span>
        </div>
      </section>` : ''}
    `;
    this.root.querySelector('[data-close]').addEventListener('click', () => this.onClose());
    this.root.classList.add('open');
    document.body.classList.add('panel-open');
  }

  /** Zeit-/datumsabhängige Teile aktualisieren. */
  update({ day, minutes, sun, forest }) {
    const d = this.detail;
    if (!d) return;
    const dayChanged = day !== this.day || forest !== this.forest;
    this.day = day;
    this.forest = forest;

    if (dayChanged) {
      this.renderClosures(day);
      this.path = sunPath(day, d.lat, d.lon, 10);
      if (this.hasH) this.computeDay(day);
      const fo = this.root.querySelector('[data-forest-only]');
      if (fo) fo.hidden = !forest;
    }

    // Jetzt
    const s = shares(d, sun, forest);
    const night = sun.altitude <= 0;
    const [sunBar, canBar, forBar, terBar, awayBar] = this.root.querySelectorAll('[data-stack] i');
    sunBar.style.width = `${night ? 0 : s.sun * 100}%`;
    canBar.style.width = `${night ? 0 : s.canopy * 100}%`;
    forBar.style.width = `${night ? 0 : s.forest * 100}%`;
    terBar.style.width = `${night ? 0 : s.terrain * 100}%`;
    awayBar.style.width = `${night ? 100 : s.away * 100}%`;
    this.root.querySelector('[data-stack-legend]').innerHTML = night
      ? '<span>Sonne unter dem Horizont</span>'
      : `<span><i class="sw st-sun"></i>Sonne ${pct(s.sun)}</span>` +
        (this.hasH && forest ? `<span><i class="sw st-canopy"></i>Kronendach ${pct(s.canopy)}</span>` : '') +
        (this.hasH && forest ? `<span><i class="sw st-forest"></i>Waldschatten ${pct(s.forest)}</span>` : '') +
        (this.hasH ? `<span><i class="sw st-terrain"></i>Geländeschatten ${pct(s.terrain)}</span>` : '') +
        `<span><i class="sw st-away"></i>abgewandt ${pct(s.away)}</span>`;
    if (this.hasH) {
      const lv = levelSplit(d, sun, forest);
      this.root.querySelector('[data-now-levels]').innerHTML = ['Oben', 'Mitte', 'Wandfuß']
        .map((name, i) => `<span>${name} <b>${pct(lv.sun[2 - i])}</b>` +
          (forest && lv.canopy[2 - i] >= 0.005 ? ` <em class="canopy-txt">+${pct(lv.canopy[2 - i])} gefiltert</em>` : '') + '</span>').join('');
    }
    this.root.querySelector('[data-now-time]').textContent = `${fmtMinutes(minutes)} Uhr`;

    this.root.querySelector('[data-polar]').replaceChildren(renderPolar(d.polar, { sun, sunPath: this.path }));

    if (this.hasH) {
      this.root.querySelector('[data-strips]').replaceChildren(levelStrips(this.curve, { now: minutes, range: DAY_RANGE }));
      this.root.querySelector('[data-daychart]').replaceChildren(dayChart([
        ...this.refCurves.map((r) => ({ pts: r.curve, cls: r.cls })),
        ...(forest ? [{ pts: this.curve.map((p) => ({ minutes: p.minutes, share: p.canopy })), cls: 'canopy', fill: true }] : []),
        { pts: this.curve, cls: 'sel', fill: true },
      ], { now: minutes, range: DAY_RANGE }));
      const hz = forest
        ? [{ h: this.horizons[0], cls: 'forest' }, { h: this.horizons[1], cls: 'terrain' }]
        : [{ h: this.horizons[1], cls: 'terrain' }];
      this.root.querySelector('[data-horizon]').replaceChildren(horizonChart(hz, [
        { pts: this.refPaths[1], cls: 'ref-su' }, { pts: this.refPaths[2], cls: 'ref-wi' },
        { pts: this.path, cls: 'sel' },
      ], sun));
    }
  }

  /** Sperrungen (IG Klettern) für den gewählten Tag. */
  renderClosures(day) {
    const { status, items } = cragClosure(this.closures, day);
    const badge = this.root.querySelector('[data-closure-badge]');
    badge.outerHTML = status === 'closed'
      ? '<span class="badge blocked" data-closure-badge>gesperrt</span>'
      : status === 'partial'
        ? '<span class="badge partial" data-closure-badge>teilweise gesperrt</span>'
        : '<span data-closure-badge></span>';
    const card = this.root.querySelector('[data-closure-card]');
    const src = this.closureMeta.source
      ? `<a href="${esc(this.closureMeta.source)}" target="_blank" rel="noopener">IG Klettern</a>`
      : 'IG Klettern';
    const stand = this.closureMeta.fetched ? `, Stand ${this.closureMeta.fetched.split('-').reverse().join('.')}` : '';
    if (!items.length) {
      card.className = 'card closure-card none';
      card.innerHTML = `<p class="hint">Keine Sperrung in der Liste der ${src}${stand}. Vor Ort immer die Beschilderung beachten.</p>`;
      return;
    }
    const head = {
      closed: `<b>Am ${esc(deDate(day))} gesperrt</b>`,
      partial: `<b>Am ${esc(deDate(day))} teilweise gesperrt</b>`,
      open: `Am ${esc(deDate(day))} keine Sperrung`,
    }[status];
    card.className = `card closure-card ${status}`;
    card.innerHTML = `<h3>Sperrungen</h3><p class="closure-head">${head}</p><ul class="closures">` +
      items.map((x) => {
        const L = closureLines(x);
        const state = x.active ? (x.c.partial ? 'Teilsperrung aktiv' : 'aktiv') : x.released ? 'freigegeben' : 'nicht aktiv';
        return `<li class="${x.active ? 'active' : ''}">
          <div><b>${esc(L.period)}</b> · ${esc(x.c.reason || 'Sperrung')} <span class="cl-state">${state}</span></div>
          <div class="muted-line">${esc(L.kind)}${x.c.partial ? ' · <b>Teilsperrung</b>' : ''}${
            x.c.name !== this.detail.name ? ` · Eintrag „${esc(x.c.name)}“` : ''}</div>
          ${L.extra.map((e) => `<div class="muted-line">${esc(e)}</div>`).join('')}
          ${x.c.note ? `<div class="cl-note">${esc(x.c.note)}</div>` : ''}
        </li>`;
      }).join('') +
      `</ul><p class="hint">Quelle: ${src}${stand}. Flexible Sperrungen können vorzeitig aufgehoben, neue kurzfristig
        verhängt werden – Beschilderung vor Ort hat Vorrang.</p>`;
  }

  computeDay(day) {
    const d = this.detail;
    const year = +day.slice(0, 4);
    const forest = this.forest;
    this.curve = dayCurve(d, day, forest, 5);
    const sum = daySummary(this.curve, 5);
    this.refCurves = REF_DAYS.map((r) => {
      const iso = `${year}-${r.md}`;
      const curve = dayCurve(d, iso, forest, 5);
      return { ...r, iso, curve, hours: daySummary(curve, 5).hours };
    });
    this.refPaths = this.refCurves.map((r) => sunPath(r.iso, d.lat, d.lon, 10));

    this.root.querySelector('[data-day-label]').textContent = deDate(day);
    this.root.querySelector('[data-hours]').textContent = fmtH(sum.hours);
    this.root.querySelector('[data-window]').textContent =
      sum.from == null ? 'keine Sonne' : `${fmtMinutes(sum.from)}–${fmtMinutes(sum.to)}`;
    this.root.querySelector('[data-peak]').textContent =
      sum.peak.minutes == null ? '–' : `${pct(sum.peak.share)} um ${fmtMinutes(sum.peak.minutes)}`;
    this.root.querySelector('[data-day-legend]').innerHTML =
      `<span><i class="sw line sel"></i>gewählter Tag ${fmtH(sum.hours)}</span>` +
      (forest ? `<span><i class="sw line canopy"></i>Kronendach ${fmtH(canopyHours(this.curve))}</span>` : '') +
      this.refCurves.map((r) => `<span><i class="sw line ${r.cls}"></i>${r.label} ${fmtH(r.hours)}</span>`).join('');

    // Höhenstufen
    const win = (x) => (x.from != null ? `${fmtMinutes(x.from)}–${fmtMinutes(x.to)}` : x.hours >= 0.05 ? 'nur vereinzelt' : 'keine Sonne');
    const rows = [[2, 'Oben', '2 m unter der Oberkante'], [1, 'Mitte', 'halbe Wandhöhe'], [0, 'Wandfuß', '2 m über dem Boden']];
    this.root.querySelector('[data-levels]').innerHTML =
      `<thead><tr><th>Höhe</th><th>Sonne</th><th>Zeitfenster</th>${forest ? '<th title="Sonne nur gefiltert durch das Kronendach direkt vor der Wand (Sonnenflecken)">Kronendach</th>' : ''}</tr></thead><tbody>` +
      rows.map(([k, name, tip]) => {
        const x = daySummary(this.curve, 5, 0.1, k);
        const can = forest ? `<td class="canopy-txt">${fmtH(canopyHours(this.curve, 5, k))}</td>` : '';
        return `<tr class="${k === 0 ? 'foot' : ''}" title="${tip}"><td>${name}</td><td>${fmtH(x.hours)}</td><td>${win(x)}</td>${can}</tr>`;
      }).join('') + '</tbody>';
    this.root.querySelector('[data-day-hint]').textContent =
      'Sonnenstunden = Mittel über Wandfläche und Höhenstufen (eine Wand, die zur Hälfte 4 h Sonne hat, zählt 2 h). ' +
      'Zeitfenster: mindestens 10 % besonnt. Klarer Himmel. ' +
      (forest
        ? 'Wald: Bäume und Gebäude ab 25 m vor der Wand aus dem Oberflächenmodell DOM20 (belaubt) werfen Schatten. ' +
          'Kronendach näher an der Wand: „Kronendach“ = Sonne fällt nur gefiltert durch Lücken (Sonnenflecken, ' +
          'im Winter bei kahlem Laub deutlich mehr) – nicht in den Sonnenstunden enthalten.'
        : 'Nur Gelände, ohne Bäume.');

    this.renderYear(year, day);
  }

  renderYear(year, day) {
    const d = this.detail;
    const forest = this.forest;
    const key = `${d.id}-${year}-${forest}`;
    const box = this.root.querySelector('[data-year]');
    const draw = (series) => { if (this.detail === d) box.replaceChildren(yearChart(series, day)); };
    if (this.yearCache.has(key)) return draw(this.yearCache.get(key));
    clearTimeout(this.yearTimer);
    // Rechnet ~0,1–0,5 s → nach dem Zeichnen des Panels starten
    this.yearTimer = setTimeout(() => {
      const series = yearSeries(d, year, forest, 10);
      this.yearCache.set(key, series);
      draw(series);
    }, 30);
  }

  hide() {
    this.detail = null;
    this.root.classList.remove('open');
    document.body.classList.remove('panel-open');
  }
}
