#!/usr/bin/env python3
"""Find candidate Project Gutenberg ebook numbers for a title.

gutenberg.org's own search may be down or rate-limited, so this asks the
Internet Archive's search API, which mirrors (older) Gutenberg releases with
identifiers like 'ontheoriginofspe01228gut' (= PG #1228). Candidates still have
to be confirmed with probe_gutenberg.py (reads the real PG header: translator!).

Usage: python pipeline/find_gutenberg.py "Origin of Species" "Darwin"
"""
import re, sys, time, json
import requests

UA = "personal-reader-pipeline/0.1 (single-user, cached, rate-limited)"


def find(title: str, author: str = "", rows: int = 8):
    q = f'collection:gutenberg AND title:({title})'
    if author:
        q += f' AND creator:({author})'
    r = requests.get("https://archive.org/advancedsearch.php", headers={"User-Agent": UA}, timeout=60,
                     params={"q": q, "fl[]": ["identifier", "title", "creator"], "rows": rows, "output": "json"})
    out = []
    for d in r.json()["response"]["docs"]:
        m = re.search(r"(\d{5})gut$", d["identifier"])
        if m:
            out.append({"pg": int(m.group(1)), "title": d.get("title"), "creator": d.get("creator")})
    return out


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1].endswith(".json"):
        # batch mode: [{"key":..., "title":..., "author":...}, ...]
        res = {}
        for q in json.load(open(sys.argv[1])):
            try:
                res[q["key"]] = find(q["title"], q.get("author", ""))
            except Exception as e:
                res[q["key"]] = [{"error": str(e)}]
            time.sleep(1.0)
        print(json.dumps(res, indent=1))
    else:
        for c in find(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ""):
            print(c)
