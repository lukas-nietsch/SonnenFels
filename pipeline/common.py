"""Gemeinsame Helfer der Pipeline: Pfade, Felsdaten, DGM-Zugriff, Himmelsrichtungen."""
import csv
import math
from pathlib import Path

import numpy as np
from osgeo import gdal, ogr
from pyproj import Transformer

gdal.UseExceptions()
ogr.UseExceptions()

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CRAGS_CSV = ROOT / "crag_coordinates" / "northern_frankenjura_coordinates.csv"
REFERENCE_GPKG = DATA / "reference_walls.gpkg"
DGM_VRT = DATA / "dgm1.vrt"

TO_UTM = Transformer.from_crs("EPSG:4326", "EPSG:25832", always_xy=True)
TO_WGS = Transformer.from_crs("EPSG:25832", "EPSG:4326", always_xy=True)

# ---------------------------------------------------------------- Himmelsrichtungen
COMPASS16 = ["N", "NNO", "NO", "ONO", "O", "OSO", "SO", "SSO",
             "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
COMPASS8 = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"]
# Schlüssel = sortierte Buchstaben → toleriert z. B. SWW, NON, NWN, WWN
_COMPASS_BY_LETTERS = {"".join(sorted(n)): i * 22.5 for i, n in enumerate(COMPASS16)}


def parse_direction(token):
    """'S', 'wsw', 'SWW', 'E', '200' → Grad (0 = N, im Uhrzeigersinn) oder None."""
    t = token.strip().upper().replace("E", "O")
    if not t:
        return None
    try:
        return float(t) % 360
    except ValueError:
        return _COMPASS_BY_LETTERS.get("".join(sorted(t)))


def parse_aspect_field(text):
    """Referenz-Feld → Liste von Bögen [(start, ende)] im Uhrzeigersinn, in Grad.

    'S'         → [(180, 180)]
    'N-W-SW'    → Bogen von N über W nach SW (Richtung über Mittelglied bestimmt)
    'N-W'       → kürzerer Bogen zwischen N und W
    'S, NW'     → zwei getrennte Bögen
    """
    arcs = []
    for part in (text or "").replace(";", ",").replace("/", ",").split(","):
        dirs = [parse_direction(t) for t in part.replace("–", "-").split("-") if t.strip()]
        if not dirs or any(d is None for d in dirs):
            continue
        if len(dirs) == 1:
            arcs.append((dirs[0], dirs[0]))
            continue
        a, b = dirs[0], dirs[-1]
        cw = (b - a) % 360
        if len(dirs) >= 3:
            mid = dirs[1]
            clockwise = (mid - a) % 360 <= cw
        else:
            clockwise = cw <= 180
        arcs.append((a, b) if clockwise else (b, a))
    return arcs


def angle_in_arcs(angle, arcs, tol=0.0):
    for a, b in arcs:
        width = (b - a) % 360
        if (angle - a + tol) % 360 <= width + 2 * tol:
            return True
    return False


def angdiff(a, b):
    """Kleinster Winkelabstand in Grad (0..180)."""
    return abs((a - b + 180) % 360 - 180)


def circmean(deg, w=None):
    r = np.radians(deg)
    w = np.ones_like(r) if w is None else w
    return math.degrees(math.atan2((np.sin(r) * w).sum(), (np.cos(r) * w).sum())) % 360


def compass8(deg):
    return COMPASS8[int(((deg + 22.5) % 360) // 45)]


# ---------------------------------------------------------------- Felsdaten
def load_crags():
    """Felsen aus der CSV; Position aus reference_walls.gpkg, falls dort verschoben."""
    crags = {}
    with open(CRAGS_CSV, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            cid = int(r["id"])
            lon, lat = float(r["longitude"]), float(r["latitude"])
            x, y = TO_UTM.transform(lon, lat)
            crags[cid] = {"id": cid, "name": r["name"], "area": int(r["climbingArea"]),
                          "blocked": r["currentlyBlockedBool"].strip().lower() == "true",
                          "x_csv": x, "y_csv": y, "x": x, "y": y, "moved_m": 0.0}
    for ref in load_reference_rows():
        c = crags.get(ref["crag_id"])
        if c is None:
            continue
        c.setdefault("_refpts", []).append((ref["x"], ref["y"]))
    for c in crags.values():
        pts = c.pop("_refpts", None)
        if pts:
            c["x"], c["y"] = np.mean(pts, axis=0)
            c["moved_m"] = float(math.hypot(c["x"] - c["x_csv"], c["y"] - c["y_csv"]))
    return crags


def load_reference_rows():
    """Alle Zeilen der Referenz-GPKG (eine pro Wand) mit UTM-Koordinaten."""
    if not REFERENCE_GPKG.exists():
        return []
    ds = ogr.Open(str(REFERENCE_GPKG))
    lyr = ds.GetLayer(0)
    rows = []
    for f in lyr:
        g = f.GetGeometryRef()
        x, y = TO_UTM.transform(g.GetX(), g.GetY())
        rows.append({"fid": f.GetFID(), "crag_id": f.GetField("crag_id"), "name": f.GetField("name"),
                     "wall": f.GetField("wall") or "", "aspect": f.GetField("aspect") or "",
                     "notes": f.GetField("notes") or "", "x": x, "y": y})
    return rows


# ---------------------------------------------------------------- DGM
class DGM:
    """Fensterzugriff auf das DGM1-Mosaik (VRT, EPSG:25832, 1 m)."""

    def __init__(self, path=DGM_VRT):
        self.ds = gdal.Open(str(path))
        self.band = self.ds.GetRasterBand(1)
        self.gt = self.ds.GetGeoTransform()
        self.nodata = self.band.GetNoDataValue()

    def window(self, x, y, r):
        """Quadratisches Fenster ±r Meter um (x, y), auf ganze Meter gerundet.

        Rückgabe: z (Float64, NaN = keine Daten), x0 (linke Kante), y1 (obere Kante).
        Zeile i liegt bei y = y1 - i - 0.5, Spalte j bei x = x0 + j + 0.5.
        """
        x0, y1 = math.floor(x - r), math.floor(y + r)
        col, row = int(x0 - self.gt[0]), int(self.gt[3] - y1)
        n = 2 * r
        c0, r0 = max(col, 0), max(row, 0)
        c1, r1 = min(col + n, self.ds.RasterXSize), min(row + n, self.ds.RasterYSize)
        z = np.full((n, n), np.nan)
        if c1 > c0 and r1 > r0:
            a = self.band.ReadAsArray(c0, r0, c1 - c0, r1 - r0).astype(float)
            if self.nodata is not None:
                a[a == self.nodata] = np.nan
            z[r0 - row:r1 - row, c0 - col:c1 - col] = a
        return z, x0, y1


def slope_aspect(z, res=1.0):
    """Neigung und Exposition (Horn, Rasterweite res in m). Exposition = Blickrichtung der Fläche
    (Richtung des Gefälles), 0° = N, im Uhrzeigersinn."""
    p = np.pad(z, 1, mode="edge")
    dzdx = ((p[:-2, 2:] + 2 * p[1:-1, 2:] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[1:-1, :-2] + p[2:, :-2])) / 8
    # Zeilen laufen nach Süden: dz/dy(Nord) = -(dz/dZeile)
    dzdrow = ((p[2:, :-2] + 2 * p[2:, 1:-1] + p[2:, 2:]) - (p[:-2, :-2] + 2 * p[:-2, 1:-1] + p[:-2, 2:])) / 8
    dzdy = -dzdrow
    dzdx, dzdy = dzdx / res, dzdy / res
    slope = np.degrees(np.arctan(np.hypot(dzdx, dzdy)))
    aspect = (np.degrees(np.arctan2(-dzdx, -dzdy)) + 360) % 360
    return slope, aspect


NB8 = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]


def label_fast(mask):
    """Zusammenhangskomponenten (8er-Nachbarschaft), vektorisiert per Minimum-Propagation mit
    Pointer-Jumping. Rückgabe: labels (int32, 0 = Hintergrund, sonst 1..n), n."""
    h, w = mask.shape
    idx = np.full((h + 2, w + 2), -1, dtype=np.int64)
    rr, cc = np.nonzero(mask)
    m = len(rr)
    labels = np.zeros((h, w), dtype=np.int32)
    if m == 0:
        return labels, 0
    idx[rr + 1, cc + 1] = np.arange(m)
    pairs = []
    for dr, dc in NB8[4:]:  # jede Nachbarschaft nur einmal
        nb = idx[rr + 1 + dr, cc + 1 + dc]
        ok = nb >= 0
        pairs.append((np.nonzero(ok)[0], nb[ok]))
    a = np.concatenate([p[0] for p in pairs])
    b = np.concatenate([p[1] for p in pairs])
    lab = np.arange(m)
    while True:
        old = lab
        lo = np.minimum(lab[a], lab[b])
        new = lab.copy()
        np.minimum.at(new, a, lo)
        np.minimum.at(new, b, lo)
        np.minimum.at(new, lab, new)  # Wurzeln verschmelzen
        while True:
            jumped = new[new]
            if np.array_equal(jumped, new):
                break
            new = jumped
        lab = new
        if np.array_equal(lab, old):
            break
    _, comp = np.unique(lab, return_inverse=True)
    labels[rr, cc] = comp + 1
    return labels, int(comp.max()) + 1


def dilate(mask, r):
    """Binäre Dilatation mit quadratischem Element (±r Zellen)."""
    out = mask.copy()
    for _ in range(r):
        p = np.pad(out, 1)
        out = (p[:-2, :-2] | p[:-2, 1:-1] | p[:-2, 2:] | p[1:-1, :-2] | p[1:-1, 1:-1] | p[1:-1, 2:]
               | p[2:, :-2] | p[2:, 1:-1] | p[2:, 2:])
    return out


def box_sum(a, r):
    """Summe über (2r+1)²-Fenster (Ränder: Nullen)."""
    c = np.pad(a, ((r + 1, r), (r + 1, r))).cumsum(0).cumsum(1)
    n = 2 * r + 1
    return c[n:, n:] - c[:-n, n:] - c[n:, :-n] + c[:-n, :-n]
