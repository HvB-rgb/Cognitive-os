// Minimal service worker.
//
// It exists because Chrome will not offer to install a PWA — and therefore will
// not register it as a share target — unless a service worker with a fetch
// handler is present. That is the entire job here.
//
// Deliberately NOT caching anything. Cognitive OS is a thin client over a live
// backend, and a stale cached dashboard showing yesterday's entries would be
// worse than an offline error. If offline support is wanted later it should be
// designed, not inherited from a boilerplate cache-first worker.

self.addEventListener("install", () => {
  // Take over immediately rather than waiting for existing tabs to close, so
  // the first install works without a manual reload.
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener("fetch", (event) => {
  // Pass through untouched. Present only to satisfy the installability
  // criteria — see the note above about not caching.
  event.respondWith(fetch(event.request));
});
