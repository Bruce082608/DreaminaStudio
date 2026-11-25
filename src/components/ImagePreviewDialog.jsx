import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Minus, Plus, X } from 'lucide-react';
import { animationsSettled, canViewTransition } from '../utils/motion';
import '../styles/image-preview.css';

const MIN_ZOOM = 1;
const MAX_ZOOM = 8;
const STEP = 1.4;
const DOUBLE_CLICK_ZOOM = 2.5;
const FIT = { scale: 1, x: 0, y: 0 };

// Keeps a zoomed image in reach: smaller than the stage it stays within it;
// larger, it may be dragged until an edge reaches the stage's centre line, so
// zooming at the pointer never makes the picture jump sideways.
function clampPan(zoom, stage, image) {
  if (zoom.scale <= MIN_ZOOM) return FIT;
  const axis = (pan, origin, size, view) => (size <= view
    ? Math.min(Math.max(pan, -origin), view - origin - size)
    : Math.min(Math.max(pan, view / 2 - origin - size), view / 2 - origin));
  return {
    scale: zoom.scale,
    x: axis(zoom.x, image.offsetLeft, image.offsetWidth * zoom.scale, stage.clientWidth),
    y: axis(zoom.y, image.offsetTop, image.offsetHeight * zoom.scale, stage.clientHeight),
  };
}

export default function ImagePreviewDialog({ title, onClose, stageRef, morphed = false, children }) {
  const dialogRef = useRef(null);
  const titleId = useId();
  const [closing, setClosing] = useState(false);
  const onCloseRef = useRef(onClose);
  useLayoutEffect(() => { onCloseRef.current = onClose; });
  // Wheel zoom around the pointer, drag to pan, double-click to toggle.
  const [zoom, setZoom] = useState(FIT);
  const zoomRef = useRef(FIT);
  const pan = useRef(null);
  const [panning, setPanning] = useState(false);

  // A layout effect, so the dialog is already open when a View Transition
  // captures the page right after the state change that mounted it.
  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    dialog.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      dialog.close();
      document.body.style.overflow = previousOverflow;
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
    };
  }, []);

  // Where a View Transition can shrink the image back into its tile, the
  // owner runs it; otherwise the dialog fades out here before closing.
  function requestClose() {
    if (closing) return;
    if (canViewTransition()) onClose();
    else setClosing(true);
  }

  useEffect(() => {
    if (!closing) return undefined;
    let cancelled = false;
    animationsSettled(dialogRef.current, 400).then(() => {
      if (!cancelled) onCloseRef.current();
    });
    return () => { cancelled = true; };
  }, [closing]);

  function parts() {
    const stage = dialogRef.current?.querySelector('.image-preview-stage');
    const image = stage?.querySelector('img');
    return image && image.offsetWidth ? { stage, image } : null;
  }

  function applyZoom(next) {
    zoomRef.current = next;
    setZoom(next);
  }

  // Zooms so the image point under (clientX, clientY) stays under it.
  function zoomTo(scale, clientX, clientY) {
    const found = parts();
    if (!found) return;
    const { stage, image } = found;
    const current = zoomRef.current;
    const nextScale = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, scale));
    const box = stage.getBoundingClientRect();
    const pointX = (clientX ?? box.left + box.width / 2) - box.left - image.offsetLeft;
    const pointY = (clientY ?? box.top + box.height / 2) - box.top - image.offsetTop;
    const imageX = (pointX - current.x) / current.scale;
    const imageY = (pointY - current.y) / current.scale;
    applyZoom(clampPan({ scale: nextScale, x: pointX - imageX * nextScale, y: pointY - imageY * nextScale }, stage, image));
  }

  // React's wheel listener is passive; this one must cancel page zoom and scroll.
  useEffect(() => {
    const dialog = dialogRef.current;
    function wheel(event) {
      if (!event.target.closest?.('.image-preview-stage') || !parts()) return;
      event.preventDefault();
      const unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1;
      const factor = Math.exp(-event.deltaY * unit * (event.ctrlKey ? 0.01 : 0.0018));
      zoomTo(zoomRef.current.scale * factor, event.clientX, event.clientY);
    }
    dialog.addEventListener('wheel', wheel, { passive: false });
    return () => dialog.removeEventListener('wheel', wheel);
  });

  function startPan(event) {
    if (event.button !== 0 || zoomRef.current.scale <= MIN_ZOOM || !parts()) return;
    event.preventDefault();
    event.currentTarget.setPointerCapture(event.pointerId);
    pan.current = { id: event.pointerId, x: event.clientX, y: event.clientY, from: zoomRef.current };
    setPanning(true);
  }

  function movePan(event) {
    const start = pan.current;
    const found = parts();
    if (!start || start.id !== event.pointerId || !found) return;
    applyZoom(clampPan({
      scale: start.from.scale,
      x: start.from.x + event.clientX - start.x,
      y: start.from.y + event.clientY - start.y,
    }, found.stage, found.image));
  }

  function endPan(event) {
    if (pan.current?.id !== event.pointerId) return;
    pan.current = null;
    setPanning(false);
  }

  const percent = Math.round(zoom.scale * 100);
  const zoomed = zoom.scale > MIN_ZOOM;

  return createPortal(
    <dialog
      ref={dialogRef}
      className={`image-preview-dialog motion-fade ${morphed ? 'is-morphed' : ''} ${closing ? 'is-closing' : ''}`}
      aria-labelledby={titleId}
      style={{ '--zoom': zoom.scale, '--pan-x': `${zoom.x}px`, '--pan-y': `${zoom.y}px` }}
      onCancel={(event) => {
        event.preventDefault();
        requestClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
      onKeyDown={(event) => {
        if (event.target.closest('input, textarea, select')) return;
        if (event.key === '+' || event.key === '=') zoomTo(zoomRef.current.scale * STEP);
        else if (event.key === '-' || event.key === '_') zoomTo(zoomRef.current.scale / STEP);
        else if (event.key === '0') applyZoom(FIT);
        else return;
        event.preventDefault();
      }}
    >
      <header className="image-preview-header">
        <h2 id={titleId} title={title}>{title}</h2>
        <div className="image-preview-zoom" role="group" aria-label="缩放">
          <button type="button" onClick={() => zoomTo(zoomRef.current.scale / STEP)} disabled={!zoomed} aria-label="缩小" title="缩小（-）">
            <Minus size={16} aria-hidden="true" />
          </button>
          <button type="button" className="image-preview-zoom-value" onClick={() => applyZoom(FIT)} disabled={!zoomed}
            aria-label={`适应窗口，当前 ${percent}%`} title="滚轮缩放，双击放大或还原（0）">
            {percent}%
          </button>
          <button type="button" onClick={() => zoomTo(zoomRef.current.scale * STEP)} disabled={zoom.scale >= MAX_ZOOM} aria-label="放大" title="放大（+）">
            <Plus size={16} aria-hidden="true" />
          </button>
        </div>
        <button type="button" onClick={requestClose} aria-label="关闭图片预览" title="关闭（Esc）" autoFocus>
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <div
        className={`image-preview-stage ${zoomed ? 'is-zoomed' : ''} ${panning ? 'is-panning' : ''}`}
        ref={stageRef}
        onDoubleClick={(event) => {
          if (!parts()) return;
          if (zoomRef.current.scale > MIN_ZOOM) applyZoom(FIT);
          else zoomTo(DOUBLE_CLICK_ZOOM, event.clientX, event.clientY);
        }}
        onPointerDown={startPan}
        onPointerMove={movePan}
        onPointerUp={endPan}
        onPointerCancel={endPan}
      >
        {children}
      </div>
    </dialog>,
    document.body,
  );
}
