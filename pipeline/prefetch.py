"""Download (once) everything listed here so build.py can run offline. Safe to re-run."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
import fetch, wikisource as ws
PG = [int(x) for x in sys.argv[1:]] or [64576, 47001, 674, 7142, 1177, 19725, 6400, 731, 148, 1404, 14721]
WS = [("Moral letters to Lucilius", r"Letter_\d+$"),
      ("The Discourses of Epictetus; with the Encheiridion and Fragments", r"^(Book_\d/Chapter_\d+|The_Encheiridion_or_Manual|Fragments)$"),
      ("The Annals (Tacitus)", r"^Book_\d+$"),
      ("The History of Herodotus (Rawlinson)", r".")]
for n in PG:
    try: fetch.gutenberg_text(n)
    except Exception as e: print("PG", n, "FAILED", e)
for page, rx in WS:
    try:
        subs = ws.subpage_list({"page": page, "subpages": rx})
        print(page, len(subs), "subpages")
        for s in subs: fetch.wikisource_html(s)
    except Exception as e: print("WS", page, "FAILED", e)
print("prefetch done")
