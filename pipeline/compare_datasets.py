#!/usr/bin/env python3
"""Vergleich der Ergebnisse für die beiden Fels-Datensätze DAV Felsinfo (dav) und frankenjura.com (fj).

Frage: Wie stark hängen Wand-Erkennung und Besonnung von der Eingabe-Koordinate ab?

Vorgehen
1. Paarung: Jeder fj-Fels wird dem passendsten DAV-Fels zugeordnet – Kandidaten im Umkreis von
   PAIR_RADIUS m (gemessen zur DAV-CSV-Position und zur ggf. in QGIS verschobenen Position);
   gewählt wird nach Namensähnlichkeit (normalisiert, Sektor-Zusätze entfernt). Ohne passenden
   Namen wird nur gepaart, wenn der nächste DAV-Fels näher als PAIR_DIST_ONLY m liegt.
   Mehrere fj-Sektoren können zum selben DAV-Fels gehören (n:1).
2. Je Paar: Abstand der Koordinaten, Hauptausrichtung beider Erkennungen und deren Differenz,
   Konfidenz, Wandfläche, Sonnenstunden (21.3./21.6./21.12., mit Wald, Flächenmittel und Wandfuß).
3. Plausibilität gegen Referenzen:
   a) Ausrichtungsangabe von frankenjura.com (8 Richtungen; „verschieden“ zählt nicht) – passt die
      Hauptausrichtung auf ±45°? (Achtung: Die Angabe gehört zum fj-Sektor, bevorzugt also fj.)
   b) Die 43 Referenzen des Nutzers (reference_walls.gpkg, DAV-IDs) – Bewertung wie eval_walls.py
      (±30°, bei Mehrfach-Ausrichtung Flächenanteil ≥ 15 %), für die DAV-Erkennung und für die
      Erkennung des gepaarten fj-Felsens.

Eingaben:  data/walls_crags.csv, data/sunhours_dav.csv (DAV)
           data/fj/walls_crags.csv, data/fj/sunhours_fj.csv (fj)
           (Sonnenstunden: node web/scripts/sunhours.mjs …, siehe dort)
Ausgaben:  data/fj/compare.csv (je fj-Fels), data/fj/compare.md (Zusammenfassung + größte Abweichungen)

Aufruf:    python3 pipeline/compare_datasets.py
"""
import csv
import difflib
import math
import re
import unicodedata

import numpy as np

from common import (CRAGS_CSV, DATA, TO_UTM, _load_crags_fj, angdiff, angle_in_arcs, load_reference_rows,
                    parse_aspect_field)

FJ_DIR = DATA / "fj"
PAIR_RADIUS = 400.0       # m – Suchradius für Namens-Paarung
PAIR_DIST_ONLY = 40.0     # m – Paarung allein über die Lage, wenn kein Name passt
NAME_MIN = 0.75           # Mindest-Ähnlichkeit (difflib-Ratio bzw. Enthaltensein)
TOL_FJ = 45.0             # ° – Toleranz gegen die 8-Richtungs-Angabe von frankenjura.com
TOL_REF = 30.0            # ° – wie eval_walls.py

FJ_DIRS = {"Nord": 0, "Nordost": 45, "Ost": 90, "Südost": 135, "Süd": 180, "Südwest": 225,
           "West": 270, "Nordwest": 315}


# ------------------------------------------------------------------ Namen
def norm(name):
    """Kleinbuchstaben, ohne Umlaute/Akzente; Sektor-Zusätze („01 - Linker Teil“, „(…)“) entfernt."""
    s = name.lower().replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\s\d{1,2}\b.*$", " ", s)            # „Bärenkopf 01 - Olympia“ → „bärenkopf“
    s = s.replace("gedachtnis", "gedenk").replace("ged.", "gedenk")
    s = re.sub(r"[^a-z0-9 ]+", " ", s)
    return " ".join(s.split())


def variants(name):
    """Namensvarianten: ganzer Name, Teile an | / + , und „ - “."""
    parts = {name} | set(re.split(r"\s*(?:\||/|\+|,| - | und | & )\s*", name))
    return {norm(p) for p in parts if len(norm(p)) >= 3}


def name_sim(a, b):
    best = 0.0
    for x in variants(a):
        for y in variants(b):
            r = difflib.SequenceMatcher(None, x, y).ratio()
            if len(x) >= 5 and len(y) >= 5 and (x in y or y in x):
                r = max(r, 0.9)
            best = max(best, r)
    return best


# ------------------------------------------------------------------ Daten
def read_csv(path, key):
    with open(path, encoding="utf-8") as f:
        return {int(r[key]): r for r in csv.DictReader(f)}


def fnum(v):
    return float(v) if v not in (None, "") else None


def detected_positions(rows):
    return {cid: TO_UTM.transform(float(r["lon"]), float(r["lat"])) for cid, r in rows.items()}


def arc_distance(angle, arcs):
    if angle_in_arcs(angle, arcs):
        return 0.0
    return min(min(angdiff(angle, a), angdiff(angle, b)) for a, b in arcs)


def ref_ok(row, arcs, multi):
    """Bewertung wie eval_walls.py: Hauptausrichtung ±30° oder (Mehrfach) ≥ 15 % Fläche im Bereich."""
    if row is None or not row["main_aspect"]:
        return None, None
    hist = np.array([float(v) for v in row["hist36"].split()]) if row["hist36"] else np.zeros(36)
    centers = (np.arange(36) + 0.5) * 10
    total = hist.sum()
    share = sum(h for c, h in zip(centers, hist) if angle_in_arcs(c, arcs, tol=TOL_REF)) / total if total else 0
    err = arc_distance(float(row["main_aspect"]), arcs)
    return (err <= TOL_REF) or (multi and share >= 0.15), err


def main():
    dav = read_csv(DATA / "walls_crags.csv", "crag_id")
    fj = read_csv(FJ_DIR / "walls_crags.csv", "crag_id")
    sun_dav = read_csv(DATA / "sunhours_dav.csv", "id")
    sun_fj = read_csv(FJ_DIR / "sunhours_fj.csv", "id")
    pos_dav = detected_positions(dav)               # verwendete Position (ggf. in QGIS verschoben)
    pos_fj = detected_positions(fj)
    raw_dav = {}                                    # Original-CSV-Position DAV
    with open(CRAGS_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            raw_dav[int(r["id"])] = TO_UTM.transform(float(r["longitude"]), float(r["latitude"]))
    fj_meta = _load_crags_fj()                      # Ausrichtungsangabe/Region frankenjura.com

    # ------------------------------------------------------------ Paarung
    ids_dav = np.array(sorted(dav))
    xy_dav = np.array([pos_dav[i] for i in ids_dav])
    xy_raw = np.array([raw_dav[i] for i in ids_dav])
    pairs = {}
    for cid, (x, y) in pos_fj.items():
        d = np.minimum(np.hypot(xy_dav[:, 0] - x, xy_dav[:, 1] - y), np.hypot(xy_raw[:, 0] - x, xy_raw[:, 1] - y))
        cand = np.where(d < PAIR_RADIUS)[0]
        best = None
        for k in cand:
            s = name_sim(fj[cid]["name"], dav[ids_dav[k]]["name"])
            if s >= NAME_MIN and (best is None or (s, -d[k]) > (best[1], -best[2])):
                best = (ids_dav[k], s, d[k])
        if best is None and len(d) and d.min() < PAIR_DIST_ONLY:
            k = int(d.argmin())
            best = (ids_dav[k], 0.0, d[k])
        if best:
            pairs[cid] = (int(best[0]), best[1], "Name" if best[1] >= NAME_MIN else "Lage")

    # ------------------------------------------------------------ Referenzen des Nutzers (DAV-IDs)
    refs = {}
    for r in load_reference_rows():
        arcs = parse_aspect_field(r["aspect"])
        if arcs:
            refs.setdefault(r["crag_id"], []).append(arcs)

    rows = []
    for cid, r in sorted(fj.items()):
        m = fj_meta.get(cid, {})
        o = {"fj_id": cid, "fj_name": r["name"], "region": m.get("region", ""),
             "fj_orientation": m.get("orientation", ""), "fj_conf": r["confidence"],
             "fj_main": fnum(r["main_aspect"]), "fj_dir": r["main_dir"], "fj_ranges": r["ranges"],
             "fj_area": fnum(r["area"]), "fj_source": r["source"]}
        sf = sun_fj.get(cid, {})
        for k in ("mar_w", "jun_w", "dec_w", "mar_w_foot", "mar_g"):
            o[f"fj_{k}"] = fnum(sf.get(k))
        # Plausibilität gegen die fj-Ausrichtungsangabe
        ref_dir = FJ_DIRS.get(o["fj_orientation"])
        o["fj_vs_orient"] = None if ref_dir is None or o["fj_main"] is None else round(angdiff(o["fj_main"], ref_dir))
        p = pairs.get(cid)
        if p:
            did, sim, how = p
            dr = dav[did]
            o.update({"dav_id": did, "dav_name": dr["name"], "pair_by": how, "name_sim": round(sim, 2),
                      "dist_csv": round(math.dist(pos_fj[cid], raw_dav[did])),
                      "dist_used": round(math.dist(pos_fj[cid], pos_dav[did])),
                      "dav_conf": dr["confidence"], "dav_main": fnum(dr["main_aspect"]),
                      "dav_dir": dr["main_dir"], "dav_ranges": dr["ranges"], "dav_area": fnum(dr["area"])})
            sd = sun_dav.get(did, {})
            for k in ("mar_w", "jun_w", "dec_w", "mar_w_foot", "mar_g"):
                o[f"dav_{k}"] = fnum(sd.get(k))
            if o["fj_main"] is not None and o["dav_main"] is not None:
                o["aspect_diff"] = round(angdiff(o["fj_main"], o["dav_main"]))
            if o["fj_mar_w"] is not None and o["dav_mar_w"] is not None:
                o["sun_mar_diff"] = round(o["fj_mar_w"] - o["dav_mar_w"], 2)
            o["dav_vs_orient"] = (None if ref_dir is None or o["dav_main"] is None
                                  else round(angdiff(o["dav_main"], ref_dir)))
            if did in refs:
                arcs_all = refs[did]
                arcs = [a for arcs in arcs_all for a in arcs]
                multi = len(arcs_all) > 1 or any(a != b for a, b in arcs)
                o["ref_aspect"] = "; ".join(f"{a:.0f}-{b:.0f}" for a, b in arcs)
                o["ref_ok_dav"], _ = ref_ok(dr, arcs, multi)
                o["ref_ok_fj"], _ = ref_ok(r, arcs, multi)
        rows.append(o)

    cols = sorted({k for o in rows for k in o}, key=lambda k: list(rows[0]).index(k) if k in rows[0] else 99)
    with open(FJ_DIR / "compare.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    report(rows, dav, fj, pairs)


def _h(v):
    """Sonnenstunden für die Tabelle („–“ = keine Besonnungsrechnung, z. B. ohne Horizont)."""
    return "–" if v is None else f"{v:.1f}"


def pct(a, n):
    return f"{a}/{n} ({a / n:.0%})" if n else "–"


def report(rows, dav, fj, pairs):
    L = []
    P = [o for o in rows if "dav_id" in o]
    L.append("# Vergleich DAV Felsinfo ↔ frankenjura.com\n")
    L.append(f"- Felsen: DAV {len(dav)}, frankenjura.com {len(fj)} (Gebiet wie DAV, Sektoren mit gleicher "
             f"Koordinate zusammengefasst)")
    L.append(f"- Gepaart: {len(P)} fj-Felsen zu {len({o['dav_id'] for o in P})} DAV-Felsen "
             f"(Name {sum(o['pair_by'] == 'Name' for o in P)}, nur Lage {sum(o['pair_by'] == 'Lage' for o in P)}); "
             f"ohne Partner: {len(rows) - len(P)}")
    d = np.array([o["dist_csv"] for o in P])
    du = np.array([o["dist_used"] for o in P])
    L.append(f"- Abstand fj ↔ DAV-CSV: Median {np.median(d):.0f} m, 90 % ≤ {np.percentile(d, 90):.0f} m; "
             f"zu DAV nach QGIS-Korrektur: Median {np.median(du):.0f} m\n")

    L.append("## Konfidenz der Wand-Erkennung\n")
    confs = ["hoch", "mittel", "niedrig", "kein Fels"]
    L.append("| DAV \\ fj | " + " | ".join(confs) + " |")
    L.append("|---|" + "---|" * len(confs))
    for a in confs:
        L.append(f"| {a} | " + " | ".join(str(sum(o["dav_conf"] == a and o["fj_conf"] == b for o in P))
                                         for b in confs) + " |")
    L.append("")
    L.append("Gesamt (alle Felsen je Datensatz): " + ", ".join(
        f"{c} DAV {sum(r['confidence'] == c for r in dav.values())} / fj {sum(r['confidence'] == c for r in fj.values())}"
        for c in confs) + "\n")

    L.append("## Hauptausrichtung gepaarter Felsen\n")
    ad = np.array([o["aspect_diff"] for o in P if o.get("aspect_diff") is not None])
    L.append(f"- Differenz Median {np.median(ad):.0f}°; ≤ 15°: {pct(int((ad <= 15).sum()), len(ad))}, "
             f"15–45°: {pct(int(((ad > 15) & (ad <= 45)).sum()), len(ad))}, > 45°: {pct(int((ad > 45).sum()), len(ad))}")
    # nach Abstand der Koordinaten aufgeschlüsselt
    for lo, hi in ((0, 20), (20, 50), (50, 100), (100, 1e9)):
        sel = [o["aspect_diff"] for o in P if o.get("aspect_diff") is not None and lo <= o["dist_csv"] < hi]
        if sel:
            sel = np.array(sel)
            L.append(f"  - Koordinaten {lo}–{'∞' if hi > 1e8 else int(hi)} m auseinander: {len(sel)} Paare, "
                     f"Median {np.median(sel):.0f}°, > 45°: {(sel > 45).mean():.0%}")
    L.append("")

    L.append("## Plausibilität\n")
    fo = [o for o in P if o.get("fj_vs_orient") is not None and o.get("dav_vs_orient") is not None]
    L.append(f"- Gegen Ausrichtungsangabe frankenjura.com (±{TOL_FJ:.0f}°, {len(fo)} gepaarte Felsen mit Angabe): "
             f"fj-Erkennung {pct(sum(o['fj_vs_orient'] <= TOL_FJ for o in fo), len(fo))}, "
             f"DAV-Erkennung {pct(sum(o['dav_vs_orient'] <= TOL_FJ for o in fo), len(fo))}")
    fa = [o for o in rows if o.get("fj_vs_orient") is not None]
    L.append(f"- Alle fj-Felsen mit Angabe: {pct(sum(o['fj_vs_orient'] <= TOL_FJ for o in fa), len(fa))}")
    rf = [o for o in P if o.get("ref_ok_dav") is not None or o.get("ref_ok_fj") is not None]
    L.append(f"- Gegen die Nutzer-Referenzen (±{TOL_REF:.0f}°, {len(rf)} fj-Felsen an {len({o['dav_id'] for o in rf})} "
             f"Referenzfelsen): DAV {pct(sum(bool(o.get('ref_ok_dav')) for o in rf), len(rf))}, "
             f"fj {pct(sum(bool(o.get('ref_ok_fj')) for o in rf), len(rf))}\n")

    L.append("## Sonnenstunden 21.3. mit Wald (Flächenmittel)\n")
    sd = np.array([o["sun_mar_diff"] for o in P if o.get("sun_mar_diff") is not None])
    if len(sd):
        L.append(f"- fj − DAV: Median {np.median(sd):+.1f} h, mittlere |Differenz| {np.abs(sd).mean():.1f} h; "
                 f"|Δ| ≥ 1 h: {pct(int((np.abs(sd) >= 1).sum()), len(sd))}, ≥ 2 h: {pct(int((np.abs(sd) >= 2).sum()), len(sd))}\n")

    def table(title, sel, key):
        L.append(f"## {title}\n")
        L.append("| fj-Fels | DAV-Fels | Abstand m | fj: Ausr. / Konf. | DAV: Ausr. / Konf. | fj-Angabe | Δ° | Sonne 21.3. fj / DAV |")
        L.append("|---|---|---|---|---|---|---|---|")
        for o in sorted(sel, key=key)[:40]:
            fn, dn = (n.replace("|", "/") for n in (o["fj_name"], o["dav_name"]))   # „|“ bricht Markdown-Tabellen
            L.append(f"| {fn} ({o['fj_id']}) | {dn} ({o['dav_id']}) | {o['dist_csv']} | "
                     f"{o['fj_dir']} / {o['fj_conf']} | {o['dav_dir']} / {o['dav_conf']} | {o['fj_orientation']} | "
                     f"{o.get('aspect_diff', '')} | {_h(o.get('fj_mar_w'))} / {_h(o.get('dav_mar_w'))} |")
        L.append("")

    table("Größte Unterschiede der Hauptausrichtung",
          [o for o in P if o.get("aspect_diff") is not None and o["aspect_diff"] > 45], lambda o: -o["aspect_diff"])
    table("Größte Unterschiede der Sonnenstunden (21.3., Wald)",
          [o for o in P if o.get("sun_mar_diff") is not None and abs(o["sun_mar_diff"]) >= 1.5],
          lambda o: -abs(o["sun_mar_diff"]))
    table("Konfidenz stark verschieden (hoch ↔ niedrig/kein Fels)",
          [o for o in P if {o["fj_conf"], o["dav_conf"]} & {"hoch"} and {o["fj_conf"], o["dav_conf"]} & {"niedrig", "kein Fels"}],
          lambda o: o["dist_csv"])

    L.append("## fj-Felsen ohne DAV-Partner\n")
    for o in rows:
        if "dav_id" not in o:
            L.append(f"- {o['fj_name']} ({o['fj_id']}, {o['region'].split('/')[-1].strip()}): "
                     f"{o['fj_dir'] or '–'} / {o['fj_conf']}")
    (FJ_DIR / "compare.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L[:40]))
    print(f"… -> {FJ_DIR / 'compare.md'}, {FJ_DIR / 'compare.csv'}")


if __name__ == "__main__":
    main()
