#!/usr/bin/env python3
"""Tier A audio from U.S. federal sources (Library of Congress, National Archives).

Edit library/audio_federal.yaml (a list of loc.gov item URLs), then run:
    python pipeline/federal_audio.py
For each item we read the LOC record (JSON, cached) and keep it ONLY if its rights
statement is present and says there are no known restrictions / public domain.
The statement is stored verbatim and shown in the app. Audio streams from loc.gov.
"""
import json, re, time, sys
from pathlib import Path
import yaml
sys.path.insert(0, str(Path(__file__).parent))
import fetch

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache" / "loc"
OUT = ROOT / "app" / "data" / "audio" / "federal.json"
UA = {"User-Agent": "personal-reader-pipeline/0.1 (single-user, cached)"}
OK = re.compile(r"no known (copyright )?restrictions|public domain|not aware of any (U\.S\. )?copyright|free to use", re.I)


def item(url: str) -> dict:
    ident = re.search(r"/item/([^/]+)/?", url).group(1)
    f = CACHE / f"item_{ident}.json"
    if not f.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        r = fetch._get(f"https://www.loc.gov/item/{ident}/?fo=json")
        f.write_text(r.text); time.sleep(1.5)
    return json.loads(f.read_text())


def first(x):
    return (x[0] if isinstance(x, list) and x else x) or ""


def main():
    cfg = yaml.safe_load((ROOT / "library" / "audio_federal.yaml").read_text())
    items, rejected = [], []
    for entry in cfg["items"]:
        try:
            d = item(entry["url"])
        except Exception as e:
            rejected.append(f"{entry['url']}: could not read record ({e}) — try again later"); continue
        it = d.get("item", {})
        rights = " ".join(it.get("rights_advisory", []) or []) or " ".join(it.get("rights", []) or [])
        rights = re.sub(r"\s+", " ", re.sub("<[^>]+>", " ", rights)).strip()
        mp3 = ""
        for res in d.get("resources", []):
            for fl in res.get("files", []):
                for f in fl if isinstance(fl, list) else [fl]:
                    u = f.get("url", "")
                    if u.endswith(".mp3"):
                        mp3 = u; break
                if mp3: break
            if mp3: break
        who = ", ".join(c for c in (it.get("contributor_names") or it.get("contributors") or []) if c)[:120]
        rec = {
            "title": f"{first(it.get('title')) or entry.get('title')}", "speaker": who,
            "date": first(it.get("date")) or entry.get("date", ""), "page": entry["url"], "audio": mp3,
            "publisher": "Library of Congress", "description": entry.get("description") or first(it.get("summary")) or "",
            "themes": entry.get("themes", []),
            "rights": {"status": "public_domain", "label": "Public domain", "statement": rights[:400]},
        }
        if not rights or not OK.search(rights):
            rejected.append(f"{entry['url']}: rights statement not clear: {rights[:160]!r}"); continue
        if not mp3:
            rejected.append(f"{entry['url']}: no MP3 on the record"); continue
        rec["description"] = (f"{who}. " if who else "") + rec["description"]
        items.append(rec)
        print("  ok:", rec["title"], "|", who[:50])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1))
    for r in rejected:
        print("  rejected:", r)


if __name__ == "__main__":
    main()
