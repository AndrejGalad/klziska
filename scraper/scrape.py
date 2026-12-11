#!/usr/bin/env python3
"""Stiahne termíny hokejka+puk / verejné korčuľovanie a zapíše data.json."""
import json, re, sys, datetime as dt
from zoneinfo import ZoneInfo
import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "klziska-scraper/1.0 (osobny projekt)"}
TZ = ZoneInfo("Europe/Bratislava")
OUT = "data.json"

# ba24 nadpis (H2) -> kľúč klziska
RINK_BY_H2 = [
    ("Draždiak", "dra"), ("Zimný štadión Petržalka", "pet"), ("Dzurillu", "ruz"),
    ("Nepelu", "nep"), ("Harmincova", "har"), ("Lamač", "lam"),
]
# kľúč registrácie (REG v index.html)
G_H = {"dra": "drah", "pet": "pet", "lam": "lam", "pez": "pez", "mal": "malh"}
G_V = {"dra": "drav", "pet": "pet", "lam": "lam", "pez": "pez", "ruz": "ruz", "nep": "nep", "har": "har", "mal": "malv"}
SRC = {"dra": "dra", "pez": "pez", "ruz": "ruz", "mal": "mal"}  # kľúč do SRC v index.html (ostatné = ba24)


def clean(s):
    return re.sub(r"\s+", " ", s.replace("­", "")).strip()


def norm_time(t):
    t = clean(t).replace("–", "-").replace("—", "-")
    m = re.findall(r"\d{1,2}:\d{2}", t)
    if len(m) >= 2:
        return f"{m[0].zfill(5)} – {m[1].zfill(5)}"
    if len(m) == 1:
        return m[0].zfill(5)
    return None


def iso(d):
    m = re.match(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", clean(d))
    return f"{m[3]}-{int(m[2]):02d}-{int(m[1]):02d}" if m else None


def slot(d, t, r, kind):
    g = (G_H if kind == "h" else G_V).get(r)
    x = {"d": d, "t": t, "r": r, "g": g}
    if r in SRC:
        x["s"] = SRC[r]
    if r == "dra" and kind == "v":
        x["ms"] = 1
    return x


def scrape_ba24():
    html = requests.get("https://ba24.sk/korculovanie/", headers=UA, timeout=30).text
    soup = BeautifulSoup(html, "html.parser")
    root = soup.select_one(".entry-content") or soup
    rink, kind, h, v = None, None, [], []
    for e in root.find_all(["h2", "p", "table"]):
        txt = clean(e.get_text())
        if e.name == "h2":
            rink, kind = next((k for n, k in RINK_BY_H2 if n.lower() in txt.lower()), None), None
        elif e.name == "p" and len(txt) < 80:
            low = txt.lower()
            if "hokejk" in low or "puk" in low:
                kind = "h"
            elif "korčuľovanie" in low and "pravidlá" not in low:
                kind = "v"
        elif e.name == "table" and rink and kind:
            rows = e.find_all("tr")
            if not rows or "Deň" not in clean(rows[0].get_text()):
                continue
            for tr in rows[1:]:
                c = [clean(td.get_text()) for td in tr.find_all(["td", "th"])]
                if len(c) < 3:
                    continue
                d, t = iso(c[1]), norm_time(c[2])
                if d and t:
                    (h if kind == "h" else v).append(slot(d, t, rink, kind))
    return h, v


def scrape_pezinok():
    j = requests.get("https://www.arenapezinok.sk/frontend/public-skating", headers=UA, timeout=30).json()
    h, v = [], []
    for e in j["data"]:
        d, t = iso(e["date"]), norm_time(f'{e["startTime"]}-{e["endTime"]}')
        if not (d and t) or not e.get("public", True):
            continue
        low = e["text"].lower()
        if "hokejk" in low or "puk" in low:
            h.append(slot(d, t, "pez", "h"))
        elif "korč" in low or "korc" in low:
            v.append(slot(d, t, "pez", "v"))
    return h, v


MONTHS = {"január": 1, "február": 2, "marec": 3, "apríl": 4, "máj": 5, "jún": 6, "júl": 7,
          "august": 8, "september": 9, "október": 10, "november": 11, "december": 12}
MAL_RE = re.compile(r"(?:PONDELOK|UTOROK|STREDA|ŠTVRTOK|PIATOK|SOBOTA|NEDEĽA)\s*\((\d{1,2}:\d{2})\)\s*[,\-–]\s*"
                    r"(\d{1,2})\.\s*(\w+)\s+(\d{4})(?:\s*\((\d+)\))?", re.I)


def scrape_malacky():
    """Aréna Malacky: termíny sú v rozbaľovacom zozname produktu (vstupenky online).
    Pri hokejke je v zátvorke počet voľných vstupeniek, pri verejnom je to len čas."""
    h, v = [], []
    for url, kind in (("https://arenamalacky.sk/produkt/verejne-korculovanie-s-hokejkou/", "h"),
                      ("https://arenamalacky.sk/produkt/verejne-korculovanie-2/", "v")):
        soup = BeautifulSoup(requests.get(url, headers=UA, timeout=30).text, "html.parser")
        for o in soup.find_all("option"):
            m = MAL_RE.search(clean(o.get_text()))
            if not m or m[3].lower() not in MONTHS:
                continue
            d = f"{m[4]}-{MONTHS[m[3].lower()]:02d}-{int(m[2]):02d}"
            x = slot(d, m[1].zfill(5), "mal", kind)
            if kind == "h" and m[5]:
                x["free"] = f"{m[5]} voľných"
            (h if kind == "h" else v).append(x)
    return h, v


def main():
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {"h": [], "v": []}
    today = dt.datetime.now(TZ).date().isoformat()
    result, problems = {"h": [], "v": []}, []
    sources = (("ba24.sk", scrape_ba24, {"dra", "pet", "lam", "ruz", "nep", "har"}),
               ("arenapezinok.sk", scrape_pezinok, {"pez"}),
               ("arenamalacky.sk", scrape_malacky, {"mal"}))
    for name, fn, rinks in sources:
        try:
            h, v = fn()
            if not (h or v):
                raise ValueError("prázdny výsledok")
            result["h"] += h
            result["v"] += v
        except Exception as ex:  # zdroj spadol -> ponechaj staré dáta jeho klzísk
            problems.append(f"{name}: {ex}")
            for k in ("h", "v"):
                result[k] += [x for x in old.get(k, []) if x["r"] in rinks and x["d"] >= today]
    if len(problems) == len(sources):
        print("Všetky zdroje zlyhali:", problems, file=sys.stderr)
        sys.exit(1)
    for k in ("h", "v"):
        seen, out = set(), []
        for x in sorted(result[k], key=lambda x: (x["d"], x["t"], x["r"])):
            key = (x["d"], x["t"], x["r"])
            if key not in seen and x["d"] >= today:
                seen.add(key)
                out.append(x)
        result[k] = out
    result["app"] = old.get("app", 2)  # verzia stránky, ktorú dáta potrebujú
    result["updated"] = dt.datetime.now(TZ).isoformat(timespec="minutes")
    result["problems"] = problems
    json.dump(result, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"h={len(result['h'])} v={len(result['v'])} problems={problems}")


if __name__ == "__main__":
    main()
