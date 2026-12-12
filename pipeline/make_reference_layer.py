#!/usr/bin/env python3
"""Erzeugt den Referenz-Layer zum manuellen Eintragen der Wandausrichtungen.

Ausgabe (alle Felsen aus der CSV, ein Punkt pro Fels):
  data/reference_walls.gpkg  – editierbar in QGIS (empfohlen), EPSG:4326
  data/reference_walls.csv   – gleicher Inhalt mit lon/lat-Spalten

Bereits eingetragene Werte aus einer vorhandenen data/reference_walls.csv
(Spalten crag_id, wall, aspect, source, notes) werden übernommen.
Überschreibt eine bestehende GPKG nur mit --force (schützt QGIS-Bearbeitungen).
"""
import argparse
import csv
import sys
from pathlib import Path

from osgeo import gdal, ogr, osr

gdal.UseExceptions()

ROOT = Path(__file__).resolve().parent.parent
CRAGS_CSV = ROOT / "crag_coordinates" / "northern_frankenjura_coordinates.csv"
OUT_GPKG = ROOT / "data" / "reference_walls.gpkg"
OUT_CSV = ROOT / "data" / "reference_walls.csv"

FIELDS = [  # name, OGR-Typ, Breite
    ("crag_id", ogr.OFTInteger, 0),
    ("name", ogr.OFTString, 120),
    ("climbing_area", ogr.OFTInteger, 0),
    ("blocked", ogr.OFTInteger, 0),
    ("wall", ogr.OFTString, 60),        # z. B. Hauptwand, Talseite, Westkante
    ("aspect", ogr.OFTString, 8),       # Himmelsrichtung (S, SW, WSW) oder Grad (200)
    ("source", ogr.OFTString, 30),      # eigen, Führer, Name, ...
    ("notes", ogr.OFTString, 254),
]
EDIT_FIELDS = ("wall", "aspect", "source", "notes")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--force", action="store_true", help="bestehende GPKG überschreiben")
    args = ap.parse_args()
    if OUT_GPKG.exists() and not args.force:
        sys.exit(f"{OUT_GPKG.relative_to(ROOT)} existiert bereits (evtl. mit Bearbeitungen). --force zum Überschreiben.")

    prefill = {}
    if OUT_CSV.exists():
        with open(OUT_CSV, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                if any(r.get(k) for k in ("aspect", "notes")):
                    prefill[int(r["crag_id"])] = r

    with open(CRAGS_CSV, encoding="utf-8-sig", newline="") as f:
        crags = list(csv.DictReader(f))

    rows = []
    for c in crags:
        cid = int(c["id"])
        p = prefill.get(cid, {})
        rows.append({
            "crag_id": cid,
            "name": c["name"],
            "climbing_area": int(c["climbingArea"]),
            "blocked": 1 if c["currentlyBlockedBool"].strip().lower() == "true" else 0,
            **{k: p.get(k, "") for k in EDIT_FIELDS},
            "lon": float(c["longitude"]),
            "lat": float(c["latitude"]),
        })

    # GeoPackage
    OUT_GPKG.unlink(missing_ok=True)
    ds = ogr.GetDriverByName("GPKG").CreateDataSource(str(OUT_GPKG))
    srs = osr.SpatialReference()
    srs.ImportFromEPSG(4326)
    srs.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    lyr = ds.CreateLayer("reference_walls", srs, ogr.wkbPoint, options=["FID=fid"])
    for name, typ, width in FIELDS:
        fd = ogr.FieldDefn(name, typ)
        if width:
            fd.SetWidth(width)
        lyr.CreateField(fd)
    lyr.StartTransaction()
    for r in rows:
        feat = ogr.Feature(lyr.GetLayerDefn())
        for name, _, _ in FIELDS:
            feat.SetField(name, r[name])
        geom = ogr.Geometry(ogr.wkbPoint)
        geom.AddPoint_2D(r["lon"], r["lat"])
        feat.SetGeometry(geom)
        lyr.CreateFeature(feat)
    lyr.CommitTransaction()
    ds = None

    # CSV
    cols = [f[0] for f in FIELDS] + ["lon", "lat"]
    with open(OUT_CSV, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)

    print(f"{len(rows)} Felsen ({len(prefill)} vorbefüllt) -> "
          f"{OUT_GPKG.relative_to(ROOT)}, {OUT_CSV.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
