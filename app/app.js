/* Commonplace — a personal reader of short passages from public-domain books.
 *
 * How it works (no server, no database):
 *  - data/catalog.json lists every work, its source, translator and rights.
 *  - data/cards/<work>.json holds that work's cards, in order: together they ARE the full text
 *    ("read in context" rebuilds the book from them, so nothing is stored twice).
 *  - Everything you do (saves, notes, history, feeds, settings) lives in localStorage
 *    under one key, and can be exported/imported as a JSON file.
 *  - sw.js (service worker) caches the app and any data it has fetched, so it works offline.
 */

const DATA = "data/";
const KEY = "commonplace.v1";
const $ = (s, el = document) => el.querySelector(s);
const view = $("#view");

/* ------------------------------------------------------------------ state */
const DEFAULT_STATE = {
  version: 1,
  folders: [{ id: "saved", name: "Saved" }],
  saves: {},          // cardId -> { folders: [folderId], at }
  notes: {},          // cardId -> { text, at }
  history: [],        // [{ id, at }] newest first
  positions: {},      // workId -> section index you were reading
  feeds: [],          // [{ url, title, description, link, image, fetchedAt, items: [...] }]
  daily: null,        // { date, id }
  settings: { theme: "auto", textSize: 20, rate: 1, voice: "", accent: "", feedTheme: "" },
};
function loadState() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY));
    if (s && s.version === 1) return { ...structuredClone(DEFAULT_STATE), ...s, settings: { ...DEFAULT_STATE.settings, ...s.settings } };
  } catch (e) { /* private mode or corrupt: start fresh */ }
  return structuredClone(DEFAULT_STATE);
}
let state = loadState();
function save() {
  try { localStorage.setItem(KEY, JSON.stringify(state)); }
  catch (e) { toast("Couldn't save — storage is full or blocked. Export a backup."); }
}

/* ------------------------------------------------------------------ data */
let catalog = null;
const cardCache = new Map();
let librivox = null, federal = null, prebuiltFeeds = null;

async function getJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${r.status} ${url}`);
  return r.json();
}
async function loadCatalog() {
  catalog = await getJSON(DATA + "catalog.json");
  catalog.collections = catalog.collections.filter(c => c.works.length);   // hide empty collections
  return catalog;
}
const workById = id => catalog.works.find(w => w.id === id);
async function cardsOf(workId) {
  if (!cardCache.has(workId)) cardCache.set(workId, getJSON(`${DATA}cards/${workId}.json`)
    .then(d => Array.isArray(d) ? d : d.cards.map(c => ({ ...d.meta, ...c })))   // each card gets author, work, translator, source, rights
    .then(async cards => {
      // optional AI "modern reading" for this work (data/summaries/<work>.json); the passage itself is never changed
      const sm = await getJSON(`${DATA}summaries/${workId}.json`).catch(() => null);
      if (sm) cards.forEach(c => { const m = sm.cards?.[c.id]; if (m) c.modern = { ...m, model: sm.model_label }; });
      return cards;
    })
    .catch(e => { cardCache.delete(workId); throw e; }));
  return cardCache.get(workId);
}
async function cardById(id) {
  const i = id.lastIndexOf(":");
  const cards = await cardsOf(id.slice(0, i));
  return cards[Number(id.slice(i + 1)) - 1] || cards.find(c => c.id === id);
}
async function loadLibrivox() {
  if (!librivox) librivox = await getJSON(DATA + "audio/librivox.json").catch(() => ({ works: {} }));
  return librivox;
}
async function loadFederal() {
  if (!federal) federal = await getJSON(DATA + "audio/federal.json").catch(() => ({ items: [] }));
  return federal;
}

/* ------------------------------------------------------------------ helpers */
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const paras = text => text.split(/\n\n+/).map(p => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");   // single \n = verse line
const enc = encodeURIComponent;
function romanToInt(s) {
  if (!s) return null;
  if (/^\d+$/.test(s)) return Number(s);
  const v = { I: 1, V: 5, X: 10, L: 50, C: 100, D: 500, M: 1000 };
  const u = String(s).toUpperCase();
  if (![...u].every(c => v[c])) return null;
  let t = 0;
  for (let i = 0; i < u.length; i++) t += v[u[i]] < (v[u[i + 1]] || 0) ? -v[u[i]] : v[u[i]];
  return t;
}
function hash32(str) { let h = 2166136261; for (const ch of str) { h ^= ch.codePointAt(0); h = Math.imul(h, 16777619); } return h >>> 0; }
function today() { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; }
function weightedPick(items, weightFn, rnd = Math.random) {
  const total = items.reduce((a, x) => a + weightFn(x), 0);
  let r = rnd() * total;
  for (const x of items) { r -= weightFn(x); if (r <= 0) return x; }
  return items[items.length - 1];
}
function seeded(seed) { let s = seed || 1; return () => ((s = Math.imul(s ^ (s >>> 15), 2246822507) ^ Math.imul(s ^ (s >>> 13), 3266489909)) >>> 0) / 4294967296; }
let toastTimer;
function toast(msg) {
  const t = $("#toast"); t.textContent = msg; t.hidden = false;
  clearTimeout(toastTimer); toastTimer = setTimeout(() => (t.hidden = true), 2600);
}
function rightsBadge(r) {
  if (!r) return "";
  const cls = r.status === "public_domain" ? "pd" : r.status === "cc" ? "cc" : "link";
  const label = r.status === "cc" ? (r.license || "Creative Commons") : (r.label || r.status);
  return `<span class="rights ${cls}" title="${esc(r.basis || "")}">${esc(label)}</span>`;
}
const ICON = {
  save: '<svg viewBox="0 0 24 24"><path d="M6 3h12v18l-6-4-6 4z"/></svg>',
  note: '<svg viewBox="0 0 24 24"><path d="M4 20h4l10-10-4-4L4 16z"/><path d="M13 7l4 4"/></svg>',
  share: '<svg viewBox="0 0 24 24"><path d="M12 3v12M7 8l5-5 5 5"/><path d="M5 13v6h14v-6"/></svg>',
  context: '<svg viewBox="0 0 24 24"><path d="M3 5h6a3 3 0 013 3v12a2 2 0 00-2-2H3zM21 5h-6a3 3 0 00-3 3v12a2 2 0 012-2h7z"/></svg>',
  speak: '<svg viewBox="0 0 24 24"><path d="M4 9v6h4l5 4V5L8 9z"/><path d="M16 9a4 4 0 010 6M18.5 6.5a8 8 0 010 11"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><rect x="6" y="6" width="12" height="12" rx="2"/></svg>',
  listen: '<svg viewBox="0 0 24 24"><path d="M4 14v-2a8 8 0 0116 0v2"/><rect x="3" y="14" width="4" height="6" rx="1"/><rect x="17" y="14" width="4" height="6" rx="1"/></svg>',
  chev: '<svg class="chev" viewBox="0 0 24 24"><path d="M9 5l7 7-7 7"/></svg>',
  play: '<svg viewBox="0 0 24 24"><path d="M7 4l13 8-13 8z"/></svg>',
};

/* ------------------------------------------------------------------ card UI */
function lvMatch(card) {
  // Which LibriVox section (if any) covers this card? Matched by part ("Book IV", "Letter 12") or whole work.
  const rec = librivox?.works?.[card.work_id];
  if (!rec) return null;
  const idx = Number(card.id.slice(card.id.lastIndexOf(":") + 1)) - 1;
  for (const s of rec.sections) {
    const r = s.match?.cards;                        // [first, last] card index, built by pipeline/librivox.py
    if (r && idx >= r[0] && idx <= r[1]) return { rec, s };
  }
  return null;
}

function modernHTML(plain, today, model, open = false) {
  return `<details class="modern"${open ? " open" : ""}><summary>Modern reading <span class="ai-tag">AI · ${esc(model || "")}</span></summary>
    ${plain ? `<p><b>In plain English.</b> ${esc(plain)}</p>` : ""}${today ? `<p><b>Use it today.</b> ${esc(today)}</p>` : ""}
    <p class="small muted">Written by an AI model from the passage above. The original text is what the author wrote.</p></details>`;
}

function cardHTML(card, opts = {}) {
  const saved = !!state.saves[card.id];
  const note = state.notes[card.id]?.text;
  const lv = lvMatch(card);
  const speaking = tts.current === card.id;
  const clamp = opts.full ? "" : card.words > 150 ? " clamp" : "";
  const tr = card.translator && !/^none/i.test(card.translator) ? `tr. ${esc(card.translator)}${card.translation_year ? ` (${card.translation_year})` : ""}` : "";
  return `<article class="card${opts.daily ? " daily" : ""}" data-card="${esc(card.id)}">
    ${opts.daily ? `<div class="eyebrow">Card of the day · ${new Date().toLocaleDateString(undefined, { weekday: "long", month: "short", day: "numeric" })}</div>` : ""}
    <div class="card-meta"><b>${esc(card.author)}</b><span>${esc(card.work)}</span>${card.loc ? `<span>${esc(card.loc)}</span>` : ""}</div>
    <h2 class="card-title">${esc(card.title)}</h2>
    <div class="passage${clamp}">${paras(card.text)}</div>
    ${clamp ? `<button class="more-btn" data-act="expand">Read more</button>` : ""}
    ${card.modern ? modernHTML(card.modern.plain_english, card.modern.use_today, card.modern.model) : ""}
    ${note ? `<div class="note">${esc(note)}</div>` : ""}
    ${card.tags?.length ? `<div class="tags">${card.tags.map(t => `<a class="tag" href="#/search?theme=${enc(t)}">${esc(t)}</a>`).join("")}</div>` : ""}
    <div class="provenance">${rightsBadge(card.rights)}${tr}${tr ? " · " : ""}${card.rights?.ocr ? `<span title="Text from the OCR of the 1909–10 printed volume; may contain scanning errors">scan text</span> · ` : ""}<a href="${esc(card.source_url)}" target="_blank" rel="noopener">source</a></div>
    <div class="actions">
      <button class="act${saved ? " on" : ""}" data-act="save" aria-label="Save">${ICON.save}<span>${saved ? "Saved" : "Save"}</span></button>
      <button class="act${note ? " on" : ""}" data-act="note" aria-label="Note">${ICON.note}<span>Note</span></button>
      <button class="act" data-act="share" aria-label="Share">${ICON.share}<span>Share</span></button>
      <button class="act" data-act="context" aria-label="Read in context">${ICON.context}<span>Context</span></button>
      <button class="act${speaking ? " on" : ""}" data-act="speak" aria-label="Read aloud">${speaking ? ICON.stop : ICON.speak}<span>${speaking ? "Stop" : "Aloud"}</span></button>
      ${lv ? `<button class="act" data-act="listen" aria-label="Listen to this chapter">${ICON.listen}<span>Chapter</span></button>` : ""}
    </div>
  </article>`;
}

async function refreshCard(id) {
  const card = await cardById(id);
  document.querySelectorAll(`[data-card="${CSS.escape(id)}"]`).forEach(el => {
    const daily = el.classList.contains("daily");
    const full = !el.querySelector(".passage.clamp");
    el.outerHTML = cardHTML(card, { daily, full });
  });
}

// One click handler for every card action on every screen (event delegation).
view.addEventListener("click", async e => {
  const btn = e.target.closest("[data-act]");
  if (!btn) return;
  const el = btn.closest("[data-card]");
  const id = el?.dataset.card;
  const act = btn.dataset.act;
  if (act === "expand") { el.querySelector(".passage").classList.remove("clamp"); btn.remove(); return; }
  if (!id) return;
  const card = await cardById(id);
  if (act === "save") return openSaveSheet(card);
  if (act === "note") return openNoteSheet(card);
  if (act === "share") return shareCard(card);
  if (act === "context") { markRead(id); location.hash = `#/read/${enc(card.work_id)}?c=${Number(id.slice(id.lastIndexOf(":") + 1)) - 1}`; return; }
  if (act === "speak") return tts.toggle(card);
  if (act === "listen") { const m = lvMatch(card); if (m) playAudio(m.s.url, m.s.title, `${m.rec.title} · LibriVox (public domain) · read by ${m.s.reader || m.rec.readers || "volunteer"}`); }
});

function citation(card) {
  const tr = card.translator && !/^none/i.test(card.translator) ? `, tr. ${card.translator}${card.translation_year ? ` (${card.translation_year})` : ""}` : "";
  return `— ${card.author}, ${card.work}${card.loc ? ` (${card.loc})` : ""}${tr}. ${card.rights?.label || ""}. ${card.source_url}`;
}
async function shareCard(card) {
  // Passage + source first, then the AI modern reading (labelled as AI so it's never mistaken for the original)
  const m = card.modern;
  const modern = m && (m.plain_english || m.use_today)
    ? `\n\n— Modern reading (AI summary, ${m.model || "AI"}) —` +
      (m.plain_english ? `\n\nIn plain English: ${m.plain_english}` : "") +
      (m.use_today ? `\n\nUse it today: ${m.use_today}` : "")
    : "";
  const text = `${card.text}\n\n${citation(card)}${modern}`;
  try {
    if (navigator.share) { await navigator.share({ title: card.title, text }); return; }
  } catch (e) { if (e.name === "AbortError") return; }
  try { await navigator.clipboard.writeText(text); toast("Copied to clipboard"); }
  catch { toast("Sharing isn't available here"); }
}

/* ---------- bottom sheet (save to folders, notes) */
function openSheet(html, onReady) {
  const sh = $("#sheet"); $(".sheet-body", sh).innerHTML = html; sh.hidden = false;
  const close = () => { sh.hidden = true; $(".sheet-body", sh).innerHTML = ""; };
  sh.onclick = e => { if (e.target.closest("[data-close]")) close(); };
  onReady?.($(".sheet-body", sh), close);
}
function openSaveSheet(card) {
  const cur = new Set(state.saves[card.id]?.folders || []);
  const isNew = !state.saves[card.id];
  if (isNew) cur.add("saved");
  const render = () => state.folders.map(f => `<label class="check"><input type="checkbox" value="${esc(f.id)}" ${cur.has(f.id) ? "checked" : ""}>${esc(f.name)}</label>`).join("");
  openSheet(`<h3>Save to…</h3><div id="fl">${render()}</div>
    <div class="btn-row"><input type="text" id="newF" placeholder="New folder name" style="flex:1"><button class="btn" id="addF">Add</button></div>
    <div class="btn-row"><button class="btn primary" id="done" style="flex:1">Done</button>${!isNew ? `<button class="btn" id="unsave">Remove</button>` : ""}</div>`,
    (body, close) => {
      body.addEventListener("change", e => { if (e.target.type === "checkbox") e.target.checked ? cur.add(e.target.value) : cur.delete(e.target.value); });
      $("#addF", body).onclick = () => {
        const name = $("#newF", body).value.trim(); if (!name) return;
        const id = "f" + Date.now().toString(36);
        state.folders.push({ id, name }); cur.add(id); save();
        $("#fl", body).innerHTML = render(); $("#newF", body).value = "";
      };
      $("#done", body).onclick = () => {
        if (cur.size) state.saves[card.id] = { folders: [...cur], at: state.saves[card.id]?.at || Date.now() };
        else delete state.saves[card.id];
        save(); close(); refreshCard(card.id); toast(cur.size ? "Saved" : "Removed");
      };
      const un = $("#unsave", body);
      if (un) un.onclick = () => { delete state.saves[card.id]; save(); close(); refreshCard(card.id); toast("Removed"); };
    });
}
function openNoteSheet(card) {
  const cur = state.notes[card.id]?.text || "";
  openSheet(`<h3>Note on “${esc(card.title)}”</h3><p class="small muted">${esc(card.author)} · ${esc(card.work)} ${esc(card.loc)}</p>
    <textarea id="nt" placeholder="Your thoughts…">${esc(cur)}</textarea>
    <div class="btn-row"><button class="btn primary" id="ok" style="flex:1">Save note</button>${cur ? `<button class="btn" id="del">Delete</button>` : ""}<button class="btn" data-close>Cancel</button></div>`,
    (body, close) => {
      setTimeout(() => $("#nt", body).focus(), 50);
      $("#ok", body).onclick = () => {
        const t = $("#nt", body).value.trim();
        if (t) state.notes[card.id] = { text: t, at: Date.now() }; else delete state.notes[card.id];
        save(); close(); refreshCard(card.id);
      };
      const d = $("#del", body); if (d) d.onclick = () => { delete state.notes[card.id]; save(); close(); refreshCard(card.id); };
    });
}

/* ---------- read aloud: the phone's own text-to-speech (free, offline on most phones) */
const tts = {
  current: null,
  toggle(card) {
    if (!("speechSynthesis" in window)) return toast("Read-aloud isn't supported on this browser");
    if (this.current === card.id) return this.stop();
    this.stop();
    this.current = card.id; refreshCard(card.id); markRead(card.id);
    // Speak in sentence-sized chunks: long single utterances get cut off on iOS.
    const chunks = `${card.title}. ${card.text}`.replace(/\n+/g, " ").match(/[^.!?;:]+[.!?;:]*\s*/g) || [card.text];
    const voice = speechSynthesis.getVoices().find(v => v.name === state.settings.voice);
    chunks.forEach((c, i) => {
      const u = new SpeechSynthesisUtterance(c.trim());
      u.rate = state.settings.rate || 1;
      if (voice) { u.voice = voice; u.lang = voice.lang; }
      else if (state.settings.accent) u.lang = state.settings.accent;   // "Phone default" in the chosen accent
      if (i === chunks.length - 1) u.onend = () => { if (this.current === card.id) { this.current = null; refreshCard(card.id); } };
      speechSynthesis.speak(u);
    });
  },
  stop() {
    const was = this.current; this.current = null;
    if ("speechSynthesis" in window) speechSynthesis.cancel();
    if (was) refreshCard(was);
  },
};

/* ---------- audio player (streams from the publisher's / archive's server) */
function playAudio(url, title, sub) {
  const p = $("#player"), a = $("#audio");
  tts.stop();
  $("#playerTitle").textContent = title; $("#playerSub").textContent = sub || "";
  if (a.src !== url) a.src = url;
  p.hidden = false; document.body.classList.add("has-player");
  a.play().catch(() => {});
  if ("mediaSession" in navigator) navigator.mediaSession.metadata = new MediaMetadata({ title, artist: sub || "" });
}
$("#playerClose").onclick = () => { const a = $("#audio"); a.pause(); a.removeAttribute("src"); a.load(); $("#player").hidden = true; document.body.classList.remove("has-player"); };

/* ---------- reading history */
function markRead(id) {
  const h = state.history;
  if (h[0]?.id === id) return;
  state.history = [{ id, at: Date.now() }, ...h.filter(x => x.id !== id)].slice(0, 1000);
  save();
}
const seenObserver = "IntersectionObserver" in window ? new IntersectionObserver(entries => {
  for (const en of entries) {
    const el = en.target;
    if (en.isIntersecting) el._t = setTimeout(() => { markRead(el.dataset.card); seenObserver.unobserve(el); }, 2500);
    else clearTimeout(el._t);
  }
}, { threshold: 0.6 }) : null;
function observeCards(root) { if (seenObserver) root.querySelectorAll("[data-card]").forEach(el => seenObserver.observe(el)); }

/* ------------------------------------------------------------------ router */
const routes = [
  [/^#\/feed$/, feedView, "Feed", "feed"],
  [/^#\/library$/, libraryView, "Library", "library"],
  [/^#\/c\/([^/?]+)$/, collectionView, null, "library"],
  [/^#\/hc$/, harvardView, "Harvard Classics", "library"],
  [/^#\/author\/([^?]+)$/, authorView, null, "library"],
  [/^#\/work\/([^/?]+)$/, workView, null, "library"],
  [/^#\/read\/([^/?]+)/, readerView, null, "library"],
  [/^#\/card\/([^?]+)$/, singleCardView, "Card", null],
  [/^#\/saved$/, savedView, "Saved", "saved"],
  [/^#\/folder\/([^?]+)$/, folderView, null, "saved"],
  [/^#\/notes$/, notesView, "My notes", "saved"],
  [/^#\/history$/, historyView, "Reading history", "saved"],
  [/^#\/listen$/, listenView, "Listen", "listen"],
  [/^#\/lv\/([^?]+)$/, librivoxView, null, "listen"],
  [/^#\/pod\/(\d+)$/, podcastView, null, "listen"],
  [/^#\/search/, searchView, "Search", "search"],
  [/^#\/settings$/, settingsView, "Settings", null],
  [/^#\/sample$/, sampleView, "Summary sample", null],
];
function query() { const q = location.hash.split("?")[1] || ""; return Object.fromEntries(new URLSearchParams(q)); }
function setTitle(t) { $("#screenTitle").textContent = t; document.title = t === "Commonplace" ? t : `${t} · Commonplace`; }
let navToken = 0;
async function route() {
  const h = location.hash || "#/feed";
  const path = h.split("?")[0];
  const hit = routes.find(([re]) => re.test(path)) || routes[0];
  const m = path.match(hit[0]) || [];
  document.querySelectorAll(".tabbar a").forEach(a => a.classList.toggle("active", a.dataset.tab === hit[3]));
  $("#backBtn").hidden = [feedView, libraryView, savedView, listenView, searchView].includes(hit[1]);
  setTitle(hit[2] || "Commonplace");
  const token = ++navToken;
  view.innerHTML = `<div class="spinner">Loading…</div>`;
  try {
    await hit[1]({ params: m.slice(1).map(decodeURIComponent), q: query(), token });
  } catch (e) {
    console.error(e);
    if (token === navToken) view.innerHTML = `<div class="empty">Couldn't load this.<br><span class="small">${esc(e.message)}</span><br><br>If you're offline, open this screen once while online so it's cached.</div>`;
  }
  if (!h.includes("/read/")) window.scrollTo(0, 0);
  view.focus({ preventScroll: true });
}
$("#backBtn").onclick = () => (history.length > 1 ? history.back() : (location.hash = "#/feed"));
$("#settingsBtn").onclick = () => (location.hash = "#/settings");
addEventListener("hashchange", () => { tts.stop(); route(); });

/* ------------------------------------------------------------------ FEED */
function featuredCollection() { return catalog.collections.find(c => c.featured && c.works.length) || catalog.collections.find(c => c.works.length); }
async function dailyCard() {
  const d = today();
  if (state.daily?.date === d) { const c = await cardById(state.daily.id).catch(() => null); if (c) return c; }
  const rnd = seeded(hash32(d));
  const col = featuredCollection();
  const works = col.works.map(workById).filter(Boolean);
  const w = weightedPick(works, x => x.cards, rnd);
  const cards = await cardsOf(w.id);
  const good = cards.filter(c => c.words >= 40 && c.words <= 180);
  const card = (good.length ? good : cards)[Math.floor(rnd() * (good.length || cards.length))];
  state.daily = { date: d, id: card.id }; save();
  return card;
}
const shownThisSession = new Set();
async function nextFeedCard(theme) {
  const cols = catalog.collections.filter(c => c.works.length);
  for (let tries = 0; tries < 12; tries++) {
    const col = weightedPick(cols, c => c.weight || 1);
    let works = col.works.map(workById).filter(Boolean);
    if (theme) works = works.filter(w => w.themes?.includes(theme));
    if (!works.length) continue;
    if (col.group_by === "stance") {
      // balanced: pick a side first (equal odds), then a speech from that side
      const sides = [...new Set(works.map(w => w.stance))];
      const side = sides[Math.floor(Math.random() * sides.length)];
      works = works.filter(w => w.stance === side);
    }
    const w = weightedPick(works, x => Math.sqrt(x.cards));     // bigger books a bit more often
    let cards = await cardsOf(w.id);
    if (theme) cards = cards.filter(c => c.tags.includes(theme));
    const recent = new Set(state.history.slice(0, 300).map(h => h.id));
    const fresh = cards.filter(c => !shownThisSession.has(c.id) && !recent.has(c.id));
    const pool = fresh.length ? fresh : cards.filter(c => !shownThisSession.has(c.id));
    if (!pool.length) continue;
    const c = pool[Math.floor(Math.random() * pool.length)];
    shownThisSession.add(c.id);
    return c;
  }
  return null;
}
async function feedView({ token }) {
  await loadLibrivox();
  const theme = state.settings.feedTheme;
  const daily = await dailyCard();
  shownThisSession.add(daily.id);
  if (token !== navToken) return;
  view.innerHTML = `
    <div class="pill-row" id="themes"><button class="pill${!theme ? " on" : ""}" data-theme="">Everything</button>
      ${catalog.themes.map(t => `<button class="pill${theme === t ? " on" : ""}" data-theme="${esc(t)}">${esc(t)}</button>`).join("")}</div>
    ${theme ? "" : cardHTML(daily, { daily: true })}
    <div id="stream"></div><div class="sentinel" id="sentinel"></div>`;
  $("#themes").onclick = e => {
    const b = e.target.closest("[data-theme]"); if (!b) return;
    state.settings.feedTheme = b.dataset.theme; save(); route();
  };
  const stream = $("#stream");
  let busy = false;
  async function more(n = 6) {
    if (busy) return; busy = true;
    for (let i = 0; i < n; i++) {
      const c = await nextFeedCard(theme);
      if (token !== navToken) return;
      if (!c) { if (!stream.children.length) stream.innerHTML = `<div class="empty">No cards for “${esc(theme)}” yet.</div>`; break; }
      stream.insertAdjacentHTML("beforeend", cardHTML(c));
      observeCards(stream.lastElementChild.parentElement);
    }
    busy = false;
  }
  await more();
  observeCards(view);
  new IntersectionObserver(es => { if (es[0].isIntersecting && token === navToken) more(); }, { rootMargin: "800px" }).observe($("#sentinel"));
}

/* ------------------------------------------------------------------ LIBRARY */
const STANCE = { for: "The case for government", "against-overreach": "Warnings against overreach", both: "Weighing both" };

function workRow(w) {
  const tr = w.translator && !/^none/i.test(w.translator) ? ` · tr. ${esc(w.translator)}` : "";
  return `<a class="row" href="#/work/${enc(w.id)}"><div class="grow"><div class="t">${esc(w.title)}</div>
    <div class="s">${esc(w.author)}${tr}</div><div class="s">${rightsBadge(w.rights)}${w.cards} cards</div></div>${ICON.chev}</a>`;
}
async function libraryView({ q }) {
  const tab = q.tab || "collections";
  const pills = ["collections", "authors", "works"].map(t => `<a class="pill${t === tab ? " on" : ""}" href="#/library?tab=${t}">${t[0].toUpperCase() + t.slice(1)}</a>`).join("");
  let body = "";
  if (tab === "collections") {
    const cols = [...catalog.collections].sort((a, b) => (b.featured ? 1 : 0) - (a.featured ? 1 : 0));
    body = cols.map(c => {
      const ws = c.works.map(workById).filter(Boolean);
      return `<a class="coll-card${c.featured ? " featured" : ""}" href="#/c/${enc(c.id)}">
        ${c.featured ? `<div class="eyebrow">Featured</div>` : ""}<div class="t">${esc(c.name)}</div>
        <div class="muted small">${esc(c.description)}</div>
        <div class="small muted" style="margin-top:6px">${ws.length} works · ${ws.reduce((a, w) => a + w.cards, 0).toLocaleString()} cards</div></a>`;
    }).join("");
    if (catalog.harvard_classics) body += `<a class="row" href="#/hc"><div class="grow"><div class="t">The Five Foot Shelf — all 51 volumes</div><div class="s">What's in the library, what's coming, where each text comes from</div></div>${ICON.chev}</a>`;
  } else if (tab === "authors") {
    const by = {};
    catalog.works.forEach(w => (by[w.author] ||= []).push(w));
    body = `<ul class="list">${Object.keys(by).sort((a, b) => a.localeCompare(b)).map(a => `<li><a class="row" href="#/author/${enc(a)}"><div class="grow"><div class="t">${esc(a)}</div><div class="s">${by[a].length} work${by[a].length > 1 ? "s" : ""} · ${by[a].reduce((x, w) => x + w.cards, 0)} cards</div></div>${ICON.chev}</a></li>`).join("")}</ul>`;
  } else {
    body = [...catalog.works].sort((a, b) => a.title.localeCompare(b.title)).map(workRow).join("");
  }
  view.innerHTML = `<div class="pill-row">${pills}</div>${body}`;
}
async function collectionView({ params: [id] }) {
  const c = catalog.collections.find(x => x.id === id);
  setTitle(c.name);
  const ws = c.works.map(workById).filter(Boolean);
  const groups = {};
  if (c.group_by === "stance") {
    // in date order within each side
    for (const s of Object.keys(STANCE)) groups[STANCE[s]] = ws.filter(w => w.stance === s).sort((a, b) => (a.translation_year || 0) - (b.translation_year || 0));
  } else {
    ws.forEach(w => (groups[w.author] ||= []).push(w));
  }
  view.innerHTML = `<p class="muted">${esc(c.description)}</p>
    ${c.themes ? `<div class="tags">${c.themes.map(t => `<a class="tag" href="#/search?theme=${enc(t)}&col=${enc(c.id)}">${esc(t)}</a>`).join("")}</div>` : ""}
    ${id === "harvard" ? `<a class="btn block" href="#/hc">See all 51 volumes</a>` : ""}
    ${Object.entries(groups).filter(([, l]) => l.length).map(([a, list]) => `<h3>${esc(a)} <span class="muted small">(${list.length})</span></h3>${list.map(workRow).join("")}`).join("")}`;
}
async function authorView({ params: [a] }) {
  setTitle(a);
  view.innerHTML = catalog.works.filter(w => w.author === a).map(workRow).join("");
}
async function workView({ params: [id] }) {
  const w = workById(id);
  setTitle(w.title);
  const [cards, lv] = await Promise.all([cardsOf(id), loadLibrivox()]);
  const rec = lv.works[id];
  const pos = state.positions[id];
  const r = w.rights;
  view.innerHTML = `
    <div class="eyebrow">${esc(w.author)}</div><h2 style="margin-top:4px">${esc(w.title)}</h2>
    <div class="banner small">
      ${rightsBadge(r)} <b>${esc(r.label)}</b> — ${esc(r.basis || "")}${r.license ? `<br>License: ${esc(r.license)}` : ""}<br>
      ${w.translator && !/^none/i.test(w.translator) ? `Translator: <b>${esc(w.translator)}</b>${w.translation_year ? `, ${w.translation_year}` : ""}<br>` : ""}
      ${w.translation_note ? `${esc(w.translation_note)}<br>` : ""}
      ${w.harvard_volume ? `Harvard Classics, Vol. ${w.harvard_volume}<br>` : ""}
      ${w.stance ? `Stance: <b>${esc(STANCE[w.stance] || w.stance)}</b><br>` : ""}
      Source: <a href="${esc(w.source.url)}" target="_blank" rel="noopener">${esc(w.source.url.replace(/^https:\/\//, ""))}</a>
    </div>
    <div class="btn-row">
      <a class="btn primary" href="#/read/${enc(id)}?c=${pos ?? 0}">${pos ? "Continue reading" : "Read full text"}</a>
      ${rec ? `<a class="btn" href="#/lv/${enc(id)}">${ICON.listen} Audiobook</a>` : ""}
    </div>
    <h3>${cards.length} cards</h3>
    <ul class="list" id="cl">${cards.slice(0, 150).map(c => `<li><a class="row" href="#/card/${enc(c.id)}"><div class="grow"><div class="t">${esc(c.title)}</div><div class="s">${esc(c.loc)}${c.tags.length ? " · " + esc(c.tags.join(", ")) : ""}</div></div>${state.saves[c.id] ? ICON.save : ""}</a></li>`).join("")}</ul>
    ${cards.length > 150 ? `<button class="btn block" id="all">Show all ${cards.length}</button>` : ""}`;
  const all = $("#all");
  if (all) all.onclick = () => { $("#cl").innerHTML = cards.map(c => `<li><a class="row" href="#/card/${enc(c.id)}"><div class="grow"><div class="t">${esc(c.title)}</div><div class="s">${esc(c.loc)}</div></div></a></li>`).join(""); all.remove(); };
}
async function harvardView() {
  const hc = catalog.harvard_classics;
  view.innerHTML = `<p class="muted small">Every volume of the 1909–10 printing, with what's in this library. Works marked “scan text” come from the OCR of the printed volume and may contain scanning errors.</p>` + hc.volumes.map(v => {
    const ws = catalog.works.filter(w => w.harvard_volume === v.volume);
    const status = ws.length ? ["in", `${ws.length} work${ws.length > 1 ? "s" : ""}`] : v.volume === 50 ? ["missing", "Reference volume"] : ["missing", "Not yet added"];
    return `<details class="ep"><summary><span class="t">Vol. ${v.volume}. ${esc(v.title)}</span> <span class="vol-status ${status[0]}">${status[1]}</span></summary>
      <ul class="list">${ws.map(w => `<li><a class="row" href="#/work/${enc(w.id)}"><div class="grow"><div class="t">${esc(w.title)}</div>
        <div class="s">${esc(w.author)}${w.translator && !/^(none|as printed)/i.test(w.translator) ? ` · tr. ${esc(w.translator)}` : ""}</div>
        <div class="s">${w.rights.ocr ? "Scan text" : "Proofread text"} · ${w.cards} cards</div></div>${ICON.chev}</a></li>`).join("")}</ul>
      ${v.scan ? `<p class="small">Printed volume: <a href="https://archive.org/details/${esc(v.scan)}" target="_blank" rel="noopener">archive.org/details/${esc(v.scan)}</a> ${rightsBadge({ status: "public_domain", label: "Public domain", basis: "Published 1909–1910" })}</p>` : ""}
    </details>`;
  }).join("");
}

/* ---------- reader: the full text, rebuilt from the work's cards in order, opened at one card */
async function readerView({ params: [id], q, token }) {
  const w = workById(id);
  setTitle(w.title);
  const cards = await cardsOf(id);
  if (token !== navToken) return;
  let c = q.c != null ? Number(q.c) : null;                       // target card (0-based)
  if (c == null && q.s != null) c = Math.max(0, cards.findIndex(k => k.sec >= Number(q.s)));
  const start = c ?? 0;
  let lo = Math.max(0, start - 20), hi = Math.min(cards.length, start + 60);
  const cardHTMLr = (i) => {
    const k = cards[i], prev = cards[i - 1];
    const head = k.part && k.part !== prev?.part ? `<div class="part-head">${esc(k.part)}</div>` : "";
    const sub = k.section && (k.section !== prev?.section || k.part !== prev?.part) ? `<div class="sec-head">§${esc(k.section)}</div>` : "";
    const body = k.text.split(/\n\n+/).map(p => `<p>${esc(p).replace(/\n/g, "<br>")}</p>`).join("");
    return `<section data-c="${i}">${head}${sub}${i === c ? `<div class="hl"><mark>${body}</mark></div>` : body}</section>`;
  };
  const range = (x, y) => Array.from({ length: y - x }, (_, k) => cardHTMLr(x + k)).join("");
  view.innerHTML = `<div class="reader">
    <div class="small muted">${esc(w.author)}${w.translator && !/^(none|as printed)/i.test(w.translator) ? ` · tr. ${esc(w.translator)}` : ""} · ${rightsBadge(w.rights)}</div>
    ${lo > 0 ? `<button class="btn block" id="earlier">Show earlier</button>` : ""}
    <div class="passage" id="txt">${range(lo, hi)}</div>
    ${hi < cards.length ? `<button class="btn block" id="later">Show more</button>` : `<p class="muted small">— End —  <a href="${esc(w.source.url)}" target="_blank" rel="noopener">Source</a></p>`}
  </div>`;
  const txt = $("#txt");
  const later = $("#later"), earlier = $("#earlier");
  if (later) later.onclick = () => { const nhi = Math.min(cards.length, hi + 80); txt.insertAdjacentHTML("beforeend", range(hi, nhi)); watch(hi, nhi); hi = nhi; if (hi >= cards.length) later.remove(); };
  if (earlier) earlier.onclick = () => { const nlo = Math.max(0, lo - 40); const y = document.documentElement.scrollHeight; txt.insertAdjacentHTML("afterbegin", range(nlo, lo)); window.scrollBy(0, document.documentElement.scrollHeight - y); watch(nlo, lo); lo = nlo; if (!lo) earlier.remove(); };
  const target = $(`section[data-c="${start}"]`);
  requestAnimationFrame(() => target?.scrollIntoView({ block: c != null ? "center" : "start" }));
  // remember where you were (the top-most visible card)
  const io = new IntersectionObserver(es => {
    for (const e of es) if (e.isIntersecting) { state.positions[id] = Number(e.target.dataset.c); save(); }
  }, { rootMargin: "0px 0px -70% 0px" });
  const watch = (x, y) => { for (let i = x; i < y; i++) { const el = $(`section[data-c="${i}"]`); if (el) io.observe(el); } };
  setTimeout(() => watch(lo, hi), 600);
}

async function singleCardView({ params: [id] }) {
  await loadLibrivox();
  const card = await cardById(id);
  const cards = await cardsOf(card.work_id);
  const i = cards.indexOf(card);
  setTitle(card.work);
  view.innerHTML = cardHTML(card, { full: true }) + `<div class="btn-row">
    ${i > 0 ? `<a class="btn" style="flex:1" href="#/card/${enc(cards[i - 1].id)}">‹ Previous</a>` : ""}
    ${i < cards.length - 1 ? `<a class="btn" style="flex:1" href="#/card/${enc(cards[i + 1].id)}">Next ›</a>` : ""}</div>
    <a class="btn block" href="#/work/${enc(card.work_id)}">About this work</a>`;
  markRead(id);
}

/* ------------------------------------------------------------------ SAVED */
async function savedView() {
  const counts = {};
  Object.values(state.saves).forEach(s => s.folders.forEach(f => (counts[f] = (counts[f] || 0) + 1)));
  view.innerHTML = `
    <ul class="list">${state.folders.map(f => `<li><a class="row" href="#/folder/${enc(f.id)}"><div class="grow"><div class="t">${esc(f.name)}</div></div><span class="n">${counts[f.id] || 0}</span>${ICON.chev}</a></li>`).join("")}</ul>
    <div class="btn-row"><input type="text" id="nf" placeholder="New folder" style="flex:1"><button class="btn" id="addf">Add</button></div>
    <ul class="list">
      <li><a class="row" href="#/notes"><div class="grow"><div class="t">My notes</div></div><span class="n">${Object.keys(state.notes).length}</span>${ICON.chev}</a></li>
      <li><a class="row" href="#/history"><div class="grow"><div class="t">Reading history</div></div><span class="n">${state.history.length}</span>${ICON.chev}</a></li>
    </ul>
    <h3>Back up</h3>
    <p class="small muted">Your saves, notes and history live only on this phone. Export a file now and then (e.g. to iCloud Drive / Google Drive).</p>
    <div class="btn-row"><button class="btn" id="exp">Export backup</button><label class="btn" style="margin:0">Import backup<input type="file" id="imp" accept="application/json,.json" hidden></label></div>`;
  $("#addf").onclick = () => { const n = $("#nf").value.trim(); if (!n) return; state.folders.push({ id: "f" + Date.now().toString(36), name: n }); save(); route(); };
  $("#exp").onclick = exportBackup;
  $("#imp").onchange = e => importBackup(e.target.files[0]);
}
async function cardsList(ids, empty) {
  if (!ids.length) return `<div class="empty">${empty}</div>`;
  await loadLibrivox();
  const cards = (await Promise.all(ids.map(id => cardById(id).catch(() => null)))).filter(Boolean);
  return cards.map(c => cardHTML(c)).join("");
}
async function folderView({ params: [fid] }) {
  const f = state.folders.find(x => x.id === fid);
  if (!f) { location.hash = "#/saved"; return; }
  setTitle(f.name);
  const ids = Object.entries(state.saves).filter(([, s]) => s.folders.includes(fid)).sort((a, b) => b[1].at - a[1].at).map(([id]) => id);
  view.innerHTML = (await cardsList(ids, "Nothing saved here yet. Tap Save on any card.")) +
    `<div class="btn-row"><button class="btn" id="ren">Rename folder</button>${fid !== "saved" ? `<button class="btn" id="delf">Delete folder</button>` : ""}</div>`;
  $("#ren").onclick = () => { const n = prompt("Folder name", f.name); if (n?.trim()) { f.name = n.trim(); save(); route(); } };
  const d = $("#delf");
  if (d) d.onclick = () => {
    if (!confirm(`Delete “${f.name}”? Cards stay saved in other folders.`)) return;
    state.folders = state.folders.filter(x => x.id !== fid);
    for (const [id, s] of Object.entries(state.saves)) { s.folders = s.folders.filter(x => x !== fid); if (!s.folders.length) delete state.saves[id]; }
    save(); location.hash = "#/saved";
  };
}
async function notesView() {
  const ids = Object.entries(state.notes).sort((a, b) => b[1].at - a[1].at).map(([id]) => id);
  view.innerHTML = await cardsList(ids, "No notes yet. Tap Note on any card.");
}
async function historyView() {
  const items = state.history.slice(0, 60);
  view.innerHTML = (await cardsList(items.map(h => h.id), "Cards you read will show up here.")) +
    (state.history.length ? `<button class="btn block" id="clr">Clear history</button>` : "");
  const c = $("#clr"); if (c) c.onclick = () => { if (confirm("Clear reading history?")) { state.history = []; save(); route(); } };
}
function exportBackup() {
  const blob = new Blob([JSON.stringify({ app: "commonplace", exported: new Date().toISOString(), state }, null, 1)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = `commonplace-backup-${today()}.json`;
  document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
async function importBackup(file) {
  if (!file) return;
  try {
    const data = JSON.parse(await file.text());
    const s = data.state || data;
    if (s.version !== 1 || !s.saves) throw new Error("Not a Commonplace backup");
    const merge = confirm("Merge with what's on this phone?\n\nOK = merge (keeps both)\nCancel = replace everything with the backup");
    if (merge) {
      const ids = new Set(state.folders.map(f => f.id));
      s.folders.forEach(f => { if (!ids.has(f.id)) state.folders.push(f); });
      for (const [id, v] of Object.entries(s.saves)) state.saves[id] = state.saves[id] ? { ...v, folders: [...new Set([...state.saves[id].folders, ...v.folders])] } : v;
      for (const [id, v] of Object.entries(s.notes || {})) if (!state.notes[id] || state.notes[id].at < v.at) state.notes[id] = v;
      const seen = new Set(); state.history = [...state.history, ...(s.history || [])].sort((a, b) => b.at - a.at).filter(h => !seen.has(h.id) && seen.add(h.id)).slice(0, 1000);
      const urls = new Set(state.feeds.map(f => f.url)); (s.feeds || []).forEach(f => { if (!urls.has(f.url)) state.feeds.push(f); });
      Object.assign(state.positions, s.positions || {});
    } else {
      state = { ...structuredClone(DEFAULT_STATE), ...s };
    }
    save(); applySettings(); toast("Backup imported"); route();
  } catch (e) { toast("Import failed: " + e.message); }
}

/* ------------------------------------------------------------------ SEARCH */
async function searchView({ q, token }) {
  const term = q.q || "", theme = q.theme || "", col = q.col || "";
  view.innerHTML = `<form id="sf"><input type="search" id="si" placeholder="Search every card…" value="${esc(term)}" autocomplete="off" enterkeyhint="search"></form>
    <div class="pill-row"><a class="pill${!col ? " on" : ""}" href="#/search?q=${enc(term)}&theme=${enc(theme)}">All</a>
      ${catalog.collections.map(c => `<a class="pill${col === c.id ? " on" : ""}" href="#/search?q=${enc(term)}&theme=${enc(theme)}&col=${enc(c.id)}">${esc(c.name)}</a>`).join("")}</div>
    <div class="pill-row">${catalog.themes.map(t => `<a class="pill${theme === t ? " on" : ""}" href="#/search?q=${enc(term)}&col=${enc(col)}${theme === t ? "" : `&theme=${enc(t)}`}">${esc(t)}</a>`).join("")}</div>
    <div id="res"></div>`;
  const si = $("#si");
  $("#sf").onsubmit = e => { e.preventDefault(); si.blur(); location.hash = `#/search?q=${enc(si.value.trim())}&theme=${enc(theme)}&col=${enc(col)}`; };
  if (!term && !theme) { si.focus(); $("#res").innerHTML = `<p class="muted small">Search words or phrases across every card (e.g. <i>anger</i>, <i>"short life"</i>), or pick a theme.</p>`; return; }
  $("#res").innerHTML = `<div class="spinner">Searching…</div>`;
  // Terms: words, or "quoted phrases". A card matches if it contains all of them.
  const terms = (term.match(/"[^"]+"|\S+/g) || []).map(t => t.replace(/"/g, "").toLowerCase());
  const works = catalog.works.filter(w => !col || w.collections.includes(col));
  const results = [];
  for (const w of works) {
    const cards = await cardsOf(w.id);
    for (const c of cards) {
      if (theme && !c.tags.includes(theme)) continue;
      const hay = (c.text + " " + c.title + " " + c.author + " " + c.work + " " + (state.notes[c.id]?.text || "")).toLowerCase();
      if (terms.every(t => hay.includes(t))) results.push(c);
    }
    if (token !== navToken) return;
  }
  await loadLibrivox();
  const shown = results.slice(0, 50);
  $("#res").innerHTML = `<p class="small muted">${results.length.toLocaleString()} card${results.length === 1 ? "" : "s"}${results.length > 50 ? " — showing 50" : ""}</p>` + shown.map(c => cardHTML(c)).join("") +
    (results.length > 50 ? `<button class="btn block" id="mr">Show more</button>` : "");
  let n = 50;
  const mr = $("#mr");
  if (mr) mr.onclick = () => { mr.insertAdjacentHTML("beforebegin", results.slice(n, n + 50).map(c => cardHTML(c)).join("")); n += 50; if (n >= results.length) mr.remove(); };
}

/* ------------------------------------------------------------------ LISTEN */
async function listenView() {
  const [lv, fed] = await Promise.all([loadLibrivox(), loadFederal()]);
  const lvWorks = Object.entries(lv.works);
  const ccEps = state.feeds.flatMap((f, fi) => (f.items || []).filter(i => i.license).map(i => ({ ...i, feed: f, fi })));
  view.innerHTML = `
    <h2>Audiobooks</h2>
    <p class="small muted">${rightsBadge({ status: "public_domain", label: "Public domain" })}LibriVox volunteer recordings of books in this library. Each chapter is linked to its text.</p>
    ${lvWorks.length ? lvWorks.map(([id, r]) => `<a class="row" href="#/lv/${enc(id)}"><div class="grow"><div class="t">${esc(r.title)}</div><div class="s">${esc(r.author || "")} · ${r.sections.length} parts${r.translator ? ` · tr. ${esc(r.translator)}` : ""}</div></div>${ICON.chev}</a>`).join("") : `<p class="muted">No recordings matched yet.</p>`}

    <h2>U.S. government recordings</h2>
    <p class="small muted">${rightsBadge({ status: "public_domain", label: "Public domain" })}Works of the U.S. federal government. Each item's rights statement is shown.</p>
    ${fed.items.length ? fed.items.map((it, i) => `<div class="ep"><div class="t">${esc(it.title)}</div><div class="d">${esc(it.description || "")}</div>
      <div class="small">${rightsBadge(it.rights)} ${esc(it.rights?.statement || "")} · <a href="${esc(it.page)}" target="_blank" rel="noopener">${esc(it.publisher)}</a></div>
      ${it.audio ? `<button class="btn" data-fed="${i}">${ICON.play} Play</button>` : ""}</div>`).join("") : `<p class="muted">None added yet.</p>`}

    <h2>Creative Commons audio</h2>
    <p class="small muted">Only episodes that carry their own CC license. Credit and license are shown and must be kept.</p>
    ${ccEps.length ? ccEps.map((e, i) => `<div class="ep"><div class="t">${esc(e.title)}</div><div class="small">${esc(e.feed.title)} · ${rightsBadge({ status: "cc", license: e.licenseName || "CC" })}<a href="${esc(e.license)}" target="_blank" rel="noopener">license</a>${e.link ? ` · <a href="${esc(e.link)}" target="_blank" rel="noopener">episode page</a>` : ""}</div>
      <button class="btn" data-cc="${i}">${ICON.play} Play</button></div>`).join("") : `<p class="muted small">None found in your feeds yet.</p>`}

    <h2>Podcasts</h2>
    <p class="small muted">${rightsBadge({ status: "link_only", label: "Link only" })}Copyrighted shows. Streamed from the publisher's own server with their title, description and a link back — nothing is downloaded, transcribed or turned into cards.</p>
    <form id="af" class="btn-row"><input type="url" id="fu" placeholder="Paste a podcast RSS feed URL" style="flex:1" required><button class="btn primary">Add</button></form>
    <ul class="list">${state.feeds.map((f, i) => `<li><a class="row" href="#/pod/${i}">${f.image ? `<img src="${esc(f.image)}" alt="" width="48" height="48" style="border-radius:8px;object-fit:cover" loading="lazy" referrerpolicy="no-referrer">` : ""}<div class="grow"><div class="t">${esc(f.title || f.url)}</div><div class="s">${(f.items || []).length} episodes${f.error ? " · ⚠ " + esc(f.error) : ""}</div></div>${ICON.chev}</a></li>`).join("")}</ul>`;
  view.querySelectorAll("[data-fed]").forEach(b => b.onclick = () => { const it = fed.items[b.dataset.fed]; playAudio(it.audio, it.title, `${it.publisher} · public domain`); });
  view.querySelectorAll("[data-cc]").forEach(b => b.onclick = () => { const e = ccEps[b.dataset.cc]; playAudio(e.audio, e.title, `${e.feed.title} · ${e.licenseName || "CC"} · ${e.credit || e.feed.title}`); });
  $("#af").onsubmit = async e => {
    e.preventDefault();
    const url = $("#fu").value.trim();
    if (state.feeds.some(f => f.url === url)) return toast("Already added");
    toast("Fetching feed…");
    const f = await fetchFeed(url);
    state.feeds.push(f); save();
    if (f.error) toast(f.error); else toast(`Added “${f.title}”`);
    route();
  };
}
async function librivoxView({ params: [id] }) {
  const lv = await loadLibrivox();
  const r = lv.works[id];
  setTitle(r.title);
  view.innerHTML = `<div class="banner small">${rightsBadge({ status: "public_domain", label: "Public domain" })} ${esc(r.rights || "LibriVox recordings are dedicated to the public domain.")}<br>
    ${r.translator ? `Translation read: ${esc(r.translator)}<br>` : ""}<a href="${esc(r.url)}" target="_blank" rel="noopener">LibriVox page</a>${r.note ? `<br>⚠ ${esc(r.note)}` : ""}</div>
    ${r.sections.map((s, i) => `<div class="ep"><div class="t">${esc(s.title)}</div><div class="small muted">${esc(s.duration || "")}${s.reader ? ` · read by ${esc(s.reader)}` : ""}${s.approx ? " · chapter matching is approximate" : ""}${s.note ? ` · ${esc(s.note)}` : ""}</div>
      <div class="btn-row"><button class="btn" data-i="${i}">${ICON.play} Play</button>${s.read_card != null ? `<a class="btn" href="#/read/${enc(id)}?c=${s.read_card}">Read along</a>` : ""}</div></div>`).join("")}`;
  view.querySelectorAll("[data-i]").forEach(b => b.onclick = () => { const s = r.sections[b.dataset.i]; playAudio(s.url, s.title, `${r.title} · LibriVox · public domain`); });
}

/* ---------- RSS: read the feed in the browser (needs the server to allow it: CORS) */
const CC_RE = /creativecommons\.org\/(licenses|publicdomain)\/([a-z-]+)\/?([\d.]+)?/i;
function ccName(url) { const m = url.match(CC_RE); if (!m) return ""; return m[1] === "publicdomain" ? (m[2] === "zero" ? "CC0" : "Public Domain Mark") : `CC ${m[2].toUpperCase()} ${m[3] || ""}`.trim(); }
function parseFeed(xml, url) {
  const doc = new DOMParser().parseFromString(xml, "text/xml");
  if (doc.querySelector("parsererror")) throw new Error("not a valid RSS feed");
  const ch = doc.querySelector("channel");
  const txt = (el, sel) => el?.getElementsByTagName(sel)[0]?.textContent?.trim() || "";
  const strip = s => { const d = new DOMParser().parseFromString(s, "text/html"); return (d.body.textContent || "").replace(/\s+/g, " ").trim(); };
  const items = [...doc.getElementsByTagName("item")].slice(0, 100).map(it => {
    // Tier B test: a CC license on THIS episode (not just the show)
    const licEl = [...it.getElementsByTagName("*")].find(e => /(^|:)license$/i.test(e.tagName) || /(^|:)rights$/i.test(e.tagName));
    const licText = licEl ? (licEl.getAttribute("rdf:resource") || licEl.getAttribute("href") || licEl.textContent || "") : "";
    const lic = (licText.match(CC_RE) || [""])[0];
    return {
      title: txt(it, "title"), link: txt(it, "link"), date: txt(it, "pubDate"),
      description: strip(txt(it, "description") || txt(it, "itunes:summary")).slice(0, 600),
      audio: it.getElementsByTagName("enclosure")[0]?.getAttribute("url") || "",
      license: lic ? "https://" + lic.replace(/^https?:\/\//, "") : "", licenseName: lic ? ccName(lic) : "",
      credit: txt(it, "itunes:author") || txt(it, "dc:creator"),
    };
  }).filter(i => i.audio);
  return {
    url, title: txt(ch, "title"), description: strip(txt(ch, "description")).slice(0, 800), link: txt(ch, "link"),
    image: ch?.getElementsByTagName("itunes:image")[0]?.getAttribute("href") || txt(ch?.getElementsByTagName("image")[0], "url"),
    fetchedAt: Date.now(), items, error: "",
  };
}
async function fetchFeed(url) {
  try {
    const r = await fetch(url, { mode: "cors" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return parseFeed(await r.text(), url);
  } catch (e) {
    // Many podcast hosts don't allow browser apps to read their feeds (CORS).
    // Fallback: a copy pre-fetched by pipeline/feeds.py (metadata only) — see README.
    if (!prebuiltFeeds) prebuiltFeeds = await getJSON(DATA + "feeds.json").catch(() => ({ feeds: [] }));
    const pre = prebuiltFeeds.feeds.find(f => f.url === url);
    if (pre) return { ...pre, error: "" };
    return { url, title: url, items: [], fetchedAt: Date.now(), error: "This feed's server blocks in-browser reading. Add it to library/feeds.yaml and run pipeline/feeds.py (see README)." };
  }
}
async function podcastView({ params: [i] }) {
  const f = state.feeds[Number(i)];
  setTitle(f.title || "Podcast");
  view.innerHTML = `<div class="banner small">${rightsBadge({ status: "link_only", label: "Link only" })} © the publisher. Streamed from their server; shown with their own title and description.
      ${f.link ? `<br><a href="${esc(f.link)}" target="_blank" rel="noopener">Visit the show's site</a>` : ""}</div>
    <p class="small muted">${esc(f.description || "")}</p>
    <div class="btn-row"><button class="btn" id="rf">Refresh</button><button class="btn" id="rm">Remove feed</button></div>
    ${(f.items || []).map((e, k) => `<div class="ep"><div class="t">${esc(e.title)}</div><div class="small muted">${esc(e.date ? new Date(e.date).toLocaleDateString() : "")}${e.license ? ` · ${rightsBadge({ status: "cc", license: e.licenseName })}` : ""}</div>
      <div class="d">${esc(e.description)}</div><div class="btn-row"><button class="btn" data-k="${k}">${ICON.play} Stream</button>${e.link ? `<a class="btn" href="${esc(e.link)}" target="_blank" rel="noopener">Episode page</a>` : ""}</div></div>`).join("") || `<p class="muted">${esc(f.error || "No episodes.")}</p>`}`;
  view.querySelectorAll("[data-k]").forEach(b => b.onclick = () => { const e = f.items[b.dataset.k]; playAudio(e.audio, e.title, f.title); });
  $("#rf").onclick = async () => { toast("Refreshing…"); state.feeds[Number(i)] = await fetchFeed(f.url); save(); route(); };
  $("#rm").onclick = () => { if (confirm(`Remove ${f.title}?`)) { state.feeds.splice(Number(i), 1); save(); location.hash = "#/listen"; } };
}

/* ------------------------------------------------------------------ AI SUMMARY SAMPLE (compare models) */
async function sampleView() {
  const d = await getJSON(DATA + "summaries/sample.json").catch(() => null);
  if (!d) { view.innerHTML = `<div class="empty">No sample yet. It appears here after <code>python pipeline/summarize.py --sample</code> runs.</div>`; return; }
  await loadLibrivox();
  const models = Object.keys(d.models || {});
  const cost = Object.values(d.usage || {}).map(u => `<li><b>${esc(u.label)}</b>: whole library ≈ $${u.full_library_batch_usd} with the batch discount (sample cost $${u.sample_cost_usd})</li>`).join("");
  const blocks = [];
  for (const id of Object.keys(d.cards)) {
    const card = await cardById(id).catch(() => null);
    if (!card) continue;
    const e = d.cards[id];
    // shuffle model order per card so the position doesn't give the model away
    const order = [...models].sort((a, b) => (hash32(id + a) % 97) - (hash32(id + b) % 97));
    const versions = order.map((m, i) => {
      const s = e.summaries[m] || {};
      return `<div class="version"><div class="eyebrow">Version ${"ABC"[i]} <span class="reveal" data-model="${esc(d.models[m])}">· tap to reveal model</span>${s.words ? ` · ${s.words} words` : ""}</div>
        ${s.error ? `<p class="muted">No summary (${esc(s.error)})</p>` : `<p><b>In plain English.</b> ${esc(s.plain_english || "")}</p><p><b>Use it today.</b> ${esc(s.use_today || "")}</p>`}</div>`;
    }).join("");
    blocks.push(cardHTML(card, { full: true }) + `<div class="compare">${versions}</div>`);
  }
  view.innerHTML = `<div class="banner small">Each card was summarized by three models. The A/B/C order is shuffled on every card; tap “reveal” to see which model wrote it.<ul>${cost}</ul></div>` + blocks.join("");
  view.querySelectorAll(".reveal").forEach(el => el.onclick = () => { el.textContent = "· " + el.dataset.model; });
}

/* ------------------------------------------------------------------ SETTINGS */
function applySettings() {
  const s = state.settings;
  document.documentElement.style.setProperty("--text-size", s.textSize + "px");
  if (s.theme === "auto") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = s.theme;
}
async function settingsView() {
  const s = state.settings;
  // Best voices first (Premium > Enhanced > the rest); Apple's novelty voices hidden.
  const NOVELTY = /^(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Good News|Jester|Organ|Superstar|Trinoids|Whisper|Wobble|Zarvox|Fred|Junior|Kathy|Ralph|Grandma|Grandpa|Eddy|Flo|Reed|Rocko|Sandy|Shelley)\b/i;
  const rank = v => /premium/i.test(v.voiceURI + v.name) ? 0 : /enhanced/i.test(v.voiceURI + v.name) ? 1 : 2;
  const voices = "speechSynthesis" in window ? speechSynthesis.getVoices()
    .filter(v => v.lang.startsWith("en") && !NOVELTY.test(v.name))
    .sort((a, b) => rank(a) - rank(b) || a.name.localeCompare(b.name)) : [];
  const vlabel = v => `${v.name}${rank(v) === 0 && !/premium/i.test(v.name) ? " (Premium)" : rank(v) === 1 && !/enhanced/i.test(v.name) ? " (Enhanced)" : ""} · ${v.lang}`;
  view.innerHTML = `
    <label>Appearance</label>
    <div class="pill-row">${["auto", "light", "dark"].map(t => `<button class="pill${s.theme === t ? " on" : ""}" data-th="${t}">${t === "auto" ? "Match phone" : t[0].toUpperCase() + t.slice(1)}</button>`).join("")}</div>
    <label for="ts">Text size: <span id="tsv">${s.textSize}</span>px</label>
    <input type="range" id="ts" min="16" max="30" step="1" value="${s.textSize}">
    <p class="passage" style="margin-top:6px">You have power over your mind — not outside events.</p>
    <label for="vc">Read-aloud voice</label>
    <select id="vc"><option value="">Phone default</option>${voices.map(v => `<option value="${esc(v.name)}" ${v.name === s.voice ? "selected" : ""}>${esc(vlabel(v))}</option>`).join("")}</select>
    <label for="acc">Accent (used with “Phone default”)</label>
    <select id="acc">${[["", "Phone's choice"], ["en-GB", "British"], ["en-US", "American"], ["en-AU", "Australian"], ["en-IE", "Irish"], ["en-ZA", "South African"], ["en-IN", "Indian"]]
      .map(([k, l]) => `<option value="${k}" ${s.accent === k ? "selected" : ""}>${l}</option>`).join("")}</select>
    <div class="btn-row"><button class="btn" id="vtest">Test voice</button></div>
    <details><summary class="small">Voices this phone gives the app (${"speechSynthesis" in window ? speechSynthesis.getVoices().length : 0})</summary>
      <p class="small muted">Only voices on this list can be used here. Apple doesn't give websites every voice you download (Siri voices and some Premium voices are held back).</p>
      <ul class="small">${("speechSynthesis" in window ? speechSynthesis.getVoices() : []).map(v => `<li>${esc(v.name)} · ${esc(v.lang)}${v.localService ? "" : " · online"}</li>`).join("") || "<li>None reported yet: reopen this screen.</li>"}</ul>
    </details>
    <p class="small muted">Want better voices? iPhone: Settings → Accessibility → Spoken Content → Voices → English, and download a “Premium” or “Enhanced” voice (free, on Wi-Fi). Android: Settings → Text-to-speech → Google → Install voice data. Then reopen this screen.</p>
    <label for="rt">Read-aloud speed: <span id="rtv">${s.rate}</span>×</label>
    <input type="range" id="rt" min="0.6" max="1.6" step="0.1" value="${s.rate}">
    <h3>Offline</h3>
    <p class="small muted">Screens you open are kept for offline use automatically. To keep the whole library on this phone:</p>
    <button class="btn block" id="dl">Download whole library for offline</button><p class="small muted" id="dlst"></p>
    <h3>Backup</h3>
    <div class="btn-row"><button class="btn" id="exp">Export backup</button><label class="btn" style="margin:0">Import backup<input type="file" id="imp" accept="application/json,.json" hidden></label></div>
    <h3>AI modern readings</h3>
    <p class="small muted">Optional plain-English summaries shown under a passage, never instead of it.</p>
    <a class="btn block" href="#/sample">Compare the 50-card sample</a>
    <h3>About the texts</h3>
    <p class="small muted">Every text is public domain in the U.S. (original and translation published before 1930) unless marked otherwise. Each card shows its rights status, translator and source. Built ${esc(catalog.generated)} · ${catalog.works.length} works · ${catalog.works.reduce((a, w) => a + w.cards, 0).toLocaleString()} cards.</p>`;
  view.querySelectorAll("[data-th]").forEach(b => b.onclick = () => { s.theme = b.dataset.th; save(); applySettings(); route(); });
  $("#ts").oninput = e => { s.textSize = Number(e.target.value); $("#tsv").textContent = s.textSize; applySettings(); save(); };
  $("#rt").oninput = e => { s.rate = Number(e.target.value); $("#rtv").textContent = s.rate; save(); };
  $("#vc").onchange = e => { s.voice = e.target.value; save(); };
  $("#acc").onchange = e => { s.accent = e.target.value; save(); };
  $("#vtest").onclick = () => {
    if (!("speechSynthesis" in window)) return toast("Read-aloud isn't supported on this browser");
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance("You have power over your mind, not outside events. Realize this, and you will find strength.");
    const v = speechSynthesis.getVoices().find(x => x.name === s.voice);
    if (v) { u.voice = v; u.lang = v.lang; } else if (s.accent) u.lang = s.accent;
    u.rate = s.rate || 1;
    speechSynthesis.speak(u);
  };
  $("#exp").onclick = exportBackup;
  $("#imp").onchange = e => importBackup(e.target.files[0]);
  $("#dl").onclick = async () => {
    const urls = ["catalog.json", "audio/librivox.json", "audio/federal.json", ...catalog.works.map(w => `cards/${w.id}.json`)].map(u => DATA + u);
    let done = 0;
    for (const u of urls) { try { await fetch(u); } catch {} $("#dlst").textContent = `${++done} / ${urls.length} files`; }
    $("#dlst").textContent = "Done — the whole library is on this phone.";
  };
}

/* ------------------------------------------------------------------ start */
applySettings();
if ("speechSynthesis" in window) speechSynthesis.onvoiceschanged = () => { if (location.hash === "#/settings") route(); };
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js").catch(() => {});
loadCatalog().then(route).catch(e => { view.innerHTML = `<div class="empty">Couldn't load the library (${esc(e.message)}).</div>`; });
