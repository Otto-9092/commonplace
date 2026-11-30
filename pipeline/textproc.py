"""Clean raw texts and cut them into cards. No AI: just rules you can read.

Pipeline per work:
  raw text -> strip_gutenberg() -> trim to start/end markers -> remove footnotes
           -> structure (parts > sections > paragraphs) -> pack into 80-200 word cards
           -> tag themes with keyword list (library/themes.yaml)
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field

MIN_WORDS = 80      # target lower bound when packing paragraphs together
MAX_WORDS = 200     # target upper bound
HARD_MAX = 240      # a numbered section up to this size stays whole (don't cut a thought in two)
TINY = 12           # numbered sections shorter than this get merged with the next one


# ------------------------------------------------------------------ cleaning
PG_START = re.compile(r"^\*{3}\s*START OF (THE|THIS) PROJECT GUTENBERG.*$|^\*END\*THE SMALL PRINT.*$", re.M | re.I)
PG_END = re.compile(r"^\*{3}\s*END OF (THE|THIS) PROJECT GUTENBERG.*$|^End of (the )?Project Gutenberg.*$|^End of this Project Gutenberg.*$", re.M | re.I)


def strip_gutenberg(t: str) -> str:
    """Drop the Project Gutenberg header and licence (keeps only the book)."""
    starts = list(PG_START.finditer(t))
    if starts:
        t = t[starts[-1].end():]
    m = PG_END.search(t)
    if m:
        t = t[:m.start()]
    return t


def auto_start(t: str) -> str:
    """Skip title page / contents / transcriber notes: begin at the heading just before the
    first two consecutive prose paragraphs of 40+ words."""
    blocks = re.split(r"(\n[ \t]*\n)", t)
    paras = [(i, b) for i, b in enumerate(blocks) if b.strip()]
    for k in range(len(paras) - 1):
        a, b = paras[k][1], paras[k + 1][1]
        if words(a) >= 40 and words(b) >= 40 and not re.search(r"(?i)transcriber|project gutenberg|produced by|contents", a):
            j = k
            while j > 0 and words(paras[j - 1][1]) <= 12 and k - j < 3:   # keep the heading(s) above it
                j -= 1
            return "".join(blocks[paras[j][0]:])
    return t


def auto_end(t: str) -> str:
    m = None
    for m in re.finditer(r"(?m)^\s*(INDEX|FOOTNOTES|NOTES|ENDNOTES|THE END)\.?\s*$", t):
        if m.start() > len(t) * 0.6:
            return t[:m.start()]
    return t


def trim(t: str, start, end) -> str:
    """Cut to the real text: start AFTER the Nth match of start.regex, stop BEFORE end.regex.
    start/end may be "auto"."""
    if start == "auto":
        t = auto_start(t); start = None
    if end == "auto":
        t = auto_end(t); end = None
    if start:
        ms = list(re.finditer(start["regex"], t, re.M))
        n = start.get("occurrence", 1)
        if len(ms) < n:
            raise ValueError(f"start marker {start['regex']!r} found {len(ms)} times, need {n}")
        m = ms[n - 1]
        t = t[m.start():] if start.get("keep") else t[m.end():]
    if end:
        m = re.search(end["regex"], t, re.M)
        if m:
            t = t[:m.start()]
    return t


def drop_return_notes(t: str, reset: str) -> str:
    """Gutenberg's Gibbon style: notes are blocks "481 (return) [ text ]" and the text carries
    the bare id ("…the senate. 481 Far from…"). Per chapter, collect the real note ids and
    delete exactly those tokens (never after A.D./B.C.), then delete the note blocks."""
    out = []
    for seg in re.split(rf"(?m)(?={reset})", t):
        ids = set(re.findall(r"(?m)^\s*(\d+[a-z]?)\s+\(return\)", seg))
        seg = re.sub(r"(?ms)^[ \t]*\d+[a-z]?\]?\s+\(\s?return\)\s*\[.*?\][ \t]*$", "\n\n", seg)   # keep paragraph breaks
        if ids:
            seg = re.sub(r"(?<!A\.D\.)(?<!B\.C\.)(?<!A\. D\.)(?<=[A-Za-z.,;:!?'\")\]])[ \t](\d+[a-z]?)(?=[\s.,;:)]|$)",
                         lambda m: "" if m.group(1) in ids else m.group(0), seg)
        out.append(seg)
    return "".join(out)


def remove_footnotes(t: str, cfg: dict) -> str:
    if cfg.get("return_notes"):
        t = drop_return_notes(t, cfg["return_notes"].get("reset", r"$^"))
    # Indented footnote blocks like "    [A] Annius Verus was ..." (continue while indented)
    if cfg.get("indented_blocks", True):
        t = re.sub(r"(?m)^[ \t]{2,}\[(?:[A-Z]{1,2}|\d+)\].*(?:\n[ \t]{2,}\S.*)*\n?", "", t)
    # Footnote blocks at left margin: "[1] text..." up to blank line
    if cfg.get("margin_blocks"):
        t = re.sub(r"(?m)^\[(?:[A-Z]|\d+)\][^\n]*(?:\n(?!\n)[^\n]*)*", "", t)
    # "[Footnote 7: ...]" blocks (common Gutenberg style), possibly spanning lines
    t = re.sub(r"\[Footnote [^\]]*\]", "", t, flags=re.S)
    # Inline markers [A] [12] (but keep translator insertions like [I learned])
    t = re.sub(r"\[(?:[A-Z]{1,2}|\d{1,3})\]", "", t)
    for pat in cfg.get("drop_regex", []):
        t = re.sub(pat, "", t, flags=re.M)
    if cfg.get("sequential_refs"):
        t = drop_sequential_refs(t, cfg["sequential_refs"].get("reset", r"$^"))
    return t


def drop_sequential_refs(t: str, reset: str) -> str:
    """Bare footnote numbers in running text ("…the poets 199 and historians…").
    Deleting every number would also delete real ones ("300 men"), so a number is removed
    only if it is exactly the NEXT footnote number expected (1, 2, 3…, restarting at `reset`)."""
    rx = re.compile(rf"(?P<reset>{reset})|(?<=[A-Za-z.,;:!?'\")\]])(?P<n>[ \t]\d{{1,3}})(?=[\s.,;:)]|$)", re.M)
    out, last, expected = [], 0, 1
    for m in rx.finditer(t):
        if m.group("reset"):
            expected = 1; continue
        if int(m.group("n")) == expected:
            out.append(t[last:m.start("n")]); last = m.end("n"); expected += 1
    out.append(t[last:])
    return "".join(out)


def is_verse(block: str) -> bool:
    """Short, uneven lines = poetry/verse: keep its line breaks."""
    lines = [l for l in block.strip("\n").split("\n") if l.strip()]
    if len(lines) < 2:
        return False
    lens = [len(l.strip()) for l in lines]
    return max(lens) < 58 and sum(lens) / len(lens) < 46


def clean_para(p: str) -> str:
    if is_verse(p):
        lines = [clean_para(l) for l in p.strip("\n").split("\n") if l.strip()]
        return "\n".join(lines)
    p = re.sub(r"\s*\n\s*", " ", p.strip())          # unwrap hard line breaks
    p = re.sub(r"_([^_]+)_", r"\1", p)                 # _italics_ -> italics
    p = p.replace(" ", " ")
    p = re.sub(r"\s{2,}", " ", p)
    p = re.sub(r"\s+([,;:.!?])", r"\1", p)
    return p.strip()


SMALL = {"a", "an", "and", "as", "at", "but", "by", "for", "in", "nor", "of", "on", "or", "the", "to", "with", "from"}


def smart_title(s: str) -> str:
    """'OF THE SHORTNESS OF LIFE' -> 'Of the Shortness of Life'; keeps roman numerals upper."""
    out = []
    for i, w in enumerate(s.lower().split()):
        core = w.strip("(),.;:'\"")
        if re.fullmatch(r"[ivxlc]+", core) and i > 0:
            out.append(w.upper())
        elif i > 0 and core in SMALL:
            out.append(w)
        else:
            out.append(w[:1].upper() + w[1:])
    return " ".join(out)


def words(s: str) -> int:
    return len(s.split())


# ------------------------------------------------------------------ structure
@dataclass
class Section:
    part: str            # e.g. "Book II"
    label: str           # e.g. "3"   (may be "")
    heading: str = ""    # a real heading if the text has one
    paras: list[str] = field(default_factory=list)


def structure(t: str, cfg: dict) -> list[Section]:
    """Turn cleaned text into sections.

    cfg keys (all optional, regexes are applied per line):
      part_regex    : a line that starts a new part (book, letter...). group 1 = label
      part_label    : format string, e.g. "Book {}"
      section_regex : a line/paragraph that starts a new numbered section.
                      group 'num' = number; the rest of the line is kept as text
                      (Meditations: "2. From the reputation...")
      heading_regex : a line that is a heading for the following text (kept as heading)
      skip_regex    : lines to drop entirely (running titles, page numbers)
    """
    part_re = re.compile(cfg["part_regex"]) if cfg.get("part_regex") else None
    sec_re = re.compile(cfg["section_regex"]) if cfg.get("section_regex") else None
    head_re = re.compile(cfg["heading_regex"]) if cfg.get("heading_regex") else None
    skip_re = re.compile(cfg["skip_regex"]) if cfg.get("skip_regex") else None
    part_fmt = cfg.get("part_label", "{}")
    first_section_label = cfg.get("first_section_label", "1")

    blocks = re.split(r"\n[ \t]*\n", t)
    if cfg.get("english_only"):
        blocks = [b for b in blocks if not looks_latin(b)]
    out: list[Section] = []
    title_next = False
    subtitle_next = False
    part_counts: dict[str, int] = {}
    cur = Section(part=cfg.get("initial_part", ""), label="")
    pending_first = bool(sec_re)  # text right after a part header is section 1 (Meditations)

    def flush():
        nonlocal cur
        if cur.paras:
            out.append(cur)

    for b in blocks:
        raw = b.strip("\n")
        if not raw.strip():
            continue
        line = raw.strip()
        if skip_re and skip_re.fullmatch(line):
            continue
        one = " ".join(line.split())
        if subtitle_next:
            subtitle_next = False
            if words(one) <= 25 and not re.search(r"[.!?]\s*$", one) or words(one) <= 12:
                cur.part = f"{cur.part} · {clean_para(one)}"
                continue
        if title_next:
            title_next = False
            if one.upper() == one and len(one) < 160:
                name = re.sub(r"[“”\"]", "", one).rstrip(".").strip()
                name = smart_title(name) if cfg.get("titlecase_part", True) else name
                part_counts[name] = part_counts.get(name, 0) + 1
                cur.part = name if part_counts[name] == 1 else f"{name}, Book {part_counts[name]}"
                for prev in reversed(out):            # first book of a multi-book dialogue: label it too
                    if prev.part == name and part_counts[name] == 2:
                        prev.part = f"{name}, Book 1"
                continue
        if part_re and cfg.get("part_title_next") and part_re.fullmatch(one):
            flush()
            cur = Section(part="", label="")
            title_next = True
            pending_first = bool(sec_re)
            continue
        if part_re and line.count("\n") <= 2 and (m := part_re.fullmatch(one)):   # headings may wrap onto 2-3 lines
            flush()
            label = m.group(1) if m.groups() else line
            lab = label.strip().rstrip(".")
            if lab.isupper() and not re.fullmatch(r"[IVXLC]+", lab):
                lab = smart_title(lab)
            cur = Section(part=part_fmt.format(lab), label="")
            pending_first = bool(sec_re)
            subtitle_next = bool(cfg.get("part_subtitle_next"))
            continue
        if sec_re and (m := sec_re.match(line)):
            carried = cur.heading if (cur.heading and not cur.paras) else ""
            flush()
            rest = line[m.end():]
            cur = Section(part=cur.part, label=m.group("num").strip().rstrip("."), heading=carried)
            pending_first = False
            if rest.strip():
                cur.paras.append(clean_para(rest))
            continue
        if head_re and (hm := head_re.fullmatch(one)):
            flush()
            htxt = hm.group(1) if hm.groups() else one
            htxt = clean_para(htxt).rstrip(".,;: ")
            cur = Section(part=cur.part, label="", heading=htxt.title() if htxt.isupper() else htxt)
            continue
        if pending_first and sec_re and not cur.label and cfg.get("unnumbered_first"):
            cur.label = first_section_label
            pending_first = False
        if cfg.get("skip_caps", True):
            letters = re.sub(r"[^A-Za-z]", "", one)
            if letters and letters.isupper() and len(one.split()) <= 10:
                continue                      # running titles, "LIBER PRIMUS", "CHAPTER" lines
        p = clean_para(line)
        if p:
            cur.paras.append(p)
    flush()
    return out


LATIN_WORDS = set("et est in non ut ad cum quod sed qui quae quam enim autem esse etiam atque nec si ab ex aut neque sunt nihil omnia sit id hoc vel ita tamen igitur".split())
ENGLISH_WORDS = set("the and of to that is in it which not for be with as his he are this but by they".split())


def looks_latin(block: str) -> bool:
    w = re.findall(r"[a-z]+", block.lower())
    if len(w) < 6:
        return False
    lat = sum(x in LATIN_WORDS or x.endswith(("que", "orum", "arum", "ibus", "ntur", "atur")) for x in w)
    eng = sum(x in ENGLISH_WORDS for x in w)
    return eng / len(w) < 0.04 or lat > eng


# ------------------------------------------------------------------ cards
SENT_SPLIT = re.compile(r"(?:(?<=[.!?;:])|(?<=[.!?;:][\"'”’)]))\s+(?=[\"'“‘(]?[A-Z])")


def split_long_para(p: str, target: int = 150) -> list[str]:
    """Cut one huge paragraph at sentence ends into ~target-word pieces.
    Very long sentences (Long's Marcus loves semicolons) are cut at '; ' too."""
    sents = []
    for s in SENT_SPLIT.split(p):
        if words(s) > target:
            sents += [x + (";" if i < len(parts) - 1 else "") for parts in [s.split("; ")] for i, x in enumerate(parts)]
        else:
            sents.append(s)
    chunks, cur = [], []
    for s in sents:
        if cur and words(" ".join(cur + [s])) > MAX_WORDS:
            chunks.append(" ".join(cur)); cur = []
        cur.append(s)
        if words(" ".join(cur)) >= target:
            chunks.append(" ".join(cur)); cur = []
    if cur:
        if chunks and words(" ".join(cur)) < MIN_WORDS // 2 and words(chunks[-1]) + words(" ".join(cur)) <= HARD_MAX:
            chunks[-1] += " " + " ".join(cur)
        else:
            chunks.append(" ".join(cur))
    return chunks


def pack(paras: list[tuple[int, str]]) -> list[list[tuple[int, str]]]:
    """Greedy: join paragraphs until 80-200 words; never cut inside a paragraph unless it alone > 200.
    Short leftovers (a one-line reply in a dialogue) are folded into a neighbour, never left alone."""
    groups, cur, n = [], [], 0
    for i, p in paras:
        w = words(p)
        if w > MAX_WORDS:
            pieces = split_long_para(p)
            first = [(i, pieces[0])]
            if cur and n < MIN_WORDS // 2:
                first = cur + first            # fold the short lead-in into the first piece
            elif cur:
                groups.append(cur)
            groups.append(first)
            for piece in pieces[1:-1]:
                groups.append([(i, piece)])
            cur, n = ([], 0)
            if len(pieces) > 1:
                last = pieces[-1]
                if words(last) < MIN_WORDS:
                    cur, n = [(i, last)], words(last)   # keep packing after it
                else:
                    groups.append([(i, last)])
            continue
        if cur and n + w > MAX_WORDS and n >= MIN_WORDS // 2:
            groups.append(cur); cur, n = [], 0
        cur.append((i, p)); n += w
        if n >= MIN_WORDS:
            groups.append(cur); cur, n = [], 0
    if cur:
        tail = sum(words(p) for _, p in cur)
        if groups and tail < MIN_WORDS // 2 and sum(words(p) for _, p in groups[-1]) + tail <= HARD_MAX:
            groups[-1].extend(cur)
        else:
            groups.append(cur)
    return groups


def short_title(text: str, heading: str = "") -> str:
    if heading:
        return heading[:80]
    text = re.sub(r"^[A-Z][A-Z .']{1,30}:\s+", "", text.strip())   # drop a dialogue speaker label
    text = re.sub(r"^(?:[A-Z][A-Za-z]{0,12}\.|[A-Z][A-Z]+[.:])\s+(?=[A-Z])", "", text)   # play speaker "Oph. " / "HAMLET. "
    first = re.split(r"(?<=[.!?;:—])\s", text, maxsplit=1)[0]
    w = first.split()
    t = " ".join(w[:9])
    t = t.rstrip(",;:—-")
    return t + ("…" if len(w) > 9 else "")


def make_cards(sections: list[Section], mode: str) -> list[dict]:
    """mode 'sections': each numbered section is one card when it fits (<= HARD_MAX words).
    mode 'paragraphs' / 'dialogue': pack paragraphs into 80-200 word cards."""
    cards = []
    carry: tuple[int, Section] | None = None
    for si, s in enumerate(sections):
        total = sum(words(p) for p in s.paras)
        if mode == "sections" and total <= HARD_MAX:
            if total < TINY and si + 1 < len(sections) and sections[si + 1].part == s.part:
                carry = (si, s); continue  # merge tiny fragment with next section
            paras = list(enumerate(s.paras))
            label = s.label
            if carry:
                csi, cs = carry
                text = "\n\n".join(cs.paras + s.paras)
                cards.append(dict(sec=csi, sec_end=si, p=[0, len(s.paras) - 1], label=f"{cs.label}–{s.label}", part=s.part,
                                  heading=cs.heading or s.heading, text=text))
                carry = None; continue
            cards.append(dict(sec=si, p=[0, len(s.paras) - 1], label=label, part=s.part, heading=s.heading,
                              text="\n\n".join(p for _, p in paras)))
            continue
        for g in pack(list(enumerate(s.paras))):
            cards.append(dict(sec=si, p=[g[0][0], g[-1][0]], label=s.label, part=s.part, heading=s.heading,
                              text="\n\n".join(p for _, p in g)))
    return cards


# ------------------------------------------------------------------ themes
def compile_themes(themes: dict[str, list[str]]):
    out = {}
    for theme, kws in themes.items():
        pats = []
        for k in kws:
            k = k.strip().lower()
            if k.endswith("*"):
                pats.append(re.escape(k[:-1]) + r"\w*")
            else:
                pats.append(re.escape(k))
        out[theme] = re.compile(r"\b(?:" + "|".join(pats) + r")\b", re.I)
    return out


def tag(text: str, compiled, min_hits: int = 1, max_tags: int = 4) -> list[str]:
    scores = []
    for theme, rx in compiled.items():
        hits = len(rx.findall(text))
        if hits >= min_hits:
            scores.append((hits, theme))
    scores.sort(reverse=True)
    return [t for _, t in scores[:max_tags]]
