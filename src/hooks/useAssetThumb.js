import { useEffect, useRef, useState } from 'react';
import { loadAssetBlob, loadAssetThumbUrl } from '../utils/assetBlobs';

/** Loads the thumbnail once the tile scrolls into view. */
export default function useAssetThumb(id, token, previewUrl, original = false) {
  const ref = useRef(null);
  const [state, setState] = useState({ id: '', url: '', failed: false });
  useEffect(() => {
    if (previewUrl || !id || !token) return undefined;
    const node = ref.current;
    let cancelled = false;
    let ownedUrl = '';
    const load = () => {
      (original ? loadAssetBlob(id, token).then((blob) => URL.createObjectURL(blob)) : loadAssetThumbUrl(id, token))
        .then((url) => { if (cancelled) URL.revokeObjectURL(url); else { ownedUrl = url; setState({ id, url, failed: false }); } })
        .catch(() => !cancelled && setState({ id, url: '', failed: true }));
    };
    if (!node || typeof IntersectionObserver === 'undefined') {
      load();
      return () => {
        cancelled = true;
        if (ownedUrl) URL.revokeObjectURL(ownedUrl);
      };
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        load();
      }
    }, { rootMargin: '200px' });
    observer.observe(node);
    return () => {
      cancelled = true;
      observer.disconnect();
      if (ownedUrl) URL.revokeObjectURL(ownedUrl);
    };
  }, [id, token, previewUrl, original]);
  if (previewUrl) return { ref, url: previewUrl, failed: false };
  return { ref, url: state.id === id ? state.url : '', failed: state.id === id && state.failed };
}
