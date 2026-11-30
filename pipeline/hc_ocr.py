#!/usr/bin/env python3
"""Harvard Classics volumes from the Internet Archive OCR of the 1909-10 printing.

Why: many works in the Five Foot Shelf aren't on Gutenberg in the translation Eliot printed
(Shelton's Quixote, Morshead's Aeschylus, Swanwick's Faust...). The printed volumes are public
domain (1909-1910), and the IA scans carry OCR text. It is uncorrected OCR, so cards from it are
marked "scan text".

How a volume is split into works, automatically:
  every printed page has a running head with a page number. Odd (right-hand) pages show the
  WORK TITLE ("THE PRINCE 29"); even (left-hand) pages show the AUTHOR ("28 MACHIAVELLI").
  Runs of pages with the same odd-page head = one work. Headless pages (title page, editor's
  note) belong to the work that follows them.

    python pipeline/hc_ocr.py --plan 36        # show what it finds in vol. 36
    python pipeline/hc_ocr.py --write          # write library/works/harvard_ocr.yaml for all volumes
Edit library/hc_ocr.yaml to drop or merge works, or to group an anthology by author.
"""
from __future__ import annotations
import re, sys, json, difflib, collections
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parent.parent
OCR = ROOT / "cache" / "ia"
CFG = yaml.safe_load((ROOT / "library" / "hc_ocr.yaml").read_text()) if (ROOT / "library" / "hc_ocr.yaml").exists() else {}

HEAD_LINE = re.compile(r"(\d{1,4})\s+([A-Za-z][A-Za-z0-9 .,'’&;:!?()-]{1,70}?)|([A-Za-z][A-Za-z0-9 .,'’&;:!?()-]{1,70}?)\s+(\d{1,4})")
DROP_TITLES = {"CONTENTS", "INDEX", "INDEX OF FIRST LINES", "INDEX OF AUTHORS", "GLOSSARY", "NOTES",
               "INTRODUCTORY NOTE", "INTRODUCTION", "GENERAL INDEX", "INDEX OF TITLES", "ERRATA"}


def mostly_caps(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) / len(letters) >= 0.75


def norm(s: str) -> str:
    return re.sub(r"[^A-Z ]", "", s.upper()).strip()


def load(v: int) -> list[str]:
    t = (OCR / f"hc{v:02d}.txt").read_text()
    t = t.replace("­", "").replace("\f", "\n")
    return [re.sub(r"[ \t]{2,}", " ", l).rstrip() for l in t.split("\n")]


def find_pages(L: list[str]) -> list[tuple[int, int, str, int]]:
    """Page markers: (first line, last line, head text, page number). Handles
    'THE PRINCE 29' on one line, and '52' + 'AESCHYLUS' on separate lines."""
    marks, i, n = [], 0, len(L)
    while i < n:
        s = L[i].strip()
        prev_blank = i == 0 or not L[i - 1].strip()
        m = HEAD_LINE.fullmatch(s) if prev_blank else None
        if m and mostly_caps(m.group(2) or m.group(3)):
            marks.append((i, i, (m.group(2) or m.group(3)).strip(), int(m.group(1) or m.group(4)))); i += 1; continue
        if prev_blank and re.fullmatch(r"\d{1,4}", s):
            # number alone; head within the next 3 lines (or the 3 before)
            for j in list(range(i + 1, min(n, i + 4))) + list(range(max(0, i - 3), i)):
                h = L[j].strip()
                if h and mostly_caps(h) and len(h) < 60 and not re.search(r"\d", h):
                    a, b = min(i, j), max(i, j)
                    marks.append((a, b, h, int(s))); i = b + 1; break
            else:
                marks.append((i, i, "", int(s))); i += 1
            continue
        i += 1
    # Keep the longest chain of page numbers that rises by 1-15 each step (drops the contents
    # list, footnote numbers and OCR-garbled page numbers).
    n = len(marks)
    best, prev = [1] * n, [-1] * n
    for i in range(n):
        for j in range(max(0, i - 80), i):
            if 0 < marks[i][3] - marks[j][3] <= 15 and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    if not n:
        return []
    i = max(range(n), key=lambda k: best[k])
    chain = []
    while i >= 0:
        chain.append(marks[i]); i = prev[i]
    return chain[::-1]


def body_text(L: list[str], marks, a: int, b: int) -> str:
    """Lines a..b with page markers removed; paragraphs re-joined across page breaks."""
    skip = set()
    for s, e, _, _ in marks:
        skip.update(range(s, e + 1))
    out = []
    for i in range(a, b):
        if i in skip:
            out.append("␞")            # page-break sentinel
        else:
            out.append(L[i])
    t = "\n".join(out)
    t = t.replace("¬", "-")                                        # OCR'd soft hyphen "¬"
    # running heads whose page number OCR garbled ("Il8 TACITUS", "HINDUISM 8l6", "I34I")
    G = r"(?=[\dIlOoS]*\d)[\dIlOoS]{1,4}"
    t = re.sub(rf"(?m)^\s*(?:{G}\s+[A-Z][A-Z .,'’&;:-]{{2,60}}|[A-Z][A-Z .,'’&;:-]{{2,60}}\s+{G}|{G})\s*$", "␞", t)
    t = re.sub(r"-\s*\n\s*(?:␞\s*)*(?=[a-z])", "", t)                 # hyphen at line/page end
    t = re.sub(r"(?<=[^.!?:”\"’)\]\s])\s*(?:\n\s*)*␞[\s␞]*(?=[a-z,;])", " ", t)  # mid-sentence page break
    t = re.sub(r"\s*␞[\s␞]*", "\n\n", t)
    return regroup_verse(t)


def is_index_block(b: str) -> bool:
    """Contents / index pages: lines that are mostly page numbers or dot leaders."""
    lines = [l for l in b.split("\n") if l.strip()]
    if len(lines) < 3:
        return bool(re.fullmatch(r"[\s\d.,•»·°^'o-]{3,}", b.strip()))
    numeric = sum(1 for l in lines if re.search(r"(\.{3,}|[•»·]|\s\d{1,4}\s*$|^[\s\d.,•»·°^'o-]+$)", l))
    return numeric / len(lines) > 0.5


def regroup_verse(t: str) -> str:
    """OCR often puts a blank line between verse lines. Re-join runs of short lines (a stanza)."""
    blocks = [b for b in re.split(r"\n\s*\n", t) if not is_index_block(b)]
    out, run = [], []
    def flush():
        if run:
            out.append("\n".join(run)); run.clear()
    for b in blocks:
        lines = [re.sub(r"(?<=[A-Za-z,;:.!?'’])\s+\d{1,3}$", "", l.strip()) for l in b.strip().split("\n") if l.strip()]  # verse line numbers
        if not lines:
            continue
        if all(len(l) <= 58 for l in lines) and len(lines) <= 6:
            run.extend(lines)
            if len(run) >= 16:
                flush()
        else:
            flush(); out.append(b.strip())
    flush()
    return "\n\n".join(out)


def segments(v: int) -> list[dict]:
    """Split a volume into works. Returns [{key, title, author, a, b, pages, translator}]."""
    L = load(v)
    marks = find_pages(L)
    group = "title"
    runs = []
    for idx, (s, e, head, pg) in enumerate(marks):
        if not head:
            continue
        odd = pg % 2 == 1
        key_head = head if (odd if group == "title" else not odd) else None
        other = head if key_head is None else None
        if key_head is not None:
            k = norm(key_head)
            if runs and (runs[-1]["k"] == k or difflib.SequenceMatcher(None, runs[-1]["k"], k).ratio() > 0.8):
                runs[-1]["last"] = idx; runs[-1]["pages"] += 1
            else:
                runs.append({"k": k, "head": key_head, "first": idx, "last": idx, "pages": 1, "others": collections.Counter()})
        elif runs:
            runs[-1]["others"][norm(other)] += 1
    # merge 1-page runs into neighbours (OCR noise), drop index/contents
    merged = []
    for r in runs:
        if merged and r["pages"] <= 1 and r["k"] not in DROP_TITLES:
            merged[-1]["last"] = r["last"]; merged[-1]["pages"] += 1; continue
        merged.append(r)
    out = []
    for n, r in enumerate(merged):
        # a work starts right after the previous work's last marked page; ends at its own last page's end
        start_line = marks[merged[n - 1]["last"]][1] + 1 if n else 0
        nxt = marks[r["last"] + 1][0] if r["last"] + 1 < len(marks) else len(L)
        end_line = nxt
        if n + 1 < len(merged):
            # the next work's headless title pages begin after this run's last page
            end_line = marks[r["last"]][1] + 1
            nxt_page_end = marks[r["last"] + 1][0] if r["last"] + 1 < len(marks) else len(L)
            # include the remainder of this run's last page (text after the head line up to the next marker)
            end_line = nxt_page_end if not starts_new_work(L, marks[r["last"]][1] + 1, nxt_page_end) else end_line
        author = r["others"].most_common(1)[0][0] if r["others"] else ""
        title = r["head"]
        seg_text_head = "\n".join(L[start_line:start_line + 400])
        tm = re.search(r"TRANSLATED\s+(?:INTO\s+ENGLISH\s+)?(?:\w+\s+)?BY\s*\n?\s*([A-Z][A-Za-z .,'’&-]{3,80})", seg_text_head)
        out.append({"key": norm(title), "title": title, "author": author, "akey": norm(author), "a": start_line, "b": end_line,
                    "pages": r["pages"], "translator": tm.group(1).strip().rstrip(".,") if tm else "",
                    "drop": norm(title) in DROP_TITLES})
    return out


def starts_new_work(L, a, b) -> bool:
    chunk = "\n".join(L[a:b])
    return bool(re.search(r"INTRODUCTORY NOTE|TRANSLATED BY|^\s*BY\s*$", chunk, re.M))


import functools


@functools.lru_cache(maxsize=4)
def grouped(v: int) -> list[dict]:
    """Apply library/hc_ocr.yaml to the raw runs: whole-volume works, author grouping,
    merging repeated runs (Psalms, Phaedra), exclusions."""
    vcfg = (CFG.get("volumes") or {}).get(v, {}) or {}
    if vcfg.get("skip"):
        return []
    segs = segments(v)
    body = [s for s in segs if not s["drop"]]
    if not body:
        return []
    if vcfg.get("single"):
        # whole volume, minus trailing index/glossary
        a = body[0]["a"]
        tail_drop = [s for s in segs if s["drop"] and s["a"] > body[-1]["a"]]
        b = tail_drop[0]["a"] if tail_drop else body[-1]["b"]
        sg = vcfg["single"]
        return [{"key": "WHOLE", "title": sg["title"], "author": sg.get("author", ""), "translator": sg.get("translator", ""),
                 "a": a, "b": b, "pages": sum(x["pages"] for x in body)}]
    key = "akey" if vcfg.get("by_author") else "key"
    out = []
    for sg in body:
        k = sg[key] or sg["key"]
        if out and out[-1]["key"] == k:
            out[-1]["b"] = sg["b"]; out[-1]["pages"] += sg["pages"]
            out[-1]["translator"] = out[-1]["translator"] or sg["translator"]
        else:
            out.append({**sg, "key": k, "title": sg["author"] if key == "akey" else sg["title"]})
    excl = set(vcfg.get("exclude", [])) | set(vcfg.get("exclude_authors", []))
    minp = vcfg.get("min_pages", 3)
    return [g for g in out if g["key"] not in excl and g["pages"] >= minp]


def work_text(v: int, key) -> str:
    keys = key if isinstance(key, list) else [key]
    L = load(v)
    marks = find_pages(L)
    parts = []
    for k in keys:
        seg = next(s for s in grouped(v) if s["key"] == k)
        parts.append(body_text(L, marks, seg["a"], seg["b"]))
    t = "\n\n".join(parts)
    # drop the editor's introductory notes (Eliot's prefaces to each work)
    t = re.sub(r"(?ms)^INTRODUCTORY NOTE\s*$.*?(?=^[A-Z][A-Z ,.'’;:-]{3,}$)", "", t)
    return t


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:50]


def plan(v: int, verbose=True) -> list[dict]:
    segs = grouped(v)
    if verbose:
        for s in segs:
            print(f"  vol {v:2d} {s['key'][:30]:30s} | {s['title'][:40]:40s} | {s['author'][:25]:25s} | {s['pages']:3d}p | tr: {s['translator'][:30]}")
    return segs


def write_manifest():
    from textproc import smart_title
    works, seen = [], set()
    for v in range(1, 52):
        if not (OCR / f"hc{v:02d}.txt").exists():
            continue
        vcfg = (CFG.get("volumes") or {}).get(v, {}) or {}
        for s in grouped(v):
            k = s["key"]
            fix = lambda x: smart_title(x) if x and x.isupper() else x
            if vcfg.get("title_fmt") and k not in (vcfg.get("titles") or {}):
                title = vcfg["title_fmt"]
                author = (vcfg.get("authors") or {}).get(k) or fix(s["title"])
            else:
                title = (vcfg.get("titles") or {}).get(k) or vcfg.get("prefix_none", "") + fix(s["title"])
                if vcfg.get("title_prefix") and k not in (vcfg.get("titles") or {}):
                    title = vcfg["title_prefix"] + title
                author = (vcfg.get("authors") or {}).get(k) or fix(s["author"]) or vcfg.get("author", "Various")
            if s["key"] == "WHOLE":
                author = s["author"] or author
            if vcfg.get("force_author"):
                author = vcfg["force_author"]
            author = author or "Various"
            tr = (vcfg.get("translators") or {}).get(k, s.get("translator", ""))
            if not title.strip(" :"):
                continue
            prev = works[-1] if works else None
            if prev and prev["harvard_volume"] == v and prev["title"] == title and prev["author"] == author:
                prev["source"]["key"] = (prev["source"]["key"] if isinstance(prev["source"]["key"], list) else [prev["source"]["key"]]) + [k]
                continue
            wid = f"hc{v:02d}-{slug(title)}"
            while wid in seen:
                wid += "-2"
            seen.add(wid)
            works.append({
                "id": wid, "title": title, "author": author,
                "translator": fix(tr) or "as printed in the Harvard Classics",
                "translation_year": 1909 if v <= 20 else 1910,
                "translation_note": f"Text of the Harvard Classics vol. {v} (P. F. Collier & Son, 1909–10): uncorrected OCR of the Internet Archive scan, so expect occasional scanning errors.",
                "rights": {"status": "public_domain", "basis": "Printed in the Harvard Classics, 1909–1910 (US public domain); text is OCR of the scan", "ocr": True},
                "collections": ["harvard"], "harvard_volume": v,
                "source": {"type": "hc_ocr", "volume": v, "key": k},
                "part_regex": r"^((?:CHAPTER|BOOK|CANTO|ACT|SCENE|PART|LETTER|ESSAY|SECTION|LECTURE|STAVE)\s+[IVXLC\d]+\.?)$",
                "part_subtitle_next": True,
                "mode": "paragraphs",
            })
    out = ROOT / "library" / "works" / "harvard_ocr.yaml"
    out.write_text("# GENERATED by `python pipeline/hc_ocr.py --write` from library/hc_ocr.yaml. Edit that file, then regenerate.\n"
                   + yaml.safe_dump({"works": works}, sort_keys=False, allow_unicode=True, width=200))
    print(f"wrote {out} with {len(works)} works")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    if sys.argv[1] == "--plan":
        for v in sys.argv[2:]:
            plan(int(v))
    elif sys.argv[1] == "--write":
        write_manifest()
