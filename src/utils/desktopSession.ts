// A native WebView keeps the same loopback origin across server switches.
// Bind the page once before any login, draft or SSE code is allowed to run.
type Endpoint = { serverUrl: string; apiPrefix: string; routeId?: string };
let endpoint = '';
let routeId = '';
let changing = false;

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

export function beginServerChange() {
  if (changing) throw new Error('正在切换服务器');
  changing = true;
}

export function resumeIfUnchanged(config?: Endpoint | null) {
  if (endpoint && (!config?.serverUrl || typeof config.apiPrefix !== 'string'
      || identity(config) !== endpoint || (config.routeId || '') !== routeId)) return false;
  changing = false;
  return true;
}

export function currentRoute() {
  if (changing) throw Object.assign(new Error('服务器正在切换，请稍后重新确认操作'), { status: 409 });
  return routeId;
}

export async function backendFetch(input: RequestInfo | URL, init?: RequestInit) {
  const route = currentRoute();
  if (!route) return fetch(input, init);
  const target = new URL(input instanceof Request ? input.url : input, window.location.origin);
  if (target.origin !== window.location.origin) return fetch(input, init);
  const headers = new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined));
  headers.set('X-Dreamina-Route', route);
  return fetch(input, { ...init, headers });
}
