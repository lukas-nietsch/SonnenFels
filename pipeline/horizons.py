#!/usr/bin/env python3
"""Phase 3 / W2: Horizontprofil je Wandsegment (vorerst nur Felsen mit Konfidenz `hoch`).

Beobachter: Segment-Schwerpunkt, OBS_OUT m entlang der Exposition nach außen versetzt,
Höhe = Wandfuß + halbe Wandhöhe (mind. Oberfläche am Beobachter + OBS_UP m).

Strahlen in 360 Azimute (1°):
  - Nahbereich  MIN_D … NEAR_D m aus dem 1-m-DGM  (data/dgm1.vrt); wo LiDAR-Raster vorliegen
    (±LIDAR_R um den Fels), ergänzt um Felstürme aus der LiDAR-Felsoberfläche (lidar_surface.py),
    die im DGM1 fehlen – so werfen auch Türme und Nachbarfelsen Schatten
  - Fernbereich NEAR_D … FAR_D m aus dem 5-m-DGM  (data/dgm5.tif, gemittelt)
Schrittweite wächst mit der Distanz. Erdkrümmung + Refraktion: Absenkung d²/(2R)·(1−k).
Horizontwinkel = max. Höhenwinkel entlang des Strahls.

Kodierung: uint8, Wert v ↔ Winkel v/2 − 10 Grad (Bereich −10 … 117,5°, 0,5°-Schritte).

Ausgabe: data/horizons.npz  (fid: Segment-FID aus walls.gpkg, crag_id, horizon[n, 360] uint8)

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

from common import DATA, DGM

OBS_OUT = 2.0
OBS_UP = 1.0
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


def _init(use_lidar=True):
    global _dgm, _far, _rs
    gdal.UseExceptions()
    _dgm = DGM()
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
    lidar = add_lidar_rock(z1, x0, y1, cx, cy)
    near = Grid(z1, x0, y1, 1.0)
    far = read_far(_far, cx, cy, CRAG_EXTENT + FAR_D + 20)
    out = []
    for fid, sx, sy, aspect, z_base, height in segs:
        a = math.radians(aspect)
        ox, oy = sx + OBS_OUT * math.sin(a), sy + OBS_OUT * math.cos(a)
        zg = near.sample(np.array([sx]), np.array([sy]))[0]
        zo = near.sample(np.array([ox]), np.array([oy]))[0]
        if np.isnan(zg) or np.isnan(zo):
            out.append((fid, np.full(N_AZ, encode(np.array(-10.0)), np.uint8)))
            continue
        if lidar and z_base is not None:
            oz = max(z_base + max(height or 0.0, 0.0) / 2, zo + OBS_UP)
        else:
            oz = zg + OBS_UP
        h = np.maximum(max_angle(near, ox, oy, oz, D_NEAR), max_angle(far, ox, oy, oz, D_FAR))
        out.append((fid, encode(h)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ids", type=int, nargs="*")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--all-confidence", action="store_true", help="auch mittel/niedrig rechnen")
    ap.add_argument("--no-lidar", action="store_true", help="nur DGM1 (alter Stand)")
    args = ap.parse_args()

    ds = ogr.Open(str(DATA / "walls.gpkg"))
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
    np.savez_compressed(DATA / "horizons.npz", fid=np.array(fids), crag_id=np.array(cids),
                        horizon=np.array(hors, dtype=np.uint8))
    print(f"fertig in {time.time() - t0:.0f} s -> data/horizons.npz")


if __name__ == "__main__":
    main()
