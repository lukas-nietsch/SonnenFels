#!/usr/bin/env python3
"""Vergleicht die erkannten Ausrichtungen (data/walls_crags.csv) mit den Referenzen
aus data/reference_walls.gpkg.

Pro Referenzzeile:
  - fehler:  Winkel zwischen Referenz(bogen) und erkannter Hauptausrichtung
  - anteil:  Anteil der erkannten Wandfläche, der innerhalb ±TOL° der Referenz liegt
  - ok:      fehler ≤ TOL  (oder bei Türmen/mehreren Wänden: anteil ≥ 15 %)

Aufruf: python3 pipeline/eval_walls.py   → Tabelle + data/walls_eval.csv
        python3 pipeline/eval_walls.py --suffix _dgm   → liest walls_crags_dgm.csv, schreibt walls_eval_dgm.csv
"""
import argparse
import csv

import numpy as np

from common import DATA, OUT, angdiff, angle_in_arcs, load_reference_rows, parse_aspect_field

TOL = 30.0


def arc_distance(angle, arcs):
    if angle_in_arcs(angle, arcs):
        return 0.0
    return min(min(angdiff(angle, a), angdiff(angle, b)) for a, b in arcs)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--suffix", default="")
    args = ap.parse_args()
    det = {}
    with open(OUT / f"walls_crags{args.suffix}.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            det[int(r["crag_id"])] = r
    refs = [r for r in load_reference_rows() if parse_aspect_field(r["aspect"])]
    walls_per_crag = {}
    for r in refs:
        walls_per_crag[r["crag_id"]] = walls_per_crag.get(r["crag_id"], 0) + 1

    out, n_ok, n = [], 0, 0
    centers = (np.arange(36) + 0.5) * 10
    for r in sorted(refs, key=lambda r: r["name"]):
        d = det.get(r["crag_id"])
        if d is None:
            continue
        arcs = parse_aspect_field(r["aspect"])
        hist = np.array([float(v) for v in d["hist36"].split()]) if d["hist36"] else np.zeros(36)
        total = hist.sum()
        inside = sum(h for c, h in zip(centers, hist) if angle_in_arcs(c, arcs, tol=TOL))
        share = inside / total if total else 0.0
        main = float(d["main_aspect"]) if d["main_aspect"] else None
        err = arc_distance(main, arcs) if main is not None else None
        multi = walls_per_crag[r["crag_id"]] > 1 or any(a != b for a, b in arcs)
        ok = (err is not None and err <= TOL) or (multi and share >= 0.15)
        n += 1
        n_ok += ok
        out.append({"crag_id": r["crag_id"], "name": r["name"], "wall": r["wall"], "referenz": r["aspect"],
                    "erkannt_haupt": d["main_dir"], "erkannt_bereiche": d["ranges"],
                    "fehler_grad": "" if err is None else round(err),
                    "anteil_passend": round(share, 2), "konfidenz": d["confidence"],
                    "snap_m": d["snap_m"], "quelle": d.get("source", "dgm1"), "ok": "ja" if ok else "NEIN"})

    with open(OUT / f"walls_eval{args.suffix}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)

    fmt = "{:<34} {:<9} {:<6} {:<22} {:>6} {:>6} {:<9} {:>4}"
    print(fmt.format("Fels", "Referenz", "Haupt", "Bereiche", "Fehler", "Anteil", "Konfidenz", "ok"))
    for o in out:
        print(fmt.format(o["name"][:34], o["referenz"][:9], o["erkannt_haupt"], o["erkannt_bereiche"][:22],
                         str(o["fehler_grad"]), f"{o['anteil_passend']:.0%}", o["konfidenz"], o["ok"]))
    errs = [o["fehler_grad"] for o in out if o["fehler_grad"] != ""]
    print(f"\n{n_ok}/{n} ok (Toleranz ±{TOL:.0f}°); Median-Fehler der Hauptausrichtung "
          f"{np.median(errs):.0f}°" if errs else "")


if __name__ == "__main__":
    main()
