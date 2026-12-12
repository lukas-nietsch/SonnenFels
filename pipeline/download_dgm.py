#!/usr/bin/env python3
"""Lädt DGM1-Kacheln (Bayern OpenData, LDBV) aus einer Kachelliste herunter.

- Quelle: https://download1.bayernwolke.de/a/dgm/dgm1/<X_Y>.tif
- Fortsetzbar: vollständige Dateien (Größe == Content-Length) werden übersprungen.
- Schreibt erst nach <name>.tif.part und benennt nach erfolgreicher Prüfung um.
- Fehlende Kacheln (HTTP 404, z. B. außerhalb Bayerns) werden protokolliert.

Aufruf:
    python3 pipeline/download_dgm.py data/tiles_3km.txt [--out dgm] [--workers 4] [--limit N]
    python3 pipeline/download_dgm.py data/tiles_3km.txt --check   # nur prüfen, nichts laden
"""
import argparse
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE_URL = "https://download1.bayernwolke.de/a/dgm/dgm1/{}.tif"
USER_AGENT = "sonnenFels-dgm-downloader/0.1"
TIFF_MAGIC = (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")


def remote_size(url):
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return int(r.headers["Content-Length"])


def fetch(tile, out_dir, check_only=False, retries=3):
    """Gibt (tile, status, bytes) zurück. status: ok | skip | missing | incomplete | error:<msg>"""
    url = BASE_URL.format(tile)
    dest = out_dir / f"{tile}.tif"
    for attempt in range(1, retries + 1):
        try:
            size = remote_size(url)
            if dest.exists() and dest.stat().st_size == size:
                return tile, "skip", 0
            if check_only:
                return tile, "incomplete" if dest.exists() else "missing_local", 0
            part = dest.with_suffix(".tif.part")
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
                while chunk := r.read(1 << 20):
                    f.write(chunk)
            got = part.stat().st_size
            with open(part, "rb") as f:
                magic = f.read(4)
            if got != size or magic not in TIFF_MAGIC:
                part.unlink(missing_ok=True)
                raise IOError(f"unvollständig/kein TIFF ({got}/{size} Bytes)")
            part.replace(dest)
            return tile, "ok", got
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return tile, "missing", 0
            err = f"HTTP {e.code}"
        except Exception as e:  # Netzwerkfehler, Timeouts, ...
            err = str(e)
        time.sleep(2 * attempt)
    return tile, f"error:{err}", 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tile_list", type=Path)
    ap.add_argument("--out", type=Path, default=ROOT / "dgm")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--limit", type=int, default=None, help="nur die ersten N Kacheln (Test)")
    ap.add_argument("--check", action="store_true", help="nur Vollständigkeit prüfen")
    args = ap.parse_args()

    tiles = [t.strip() for t in args.tile_list.read_text().split() if t.strip()]
    if args.limit:
        tiles = tiles[: args.limit]
    args.out.mkdir(parents=True, exist_ok=True)

    counts, failed, missing, total_bytes = {}, [], [], 0
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(fetch, t, args.out, args.check) for t in tiles]
        for n, fut in enumerate(as_completed(futures), 1):
            tile, status, nbytes = fut.result()
            key = status.split(":")[0]
            counts[key] = counts.get(key, 0) + 1
            total_bytes += nbytes
            if key == "error":
                failed.append(f"{tile}\t{status}")
            elif key == "missing":
                missing.append(tile)
            if n % 50 == 0 or n == len(tiles):
                mb = total_bytes / 1e6
                rate = mb / max(time.time() - t0, 1e-6)
                print(f"[{n}/{len(tiles)}] {counts}  {mb:.0f} MB, {rate:.1f} MB/s", flush=True)

    log_dir = ROOT / "data"
    if missing:
        (log_dir / "tiles_missing_remote.txt").write_text("\n".join(sorted(missing)) + "\n")
        print(f"{len(missing)} Kacheln existieren nicht auf dem Server -> data/tiles_missing_remote.txt")
    if failed:
        (log_dir / "tiles_failed.txt").write_text("\n".join(sorted(failed)) + "\n")
        print(f"{len(failed)} Fehler -> data/tiles_failed.txt (erneut starten zum Nachladen)")
        sys.exit(1)


if __name__ == "__main__":
    main()
