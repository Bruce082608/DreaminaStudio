import { Capacitor, registerPlugin } from '@capacitor/core';
import { handleBackPress, registerBackHandler } from './backNavigation';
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

const DreaminaNative = registerPlugin('DreaminaNative');

const DEFAULT_SERVER_PRESETS = [
  {
    id: 'production',
    label: '线上服务器',
    description: '连接官方线上服务 dreaminastudio.xyz',
    serverUrl: 'https://dreaminastudio.xyz',
    apiPrefix: '/api',
  },
  {
    id: 'emulator',
    label: '本地开发后端（模拟器）',
    description: 'Android 模拟器访问本机 uvicorn (10.0.2.2:8000)',
    serverUrl: 'http://10.0.2.2:8000',
    apiPrefix: '',
  },
];

export function isNativeApp() {
  if (isNativeDesktop()) return true;
  try {
    return Capacitor.isNativePlatform();
  } catch {
    return false;
  }
}

export function isNativeAndroid() {
  try {
    return Capacitor.isNativePlatform() && Capacitor.getPlatform() === 'android';
  } catch {
    return false;
  }
}

export function getDefaultServerPresets() {
  return isNativeDesktop() ? DESKTOP_SERVER_PRESETS : DEFAULT_SERVER_PRESETS;
}

export async function getNativeAppInfo() {
  if (isNativeDesktop()) {
    return desktopGetAppInfo();
  }
  if (!isNativeAndroid()) {
    return {
      isNative: false,
      platform: 'web',
      versionName: '',
      versionCode: 0,
      serverUrl: typeof window !== 'undefined' ? window.location.origin : '',
      apiPrefix: '/api',
      presets: DEFAULT_SERVER_PRESETS,
    };
  }
  try {
    const info = await DreaminaNative.getAppInfo();
    return {
      ...info,
      isNative: true,
      platform: 'android',
      presets: Array.isArray(info?.presets) && info.presets.length ? info.presets : DEFAULT_SERVER_PRESETS,
    };
  } catch {
    return {
      isNative: true,
      platform: 'android',
      versionName: '1.0',
      versionCode: 1,
      serverUrl: 'https://dreaminastudio.xyz',
      apiPrefix: '/api',
      presets: DEFAULT_SERVER_PRESETS,
    };
  }
}

export async function getServerConfig() {
  if (isNativeDesktop()) {
    return desktopGetServerConfig();
  }
  if (!isNativeAndroid()) {
    return {
      serverUrl: typeof window !== 'undefined' ? window.location.origin : '',
      apiPrefix: '/api',
      presets: DEFAULT_SERVER_PRESETS,
    };
  }
  return DreaminaNative.getServerConfig();
}

export async function setServerConfig({ serverUrl, apiPrefix }) {
  if (isNativeDesktop()) {
    return desktopSetServerConfig({ serverUrl, apiPrefix });
  }
  if (!isNativeAndroid()) {
    throw new Error('仅在客户端中支持切换后端服务器地址。');
  }
  return DreaminaNative.setServerConfig({ serverUrl, apiPrefix });
}

export async function probeServer(serverUrl) {
  if (isNativeDesktop()) {
    return desktopProbeServer(serverUrl);
  }
  if (!isNativeAndroid()) {
    throw new Error('仅在客户端中支持检测服务器连通性。');
  }
  return DreaminaNative.probeServer({ serverUrl });
}

let pageTheme = 'light';
let darkSurfaces = 0;

/** A dark full-screen surface (大图预览) needs light status bar icons while it is open. */
export function holdDarkSystemBars() {
  darkSurfaces += 1;
  void applySystemBars();
  return () => {
    darkSurfaces -= 1;
    void applySystemBars();
  };
}

export async function syncNativeSystemBars(theme) {
  pageTheme = theme;
  if (isNativeDesktop()) {
    await desktopSyncTheme(theme);
    return;
  }
  await applySystemBars();
}

async function applySystemBars() {
  if (!isNativeAndroid()) return;
  const dark = pageTheme === 'dark' || darkSurfaces > 0;
  const backgroundColor = pageTheme === 'dark' ? '#171716' : '#f6f6f4';
  try {
    await DreaminaNative.syncSystemBars({ dark, backgroundColor });
  } catch {
    // SystemBars plugin remains active as a baseline fallback.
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

export async function saveNativeMedia({ url = '', blob = null, filename, mimeType = '', authToken = '' }) {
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
    return desktopSaveMedia(payload);
  }
  if (!isNativeAndroid()) return null;
  const payload = { filename, mimeType: mimeType || blob?.type || '' };
  if (url && !blob) {
    payload.url = url;
    if (authToken) payload.authToken = authToken;
  } else if (blob) {
    payload.base64Data = await blobToBase64(blob);
  } else {
    throw new Error('没有可保存的媒体文件。');
  }
  return DreaminaNative.saveMediaToGallery(payload);
}

export async function shareNativeMedia({ url = '', blob = null, filename, mimeType = '', title = '分享作品', authToken = '' }) {
  if (!isNativeAndroid()) return null;
  const payload = { filename, mimeType: mimeType || blob?.type || '', title };
  if (url && !blob) {
    payload.url = url;
    if (authToken) payload.authToken = authToken;
  } else if (blob) {
    payload.base64Data = await blobToBase64(blob);
  } else {
    throw new Error('没有可分享的媒体文件。');
  }
  return DreaminaNative.shareMedia(payload);
}

export async function openNativeExternalUrl(url) {
  if (!url) return false;
  if (isNativeDesktop()) {
    return desktopOpenExternalUrl(url);
  }
  if (!isNativeAndroid()) {
    window.open(url, '_blank', 'noopener,noreferrer');
    return true;
  }
  try {
    await DreaminaNative.openExternalUrl({ url });
    return true;
  } catch {
    window.open(url, '_blank', 'noopener,noreferrer');
    return false;
  }
}

export async function showNativeToast(message, duration = 'short') {
  if (!message) return;
  if (isNativeDesktop() && isRealDesktopHost()) {
    await desktopShowNotification({ title: 'Dreamina Studio', body: message });
    return;
  }
  if (!isNativeAndroid()) return;
  try {
    await DreaminaNative.showToast({ message, duration });
  } catch {
    // Non-fatal UI feedback.
  }
}

export async function triggerNativeHaptic(style = 'light') {
  if (!isNativeAndroid()) return;
  try {
    await DreaminaNative.hapticImpact({ style });
  } catch {
    // Ignore devices with haptics disabled.
  }
}

export async function checkInstallPermission() {
  if (!isNativeAndroid()) {
    return { canInstall: false, hasPendingApk: false, pendingVersionCode: 0 };
  }
  return DreaminaNative.checkInstallPermission();
}

export async function openInstallPermissionSettings() {
  if (!isNativeAndroid()) {
    throw new Error('仅在 Android 客户端中支持打开系统安装权限设置。');
  }
  return DreaminaNative.openInstallPermissionSettings();
}

export async function downloadAndInstallUpdate({ url, fileName = '', sha256 = '', versionCode = 0 }) {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopDownloadAndInstallUpdate({ url, fileName, sha256, versionCode });
  }
  if (!isNativeAndroid()) {
    throw new Error('仅在原生客户端中支持应用内下载安装更新。');
  }
  return DreaminaNative.downloadAndInstallUpdate({ url, fileName, sha256, versionCode });
}

export async function cancelUpdateDownload() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopCancelUpdateDownload();
  }
  if (!isNativeAndroid()) {
    return { cancelled: false };
  }
  try {
    return await DreaminaNative.cancelUpdateDownload();
  } catch {
    return { cancelled: false };
  }
}

export async function installPendingUpdate() {
  if (!isNativeAndroid()) {
    return { status: 'no_pending_apk' };
  }
  return DreaminaNative.installPendingUpdate();
}

export function onAppUpdateProgress(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopUpdateProgress(listener);
  }
  if (!isNativeAndroid()) {
    return () => {};
  }
  let removed = false;
  let handle = null;
  Promise.resolve(DreaminaNative.addListener('appUpdateProgress', listener))
    .then((nextHandle) => {
      if (removed) {
        nextHandle?.remove?.();
      } else {
        handle = nextHandle;
      }
    })
    .catch(() => {});
  return () => {
    removed = true;
    handle?.remove?.();
  };
}

export async function downloadOtaUpdate({ url, bundleVersion, label = '', sha256 = '' }) {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopDownloadOtaUpdate({ url, bundleVersion, label, sha256 });
  }
  if (!isNativeAndroid()) {
    throw new Error('仅在原生客户端中支持应用内热更新。');
  }
  return DreaminaNative.downloadOtaUpdate({ url, bundleVersion, label, sha256 });
}

export async function applyOtaUpdate(hash = '') {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopApplyOtaUpdate(hash);
  }
  if (!isNativeAndroid()) {
    return { applied: false };
  }
  return DreaminaNative.applyOtaUpdate({ hash });
}

export async function confirmNativeOtaBundle() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopConfirmOtaBundle();
  }
  if (!isNativeAndroid()) {
    return { confirmed: false, webVersion: 0 };
  }
  try {
    return await DreaminaNative.confirmOtaBundle();
  } catch {
    return { confirmed: false, webVersion: 0 };
  }
}

export async function resetNativeOtaBundle() {
  if (isNativeDesktop() && isRealDesktopHost()) {
    return desktopResetOtaBundle();
  }
  if (!isNativeAndroid()) {
    return { reset: false };
  }
  return DreaminaNative.resetOtaBundle();
}

export function onOtaUpdateProgress(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopOtaProgress(listener);
  }
  if (!isNativeAndroid()) {
    return () => {};
  }
  let removed = false;
  let handle = null;
  Promise.resolve(DreaminaNative.addListener('otaUpdateProgress', listener))
    .then((nextHandle) => {
      if (removed) {
        nextHandle?.remove?.();
      } else {
        handle = nextHandle;
      }
    })
    .catch(() => {});
  return () => {
    removed = true;
    handle?.remove?.();
  };
}

export function onNativeAppResume(listener) {
  if (typeof listener !== 'function') {
    return () => {};
  }
  if (isNativeDesktop() && isRealDesktopHost()) {
    return onDesktopAppResume(listener);
  }
  if (!isNativeAndroid()) {
    return () => {};
  }
  let removed = false;
  let handle = null;
  import('@capacitor/app')
    .then(({ App: CapApp }) => CapApp.addListener('appStateChange', ({ isActive }) => {
      if (isActive) listener();
    }))
    .then((nextHandle) => {
      if (removed) {
        nextHandle?.remove?.();
      } else {
        handle = nextHandle;
      }
    })
    .catch(() => {});
  return () => {
    removed = true;
    handle?.remove?.();
  };
}

export async function hideNativeSplash() {
  if (!isNativeAndroid()) return;
  try {
    const { SplashScreen } = await import('@capacitor/splash-screen');
    await SplashScreen.hide();
  } catch {
    // Splash auto-hides after launchShowDuration.
  }
}

/**
 * Registers a back-button interceptor. Return true from the handler when it
 * consumed the press. Pages pass a lower ``layer`` (see backNavigation.js) so
 * that overlays opened above them always close first.
 */
export function registerNativeBackHandler(handler, options) {
  return registerBackHandler(handler, options);
}

let backListenerInitialized = false;
let lastExitBackAt = 0;

/**
 * Installs the global Android hardware/gesture back button coordinator and
 * keyboard visibility class toggles on <html>.
 */
export function initNativeAndroidRuntime({ onFallbackBack } = {}) {
  if (!isNativeAndroid()) return () => {};
  document.documentElement.classList.add('is-native-android');

  let cleanupKeyboard = [];
  import('@capacitor/keyboard').then(({ Keyboard }) => {
    Promise.all([
      Keyboard.addListener('keyboardWillShow', (info) => {
        document.documentElement.classList.add('is-keyboard-open');
        if (info?.keyboardHeight) {
          document.documentElement.style.setProperty('--native-keyboard-height', `${info.keyboardHeight}px`);
        }
      }),
      Keyboard.addListener('keyboardDidHide', () => {
        document.documentElement.classList.remove('is-keyboard-open');
        document.documentElement.style.removeProperty('--native-keyboard-height');
      }),
    ]).then((handles) => {
      cleanupKeyboard = handles;
    }).catch(() => {});
  }).catch(() => {});

  if (backListenerInitialized) {
    return () => {
      cleanupKeyboard.forEach((handle) => handle?.remove?.());
    };
  }
  backListenerInitialized = true;

  let backHandle = null;
  import('@capacitor/app').then(({ App: CapApp }) => {
    CapApp.addListener('backButton', async () => {
      if (await handleBackPress()) return;

      if (typeof onFallbackBack === 'function') {
        const consumed = await onFallbackBack();
        if (consumed) return;
      }

      const now = Date.now();
      if (now - lastExitBackAt < 2000) {
        lastExitBackAt = 0;
        await CapApp.exitApp();
      } else {
        lastExitBackAt = now;
        await showNativeToast('再按一次返回键退出 Dreamina Studio');
      }
    }).then((handle) => {
      backHandle = handle;
    }).catch(() => {});
  }).catch(() => {});

  return () => {
    backListenerInitialized = false;
    backHandle?.remove?.();
    cleanupKeyboard.forEach((handle) => handle?.remove?.());
  };
}
