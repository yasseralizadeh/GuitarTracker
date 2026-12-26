// Offline shell for the app. Paths are relative so it works under /GuitarTracker/ on GitHub Pages.
const CACHE = "guitar-practice-v4";
const ASSETS = ["./", "index.html", "manifest.json"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(ASSETS)));
  self.skipWaiting();
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});

self.addEventListener("fetch", e => {
  const url = new URL(e.request.url);
  // other sites (GitHub API, fonts, pdf.js CDN): leave to the browser
  if (url.origin !== self.location.origin || e.request.method !== "GET") return;
  // the account API (sign-in, practice data, sheets, billing): always the network, never cached
  if (url.pathname.includes("/api/")) return;

  // pages: network first so updates show up at once; the cache is only the offline fallback
  if (e.request.mode === "navigate" || url.pathname.endsWith("/index.html")) {
    e.respondWith(
      fetch(e.request)
        .then(res => { const copy = res.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); return res; })
        .catch(() => caches.match(e.request).then(r => r || caches.match(new URL("index.html", self.registration.scope).href)))
    );
    return;
  }
  // everything else on this site: cache first
  e.respondWith(caches.match(e.request).then(cached => cached || fetch(e.request)));
});
