"""Download (once) the OCR text of each Harvard Classics volume scan from the Internet Archive."""
import json, re, html, time, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import fetch
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "cache" / "ia"
scans = json.loads((ROOT / "library" / "hc_scans.json").read_text())
vols = [int(v) for v in sys.argv[1:]] or [v for v in range(1, 52) if v not in (2, 12, 50)]
OUT.mkdir(parents=True, exist_ok=True)
for v in vols:
    ident = scans[str(v)]
    f = OUT / f"hc{v:02d}.txt"
    if f.exists():
        continue
    r = fetch._get(f"https://archive.org/stream/{ident}/{ident}_djvu.txt")
    m = re.search(r"<pre[^>]*>(.*?)</pre>", r.text, re.S)
    t = html.unescape(m.group(1)) if m else ""
    if len(t) < 20000:
        print(f"vol {v}: OCR text missing or too short ({len(t)})", flush=True); continue
    f.write_text(t)
    print(f"vol {v}: {ident} {len(t)//1024} KB", flush=True)
    time.sleep(2)
print("done", flush=True)
