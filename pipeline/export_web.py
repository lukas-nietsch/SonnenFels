#!/usr/bin/env python3
"""Exportiert die Pipeline-Ergebnisse als JSON für die Web-App.

Eingabe:  data/walls.gpkg (Layer crags, segments), Fels-CSV
Ausgabe:  web/public/data/crags.json          – {meta, crags}: Index aller Felsen (für Pins)
          web/public/data/crags/<id>.json     – Detail je Fels (Segmente, Polardiagramm, Horizonte)
          web/public/data/sun_table.bin       – Besonnungstabelle je Fels (für Pin-Farben)

Horizonte (aus data/horizons.npz, nur berechnete Felsen): je Segment `h` = Base64 von
360 uint8 (Wert v ↔ Winkel v/2 − 10°, Index = Azimut in ganzen Grad).

Besonnungstabelle: je Fels ein Block SUN_N_ALT × SUN_N_AZ uint8 (Zeilen = Sonnenhöhe
0, 2, …, 70°; Spalten = Azimut 0, 5, …, 355°), Wert = besonnter Anteil der Wandfläche × 200.
Gleiche Regel wie in der Web-App: Wand senkrecht angenommen → besonnt, wenn
|Azimut − Exposition| < 90° und Sonnenhöhe > Horizont(round(Azimut)).

Polardiagramm: Wandfläche je 10°-Ausrichtungsklasse, gestapelt nach Steilheitsklassen
(SLOPE_CLASSES), aus den Felszellen (Spalte `polar` in data/walls_crags.csv).

Aufruf: python3 pipeline/export_web.py
"""
import base64
import csv
import json

import numpy as np

from osgeo import ogr

from common import DATA, ROOT, TO_WGS, load_crags

OUT = ROOT / "web" / "public" / "data"
SLOPE_CLASSES = [55, 65, 75]  # Untergrenzen: 55–65°, 65–75°, ≥ 75°
SUN_AZ_STEP, SUN_N_AZ = 5, 72
SUN_ALT_STEP, SUN_N_ALT = 2, 36
SUN_SCALE = 200


def sun_table(aspects, areas, hor_deg):
    """Besonnter Flächenanteil für ein Raster von Sonnenständen → uint8[SUN_N_ALT, SUN_N_AZ]."""
    az = np.arange(SUN_N_AZ) * SUN_AZ_STEP
    alt = np.arange(SUN_N_ALT) * SUN_ALT_STEP
    h = hor_deg[:, np.round(az).astype(int) % 360]                       # [seg, az]
    facing = np.abs((az[None, :] - aspects[:, None] + 180) % 360 - 180) < 90  # [seg, az]
    lit = (alt[:, None, None] > h[None]) & facing[None]                  # [alt, seg, az]
    frac = (lit * areas[None, :, None]).sum(axis=1) / areas.sum()
    frac[0] = 0  # Sonne am Horizont
    return np.round(frac * SUN_SCALE).astype(np.uint8)


def main():
    crags = load_crags()
    ds = ogr.Open(str(DATA / "walls.gpkg"))

    summary = {}
    for f in ds.GetLayerByName("crags"):
        summary[f.GetField("crag_id")] = {k: f.GetField(k) for k in
                                          ("confidence", "main_aspect", "main_dir", "ranges",
                                           "n_segments", "area", "max_height", "snap_m")}

    polars = {}
    with open(DATA / "walls_crags.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            v = [float(x) for x in r["polar"].split()] if r["polar"] else []
            polars[int(r["crag_id"])] = [v[i:i + len(SLOPE_CLASSES)] for i in range(0, len(v), len(SLOPE_CLASSES))]

    hz = np.load(DATA / "horizons.npz")
    horizon_by_fid = dict(zip(hz["fid"].tolist(), hz["horizon"]))

    segs, seg_h = {}, {}
    for f in ds.GetLayerByName("segments"):
        g = f.GetGeometryRef()
        lon, lat = TO_WGS.transform(g.GetX(), g.GetY())
        h = horizon_by_fid.get(f.GetFID())
        if h is not None:
            seg_h.setdefault(f.GetField("crag_id"), []).append(h)
        segs.setdefault(f.GetField("crag_id"), []).append({
            **({"h": base64.b64encode(h.tobytes()).decode()} if h is not None else {}),
            "lat": round(lat, 6), "lon": round(lon, 6),
            "aspect": round(f.GetField("aspect"), 1), "slope": round(f.GetField("slope"), 1),
            "area": round(f.GetField("area"), 1), "height": round(f.GetField("height"), 1),
            "z": round(f.GetField("z_base"), 1),
        })

    # Inhalt ersetzen, Ordner behalten (sonst verliert ein laufender Vite-Server den Ordner)
    (OUT / "crags").mkdir(parents=True, exist_ok=True)
    for old in (OUT / "crags").glob("*.json"):
        old.unlink()

    index, table = [], []
    for cid, c in sorted(crags.items()):
        lon, lat = TO_WGS.transform(c["x"], c["y"])
        s = summary.get(cid, {})
        entry = {
            "id": cid, "name": c["name"], "lat": round(lat, 6), "lon": round(lon, 6),
            "blocked": c["blocked"], "areaId": c["area"],
            "confidence": s.get("confidence") or "kein Fels",
            "mainAspect": s.get("main_aspect"), "mainDir": s.get("main_dir") or "",
            "ranges": s.get("ranges") or "", "maxHeight": s.get("max_height"),
        }
        seg = segs.get(cid, [])
        hs = seg_h.get(cid)
        median_h = None
        if hs and len(hs) == len(seg):
            hdeg = np.array(hs, dtype=float) / 2 - 10
            table.append(sun_table(np.array([sg["aspect"] for sg in seg]),
                                   np.array([sg["area"] for sg in seg]), hdeg))
            entry["sunRow"] = len(table) - 1
            median_h = (np.round(np.median(hdeg, axis=0) * 2) / 2).tolist()
        index.append(entry)

        polar = polars.get(cid) or [[0.0] * len(SLOPE_CLASSES) for _ in range(36)]
        detail = {
            **entry, "nSegments": len(seg), "wallArea": s.get("area"), "snapM": s.get("snap_m"),
            "slopeClasses": SLOPE_CLASSES,
            "polar": [[round(v, 1) for v in row] for row in polar],
            "hasHorizon": median_h is not None,
            "horizonMedian": median_h,
            "segments": seg,
        }
        (OUT / "crags" / f"{cid}.json").write_text(json.dumps(detail, ensure_ascii=False, separators=(",", ":")))

    meta = {"sunTable": {"azStep": SUN_AZ_STEP, "nAz": SUN_N_AZ, "altStep": SUN_ALT_STEP,
                         "nAlt": SUN_N_ALT, "scale": SUN_SCALE, "rows": len(table)}}
    (OUT / "sun_table.bin").write_bytes(np.array(table, dtype=np.uint8).tobytes())
    (OUT / "crags.json").write_text(json.dumps({"meta": meta, "crags": index}, ensure_ascii=False,
                                               separators=(",", ":")))
    size = sum(p.stat().st_size for p in OUT.rglob("*") if p.is_file()) / 1e6
    print(f"{len(index)} Felsen ({len(table)} mit Horizont), {sum(len(v) for v in segs.values())} Segmente -> "
          f"{OUT.relative_to(ROOT)} ({size:.1f} MB)")


if __name__ == "__main__":
    main()
