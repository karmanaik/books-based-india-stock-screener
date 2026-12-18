const CACHE_PREFIX = "india-equity-screener";
const CACHE_VERSION = "v1";
const CACHE_NAME = `${CACHE_PREFIX}-${CACHE_VERSION}`;
const BASE_URL = new URL("./", self.registration.scope);
const APP_SHELL = [
  new URL("./", BASE_URL).href,
  new URL("./index.html", BASE_URL).href,
  new URL("./technical/", BASE_URL).href,
  new URL("./fundamental/", BASE_URL).href,
  new URL("./manifest.webmanifest", BASE_URL).href,
  new URL("./app-icon.svg", BASE_URL).href,
  new URL("./app-icon-maskable.svg", BASE_URL).href
];

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.allSettled(APP_SHELL.map(url => cache.add(url)));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter(key => key.startsWith(CACHE_PREFIX + "-") && key !== CACHE_NAME).map(key => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  // Never cache live screener data: when online, always fetch the latest snapshot.
  if (/\\.(json|csv)(?:$|\\?)/i.test(url.pathname)) return;

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.ok) {
          const cache = await caches.open(CACHE_NAME);
          cache.put(request, response.clone());
        }
        return response;
      } catch {
        const cached = await caches.match(request);
        return cached || caches.match(new URL("./", BASE_URL).href);
      }
    })());
    return;
  }

  if (["style", "script", "image", "font"].includes(request.destination)) {
    event.respondWith((async () => {
      const cached = await caches.match(request);
      if (cached) return cached;
      try {
        const response = await fetch(request);
        if (response.ok) (await caches.open(CACHE_NAME)).put(request, response.clone());
        return response;
      } catch {
        return new Response("", {status: 504, statusText: "Offline"});
      }
    })());
  }
});