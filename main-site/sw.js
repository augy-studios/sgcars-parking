const CACHE = "sgcars-v5";

const ASSETS = [
  "/",
  "/index.html",
  "/style.css",
  "/script.js",
  "/map.js",
  "/js/theme.js",
  "/js/icons.js",
  "/js/ui.js",
  "/js/favourites.js",
  "/js/link.js",
  "/manifest.json",
  "/favicon.ico",
  "/SCPH-main.png",
  "/SCPH-192.png",
  "/SCPH-512.png",
  "/images/screenshot_1.png",
  "/images/screenshot_2.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE).then((cache) => cache.addAll(ASSETS))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))
      )
    )
  );
  self.clients.claim();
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
        const clone = response.clone();
        caches.open(CACHE).then((cache) => cache.put(event.request, clone));
        return response;
      }).catch(() => cached);
      return cached || fetched;
    })
  );
});
