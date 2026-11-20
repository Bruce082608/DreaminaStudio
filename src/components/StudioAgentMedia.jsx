import { useEffect, useState } from 'react';
import { AlertTriangle, Film, ImageIcon, Loader2, Music, X } from 'lucide-react';
import { loadAssetThumbUrl } from '../utils/assetBlobs';
import { formatUserError } from '../utils/userErrors';

function useReferenceImageUrl(reference, token) {
  const [loaded, setLoaded] = useState({ id: '', url: '', failed: false });
  const needsFetch = !reference.previewUrl && reference.mediaType === 'image' && Boolean(reference.id) && Boolean(token);
  useEffect(() => {
    if (!needsFetch) return undefined;
    let cancelled = false;
    let ownedUrl = '';
    loadAssetThumbUrl(reference.id, token)
      .then((url) => {
        if (cancelled) URL.revokeObjectURL(url);
        else { ownedUrl = url; setLoaded({ id: reference.id, url, failed: false }); }
      })
      .catch(() => {
        if (!cancelled) setLoaded({ id: reference.id, url: '', failed: true });
      });
    return () => {
      cancelled = true;
      if (ownedUrl) URL.revokeObjectURL(ownedUrl);
    };
  }, [needsFetch, reference.id, token]);
  if (reference.previewUrl) return { url: reference.previewUrl, failed: false };
  if (loaded.id !== reference.id) return { url: '', failed: false };
  return loaded;
}

const KIND_ICONS = { image: ImageIcon, video: Film, audio: Music };

/** A small tile for an attached image, video or audio file. */
export function ReferenceTile({ reference, token, label, onRemove, onRetry, compact = false }) {
  const { url, failed } = useReferenceImageUrl(reference, token);
  const Icon = KIND_ICONS[reference.mediaType] || ImageIcon;
  const uploading = ['queued', 'uploading'].includes(reference.status);
  const hasError = Boolean(reference.error) || failed;
  const caption = label || reference.name;

  return (
    <div
      className={`agent-reference-tile ${compact ? 'compact' : ''} ${hasError ? 'error' : ''}`}
      title={reference.error ? formatUserError(reference.error) : reference.name}
    >
      <span className="agent-reference-visual">
        {url && !failed ? <img src={url} alt="" /> : <Icon size={compact ? 13 : 16} />}
        {uploading ? <span className="agent-reference-overlay"><Loader2 className="spin" size={14} /></span> : null}
        {reference.error ? <span className="agent-reference-overlay"><AlertTriangle size={14} /></span> : null}
      </span>
      <small>{caption}</small>
      {uploading ? <small role="status">{reference.status === 'queued' ? '等待上传' : '上传中'}</small> : null}
      {onRetry ? <button type="button" className="upload-retry" onClick={onRetry}>重试</button> : null}
      {onRetry && reference.error ? <small role="alert">{formatUserError(reference.error)}</small> : null}
      {onRemove ? (
        <button type="button" className="agent-reference-remove" aria-label={`移除 ${reference.name}`} onClick={onRemove}>
          <X size={11} />
        </button>
      ) : null}
    </div>
  );
}
