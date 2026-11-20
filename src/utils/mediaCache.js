import { apiBlobRequest } from './api.js';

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
  return {
    get(key, loader) {
      if (entries.has(key)) { const entry = entries.get(key); entries.delete(key); entries.set(key, entry); return entry.promise; }
      const generation = epoch;
      const entry = {};
      entry.promise = Promise.resolve().then(loader).then((blob) => {
        if (generation === epoch && entries.get(key) === entry) {
          entry.size = blob.size; total += blob.size; trim();
        }
        return blob;
      }).catch((error) => { if (entries.get(key) === entry) remove(key); throw error; });
      entries.set(key, entry);
      trim();
      return entry.promise;
    },
    remove,
    clear() { epoch += 1; entries.clear(); total = 0; },
    stats() { return { bytes: total, entries: entries.size }; },
  };
}

const originals = createBlobCache();
const thumbnails = createBlobCache(8 * 1024 * 1024, 100);
let sessionToken = '';
function selectSession(token) {
  if (sessionToken !== token) { clearMediaCache(); sessionToken = token; }
}
export function clearMediaCache() { sessionToken = ''; originals.clear(); thumbnails.clear(); }
export function loadAssetBlob(id, token) {
  selectSession(token);
  return originals.get(id, () => apiBlobRequest('/agent/uploads/' + encodeURIComponent(id), { authToken: token, requestPolicy: { timeoutMs: 30000 } }));
}
export function rememberAssetBlob(id, blob, token) { selectSession(token); originals.get(id, () => blob); }
async function resizeThumbnail(blob) {
  if (typeof createImageBitmap !== 'function' || typeof document === 'undefined') return blob;
  const bitmap = await createImageBitmap(blob);
  try {
    const scale = Math.min(1, 320 / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement('canvas');
    canvas.width = Math.max(1, Math.round(bitmap.width * scale)); canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve) => canvas.toBlob((result) => resolve(result || blob), 'image/webp', .8));
  } finally { bitmap.close(); }
}
export async function loadAssetThumbUrl(id, token) {
  selectSession(token);
  const blob = await thumbnails.get(id, async () => {
    if (sessionToken !== token) throw new DOMException('媒体会话已切换', 'AbortError');
    const full = await loadAssetBlob(id, token);
    try { return await resizeThumbnail(full); } catch { return full; }
  });
  return URL.createObjectURL(blob);
}
export function forgetAsset(id) { originals.remove(id); thumbnails.remove(id); }
