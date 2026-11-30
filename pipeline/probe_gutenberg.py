#!/usr/bin/env python3
"""Check what a Project Gutenberg ebook number really is before we use it.

Reads only the first ~4 KB of each text from the official mirror (HTTP Range
request) and pulls out Title / Author / Translator / Release date from the
standard PG header. Results are cached in cache/probe.json so each ID is only
asked about once.

Usage:  python pipeline/probe_gutenberg.py 1656 1657 871 ...
"""
import json, re, sys, time
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "probe.json"
MIRROR = "https://aleph.pglaf.org"       # PG's recommended mirror for automated access
UA = "personal-reader-pipeline/0.1 (single-user, cached, rate-limited)"
DELAY = 2.0                               # seconds between requests (be polite)


def pg_dir(n: int) -> str:
    s = str(n)
    if n < 10:
        return f"{MIRROR}/0/{s}/"
    return f"{MIRROR}/{'/'.join(s[:-1])}/{s}/"


def find_txt(n: int, sess) -> str | None:
    html = sess.get(pg_dir(n), timeout=60).text
    names = re.findall(r'href="([^"]+)"', html)
    for cand in (f"{n}-0.txt", f"{n}.txt", f"{n}-8.txt"):
        if cand in names:
            return pg_dir(n) + cand
    return None


def parse_header(t: str) -> dict:
    out = {}
    # New-style header: "Title: ...", continuation lines are indented
    for key in ("Title", "Author", "Translator", "Editor", "Release date", "Release Date", "Language"):
        m = re.search(rf"^{key}:\s*(.+(?:\n[ \t]{{2,}}(?!\w+:).+)*)", t, re.M)
        if m:
            out[key.lower().replace(" ", "_")] = " ".join(m.group(1).split())
    # Old-style header (1990s files): "The Project Gutenberg Etext of X, by Y" + "Translated by Z"
    if "title" not in out:
        m = re.search(r"Project Gutenberg(?:'s)? E?-?[Tt]ext,? of (.+?), by (.+?)\*", t)
        if m:
            out["title"], out["author"] = m.group(1).strip(), m.group(2).strip()
    if "translator" not in out:
        m = re.search(r"^\s*(?:Translated|Translation)[^\n]*?by\s+(.+)$", t, re.M | re.I)
        if m:
            out["translator"] = m.group(1).strip()
    return out


def main(ids):
    data = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    sess = requests.Session()
    sess.headers["User-Agent"] = UA
    for n in ids:
        if str(n) in data:
            print(n, data[str(n)]); continue
        try:
            url = find_txt(n, sess); time.sleep(DELAY)
            if not url:
                data[str(n)] = {"error": "no plain-text file on mirror"}
            else:
                r = sess.get(url, headers={"Range": "bytes=0-4095"}, timeout=60)
                t = r.content.decode("utf-8", "replace").replace("\r", "")
                (CACHE.parent / "heads").mkdir(exist_ok=True)
                (CACHE.parent / "heads" / f"{n}.txt").write_text(t)
                data[str(n)] = {"url": url, **parse_header(t)}
                time.sleep(DELAY)
        except Exception as e:  # network hiccup: don't cache, retry next run
            print(n, "ERROR", e); continue
        print(n, data[str(n)])
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(data, indent=1))


if __name__ == "__main__":
    main([int(x) for x in sys.argv[1:]])
