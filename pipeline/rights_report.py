#!/usr/bin/env python3
"""Write RIGHTS_REPORT.md from what is actually built (catalog + audio) plus library/rights_notes.yaml."""
import json
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
D = ROOT / "app" / "data"


def main():
    cat = json.loads((D / "catalog.json").read_text())
    lv = json.loads((D / "audio" / "librivox.json").read_text()) if (D / "audio" / "librivox.json").exists() else {"works": {}}
    fed = json.loads((D / "audio" / "federal.json").read_text()) if (D / "audio" / "federal.json").exists() else {"items": []}
    notes = yaml.safe_load((ROOT / "library" / "rights_notes.yaml").read_text()) if (ROOT / "library" / "rights_notes.yaml").exists() else {}
    L = ["# Rights report", "",
         f"Generated from the built library ({cat['generated']}). Rule used: **US public domain = published before 1930**, "
         "for both the original and the translation.", ""]
    L += ["## Needs your attention", ""]
    for n in notes.get("unverified", []):
        L.append(f"- {n}")
    L += ["", "## Texts in the app", ""]
    for c in cat["collections"]:
        L.append(f"### {c['name']}")
        for wid in c["works"]:
            w = next(x for x in cat["works"] if x["id"] == wid)
            tr = w["translator"] or "—"
            L.append(f"- **{w['author']}, {w['title']}** — tr. {tr} ({w['translation_year'] or 'n/a'}). "
                     f"{w['rights']['label']}: {w['rights'].get('basis', '')}. Source: {w['source']['url']} · {w['cards']} cards")
        L.append("")
    L += ["## Audio, Tier A (public domain)", "", "### LibriVox"]
    for wid, r in lv["works"].items():
        L.append(f"- {r['title']} — LibriVox #{r['librivox_id']} ({r['url']}), translator on record: {r['translator']} "
                 f"(matches the text). Rights: {r['rights']}")
    L += ["", "### U.S. government / Library of Congress"]
    for it in fed["items"]:
        L.append(f"- {it['title']} ({it['date']}) — {it['page']}. Rights statement: “{it['rights']['statement']}”")
    L += ["", "## Audio, Tier B (Creative Commons)", "",
          "None preloaded. The app marks an episode CC only if that episode's own feed entry carries a CC license link, "
          "and shows the license and credit.", "",
          "## Audio, Tier C (copyrighted podcasts)", "",
          "Stream-only from the publisher's server, shown with the show's own title, description and link. "
          "Never downloaded, transcribed or turned into cards.", ""]
    L += ["## Harvard Classics — notes on Gutenberg editions (these works now come from the scan text instead)", ""]
    for v in cat.get("harvard_classics", {}).get("volumes", []):
        for it in v.get("contents", []):
            if it.get("flag"):
                L.append(f"- Vol. {v['volume']}: {it['title']}" + (f" ({it['author']})" if it.get("author") else "") + f" — {it['flag']}")
    L += ["", "Every Harvard Classics volume itself (1909–1910) is public domain; each links to a scan of the printed volume "
          "on the Internet Archive.", ""]
    for n in notes.get("other", []):
        L.append(f"- {n}")
    (ROOT / "RIGHTS_REPORT.md").write_text("\n".join(L) + "\n")
    print("wrote RIGHTS_REPORT.md")


if __name__ == "__main__":
    main()
