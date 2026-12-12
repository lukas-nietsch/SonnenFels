#!/usr/bin/env python3
"""Phase 2: Felswände erkennen und in Segmente mit eigener Ausrichtung zerlegen.

Quelle: LiDAR-Felsoberfläche 0,5 m (lidar_surface.py), wo alle Kacheln vorliegen, sonst DGM1 (1 m).

Ablauf pro Fels:
  1. Fenster ±WIN_R um den Fels lesen, Neigung/Exposition berechnen (Horn).
  2. Felszellen = Neigung > SLOPE_MIN; zusammenhängende Bänder (8er-Nachbarschaft),
     Kleinstflächen < MIN_COMPONENT verwerfen.
  3. Zuordnung: Zelle gehört zum nächstgelegenen Fels (Voronoi) und liegt ≤ MAX_DIST entfernt.
     Es zählen nur Bänder, die innerhalb SNAP_R des Felspunkts beginnen
     (Fallback SNAP_R_FALLBACK, dann Konfidenz niedrig).
  4. Segmente: Zellen in SEG_BIN×SEG_BIN-m-Kacheln, darin nach 45°-Sektor der Exposition getrennt.
  5. Zusammenfassung pro Fels: Flächenanteile je Himmelsrichtung, Hauptausrichtung, Bereiche.

Ausgabe:
  data/walls.gpkg   Layer segments (Punkte), normals (Pfeile 8 m), crags (Zusammenfassung)
  data/walls_crags.csv
  data/qa/<id>.png  mit --plot

Aufruf:
  python3 pipeline/walls.py                 # alle Felsen
  python3 pipeline/walls.py --ids 1830 1884 --plot
  python3 pipeline/walls.py --reference --plot   # nur Felsen mit Referenz-Ausrichtung
"""
import argparse
import csv
import math
import time

import numpy as np
from osgeo import ogr, osr

from common import (COMPASS8, DATA, DGM, TO_WGS, circmean, compass8, label_fast, load_crags,
                    load_reference_rows, slope_aspect)

SLOPE_MIN = 55.0        # Grad; Fels im DGM1 (verschmierte Wände)
SLOPE_MIN_LIDAR = 60.0  # Grad; Fels in der LiDAR-Oberfläche (0,5 m, schärfer)
WIN_R = 180             # m, Fensterradius
SNAP_R = 30.0           # m, Band muss so nah am Felspunkt beginnen
SNAP_R_FALLBACK = 100.0
MAX_DIST = 150.0        # m, max. Ausdehnung eines Felsens um seinen Punkt
MIN_COMPONENT = 6       # m² Grundfläche (kleine Türme!)
SEG_BIN = 8             # m
MIN_SEG_CELLS = 4       # m² Grundfläche
HIST_BINS = 36          # 10°-Klassen für die Auswertung
SLOPE_CLASSES = (55, 65, 75)  # Untergrenzen der Steilheitsklassen (Polardiagramm)


class Source:
    """Liefert je Fels das Höhenraster: LiDAR-Felsoberfläche (falls vollständig), sonst DGM1."""

    def __init__(self, use_lidar=True):
        self.dgm = DGM()
        self.rs = None
        if use_lidar:
            try:
                from lidar_surface import RockSurface
                self.rs = RockSurface(self.dgm)
            except Exception as e:  # keine LiDAR-Raster vorhanden
                print(f"LiDAR nicht verfügbar ({e}) – nur DGM1")

    def window(self, x, y, r):
        """→ dict(z, ground, x0, y1, res, source, rock)"""
        if self.rs is not None and self.rs.covered(x, y, r):
            w = self.rs.window(x, y, r)
            return {"z": w["surf"], "ground": w["ground"], "x0": w["x0"], "y1": w["y1"], "res": w["res"],
                    "source": "lidar", "rock": w["rock"]}
        z, x0, y1 = self.dgm.window(x, y, r)
        return {"z": z, "ground": z, "x0": x0, "y1": y1, "res": 1.0, "source": "dgm1", "rock": None}


def analyse_crag(crag, all_xy, all_ids, src):
    w = src.window(crag["x"], crag["y"], WIN_R)
    z, x0, y1, res = w["z"], w["x0"], w["y1"], w["res"]
    slope, aspect = slope_aspect(z, res)
    valid = ~np.isnan(z)
    n = z.shape[0]
    cx = x0 + (np.arange(n) + 0.5) * res  # Spalten-Mittelpunkte (x)
    cy = y1 - (np.arange(n) + 0.5) * res  # Zeilen-Mittelpunkte (y)
    X, Y = np.meshgrid(cx, cy)
    cell = res * res
    smin = SLOPE_MIN_LIDAR if w["source"] == "lidar" else SLOPE_MIN

    rock = (slope > smin) & valid
    labels, ncomp = label_fast(rock)
    sizes = np.bincount(labels.ravel(), minlength=ncomp + 1) * cell
    rock &= sizes[labels] >= MIN_COMPONENT

    # Voronoi gegenüber Nachbarfelsen
    d_own = np.hypot(X - crag["x"], Y - crag["y"])
    near = np.hypot(all_xy[:, 0] - crag["x"], all_xy[:, 1] - crag["y"]) < WIN_R * 1.5 + MAX_DIST
    own = d_own <= MAX_DIST
    for (ox, oy), oid in zip(all_xy[near], all_ids[near]):
        if oid != crag["id"]:
            own &= d_own <= np.hypot(X - ox, Y - oy)
    cand = rock & own

    result = {"snap_m": None, "confidence": "kein Fels", "segments": [], "hist": np.zeros(HIST_BINS),
              "polar": np.zeros((HIST_BINS, len(SLOPE_CLASSES))), "source": w["source"]}
    raster = (z, slope, aspect, np.zeros_like(rock), x0, y1, res, smin)
    if not cand.any():
        return result, raster

    snap = float(d_own[cand].min())
    result["snap_m"] = snap
    radius = SNAP_R if snap <= SNAP_R else SNAP_R_FALLBACK
    comps = np.unique(labels[cand & (d_own <= radius)])
    comps = comps[comps > 0]
    sel = cand & np.isin(labels, comps)
    raster = (z, slope, aspect, sel, x0, y1, res, smin)
    if not sel.any():
        return result, raster

    # Flächengewicht ~ wahre Wandfläche einer Zelle (Grundriss / cos(Neigung))
    area = cell / np.cos(np.radians(np.clip(slope, 0, 85)))
    ground = w["ground"]
    a_sel, w_sel = aspect[sel], area[sel]
    result["hist"] = np.bincount((a_sel // (360 / HIST_BINS)).astype(int) % HIST_BINS,
                                 weights=w_sel, minlength=HIST_BINS)
    scls = np.clip(np.searchsorted(SLOPE_CLASSES, slope[sel], side="right") - 1, 0, len(SLOPE_CLASSES) - 1)
    abin = (a_sel // (360 / HIST_BINS)).astype(int) % HIST_BINS
    result["polar"] = np.bincount(abin * len(SLOPE_CLASSES) + scls, weights=w_sel,
                                  minlength=HIST_BINS * len(SLOPE_CLASSES)).reshape(HIST_BINS, -1)

    # Segmente: räumliche Kacheln × 45°-Sektor
    rr, cc = np.nonzero(sel)
    xs, ys = X[rr, cc], Y[rr, cc]
    sector = (((aspect[rr, cc] + 22.5) % 360) // 45).astype(int)
    key = (np.floor(xs / SEG_BIN).astype(np.int64) * 1_000_003
           + np.floor(ys / SEG_BIN).astype(np.int64)) * 8 + sector
    for k in np.unique(key):
        m = key == k
        if m.sum() * cell < MIN_SEG_CELLS:
            continue
        r_, c_ = rr[m], cc[m]
        wt = area[r_, c_]
        zz = z[r_, c_]
        zb = float(np.nanmin(ground[r_, c_]))
        result["segments"].append({
            "x": float(np.average(xs[m], weights=wt)), "y": float(np.average(ys[m], weights=wt)),
            "aspect": circmean(aspect[r_, c_], wt), "slope": float(np.average(slope[r_, c_], weights=wt)),
            "cells": int(m.sum()), "area": float(wt.sum()),
            "z_base": min(zb, float(zz.min())), "z_top": float(zz.max()),
            "height": float(zz.max() - min(zb, float(zz.min()))),
        })

    total = sum(s["area"] for s in result["segments"])
    if snap > SNAP_R or total < 40:
        result["confidence"] = "niedrig"
    elif snap > 10 or total < 150:
        result["confidence"] = "mittel"
    else:
        result["confidence"] = "hoch"
    return result, raster


def summarize(hist):
    """Hauptausrichtung (Peak der geglätteten Verteilung) und Anteile je 8er-Sektor."""
    total = hist.sum()
    if total <= 0:
        return None, {}, ""
    k = np.array([1, 2, 3, 2, 1], float)
    sm = np.array([np.dot(k, np.take(hist, range(i - 2, i + 3), mode="wrap")) for i in range(HIST_BINS)])
    i = int(np.argmax(sm))
    idx = np.arange(i - 4, i + 5) % HIST_BINS              # ±45° um den Peak
    peak = circmean((idx + 0.5) * 10, hist[idx])
    centers = (np.arange(HIST_BINS) + 0.5) * 10
    shares8 = np.zeros(8)
    np.add.at(shares8, (((centers + 22.5) % 360) // 45).astype(int), hist)
    shares8 /= total
    shares = {n: float(s) for n, s in zip(COMPASS8, shares8)}
    # Ausrichtungsbereiche: zusammenhängende Sektoren mit ≥ 10 % (im Uhrzeigersinn)
    on = shares8 >= 0.10
    runs = []
    if on.all():
        runs = [list(range(8))]
    elif on.any():
        start = int(np.argmin(on))  # bei einem "aus"-Sektor beginnen
        cur = []
        for j in range(1, 9):
            s = (start + j) % 8
            if on[s]:
                cur.append(s)
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
    ranges = ", ".join("-".join(COMPASS8[s] for s in run) for run in runs)
    return peak, shares, ranges


# ---------------------------------------------------------------- Ausgabe
def write_outputs(crags, results, suffix=""):
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(25832)
    path = DATA / f"walls{suffix}.gpkg"
    path.unlink(missing_ok=True)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(path))

    def layer(name, geom, fields):
        lyr = ds.CreateLayer(name, srs, geom, options=["FID=fid"])
        for fname, ftype in fields:
            lyr.CreateField(ogr.FieldDefn(fname, ftype))
        return lyr

    segf = [("crag_id", ogr.OFTInteger), ("name", ogr.OFTString), ("aspect", ogr.OFTReal),
            ("dir", ogr.OFTString), ("slope", ogr.OFTReal), ("cells", ogr.OFTInteger),
            ("area", ogr.OFTReal), ("z_base", ogr.OFTReal), ("height", ogr.OFTReal)]
    seg_lyr = layer("segments", ogr.wkbPoint, segf)
    nrm_lyr = layer("normals", ogr.wkbLineString, segf)
    cragf = [("crag_id", ogr.OFTInteger), ("name", ogr.OFTString), ("confidence", ogr.OFTString),
             ("main_aspect", ogr.OFTReal), ("main_dir", ogr.OFTString), ("ranges", ogr.OFTString),
             ("n_segments", ogr.OFTInteger), ("area", ogr.OFTReal), ("max_height", ogr.OFTReal),
             ("snap_m", ogr.OFTReal), ("moved_m", ogr.OFTReal), ("source", ogr.OFTString)] + [(f"s_{n}", ogr.OFTReal) for n in COMPASS8]
    crag_lyr = layer("crags", ogr.wkbPoint, cragf)

    rows = []
    ds.StartTransaction()
    for cid, res in results.items():
        c = crags[cid]
        peak, shares, ranges = summarize(res["hist"])
        for s in res["segments"]:
            vals = {"crag_id": cid, "name": c["name"], "aspect": round(s["aspect"], 1),
                    "dir": compass8(s["aspect"]), "slope": round(s["slope"], 1), "cells": s["cells"],
                    "area": round(s["area"], 1), "z_base": round(s["z_base"], 1),
                    "height": round(s["height"], 1)}
            for lyr, geom in ((seg_lyr, "pt"), (nrm_lyr, "ln")):
                f = ogr.Feature(lyr.GetLayerDefn())
                for k, v in vals.items():
                    f.SetField(k, v)
                g = ogr.Geometry(ogr.wkbPoint if geom == "pt" else ogr.wkbLineString)
                if geom == "pt":
                    g.AddPoint_2D(s["x"], s["y"])
                else:
                    a = math.radians(s["aspect"])
                    g.AddPoint_2D(s["x"], s["y"])
                    g.AddPoint_2D(s["x"] + 8 * math.sin(a), s["y"] + 8 * math.cos(a))
                f.SetGeometry(g)
                lyr.CreateFeature(f)
        row = {"crag_id": cid, "name": c["name"], "confidence": res["confidence"],
               "main_aspect": None if peak is None else round(peak, 1),
               "main_dir": "" if peak is None else compass8(peak), "ranges": ranges,
               "n_segments": len(res["segments"]),
               "area": round(sum(s["area"] for s in res["segments"]), 1),
               "max_height": round(max((s["height"] for s in res["segments"]), default=0), 1),
               "snap_m": None if res["snap_m"] is None else round(res["snap_m"], 1),
               "moved_m": round(c["moved_m"], 1), "source": res["source"],
               **{f"s_{n}": round(shares.get(n, 0.0), 3) for n in COMPASS8}}
        f = ogr.Feature(crag_lyr.GetLayerDefn())
        for k, v in row.items():
            if v is not None:
                f.SetField(k, v)
        g = ogr.Geometry(ogr.wkbPoint)
        g.AddPoint_2D(c["x"], c["y"])
        f.SetGeometry(g)
        crag_lyr.CreateFeature(f)
        lon, lat = TO_WGS.transform(c["x"], c["y"])
        rows.append({**row, "hist36": " ".join(f"{v:.0f}" for v in res["hist"]),
                     "polar": " ".join(f"{v:.0f}" for v in res["polar"].ravel()),
                     "lon": round(lon, 7), "lat": round(lat, 7)})
    ds.CommitTransaction()
    ds = None

    with open(DATA / f"walls_crags{suffix}.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


def plot_crag(crag, res, raster, refs, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import hsv_to_rgb

    z, slope, aspect, sel, x0, y1, cres, smin = raster
    n = z.shape[0] * cres
    zf = np.where(np.isnan(z), np.nanmean(z), z)
    gy, gx = np.gradient(zf, cres)
    sl, asp = np.arctan(np.hypot(gx, gy)), np.arctan2(-gx, gy)
    hs = np.sin(np.radians(45)) * np.cos(sl) + np.cos(np.radians(45)) * np.sin(sl) * np.cos(np.radians(315) - asp)
    ext = [x0 - crag["x"], x0 + n - crag["x"], y1 - n - crag["y"], y1 - crag["y"]]
    fig, ax = plt.subplots(figsize=(7.5, 7.5))
    ax.imshow(hs, cmap="gray", extent=ext)
    rock = slope > smin
    rgb = hsv_to_rgb(np.dstack([aspect / 360, np.ones_like(aspect), np.ones_like(aspect)]))
    ax.imshow(np.dstack([rgb, rock * 0.25 + sel * 0.7]), extent=ext)
    for s in res["segments"]:
        a = math.radians(s["aspect"])
        ax.annotate("", xy=(s["x"] - crag["x"] + 7 * math.sin(a), s["y"] - crag["y"] + 7 * math.cos(a)),
                    xytext=(s["x"] - crag["x"], s["y"] - crag["y"]),
                    arrowprops=dict(arrowstyle="->", color="k", lw=0.9))
    ax.plot(crag["x_csv"] - crag["x"], crag["y_csv"] - crag["y"], "x", color="0.3", ms=9, mew=2, label="CSV-Punkt")
    ax.plot(0, 0, "+", color="k", ms=14, mew=2, label="Felspunkt")
    for r in refs:
        for a0, a1 in r["arcs"]:
            for a in {a0, a1}:
                ar = math.radians(a)
                ax.annotate("", xy=(r["x"] - crag["x"] + 25 * math.sin(ar), r["y"] - crag["y"] + 25 * math.cos(ar)),
                            xytext=(r["x"] - crag["x"], r["y"] - crag["y"]),
                            arrowprops=dict(arrowstyle="-|>", color="white", lw=2.5, ec="k"))
    peak, shares, ranges = summarize(res["hist"])
    ref_txt = "; ".join(r["aspect"] for r in refs) or "–"
    ax.set_title(f"{crag['id']} {crag['name']}\nerkannt: {ranges or '–'} (Haupt {compass8(peak) if peak is not None else '–'}"
                 f"{'' if peak is None else f' {peak:.0f}°'}), Konfidenz {res['confidence']}, {res['source']} | Referenz: {ref_txt}",
                 fontsize=9)
    lim = 110
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.legend(loc="lower right", fontsize=8)
    ax.set_xlabel("m Ost")
    ax.set_ylabel("m Nord")
    plt.tight_layout()
    plt.savefig(out, dpi=90)
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", type=int, nargs="*")
    ap.add_argument("--reference", action="store_true", help="nur Felsen mit Referenz-Ausrichtung")
    ap.add_argument("--plot", action="store_true", help="QA-Bilder nach data/qa/")
    ap.add_argument("--no-lidar", action="store_true", help="nur DGM1 verwenden (alter Stand)")
    ap.add_argument("--out-suffix", default="", help="z. B. _dgm → data/walls_dgm.gpkg (Vergleich)")
    args = ap.parse_args()

    from common import parse_aspect_field
    crags = load_crags()
    refs = {}
    for r in load_reference_rows():
        r["arcs"] = parse_aspect_field(r["aspect"])
        if r["arcs"]:
            refs.setdefault(r["crag_id"], []).append(r)

    ids = args.ids or (sorted(refs) if args.reference else sorted(crags))
    all_ids = np.array(sorted(crags))
    all_xy = np.array([(crags[i]["x"], crags[i]["y"]) for i in all_ids])
    src = Source(use_lidar=not args.no_lidar)
    if args.plot:
        (DATA / "qa").mkdir(exist_ok=True)

    t0 = time.time()
    results = {}
    for k, cid in enumerate(ids, 1):
        res, raster = analyse_crag(crags[cid], all_xy, all_ids, src)
        results[cid] = res
        if args.plot:
            plot_crag(crags[cid], res, raster, refs.get(cid, []), DATA / "qa" / f"{cid}.png")
        if k % 100 == 0:
            print(f"  {k}/{len(ids)} ({time.time() - t0:.0f} s)", flush=True)
    write_outputs(crags, results, args.out_suffix)
    conf, srcs = {}, {}
    for r in results.values():
        conf[r["confidence"]] = conf.get(r["confidence"], 0) + 1
        srcs[r["source"]] = srcs.get(r["source"], 0) + 1
    print(f"{len(results)} Felsen in {time.time() - t0:.0f} s, "
          f"{sum(len(r['segments']) for r in results.values())} Segmente, Konfidenz {conf}, Quelle {srcs}")
    print(f"-> data/walls{args.out_suffix}.gpkg, data/walls_crags{args.out_suffix}.csv" + (", data/qa/*.png" if args.plot else ""))


if __name__ == "__main__":
    main()
