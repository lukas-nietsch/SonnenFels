#!/usr/bin/env python3
"""Felssperrungen der IG Klettern (https://ig-klettern.org/naturschutz/aktuelle-sperrungen/)
→ web/public/data/closures.json (je Fels-ID eine Liste von Sperrungen).

Die Seite listet je Gebiet Einträge mit Zeitraum („vom JJJJ-MM-TT bis JJJJ-MM-TT“), Felsname, Grund
(Vogel-/Fledermaus-/Pflanzenschutz …), Art (fest | flexibel | temporär), Beschreibung und ggf.
„Vorzeitige Freigabe“. Nur der Abschnitt „Frankenjura“ wird ausgewertet.

Regeln (vom Nutzer festgelegt 2026-12-13):
  - fest:      gilt jedes Jahr zum selben Zeitraum (Tag/Monat).
  - flexibel:  wird jedes Jahr zum vollen Zeitraum angesetzt, kann vorzeitig freigegeben werden.
               Bei „Vorzeitige Freigabe“ ist das angegebene Ende das Freigabedatum; der volle Zeitraum
               wird dann geschätzt (Beginn 01.01. → Ende 31.07., sonst 30.06.).
  - temporär:  gilt nur im angegebenen Zeitraum (ohne Ende: bis auf Weiteres).
  - Teilsperrung: Beschreibung oder Name nennen Routen/Sektoren/Wandteile (Schlüsselwörter), sofern
               nicht ausdrücklich „komplett/vollständig/gesamt“.

Zuordnung IG-Name → Fels-ID der DAV-Felsliste: normalisierter Name (exakt, Teilstring, Ähnlichkeit),
Sammeleinträge („A, B und C“) werden aufgeteilt. Korrekturen in data/closures_overrides.csv
(`ig_name;crag_ids` – IDs mit Komma, `-` = kein Fels der Liste; `partial` optional 0/1).

Aufruf: python3 pipeline/closures.py [--html datei] [--report]
"""
import argparse
import csv
import datetime as dt
import difflib
import html as htmllib
import json
import re
import unicodedata
import urllib.request

from common import DATA, DATASET, OUT as DATA_OUT, ROOT, WEB_DATA, load_crags

URL = "https://ig-klettern.org/naturschutz/aktuelle-sperrungen/"
OUT = WEB_DATA / "closures.json"
OVERRIDES = DATA_OUT / "closures_overrides.csv"
USER_AGENT = "sonnenFels-closures/0.1 (+https://github.com/lukas-nietsch/SonnenFels)"

PARTIAL_WORDS = re.compile(r"\b(route|routen|sektor|sektoren|teil|wandteil|bereich|höhle|links|linke|linker|"
                           r"rechts|rechte|rechter|obere|oberer|unterer|innen|nordseite|südseite|ostseite|"
                           r"westseite|ab|nebenfels|nebenmassiv)\b", re.I)
FULL_WORDS = re.compile(r"\b(komplett|vollständig|gesamte?|ganze?|kompletter)\b", re.I)


def norm(s):
    s = s.lower().replace("ß", "ss")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = re.sub(r"\b(ged\.?|gedachtniswand)\b", "gedenkwand", s)
    s = s.replace("gedachtnis", "gedenk").replace("theather", "theater")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def text(fragment):
    fragment = re.sub(r"<br\s*/?>", "\n", fragment)
    return htmllib.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def parse(page):
    """→ Liste von Einträgen des Abschnitts Frankenjura."""
    # Abschnitte: <h…>Frankenjura</h…> … nächstes Gebiet (Bayerischer Jura)
    start = page.find("closure-list")
    sections = re.split(r"Sperrungen gesamt:", page[start:])
    page = sections[0]  # erster Block = Frankenjura
    out, area = [], None
    for li in re.findall(r"<li[^>]*>(.*?)</li>", page, re.S):
        if "closure-header" in li:
            area = text(li)
            continue
        m = re.search(r"vom\s+(\d{4}-\d{2}-\d{2})\s+bis\s*(\d{4}-\d{2}-\d{2})?", text(li))
        title = re.search(r'closure-title">(.*?)</div>', li, re.S)
        desc = re.search(r'closure-description">(.*?)</div>', li, re.S)
        if not m or not title:
            continue
        spans = re.findall(r"<span[^>]*>(.*?)</span>", title.group(1), re.S)
        name = text(spans[0]) if spans else text(title.group(1))
        info = text(spans[1]) if len(spans) > 1 else ""
        mk = re.match(r"^(.*?)\s*-\s*([^-]+?)\s*$", info)
        reason, kind = (mk.group(1), mk.group(2)) if mk else ("", info)
        d = text(desc.group(1)) if desc else ""
        released = "Vorzeitige Freigabe" in d
        note = "\n".join(x for x in d.split("\n") if x.strip() and "Vorzeitige Freigabe" not in x).strip()
        out.append({
            "area": area, "name": name, "from": m.group(1), "to": m.group(2),
            "reason": reason.replace("Sperrung wegen ", "").strip() or None, "kind": kind.strip() or "fest",
            "released": released, "note": note or None,
            "activeNow": "closure-active" in li,
        })
    return out


def split_names(name):
    """„Uhustein, Emporwand und Jörns Wand“ → Teile; Zusätze nach „ - “ (z. B. „Linker Teil“) bleiben."""
    base = re.sub(r"\s+-\s+.*$", "", name)
    parts = re.split(r",\s*|\s+und\s+|\s*/\s*|\s+\+\s+", base)
    return [p for p in (x.strip() for x in parts) if len(p) > 2]


def match(name, crags, by_norm):
    """→ Liste von Fels-IDs oder []."""
    n = norm(name)
    if n in by_norm:
        return by_norm[n]
    base = norm(re.sub(r"\s+-\s+.*$", "", name))
    if base in by_norm:
        return by_norm[base]
    ids = set()
    for part in split_names(name):
        p = norm(part)
        if p in by_norm:
            ids.update(by_norm[p])
            continue
        # Teilstring: „Freudenhaus“ ⊂ „Freudenhaus (Aalkorber Wände)“
        cand = [cid for k, v in by_norm.items() for cid in v
                if len(p) >= 6 and (re.search(rf"\b{re.escape(p)}\b", k) or re.search(rf"\b{re.escape(k)}\b", p))]
        if len(set(cand)) == 1:
            ids.update(cand)
            continue
        best = difflib.get_close_matches(p, by_norm.keys(), n=1, cutoff=0.88)
        if best:
            ids.update(by_norm[best[0]])
    return sorted(ids)


def is_partial(e):
    txt = f"{e['name']} {e['note'] or ''}"
    if FULL_WORDS.search(e["note"] or "") and not re.search(r"\b(route|routen|sektor)\b", e["note"] or "", re.I):
        return False
    return bool(PARTIAL_WORDS.search(txt))


def nominal_period(e):
    """(von MM-TT, bis MM-TT) des regulären Zeitraums."""
    f = e["from"][5:]
    if e["kind"] == "flexibel" and e["released"]:
        return f, "07-31" if f == "01-01" else "06-30"
    return f, (e["to"] or "")[5:] or None


def load_overrides():
    ov = {}
    if OVERRIDES.exists():
        with open(OVERRIDES, encoding="utf-8") as f:
            for r in csv.DictReader((line for line in f if not line.startswith("#")), delimiter=";"):
                ids = [] if r["crag_ids"].strip() == "-" else [int(x) for x in r["crag_ids"].split(",") if x.strip()]
                ov[r["ig_name"].strip()] = (ids, r.get("partial", "").strip())
    return ov


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--html", help="lokale Kopie der Seite statt Download")
    ap.add_argument("--report", action="store_true", help="Zuordnung ausführlich ausgeben")
    args = ap.parse_args()

    if args.html:
        page = open(args.html, encoding="utf-8").read()
    else:
        req = urllib.request.Request(URL, headers={"User-Agent": USER_AGENT})
        page = urllib.request.urlopen(req, timeout=60).read().decode("utf-8")
    entries = parse(page)

    crags = load_crags()
    by_norm = {}
    for cid, c in crags.items():
        by_norm.setdefault(norm(c["name"]), []).append(cid)
        # „Freudenhaus (Aalkorber Wände)“ auch unter beiden Teilen
        for part in re.split(r"\s*[()+]\s*", c["name"]):
            if len(part) > 3:
                by_norm.setdefault(norm(part), []).append(cid)
    by_norm = {k: sorted(set(v)) for k, v in by_norm.items()}
    overrides = load_overrides()

    result, unmatched = {}, []
    for e in entries:
        ov = overrides.get(e["name"])
        ids = ov[0] if ov else match(e["name"], crags, by_norm)
        partial = is_partial(e)
        if ov and ov[1] in ("0", "1"):
            partial = ov[1] == "1"
        f, t = nominal_period(e)
        rec = {
            "name": e["name"], "area": e["area"], "kind": e["kind"], "reason": e["reason"],
            "from": f, "to": t,                              # regulär, jedes Jahr (MM-TT)
            "year": int(e["from"][:4]), "listedFrom": e["from"], "listedTo": e["to"],
            "released": e["released"], "partial": partial, "note": e["note"],
        }
        if args.report:
            names = ", ".join(crags[i]["name"] for i in ids) or "—"
            print(f"{'OV ' if ov else '   '}{e['name'][:45]:45s} → {names[:60]:60s} {e['kind']:9s}"
                  f"{' teil' if partial else ''}{' frei' if e['released'] else ''}")
        if not ids:
            if not ov:
                unmatched.append(e)
            continue
        for cid in ids:
            result.setdefault(str(cid), []).append(rec)

    OUT.write_text(json.dumps({
        "source": URL, "fetched": dt.date.today().isoformat(), "closures": result,
    }, ensure_ascii=False, separators=(",", ":")))
    n = sum(len(v) for v in result.values())
    print(f"{len(entries)} Einträge (Frankenjura), {n} Zuordnungen zu {len(result)} Felsen, "
          f"{len(unmatched)} ohne Fels -> {OUT.relative_to(ROOT)}")
    if unmatched:
        print("Ohne Zuordnung (ggf. in data/closures_overrides.csv eintragen, `-` = nicht in der Liste):")
        for e in unmatched:
            print(f"  {e['area']}: {e['name']}")


if __name__ == "__main__":
    main()
