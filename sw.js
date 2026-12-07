const CACHE_NAME = "ma-veille-v1";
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
  // On ne met jamais en cache les appels vers l'API GitHub
  if (event.request.method !== "GET" || event.request.url.includes("api.github.com")) {
    return;
  }

  event.respondWith(
    fetch(event.request)
      .then((networkResponse) => {
        const clone = networkResponse.clone();
        caches.open(CACHE_NAME).then((cache) => {
          cache.put(event.request, clone);
        });
        return networkResponse;
      })
      .catch(() => caches.match(event.request))
  );
});
