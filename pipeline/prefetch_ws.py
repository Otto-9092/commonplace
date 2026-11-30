"""Fetch (once) the Wikisource pages used by the Stoics and History collections."""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
import fetch, wikisource as ws
WS = [("Moral letters to Lucilius", r"Letter_\d+$"),
      ("The Discourses of Epictetus; with the Encheiridion and Fragments", r"^(Book_\d/Chapter_\d+|The_Encheiridion_or_Manual|Fragments)$"),
      ("The Annals (Tacitus)", r"^Book_\d+$"),
      ("The History of Herodotus (Rawlinson)", r".")]
for page, rx in WS:
    try:
        subs = ws.subpage_list({"page": page, "subpages": rx})
        print(page, len(subs), "subpages", subs[:3], flush=True)
        for s in subs: fetch.wikisource_html(s)
    except Exception as e: print("WS", page, "FAILED", e, flush=True)
print("ws prefetch done", flush=True)
