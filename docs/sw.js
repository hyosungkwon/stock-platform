// Stock Platform Service Worker (Phase 13-5)
// - App Shell: Stale-While-Revalidate (instant startup)
// - Snapshot JSON (data/*.json, backtest/*.json): Network-First + offline cache fallback
// - External/Authenticated APIs (GitHub, Telegram, Gemini): Network-Only (never cached)

const SHELL_CACHE = "stock-platform-shell-v1";
const DATA_CACHE = "stock-platform-data-v1";
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./style.css",
  "./app.js",
  "./manifest.json",
  "./icons/icon.svg",
];

const BYPASS_HOSTS = new Set([
  "api.github.com",
  "api.telegram.org",
  "generativelanguage.googleapis.com",
  "raw.githubusercontent.com",
]);

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  const keep = new Set([SHELL_CACHE, DATA_CACHE]);
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

function canonicalDataKey(url) {
  const u = new URL(url);
  u.search = "";
  return u.toString();
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.protocol !== "http:" && url.protocol !== "https:") return;
  if (BYPASS_HOSTS.has(url.hostname)) return;
  if (url.origin !== self.location.origin) return;

  const isDataJson =
    url.pathname.includes("/data/") ||
    url.pathname.includes("/backtest/") ||
    url.pathname.endsWith(".json");

  if (isDataJson && !url.pathname.endsWith("manifest.json")) {
    const cacheKey = canonicalDataKey(req.url);
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res && res.ok) {
            const copy = res.clone();
            caches.open(DATA_CACHE).then((c) => c.put(cacheKey, copy)).catch(() => {});
          }
          return res;
        })
        .catch(() => caches.open(DATA_CACHE).then((c) => c.match(cacheKey)))
    );
    return;
  }

  event.respondWith(
    caches.open(SHELL_CACHE).then((cache) =>
      cache.match(req).then((cached) => {
        const netFetch = fetch(req)
          .then((res) => {
            if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
            return res;
          })
          .catch(() => cached);
        return cached || netFetch;
      })
    )
  );
});
