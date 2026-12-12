"""L3: Felsoberfläche (0,5 m) aus den LiDAR-Rastern (data/lidar_raster, siehe lidar_raster.py).

Hintergrund: Der Bodenfilter des LDBV stuft Felswände/-türme meist als „Objekt“ (Kl. 20) ein, wie
Vegetation. Das DGM1 (nur Kl. 2) läuft deshalb unter Türmen durch.

Felsmaske je 0,5-m-Zelle:
  - letzte Kl.-20-Rückstrahlung ≥ ROCK_MIN_ABOVE über Boden, in 3×3 Zellen ≥ ROCK_MIN_LAST davon,
    keine Bodenpunkte in der Zelle (außer > 2 m über Boden), glatt (≤ ROCK_MAX_ROUGH zu Nachbarn),
  - A) offen: überwiegend Einzelrückstrahlungen (≤ ROCK_MAX_MULTI Mehrfach-Anteil), oder
    B) unter Kronendach: DSM ≥ CANOPY_GAP über der letzten Rückstrahlung,
  - nicht in der Nähe von Gebäuden (Kl. 6, Puffer BUILD_BUFFER),
  - Komponente ≥ ROCK_MIN_AREA und ≥ ROCK_MIN_HEIGHT über Boden; überwiegend unter Kronendach
    liegende Komponenten müssen den Boden berühren (≤ ROCK_TOUCH_GROUND).
Oberfläche = Felshöhe in der Felsmaske, sonst Boden (LiDAR-Boden, Lücken aus DGM1).
"""
import math

import numpy as np
from osgeo import gdal

from common import DATA, DGM, box_sum, dilate, label_fast

gdal.UseExceptions()
RASTER_DIR = DATA / "lidar_raster"
RES = 0.5

ROCK_MIN_ABOVE = 0.5     # m über Boden
ROCK_MIN_LAST = 4        # letzte Kl.-20-Rückstrahlungen in 3×3 Zellen (1,5 m)
ROCK_MAX_ROUGH = 1.0     # m, max. Abweichung vom Mittel der Nachbarzellen
ROCK_MAX_MULTI = 0.3     # A) max. Anteil Mehrfachrückstrahlungen (nicht letzte) in 3×3 Zellen
CANOPY_GAP = 3.0         # B) m, so weit liegt die Oberfläche (Krone) über der letzten Rückstrahlung
BUILD_BUFFER = 4.0       # m
ROCK_MIN_AREA = 4.0      # m² Grundfläche je Felskomponente
ROCK_MIN_HEIGHT = 3.0    # m, höchster Punkt der Komponente über Boden
ROCK_TOUCH_GROUND = 1.0  # m, Komponente muss irgendwo so nah über dem Boden beginnen
CLOSE_R = 1              # Zellen, Lücken in der Felsmaske schließen


class RockSurface:
    """Fensterzugriff auf LiDAR-Raster (heights.vrt/counts.vrt) + abgeleitete Felsoberfläche."""

    def __init__(self, dgm=None):
        self.h = gdal.Open(str(RASTER_DIR / "heights.vrt"))
        self.n = gdal.Open(str(RASTER_DIR / "counts.vrt"))
        self.gt = self.h.GetGeoTransform()
        self.tiles = {p.name[:-6] for p in RASTER_DIR.glob("*_h.tif")}
        self.dgm = dgm or DGM()

    def covered(self, x, y, r):
        """Liegen alle 1-km-Kacheln des Fensters als LiDAR-Raster vor?"""
        tx = range(math.floor((x - r) / 1000), math.floor((x + r) / 1000) + 1)
        ty = range(math.floor((y - r) / 1000), math.floor((y + r) / 1000) + 1)
        return all(f"{i}_{j}" in self.tiles for i in tx for j in ty)

    def _read(self, ds, bands, x0, y1, n, nodata):
        col = int(round((x0 - self.gt[0]) / RES))
        row = int(round((self.gt[3] - y1) / RES))
        out = []
        for b in bands:
            a = ds.GetRasterBand(b).ReadAsArray(col, row, n, n).astype(float)
            if nodata is not None:
                a[a == nodata] = np.nan
            out.append(a)
        return out

    def window(self, x, y, r):
        """±r m um (x, y). Rückgabe dict mit surf, ground, dsm, rock (Maske), above (Fels über Boden),
        x0, y1, res. Zeile i bei y = y1 - (i + 0.5)·res, Spalte j bei x = x0 + (j + 0.5)·res."""
        x0, y1 = math.floor(x - r), math.floor(y + r)
        n = int(2 * r / RES)
        ground, single, dsm, rockz = self._read(self.h, (1, 2, 3, 4), x0, y1, n, -9999)
        ns, nm, nb, nl, ng = self._read(self.n, (1, 2, 3, 4, 5), x0, y1, n, None)
        ground_pts = ~np.isnan(ground)

        # Boden: LiDAR-Bodenpunkte, Lücken aus DGM1 (bilinear auf 0,5 m)
        z1, gx0, gy1 = self.dgm.window(x, y, r + 1)
        dg = _upsample(z1, gx0, gy1, x0, y1, n)
        ground = np.where(np.isnan(ground), dg, ground)
        # Ausreißer (einzelne zu hohe Bodenpunkte) auf DGM-Niveau begrenzen
        ground = np.where(ground > dg + 2.0, dg, ground)

        # Fels-Kandidaten aus letzten Kl.-20-Rückstrahlungen (Laser dringt nicht in Fels ein):
        #  A) offen: überwiegend Einzelrückstrahlungen (kaum Vegetation in der Säule)
        #  B) unter Kronendach: letzte Rückstrahlung deutlich unter der Oberfläche (DSM)
        s_last, s_single, s_multi = box_sum(nl, 1), box_sum(ns, 1), box_sum(nm, 1)
        above = rockz - ground
        base = (~np.isnan(rockz) & (above > ROCK_MIN_ABOVE) & (s_last >= ROCK_MIN_LAST)
                & (~ground_pts | (above > 2.0)))
        open_rock = (s_single >= ROCK_MIN_LAST) & (s_multi <= ROCK_MAX_MULTI * (s_single + s_multi))
        under_canopy = (dsm - rockz) > CANOPY_GAP
        cand = base & (open_rock | under_canopy)
        # Glatte Oberfläche: Abweichung vom Mittel der Nachbarn (Vegetation ist zerklüftet)
        zf = np.where(cand, rockz, 0.0)
        cnt = box_sum(cand.astype(float), 1)
        mean_nb = (box_sum(zf, 1) - zf) / np.maximum(cnt - 1, 1)
        cand &= (cnt > 3) & (np.abs(rockz - mean_nb) < ROCK_MAX_ROUGH)
        cand &= ~dilate(nb > 0, int(BUILD_BUFFER / RES))
        # Lücken schließen (Dilatation + Erosion) – aber nur dort, wo es Felshöhen gibt
        closed = ~dilate(~dilate(cand, CLOSE_R), CLOSE_R)
        lab, k = label_fast(closed)
        if k:
            area = np.bincount(lab.ravel(), minlength=k + 1) * RES * RES
            hmax = np.zeros(k + 1)
            np.maximum.at(hmax, lab[cand], above[cand])
            hmin = np.full(k + 1, np.inf)
            np.minimum.at(hmin, lab[cand], above[cand])
            # Fels wächst aus dem Boden; schwebende Flecken (Äste im Kronendach) nicht
            n_open = np.bincount(lab[cand], weights=open_rock[cand], minlength=k + 1)
            n_cand = np.bincount(lab[cand], minlength=k + 1)
            open_share = n_open / np.maximum(n_cand, 1)
            keep = ((area >= ROCK_MIN_AREA) & (hmax >= ROCK_MIN_HEIGHT)
                    & ((hmin <= ROCK_TOUCH_GROUND) | (open_share >= 0.5)))
            keep[0] = False
            rock_area = keep[lab]
        else:
            rock_area = np.zeros_like(cand)
        rock = rock_area & cand
        # Felshöhe in geschlossenen Lücken aus Nachbarn (Maximum 3×3)
        rz = np.where(rock, rockz, -np.inf)
        p = np.pad(rz, 1, constant_values=-np.inf)
        nbmax = np.max([p[1 + a:n + 1 + a, 1 + b:n + 1 + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], axis=0)
        fill = rock_area & ~rock & np.isfinite(nbmax)
        surfrock = np.where(rock, rockz, np.where(fill, nbmax, np.nan))
        is_rock = rock | fill
        surf = np.where(is_rock, np.maximum(surfrock, ground), ground)
        return {"surf": surf, "ground": ground, "dsm": dsm, "rock": is_rock,
                "above": np.where(is_rock, surf - ground, 0.0), "x0": x0, "y1": y1, "res": RES}


def _upsample(z, gx0, gy1, x0, y1, n):
    """1-m-Raster (Ursprung gx0/gy1) bilinear auf 0,5-m-Raster (Ursprung x0/y1, n×n)."""
    xs = x0 + (np.arange(n) + 0.5) * RES - gx0 - 0.5
    ys = gy1 - (y1 - (np.arange(n) + 0.5) * RES) - 0.5
    j0 = np.clip(np.floor(xs).astype(int), 0, z.shape[1] - 2)
    i0 = np.clip(np.floor(ys).astype(int), 0, z.shape[0] - 2)
    fx = np.clip(xs - j0, 0, 1)[None, :]
    fy = np.clip(ys - i0, 0, 1)[:, None]
    a = z[i0][:, j0]
    b = z[i0][:, j0 + 1]
    c = z[i0 + 1][:, j0]
    d = z[i0 + 1][:, j0 + 1]
    return (a * (1 - fx) + b * fx) * (1 - fy) + (c * (1 - fx) + d * fx) * fy
