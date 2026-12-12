#!/usr/bin/env python3
"""DOM20 (dom20/<X_Y>.tif, 20 cm) → 1-m-Oberflächenmodell (Maximum je 1-m-Zelle) für die Horizonte.

Das DOM20 (Bayern OpenData, CC BY 4.0) stammt aus Bildkorrelation der Luftbilder und enthält
Vegetation und Gebäude. Für den Schattenwurf zählt die höchste Stelle je Zelle → Resampling `max`.

Ausgabe: data/dom1/<X_Y>.tif (Float32, NoData −9999, ~2–4 MB) + data/dom1.vrt (Pfade relativ).
Überspringt fertige Kacheln.

Aufruf: python3 pipeline/dom_raster.py [--workers 12]
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from osgeo import gdal, osr

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "dom20"
OUT = ROOT / "data" / "dom1"
gdal.UseExceptions()


def convert(src):
    dst = OUT / src.name
    if dst.exists():
        return "skip"
    tmp = dst.with_suffix(".part.tif")
    gdal.Warp(str(tmp), str(src), xRes=1, yRes=1, resampleAlg="max", targetAlignedPixels=True,
              srcNodata=-9999, dstNodata=-9999, outputType=gdal.GDT_Float32,
              creationOptions=["COMPRESS=DEFLATE", "PREDICTOR=3", "TILED=YES"])
    _fix_srs(tmp)
    tmp.rename(dst)
    return "ok"


def _fix_srs(path):
    """Einige DOM-Lose tragen eine abweichende CRS-Beschreibung (z. B. mit Höhensystem); für das VRT
    müssen alle gleich sein → einheitlich EPSG:25832."""
    ds = gdal.Open(str(path), gdal.GA_Update)
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(25832)
    ds.SetProjection(srs.ExportToWkt())
    ds = None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--fix-srs", action="store_true", help="CRS vorhandener Kacheln vereinheitlichen")
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    srcs = sorted(p for p in SRC.glob("*.tif") if not p.name.endswith(".part"))
    with ThreadPoolExecutor(args.workers) as ex:
        res = list(ex.map(convert, srcs))
    print(f"{res.count('ok')} neu, {res.count('skip')} vorhanden")
    if args.fix_srs:
        for f in OUT.glob("*.tif"):
            _fix_srs(f)
    files = sorted(OUT.glob("*.tif"))
    files = [f for f in files if not f.name.endswith(".part.tif")]
    vrt = ROOT / "data" / "dom1.vrt"
    gdal.BuildVRT(str(vrt), [str(f) for f in files])
    vrt.write_text(vrt.read_text().replace(f'relativeToVRT="0">{OUT}/', 'relativeToVRT="1">dom1/'))
    print(f"-> data/dom1.vrt ({len(files)} Kacheln)")


if __name__ == "__main__":
    main()
