#!/usr/bin/env python3
"""Tier A audio: LibriVox recordings, matched to works and chapters.

For each work in library/*.yaml with a `librivox:` block:
  1. fetch the LibriVox record (API, cached in cache/librivox/)
  2. CHECK the translator LibriVox lists == our translator (a recording of a different
     translation would not match the text) — mismatch = skipped and reported
  3. read the rights statement on the Internet Archive item that hosts the MP3s
  4. map each recording section to the cards it covers:
       books    : "Chapter 4" / "Book IV"  -> cards whose part is "Book IV"
       numrange : "Aphorisms 22 - 40"      -> cards with section numbers 22..40
       parts    : explicit list in the yaml
       fraction : spread over the text by running time (approximate, marked as such)
Writes app/data/audio/librivox.json.

    python pipeline/librivox.py
    python pipeline/librivox.py --search "Discourses" "Epictetus"   # find candidate ids
"""
from __future__ import annotations
import json, re, sys, time
from pathlib import Path
import requests, yaml

sys.path.insert(0, str(Path(__file__).parent))
from build import load_works  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "librivox"
OUT = ROOT / "app" / "data" / "audio" / "librivox.json"
UA = {"User-Agent": "personal-reader-pipeline/0.1 (single-user, cached)"}
ROMAN = [(1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"), (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I")]


def to_roman(n: int) -> str:
    out = ""
    for v, s in ROMAN:
        while n >= v:
            out += s; n -= v
    return out


def from_roman(s: str) -> int | None:
    s = s.upper().strip()
    if s.isdigit():
        return int(s)
    vals = {"I": 1, "V": 5, "X": 10, "L": 50, "C": 100, "D": 500, "M": 1000}
    if not s or any(c not in vals for c in s):
        return None
    total = 0
    for a, b in zip(s, s[1:] + " "):
        total += -vals[a] if b != " " and vals[a] < vals[b] else vals[a]
    return total


def cached_json(name: str, url: str, params: dict | None = None) -> dict:
    f = CACHE / name
    if f.exists():
        return json.loads(f.read_text())
    CACHE.mkdir(parents=True, exist_ok=True)
    r = requests.get(url, params=params, headers=UA, timeout=90)
    r.raise_for_status()
    f.write_text(r.text)
    time.sleep(1.5)
    return r.json()


def book(lv_id: int) -> dict:
    return cached_json(f"book_{lv_id}.json", "https://librivox.org/api/feed/audiobooks/",
                       {"id": lv_id, "format": "json", "extended": 1})["books"][0]


def ia_rights(listen_url: str) -> dict:
    m = re.search(r"archive\.org/download/([^/]+)/", listen_url)
    if not m:
        return {"statement": "unknown", "license_url": ""}
    ident = m.group(1)
    md = cached_json(f"ia_{ident}.json", f"https://archive.org/metadata/{ident}").get("metadata", {})
    lic = md.get("licenseurl", "")
    stmt = md.get("rights") or ("Public Domain Mark / CC0 on archive.org" if "publicdomain" in lic else "")
    coll = md.get("collection") or []
    if not stmt and "librivoxaudio" in coll:
        stmt = ("No license field on the archive.org item; it is in the official LibriVox collection, and LibriVox "
                "dedicates all its recordings to the public domain (librivox.org/pages/public-domain).")
    return {"ia_item": ident, "license_url": lic, "statement": re.sub("<[^>]+>", "", stmt)[:300]}


def fmt_time(sec) -> str:
    sec = int(sec or 0)
    return f"{sec // 3600}:{sec % 3600 // 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


def surname(name: str) -> str:
    return name.strip().split()[-1].lower() if name.strip() else ""


def card_range(cards: list[dict], pred) -> list[int] | None:
    idx = [i for i, c in enumerate(cards) if pred(c)]
    return [idx[0], idx[-1]] if idx else None


def map_sections(cfg: dict, secs: list[dict], cards: list[dict], text: dict) -> list[dict]:
    """Every mapping ends as {"cards": [first, last]} (0-based card indexes) so the app
    only has to check a number range. `read` = text section to open for "Read along"."""
    kind = cfg.get("map", "fraction")
    skip = [re.compile(p, re.I) for p in cfg.get("skip", [])]
    is_skip = lambda s: any(p.search(s["title"]) for p in skip)
    usable = [s for s in secs if not is_skip(s)]
    parts_in_order = list(dict.fromkeys(c["part"] for c in cards))
    num = lambda c: from_roman(c["section"] or "")
    assigned: dict[int, dict] = {}

    if kind == "books":
        for s in usable:
            m = re.search(r"(?:chapter|book)\s+([0-9]+|[IVXLC]+)\b", s["title"], re.I)
            if m:
                part = cfg.get("part_label", "Book {}").format(to_roman(from_roman(m.group(1))))
                assigned[id(s)] = {"range": card_range(cards, lambda c: c["part"] == part)}
    elif kind == "ordered":                       # k-th recording part = k-th part of the text
        for s, part in zip(usable, parts_in_order):
            assigned[id(s)] = {"range": card_range(cards, lambda c, part=part: c["part"] == part), "part": part}
    elif kind == "numrange":
        extra = cfg.get("parts_for_range", {})
        for s in usable:
            m = re.search(r"(\d+)\s*[-–]\s*(\d+)", s["title"])
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                xp = extra.get(f"{a}-{b}", [])
                assigned[id(s)] = {"range": card_range(cards, lambda c: c["part"] in xp or (
                    not re.search("appendix", c["part"], re.I) and num(c) is not None and a <= num(c) <= b))}
    elif kind == "numbered_in_part":              # "XIV" inside one part (e.g. Of the Shortness of Life)
        for s in usable:
            n = from_roman(s["title"].strip().split()[0].rstrip("."))
            if n:
                assigned[id(s)] = {"range": card_range(cards, lambda c, n=n: c["part"] == cfg["part"] and num(c) == n)}
    elif kind == "part_split":                    # "Book 1, Part 3": split that book's cards by running time
        rx = re.compile(cfg["title_regex"], re.I)
        groups: dict[str, list[dict]] = {}
        for s in usable:
            m = rx.search(s["title"])
            if m:
                key = m.group("part")
                part = cfg.get("part_label", "{}").format(to_roman(from_roman(key)) if cfg.get("roman") else str(int(key)) if key.isdigit() else key)
                groups.setdefault(part, []).append(s)
        for part, ss in groups.items():
            idx = [i for i, c in enumerate(cards) if c["part"] == part or c["part"].startswith((part + ":", part + " ·"))]
            if not idx:
                continue
            tot = sum(int(x.get("playtime") or 1) for x in ss); run = 0
            for x in ss:
                pt = int(x.get("playtime") or 1)
                a = idx[0] + int(run / tot * len(idx)); run += pt
                b = idx[0] + max(int(run / tot * len(idx)) - 1, int((run - pt) / tot * len(idx)))
                assigned[id(x)] = {"range": [a, min(b, idx[-1])], "approx": True}
    elif kind == "fraction":
        tot = sum(int(x.get("playtime") or 1) for x in usable); run = 0
        for x in usable:
            pt = int(x.get("playtime") or 1)
            a = int(run / tot * len(cards)); run += pt
            b = max(a, int(run / tot * len(cards)) - 1)
            assigned[id(x)] = {"range": [a, min(b, len(cards) - 1)], "approx": True}

    out = []
    for s in secs:
        item = {"title": s["title"].strip(), "url": s["listen_url"].replace("http://", "https://"),
                "duration": fmt_time(s.get("playtime")), "reader": ", ".join(r.get("display_name", "") for r in s.get("readers", []))}
        if is_skip(s):
            item["note"] = "not part of the text in this library (e.g. an introduction)"
        a = assigned.get(id(s))
        if a and a.get("range"):
            r = a["range"]
            item["match"] = {"cards": r}
            item["read"] = cards[r[0]]["sec"]; item["read_p"] = cards[r[0]]["p"][0]
            if a.get("approx"):
                item["approx"] = True
        out.append(item)
    unmatched = sum(1 for s in usable if not (assigned.get(id(s)) or {}).get("range"))
    if unmatched:
        print(f"     {unmatched} recording part(s) could not be matched to text")
    return out


def main():
    works = {w["id"]: w for w in load_works()}
    result, problems = {"works": {}, "generated": time.strftime("%Y-%m-%d")}, []
    for wid, w in works.items():
        cfgs = w.get("librivox")
        if not cfgs:
            continue
        cfgs = cfgs if isinstance(cfgs, list) else [cfgs]     # a work may be split over several recordings
        cards_f = ROOT / "app" / "data" / "cards" / f"{wid}.json"
        if not cards_f.exists():
            problems.append(f"{wid}: build cards first"); continue
        cards = json.loads(cards_f.read_text())
        cards = cards["cards"] if isinstance(cards, dict) else cards
        text = json.loads((ROOT / "app" / "data" / "texts" / f"{wid}.json").read_text())
        entry = None
        for cfg in cfgs:
            b = book(cfg["id"])
            lv_tr = [f"{t['first_name'].strip()} {t['last_name'].strip()}" for t in b.get("translators", [])]
            ours = w.get("translator", "")
            if ours and not ours.lower().startswith("none") and not ({surname(t) for t in lv_tr} & {surname(x) for x in re.split(r",| and |revised by", ours) if x.strip()}):
                problems.append(f"{wid}: LibriVox #{cfg['id']} is translated by {lv_tr or 'unknown'}, not {ours} — skipped")
                continue
            secs = b["sections"]
            rights = ia_rights(secs[0]["listen_url"]) if secs else {}
            mapped = map_sections(cfg, secs, cards, text)
            if entry is None:
                entry = {"librivox_id": cfg["id"], "title": w["title"], "author": w["author"],
                         "translator": ", ".join(lv_tr), "url": b["url_librivox"], "readers": "", "sections": [],
                         "rights": "LibriVox recordings are in the public domain in the USA. archive.org rights: "
                                   + (rights.get("statement") or rights.get("license_url") or "not stated"),
                         "rights_detail": rights, "note": cfg.get("note", ""), "recordings": []}
            entry["recordings"].append({"id": cfg["id"], "url": b["url_librivox"], "title": b["title"],
                                        "rights": rights.get("license_url") or rights.get("statement")})
            entry["sections"] += mapped
            print(f"  {wid}: LibriVox #{cfg['id']} ({len(secs)} parts, tr. {', '.join(lv_tr) or 'n/a'}) — {rights.get('license_url') or rights.get('statement')}")
        if entry:
            entry["readers"] = ", ".join(sorted({s["reader"] for s in entry["sections"] if s["reader"]}))[:200]
            result["works"][wid] = entry
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, ensure_ascii=False, indent=1))
    for p in problems:
        print("  !!", p)


def search(title: str, author: str = ""):
    r = requests.get("https://librivox.org/api/feed/audiobooks/", headers=UA, timeout=90,
                     params={"title": title, "author": author, "format": "json", "extended": 1, "limit": 30})
    for b in r.json().get("books", []):
        tr = ", ".join(f"{t['first_name'].strip()} {t['last_name']}" for t in b.get("translators", []))
        print(b["id"], b["title"][:60], "|", b["language"], "|", len(b["sections"]), "parts | tr:", tr or "-", "|", b["url_librivox"])


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--search":
        search(*sys.argv[2:])
    else:
        main()
