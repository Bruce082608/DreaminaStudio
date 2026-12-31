import { useCallback, useEffect, useRef, useState } from 'react';
import { Film } from 'lucide-react';
import { apiRequest, apiRequestPolicies } from '../utils/api';
import { isNativeAndroid } from '../utils/nativeBridge';

const requests = new Map();
function refreshRunMedia(runId, token) {
  const key = token + ':' + runId;
  if (!requests.has(key)) {
    requests.set(key, apiRequest('/agent/runs/' + encodeURIComponent(runId), { authToken: token,
      requestPolicy: apiRequestPolicies.agentRunStatus }).finally(() => requests.delete(key)));
  }
  return requests.get(key);
}

function outputUrl(run, kind, index) {
  const urls = run.scenes?.flatMap((scene) => scene.mediaUrls?.length ? scene.mediaUrls : [scene.videoUrl]).filter(Boolean) || [];
  return kind === 'video' ? run.finalVideoUrl || urls[index] : urls[index] || run.finalVideoUrl;
}

// History reads mint a new signature for the same output file. Only the file
// and any other URL parameters determine whether the media needs to reload.
function mediaIdentity(src) {
  if (!/^\/(?:api\/)?outputs\//.test(src)) return src;
  const url = new URL(src, 'https://local.invalid');
  if (url.searchParams.has('expires') && url.searchParams.has('signature')) {
    url.searchParams.delete('expires');
    url.searchParams.delete('signature');
  }
  return url.pathname + url.search + url.hash;
}

function VideoPreview({ children, iconSize }) {
  const container = useRef(null);
  const [visible, setVisible] = useState(() => typeof IntersectionObserver === 'undefined');

  useEffect(() => {
    if (visible) return undefined;
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) setVisible(true);
    }, { rootMargin: '180px' });
    observer.observe(container.current);
    return () => observer.disconnect();
  }, [visible]);

  return (
    <span className="history-video-preview" ref={container}>
      {visible ? children : <Film size={iconSize} aria-hidden="true" />}
    </span>
  );
}

function VideoFrame({ url, onError, iconSize }) {
  const canvasRef = useRef(null);
  const [ready, setReady] = useState(false);

  function captureFrame({ currentTarget: video }) {
    if (video.seeking || video.readyState < 2 || !video.videoWidth || !video.videoHeight) return;
    const canvas = canvasRef.current;
    const context = canvas.getContext('2d');
    if (!context) return;
    const scale = Math.min(1, 480 / Math.max(video.videoWidth, video.videoHeight));
    canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
    canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
    context.drawImage(video, 0, 0, canvas.width, canvas.height);
    setReady(true);
  }

  return (
    <>
      <canvas ref={canvasRef} hidden={!ready} aria-hidden="true" />
      {ready ? null : (
        <>
          <Film size={iconSize} aria-hidden="true" />
          <video hidden src={url} muted playsInline preload="metadata" onError={onError}
            onLoadedMetadata={({ currentTarget: video }) => {
              if (Number.isFinite(video.duration) && video.duration > 0) {
                video.currentTime = Math.min(0.1, video.duration / 2);
              }
            }}
            onLoadedData={captureFrame} onSeeked={captureFrame} />
        </>
      )}
    </>
  );
}

function initialSource(url) {
  return { url, offered: url, retries: 0, failed: false };
}

function MediaSource({
  runId, token, src, kind, index, alt = '', controls = false, preview = false, iconSize,
  onOpenImage, videoProps, resolveMissing = false,
}) {
  const [source, setSource] = useState(() => initialSource(src));
  const refreshing = useRef(false);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  // Full results focus in once decoded (motion.css studio-focus-in); media
  // already in the browser cache shows at once.
  const [reveal, setReveal] = useState('pending');
  const showIfCached = useCallback((node) => {
    if (!node) return;
    const ready = node.tagName === 'VIDEO' ? node.readyState >= 1 : node.complete && node.naturalWidth > 0;
    if (ready) setReveal((current) => (current === 'pending' ? 'instant' : current));
  }, []);
  const focusIn = useCallback((event) => {
    const node = event.currentTarget;
    const decoded = node.tagName === 'IMG' && node.decode ? node.decode().catch(() => {}) : Promise.resolve();
    decoded.then(() => setReveal((current) => (current === 'pending' ? 'focus' : current)));
  }, []);
  // A slow network or a browser that never reports metadata still shows the media.
  useEffect(() => {
    if (preview || videoProps || reveal !== 'pending') return undefined;
    const timer = setTimeout(() => setReveal((current) => (current === 'pending' ? 'focus' : current)), 2500);
    return () => clearTimeout(timer);
  }, [preview, videoProps, reveal]);
  const revealProps = preview ? {} : { className: `media-reveal motion-fade is-${reveal}`, ref: showIfCached };

  // A plan snapshot may only carry run IDs. VideoPreview mounts this source on demand.
  useEffect(() => {
    if (!resolveMissing || src || !runId || !token) return;
    let cancelled = false;
    refreshRunMedia(runId, token).then(run => {
      const url = outputUrl(run, kind, index);
      if (!cancelled) setSource({ ...initialSource(src), url, failed: !url });
    }).catch(() => {
      if (!cancelled) setSource({ ...initialSource(src), failed: true });
    });
    return () => { cancelled = true; };
  }, [resolveMissing, src, runId, token, kind, index]);

  if (source.failed && source.offered !== src) setSource(initialSource(src));

  async function refresh(manual = false) {
    if (refreshing.current) return;
    const fail = () => setSource({ ...source, offered: src, failed: true });
    if (!manual && src !== source.offered && src !== source.url) {
      setSource({ ...initialSource(src), retries: source.retries + 1 });
      return;
    }
    if (!runId || !token || (!manual && source.retries > 0)) { fail(); return; }
    refreshing.current = true;
    try {
      const run = await refreshRunMedia(runId, token);
      const fresh = outputUrl(run, kind, index);
      if (!fresh || (!manual && fresh === source.url)) throw new Error('暂无可用媒体');
      if (alive.current) setSource({ url: fresh, offered: src, retries: source.retries + 1, failed: false });
    } catch {
      if (alive.current) fail();
    } finally {
      refreshing.current = false;
    }
  }
  if (source.failed) return preview ? <span className="single-history-placeholder">预览暂不可用</span>
    : <div className="media-retry" role="status"><span>媒体暂时无法加载</span><button type="button" onClick={() => refresh(true)}>重试预览</button></div>;
  const { retries, url } = source;
  if (!url) return <Film size={iconSize} aria-label="加载媒体中" />;
  if (kind === 'image') {
    const image = <img key={retries} src={url} alt={alt} loading="lazy" onError={() => refresh()}
      onLoad={preview ? undefined : focusIn} {...revealProps} />;
    return onOpenImage ? (
      <button
        type="button"
        className="single-image-open"
        aria-label={`查看大图：${alt}`}
        aria-haspopup="dialog"
        onClick={(event) => onOpenImage(url, event.currentTarget.querySelector('img'))}
      >
        {image}
      </button>
    ) : image;
  }
  if (preview) return <VideoFrame key={retries} url={url} onError={() => refresh()} iconSize={iconSize} />;
  if (videoProps) return <video key={retries} {...videoProps} src={url} playsInline
    onError={() => { videoProps.onError?.(); refresh(); }} />;
  // Android WebView paints no frame before playback; a start time makes it show one.
  return <video key={retries} src={isNativeAndroid() && !url.includes('#') ? `${url}#t=0.1` : url} controls={controls} playsInline muted={!controls} preload="metadata" onError={() => refresh()}
    onLoadedMetadata={focusIn} {...revealProps} />;
}

export default function RunMedia({ runId, src, kind = 'video', index = 0, preview = false, iconSize = 26, ...props }) {
  const key = JSON.stringify([runId, kind, index, preview || props.videoProps ? mediaIdentity(src) : src]);
  const media = <MediaSource key={key} runId={runId} src={src} kind={kind} index={index} preview={preview} iconSize={iconSize} {...props} />;
  return preview && kind === 'video' ? <VideoPreview iconSize={iconSize}>{media}</VideoPreview> : media;
}
