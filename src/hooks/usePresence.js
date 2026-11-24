import { useLayoutEffect, useState } from 'react';
import { animationsSettled } from '../utils/motion';

/**
 * Keeps an element mounted while it animates out.
 *
 *   const menuRef = useRef(null);
 *   const menu = usePresence(isOpen, menuRef);
 *   {menu.rendered ? <div ref={menuRef} data-state={menu.state} inert={menu.closing}>…</div> : null}
 *
 * While `open` is false but the element is still rendered, `state` is
 * 'closing': CSS plays the exit animation on [data-state='closing'], and the
 * element unmounts once the animations on `ref`'s element finish (or right
 * away when none run). Reopening mid-exit plays the entry again.
 */
export default function usePresence(open, ref, { timeout = 500 } = {}) {
  const [rendered, setRendered] = useState(open);
  if (open && !rendered) setRendered(true);
  const closing = rendered && !open;

  useLayoutEffect(() => {
    if (!closing) return undefined;
    let cancelled = false;
    animationsSettled(ref.current, timeout).then(() => {
      if (!cancelled) setRendered(false);
    });
    return () => { cancelled = true; };
  }, [closing, ref, timeout]);

  return { rendered, closing, state: closing ? 'closing' : 'open' };
}
