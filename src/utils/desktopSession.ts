// A native WebView keeps the same loopback origin across server switches.
// Bind the page once before any login, draft or SSE code is allowed to run.
type Endpoint = { serverUrl: string; apiPrefix: string; routeId?: string };
let endpoint = '';
let routeId = '';
let changing = false;

// Older hosts choose the upstream after reading the request and cannot
// reject a stale route. Remember use for this WebView, even after logout
// and reload. A new window can still configure a server before signing in.
const LEGACY_USED = 'dreamina_desktop_route_in_use';
let legacyUsed = false;

function rememberLegacyUse() {
  if (!endpoint || routeId || legacyUsed) return;
  legacyUsed = true;
  // Storage can become unavailable on the next reload. Mirror only a
  // non-sensitive flag in this same-origin desktop window.
  if (!window.name.includes(LEGACY_USED)) window.name += ' ' + LEGACY_USED;
  try {
    window.sessionStorage.setItem(LEGACY_USED, '1');
  } catch { /* The window marker remains available. */ }
}

function legacyHostInUse() {
  if (legacyUsed || window.name.includes(LEGACY_USED)) return true;
  try {
    return window.sessionStorage.getItem(LEGACY_USED) === '1';
  } catch { return false; }
}

function identity(config: Endpoint) {
  if (!config?.serverUrl || typeof config.apiPrefix !== 'string') throw new Error('无法读取当前桌面服务器');
  return JSON.stringify([config.serverUrl, config.apiPrefix]);
}

export function bindDesktopSession(config: Endpoint) {
  endpoint = identity(config);
  routeId = config.routeId || '';
  changing = false;
}

export function desktopEndpoint() {
  return endpoint;
}

export function backendKey(key: string) {
  return endpoint ? key + ':' + endpoint : key;
}

export function beginServerChange(next: Endpoint) {
  if (changing) throw new Error('正在切换服务器');
  if (endpoint && !routeId && identity(next) !== endpoint && legacyHostInUse()) {
    throw new Error('当前客户端无法隔离切换前的请求。请先退出登录，完全退出客户端，再重新打开并在登录前切换服务器。');
  }
  changing = true;
}

export function resumeIfUnchanged(config?: Endpoint | null) {
  if (endpoint && (!config?.serverUrl || typeof config.apiPrefix !== 'string'
      || identity(config) !== endpoint || (config.routeId || '') !== routeId)) return false;
  changing = false;
  return true;
}

export function currentRoute(privateMedia = false) {
  if (changing) throw Object.assign(new Error('服务器正在切换，请稍后重新确认操作'), { status: 409 });
  if (privateMedia) rememberLegacyUse();
  return routeId;
}

export async function backendFetch(input: RequestInfo | URL, options?: RequestInit) {
  // Account data is always read live. A browser also keeps a permanent redirect
  // for good: the desktop client cached those of the retired domain under its
  // own address and never reached its proxy again. "no-store" skips them.
  const init: RequestInit = { cache: 'no-store', ...options };
  const route = currentRoute();
  if (!endpoint || (!route && legacyUsed)) return fetch(input, init);
  const target = new URL(input instanceof Request ? input.url : input, window.location.origin);
  if (target.origin !== window.location.origin) return fetch(input, init);
  const headers = new Headers(init.headers ?? (input instanceof Request ? input.headers : undefined));
  if (!route) {
    if (headers.has('Authorization') || target.pathname.includes('/auth/')) rememberLegacyUse();
    return fetch(input, init);
  }
  headers.set('X-Dreamina-Route', route);
  return fetch(input, { ...init, headers });
}
