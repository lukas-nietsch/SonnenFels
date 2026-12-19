# sonnenFels – Besonnung von Kletterfelsen (nördlicher Frankenjura)

> Status: **W1 + W2 + LiDAR (L1–L6) + Wald/Höhenstufen fertig** 2026-12-12 (Karte, Zeitleiste, Dashboard
> mit Gelände- und Waldschatten (DOM20) je Höhenstufe Wandfuß/Mitte/Oben, Wand-Erkennung auf
> LiDAR-Felsoberfläche, Horizonte für alle Konfidenzen).
> Datensatz frankenjura.com (lokal) gerechnet + Vergleich (`data/fj/compare.md`), Umschalter in der App.
> Nächster Schritt: W3 (Schatten-Overlay auf der Karte).
> Beim Session-Start zuerst "Offene Fragen" und "Phasenplan" prüfen und aktualisieren.

## Ziel

Karte aller Kletterfelsen im nördlichen Frankenjura, die zeigt, wann welche Wand
bei klarem Himmel Sonne hat:
1. Datum wählen → alle Felsen auf der Karte nach Sonnenstunden eingefärbt,
2. Zeit-Slider → Sonnenstand, Felsen sonnig/schattig/Streiflicht,
3. Fels anklicken → Detail: Wände, Sonnenstunden, Polardiagramm, Zeitleiste.

Zielgenauigkeit anfangs **±15–30 min**. Performance wichtig: Reaktion < 1 s,
Slider flüssig.

## Architektur (abgestimmt bzw. vorgeschlagen)

Zwei Teile:

1. **Offline-Pipeline (Python, einmalig)** – rechnet alles Statische:
   DGM1-Kacheln → pro Fels Wände (Exposition, Neigung, Höhe) → pro Wand
   Horizontprofil → kompakte Datei `crags.json` (bzw. binär) für die Web-App.
2. **Web-App (Vite + npm, Vanilla JS, Leaflet, SunCalc.js)** – rechnet nur das
   Datums-/Zeitabhängige: Sonnenstand, Vergleich mit Horizontprofil und Wand-
   normale, Sonnenstunden. Für alle Felsen gleichzeitig trivial schnell.

Damit lädt der Browser kein DGM (nur ~1–2 MB Felsdaten). Freie Punkte
auf der Karte / Schatten-Overlay brauchen später zusätzlich DGM im Browser
(Phase 5).

*(Änderung ggü. erstem Plan "Horizont im Browser" – vom Nutzer bestätigt 2026-12-12.)*

## Vorhandene Daten
- `crag_coordinates/frankenjuraCOM/frankenjura-crags.csv` (+ `.geojson`): 1527 Felsen von frankenjura.com
  (2026-12-19), Spalten `id,name,region,latitude,longitude,height,orientation,vegetation,inclination,protection,
  parking_latitude,parking_longitude,source_url`. **Parkplatz-Spalten/`type: parking` nicht als Fels verwenden.**
  Feiner als DAV (Sektoren „… 01/02“, 29 Gruppen mit identischer Koordinate → als ein Fels gerechnet),
  `orientation` (8 Richtungen/„verschieden“) als Vergleichsreferenz. Regionen außerhalb des Gebiets
  (Altmühltal, Konstein, Regensburg, Fichtelgebirge/Steinwald = Granit, …) ausgeschlossen
  (`FJ_EXCLUDED_REGIONS`) → 1352 Einträge / 1311 Felsen. **Nur lokal** (Nutzungsrechte ungeklärt):
  `data/fj/`, `web/public/data/fj/` stehen in `.gitignore`.

- `crag_coordinates/northern_frankenjura_coordinates.csv`: 813 Felsen,
  Spalten `id,name,longitude,latitude,marker,climbingArea,caption,currentlyBlockedBool`
  (UTF-8 mit BOM, Namen teils mit Komma → csv-Modul verwenden).
  72 Felsen gesperrt. Koordinatengenauigkeit unbekannt → Snapping nötig.
- `dgm/`: 2269 Kacheln DGM1 (3-km-Radius um alle Felsen, 5,9 GB) (Bayern OpenData). Format: GeoTIFF 1000×1000,
  Float32, LZW, NoData −9999, EPSG:25832, 1 m. Dateiname `X_Y.tif` = km-Koordinate
  der **linken unteren** Ecke (z. B. `669_5523` → x 669–670 km, y 5523–5524 km).
- Bedarf an Kacheln (berechnet aus CSV): Radius 1 km → 1179 Kacheln (~3 GB),
  2 km → 1800 (~5 GB), **3 km → 2269 (~6 GB)**, 5 km → 3002 (~8 GB),
  komplette BBox (x 644–700, y 5467–5550 km) → 4788 (~13 GB).
- DGM-Daten gehören nicht ins Repo (`.gitignore`).
- **Download-Quelle (verifiziert, byte-identisch mit Testkacheln):**
  `https://download1.bayernwolke.de/a/dgm/dgm1/<X_Y>.tif` (Stand Okt. 2025).

## Werkzeuge (Stand 2026-12-12)
- **System-Python 3.14** verwenden: numpy 2.3, GDAL-Bindings (`osgeo`) 3.12, pyproj
  vorhanden. Kein pip/venv (python3.14-venv fehlt, bräuchte sudo apt) → rasterio/scipy
  nicht verfügbar; Raster über `osgeo.gdal` lesen.
- GDAL 3.12 CLI vorhanden.
- Node 22 + npm 9 (apt) installiert.
- git-Repo initialisiert (noch keine Commits).

## Projektstruktur
- `pipeline/tiles.py` – Kachelliste aus CSV (`--radius-km`, Default 3) → `data/tiles_3km.txt`
- `pipeline/download_dgm.py <liste>` – paralleler, fortsetzbarer Download nach `dgm/`
  (`--check` nur prüfen, `--limit N` Test). Log: `data/download.log`,
  Fehler → `data/tiles_failed.txt`, nicht vorhandene → `data/tiles_missing_remote.txt`.
  `--source laser` (LAZ → `lidar/`) bzw. `--source dom20` (→ `dom20/<X_Y>.tif`); Logs mit Suffix.
- `pipeline/dom_raster.py` – DOM20 (20 cm, Bayern OpenData, Bildkorrelation, mit Bäumen/Gebäuden)
  → `data/dom1/<X_Y>.tif` (1-m-Maximum) + `data/dom1.vrt`. Kachelliste `data/tiles_dom20.txt`
  (Radius 500 m, 781 Kacheln, ~33 GB). URL `download1.bayernwolke.de/a/dom20/DOM/32<X_Y>_20_DOM.tif`;
  Bildflug laut TIFF-Tag Mai/Juni 2025 (belaubt). DOM-Mesh (SLPK) verworfen.
- `pipeline/closures.py` – Sperrungen der IG Klettern (`ig-klettern.org/naturschutz/aktuelle-sperrungen/`,
  HTML, nur Abschnitt Frankenjura) → `web/public/data/closures.json` (je Fels-ID: Art fest/flexibel/temporär,
  regulärer Zeitraum MM-TT, gelistete Daten, vorzeitige Freigabe, Teilsperrung, Hinweis). Zuordnung per
  Namen; Korrekturen in `data/closures_overrides.csv` (`--report` zeigt alles). Regelmäßig neu laufen
  lassen und committen. Ersetzt `currentlyBlockedBool` der CSV (DAV Felsinfo, veraltet).
- `pipeline/make_reference_layer.py` – alle Felsen als `data/reference_walls.gpkg` (QGIS-editierbar)
  + `.csv` zum manuellen Eintragen der Referenz-Ausrichtungen (`wall`, `aspect`, `source`,
  `notes`; Türme: Punkt pro Wand duplizieren). Überschreibt GPKG nur mit `--force`.
  **Nach Bearbeitung durch Nutzer ist die GPKG die maßgebliche Referenz.**
- **Datensätze:** alle Pipeline-Skripte nehmen `--dataset dav|fj` (Standard `dav`, auch Umgebungsvariable
  `SONNENFELS_DATASET`); `common.OUT` = `data/` bzw. `data/fj/`, `common.WEB_DATA` = `web/public/data[/fj]`.
  Eingaben (DGM/DOM/LiDAR-Raster) sind gemeinsam. Reihenfolge für fj:
  `walls.py --dataset fj` → `horizons.py --dataset fj --all-confidence` → `export_web.py --dataset fj` →
  `closures.py --dataset fj` → `node web/scripts/sunhours.mjs web/public/data/fj data/fj/sunhours_fj.csv`
  (und für DAV `… web/public/data data/sunhours_dav.csv`) → `compare_datasets.py`
  (→ `data/fj/compare.md`, `compare.csv`). Kachellisten `data/tiles_fj_{dgm,dom20,lidar}.txt`.
- `pipeline/common.py` – Pfade, Felsdaten (`load_crags`: Position aus Referenz-GPKG falls
  verschoben), `DGM`-Fensterzugriff auf `data/dgm1.vrt`, `slope_aspect` (Horn; Exposition =
  Blickrichtung der Fläche, 0°=N, im Uhrzeigersinn), Himmelsrichtungs-Parser
  (`parse_aspect_field`: `S`, `200`, `SWW`, `N-W-SW`, `S, NW`).
- `pipeline/walls.py` – Phase 2 Wand-Erkennung (Parameter oben im Skript) →
  `data/walls.gpkg` (Layer `segments`, `normals` = 8-m-Pfeile, `crags`), `data/walls_crags.csv`
  (inkl. `hist36` = Flächen-Histogramm in 10°-Klassen, `source` = lidar/dgm1). `--ids`, `--reference`,
  `--plot` (→ `data/qa/<id>.png`), `--no-lidar --out-suffix _dgm` (alter DGM-Stand zum Vergleich).
  Quelle: LiDAR-Felsoberfläche 0,5 m (Neigung > 60°), wenn alle Kacheln des ±180-m-Fensters gerastert
  sind, sonst DGM1 (> 55°). Flächen-Schwellen in m². Wandfuß = min. Boden (LiDAR/DGM) der Segmentzellen.
- `pipeline/eval_walls.py` – Abgleich mit Referenzen → Tabelle + `data/walls_eval.csv` (`--suffix _dgm`).
- `pipeline/lidar_raster.py` – L2: `lidar/<X_Y>.laz` → `data/lidar_raster/<X_Y>_h.tif` (Float32: ground,
  single20, dsm, last20) + `_n.tif` (UInt16: nsingle, nmulti, nbuild, nlast20, nground), 0,5 m, ~22 MB/Kachel,
  + `heights.vrt`/`counts.vrt`. Ruft `tools/laz/rasterize.mjs` (Node, laz-perf) parallel auf; überspringt
  Fertiges. Nach Änderung der Bänder: `data/lidar_raster/*` löschen und neu rastern (~30–60 min).
- `pipeline/lidar_surface.py` – L3: `RockSurface.window(x, y, r)` → Felsoberfläche 0,5 m (Boden + Fels),
  Felsmaske, Fels-über-Boden. Fels = letzte Kl.-20-Rückstrahlungen über Boden, dicht, glatt, ohne
  Bodenpunkte; offen (Einzelrückstr.) oder unter Kronendach (DSM ≥ 3 m darüber, dann muss die
  Komponente den Boden berühren); Gebäudepuffer 4 m; Komponente ≥ 4 m² und ≥ 3 m hoch.
  Bekannt: einzelne Dächer (nicht als Kl. 6 klassifiziert) und dichte Kronen rutschen durch.
- **VRT neu bauen (Pfade relativ zur VRT!):** `cd data && gdalbuildvrt dgm1.vrt ../dgm/*.tif`.
  Pipeline-Skripte von überall aufrufbar (`python3 pipeline/walls.py`).
- `pipeline/horizons.py` – Horizontprofile je Segment (nur Konfidenz `hoch`, `--all-confidence`
  für alle): Beobachter = Segment-Schwerpunkt + 2 m nach außen in 3 Höhenstufen (Wandfuß = Gelände
  + 2 m, Mitte = halbe Segmenthöhe, Oben = Oberkante − 2 m); 3 Varianten: 0 Gelände (`dgm1.vrt` +
  LiDAR-Felstürme ±190 m), 1 Wald (zusätzlich `dom1.vrt` ab `DOM_MIN_D` = 25 m, undurchsichtig),
  2 Kronendach (DOM auch < 25 m; Sonne zwischen 1 und 2 = „gefiltert“); 360 Azimute; Nah
  3–300 m, Fern 300–3000 m aus `data/dgm5.tif` (5 m gemittelt, per gdalwarp erzeugt, Befehl im
  Docstring); Erdkrümmung + Refraktion. → `data/horizons.npz` (`horizon[n, 3, 3, 360]` uint8,
  v/2 − 10 °).
  Plausibilität: Horizont vor der Wand Median 3,5°, hinter der Wand 47°.
- `pipeline/export_web.py` – `walls.gpkg` + `walls_crags.csv` + `horizons.npz` →
  `web/public/data/crags.json` (`{meta, crags}`; Felsen mit Horizont haben `sunRow`),
  `sun_table.bin` (je Fels × Variante 36 Höhen × 72 Azimute uint8 = besonnter Anteil × 200, Mittel
  über Fläche und Höhenstufen; Block = sunRow·2 + Variante), Detail je Fels mit `h0` + `h` je Segment
  (Base64, 3 Varianten × 3 Stufen × 92 Azimute im 2°-Raster ab `h0`, nur zugewandte Hälfte).
  Pins (`sun_table.bin`) nur Varianten 0/1. Web-Daten ~39 MB. Ersetzt nur den Inhalt
  von `web/public/data` (Ordner nie löschen, sonst verliert der Vite-Server ihn).
  **Wird committet** (für GitHub Pages) – nach jedem Export mit committen.
  Alt: (Index, 813 Felsen) und `web/public/data/crags/<id>.json` (Detail: Segmente, `polar` =
  36 × 3 Flächen nach Ausrichtung × Steilheitsklasse 55/65/75°). Nicht im Repo, neu erzeugen.
- `web/` – Vite-App (Vanilla JS, Leaflet 1.9, SunCalc 2.x):
  `src/main.js` (Karte, Basiskarten, Pins, Zeitleiste, Sonnenstrahl, Segmentpfeile),
  `src/sun.js` (Berlin-Zeit unabhängig von Browser-TZ, Sonnenstand),
  `src/panel.js` (Dashboard: Sonnenstunden, Zeitfenster, Maximum, Tabelle + Zeitstreifen je
  Höhenstufe (Wandfuß!) inkl. Spalte „Kronendach“ (gefilterte Sonne, grün), Tageskurve mit
  21.3./21.6./21.12., Jetzt-Balken Sonne/Kronendach/Wald-/Geländeschatten/abgewandt, Polardiagramm, Horizont (Gelände + Wald) & Sonnenbahn, Jahresverlauf inkl. Wandfuß),
  Schalter „🌲 Wald“ in der Zeitleiste (localStorage, Standard an), Datensatz-Umschalter in der
  Kopfleiste (nur sichtbar, wenn `data/fj/crags.json` lokal existiert; fj-Dashboard zeigt Angaben
  und Link von frankenjura.com),
  Tage-Slider (Spur = Tageslänge) unter dem Datum, Info-Dialog „i“ (Beschreibung, GitHub, Quellen;
  Felsliste = DAV Felsinfo, Sperrungen = IG Klettern), `src/closures.js` (Sperrstatus je Tag:
  Pins rot = gesperrt, orange gestrichelt = Teilsperrung; Karte „Sperrungen“ im Dashboard),
  mobil: Dashboard über kompakter Zeitleiste (nur Tage-/Uhrzeit-Slider, `--tb-h` per ResizeObserver), `src/solar.js` (Segmentzustand, Tageskurve, Jahresreihe, `SunTable`,
  Farbskala), `src/charts.js` (SVG-Diagramme), `src/polar.js` (SVG-Polardiagramm),
  `src/style.css` (hell/dunkel, mobil: Panel als Bottom-Sheet).
  Start: `npm --prefix web run dev` bzw. Preview-Konfig `web` in `.claude/launch.json` (Port 5173).
- **SunCalc 2.x:** Grad statt Radiant, Azimut ab Nord im Uhrzeigersinn, Höhe bereits
  refraktionskorrigiert → keine eigene Refraktion nötig.
- **Definitionen W2:** Sonnenstunden = Σ (besonnter Flächenanteil · Δt), also Mittel über die
  Wandfläche und die drei Höhenstufen (je Stufe auch einzeln); Zeitfenster = erste/letzte Zeit mit ≥ 10 % besonnt. Pins: Sonnenstand am
  Kartenmittelpunkt bzw. am gewählten Fels, Anteil aus `sun_table.bin` (bilinear).
- **Wandnormale:** Wände werden für die Besonnung als **senkrecht** angenommen
  (DGM-Neigung 55–85° ist Verschmierung); Sonne vor der Wand ⇔ |Az_Sonne − Exposition| < 90°.
- Basiskarten (geprüft): OpenTopoMap (Standard), OSM, basemap.de (BKG WMTS),
  Luftbild Bayern DOP40 (WMS `geoservices.bayern.de/od/wms/dop/v1/dop40`, Layer `by_dop40c`),
  Overlay Relief Bayern (WMS `.../dgm/v1/relief`, Layer `by_relief_schraeglicht`).
- **LiDAR-Test (2026-12-12):** Bayern OpenData Laserpunkte (LAZ 1.4, Format 6, CC BY 4.0),
  1-km-Kacheln `https://geodaten.bayern.de/odd_data/laser/<X_Y>.laz` (190–420 MB/Kachel, ~25–37 Mio.
  Punkte; Polygonauswahl/Größe per POST EWKT an `geoservices.bayern.de/services/poly2metalink/{shortInfo,metalink}/laser`).
  Klassen: 2 Boden, 6 Gebäude, 20 Objekt (Vegetation **und Fels!**). Kacheln in `lidar/` (nicht im Repo).
  Lesen ohne PDAL/laspy: Node + laz-perf (WASM) in `tools/laz` (`npm --prefix tools/laz install`);
  `extract.mjs <jobs.json>` schneidet Punkte (x,y,z,Klasse,Return) als Binärdatei für Profil-Analysen aus.
  Befund: Felstürme stehen als Kl.-20-Punkte bis ~17 m über dem DGM-Boden (DGM1 schneidet Türme ab);
  viele Felsen stecken aber auch in Kl. 2; Exposition ähnlich wie DGM, Umrisse schärfer.
- `data/` – abgeleitete Listen/Ergebnisse; `dgm/` – Kacheln (beide nicht/teilweise im Repo).

## Fachlicher Ansatz

### Wand-Segmente statt einer Ausrichtung pro Fels (vorgeschlagen 2026-12-12)
Felsen wie die Dooser Wand (N–W–SW) haben keine einzelne Exposition. Ansatz:
Felszellen (Neigung > ~55°) aus dem DGM → zusammenhängende Felsbänder → entlang
der Felskante in **Segmente à ~5–10 m** mit eigener Normale, Position, Höhe und
Horizontprofil. Besonnung pro Segment; Fels-Anzeige z. B. "60 % der Wand sonnig",
auf der Karte die Felskante segmentweise eingefärbt. Zuordnung Felszellen → Fels
über nächsten CSV-Punkt / Zusammenhang (im 100-m-Fenster liegen oft Nachbarfelsen).
Referenz-`aspect` dann als Bereich prüfen (z. B. `N-W-SW` = von N über W nach SW).
Machbarkeit bestätigt: Dooser Wand im DGM1 klar N/NW/W mit SW-Anteil
(`data/qa_dooser_wand.png`). Datenmenge: Horizont gröber (1°, uint8) und ggf.
für benachbarte Segmente gemeinsam → wenige MB.

Referenz-Notation des Nutzers: 3-Buchstaben-Kürzel teils unüblich
(`SWW`=WSW, `WWN`=WNW, `NON`=NNO, `NWN`=NNW) → beim Einlesen normalisieren.
Viele Referenzpunkte wurden in QGIS an die Wand verschoben (Snapping-Test möglich).

### Stand Phase-2-Prototyp (2026-12-12)
Algorithmus: Neigung > 55° = Fels; Komponenten (8er, ≥ 6 Zellen); Zellen gehören zum
nächsten Felspunkt (Voronoi) und ≤ 150 m; nur Bänder, die ≤ 30 m (Fallback 100 m →
Konfidenz niedrig) am Felspunkt beginnen; Segmente = 8×8-m-Kachel × 45°-Sektor;
Gewicht = 1/cos(Neigung). Hauptausrichtung = Peak des geglätteten Histogramms;
`ranges` = zusammenhängende 8er-Sektoren mit ≥ 10 % Fläche.
Ergebnis: 813 Felsen, ~33.600 Segmente; Konfidenz hoch 493 / mittel 213 / niedrig 90 /
kein Fels 17. Referenz: 32/43 ok (±30°), Median-Fehler 17°.
Bekannte Probleme:
- Schlossbergwand/Schlosszwergwand: erkannt NO statt WSW (~170° daneben) → falsches
  Band oder Referenz prüfen; Klagemauer SO vs. erkannt SW; Breitenberg Südwand: Punkt
  liegt im Tal, kaum Fels gefunden.
- Fels-Ausdehnung unklar: zusammenhängende Bänder reichen teils weit (bis 150 m) und
  schließen evtl. Nachbarfelsen ohne eigenen CSV-Punkt ein.
- Eng benachbarte Felsen (< 30 m, z. B. Katzenlöcher, Nürnberger Turm) teilen sich Fels
  per Voronoi → teils "kein Fels". Lösung: Punkte manuell an die Wand schieben.
- CSV-Koordinaten teils 50–170 m vom Fels entfernt.
- Wandhöhe = z-Spanne der Segmentzellen (unterschätzt eher).

### Wand-Erkennung aus dem DGM (Phase 2, ursprünglicher Plan)
1. **Snapping:** Im Umkreis (z. B. 50 m) um die CSV-Koordinate steile Zellen
   suchen (Hangneigung aus DGM1 nach Horn, leicht geglättet; Fels ≈ > 50–60°).
2. **Exposition:** Aspect der steilen Zellen, zirkulärer Mittelwert, gewichtet
   nach Neigung/Höhensprung.
3. **Mehrere Wände:** Aspect-Histogramm mit mehreren Gipfeln (Türme, Felsriegel)
   → mehrere Wände, je mit eigenem Bezugspunkt.
4. **Wandhöhe** aus Höhendifferenz Fuß/Kopf → Bezugshöhe für Horizont
   (z. B. halbe Wandhöhe über Fuß).
5. **Konfidenz** (max. Neigung, Streuung der Aspects, Anzahl steiler Zellen);
   unsichere Felsen markieren, manuelle Korrektur per Override-Datei.
6. QA-Ausgabe als GeoJSON (QGIS) bzw. Prüfansicht; Validierung an Felsen mit
   bekannter Ausrichtung.
Grenze: DGM1 bildet senkrechte Wände verschmiert, Überhänge gar nicht ab.

### Horizontprofil (Phase 3)
- Pro Wand: 360–720 Azimute, Strahl bis 3 km, maximaler Höhenwinkel.
  Schrittweite wächst mit Distanz; Erdkrümmung+Refraktion
  (Absenkung ≈ d²/(2R)·(1−k), k≈0,13).
- Speicherung z. B. Int16 in 0,1°-Einheiten → ~1 KB pro Wand.

### Besonnung (Web-App)
Wand besonnt, wenn
1. Sonnenhöhe (mit Refraktion) > Horizontwinkel(Sonnenazimut), und
2. Sonnenvektor · Wandnormale > 0; Einfallswinkel → Streiflicht/volle Sonne.
Sonnenstunden: 1–5-min-Schritte. SunCalc-Fehler ≈ 0,1° → < 1–2 min.
Zeitzone Europe/Berlin inkl. Sommerzeit.

## Bekannte Grenzen
- **Bäume/Gebäude (Variante C, 2026-12-12):** DOM20 (belaubt, Mai/Juni 2025) ab 25 m vor der Wand
  undurchsichtig (z. B. Wald am Gegenhang); Kronendach näher an der Wand nur als „gefilterte Sonne“
  ausgewiesen, nicht in den Sonnenstunden. Grund: vor den meisten Wänden steht geschlossenes
  Kronendach (~23 m, DOM ≈ LiDAR-DSM ±1 m) – undurchsichtig gerechnet hätten 74 % der Felsen am
  21.3. < 1 h Sonne. Mit C: Median 21.3. Gelände 4,6 h / Wald 2,7 h, 21.6. 6,9 / 5,2 h, 12.12.
  2,3 / 0,3 h. Weihersmühler Wand Dez.: Gelände 4,7 h → Wald 0,4 h (Mitte), passt zur Beobachtung
  des Nutzers. Grenze 25 m willkürlich; Bäume > 300 m fehlen (Fernbereich nur DGM5).
- Fernhorizont > 3–5 km ignoriert (wirkt nur Minuten bei Auf-/Untergang).
- Felsdaten stammen aus DAV Felsinfo (Koordinaten; Sperrflag dort veraltet, nicht mehr genutzt) →
  Nutzungsrechte klären. Sperrungen: IG Klettern (Stand siehe `closures.json`); Teilsperrung per
  Schlüsselwörtern erkannt, flexible Sperrungen mit vorzeitiger Freigabe: voller Zeitraum geschätzt
  (Beginn 01.01. → 31.07., sonst 30.06.).

## Phasenplan
0. ✅ Setup: git init, `.gitignore`, Python (System).
1. ✅ Kachelliste + Download: alle 2269 Kacheln (5,9 GB) in `dgm/`, geprüft 2026-12-12.
   Mosaik als VRT: `data/dgm1.vrt` (neu erzeugen: `cd data && gdalbuildvrt dgm1.vrt ../dgm/*.tif`).
2. ⏳ Wand-Erkennung – Prototyp fertig. Feinschliff später, nachdem Nutzer Punkte/Referenzen
   in QGIS geprüft hat.
3+. Web-App (Plan vom 2026-12-12, siehe unten): ✅ W1 → ✅ W2 → W3.

**Entscheidung 2026-12-12:** Aufwändige Berechnungen (Horizonte, Wandbesonnung) vorerst
**nur für Felsen mit Konfidenz `hoch`** (493). Übrige Felsen erscheinen als Pin, aber ohne
Besonnungsauswertung, bis der Nutzer sie manuell geprüft hat.

**Korrekturen durch Nutzer** gehören in `data/reference_walls.gpkg` (Eingabe), nie in
`data/walls.gpkg` (wird bei jedem Lauf neu erzeugt).

## Web-App-Plan (Entwurf 2026-12-12, Abstimmung offen)

Funktionen (Wunsch Nutzer):
- Karte mit Pins aller Felsen.
- Datum (beliebiger Tag) + Zeit-Slider → **Geländeschatten als Overlay** im Tagesverlauf,
  ähnlich shademap.app.
- Klick auf Fels → Popup im Dashboard-Stil: Polardiagramm Ausrichtung × Steilheit
  (wie `data/qa_dooser_wand.png`), Sonnenstunden, % besonnte Wandfläche über den Tag,
  Vergleich ausgewählter Tage.

Stufen:
- **W1 Grundgerüst:** Vite + Leaflet, Basiskarte, Pins (813, Stil nach Konfidenz/Sperrung),
  Datum + Zeit-Slider (+ Abspielen), Sonnenstand (SunCalc), Sonnenrichtung auf der Karte,
  Popup mit Polardiagramm. Daten: `web/public/data/crags.json` aus `walls_crags.csv`.
- **W2 Wandbesonnung (Pipeline Phase 3):** Horizontprofil je Segment (nur `hoch`):
  Nahbereich ≤ ~300 m aus 1 m DGM je Segment, Fernbereich bis 3 km aus 5/25 m je Fels
  gemeinsam. Pro Fels Detail-JSON (lazy beim Popup), dazu kompakter Index für die Pins
  (Pin-Farbe = % Wand sonnig zur Slider-Zeit). Popup: Tageskurve % besonnt, Sonnenstunden,
  Vergleich gewählter Tag / 21.3. / 21.6. / 21.12., evtl. Jahresverlauf.
- **W3 Schatten-Overlay:** DGM als Terrain-RGB-Kacheln (EPSG:3857, z ~10–16) aus der
  Pipeline; WebGL-Layer, der pro Pixel Richtung Sonne durchs Gelände läuft (Raymarching,
  Schrittweite wächst mit Distanz, gröbere Zoomstufe für die Ferne). Speicherbedarf
  Kacheln ~1–2 GB → für späteres Hosting evtl. PMTiles (eine Datei, HTTP-Range).

## LiDAR-Plan (vom Nutzer bestätigt 2026-12-12, ✅ umgesetzt)
Ziel: Wand-Erkennung auf **Felsoberflächen-Raster 0,5 m** aus LiDAR statt DGM1.
- L1 Download: `data/tiles_lidar.txt` (Radius 200 m um CSV-Punkte, 533 Kacheln, ~140 GB) →
  `python3 pipeline/download_dgm.py data/tiles_lidar.txt --source laser` → `lidar/`. LAZ **behalten**.
- L2 Raster je Kachel (Node, laz-perf): Boden (max Kl. 2), Felsoberfläche (Boden + Kl.-20-Einzelrück-
  strahlungen ohne Vegetation), Zähler Einzel/Mehrfach, Gebäudemaske (Kl. 6) → `data/lidar_raster/` + VRT.
- L3 Störungen: Gebäudepuffer, Mindesthöhe/-fläche gegen Mauern, Vegetationsfilter; Kalibrierung an Testfelsen.
- L4 `walls.py` auf Felsoberfläche (DGM1-Fallback ohne LiDAR); Wandhöhe = Felsoberkante − Boden am Fuß;
  Konfidenz mit LiDAR-Felsnachweis.
- L5 Horizonte: Nahbereich aus Felsoberfläche (Türme werfen Schatten), Fern weiter DGM5.
- L6 Bewertung (43 Referenzen + 5 Testfelsen), Horizonte für alle Konfidenzen, Web-Export, Commit.
Entscheidungen: Radius 150 m genügt; Überhänge nicht berücksichtigt (Wände senkrecht);
`reference_walls.gpkg` bleibt maßgebliche Eingabe.

Ergebnis L6 (2026-12-12): 533 LAZ (~140 GB) geladen und gerastert (`data/lidar_raster`, ~12 GB).
`walls.py`: 813 Felsen in 150 s, 28.348 Segmente, Quelle LiDAR 808 / DGM1 5; Konfidenz hoch 530 /
mittel 188 / niedrig 86 / kein Fels 9 (DGM: 493/213/90/17). Referenz 33/43 ok, Median-Fehler 16°
(DGM 32/43, 17°). Weiter falsch: Schlossberg-/Schlosszwergwand (NO statt WSW), Klagemauer,
Breitenberg Südwand, Ruine Leienfels, Erinnerungswand; neu > 30° daneben: Weidener Wand,
Untere Gößweinsteiner Wände, Spieser Wand, Geckofels. Horizonte jetzt für alle Konfidenzen
(776 Felsen); Web-Daten 20,7 MB.

## Vergleich DAV ↔ frankenjura.com (2026-12-19, `data/fj/compare.md`)
fj: 1311 Felsen, 32.601 Segmente, alle LiDAR; Konfidenz hoch 934 / mittel 246 / niedrig 120 / kein Fels 11;
Horizonte 1252 Felsen; Web-Daten 48 MB (lokal). 46 LAZ-Kacheln nachgeladen (+1 vom NAS
`Projects/2026_FrankenjuraFelsen/raw/laz`, dort nur 26 Kacheln), DGM/DOM ergänzt (dom1: 875, LiDAR: 580 Kacheln).
Paarung 1142 fj → 718 DAV (Name/Lage), Koordinaten Median 37 m auseinander (90 % ≤ 107 m).
Hauptausrichtung: Median-Differenz 11°, > 45° bei 23 %; stark abstandsabhängig (< 20 m: 12 %,
50–100 m: 33 %, > 100 m: 49 %). Gegen fj-Ausrichtungsangabe (±45°): fj 68 %, DAV 67 %. Gegen Nutzer-
Referenzen (±30°): DAV 85 %, fj 66 % (Referenzen gelten ganzen Felsen und Punkte wurden für DAV
verschoben → begünstigt DAV; fj-Punkte oft einzelne Sektoren/Seiten von Türmen). Sonne 21.3. (Wald):
|Δ| ≥ 1 h bei 14 %, ≥ 2 h bei 6 %. Sperrungen für fj noch offen (IG-Seite lieferte HTTP 500).

## Roadmap (vom Nutzer festgehalten)
- **Variante B – durchlässiges Kronendach (später, mit Fotos):** Kronenvolumen je 1-m-Zelle
  (Oberkante DOM20/LiDAR-DSM, Kronenansatz aus LiDAR-Höhenverteilung bzw. ~45 % der Höhe),
  Beer-Lambert T = exp(−μ·L) entlang des Sonnenstrahls; μ kahl aus LiDAR-Lückenanteil (Feb. 2025,
  Rasterung um Bänder „Pulse gesamt“ + Kronenansatz erweitern), μ belaubt geschätzt (~0,2–0,3 /m)
  und **mit Hemisphären-Fotos am Wandfuß geeicht** (8–10 Felsen in verschiedenen Beständen, Juni/Juli
  + gleiche Stellen im März; Fels, Position, Datum notieren); Laub-/Nadelbaum aus LiDAR, Phänologie
  (Austrieb ~20.4.–10.5., Laubfall ~20.10.–10.11.). Speichern: optische Dicken τ_kahl/τ_Laub je
  Segment/Stufe als Tabelle Azimut × Sonnenhöhe (~4–5 KB/Segment → Segmente zu Wandabschnitten
  zusammenfassen); App rechnet T(Tag). Ersetzt dann den 25-m-Schnitt von Variante C.

## TODO (vom Nutzer festgehalten)
- **Felserkennung deutlich verbessern** (Wand-Erkennung `pipeline/walls.py`; Schwachstellen
  siehe "Stand Phase-2-Prototyp"). Danach Horizonte auch für mittel/niedrig rechnen.

## Veröffentlichung
- GitHub: `lukas-nietsch/SonnenFels` (öffentlich, **SHA-256-Objektformat** – lokales Repo
  muss ebenfalls SHA-256 sein). Web-Daten (`web/public/data`) sind im Repo, damit Pages baut.
- GitHub Pages über `.github/workflows/pages.yml` (Build in `web/`, Vite `base: './'`).
  Pages-Quelle muss in den Repo-Einstellungen auf "GitHub Actions" stehen.

## Offene Fragen## Offene Fragen
- [x] Offline-Horizontberechnung statt Browser → bestätigt.
- [x] Download-Umfang → 3-km-Radius.
- [x] Download-Quelle → bayernwolke (siehe oben).
- [x] Referenzfelsen → 43 vom Nutzer eingetragen (2026-12-12), viele Punkte an die Wand verschoben.
- [ ] Schlossberg-/Schlosszwergwand, Klagemauer, Breitenberg Südwand: Referenz oder Erkennung falsch?
- [ ] Segment-Darstellung für die Web-App: Segmente direkt, oder zu größeren Wandabschnitten zusammenfassen?
- [x] Node installiert; Plan W1–W3 bestätigt; Basiskarte OpenTopoMap + Umschalter.
- [ ] Hosting-Ziel (nur lokal / öffentlich) – relevant für 1–2 GB Terrain-Kacheln.

## Konventionen
- Sprache mit Nutzer: Deutsch.
- Kein Code ohne abgestimmten Plan.
