// Network-First Service Worker for 방사선사 채용 트래커 PWA
const CACHE_NAME = "rad-tracker-v169";
// 병원 사진은 한 번 받으면 다시 받지 않는다 (앱 업데이트에도 유지)
const PHOTO_CACHE = "rad-photos-v1";
// 공고·병원 자료(.json)는 앱 업데이트와 상관없이 남겨서, 다음에 열 때 바로 그린다
const DATA_CACHE = "rad-data-v1";
const SHELL_ASSETS = [
  "./",
  "./index.html",
  "./js/sync.js",
  "./js/apps.js",
  "./js/jobs.js",
  "./js/intel.js",
  "./js/sim.js",
  "./js/prep.js",
  "./js/alt.js",
  "./manifest.json",
  "./apple-touch-icon.png",
  "./favicon.png",
  "./icon-192.png",
  "./icon-512.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then((cache) => Promise.all(
        SHELL_ASSETS.map((u) => fetch(u, { cache: "no-cache" }).then((r) => r.ok ? cache.put(u, r) : null).catch(() => {}))
      ))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(keys.filter((k) => k !== CACHE_NAME && k !== PHOTO_CACHE && k !== DATA_CACHE).map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.hostname === "thumb.wikimedia.org" || url.hostname === "upload.wikimedia.org" ||
      url.hostname === "pub-923fb9671195458d956e7dadc57bc7f5.r2.dev" ||
      (url.origin === self.location.origin && /\/(photos|logos|equip)\//.test(url.pathname))) {
    event.respondWith(
      caches.open(PHOTO_CACHE).then((cache) =>
        cache.match(req).then((hit) => hit || fetch(req).then((res) => {
          if (res && res.ok) cache.put(req, res.clone()).catch(() => {});
          return res;
        }))
      )
    );
    return;
  }
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/")) return;

  // Network-First: bypass browser HTTP cache for HTML navigations so GitHub Pages updates appear immediately
  const isNav = req.mode === "navigate" || url.pathname.endsWith("/") || url.pathname.endsWith(".html") || url.pathname.endsWith(".js");
  event.respondWith(
    fetch(isNav ? new Request(req, { cache: "no-cache" }) : req)
      .then((res) => {
        if (res && res.status === 200) {
          const clone = res.clone();
          // ?t=… 처럼 매번 바뀌는 꼬리는 빼고 저장해서 같은 파일이 캐시에 계속 쌓이지 않게 한다
          const key = url.search ? url.origin + url.pathname : req;
          caches.open(url.pathname.endsWith(".json") ? DATA_CACHE : CACHE_NAME).then((cache) => cache.put(key, clone)).catch(() => {});
        }
        return res;
      })
      .catch(() =>
        caches.match(req, { ignoreSearch: true }).then((cached) => {
          if (cached) return cached;
          if (req.mode === "navigate") return caches.match("./index.html");
          return new Response("Offline", { status: 503, statusText: "Offline" });
        })
      )
  );
});
