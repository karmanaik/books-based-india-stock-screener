const CACHE_PREFIX = "india-equity-screener";
const CACHE_VERSION = "v4";
const CACHE_NAME = `${CACHE_PREFIX}-${CACHE_VERSION}`;
const BASE_URL = new URL("./", self.registration.scope);
const APP_SHELL = [
  BASE_URL.href,
  new URL("./index.html", BASE_URL).href,
  new URL("./technical/", BASE_URL).href,
  new URL("./fundamental/", BASE_URL).href,
  new URL("./manifest.webmanifest", BASE_URL).href,
  new URL("./app-icon.svg", BASE_URL).href,
  new URL("./app-icon-maskable.svg", BASE_URL).href,
  new URL("./app-icon-192.png", BASE_URL).href,
  new URL("./app-icon-512.png", BASE_URL).href,
  new URL("./app-icon-maskable.png", BASE_URL).href,
  new URL("./technical/assets/app-shell.css", BASE_URL).href,
  new URL("./technical/assets/app-shell.js", BASE_URL).href,
  new URL("./fundamental/assets/app-shell.css", BASE_URL).href,
  new URL("./fundamental/assets/app-shell.js", BASE_URL).href
];

self.addEventListener("install", event => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE_NAME);
    await Promise.allSettled(APP_SHELL.map(async url => {
      const response = await fetch(url, {cache:"reload"});
      if (response.ok) await cache.put(url, response);
    }));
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

  // Public screener snapshots: fetch the newest data first, use the saved
  // snapshot only when offline. This keeps the app useful without a network.
  if (/\.(json|csv)(?:$|\?)/i.test(url.pathname)) {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.ok) (await caches.open(CACHE_NAME)).put(request, response.clone());
        return response;
      } catch {
        return (await caches.match(request)) || Response.error();
      }
    })());
    return;
  }

  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        if (response.ok) (await caches.open(CACHE_NAME)).put(request, response.clone());
        return response;
      } catch {
        return (await caches.match(request)) ||
          (await caches.match(BASE_URL.href)) ||
          Response.error();
      }
    })());
    return;
  }

  if (["style", "script", "image", "font"].includes(request.destination)) {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      const cached = await cache.match(request);
      if (cached) return cached;
      try {
        const response = await fetch(request);
        if (response.ok) await cache.put(request, response.clone());
        return response;
      } catch {
        return Response.error();
      }
    })());
  }
});