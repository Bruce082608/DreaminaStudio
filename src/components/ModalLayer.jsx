import { useLayoutEffect, useRef } from 'react';

// Keep the existing animated backdrop, but let the browser make the rest of
// the document inert, contain keyboard focus and restore it on dismissal.
export default function ModalLayer({ children, className, onDismiss, closing = false, ...props }) {
  const ref = useRef(null);
  useLayoutEffect(() => {
    // Release focus immediately, even if the visual exit animation is still running.
    if (closing) return undefined;
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, [closing]);
  return (
    <dialog
      {...props}
      ref={ref}
      inert={closing}
      className={`studio-modal-layer ${className}`}
      onCancel={(event) => {
        event.preventDefault();
        if (!closing) onDismiss();
      }}
      onClick={(event) => {
        if (!closing && event.target === event.currentTarget) onDismiss();
      }}
    >
      {children}
    </dialog>
  );
}
