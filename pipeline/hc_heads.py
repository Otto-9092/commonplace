"""Debug helper: show the running heads of an OCR'd Harvard Classics volume."""
import re, sys, collections
from pathlib import Path
HEAD = re.compile(r"(\d{1,4})\s+([A-Z][A-Z0-9 .,'’&;:!?()-]{1,70}?)|([A-Z][A-Z0-9 .,'’&;:!?()-]{1,70}?)\s+(\d{1,4})")
def heads(t):
    L = t.split("\n"); out = []
    for i, l in enumerate(L):
        s = l.strip()
        m = HEAD.fullmatch(s)
        if m and i > 1 and not L[i-1].strip():
            out.append((i, (m.group(2) or m.group(3)).strip(), int(m.group(1) or m.group(4))))
    return out
if __name__ == "__main__":
    for v in sys.argv[1:]:
        t = Path(f"cache/ia/hc{int(v):02d}.txt").read_text()
        h = heads(t)
        odd = collections.Counter(x[1] for x in h if x[2] % 2); even = collections.Counter(x[1] for x in h if not x[2] % 2)
        print(f"== vol {v}: {len(h)} heads | odd:", odd.most_common(12), "\n   even:", even.most_common(8))
