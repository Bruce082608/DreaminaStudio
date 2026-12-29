/**
 * Native Windows WebView2 desktop bridge (`window.chrome.webview`) plus
 * optional `?desktop=1` browser preview detection for UI development/testing.
 */

import { getDesktopTextSize } from './desktopTextSize';
import { currentRoute } from './desktopSession';

const DESKTOP_PREVIEW_KEY = 'dreamina_desktop_ui_preview';
const OPEN_ASSETS_KEY = 'dreamina_desktop_open_assets';
const RPC_TIMEOUT_MS = 180000;

export const DESKTOP_SERVER_PRESETS = [
  {
    id: 'production',
    label: '线上服务器',
    description: '连接官方线上服务 dreamer3.com',
    serverUrl: 'https://dreamer3.com',
    apiPrefix: '/api',
  },
  {
    id: 'local',
    label: '本地开发后端',
    description: '连接本机运行的 FastAPI 后端 (127.0.0.1:8000)',
    serverUrl: 'http://127.0.0.1:8000',
    apiPrefix: '',
  },
];

let rpcSeq = 0;
const pendingCalls = new Map();
const eventListeners = new Map();
let bridgeWired = false;

function readPreviewFlag() {
  if (typeof window === 'undefined') return false;
  try {
    const params = new URLSearchParams(window.location.search || '');
    const explicit = params.get('desktop');
    if (explicit === '1' || explicit === 'true') {
      window.sessionStorage.setItem(DESKTOP_PREVIEW_KEY, '1');
      return true;
    }
    if (explicit === '0' || explicit === 'false') {
      window.sessionStorage.removeItem(DESKTOP_PREVIEW_KEY);
      return false;
    }
    return window.sessionStorage.getItem(DESKTOP_PREVIEW_KEY) === '1';
  } catch {
    return false;
  }
}

function postDesktopMessage(payload) {
  const serialized = JSON.stringify(payload);
  if (window.chrome?.webview?.postMessage) {
    window.chrome.webview.postMessage(serialized);
    return true;
  }
  if (window.webkit?.messageHandlers?.dreamina?.postMessage) {
    window.webkit.messageHandlers.dreamina.postMessage(serialized);
    return true;
  }
  return false;
}

export function getDesktopPlatform() {
  if (typeof window === 'undefined') return 'windows';
  const infoPlatform = String(window.__DREAMINA_DESKTOP_INFO__?.platform || '').trim().toLowerCase();
  return infoPlatform === 'macos' ? 'macos' : 'windows';
}

export function isMacDesktop() {
  return isNativeDesktop() && getDesktopPlatform() === 'macos';
}

export function isRealDesktopHost() {
  if (typeof window === 'undefined') return false;
  return Boolean(
    window.__DREAMINA_DESKTOP__
    && (window.chrome?.webview?.postMessage || window.webkit?.messageHandlers?.dreamina?.postMessage),
  );
}

export function isNativeDesktop() {
  if (typeof window === 'undefined') return false;
  return Boolean(window.__DREAMINA_DESKTOP__) || readPreviewFlag();
}

export function requestDesktopAssets() {
  try {
    window.sessionStorage.setItem(OPEN_ASSETS_KEY, '1');
  } catch {
    // The workspace still opens from the profile.
  }
}

export function takeDesktopAssetsRequest() {
  try {
    const requested = window.sessionStorage.getItem(OPEN_ASSETS_KEY) === '1';
    window.sessionStorage.removeItem(OPEN_ASSETS_KEY);
    return requested;
  } catch {
    return false;
  }
}

function getInjectedInfo() {
  if (typeof window === 'undefined') return null;
  const info = window.__DREAMINA_DESKTOP_INFO__;
  return info && typeof info === 'object' ? info : null;
}

function dispatchDesktopEvent(name, detail) {
  const set = eventListeners.get(name);
  if (!set) return;
  set.forEach((listener) => {
    try {
      listener(detail);
    } catch {
      // Keep notifying other subscribers.
    }
  });
}

function ensureBridgeWired() {
  if (bridgeWired || typeof window === 'undefined') return;
  bridgeWired = true;

  window.__dreaminaDesktopReceive = (raw) => {
    let msg = raw;
    if (typeof raw === 'string') {
      try {
        msg = JSON.parse(raw);
      } catch {
        return;
      }
    }
    if (!msg || typeof msg !== 'object') return;
    const entry = pendingCalls.get(msg.id);
    if (!entry) return;
    pendingCalls.delete(msg.id);
    window.clearTimeout(entry.timer);
    if (msg.error) {
      const err = new Error(String(msg.error));
      entry.reject(err);
    } else {
      entry.resolve(msg.result);
    }
  };

  window.__dreaminaDesktopEvent = (raw) => {
    let evt = raw;
    if (typeof raw === 'string') {
      try {
        evt = JSON.parse(raw);
      } catch {
        return;
      }
    }
    if (!evt || typeof evt !== 'object' || !evt.event) return;
    dispatchDesktopEvent(String(evt.event), evt.payload);
  };
}

function invokeDesktop(method, params = {}, { timeoutMs = RPC_TIMEOUT_MS } = {}) {
  if (!isRealDesktopHost()) {
    return Promise.reject(new Error('当前未运行在 Dreamina 桌面客户端中。'));
  }
  ensureBridgeWired();
  const id = `d-${++rpcSeq}-${Date.now().toString(36)}`;
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(() => {
      pendingCalls.delete(id);
      reject(new Error(`桌面端操作超时（${method}）`));
    }, timeoutMs);
    pendingCalls.set(id, { resolve, reject, timer });
    try {
      if (!postDesktopMessage({ id, method, params })) {
        throw new Error('桌面端消息通道不可用。');
      }
    } catch (cause) {
      pendingCalls.delete(id);
      window.clearTimeout(timer);
      reject(cause);
    }
  });
}

export function subscribeDesktopEvent(eventName, listener) {
  if (typeof listener !== 'function') return () => {};
  ensureBridgeWired();
  let set = eventListeners.get(eventName);
  if (!set) {
    set = new Set();
    eventListeners.set(eventName, set);
  }
  set.add(listener);
  return () => {
    set.delete(listener);
  };
}

export async function desktopWindowMinimize() {
  if (!isRealDesktopHost()) return { ok: false };
  return invokeDesktop('window:minimize');
}

export async function desktopWindowToggleMaximize() {
  if (!isRealDesktopHost()) return { maximized: false };
  return invokeDesktop('window:toggleMaximize');
}

export async function desktopWindowClose() {
  if (!isRealDesktopHost()) return { ok: false };
  return invokeDesktop('window:close');
}

export function desktopWindowStartDrag() {
  if (!isRealDesktopHost()) return;
  ensureBridgeWired();
  try {
    postDesktopMessage({ id: '', method: 'window:startDrag', params: {} });
  } catch {
    // Ignore drag errors outside native host.
  }
}

/** Hands a pressed mouse button to the OS to resize the frameless window from one edge. */
export function desktopWindowStartResize(edge) {
  if (!isRealDesktopHost() || !edge) return;
  ensureBridgeWired();
  try {
    postDesktopMessage({ id: '', method: 'window:startResize', params: { edge } });
  } catch {
    // Ignore resize errors outside native host.
  }
}

export async function getDesktopWindowState() {
  if (!isRealDesktopHost()) return { maximized: false };
  try {
    return await invokeDesktop('window:getState', {}, { timeoutMs: 3000 });
  } catch {
    return { maximized: false };
  }
}

export function onDesktopWindowStateChange(listener) {
  return subscribeDesktopEvent('windowState', listener);
}

export async function desktopGetAppInfo() {
  const injected = getInjectedInfo();
  const fallbackPlatform = getDesktopPlatform();
  const fallbackArch = injected?.arch || (fallbackPlatform === 'macos' ? 'universal' : 'x64');
  if (!isRealDesktopHost()) {
    return {
      isNative: true,
      platform: fallbackPlatform,
      arch: fallbackArch,
      versionName: injected?.versionName || '1.0.0',
      versionCode: Number(injected?.versionCode) || 1,
      serverUrl: typeof window !== 'undefined' ? window.location.origin : 'https://dreamer3.com',
      apiPrefix: '/api',
      presets: DESKTOP_SERVER_PRESETS,
    };
  }
  try {
    const info = await invokeDesktop('app:getInfo', {}, { timeoutMs: 5000 });
    const resolvedPlatform = info?.platform || fallbackPlatform;
    return {
      ...info,
      isNative: true,
      platform: resolvedPlatform,
      arch: info?.arch || (resolvedPlatform === 'macos' ? 'universal' : 'x64'),
      presets: Array.isArray(info?.presets) && info.presets.length ? info.presets : DESKTOP_SERVER_PRESETS,
    };
  } catch {
    return {
      isNative: true,
      platform: fallbackPlatform,
      arch: fallbackArch,
      versionName: injected?.versionName || '1.0.0',
      versionCode: Number(injected?.versionCode) || 1,
      serverUrl: injected?.serverUrl || 'https://dreamer3.com',
      apiPrefix: typeof injected?.apiPrefix === 'string' ? injected.apiPrefix : '/api',
      presets: DESKTOP_SERVER_PRESETS,
    };
  }
}

export async function desktopGetServerConfig() {
  if (!isRealDesktopHost()) {
    return {
      serverUrl: typeof window !== 'undefined' ? window.location.origin : 'https://dreamer3.com',
      apiPrefix: '/api',
      presets: DESKTOP_SERVER_PRESETS,
    };
  }
  const cfg = await invokeDesktop('server:getConfig', {}, { timeoutMs: 5000 });
  return {
    ...cfg,
    presets: Array.isArray(cfg?.presets) && cfg.presets.length ? cfg.presets : DESKTOP_SERVER_PRESETS,
  };
}

export async function desktopSetServerConfig({ serverUrl, apiPrefix }) {
  if (!isRealDesktopHost()) {
    return { serverUrl, apiPrefix };
  }
  return invokeDesktop('server:setConfig', { serverUrl, apiPrefix }, { timeoutMs: 8000 });
}

export async function desktopProbeServer(serverUrl) {
  if (!isRealDesktopHost()) {
    return { ok: true, serverUrl, apiPrefix: '/api', message: '预览模式：本地代理可用' };
  }
  return invokeDesktop('server:probe', { serverUrl }, { timeoutMs: 12000 });
}

export async function desktopSyncTheme(theme) {
  if (!isRealDesktopHost()) return;
  try {
    await invokeDesktop('window:syncTheme', { dark: theme === 'dark' }, { timeoutMs: 2000 });
  } catch {
    // Non-fatal visual hint.
  }
}

export async function desktopSaveMedia({ url = '', base64Data = '', filename = 'dreamina_output', mimeType = '', authToken = '' }) {
  if (!isRealDesktopHost()) return null;
  const target = url ? new URL(url, window.location.origin) : null;
  const localMedia = target?.origin === window.location.origin
    && /^\/(?:api|outputs|thumbs|provider-media)\//.test(target.pathname);
  return invokeDesktop('file:saveMedia', {
    url,
    base64Data,
    filename,
    mimeType,
    authToken: localMedia ? authToken : '',
    routeId: currentRoute(localMedia),
  }, { timeoutMs: 300000 });
}

export async function desktopGetDownloadDir() {
  if (!isRealDesktopHost()) return { path: '' };
  return invokeDesktop('file:getDownloadDir', {}, { timeoutMs: 4000 });
}

export async function desktopChooseDownloadDir() {
  if (!isRealDesktopHost()) return { path: '', cancelled: true };
  return invokeDesktop('file:chooseDownloadDir', {}, { timeoutMs: 300000 });
}

export async function desktopResetDownloadDir() {
  if (!isRealDesktopHost()) return { path: '' };
  return invokeDesktop('file:resetDownloadDir', {}, { timeoutMs: 4000 });
}

export async function desktopRevealFile(filePath) {
  if (!isRealDesktopHost() || !filePath) return { ok: false };
  return invokeDesktop('file:revealInExplorer', { path: filePath }, { timeoutMs: 5000 });
}

export async function desktopOpenExternalUrl(url) {
  if (!url) return false;
  if (!isRealDesktopHost()) {
    window.open(url, '_blank', 'noopener,noreferrer');
    return true;
  }
  try {
    await invokeDesktop('shell:openExternal', { url }, { timeoutMs: 5000 });
    return true;
  } catch {
    window.open(url, '_blank', 'noopener,noreferrer');
    return false;
  }
}

export async function desktopShowNotification({ title = '梦之镜', body = '' }) {
  if (!body || !isRealDesktopHost()) return;
  try {
    await invokeDesktop('notify:show', { title, body }, { timeoutMs: 3000 });
  } catch {
    // Notifications are best-effort.
  }
}

export async function desktopDownloadAndInstallUpdate({ url, fileName = '', sha256 = '', versionCode = 0 }) {
  if (!isRealDesktopHost()) {
    throw new Error('仅在 Windows 桌面客户端中支持自动下载安装更新。');
  }
  return invokeDesktop('update:downloadAndInstall', { url, fileName, sha256, versionCode }, { timeoutMs: 900000 });
}

export const desktopDownloadAndRunUpdate = desktopDownloadAndInstallUpdate;

export async function desktopCancelUpdateDownload() {
  if (!isRealDesktopHost()) return { cancelled: false };
  try {
    return await invokeDesktop('update:cancelDownload', {}, { timeoutMs: 5000 });
  } catch {
    return { cancelled: false };
  }
}

export function onDesktopUpdateProgress(listener) {
  return subscribeDesktopEvent('appUpdateProgress', listener);
}

function otaParams(params = {}) {
  const routeId = getDesktopPlatform() === 'windows' && currentRoute();
  return routeId ? { ...params, routeId } : params;
}

export async function desktopDownloadOtaUpdate({ url, bundleVersion, label = '', sha256 = '' }) {
  if (!isRealDesktopHost()) {
    throw new Error('仅在 Windows 桌面客户端中支持应用内热更新。');
  }
  return invokeDesktop('ota:download', otaParams({ url, bundleVersion, label, sha256 }), { timeoutMs: 300000 });
}

export async function desktopApplyOtaUpdate(hash = '') {
  if (!isRealDesktopHost()) return { applied: false };
  return invokeDesktop('ota:apply', otaParams({ hash }), { timeoutMs: 10000 });
}

export async function desktopConfirmOtaBundle() {
  if (!isRealDesktopHost()) return { confirmed: false, webVersion: 0 };
  try {
    return await invokeDesktop('ota:confirm', otaParams(), { timeoutMs: 5000 });
  } catch {
    return { confirmed: false, webVersion: 0 };
  }
}

export async function desktopResetOtaBundle() {
  if (!isRealDesktopHost()) return { reset: false };
  return invokeDesktop('ota:reset', otaParams(), { timeoutMs: 10000 });
}

export async function desktopCheckLocalUpdate({ allowBuild = false } = {}) {
  if (!isRealDesktopHost()) return { available: false, hasUpdate: false };
  return invokeDesktop('localUpdate:check', { allowBuild: Boolean(allowBuild) }, {
    timeoutMs: allowBuild ? 120000 : 15000,
  });
}

export async function desktopApplyLocalUpdate(hash = '') {
  if (!isRealDesktopHost()) return { applied: false };
  return invokeDesktop('localUpdate:apply', { hash: String(hash || '') }, { timeoutMs: 10000 });
}

export function onDesktopOtaProgress(listener) {
  return subscribeDesktopEvent('otaUpdateProgress', listener);
}

export function onDesktopAppResume(listener) {
  return subscribeDesktopEvent('appResume', listener);
}

export function onDesktopTrayCheckUpdate(listener) {
  return subscribeDesktopEvent('trayCheckUpdate', listener);
}

export function onDesktopShortcutChange(listener) {
  return subscribeDesktopEvent('shortcutChanged', listener);
}

export async function desktopGetShortcutStatus() {
  if (!isRealDesktopHost()) {
    return {
      desktopExists: false,
      startMenuExists: false,
      desktopPath: '',
      startMenuPath: '',
      currentExePath: '',
      canonicalExePath: '',
      isInstalledCanonical: false,
      isRunningOnDesktop: false,
    };
  }
  return invokeDesktop('desktop:getShortcutStatus', {}, { timeoutMs: 5000 });
}

export async function desktopCreateShortcut({ includeStartMenu = true } = {}) {
  if (!isRealDesktopHost()) {
    throw new Error('仅在 Windows 桌面客户端中支持创建桌面快捷方式。');
  }
  return invokeDesktop('desktop:createShortcut', { includeStartMenu }, { timeoutMs: 15000 });
}

export async function desktopRemoveShortcut() {
  if (!isRealDesktopHost()) {
    return { desktopExists: false };
  }
  return invokeDesktop('desktop:removeShortcut', {}, { timeoutMs: 5000 });
}

export async function desktopGetPreferences() {
  if (!isRealDesktopHost()) {
    return { closeToTray: false, autoCheckUpdates: true };
  }
  return invokeDesktop('desktop:getPreferences', {}, { timeoutMs: 5000 });
}

export async function desktopSetPreferences({ closeToTray, autoCheckUpdates }) {
  if (!isRealDesktopHost()) {
    return { closeToTray: Boolean(closeToTray), autoCheckUpdates: autoCheckUpdates !== false };
  }
  return invokeDesktop('desktop:setPreferences', { closeToTray, autoCheckUpdates }, { timeoutMs: 5000 });
}

export function initNativeDesktopRuntime() {
  if (!isNativeDesktop() || typeof document === 'undefined') return () => {};
  ensureBridgeWired();
  const root = document.documentElement;
  root.dataset.desktopTextSize = getDesktopTextSize();
  root.dataset.desktopPlatform = getDesktopPlatform();
  root.classList.add('is-native-desktop');
  const currentTheme = root.dataset.theme === 'dark' ? 'dark' : 'light';
  void desktopSyncTheme(currentTheme);
  return () => {
    root.classList.remove('is-native-desktop');
    delete root.dataset.desktopTextSize;
    delete root.dataset.desktopPlatform;
  };
}
