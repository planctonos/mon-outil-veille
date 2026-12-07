const CACHE_NAME = "ma-veille-v2";
const ASSETS = [
  "./",
  "./index.html",
  "./manifest.json"
];

// Installation : mise en cache de l'interface
self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(ASSETS))
  );
  self.skipWaiting();
});

// Activation : nettoyage des anciens caches
self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

// Interception des requêtes : Réseau d'abord, puis Cache hors-ligne
self.addEventListener("fetch", (event) => {
  // Ignore les extensions navigateur (chrome-extension://), les requêtes non-GET et l'API GitHub
  if (
    !event.request.url.startsWith("http") ||
    event.request.method !== "GET" ||
    event.request.url.includes("api.github.com")
  ) {
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then((networkResponse) => {
        if (networkResponse && networkResponse.status === 200) {
          const clone = networkResponse.clone();
          caches.open(CACHE_NAME).then((cache) => {
            cache.put(event.request, clone);
          });
        }
        return networkResponse;
      })
      .catch(() => caches.match(event.request))
  );
});
