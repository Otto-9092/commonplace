#!/usr/bin/env python3
"""Tier B/C podcast feeds -> app/data/feeds.json (metadata only).

Why this exists: the app reads feeds straight from your phone, but many podcast hosts
don't allow in-browser apps to read their RSS (a browser rule called CORS). For those,
list the feed in library/feeds.yaml and run this script (on your computer, or the
GitHub Action in .github/workflows/feeds.yml does it daily). It stores ONLY what the
publisher puts in the feed for display: show title, description, link, and per episode
title/date/description/link and the audio URL to STREAM from the publisher's server.
Nothing is downloaded, transcribed or turned into cards.

Tier B: an episode counts as Creative Commons only if THAT episode's own entry carries a
CC license (<creativeCommons:license>, <cc:license>, <media:license>, <dc:rights> with a
creativecommons.org URL). The license URL is stored and shown with credit.
"""
import json, re, sys, time
from pathlib import Path
import requests, yaml
from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "app" / "data" / "feeds.json"
UA = {"User-Agent": "personal-podcast-reader/0.1"}
CC = re.compile(r"creativecommons\.org/(licenses|publicdomain)/([a-z-]+)/?([\d.]+)?", re.I)


def text(el, *names):
    for n in names:
        found = el.xpath(f"./*[local-name()='{n}']")
        if found and (found[0].text or "").strip():
            return found[0].text.strip()
    return ""


def strip_html(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def cc_name(m) -> str:
    if m.group(1).lower() == "publicdomain":
        return "CC0" if m.group(2).lower() == "zero" else "Public Domain Mark"
    return f"CC {m.group(2).upper()} {m.group(3) or ''}".strip()


def parse(url: str, xml: bytes) -> dict:
    root = etree.fromstring(xml, parser=etree.XMLParser(recover=True, resolve_entities=False, no_network=True))
    ch = root.find("channel")
    items = []
    for it in ch.findall("item")[:100]:
        enc = it.find("enclosure")
        if enc is None or not enc.get("url"):
            continue
        lic_url, lic_name = "", ""
        for el in it.xpath("./*[local-name()='license' or local-name()='rights']"):
            raw = el.get("{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource") or el.get("href") or el.text or ""
            m = CC.search(raw)
            if m:
                lic_url, lic_name = "https://" + m.group(0), cc_name(m); break
        items.append({
            "title": text(it, "title"), "link": text(it, "link"), "date": text(it, "pubDate"),
            "description": strip_html(text(it, "description", "summary"))[:600], "audio": enc.get("url"),
            "license": lic_url, "licenseName": lic_name, "credit": text(it, "author", "creator"),
        })
    img = ch.xpath("./*[local-name()='image']/@href") or ch.xpath("./image/url/text()")
    return {"url": url, "title": text(ch, "title"), "description": strip_html(text(ch, "description"))[:800],
            "link": text(ch, "link"), "image": img[0] if img else "", "fetchedAt": int(time.time() * 1000),
            "items": items, "error": ""}


def main():
    cfg = yaml.safe_load((ROOT / "library" / "feeds.yaml").read_text()) or {}
    feeds = []
    for f in cfg.get("feeds") or []:
        url = f["url"] if isinstance(f, dict) else f
        try:
            r = requests.get(url, headers=UA, timeout=60); r.raise_for_status()
            d = parse(url, r.content)
            cc = sum(1 for i in d["items"] if i["license"])
            print(f"  {d['title']}: {len(d['items'])} episodes ({cc} with their own CC license)")
            feeds.append(d)
        except Exception as e:
            print(f"  !! {url}: {e}")
        time.sleep(1)
    OUT.write_text(json.dumps({"feeds": feeds}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
