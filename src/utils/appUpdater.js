import { apiRequest } from './api';
import { getNativeAppInfo, isNativeAndroid } from './nativeBridge';

export const SKIPPED_UPDATE_STORAGE_KEY = 'dreamina_android_skipped_update';
export const SKIP_COOLDOWN_MS = 24 * 60 * 60 * 1000;

let lastCheckSnapshot = null;
const snapshotListeners = new Set();
const openDialogListeners = new Set();
const triggerOtaListeners = new Set();

function getDefaultStorage() {
  try {
    return typeof window !== 'undefined' ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function formatFileSize(bytes) {
  const value = Number(bytes) || 0;
  if (value <= 0) return '';
  if (value < 1024) return `${value} B`;
  const kb = value / 1024;
  if (kb < 1024) return `${kb.toFixed(kb >= 100 ? 0 : 1)} KB`;
  const mb = kb / 1024;
  if (mb < 1024) return `${mb.toFixed(mb >= 100 ? 0 : 1)} MB`;
  return `${(mb / 1024).toFixed(2)} GB`;
}

export function formatReleaseDate(timestampSeconds) {
  const seconds = Number(timestampSeconds) || 0;
  if (seconds <= 0) return '';
  const date = new Date(seconds * 1000);
  if (Number.isNaN(date.getTime())) return '';
  const yyyy = date.getFullYear();
  const mm = String(date.getMonth() + 1).padStart(2, '0');
  const dd = String(date.getDate()).padStart(2, '0');
  const hh = String(date.getHours()).padStart(2, '0');
  const min = String(date.getMinutes()).padStart(2, '0');
  return `${yyyy}-${mm}-${dd} ${hh}:${min}`;
}

export function resolveBrowserDownloadUrl(downloadUrl, serverUrl = '', apiPrefix = '/api') {
  const trimmed = String(downloadUrl || '').trim();
  if (!trimmed) return '';
  if (/^https?:\/\//i.test(trimmed)) return trimmed;
  const base = String(serverUrl || '').trim().replace(/\/+$/, '');
  const normalizedPrefix = String(apiPrefix || '').trim().replace(/\/+$/, '');
  let path = trimmed.startsWith('/') ? trimmed : `/${trimmed}`;
  if (path === '/api') {
    path = normalizedPrefix || '/';
  } else if (path.startsWith('/api/')) {
    path = `${normalizedPrefix}${path.slice(4)}`;
  } else if (normalizedPrefix && !path.startsWith(`${normalizedPrefix}/`)) {
    path = `${normalizedPrefix}${path}`;
  }
  return base ? `${base}${path}` : path;
}

export function readSkippedUpdate(storage = getDefaultStorage()) {
  if (!storage) return null;
  try {
    const raw = storage.getItem(SKIPPED_UPDATE_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (!parsed || typeof parsed !== 'object') return null;
    const versionCode = Number(parsed.versionCode) || 0;
    const skippedAt = Number(parsed.skippedAt) || 0;
    if (versionCode <= 0 || skippedAt <= 0) return null;
    return { versionCode, skippedAt };
  } catch {
    return null;
  }
}

export function isUpdateSkipped(versionCode, nowMs = Date.now(), storage = getDefaultStorage()) {
  const code = Number(versionCode) || 0;
  if (code <= 0) return false;
  const skipped = readSkippedUpdate(storage);
  if (!skipped || skipped.versionCode !== code) return false;
  return nowMs - skipped.skippedAt < SKIP_COOLDOWN_MS;
}

export function markUpdateSkipped(versionCode, nowMs = Date.now(), storage = getDefaultStorage()) {
  const code = Number(versionCode) || 0;
  if (!storage || code <= 0) return;
  try {
    storage.setItem(SKIPPED_UPDATE_STORAGE_KEY, JSON.stringify({ versionCode: code, skippedAt: nowMs }));
  } catch {
    // Storage quota or private mode; ignore gracefully.
  }
}

export function clearSkippedUpdate(storage = getDefaultStorage()) {
  if (!storage) return;
  try {
    storage.removeItem(SKIPPED_UPDATE_STORAGE_KEY);
  } catch {
    // Ignore storage errors.
  }
}

export function evaluateUpdateResponse(
  payload,
  {
    currentVersionCode = 0,
    currentVersionName = '',
    currentWebVersion = 0,
    force = false,
    nowMs = Date.now(),
    storage = getDefaultStorage(),
  } = {},
) {
  const currentCode = Math.max(0, Number(currentVersionCode) || 0);
  const currentWeb = Math.max(0, Number(currentWebVersion) || 0);
  const available = Boolean(payload?.available && payload?.latest);
  const latest = available ? payload.latest : null;
  const latestCode = latest ? Math.max(0, Number(latest.versionCode) || 0) : 0;
  const minSupported = latest ? Math.max(0, Number(latest.minSupportedVersionCode) || 0) : 0;

  const hasUpdate = Boolean(
    available && (
      typeof payload?.hasUpdate === 'boolean'
        ? payload.hasUpdate
        : (currentCode > 0 && latestCode > currentCode)
    ),
  );
  const mustUpdate = Boolean(
    hasUpdate && (
      Boolean(payload?.mustUpdate)
      || Boolean(latest?.forceUpdate)
      || (minSupported > 0 && currentCode > 0 && currentCode < minSupported)
    ),
  );
  const skipped = hasUpdate && !mustUpdate && isUpdateSkipped(latestCode, nowMs, storage);
  const shouldPrompt = hasUpdate && (mustUpdate || force || !skipped);

  const rawOta = payload?.ota && typeof payload.ota === 'object' ? payload.ota : null;
  const otaAvailable = Boolean(rawOta?.available && rawOta?.latest);
  const otaLatest = otaAvailable ? rawOta.latest : null;
  const otaVersion = otaLatest ? Math.max(0, Number(otaLatest.bundleVersion) || 0) : 0;
  const otaMinNative = otaLatest ? Math.max(1, Number(otaLatest.minNativeVersionCode) || 2) : 2;
  const otaHasUpdate = Boolean(
    otaAvailable
    && !mustUpdate
    && (
      typeof rawOta?.hasUpdate === 'boolean'
        ? rawOta.hasUpdate
        : (currentCode >= otaMinNative && otaVersion > currentWeb)
    ),
  );
  const otaMustReload = Boolean(otaHasUpdate && (Boolean(rawOta?.mustReload) || Boolean(otaLatest?.forceReload)));

  return {
    available,
    latest,
    hasUpdate,
    mustUpdate,
    skipped,
    shouldPrompt,
    ota: {
      available: otaAvailable,
      hasUpdate: otaHasUpdate,
      mustReload: otaMustReload,
      latest: otaLatest,
    },
    currentVersionCode: currentCode,
    currentVersionName: String(currentVersionName || ''),
    currentWebVersion: currentWeb,
    checkedAt: nowMs,
  };
}

export function getLastUpdateCheck() {
  return lastCheckSnapshot;
}

export function setLastUpdateCheck(snapshot) {
  lastCheckSnapshot = snapshot;
  snapshotListeners.forEach((listener) => {
    try {
      listener(snapshot);
    } catch {
      // Keep notifying other subscribers.
    }
  });
}

export function subscribeLastUpdateCheck(listener) {
  if (typeof listener !== 'function') return () => {};
  snapshotListeners.add(listener);
  return () => snapshotListeners.delete(listener);
}

export function openUpdateDialog(result) {
  if (!result?.latest) return;
  openDialogListeners.forEach((listener) => {
    try {
      listener(result);
    } catch {
      // Keep notifying other subscribers.
    }
  });
}

export function subscribeOpenUpdateDialog(listener) {
  if (typeof listener !== 'function') return () => {};
  openDialogListeners.add(listener);
  return () => openDialogListeners.delete(listener);
}

export function triggerOtaUpdate(otaPayload) {
  if (!otaPayload?.latest) return;
  triggerOtaListeners.forEach((listener) => {
    try {
      listener(otaPayload);
    } catch {
      // Keep notifying other subscribers.
    }
  });
}

export function subscribeTriggerOtaUpdate(listener) {
  if (typeof listener !== 'function') return () => {};
  triggerOtaListeners.add(listener);
  return () => triggerOtaListeners.delete(listener);
}

export async function checkForAndroidUpdate({ force = false, signal } = {}) {
  if (!isNativeAndroid()) {
    return {
      available: false,
      latest: null,
      hasUpdate: false,
      mustUpdate: false,
      skipped: false,
      shouldPrompt: false,
      ota: { available: false, hasUpdate: false, mustReload: false, latest: null },
      currentVersionCode: 0,
      currentVersionName: '',
      currentWebVersion: 0,
      checkedAt: Date.now(),
    };
  }
  const appInfo = await getNativeAppInfo();
  const currentVersionCode = Math.max(0, Number(appInfo?.versionCode) || 0);
  const currentVersionName = String(appInfo?.versionName || '1.0.0');
  const currentWebVersion = Math.max(0, Number(appInfo?.webVersion) || 0);
  const params = new URLSearchParams();
  if (currentVersionCode > 0) params.set('currentVersionCode', String(currentVersionCode));
  params.set('currentWebVersion', String(currentWebVersion));
  const payload = await apiRequest(`/app/android/latest?${params.toString()}`, {
    signal,
    requestPolicy: {
      requestLabel: '检查客户端更新',
      timeoutMs: 10000,
      maxRetries: 1,
      retryDelayMs: 500,
    },
  });
  const result = {
    ...evaluateUpdateResponse(payload, {
      currentVersionCode,
      currentVersionName,
      currentWebVersion,
      force,
    }),
    serverUrl: String(appInfo?.serverUrl || ''),
    apiPrefix: typeof appInfo?.apiPrefix === 'string' ? appInfo.apiPrefix : '/api',
    pendingWebVersion: Math.max(0, Number(appInfo?.pendingWebVersion) || 0),
    pendingWebVersionLabel: String(appInfo?.pendingWebVersionLabel || ''),
  };
  setLastUpdateCheck(result);
  return result;
}
