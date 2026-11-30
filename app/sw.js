/* Service worker = a small script the browser keeps between visits.
 * It answers the app's requests from a local cache, so the app opens with no signal.
 *  - App shell (HTML/CSS/JS/icons) is cached on install.
 *  - Library data (catalog, cards, texts) is "stale-while-revalidate": served from cache
 *    instantly, refreshed in the background when online.
 *  - Audio and podcast feeds (other websites) are never cached — they stream from their owners.
 * Bump VERSION when you change app files so phones pick up the new shell.
 */
const VERSION = "v1";
const SHELL = `shell-${VERSION}`;
const DATA = "data-v1";
const SHELL_FILES = ["./", "index.html", "styles.css", "app.js", "manifest.webmanifest", "icons/icon.svg", "icons/icon-192.png", "icons/icon-512.png", "icons/icon-180.png", "data/catalog.json"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(SHELL).then(c => c.addAll(SHELL_FILES)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k.startsWith("shell-") && k !== SHELL).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== location.origin) return;  // audio, feeds: straight to network
  const isData = url.pathname.includes("/data/");
  e.respondWith((async () => {
    const cache = await caches.open(isData ? DATA : SHELL);
    const hit = await cache.match(req, { ignoreSearch: true });
    const net = fetch(req).then(r => { if (r.ok) cache.put(req, r.clone()); return r; }).catch(() => null);
    if (hit) { e.waitUntil(net); return hit; }
    const r = await net;
    if (r) return r;
    if (req.mode === "navigate") return (await caches.match("index.html")) || Response.error();
    return Response.error();
  })());
});
