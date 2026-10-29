import { apiBlobRequest } from './api';

// Library assets are private uploads: fetch each once with the token and keep
// it for the session. The composer makes its own object URL from the blob.
const blobCache = new Map();
const thumbUrlCache = new Map();

export function loadAssetBlob(id, token) {
  if (!blobCache.has(id)) {
    const pending = apiBlobRequest(`/agent/uploads/${encodeURIComponent(id)}`, { authToken: token })
      .catch((error) => {
        blobCache.delete(id);
        throw error;
      });
    blobCache.set(id, pending);
  }
  return blobCache.get(id);
}

/** Seed the cache with a just-uploaded local file so it needs no download. */
export function rememberAssetBlob(id, blob) {
  blobCache.set(id, Promise.resolve(blob));
}

export function loadAssetThumbUrl(id, token) {
  if (!thumbUrlCache.has(id)) {
    const pending = loadAssetBlob(id, token)
      .then((blob) => URL.createObjectURL(blob))
      .catch((error) => {
        thumbUrlCache.delete(id);
        throw error;
      });
    thumbUrlCache.set(id, pending);
  }
  return thumbUrlCache.get(id);
}

export function forgetAsset(id) {
  blobCache.delete(id);
  const thumb = thumbUrlCache.get(id);
  thumbUrlCache.delete(id);
  thumb?.then((url) => URL.revokeObjectURL(url)).catch(() => {});
}
