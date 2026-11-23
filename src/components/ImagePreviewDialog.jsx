import { useEffect, useId, useRef } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import '../styles/image-preview.css';

export default function ImagePreviewDialog({ title, onClose, stageRef, children }) {
  const dialogRef = useRef(null);
  const titleId = useId();

  useEffect(() => {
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

  return createPortal(
    <dialog
      ref={dialogRef}
      className="image-preview-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <header className="image-preview-header">
        <h2 id={titleId} title={title}>{title}</h2>
        <button type="button" onClick={onClose} aria-label="关闭图片预览" title="关闭（Esc）" autoFocus>
          <X size={20} aria-hidden="true" />
        </button>
      </header>
      <div className="image-preview-stage" ref={stageRef}>{children}</div>
    </dialog>,
    document.body,
  );
}
