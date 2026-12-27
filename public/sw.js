/* 梦之镜 service worker.
 *
 * Only the app shell is cached, so the installed app opens fast and shows
 * the last loaded version when the network drops. API calls, the SSE
 * streams, uploads and media are never touched: progress, credits and
 * results always come live from the server.
 *
 * - Page loads: network first, falling back to the cached index.html.
 * - /assets/*: hashed by Vite, so cache first and keep forever (trimmed).
 * - Icons and the manifest: served from cache, refreshed in the background.
 */
const VERSION = 'v2';
const SHELL_CACHE = `ds-shell-${VERSION}`;
const ASSET_CACHE = `ds-assets-${VERSION}`;
const MAX_ASSET_ENTRIES = 200;
const SHELL_URLS = ['/index.html', '/manifest.webmanifest', '/dreamina-logo-192.png', '/theme-init.js'];
const STATIC_PATHS = new Set(['/manifest.webmanifest', '/dreamina-logo-192.png', '/theme-init.js']);
// Large media (login wallpaper video etc.) stays with the HTTP cache.
const MEDIA_PATTERN = /\.(mp4|webm|mov|m4a|mp3)$/i;
const MODULE_PATH = /^\/assets\/[\w.-]+-[\w-]{6,}\.(?:js|css)$/;

self.addEventListener('install', (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE)
      .then((cache) => cache.addAll(SHELL_URLS))
      .catch(() => undefined)
      .then(() => self.skipWaiting()),
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil((async () => {
    const keep = new Set([SHELL_CACHE, ASSET_CACHE]);
    const names = await caches.keys();
    await Promise.all(names.filter((name) => name.startsWith('ds-') && !keep.has(name)).map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

function isCacheable(response) {
  return response && response.status === 200 && response.type === 'basic';
}

// Warm the missed first-load modules using the browser's HTTP cache. Requests
// are restricted to Vite's hashed JS/CSS in /assets, never private API data.
self.addEventListener('message', (event) => {
  if (event.data?.type !== 'remember-modules' || !Array.isArray(event.data.paths)) return;
  const paths = event.data.paths.slice(0, MAX_ASSET_ENTRIES).filter(path =>
    typeof path === 'string' && MODULE_PATH.test(path));
  event.waitUntil((async () => {
    const cache = await caches.open(ASSET_CACHE);
    await Promise.allSettled(paths.map(async path => {
      if (await cache.match(path, { ignoreVary: true })) return;
      const response = await fetch(path, { cache: 'force-cache' });
      if (isCacheable(response) && !response.headers.get('content-type')?.includes('text/html')) {
        await cache.put(path, response);
      }
    }));
    await trimAssets();
  })().catch(() => undefined));
});

async function trimAssets() {
  const cache = await caches.open(ASSET_CACHE);
  const keys = await cache.keys();
  const excess = keys.length - MAX_ASSET_ENTRIES;
  if (excess > 0) await Promise.all(keys.slice(0, excess).map((key) => cache.delete(key)));
}

async function handleNavigation(request, event) {
  const cache = await caches.open(SHELL_CACHE).catch(() => null);
  try {
    const response = await fetch(request, { cache: 'no-store' });
    const isHtml = (response.headers.get('content-type') || '').includes('text/html');
    if (cache && isCacheable(response) && isHtml) {
      event.waitUntil(cache.put('/index.html', response.clone()).catch(() => undefined));
    }
    return response;
  } catch (error) {
    const cached = await cache?.match('/index.html');
    if (cached) return cached;
    throw error;
  }
}

async function handleAsset(request, event) {
  const cache = await caches.open(ASSET_CACHE).catch(() => null);
  // Browsers send Origin for module loads but not for every worker fetch.
  // Only these same-origin, content-hashed bundles are invariant across them.
  const hashedModule = MODULE_PATH.test(new URL(request.url).pathname);
  const cached = await cache?.match(request, { ignoreVary: hashedModule }).catch(() => null);
  if (cached) return cached;
  const response = await fetch(request);
  if (cache && isCacheable(response) && !response.headers.get('content-type')?.includes('text/html')) {
    event.waitUntil(cache.put(request, response.clone()).then(trimAssets).catch(() => undefined));
  }
  return response;
}

async function handleStatic(request, event) {
  const cache = await caches.open(SHELL_CACHE).catch(() => null);
  const cached = await cache?.match(request, { ignoreSearch: true }).catch(() => null);
  const refresh = fetch(request).then(async (response) => {
    if (cache && isCacheable(response)) await cache.put(new URL(request.url).pathname, response.clone()).catch(() => undefined);
    return response;
  });
  if (cached) {
    event.waitUntil(refresh.catch(() => undefined));
    return cached;
  }
  return refresh;
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  // Video and audio seek with Range requests; let the browser handle them.
  if (request.headers.has('range')) return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname.startsWith('/api/')) return;

  if (request.mode === 'navigate') {
    event.respondWith(handleNavigation(request, event));
  } else if (url.pathname.startsWith('/assets/') && !MEDIA_PATTERN.test(url.pathname)) {
    event.respondWith(handleAsset(request, event));
  } else if (STATIC_PATHS.has(url.pathname) || url.pathname.startsWith('/icons/')) {
    event.respondWith(handleStatic(request, event));
  }
});
