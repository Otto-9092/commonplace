"""Download each source ONCE and keep it in cache/.

Why this design:
- Project Gutenberg asks robots not to crawl www.gutenberg.org and to use a
  mirror instead, so ebooks come from aleph.pglaf.org (PG's own mirror). We
  prefer the .zip (about a third of the size of the .txt) and wait between
  requests.
- Wikisource pages are read from /wiki/<Page> (the normal cached page). Its API
  is often rate-limited on shared networks; we wait several seconds per page
  and honour Retry-After.
- If a file is already in cache/, the network is never touched again.
"""
from __future__ import annotations
import io, re, time, zipfile, urllib.parse
from pathlib import Path
import requests

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "cache"
UA = "personal-reader-pipeline/0.1 (single-user, cached, rate-limited)"
PG_MIRROR = "https://aleph.pglaf.org"
PG_DELAY = 2.0
WS_DELAY = 3.0

_sess = requests.Session()
_sess.headers["User-Agent"] = UA


def _get(url: str, tries: int = 5, **kw) -> requests.Response:
    for i in range(tries):
        try:
            r = _sess.get(url, timeout=180, **kw)
        except requests.RequestException as e:
            wait = 10 * (i + 1)
            print(f"   network error ({e.__class__.__name__}), retry in {wait}s")
            time.sleep(wait); continue
        if r.status_code in (429, 503):
            wait = int(r.headers.get("Retry-After", "0") or 0) or 15 * (i + 1)
            print(f"   {r.status_code} from server, waiting {wait}s")
            time.sleep(wait); continue
        r.raise_for_status()
        return r
    raise RuntimeError(f"gave up on {url}")


def _get_bytes(url: str, chunk: int = 160 * 1024) -> bytes:
    """Download in small pieces (HTTP Range). Each piece is saved in cache/partial/ as it
    arrives, so a dropped connection or a restart resumes instead of starting over."""
    head = _sess.head(url, timeout=60, allow_redirects=True)
    size = int(head.headers.get("Content-Length", 0) or 0)
    if not size or size <= chunk or head.headers.get("Accept-Ranges") != "bytes":
        return _get(url).content
    part_dir = CACHE / "partial" / re.sub(r"[^\w.-]+", "_", url)[-120:]
    part_dir.mkdir(parents=True, exist_ok=True)
    for start in range(0, size, chunk):
        end = min(size, start + chunk) - 1
        piece = part_dir / f"{start:012d}"
        if piece.exists() and piece.stat().st_size == end - start + 1:
            continue
        for i in range(8):
            try:
                r = _get(url, tries=2, headers={"Range": f"bytes={start}-{end}"})
                if len(r.content) == end - start + 1:
                    piece.write_bytes(r.content); break
            except Exception as e:
                print(f"   piece at {start // 1024} KB failed ({e.__class__.__name__}), retrying")
            time.sleep(4 * (i + 1))
        else:
            raise RuntimeError(f"could not download {url} bytes {start}-{end}")
        print(f"   {min(end + 1, size) // 1024} / {size // 1024} KB", flush=True)
    data = b"".join(f.read_bytes() for f in sorted(part_dir.iterdir()))
    if len(data) != size:
        raise RuntimeError(f"size mismatch for {url}")
    for f in part_dir.iterdir():
        f.unlink()
    part_dir.rmdir()
    return data


# ---------------------------------------------------------------- Gutenberg
def pg_dir(n: int) -> str:
    s = str(n)
    return f"{PG_MIRROR}/0/{s}/" if n < 10 else f"{PG_MIRROR}/{'/'.join(s[:-1])}/{s}/"


def gutenberg_text(n: int) -> str:
    out = CACHE / "gutenberg" / f"{n}.txt"
    if out.exists():
        return out.read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"   downloading Gutenberg #{n} from mirror")
    listing = _get(pg_dir(n)).text
    names = set(re.findall(r'href="([^"/]+)"', listing))
    time.sleep(PG_DELAY)
    text = None
    for stem in (f"{n}-0", f"{n}", f"{n}-8"):
        if f"{stem}.zip" in names:
            z = zipfile.ZipFile(io.BytesIO(_get_bytes(pg_dir(n) + f"{stem}.zip")))
            member = next(m for m in z.namelist() if m.endswith(".txt"))
            raw = z.read(member)
            enc = "latin-1" if stem.endswith("-8") else "utf-8"
            text = raw.decode(enc, "replace")
            break
        if f"{stem}.txt" in names:
            raw = _get_bytes(pg_dir(n) + f"{stem}.txt")
            text = raw.decode("latin-1" if stem.endswith("-8") else "utf-8", "replace")
            break
    if text is None:
        raise RuntimeError(f"no text file for PG #{n}")
    time.sleep(PG_DELAY)
    text = text.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    out.write_text(text, encoding="utf-8")
    return text


# ---------------------------------------------------------------- Wikisource
def ws_url(page: str) -> str:
    return "https://en.wikisource.org/wiki/" + urllib.parse.quote(page.replace(" ", "_"), safe="/(),;:'!")


def wikisource_html(page: str) -> str:
    safe = re.sub(r"[^\w.-]+", "_", page)[:180]
    out = CACHE / "wikisource" / f"{safe}.html"
    if out.exists():
        return out.read_text(encoding="utf-8")
    out.parent.mkdir(parents=True, exist_ok=True)
    print(f"   downloading Wikisource: {page}")
    html = _get(ws_url(page)).text
    out.write_text(html, encoding="utf-8")
    time.sleep(WS_DELAY)
    return html
