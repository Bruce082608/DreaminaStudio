import { useCallback, useEffect, useRef, useState } from 'react';
import { loadAssetBlob, loadAssetThumbUrl, sessionIdentity } from '../utils/assetBlobs';

/**
 * Loads an asset thumbnail (or original when `original` is true) once visible.
 *
 * When a server-signed `thumbUrl` is available for a thumbnail tile, the image
 * loads directly via `<img src>` so the browser HTTP disk cache handles it with
 * zero JS Blob/Canvas overhead. If that direct URL fails (expired after a long
 * idle tab, or server lacks ffmpeg), `onError` falls back to the authenticated
 * thumbnail / blob loader automatically.
 */
export default function useAssetThumb(id, token, previewUrl, original = false, options = {}) {
  const { enabled = true, rootRef = null, thumbUrl = '', sessionKey = '' } = options || {};
  const ref = useRef(null);
  const tokenRef = useRef(token);
  useEffect(() => { tokenRef.current = token; }, [token]);

  const effectiveSession = sessionIdentity(token, sessionKey);
  const [directFailedKey, setDirectFailedKey] = useState('');
  const directKey = !original && !previewUrl && thumbUrl ? `${id}:${thumbUrl}` : '';
  const useDirect = Boolean(directKey) && directFailedKey !== directKey;
  const [state, setState] = useState({ id: '', url: '', failed: false });

  useEffect(() => {
    if (previewUrl || !enabled || !id || !effectiveSession || useDirect) return undefined;
    const node = ref.current;
    let cancelled = false;
    let ownedUrl = '';
    const controller = new AbortController();
    const load = () => {
      const currentToken = tokenRef.current;
      if (!currentToken) return;
      const request = original
        ? loadAssetBlob(id, currentToken, { signal: controller.signal, sessionKey }).then((blob) => URL.createObjectURL(blob))
        : loadAssetThumbUrl(id, currentToken, { signal: controller.signal, sessionKey });
      request
        .then((url) => {
          if (cancelled) URL.revokeObjectURL(url);
          else { ownedUrl = url; setState({ id, url, failed: false }); }
        })
        .catch(() => {
          if (!cancelled && !controller.signal.aborted) setState({ id, url: '', failed: true });
        });
    };
    if (!node || typeof IntersectionObserver === 'undefined') {
      load();
      return () => {
        cancelled = true;
        controller.abort();
        if (ownedUrl) URL.revokeObjectURL(ownedUrl);
      };
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        load();
      }
    }, { root: rootRef?.current || null, rootMargin: '200px' });
    observer.observe(node);
    return () => {
      cancelled = true;
      observer.disconnect();
      controller.abort();
      if (ownedUrl) URL.revokeObjectURL(ownedUrl);
    };
  }, [id, effectiveSession, sessionKey, previewUrl, original, enabled, useDirect, rootRef]);

  const onError = useCallback(() => {
    if (useDirect && directKey) {
      setDirectFailedKey(directKey);
    } else if (id) {
      setState({ id, url: '', failed: true });
    }
  }, [useDirect, directKey, id]);

  if (previewUrl) return { ref, url: previewUrl, failed: false, onError: undefined };
  if (!enabled) return { ref, url: '', failed: false, onError: undefined };
  if (useDirect) return { ref, url: thumbUrl, failed: false, onError };
  return { ref, url: state.id === id ? state.url : '', failed: state.id === id && state.failed, onError };
}
