/* Forecast Studio (browser edition) service worker: makes the page installable as an app (PWA) and usable offline.
 *
 * Strategy: the files of the page (HTML, scripts, the tsfcore WebAssembly engine, fonts, icons, the Learn texts) are
 * downloaded once, at install, into one cache whose name carries a content hash of those files (BUILD). Requests are
 * then answered from that cache, so the page and the engine work without a network connection and the files a page
 * receives always come from the same release (the "?v=<commit>" of each request is ignored for the lookup). The
 * example datasets (data/*.tsf, about 3 MB) are not downloaded in advance: each one is kept in a second cache the
 * first time it is used. Live data from other sites (shared/livedata.js) is never intercepted.
 *
 * Updates: a new release changes BUILD and therefore this file, so the browser installs the new worker in the
 * background (registration uses updateViaCache: 'none'). It waits until the page asks it to take over (the "Reload"
 * button of the update notice, see pwa.js) or until every tab of the page is closed; then it deletes older caches.
 *
 * The block between the PRECACHE markers is written by tools/build_web_sw.py when the page is published
 * (.github/workflows/pages.yml). In the repository it is empty, so an unpublished copy only passes requests through.
 */
'use strict';
// @@PRECACHE-BEGIN
const BUILD = 'dev';
const FILES = [];
// @@PRECACHE-END

const PREFIX = 'forecast-studio-';
const CACHE = PREFIX + 'page-' + BUILD;
const DATA = PREFIX + 'data';                          // example datasets, kept across releases
const SCOPE = self.registration.scope;
const URLS = FILES.map((f) => new URL(f, SCOPE).href);

self.addEventListener('install', (ev) => {
  ev.waitUntil(caches.open(CACHE).then((c) => c.addAll(URLS.map((u) => new Request(u, { cache: 'reload' })))));
});

self.addEventListener('activate', (ev) => {
  ev.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith(PREFIX + 'page-') && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener('message', (ev) => {
  const d = ev.data || {};
  if (d.type === 'skip-waiting') self.skipWaiting();
  else if (d.type === 'info' && ev.ports[0]) ev.ports[0].postMessage({ build: BUILD, files: FILES.length });
});

self.addEventListener('fetch', (ev) => {
  const req = ev.request;
  if (req.method !== 'GET' || !FILES.length) return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin || !url.href.startsWith(SCOPE)) return;
  const nav = req.mode === 'navigate';
  url.hash = '';
  url.search = '';
  if (url.href === SCOPE) url.href = SCOPE + 'index.html';
  const dataset = /\/data\/[^/]+\.tsf$/i.test(url.pathname);
  ev.respondWith((async () => {
    const hit = await caches.match(url.href, { cacheName: CACHE });
    if (hit) return hit;
    if (dataset) {
      const store = await caches.open(DATA);
      const kept = await store.match(url.href);
      if (kept) return kept;
      const r = await fetch(req);
      if (r.ok) store.put(url.href, r.clone());
      return r;
    }
    try { return await fetch(req); }
    catch (e) {
      if (nav) { const home = await caches.match(SCOPE + 'index.html', { cacheName: CACHE }); if (home) return home; }
      throw e;
    }
  })());
});
