// Installable-app (PWA) helpers: service worker registration, standalone
// detection and the browser's install prompt.

import { isNativeApp } from './nativeBridge.js';

const INSTALL_EVENT = 'dreamina:install-prompt';
let deferredInstallPrompt = null;

// The first navigation loads the bundle before a worker is controlling the
// tab. Hand over only the public code and styles already used on this page.
function rememberLoadedModules() {
  const worker = navigator.serviceWorker.controller;
  if (!worker) return;
  const paths = new Set();
  for (const entry of performance.getEntriesByType('resource')) {
    const url = new URL(entry.name, location.href);
    if (url.origin === location.origin && /^\/assets\/[^/]+\.(js|css)$/.test(url.pathname) && !url.search) {
      paths.add(url.pathname);
    }
  }
  if (paths.size) worker.postMessage({ type: 'remember-modules', paths: [...paths] });
}

export function registerServiceWorker() {
  if (typeof window === 'undefined' || !('serviceWorker' in navigator)) return;
  if (isNativeApp()) return;
  // The dev server serves modules that change on every edit; keep it uncached.
  if (!import.meta.env?.PROD) return;

  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredInstallPrompt = event;
    window.dispatchEvent(new Event(INSTALL_EVENT));
  });
  window.addEventListener('appinstalled', () => {
    deferredInstallPrompt = null;
    window.dispatchEvent(new Event(INSTALL_EVENT));
  });

  window.addEventListener('load', () => {
    navigator.serviceWorker.addEventListener('controllerchange', rememberLoadedModules);
    navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => {
      // The site still works without offline support.
    });
  });
}

export function isStandaloneDisplay() {
  if (typeof window === 'undefined') return false;
  return Boolean(
    window.matchMedia?.('(display-mode: standalone)').matches
    || window.matchMedia?.('(display-mode: fullscreen)').matches
    || window.navigator.standalone,
  );
}

export function isTouchPhone() {
  if (typeof window === 'undefined') return false;
  return Boolean(window.matchMedia?.('(hover: none) and (pointer: coarse)').matches)
    && Math.min(window.screen?.width || 0, window.screen?.height || 0) < 900;
}

/** iPhone / iPad Safari, where installing goes through Share → Add to Home Screen. */
export function isIosSafari() {
  if (typeof navigator === 'undefined') return false;
  const ua = navigator.userAgent || '';
  const isIos = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1);
  // Chrome, Firefox, Edge and in-app browsers on iOS cannot add to the home screen the same way.
  const isOtherBrowser = /CriOS|FxiOS|EdgiOS|OPiOS|MicroMessenger|QQ\/|Weibo/i.test(ua);
  return isIos && !isOtherBrowser;
}

export function canPromptInstall() {
  return Boolean(deferredInstallPrompt);
}

export async function promptInstall() {
  const event = deferredInstallPrompt;
  if (!event) return false;
  deferredInstallPrompt = null;
  event.prompt();
  const choice = await event.userChoice.catch(() => null);
  window.dispatchEvent(new Event(INSTALL_EVENT));
  return choice?.outcome === 'accepted';
}

export function onInstallPromptChange(listener) {
  window.addEventListener(INSTALL_EVENT, listener);
  return () => window.removeEventListener(INSTALL_EVENT, listener);
}
