// Dashboard-Panel für einen ausgewählten Fels.
import { dayChart, horizonChart, yearChart } from './charts.js';
import { renderPolar } from './polar.js';
import { dayCurve, daySummary, prepareDetail, shares, yearSeries } from './solar.js';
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

/** Horizont je Azimut als flächengewichteter Median der Segmente, die in diese Richtung schauen. */
function facingHorizon(detail) {
  const out = new Array(360).fill(null);
  for (let a = 0; a < 360; a++) {
    const cand = [];
    for (const s of detail.segments) {
      if (!s.hor) continue;
      if (Math.abs(((a - s.aspect + 540) % 360) - 180) < 90) cand.push([s.hor[a], s.area]);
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

  show(detail) {
    const d = prepareDetail(detail);
    this.detail = d;
    this.day = null;
    this.hasH = d.hasHorizon;
    this.horizon = this.hasH ? facingHorizon(d) : null;

    const badges = [
      `<span class="badge conf-${esc(d.confidence.replace(' ', '-'))}">Erkennung: ${esc(CONF_LABEL[d.confidence] ?? d.confidence)}</span>`,
      d.blocked ? '<span class="badge blocked">gesperrt</span>' : '',
    ].join('');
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
      ${this.hasH ? `
      <section class="card">
        <h3>Sonne an der Wand <span class="muted" data-day-label></span></h3>
        <div class="kpis three">
          <div><span class="kpi-label">Sonnenstunden</span><span class="kpi-value" data-hours>–</span></div>
          <div><span class="kpi-label">Zeitfenster</span><span class="kpi-value small" data-window>–</span></div>
          <div><span class="kpi-label">Maximum</span><span class="kpi-value small" data-peak>–</span></div>
        </div>
        <div data-daychart></div>
        <div class="legend-row" data-day-legend></div>
        <p class="hint">Sonnenstunden = Mittel über die Wandfläche (eine Wand, die zur Hälfte 4 h Sonne hat, zählt 2 h).
          Zeitfenster: mindestens 10 % der Wand besonnt. Klarer Himmel, ohne Bäume.</p>
      </section>` : noHorizon}
      <section class="card">
        <h3>Jetzt <span class="muted" data-now-time></span></h3>
        <div class="stack" data-stack>
          <i class="st-sun"></i><i class="st-terrain"></i><i class="st-away"></i>
        </div>
        <div class="legend-row stack-legend" data-stack-legend></div>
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
          <span><i class="sw terrain"></i>Horizont vor der Wand</span>
          <span><i class="sw no-wall"></i>keine Wand</span>
          <span><i class="sw line sel"></i>gewählter Tag</span>
          <span><i class="sw line ref-su"></i>21.6.</span><span><i class="sw line ref-wi"></i>21.12.</span>
        </div>
      </section>
      <section class="card">
        <h3>Jahresverlauf <span class="muted">Sonnenstunden der Wand</span></h3>
        <div data-year><p class="hint">wird berechnet …</p></div>
      </section>` : ''}
    `;
    this.root.querySelector('[data-close]').addEventListener('click', () => this.onClose());
    this.root.classList.add('open');
    document.body.classList.add('panel-open');
  }

  /** Zeit-/datumsabhängige Teile aktualisieren. */
  update({ day, minutes, sun }) {
    const d = this.detail;
    if (!d) return;
    const dayChanged = day !== this.day;
    this.day = day;

    if (dayChanged) {
      this.path = sunPath(day, d.lat, d.lon, 10);
      if (this.hasH) this.computeDay(day);
    }

    // Jetzt
    const s = shares(d, sun);
    const night = sun.altitude <= 0;
    const [sunBar, terBar, awayBar] = this.root.querySelectorAll('[data-stack] i');
    sunBar.style.width = `${night ? 0 : s.sun * 100}%`;
    terBar.style.width = `${night ? 0 : s.terrain * 100}%`;
    awayBar.style.width = `${night ? 100 : s.away * 100}%`;
    this.root.querySelector('[data-stack-legend]').innerHTML = night
      ? '<span>Sonne unter dem Horizont</span>'
      : `<span><i class="sw st-sun"></i>Sonne ${pct(s.sun)}</span>` +
        (this.hasH ? `<span><i class="sw st-terrain"></i>Geländeschatten ${pct(s.terrain)}</span>` : '') +
        `<span><i class="sw st-away"></i>abgewandt ${pct(s.away)}</span>`;
    this.root.querySelector('[data-now-time]').textContent = `${fmtMinutes(minutes)} Uhr`;

    this.root.querySelector('[data-polar]').replaceChildren(renderPolar(d.polar, { sun, sunPath: this.path }));

    if (this.hasH) {
      this.root.querySelector('[data-daychart]').replaceChildren(dayChart([
        ...this.refCurves.map((r) => ({ pts: r.curve, cls: r.cls })),
        { pts: this.curve, cls: 'sel', fill: true },
      ], { now: minutes, range: DAY_RANGE }));
      this.root.querySelector('[data-horizon]').replaceChildren(horizonChart(this.horizon, [
        { pts: this.refPaths[1], cls: 'ref-su' }, { pts: this.refPaths[2], cls: 'ref-wi' },
        { pts: this.path, cls: 'sel' },
      ], sun));
    }
  }

  computeDay(day) {
    const d = this.detail;
    const year = +day.slice(0, 4);
    this.curve = dayCurve(d, day, 5);
    const sum = daySummary(this.curve, 5);
    this.refCurves = REF_DAYS.map((r) => {
      const iso = `${year}-${r.md}`;
      const curve = dayCurve(d, iso, 5);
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
      this.refCurves.map((r) => `<span><i class="sw line ${r.cls}"></i>${r.label} ${fmtH(r.hours)}</span>`).join('');

    this.renderYear(year, day);
  }

  renderYear(year, day) {
    const d = this.detail;
    const key = `${d.id}-${year}`;
    const box = this.root.querySelector('[data-year]');
    const draw = (series) => { if (this.detail === d) box.replaceChildren(yearChart(series, day)); };
    if (this.yearCache.has(key)) return draw(this.yearCache.get(key));
    clearTimeout(this.yearTimer);
    // Rechnet ~0,1–0,5 s → nach dem Zeichnen des Panels starten
    this.yearTimer = setTimeout(() => {
      const series = yearSeries(d, year, 10);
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
