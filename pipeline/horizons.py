#!/usr/bin/env python3
"""Phase 3 / W2: Horizontprofile je Wandsegment (ohne --all-confidence nur Konfidenz `hoch`).

Beobachter: Segment-Schwerpunkt, OBS_OUT m entlang der Exposition nach außen versetzt, in drei
Höhenstufen (LEVELS):
  0 Wandfuß  = Gelände am Beobachter + FOOT_UP m
  1 Mitte    = Wandfuß des Segments + halbe Segmenthöhe (mind. Stufe 0)
  2 Oben     = Oberkante des Segments − TOP_DOWN m        (mind. Stufe 1)
Drei Varianten (VARIANTS):
  0 Gelände     = DGM1 + LiDAR-Felstürme
  1 Wald        = zusätzlich Oberflächenmodell DOM20 (1-m-Maximum, data/dom1.vrt, siehe dom_raster.py)
                  ab DOM_MIN_D m vom Beobachter (z. B. Wald am Gegenhang), als undurchsichtig
  2 Kronendach  = zusätzlich DOM20 auch näher als DOM_MIN_D (Kronendach direkt vor/über der Wand).
                  Sonne über Variante 1, aber unter Variante 2 = „gefilterte Sonne“: kommt nur durch
                  Lücken im Kronendach. Wird in der App getrennt ausgewiesen, nicht als Sonne gezählt.
                  (Später ggf. Durchlässigkeitsmodell, siehe CLAUDE.md „Roadmap“.)

Strahlen in 360 Azimute (1°):
  - Nahbereich  MIN_D … NEAR_D m aus dem 1-m-DGM  (data/dgm1.vrt); wo LiDAR-Raster vorliegen
    (±LIDAR_R um den Fels), ergänzt um Felstürme aus der LiDAR-Felsoberfläche (lidar_surface.py),
    die im DGM1 fehlen – so werfen auch Türme und Nachbarfelsen Schatten
  - Fernbereich NEAR_D … FAR_D m aus dem 5-m-DGM  (data/dgm5.tif, gemittelt)
Schrittweite wächst mit der Distanz. Erdkrümmung + Refraktion: Absenkung d²/(2R)·(1−k).
Horizontwinkel = max. Höhenwinkel entlang des Strahls.

Kodierung: uint8, Wert v ↔ Winkel v/2 − 10 Grad (Bereich −10 … 117,5°, 0,5°-Schritte).

Ausgabe: data/horizons.npz  (fid: Segment-FID aus walls.gpkg, crag_id,
         horizon[n, 3 Varianten, 3 Stufen, 360] uint8)

Aufruf:  python3 pipeline/horizons.py [--ids 1830 ...] [--workers 12]
Neu erzeugen des 5-m-DGM:
  gdalwarp -tr 5 5 -r average -co COMPRESS=DEFLATE -co PREDICTOR=3 -co TILED=YES data/dgm1.vrt data/dgm5.tif
"""
import argparse
import math
import time
from multiprocessing import Pool

import numpy as np
from osgeo import gdal, ogr

from common import DATA, DGM, OUT

OBS_OUT = 2.0
FOOT_UP = 2.0          # m, Wandfuß-Beobachter über Gelände
TOP_DOWN = 2.0         # m, oberer Beobachter unter der Segment-Oberkante
LEVELS = ("Wandfuß", "Mitte", "Oben")
VARIANTS = ("Gelände", "Wald", "Kronendach")
DOM_MIN_D = 25.0       # m, näheres Kronendach → Variante 2
DOM_VRT = DATA / "dom1.vrt"
MIN_D = 3.0
NEAR_D = 300.0
FAR_D = 3000.0
EARTH_R = 6_371_000.0
REFRACTION_K = 0.13
N_AZ = 360
CRAG_EXTENT = 160      # m, Segmente liegen höchstens so weit vom Felspunkt entfernt
LIDAR_R = 190          # m, so weit um den Felspunkt liegen LiDAR-Kacheln vor (Kachelliste: 200 m)


def distances(start, stop, first_step, growth):
    d, out = start, []
    while d < stop:
        out.append(d)
        d += max(first_step, d * growth)
    return np.array(out)


D_NEAR = distances(MIN_D, NEAR_D, 1.0, 0.02)       # ~140 Stützstellen
D_FAR = distances(NEAR_D, FAR_D, 5.0, 0.015)      # ~150 Stützstellen
AZ = np.radians(np.arange(N_AZ) + 0.0)
SIN, COS = np.sin(AZ)[:, None], np.cos(AZ)[:, None]


def encode(angle_deg):
    return np.clip(np.round((angle_deg + 10) * 2), 0, 255).astype(np.uint8)


def decode(v):
    return v.astype(float) / 2 - 10


class Grid:
    """Rasterfenster mit Nächster-Nachbar-Abfrage in UTM-Koordinaten."""

    def __init__(self, z, x0, y1, res):
        self.z, self.x0, self.y1, self.res = z, x0, y1, res

    def sample(self, x, y):
        col = np.floor((x - self.x0) / self.res).astype(np.int64)
        row = np.floor((self.y1 - y) / self.res).astype(np.int64)
        h, w = self.z.shape
        ok = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        out = np.full(x.shape, np.nan)
        out[ok] = self.z[row[ok], col[ok]]
        return out


def read_far(ds, x, y, r, res=5.0):
    gt = ds.GetGeoTransform()
    x0 = gt[0] + math.floor((x - r - gt[0]) / res) * res
    y1 = gt[3] - math.floor((gt[3] - (y + r)) / res) * res
    n = int(2 * r / res)
    col, row = int(round((x0 - gt[0]) / res)), int(round((gt[3] - y1) / res))
    z = np.full((n, n), np.nan)
    c0, r0 = max(col, 0), max(row, 0)
    c1, r1 = min(col + n, ds.RasterXSize), min(row + n, ds.RasterYSize)
    if c1 > c0 and r1 > r0:
        band = ds.GetRasterBand(1)
        a = band.ReadAsArray(c0, r0, c1 - c0, r1 - r0).astype(float)
        nd = band.GetNoDataValue()
        if nd is not None:
            a[a == nd] = np.nan
        z[r0 - row:r1 - row, c0 - col:c1 - col] = a
    return Grid(z, x0, y1, res)


def max_angle(grid, ox, oy, oz, d):
    xs = ox + SIN * d
    ys = oy + COS * d
    z = grid.sample(xs, ys) - d * d / (2 * EARTH_R) * (1 - REFRACTION_K)
    ang = np.degrees(np.arctan2(z - oz, d))
    ang = np.where(np.isnan(ang), -90.0, ang)
    return ang.max(axis=1)


_dgm = None
_far = None
_rs = None
_dom = None


def _init(use_lidar=True):
    global _dgm, _far, _rs, _dom
    gdal.UseExceptions()
    _dgm = DGM()
    _dom = DGM(DOM_VRT) if DOM_VRT.exists() else None
    _far = gdal.Open(str(DATA / "dgm5.tif"))
    if use_lidar:
        try:
            from lidar_surface import RockSurface
            _rs = RockSurface(_dgm)
        except Exception:
            _rs = None


def add_lidar_rock(z1, x0, y1, cx, cy):
    """Felstürme der LiDAR-Felsoberfläche (2×2-Maximum → 1 m) ins 1-m-DGM-Fenster eintragen."""
    if _rs is None or not _rs.covered(cx, cy, LIDAR_R):
        return False
    w = _rs.window(cx, cy, LIDAR_R)
    rz = np.where(w["rock"], w["surf"], -np.inf)
    m = rz.shape[0] // 2
    rz = rz[:2 * m, :2 * m].reshape(m, 2, m, 2).max(axis=(1, 3))
    r0, c0 = int(round(y1 - w["y1"])), int(round(w["x0"] - x0))
    sub = z1[r0:r0 + m, c0:c0 + m]
    np.maximum(sub, rz, out=sub, where=np.isfinite(rz) & ~np.isnan(sub))
    return True


def crag_horizons(job):
    cx, cy, segs = job
    z1, x0, y1 = _dgm.window(cx, cy, int(CRAG_EXTENT + NEAR_D + 10))
    add_lidar_rock(z1, x0, y1, cx, cy)
    terrain = Grid(z1, x0, y1, 1.0)
    forest = None
    if _dom is not None:
        zd, _, _ = _dom.window(cx, cy, int(CRAG_EXTENT + NEAR_D + 10))
        forest = Grid(np.fmax(z1, zd), x0, y1, 1.0)     # DOM-Lücken → Gelände
    far = read_far(_far, cx, cy, CRAG_EXTENT + FAR_D + 20)
    out = []
    for fid, sx, sy, aspect, z_base, height in segs:
        a = math.radians(aspect)
        ox, oy = sx + OBS_OUT * math.sin(a), sy + OBS_OUT * math.cos(a)
        zo = terrain.sample(np.array([ox]), np.array([oy]))[0]
        if np.isnan(zo):
            out.append((fid, np.full((3, 3, N_AZ), encode(np.array(-10.0)), np.uint8)))
            continue
        foot = zo + FOOT_UP
        zb = z_base if z_base is not None else zo
        hgt = max(height or 0.0, 0.0)
        mid = max(zb + hgt / 2, foot)
        levels = (foot, mid, max(zb + hgt - TOP_DOWN, mid))
        res = np.empty((3, 3, N_AZ), np.uint8)
        for li, oz in enumerate(levels):
            hf = max_angle(far, ox, oy, oz, D_FAR)
            ht = np.maximum(max_angle(terrain, ox, oy, oz, D_NEAR), hf)
            res[0, li] = encode(ht)
            if forest is None:
                res[1, li] = res[2, li] = res[0, li]
                continue
            hw = np.maximum(max_angle(forest, ox, oy, oz, D_NEAR[D_NEAR >= DOM_MIN_D]), ht)
            res[1, li] = encode(hw)
            res[2, li] = encode(np.maximum(max_angle(forest, ox, oy, oz, D_NEAR[D_NEAR < DOM_MIN_D]), hw))
        out.append((fid, res))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", type=int, nargs="*")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--all-confidence", action="store_true", help="auch mittel/niedrig rechnen")
    ap.add_argument("--no-lidar", action="store_true", help="nur DGM1 (alter Stand)")
    args = ap.parse_args()

    ds = ogr.Open(str(OUT / "walls.gpkg"))
    crags = {}
    for f in ds.GetLayerByName("crags"):
        if args.all_confidence or f.GetField("confidence") == "hoch":
            g = f.GetGeometryRef()
            crags[f.GetField("crag_id")] = (g.GetX(), g.GetY(), [])
    if args.ids:
        crags = {k: v for k, v in crags.items() if k in set(args.ids)}
    for f in ds.GetLayerByName("segments"):
        c = crags.get(f.GetField("crag_id"))
        if c:
            g = f.GetGeometryRef()
            c[2].append((f.GetFID(), g.GetX(), g.GetY(), f.GetField("aspect"), f.GetField("z_base"),
                         f.GetField("height")))

    jobs = [(x, y, segs) for x, y, segs in crags.values() if segs]
    ids = [cid for cid, (_, _, segs) in crags.items() if segs]
    nseg = sum(len(j[2]) for j in jobs)
    print(f"{len(jobs)} Felsen, {nseg} Segmente, Nah {len(D_NEAR)} + Fern {len(D_FAR)} Stützstellen × {N_AZ} Azimute")
    t0 = time.time()
    fids, cids, hors = [], [], []
    with Pool(args.workers, initializer=_init, initargs=(not args.no_lidar,)) as pool:
        for k, (cid, res) in enumerate(zip(ids, pool.imap(crag_horizons, jobs, chunksize=2)), 1):
            for fid, h in res:
                fids.append(fid)
                cids.append(cid)
                hors.append(h)
            if k % 50 == 0:
                print(f"  {k}/{len(jobs)} ({time.time() - t0:.0f} s)", flush=True)
    np.savez_compressed(OUT / "horizons.npz", fid=np.array(fids), crag_id=np.array(cids),
                        horizon=np.array(hors, dtype=np.uint8))
    print(f"fertig in {time.time() - t0:.0f} s -> {OUT}/horizons.npz"
          + ("" if DOM_VRT.exists() else "  (ohne DOM: Wald-Variante = Gelände)"))


if __name__ == "__main__":
    main()
