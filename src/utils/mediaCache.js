import { apiBlobRequest } from './api.js';

function createAbortError() {
  return new DOMException('已取消', 'AbortError');
}

/**
 * Derive a stable per-user session key from an explicit userId or the email
 * inside a Dreamina auth token so routine /auth/refresh token rotation for the
 * same user does not wipe cached blobs and thumbnails.
 */
export function sessionIdentity(token, sessionKey = '') {
  const explicit = String(sessionKey || '').trim();
  if (explicit) return `user:${explicit}`;
  const raw = String(token || '').trim();
  if (!raw) return '';
  const dot = raw.indexOf('.');
  if (dot > 0 && typeof atob === 'function') {
    try {
      const encoded = raw.slice(0, dot).replace(/-/g, '+').replace(/_/g, '/');
      const padded = encoded + '='.repeat((4 - (encoded.length % 4)) % 4);
      const parsed = JSON.parse(atob(padded));
      if (typeof parsed?.email === 'string' && parsed.email.trim()) {
        return `email:${parsed.email.trim().toLowerCase()}`;
      }
    } catch {
      // Non-standard or test token: fall back to the raw token string.
    }
  }
  return `token:${raw}`;
}

export function createBlobCache(maxBytes = 64 * 1024 * 1024, maxEntries = 64) {
  const entries = new Map();
  let total = 0;
  let epoch = 0;
  function remove(key) { const item = entries.get(key); total -= item?.size || 0; entries.delete(key); }
  function trim() {
    for (const [key, entry] of entries) {
      if (total <= maxBytes && entries.size <= maxEntries) break;
      if (entry.size !== undefined) remove(key);
    }
  }
  function attachSignal(key, entry, signal) {
    if (!signal) {
      entry.waiters += 1;
      return entry.promise;
    }
    if (signal.aborted) return Promise.reject(createAbortError());
    if (entry.settled) return entry.promise;
    entry.waiters += 1;
    return new Promise((resolve, reject) => {
      const onAbort = () => {
        entry.waiters = Math.max(0, entry.waiters - 1);
        if (entry.waiters === 0 && !entry.settled) {
          if (entries.get(key) === entry) remove(key);
          entry.controller.abort();
        }
        reject(createAbortError());
      };
      signal.addEventListener('abort', onAbort, { once: true });
      entry.promise.then(
        (blob) => {
          signal.removeEventListener('abort', onAbort);
          if (signal.aborted) reject(createAbortError());
          else resolve(blob);
        },
        (error) => {
          signal.removeEventListener('abort', onAbort);
          reject(signal.aborted ? createAbortError() : error);
        },
      );
    });
  }
  return {
    get(key, loader, signal = undefined) {
      if (signal?.aborted) return Promise.reject(createAbortError());
      if (entries.has(key)) {
        const entry = entries.get(key);
        if (!entry.controller.signal.aborted) {
          entries.delete(key);
          entries.set(key, entry);
          return attachSignal(key, entry, signal);
        }
        remove(key);
      }
      const generation = epoch;
      const controller = new AbortController();
      const entry = { controller, waiters: 0, settled: false, size: undefined, promise: null };
      entry.promise = Promise.resolve().then(() => loader(controller.signal)).then((blob) => {
        entry.settled = true;
        if (generation === epoch && entries.get(key) === entry) {
          entry.size = blob.size; total += blob.size; trim();
        }
        return blob;
      }).catch((error) => {
        entry.settled = true;
        if (entries.get(key) === entry) remove(key);
        throw error;
      });
      // Prevent unhandled rejection warnings if every waiter cancels early.
      entry.promise.catch(() => {});
      entries.set(key, entry);
      trim();
      return attachSignal(key, entry, signal);
    },
    has(key) { return entries.has(key); },
    remove,
    clear() {
      epoch += 1;
      for (const entry of entries.values()) {
        if (!entry.settled) entry.controller.abort();
      }
      entries.clear();
      total = 0;
    },
    stats() { return { bytes: total, entries: entries.size }; },
  };
}

const originals = createBlobCache();
const thumbnails = createBlobCache(8 * 1024 * 1024, 100);
let currentSession = '';

function selectSession(token, sessionKey = '') {
  const next = sessionIdentity(token, sessionKey);
  if (currentSession !== next) {
    clearMediaCache();
    currentSession = next;
  }
}

export function clearMediaCache() {
  currentSession = '';
  originals.clear();
  thumbnails.clear();
}

export function loadAssetBlob(id, token, options = {}) {
  const { signal, sessionKey = '' } = options || {};
  selectSession(token, sessionKey);
  return originals.get(
    id,
    (loaderSignal) => apiBlobRequest('/agent/uploads/' + encodeURIComponent(id), {
      authToken: token,
      signal: loaderSignal,
      requestPolicy: { timeoutMs: 30000 },
    }),
    signal,
  );
}

export function rememberAssetBlob(id, blob, token, sessionKey = '') {
  selectSession(token, sessionKey);
  originals.get(id, () => blob);
}

async function fetchServerThumbnail(id, token, signal) {
  const blob = await apiBlobRequest(`/agent/uploads/${encodeURIComponent(id)}/thumb`, {
    authToken: token,
    signal,
    requestPolicy: { timeoutMs: 15000, maxRetries: 1, retryDelayMs: 400 },
  });
  if (!blob || !String(blob.type || '').toLowerCase().startsWith('image/')) {
    throw new Error('THUMB_UNAVAILABLE');
  }
  return blob;
}

async function resizeThumbnail(blob) {
  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') return blob;
  const bitmap = await createImageBitmap(blob);
  try {
    const scale = Math.min(1, 320 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve) => canvas.toBlob((result) => resolve(result || blob), 'image/webp', 0.8));
  } finally {
    bitmap.close();
  }
}

export async function loadAssetThumbBlob(id, token, options = {}) {
  const { signal, sessionKey = '' } = options || {};
  const expectedSession = sessionIdentity(token, sessionKey);
  selectSession(token, sessionKey);
  return thumbnails.get(id, async (loaderSignal) => {
    if (currentSession !== expectedSession) throw new DOMException('媒体会话已切换', 'AbortError');
    if (originals.has(id)) {
      const full = await loadAssetBlob(id, token, { signal: loaderSignal, sessionKey });
      try { return await resizeThumbnail(full); } catch { return full; }
    }
    try {
      return await fetchServerThumbnail(id, token, loaderSignal);
    } catch (error) {
      if (loaderSignal?.aborted || error?.code === 'REQUEST_ABORTED' || error?.name === 'AbortError') {
        throw error;
      }
      const full = await loadAssetBlob(id, token, { signal: loaderSignal, sessionKey });
      try { return await resizeThumbnail(full); } catch { return full; }
    }
  }, signal);
}

export async function loadAssetThumbUrl(id, token, options = {}) {
  const blob = await loadAssetThumbBlob(id, token, options);
  return URL.createObjectURL(blob);
}

export function forgetAsset(id) { originals.remove(id); thumbnails.remove(id); }
