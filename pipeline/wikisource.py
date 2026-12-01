"""Read a work from Wikisource: an index page + its subpages (letters, chapters).

Config in works.yaml:
  source:
    type: wikisource
    page: "Moral letters to Lucilius"          # the index page
    subpages: 'Letter_\\d+$'                    # regex on subpage links to include (in index order)
    exclude: '...'                              # optional regex to skip
  section_regex: '^(?P<num>\\d+)\\.\\s'         # optional: numbered paragraphs start sections
  part_from: header                             # part label from the page's own header ("Letter 1. On saving time")

Why HTML and not the API: on shared networks the Wikisource API is rate-limited (429);
the ordinary /wiki/ pages are served from Wikimedia's cache. We fetch each page once,
a few seconds apart, and keep it in cache/wikisource/.
"""
from __future__ import annotations
import re, urllib.parse
from bs4 import BeautifulSoup, NavigableString
import fetch
import textproc as tp

DROP = [".ws-noexport", ".wst-header", "#headertemplate", ".headertemplate", "sup.reference", ".reference",
        ".references", ".reflist", ".mw-references", ".mw-references-wrap", ".pagenum", ".ws-pagenum", ".licenseContainer",
        ".noprint", ".mw-editsection", "style", "script", ".wst-dhr", ".__toc_table", "table", ".mw-collapsible", ".sisitem", ".searchaux"]


def subpage_list(cfg: dict) -> list[str]:
    html = fetch.wikisource_html(cfg["page"])
    c = BeautifulSoup(html, "lxml").select_one(".mw-parser-output")
    base = cfg["page"].replace(" ", "_")
    inc = re.compile(cfg.get("subpages", ".+"))
    exc = re.compile(cfg["exclude"]) if cfg.get("exclude") else None
    seen, out = set(), []
    for a in c.select("a[href]"):
        href = urllib.parse.unquote(a["href"].split("#")[0])
        m = re.search(r"/wiki/(.+)$", href)
        if not m:
            continue
        title = m.group(1)
        if not title.startswith(base + "/"):
            continue
        sub = title[len(base) + 1:]
        if inc.search(sub) and not (exc and exc.search(sub)) and sub not in seen:
            seen.add(sub); out.append(f"{cfg['page']}/{sub.replace('_', ' ')}")
    return out


def page_blocks(page: str, keep_tables: bool = False) -> tuple[str, list[str]]:
    """Return (header label, [paragraph text, ...]) for one Wikisource page.
    Some pages lay the text out inside a table; if nothing is found, retry keeping tables."""
    soup = BeautifulSoup(fetch.wikisource_html(page), "lxml")
    label = ""
    h = soup.select_one(".header-section-text") or soup.select_one(".wst-header-section")
    if h:
        label = " ".join(h.get_text(" ", strip=True).split())
    # some pages have several .mw-parser-output blocks (an icon strip first); use the one with the text
    c = max(soup.select(".mw-parser-output"), key=lambda e: len(e.get_text()))
    for sel in DROP:
        if keep_tables and sel in ("table", ".__toc_table"):
            continue
        for el in c.select(sel):
            el.decompose()
    blocks = []
    for el in c.find_all(["p", "h2", "h3", "h4", "dd", "div"]):
        if el.name == "div" and "poem" not in (el.get("class") or []):
            continue
        if el.find_parent(class_="poem") and el.name != "div":
            continue
        for br in el.find_all("br"):
            br.replace_with(NavigableString("\n"))
        t = el.get_text("", strip=False)
        verse = el.name == "div" or tp.is_verse(t)
        if verse:
            t = "\n".join(" ".join(x.split()) for x in t.strip().split("\n") if x.strip())
        else:
            t = " ".join(t.split())
        t = t.replace("​", "").strip()
        if t:
            blocks.append(t)
    if not blocks and not keep_tables:
        return page_blocks(page, keep_tables=True)
    return label, blocks


def sections(w: dict) -> list[tp.Section]:
    src = w["source"]
    pages = [src["page"]] if src.get("single") else subpage_list(src)
    if not pages:
        raise RuntimeError("no subpages matched on Wikisource index page")
    sec_re = re.compile(w["section_regex"]) if w.get("section_regex") else None
    skip_re = re.compile(w["skip_regex"]) if w.get("skip_regex") else None
    out: list[tp.Section] = []
    for pg in pages:
        label, blocks = page_blocks(pg)
        # optional: keep only part of a page (a speech inside a biography chapter or a debate record)
        if w.get("ws_start"):
            i = next((k for k, b in enumerate(blocks) if re.search(w["ws_start"], b)), 0)
            blocks = blocks[i:]
        if w.get("ws_end"):
            j = next((k for k, b in enumerate(blocks) if re.search(w["ws_end"], b)), None)
            if j is not None:
                blocks = blocks[:j + 1] if w.get("ws_end_inclusive") else blocks[:j]
        part = w.get("part_label_fixed") or label or pg.rsplit("/", 1)[-1]
        cur = tp.Section(part=part, label="")
        if w.get("chapter_title"):
            # e.g. "CHAPTER II." then "how a man on every occasion can maintain his proper character."
            for k, b in enumerate(blocks[:4]):
                if re.fullmatch(r"(?i)chapter\s+[ivxlc\d]+\.?", b):
                    nxt = blocks[k + 1] if k + 1 < len(blocks) else ""
                    if 0 < tp.words(nxt) <= 30:
                        title = nxt.rstrip(".").strip()
                        cur.heading = title[:1].upper() + title[1:]
                        blocks = blocks[:k] + blocks[k + 2:]
                    break
        for b in blocks:
            if skip_re and skip_re.search(b):
                continue
            m = sec_re.match(b) if sec_re else None
            letters = re.sub(r"[^A-Za-z]", "", b)
            if not m and letters and letters.isupper() and len(b) < 120:   # running titles like "THE EPISTLES OF SENECA"
                continue
            if m:
                if cur.paras:
                    out.append(cur)
                cur = tp.Section(part=part, label=m.group("num"), heading=cur.heading if not cur.paras else "")
                rest = b[m.end():].strip()
                if rest:
                    cur.paras.append(rest)
                continue
            b = re.sub(r"\[\d+\]", "", re.sub(r"^Layout \d+\s*", "", b)).strip()
            if not b:
                continue
            if w.get("strip_inline_numbers"):          # Gummere/Loeb: "…ledger. 3. Doubtless…"
                b = re.sub(r"(?<=[.?!;:’”\"'])\s+\d{1,3}\.\s+(?=[A-Z“‘\"'(])", " ", b)
            cur.paras.append(b)
        if cur.paras:
            out.append(cur)
    return out
