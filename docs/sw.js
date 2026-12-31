// Stock Platform Service Worker (Phase 13-5)
// - App Shell: Network-First (배포 직후에도 새 코드) + offline cache fallback
// - Snapshot JSON (data/*.json, backtest/*.json): Network-First + offline cache fallback
// - External/Authenticated APIs (GitHub, Telegram, Gemini): Network-Only (never cached)
//
// 캐시 버전: SW_VERSION 이 캐시 이름에 들어간다. 코드를 배포할 때
// `python scripts/bump_sw_cache.py` 로 올려 주면(또는 배포 스크립트에서 호출) 새 워커가
// 설치되면서 옛 캐시가 지워진다. 셸 자원을 Network-First 로 두어 버전을 올리지 않아도
// 온라인 상태에서는 항상 새 app.js/style.css 가 내려오도록 했다(10분 지연 제거).
const SW_VERSION = "2026-12-31p1";
const SHELL_CACHE = `stock-platform-shell-${SW_VERSION}`;
const DATA_CACHE = "stock-platform-data-v1";
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./style.css",
  "./app.js",
  "./manifest.json",
  "./icons/icon.svg",
];
// Network-First 로 처리할 셸 문서·코드(HTML·JS·CSS). 그 외 셸 자원(아이콘 등)은 캐시 우선.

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
    caches.open(SHELL_CACHE).then((cache) => {
      const isShellCode =
        url.pathname.endsWith("/") ||
        url.pathname.endsWith("/app.js") ||
        url.pathname.endsWith("/style.css") ||
        url.pathname.endsWith("/index.html");
      if (isShellCode) {
        // Network-First: 온라인이면 새 배포를 바로 쓴다(HTTP 캐시·옛 워커 캐시에 갇히지 않게).
        return fetch(req, { cache: "no-cache" })
          .then((res) => {
            if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
            return res;
          })
          .catch(() => cache.match(req));
      }
      return cache.match(req).then((cached) => {
        const netFetch = fetch(req)
          .then((res) => {
            if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
            return res;
          })
          .catch(() => cached);
        return cached || netFetch;
      });
    })
  );
});
