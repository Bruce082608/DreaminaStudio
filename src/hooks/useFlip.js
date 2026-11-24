import { useLayoutEffect, useRef } from 'react';
import { motionReduced } from '../utils/motionPreference';

const EASE = 'cubic-bezier(0.32, 0.72, 0, 1)';

/**
 * Slides the children of `ref` from where they were to where they are now
 * whenever `keys` (one per child, in order) change: a new folder at the top
 * pushes the rest down, a deleted card lets its neighbours close the gap.
 *
 * Children carry data-flip-key; the container should be position: relative so
 * offsets are measured against it. Places are re-read after every commit and
 * kept while the container is hidden, so they never go stale.
 */
export default function useFlip(ref, keys) {
  const places = useRef(new Map());
  const lastSignature = useRef(null);
  const signature = keys.join('\u0000');

  useLayoutEffect(() => {
    const container = ref.current;
    if (!container || container.offsetParent === null) return;
    const next = new Map();
    for (const child of container.children) {
      const key = child.dataset.flipKey;
      if (key) next.set(key, { x: child.offsetLeft, y: child.offsetTop });
    }
    const previous = places.current;
    const changed = lastSignature.current !== null && lastSignature.current !== signature;
    places.current = next;
    lastSignature.current = signature;
    if (!changed || !previous.size || motionReduced()) return;
    for (const child of container.children) {
      const from = previous.get(child.dataset.flipKey);
      const to = next.get(child.dataset.flipKey);
      if (!from || !to) continue;
      const dx = from.x - to.x;
      const dy = from.y - to.y;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
      child.animate([{ translate: `${dx}px ${dy}px` }, { translate: '0 0' }], { duration: 420, easing: EASE });
    }
  });
}
