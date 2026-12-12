#!/usr/bin/env python3
"""L2: LiDAR-Kacheln (lidar/<X_Y>.laz) → 0,5-m-Raster in data/lidar_raster/.

Je Kachel zwei GeoTIFFs (EPSG:25832):
  <X_Y>_h.tif  Float32, Bänder: 1 ground (höchster Bodenpunkt Kl. 2), 2 single20 (höchste Kl.-20-
               Einzelrückstrahlung), 3 dsm (höchster Punkt überhaupt), 4 last20 (höchste letzte
               Rückstrahlung Kl. 20)
  <X_Y>_n.tif  UInt16, Bänder: 1 nsingle (Kl.-20-Einzelrückstr.), 2 nmulti (Kl. 20, nicht letzte
               Rückstr. = Vegetation), 3 nbuild (Kl. 6), 4 nlast20 (letzte Rückstr. Kl. 20), 5 nground
Dazu Mosaike heights.vrt und counts.vrt (Pfade relativ zur VRT).
Rasterisierung per Node (tools/laz/rasterize.mjs, laz-perf), parallel; bereits vorhandene Kacheln
werden übersprungen, daher kann das Skript während des Downloads wiederholt laufen.

Aufruf: python3 pipeline/lidar_raster.py [--workers 12] [--tiles 671_5516 …]
"""
import argparse
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import numpy as np
from osgeo import gdal

from common import DATA, ROOT

gdal.UseExceptions()
LIDAR = ROOT / "lidar"
OUT = DATA / "lidar_raster"
RES = 0.5
N = int(1000 / RES)
NODE_SCRIPT = ROOT / "tools" / "laz" / "rasterize.mjs"
CO = ["COMPRESS=DEFLATE", "TILED=YES", "BLOCKXSIZE=256", "BLOCKYSIZE=256"]


def write_tif(path, arrs, x0, y0, dtype, predictor, nodata):
    tmp = path.with_name(path.name + ".part.tif")
    ds = gdal.GetDriverByName("GTiff").Create(str(tmp), N, N, len(arrs), dtype, CO + [f"PREDICTOR={predictor}"])
    ds.SetGeoTransform((x0, RES, 0, y0 + 1000, 0, -RES))
    ds.SetProjection("EPSG:25832")
    for b, a in enumerate(arrs, 1):
        band = ds.GetRasterBand(b)
        if nodata is not None:
            band.SetNoDataValue(nodata)
        band.WriteArray(a)
    ds = None
    tmp.replace(path)


def process(tile):
    tx, ty = (int(v) for v in tile.split("_"))
    raw = OUT / f"{tile}.raw"
    r = subprocess.run(["node", str(NODE_SCRIPT), str(LIDAR / f"{tile}.laz"), str(raw), str(tx * 1000),
                        str(ty * 1000), str(RES)], capture_output=True, text=True)
    if r.returncode != 0:
        raw.unlink(missing_ok=True)
        return tile, "Fehler: " + r.stderr.strip().splitlines()[-1] if r.stderr.strip() else "Fehler"
    a = np.fromfile(raw, dtype="<f4").reshape(9, N, N)
    h = [np.where(np.isnan(b), -9999, b).astype(np.float32) for b in a[:4]]
    c = [np.minimum(b, 65535).astype(np.uint16) for b in a[4:]]
    write_tif(OUT / f"{tile}_n.tif", c, tx * 1000, ty * 1000, gdal.GDT_UInt16, 2, None)
    write_tif(OUT / f"{tile}_h.tif", h, tx * 1000, ty * 1000, gdal.GDT_Float32, 3, -9999)
    raw.unlink()
    return tile, "ok"


def build_vrts():
    for name, sfx in (("heights", "_h"), ("counts", "_n")):
        files = sorted(p.name for p in OUT.glob(f"*{sfx}.tif"))
        if files:
            gdal.BuildVRT(str(OUT / f"{name}.vrt"), [str(OUT / f) for f in files])
            # Pfade relativ zur VRT machen
            txt = (OUT / f"{name}.vrt").read_text()
            txt = txt.replace(f'relativeToVRT="0">{OUT}/', 'relativeToVRT="1">')
            (OUT / f"{name}.vrt").write_text(txt)
    print(f"VRTs: {len(list(OUT.glob('*_h.tif')))} Kacheln")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--tiles", nargs="*")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    tiles = args.tiles or sorted(p.stem for p in LIDAR.glob("*.laz"))
    todo = [t for t in tiles if (LIDAR / f"{t}.laz").exists() and not (OUT / f"{t}_h.tif").exists()]
    print(f"{len(todo)} von {len(tiles)} Kacheln zu rastern")
    t0 = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        futs = [pool.submit(process, t) for t in todo]
        for i, f in enumerate(as_completed(futs), 1):
            tile, status = f.result()
            if status != "ok" or i % 20 == 0 or i == len(todo):
                print(f"[{i}/{len(todo)}] {tile} {status}  {time.time() - t0:.0f} s", flush=True)
    build_vrts()


if __name__ == "__main__":
    main()
