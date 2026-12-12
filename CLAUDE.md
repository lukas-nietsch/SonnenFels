# sonnenFels – Besonnung von Kletterfelsen (nördlicher Frankenjura)

> Status: **W1 + W2 fertig** 2026-12-12 (Karte, Zeitleiste, Dashboard mit Geländeschatten).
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
- `pipeline/make_reference_layer.py` – alle Felsen als `data/reference_walls.gpkg` (QGIS-editierbar)
  + `.csv` zum manuellen Eintragen der Referenz-Ausrichtungen (`wall`, `aspect`, `source`,
  `notes`; Türme: Punkt pro Wand duplizieren). Überschreibt GPKG nur mit `--force`.
  **Nach Bearbeitung durch Nutzer ist die GPKG die maßgebliche Referenz.**
- `pipeline/common.py` – Pfade, Felsdaten (`load_crags`: Position aus Referenz-GPKG falls
  verschoben), `DGM`-Fensterzugriff auf `data/dgm1.vrt`, `slope_aspect` (Horn; Exposition =
  Blickrichtung der Fläche, 0°=N, im Uhrzeigersinn), Himmelsrichtungs-Parser
  (`parse_aspect_field`: `S`, `200`, `SWW`, `N-W-SW`, `S, NW`).
- `pipeline/walls.py` – Phase 2 Wand-Erkennung (Parameter oben im Skript) →
  `data/walls.gpkg` (Layer `segments`, `normals` = 8-m-Pfeile, `crags`), `data/walls_crags.csv`
  (inkl. `hist36` = Flächen-Histogramm in 10°-Klassen). `--ids`, `--reference`, `--plot`
  (→ `data/qa/<id>.png`). Laufzeit alle Felsen ~30 s.
- `pipeline/eval_walls.py` – Abgleich mit Referenzen → Tabelle + `data/walls_eval.csv`.
- **VRT neu bauen (Pfade relativ zur VRT!):** `cd data && gdalbuildvrt dgm1.vrt ../dgm/*.tif`.
  Pipeline-Skripte von überall aufrufbar (`python3 pipeline/walls.py`).
- `pipeline/horizons.py` – Horizontprofil je Segment (nur Konfidenz `hoch`, `--all-confidence`
  für alle): Beobachter = Segment-Schwerpunkt + 2 m nach außen, Gelände + 1 m; 360 Azimute;
  Nah 3–300 m aus `dgm1.vrt`, Fern 300–3000 m aus `data/dgm5.tif` (5 m gemittelt, per
  gdalwarp erzeugt, Befehl im Docstring); Erdkrümmung + Refraktion. → `data/horizons.npz`
  (uint8, v/2 − 10 °). 493 Felsen / 24.131 Segmente in ~30 s (14 Prozesse).
  Plausibilität: Horizont vor der Wand Median 3,5°, hinter der Wand 47°.
- `pipeline/export_web.py` – `walls.gpkg` + `walls_crags.csv` + `horizons.npz` →
  `web/public/data/crags.json` (`{meta, crags}`; Felsen mit Horizont haben `sunRow`),
  `sun_table.bin` (je Fels 36 Höhen × 72 Azimute uint8 = besonnter Flächenanteil × 200, für
  Pin-Farben), Detail je Fels mit `h` (Base64-Horizont) je Segment. Ersetzt nur den Inhalt
  von `web/public/data` (Ordner nie löschen, sonst verliert der Vite-Server ihn).
  **Wird committet** (für GitHub Pages) – nach jedem Export mit committen.
  Alt: (Index, 813 Felsen) und `web/public/data/crags/<id>.json` (Detail: Segmente, `polar` =
  36 × 3 Flächen nach Ausrichtung × Steilheitsklasse 55/65/75°). Nicht im Repo, neu erzeugen.
- `web/` – Vite-App (Vanilla JS, Leaflet 1.9, SunCalc 2.x):
  `src/main.js` (Karte, Basiskarten, Pins, Zeitleiste, Sonnenstrahl, Segmentpfeile),
  `src/sun.js` (Berlin-Zeit unabhängig von Browser-TZ, Sonnenstand),
  `src/panel.js` (Dashboard: Sonnenstunden, Zeitfenster, Maximum, Tageskurve mit 21.3./21.6./21.12.,
  Jetzt-Balken Sonne/Geländeschatten/abgewandt, Polardiagramm, Horizont & Sonnenbahn,
  Jahresverlauf), `src/solar.js` (Segmentzustand, Tageskurve, Jahresreihe, `SunTable`,
  Farbskala), `src/charts.js` (SVG-Diagramme), `src/polar.js` (SVG-Polardiagramm),
  `src/style.css` (hell/dunkel, mobil: Panel als Bottom-Sheet).
  Start: `npm --prefix web run dev` bzw. Preview-Konfig `web` in `.claude/launch.json` (Port 5173).
- **SunCalc 2.x:** Grad statt Radiant, Azimut ab Nord im Uhrzeigersinn, Höhe bereits
  refraktionskorrigiert → keine eigene Refraktion nötig.
- **Definitionen W2:** Sonnenstunden = Σ (besonnter Flächenanteil · Δt), also Mittel über die
  Wandfläche; Zeitfenster = erste/letzte Zeit mit ≥ 10 % besonnt. Pins: Sonnenstand am
  Kartenmittelpunkt bzw. am gewählten Fels, Anteil aus `sun_table.bin` (bilinear).
- **Wandnormale:** Wände werden für die Besonnung als **senkrecht** angenommen
  (DGM-Neigung 55–85° ist Verschmierung); Sonne vor der Wand ⇔ |Az_Sonne − Exposition| < 90°.
- Basiskarten (geprüft): OpenTopoMap (Standard), OSM, basemap.de (BKG WMTS),
  Luftbild Bayern DOP40 (WMS `geoservices.bayern.de/od/wms/dop/v1/dop40`, Layer `by_dop40c`),
  Overlay Relief Bayern (WMS `.../dgm/v1/relief`, Layer `by_relief_schraeglicht`).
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
- **Bäume/Gebäude** fehlen im DGM → Ergebnis = "Gelände-Sonne". Viele Felsen
  stehen im Wald. Später evtl. DOM oder Laub-/Saisonfaktor.
- Fernhorizont > 3–5 km ignoriert (wirkt nur Minuten bei Auf-/Untergang).
- Felsdaten stammen vermutlich aus einer externen Datenbank → vor öffentlicher
  Veröffentlichung Nutzungsrechte klären.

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
