import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { animationsSettled, canViewTransition } from '../utils/motion';
import '../styles/image-preview.css';

export default function ImagePreviewDialog({ title, onClose, stageRef, morphed = false, children }) {
  const dialogRef = useRef(null);
  const titleId = useId();
  const [closing, setClosing] = useState(false);
  const onCloseRef = useRef(onClose);
  useLayoutEffect(() => { onCloseRef.current = onClose; });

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

  return createPortal(
    <dialog
      ref={dialogRef}
      className={`image-preview-dialog motion-fade ${morphed ? 'is-morphed' : ''} ${closing ? 'is-closing' : ''}`}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        requestClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) requestClose();
      }}
    >
      <header className="image-preview-header">
        <h2 id={titleId} title={title}>{title}</h2>
        <button type="button" onClick={requestClose} aria-label="关闭图片预览" title="关闭（Esc）" autoFocus>
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <div className="image-preview-stage" ref={stageRef}>{children}</div>
    </dialog>,
    document.body,
  );
}
