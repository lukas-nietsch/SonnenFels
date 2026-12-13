// Felssperrungen (IG Klettern) – Status für einen gewählten Tag.
//
// Datensatz je Sperrung (aus pipeline/closures.py):
//   kind: 'fest' (jedes Jahr gleicher Zeitraum) | 'flexibel' (voller Zeitraum, vorzeitige Freigabe möglich)
//         | 'temporär' (nur im gelisteten Zeitraum)
//   from/to: regulärer Zeitraum 'MM-TT' (kann über den Jahreswechsel gehen, z. B. 10-01 → 03-31)
//   year, listedFrom, listedTo: Eintrag der aktuellen Liste (bei vorzeitiger Freigabe = Freigabedatum)
//   released, partial, reason, note

const md = (iso) => iso.slice(5);
const deShort = (mmdd) => `${mmdd.slice(3)}.${mmdd.slice(0, 2)}.`;
const deDate = (iso) => `${iso.slice(8)}.${iso.slice(5, 7)}.${iso.slice(0, 4)}`;

/** Liegt MM-TT im Zeitraum from…to (auch über den Jahreswechsel)? */
function inRange(mmdd, from, to) {
  if (!to) return mmdd >= from;
  return from <= to ? mmdd >= from && mmdd <= to : mmdd >= from || mmdd <= to;
}

/** Status einer Sperrung am Tag `iso`: { active, released, label } */
export function closureState(c, iso) {
  const y = +iso.slice(0, 4);
  if (c.kind === 'temporär') {
    const active = iso >= c.listedFrom && (!c.listedTo || iso <= c.listedTo);
    return { active, released: false };
  }
  // Jahr, zu dem der gelistete Zeitraum gehört (bei Zeitraum über den Jahreswechsel ggf. Vorjahr)
  const wraps = c.to && c.from > c.to;
  const seasonYear = wraps && md(iso) <= c.to ? y - 1 : y;
  const nominal = inRange(md(iso), c.from, c.to);
  if (c.kind === 'flexibel' && c.released && seasonYear === c.year && nominal) {
    const active = iso >= c.listedFrom && iso <= c.listedTo;
    return { active, released: !active && iso > c.listedTo };
  }
  return { active: nominal, released: false };
}

/**
 * Gesamtstatus eines Felsens am Tag `iso`:
 *   'closed' (mind. eine vollständige Sperrung aktiv) | 'partial' (nur Teilsperrungen aktiv) | 'open'
 */
export function cragClosure(list, iso) {
  if (!list || !list.length) return { status: 'open', items: [] };
  const items = list.map((c) => ({ c, ...closureState(c, iso) }));
  const act = items.filter((x) => x.active);
  const status = act.some((x) => !x.c.partial) ? 'closed' : act.length ? 'partial' : 'open';
  return { status, items };
}

const KIND_TEXT = {
  fest: 'feste Sperrung, jedes Jahr',
  flexibel: 'flexible Sperrung – wird zum vollen Zeitraum angesetzt, vorzeitige Freigabe möglich',
  'temporär': 'temporäre Sperrung',
};

/** Beschreibung einer Sperrung (HTML-sicher zu escapen vom Aufrufer). */
export function closureLines(x) {
  const { c } = x;
  const period = c.kind === 'temporär'
    ? `${deDate(c.listedFrom)} – ${c.listedTo ? deDate(c.listedTo) : 'bis auf Weiteres'}`
    : `${deShort(c.from)} – ${c.to ? deShort(c.to) : 'bis auf Weiteres'}`;
  const lines = [];
  if (c.kind === 'flexibel' && c.released) {
    lines.push(`${c.year}: vorzeitig freigegeben ab ${deDate(c.listedTo)}`);
  }
  if (c.kind === 'flexibel' && c.released) {
    lines.push('voller Zeitraum geschätzt (Liste nennt nur das Freigabedatum)');
  }
  return { period, kind: KIND_TEXT[c.kind] ?? c.kind, extra: lines };
}
