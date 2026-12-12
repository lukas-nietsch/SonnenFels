#!/usr/bin/env python3
"""Ermittelt die DGM1-Kacheln (1x1 km, EPSG:25832), die im Umkreis um die Felsen liegen.

Kachelname "X_Y" = km-Koordinate der linken unteren Ecke (Bayern OpenData DGM1).

Aufruf:
    python3 pipeline/tiles.py [--radius-km 3] [--csv ...] [--out data/tiles_3km.txt]
"""
import argparse
import csv
import math
from pathlib import Path

from pyproj import Transformer

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "crag_coordinates" / "northern_frankenjura_coordinates.csv"


def load_crags(csv_path):
    """Liest die Fels-CSV (UTF-8 mit BOM) und liefert Dicts mit UTM-Koordinaten."""
    to_utm = Transformer.from_crs("EPSG:4326", "EPSG:25832", always_xy=True)
    crags = []
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            lon, lat = float(row["longitude"]), float(row["latitude"])
            x, y = to_utm.transform(lon, lat)
            crags.append({**row, "x": x, "y": y})
    return crags


def tiles_within_radius(points, radius_m):
    """Alle 1-km-Kacheln, deren Fläche näher als radius_m an mindestens einem Punkt liegt."""
    tiles = set()
    for x, y in points:
        i0, i1 = math.floor((x - radius_m) / 1000), math.floor((x + radius_m) / 1000)
        j0, j1 = math.floor((y - radius_m) / 1000), math.floor((y + radius_m) / 1000)
        for i in range(i0, i1 + 1):
            for j in range(j0, j1 + 1):
                # nächster Punkt der Kachel zum Fels
                cx = min(max(x, i * 1000), i * 1000 + 1000)
                cy = min(max(y, j * 1000), j * 1000 + 1000)
                if (cx - x) ** 2 + (cy - y) ** 2 <= radius_m**2:
                    tiles.add((i, j))
    return sorted(tiles)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--csv", type=Path, default=DEFAULT_CSV)
    ap.add_argument("--radius-km", type=float, default=3.0)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    out = (args.out or ROOT / "data" / f"tiles_{args.radius_km:g}km.txt").resolve()
    crags = load_crags(args.csv)
    tiles = tiles_within_radius([(c["x"], c["y"]) for c in crags], args.radius_km * 1000)

    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(f"{i}_{j}\n" for i, j in tiles))
    print(f"{len(crags)} Felsen, Radius {args.radius_km:g} km -> {len(tiles)} Kacheln -> {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
