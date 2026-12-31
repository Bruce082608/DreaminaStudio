import { registerBackHandler } from './backNavigation';
import {
  DESKTOP_SERVER_PRESETS,
  desktopApplyOtaUpdate,
  desktopCancelUpdateDownload,
  desktopConfirmOtaBundle,
  desktopDownloadAndInstallUpdate,
  desktopDownloadOtaUpdate,
  desktopGetAppInfo,
  desktopGetServerConfig,
  desktopOpenExternalUrl,
  desktopProbeServer,
  desktopResetOtaBundle,
  desktopSaveMedia,
  desktopSetServerConfig,
  desktopShowNotification,
  desktopSyncTheme,
  initNativeDesktopRuntime,
  isNativeDesktop,
  isRealDesktopHost,
  onDesktopAppResume,
  onDesktopOtaProgress,
  onDesktopUpdateProgress,
} from './desktopBridge';

export { initNativeDesktopRuntime, isNativeDesktop, isRealDesktopHost };

export function isNativeApp() {
  return isNativeDesktop();
}

export function isNativeAndroid() {
  return false;
}

export function getDefaultServerPresets() {
  return DESKTOP_SERVER_PRESETS;
}

export async function getNativeAppInfo() {
  if (isNativeDesktop()) {
    return desktopGetAppInfo();
  }
  return {
    isNative: false,
    platform: 'web',
    versionName: '',
    versionCode: 0,
    serverUrl: typeof window !== 'undefined' ? window.location.origin : '',
    apiPrefix: '/api',
    presets: DESKTOP_SERVER_PRESETS,
  };
}

export async function getServerConfig() {
  if (isNativeDesktop()) {
    return desktopGetServerConfig();
  }
  return {
    serverUrl: typeof window !== 'undefined' ? window.location.origin : '',
    apiPrefix: '/api',
    presets: DESKTOP_SERVER_PRESETS,
  };
}

export async function setServerConfig({ serverUrl, apiPrefix }) {
  if (isNativeDesktop()) {
    return desktopSetServerConfig({ serverUrl, apiPrefix });
  }
  throw new Error('仅在客户端中支持切换后端服务器地址。');
}

export async function probeServer(serverUrl) {
  if (isNativeDesktop()) {
    return desktopProbeServer(serverUrl);
  }
  throw new Error('仅在客户端中支持检测服务器连通性。');
}

export function holdDarkSystemBars() {
  return () => {};
}

export async function syncNativeSystemBars(theme) {
  if (isNativeDesktop()) {
    await desktopSyncTheme(theme);
  }
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const value = typeof reader.result === 'string' ? reader.result : '';
      const comma = value.indexOf(',');
      resolve(comma >= 0 ? value.slice(comma + 1) : value);
    };
    reader.onerror = () => reject(reader.error || new Error('读取文件数据失败'));
    reader.readAsDataURL(blob);
  });
}

export async function saveNativeMedia({ url = '', blob = null, filename, mimeType = '', authToken = '', signal }) {
  if (isNativeDesktop() && isRealDesktopHost()) {
    const payload = { filename, mimeType: mimeType || blob?.type || '' };
    if (url && !blob) {
      payload.url = url;
      if (authToken) payload.authToken = authToken;
    } else if (blob) {
      payload.base64Data = await blobToBase64(blob);
    } else {
      throw new Error('没有可保存的媒体文件。');
    }
    if (signal?.aborted) throw new DOMException('下载已取消', 'AbortError');
    return desktopSaveMedia(payload);
  }
  return null;
}

export async function shareNativeMedia() {
  return null;
}

export async function openNativeExternalUrl(url) {
  if (!url) return false;
  if (isNativeDesktop()) {
    return desktopOpenExternalUrl(url);
  }
  window.open(url, '_blank', 'noopener,noreferrer');
  return true;
}

export async function showNativeToast(message) {
  if (!message) return;
  if (isNativeDesktop() && isRealDesktopHost()) {
    await desktopShowNotification({ title: '梦之镜', body: message });
  }
}

export async function triggerNativeHaptic() {}

export async function checkInstallPermission() {
  return { canInstall: false, hasPendingApk: false, pendingVersionCode: 0 };
}

export async function openInstallPermissionSettings() {
  throw new Error('仅在 Android 客户端中支持打开系统安装权限设置。');
}

export async function downloadAndInstallUpdate({ url, fileName = '', sha256 = '', versionCode = 0 }) {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopDownloadAndInstallUpdate({ url, fileName, sha256, versionCode });
  }
  throw new Error('仅在原生客户端中支持应用内下载安装更新。');
}

export async function cancelUpdateDownload() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopCancelUpdateDownload();
  }
  return { cancelled: false };
}

export async function installPendingUpdate() {
  return { status: 'no_pending_apk' };
}

export function onAppUpdateProgress(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopUpdateProgress(listener);
  }
  return () => {};
}

export async function downloadOtaUpdate({ url, bundleVersion, label = '', sha256 = '' }) {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopDownloadOtaUpdate({ url, bundleVersion, label, sha256 });
  }
  throw new Error('仅在原生客户端中支持应用内热更新。');
}

export async function applyOtaUpdate(hash = '') {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopApplyOtaUpdate(hash);
  }
  return { applied: false };
}

export async function confirmNativeOtaBundle() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopConfirmOtaBundle();
  }
  return { confirmed: false, webVersion: 0 };
}

export async function resetNativeOtaBundle() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopResetOtaBundle();
  }
  return { reset: false };
}

export function onOtaUpdateProgress(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopOtaProgress(listener);
  }
  return () => {};
}

export function onNativeAppResume(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopAppResume(listener);
  }
  return () => {};
}

export async function hideNativeSplash() {}

/**
 * Registers a back-button interceptor. Return true from the handler when it
 * consumed the press. Pages pass a lower ``layer`` (see backNavigation.js) so
 * that overlays opened above them always close first.
 */
export function registerNativeBackHandler(handler, options) {
  return registerBackHandler(handler, options);
}

export function initNativeAndroidRuntime() {
  return () => {};
}
