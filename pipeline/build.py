#!/usr/bin/env python3
"""Build all card + text JSON for the app from library/*.yaml.

    python pipeline/build.py              # build everything
    python pipeline/build.py plato-crito  # build only these work ids

Downloads happen only the first time (cache/). Output goes to app/data/.
"""
from __future__ import annotations
import json, sys, time, datetime
from pathlib import Path
import yaml

sys.path.insert(0, str(Path(__file__).parent))
import fetch, textproc as tp, wikisource as ws

ROOT = Path(__file__).resolve().parent.parent
LIB = ROOT / "library"
OUT = ROOT / "app" / "data"

RIGHTS_LABEL = {"public_domain": "Public domain", "cc": "Creative Commons", "link_only": "Link only"}


def load_works() -> list[dict]:
    doc = yaml.safe_load((LIB / "works.yaml").read_text())
    works = doc["works"]
    extra = LIB / "works"            # more manifests: library/works/*.yaml (same format)
    if extra.exists():
        for f in sorted(extra.glob("*.yaml")):
            works += yaml.safe_load(f.read_text())["works"]
    return works


def source_url(src: dict) -> str:
    if src["type"] == "gutenberg":
        return f"https://www.gutenberg.org/ebooks/{src['id']}"
    if src["type"] == "wikisource":
        return fetch.ws_url(src["page"])
    if src["type"] == "hc_ocr":
        scans = json.loads((LIB / "hc_scans.json").read_text())
        ident = scans.get(f"{src['volume']}_ocr") or scans[str(src["volume"])]
        return f"https://archive.org/details/{ident}"
    return src.get("url", "")


def raw_sections(w: dict) -> list[tp.Section]:
    src = w["source"]
    if src["type"] == "gutenberg":
        ids = src["id"] if isinstance(src["id"], list) else [src["id"]]
        secs = []
        for n in ids:
            t = tp.strip_gutenberg(fetch.gutenberg_text(n))
            t = tp.trim(t, w.get("start"), w.get("end"))
            t = tp.remove_footnotes(t, w.get("footnotes", {}))
            secs += tp.structure(t, w)
        return secs
    if src["type"] == "wikisource":
        return ws.sections(w)
    if src["type"] == "hc_ocr":
        import hc_ocr
        t = hc_ocr.work_text(src["volume"], src["key"])
        t = tp.remove_footnotes(t, w.get("footnotes", {}))
        return tp.structure(t, w)
    raise ValueError(f"unknown source type {src['type']}")


def fix_parts(secs: list[tp.Section], w: dict) -> list[tp.Section]:
    """Optional renames from the yaml: part_fix: {regex: replacement}."""
    import re
    for s in secs:
        for a, b in (w.get("part_fix") or {}).items():
            s.part = re.sub(a, b, s.part)
    return secs


def loc_of(c: dict) -> str:
    bits = [b for b in (c["part"], c["label"] and f"§{c['label']}", c["heading"]) if b]
    return " · ".join(bits)


def build_work(w: dict, themes) -> dict:
    secs = fix_parts(raw_sections(w), w)
    if not secs:
        raise RuntimeError(f"{w['id']}: no text found — check start/end markers")
    cards_raw = tp.make_cards(secs, w.get("mode", "paragraphs"))
    rights = dict(w["rights"]); rights["label"] = RIGHTS_LABEL[rights["status"]]
    url = source_url(w["source"])
    cards = []
    for i, c in enumerate(cards_raw):
        tags = tp.tag(c["text"], themes)
        cards.append({
            "id": f"{w['id']}:{i+1}",
            "title": tp.short_title(c["text"], c["heading"] if c["heading"] and (not c["label"] or w.get("heading_titles")) else ""),
            "text": c["text"],
            "author": w["author"], "work": w["title"], "work_id": w["id"],
            "loc": loc_of(c), "part": c["part"], "section": c["label"],
            "translator": w.get("translator", ""), "translation_year": w.get("translation_year"),
            "source_url": url, "rights": rights,
            "tags": tags, "sec": c["sec"], "p": c["p"], "words": tp.words(c["text"]),
        })
    text = {"id": w["id"], "title": w["title"], "author": w["author"],
            "sections": [{"part": s.part, "label": s.label, "heading": s.heading, "paras": s.paras} for s in secs]}
    (OUT / "cards").mkdir(parents=True, exist_ok=True)
    # Fields shared by every card are stored once ("meta"); the app copies them onto each card on load.
    shared = ("author", "work", "work_id", "translator", "translation_year", "source_url", "rights")
    meta = {k: cards[0][k] for k in shared} if cards else {}
    slim = [{k: v for k, v in c.items() if k not in shared} for c in cards]
    (OUT / "cards" / f"{w['id']}.json").write_text(json.dumps({"meta": meta, "cards": slim}, ensure_ascii=False, separators=(",", ":")))
    # (no separate full-text file: the app's reader rebuilds the text from the cards, in order)
    wc = [c["words"] for c in cards]
    print(f"  {w['id']}: {len(cards)} cards, {len(secs)} sections, words/card median {sorted(wc)[len(wc)//2]}, min {min(wc)}, max {max(wc)}")
    return {
        "id": w["id"], "title": w["title"], "author": w["author"],
        "translator": w.get("translator", ""), "translation_year": w.get("translation_year"),
        "translation_note": w.get("translation_note", ""), "original_date": w.get("original_date", ""),
        "source": {"type": w["source"]["type"], "url": url, **({"pg": w["source"]["id"]} if w["source"]["type"] == "gutenberg" else {})},
        "rights": rights, "collections": w["collections"], "harvard_volume": w.get("harvard_volume"),
        **({"stance": w["stance"]} if w.get("stance") else {}),
        "cards": len(cards), "words": sum(wc), "themes": sorted({t for c in cards for t in c["tags"]}),
    }


def main(only: list[str]):
    themes = tp.compile_themes(yaml.safe_load((LIB / "themes.yaml").read_text()))
    works = load_works()
    cat_path = OUT / "catalog.json"
    old = {x["id"]: x for x in json.loads(cat_path.read_text())["works"]} if cat_path.exists() else {}
    entries, failed = {}, []
    for w in works:
        if only and w["id"] not in only:
            if w["id"] in old:
                entries[w["id"]] = old[w["id"]]
            continue
        try:
            entries[w["id"]] = build_work(w, themes)
        except Exception as e:
            print(f"  !! {w['id']} FAILED: {e}")
            failed.append({"id": w["id"], "error": str(e)})
            if w["id"] in old:
                entries[w["id"]] = old[w["id"]]
    collections = yaml.safe_load((LIB / "collections.yaml").read_text())
    for c in collections:
        c["works"] = [wid for wid, e in entries.items() if c["id"] in e["collections"]]
    catalog = {"generated": datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"),
               "collections": collections, "works": list(entries.values()),
               "themes": list(yaml.safe_load((LIB / "themes.yaml").read_text()).keys())}
    hc = LIB / "harvard_classics.yaml"
    if hc.exists():
        hcd = yaml.safe_load(hc.read_text())
        scans = json.loads((LIB / "hc_scans.json").read_text()) if (LIB / "hc_scans.json").exists() else {}
        for v in hcd["volumes"]:
            v["scan"] = scans.get(str(v["volume"]))
            for it in v.get("contents", []):
                if it.get("pg"):
                    it["source"] = f"https://www.gutenberg.org/ebooks/{it['pg']}"
                    it["source_label"] = f"Project Gutenberg #{it['pg']}" + (" (translator checked)" if it.get("verified") else "")
                elif v["scan"]:
                    it["source"] = f"https://archive.org/details/{v['scan']}"
                    it["source_label"] = "Scan of the 1909–10 volume"
                if it.get("work_id") and it["work_id"] not in entries:
                    it["planned_id"] = it.pop("work_id")      # listed, but not built yet
        catalog["harvard_classics"] = hcd
    cat_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=1))
    print(f"catalog: {len(entries)} works, {sum(e['cards'] for e in entries.values())} cards")
    if failed:
        print("FAILED:", json.dumps(failed, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
