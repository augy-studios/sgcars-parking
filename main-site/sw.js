// Bump on every deploy that changes anything this worker serves. A changed
// byte here is the only thing that makes the browser see an update, and so
// the only thing that shows the update bar.
const CACHE = "sgcars-v9";

const ASSETS = [
  "/",
  "/index.html",
  "/liquid-glass.css",
  "/style.css",
  "/script.js",
  "/map.js",
  "/js/theme.js",
  "/js/icons.js",
  "/js/ui.js",
  "/js/favourites.js",
  "/js/link.js",
  "/js/sw-update.js",
  "/js/glass.js",
  "/js/glass-blobs.js",
  "/js/glass-page.js",
  "/manifest.json",
  "/favicon.ico",
  "/SCPH-main.png",
  "/SCPH-192.png",
  "/SCPH-512.png",
  "/images/screenshot_1.png",
  "/images/screenshot_2.png"
];

// No skipWaiting() here and no clients.claim() in activate: a new worker
// installs and then waits until the reader presses Reload in the update bar
// (js/sw-update.js). Either call here would swap versions under an open page.
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(ASSETS))
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
      )
    )
  );
});

self.addEventListener("message", (event) => {
  const type = typeof event.data === "string" ? event.data : event.data?.type;

  // The only place either of these is ever called.
  if (type === "skip-waiting") {
    event.waitUntil(self.skipWaiting().then(() => self.clients.claim()));
  }
});

// The sync endpoints are polled and must never be answered from the cache,
// otherwise the page keeps reading a stale link state. Carpark availability
// still uses the cache so the app opens with something while offline.
function isLiveOnly(url) {
  return url.pathname.startsWith("/api/") && url.pathname !== "/api/carparks";
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);

  if (event.request.method !== "GET" || isLiveOnly(url)) {
    return;
  }

  event.respondWith(
    caches.match(event.request).then((cached) => {
      const fetched = fetch(event.request).then((response) => {
        // Error pages are never saved, or an outage would show again on the
        // next visit. Opaque ones (fonts from another site) hide their status.
        if (response.ok || response.type === "opaque") {
          const clone = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, clone));
        }
        return response;
      }).catch(() => cached);
      return cached || fetched;
    })
  );
});
