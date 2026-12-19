#!/usr/bin/env python3
"""Exportiert die Pipeline-Ergebnisse als JSON für die Web-App.

Eingabe:  data/walls.gpkg (Layer crags, segments), Fels-CSV
Ausgabe:  web/public/data/crags.json          – {meta, crags}: Index aller Felsen (für Pins)
          web/public/data/crags/<id>.json     – Detail je Fels (Segmente, Polardiagramm, Horizonte)
          web/public/data/sun_table.bin       – Besonnungstabelle je Fels (für Pin-Farben)

Horizonte (aus data/horizons.npz, nur berechnete Felsen): je Segment `h` = Base64 von
3 Varianten (Gelände, Wald ab 25 m, inkl. Kronendach) × 3 Höhenstufen (Wandfuß, Mitte, Oben) × HOR_N uint8
(Wert v ↔ Winkel v/2 − 10°). Nur die der Wand zugewandte Hälfte: Azimut = `h0` + HOR_STEP·k,
k = 0 … HOR_N−1, `h0` = gerade Zahl ≤ Exposition − 90°. Wert = Maximum des 1°-Horizonts über
Azimut ± 1° (zwischen den Stützstellen interpoliert die App linear).

Besonnungstabelle: je Fels und Variante ein Block SUN_N_ALT × SUN_N_AZ uint8 (Zeilen = Sonnenhöhe
0, 2, …, 70°; Spalten = Azimut 0, 5, …, 355°), Wert = besonnter Anteil der Wand × 200, gemittelt
über Fläche und die drei Höhenstufen. Block-Index = sunRow · 2 + Variante.
Gleiche Regel wie in der Web-App: Wand senkrecht angenommen → besonnt, wenn
|Azimut − Exposition| < 90° und Sonnenhöhe > Horizont(Azimut).

Polardiagramm: Wandfläche je 10°-Ausrichtungsklasse, gestapelt nach Steilheitsklassen
(SLOPE_CLASSES), aus den Felszellen (Spalte `polar` in data/walls_crags.csv).

Aufruf: python3 pipeline/export_web.py
"""
import base64
import csv
import json
import math

import numpy as np

from osgeo import ogr

from common import DATA, DATASET, OUT as DATA_OUT, ROOT, TO_WGS, WEB_DATA, load_crags

OUT = WEB_DATA
SLOPE_CLASSES = [55, 65, 75]  # Untergrenzen: 55–65°, 65–75°, ≥ 75°
SUN_AZ_STEP, SUN_N_AZ = 5, 72
SUN_ALT_STEP, SUN_N_ALT = 2, 36
SUN_SCALE = 200
HOR_STEP, HOR_N = 2, 92


def sun_table(aspects, areas, hor_deg):
    """Besonnter Flächenanteil für ein Raster von Sonnenständen → uint8[SUN_N_ALT, SUN_N_AZ]."""
    az = np.arange(SUN_N_AZ) * SUN_AZ_STEP
    alt = np.arange(SUN_N_ALT) * SUN_ALT_STEP
    facing = np.abs((az[None, :] - aspects[:, None] + 180) % 360 - 180) < 90  # [seg, az]
    frac = 0
    for lv in range(hor_deg.shape[1]):                                     # Höhenstufen mitteln
        h = hor_deg[:, lv, np.round(az).astype(int) % 360]                 # [seg, az]
        lit = (alt[:, None, None] > h[None]) & facing[None]                # [alt, seg, az]
        frac = frac + (lit * areas[None, :, None]).sum(axis=1) / areas.sum() / hor_deg.shape[1]
    frac[0] = 0  # Sonne am Horizont
    return np.round(frac * SUN_SCALE).astype(np.uint8)


def pack_horizon(h, aspect):
    """[3, 3, 360] uint8 → (h0, Bytes [3, 3, HOR_N]) für die zugewandte Hälfte."""
    h0 = int(2 * math.floor((aspect - 90) / 2))
    az = h0 + HOR_STEP * np.arange(HOR_N)
    idx = (az[:, None] + np.array([-1, 0, 1])[None]) % 360               # [HOR_N, 3]
    return h0 % 360, h[:, :, idx].max(axis=-1).astype(np.uint8).tobytes()


def main():
    crags = load_crags()
    ds = ogr.Open(str(DATA_OUT / "walls.gpkg"))

    summary = {}
    for f in ds.GetLayerByName("crags"):
        summary[f.GetField("crag_id")] = {k: f.GetField(k) for k in
                                          ("confidence", "main_aspect", "main_dir", "ranges",
                                           "n_segments", "area", "max_height", "snap_m")}

    polars = {}
    with open(DATA_OUT / "walls_crags.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            v = [float(x) for x in r["polar"].split()] if r["polar"] else []
            polars[int(r["crag_id"])] = [v[i:i + len(SLOPE_CLASSES)] for i in range(0, len(v), len(SLOPE_CLASSES))]

    hz = np.load(DATA_OUT / "horizons.npz")
    horizon_by_fid = dict(zip(hz["fid"].tolist(), hz["horizon"]))

    segs, seg_h = {}, {}
    for f in ds.GetLayerByName("segments"):
        g = f.GetGeometryRef()
        lon, lat = TO_WGS.transform(g.GetX(), g.GetY())
        h = horizon_by_fid.get(f.GetFID())
        packed = {}
        if h is not None:
            seg_h.setdefault(f.GetField("crag_id"), []).append(h)
            h0, b = pack_horizon(h, f.GetField("aspect"))
            packed = {"h0": h0, "h": base64.b64encode(b).decode()}
        segs.setdefault(f.GetField("crag_id"), []).append({
            **packed,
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
            "areaId": c["area"],
            "confidence": s.get("confidence") or "kein Fels",
            "mainAspect": s.get("main_aspect"), "mainDir": s.get("main_dir") or "",
            "ranges": s.get("ranges") or "", "maxHeight": s.get("max_height"),
        }
        # frankenjura.com: Angaben der Quelle mitgeben (Ausrichtung zum Vergleich, Link zur Seite)
        if DATASET == "fj":
            entry.update({"fjOrientation": c["orientation"], "fjHeight": c["height_txt"],
                          "fjVegetation": c["vegetation"], "url": c["url"], "members": c["members"]})
        seg = segs.get(cid, [])
        hs = seg_h.get(cid)
        has_h = bool(hs) and len(hs) == len(seg)
        if has_h:
            hdeg = np.array(hs, dtype=float) / 2 - 10                         # [seg, 3, 3, 360]
            entry["sunRow"] = len(table) // 2
            for v in range(2):                                                # Pins: Gelände, Wald
                table.append(sun_table(np.array([sg["aspect"] for sg in seg]),
                                       np.array([sg["area"] for sg in seg]), hdeg[:, v]))
        index.append(entry)

        polar = polars.get(cid) or [[0.0] * len(SLOPE_CLASSES) for _ in range(36)]
        detail = {
            **entry, "nSegments": len(seg), "wallArea": s.get("area"), "snapM": s.get("snap_m"),
            "slopeClasses": SLOPE_CLASSES,
            "polar": [[round(v, 1) for v in row] for row in polar],
            "hasHorizon": has_h,
            "horStep": HOR_STEP, "horN": HOR_N,
            "segments": seg,
        }
        (OUT / "crags" / f"{cid}.json").write_text(json.dumps(detail, ensure_ascii=False, separators=(",", ":")))

    meta = {"dataset": DATASET, "sunTable": {"azStep": SUN_AZ_STEP, "nAz": SUN_N_AZ, "altStep": SUN_ALT_STEP,
                         "nAlt": SUN_N_ALT, "scale": SUN_SCALE, "rows": len(table) // 2,
                         "variants": ["Gelände", "Wald"]},
            "horizon": {"step": HOR_STEP, "n": HOR_N, "variants": ["Gelände", "Wald", "Kronendach"],
                        "levels": ["Wandfuß", "Mitte", "Oben"]}}
    (OUT / "sun_table.bin").write_bytes(np.array(table, dtype=np.uint8).tobytes())
    (OUT / "crags.json").write_text(json.dumps({"meta": meta, "crags": index}, ensure_ascii=False,
                                               separators=(",", ":")))
    # Größe nur dieses Datensatzes (Unterordner anderer Datensätze, z. B. fj/, nicht mitzählen)
    files = [OUT / "crags.json", OUT / "sun_table.bin", *(OUT / "crags").glob("*.json")]
    size = sum(p.stat().st_size for p in files) / 1e6
    print(f"{len(index)} Felsen ({len(table) // 2} mit Horizont), {sum(len(v) for v in segs.values())} Segmente -> "
          f"{OUT.relative_to(ROOT)} ({size:.1f} MB)")


if __name__ == "__main__":
    main()
