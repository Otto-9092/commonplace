# Commonplace — a personal reader of short passages from public-domain books

A phone-first web app (PWA) with a feed of short "idea cards" cut from classic books. You can save
cards into folders, add notes, open any passage in its full text, have it read aloud, and listen
to the matching LibriVox chapter. No server, no database, no AI. Every card shows its rights
status, translator and source.

"Commonplace" is a placeholder name (after the old "commonplace book"). Change it in
`app/index.html` and `app/manifest.webmanifest`.

---

## How it fits together

```
reader/
  library/                 ← what's in the library (you edit these)
    works.yaml             Harvard Classics vol. 2 (start here to see the format)
    works/stoics.yaml      Stoics collection
    works/history.yaml     History collection
    works/speeches.yaml    Government: Great Speeches (stance: for / against-overreach / both)
    harvard_classics.yaml  all 51 volumes, with the best source found for each work
    hc_scans.json          Internet Archive scan of each printed 1909–10 volume
    hc_ocr.yaml            how each volume's OCR text is split into works (edit, then regenerate)
    works/harvard_ocr.yaml GENERATED list of the 254 scan-text works
    collections.yaml       collection names, descriptions, feed weights
    themes.yaml            theme keywords (edit freely)
    audio_federal.yaml     Tier A government recordings (Library of Congress)
    feeds.yaml             Tier C podcast feeds that need server-side fetching
  pipeline/                ← Python that turns books into cards
    build.py               run this: fetch → clean → split → tag → app/data/*.json
    fetch.py               downloads each source once into cache/ (polite, rate-limited)
    textproc.py            cleaning, splitting into 80–200-word cards, theme tagging
    wikisource.py          reads Wikisource index pages + chapters
    librivox.py            matches LibriVox recordings to works & chapters (Tier A)
    federal_audio.py       checks Library of Congress rights statements (Tier A)
    feeds.py               podcast feed metadata for feeds that block browsers (Tier B/C)
    hc_ocr.py              splits the OCR of each Harvard Classics volume into works (by running heads)
    fetch_hc_ocr.py        downloads that OCR once
    probe_gutenberg.py     reads a Gutenberg book's header (title/translator) before you use it
    find_gutenberg.py      finds candidate Gutenberg numbers by title
  cache/                   raw downloads (kept so nothing is downloaded twice)
  app/                     ← the website you put online
    index.html, styles.css, app.js, sw.js, manifest.webmanifest, icons/
    data/catalog.json      every work + rights + Harvard Classics list
    data/cards/<work>.json the cards
    data/audio/*.json      LibriVox matches, government recordings
  RIGHTS_REPORT.md         what was checked, and what couldn't be verified
```

**Why these tools**
- **Python + YAML** for the pipeline: easy to read, and the YAML files are plain lists you can edit.
- **Plain HTML/CSS/JavaScript** for the app, with no framework and no build step. GitHub Pages can
  serve the `app/` folder as-is, and nothing needs updating in five years.
- **JSON files instead of a database**: the phone downloads them once and keeps them.
- **A service worker** (`sw.js`) is what makes it work offline. It's a small script the
  browser keeps, which answers the app's requests from a local copy.
- **localStorage** holds your saves, notes and history on the phone. Export/Import makes a
  backup file.
- **The phone's own speech engine** (Web Speech API) does read-aloud: free, and offline on most phones.

---

## Run it on your computer

You need Python 3.10+ (`pip install requests pyyaml beautifulsoup4 lxml`).

```bash
python pipeline/build.py          # builds every card (first run downloads; later runs use cache/)
python pipeline/librivox.py       # matches LibriVox chapters (run after build)
python pipeline/federal_audio.py  # checks the Library of Congress recordings
cd app && python -m http.server 8000
```
Open http://localhost:8000. To try it on your phone over home Wi-Fi, open
`http://<your-computer's-IP>:8000`. Offline mode and "Add to Home Screen" need **https**, so
for real use, host it (next section).

Rebuild just one book: `python pipeline/build.py seneca-letters`.

---

## Host it free on GitHub Pages (about 10 minutes)

1. Make a GitHub account and create a **private or public** repository, e.g. `commonplace`.
   (GitHub Pages from a private repo needs a paid plan, so use a public repo. The texts are
   public domain anyway, and your saves and notes stay on your phone, never in the repo.)
2. Upload this whole folder (GitHub Desktop is the easy way, or `git push`).
3. In the repo: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
   The included workflow `.github/workflows/pages.yml` publishes the `app/` folder.
4. After a minute your app is at `https://<you>.github.io/commonplace/`.
5. On the phone: open that link →
   - **iPhone (Safari):** Share button → *Add to Home Screen*.
   - **Android (Chrome):** ⋮ menu → *Add to Home screen* / *Install app*.
6. In the app: **Settings (top right) → Download whole library for offline**.

Other free hosts work the same way (Netlify, Cloudflare Pages): point them at the `app/` folder.

When you change app files (`app.js`, `styles.css`…), bump `VERSION` in `app/sw.js` so phones
pick up the new version. Data files refresh on their own.

---

## Add a new book

1. **Find a public-domain source and check the translation.** The translation must also be
   published before 1930. The original author being dead isn't enough.
   ```bash
   python pipeline/find_gutenberg.py "Meditations" "Aurelius"    # candidate ebook numbers
   python pipeline/probe_gutenberg.py 15877                       # reads its header: translator, title
   ```
   Wikisource is the other main source: use the book's index page name.
2. **Add an entry** to `library/works/<collection>.yaml`:
   ```yaml
   - id: seneca-letters                 # short, unique, lowercase
     title: Moral Letters to Lucilius
     author: Seneca
     translator: Richard Mott Gummere   # "none (written in English)" for English originals
     translation_year: 1917
     translation_note: "Loeb Classical Library, 1917–1925."
     rights: {status: public_domain, basis: "Translation published 1917–1925; author d. AD 65"}
     collections: [stoics]
     source: {type: gutenberg, id: 64576}           # or:
     # source: {type: wikisource, page: "Moral letters to Lucilius", subpages: 'Letter_\d+$'}
     mode: sections                     # sections | paragraphs | dialogue (see below)
   ```
   Rights status is one of `public_domain`, `cc` (add `license: "CC BY-SA 4.0"`), or `link_only`.
3. **Tell it where the book starts and how it's divided** (look at the downloaded file in
   `cache/gutenberg/<id>.txt`):
   - `start: {regex: '^BOOK I$', occurrence: 1, keep: true}` skips the preface and introduction.
     `keep: true` keeps the matching line itself.
   - `end: {regex: '^INDEX$'}` stops before indexes and notes.
   - `part_regex: '^(BOOK [IVX]+)$'` is a line that starts a new book, letter or chapter.
     `part_label: "Book {}"` formats it.
   - `section_regex: '^(?P<num>\d+)\.\s'` marks numbered sections (Marcus Aurelius, Seneca).
   - `heading_regex` gives headings or sidenotes, used as card titles if `heading_titles: true`.
   - `footnotes: {indented_blocks: true, margin_blocks: true, drop_regex: ['\{\d+\}']}`
   - `english_only: true` drops Latin paragraphs from bilingual editions.
   - `part_fix: {regex: replacement}` renames parts.
4. **Build and look:** `python pipeline/build.py <id>`. It prints the card count and word range.
   Open the app and read a few. If the first cards are a preface or contents list, adjust `start`.
5. **Audiobook (optional):** `python pipeline/librivox.py --search "Title" "Author"`. Check the
   translator column, then add to the entry:
   ```yaml
   librivox: {id: 1095, map: books, skip: ['^Introduction$']}
   ```
   `map` options are `books` ("Chapter 4" → Book IV), `numrange` ("Aphorisms 22–40" → sections
   22–40), `parts` (an explicit table) or `fraction` (approximate, by running time). Then run
   `python pipeline/librivox.py`. It refuses a recording whose translator differs from yours.

**How cards are cut:** numbered sections stay whole up to 240 words, so a thought isn't split.
Otherwise paragraphs are packed into 80–200-word cards, and a paragraph over 200 words is cut
at sentence ends. Short leftovers are folded into the neighbouring card. Each card's title is its
heading if it has one, otherwise its first line.

**Harvard Classics from the scans:** every printed page has a running head: the work's title on
odd pages, the author on even pages. `pipeline/hc_ocr.py` uses those heads to find where each work
starts and ends inside a volume, removes heads and page numbers, rejoins words and paragraphs split
across pages, and rebuilds verse stanzas. `python pipeline/hc_ocr.py --plan 36` shows what it finds
in vol. 36. To change titles, authors or translators, or to merge or drop works, edit
`library/hc_ocr.yaml`, then run `python pipeline/hc_ocr.py --write` and `python pipeline/build.py`.

**Read in context** rebuilds the book from its cards in order, since the cards together are the
whole text, so nothing is stored twice.

**Themes:** edit `library/themes.yaml` (e.g. add `grief: [grie*, mourn*, sorrow*]`) and run
`python pipeline/build.py`. A trailing `*` matches any ending.

---

## Add a podcast feed

**Most feeds:** in the app, **Listen → paste the RSS URL → Add.** Episodes stream from the
publisher's own server, with their title, description and a link back. Nothing is downloaded,
transcribed or turned into cards (Tier C).

**If the app says the server "blocks in-browser reading":** many hosts don't let other websites
read their feed (a browser rule called CORS). Add the URL to `library/feeds.yaml` and run
`python pipeline/feeds.py`. It saves only the feed's text (titles, descriptions, episode links)
to `app/data/feeds.json`. The included GitHub Action `.github/workflows/feeds.yml` re-runs it
daily, so new episodes appear. The app uses that copy whenever direct reading fails.

**Creative Commons episodes (Tier B):** an episode is treated as CC **only if that episode's own
entry carries a CC license link**. A license on the show's website doesn't count. It's then listed
separately with its license and credit. Follow the license terms (credit the creator; for NC
licenses, no commercial use).

Finding a feed URL: most podcast websites have an "RSS" link. Apple Podcasts links can be
converted with any "Apple Podcasts to RSS" lookup.

---

## Your data

Saves, folders, notes, reading history, podcast subscriptions and settings live in your browser's
storage on that phone only. Use **Saved → Export backup** now and then, and save the file to
iCloud Drive or Google Drive. **Import** can merge a backup into what's there or replace it.
Clearing Safari/Chrome website data, or deleting the home-screen app on iPhone, erases local
data, so export first.

---

## Rules this project follows

- Only public-domain texts: Project Gutenberg, Wikisource, the Internet Archive.
- **US rule used: published before 1930**, for the original *and* the translation. Each work
  records translator, year and source URL.
- Each source is downloaded once and cached. Gutenberg books come from its official mirror
  (`aleph.pglaf.org`), as Gutenberg asks of automated tools, with pauses between requests.
  Wikisource pages are fetched one at a time, a few seconds apart.
- Audio Tier A (LibriVox, US federal) is stored with its rights statement. Tier B (CC) only with an
  episode-level license. Tier C (regular podcasts) is stream-only.
- See `RIGHTS_REPORT.md` for anything that couldn't be verified.
