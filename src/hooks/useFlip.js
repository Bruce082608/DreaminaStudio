import { useLayoutEffect, useRef } from 'react';
import { motionReduced } from '../utils/motionPreference';

const EASE = 'cubic-bezier(0.32, 0.72, 0, 1)';

function readPlaces(container) {
  if (!container || container.offsetParent === null) return null;
  const places = new Map();
  for (const child of container.children) {
    const key = child.dataset.flipKey;
    if (key) places.set(key, { x: child.offsetLeft, y: child.offsetTop });
  }
  return places;
}

/**
 * Slides the children of `ref` from where they were to where they are now
 * whenever `keys` (one per child, in order) change: a new folder at the top
 * pushes the rest down, a deleted card lets its neighbours close the gap.
 *
 * Children carry data-flip-key; the container should be position: relative so
 * offsets are measured against it. Ordinary re-renders read nothing: the
 * remembered places are refreshed by a ResizeObserver on the grid and its
 * cards (after layout, when reading is cheap), and only a change of order
 * measures right away.
 */
export default function useFlip(ref, keys) {
  const places = useRef(new Map());
  const lastSignature = useRef(null);
  const signature = keys.join('\u0000');

  useLayoutEffect(() => {
    const container = ref.current;
    const changed = lastSignature.current !== null && lastSignature.current !== signature;
    lastSignature.current = signature;
    if (!changed || !places.current.size || motionReduced()) return;
    const now = readPlaces(container);
    if (!now) return;
    for (const child of container.children) {
      const from = places.current.get(child.dataset.flipKey);
      const to = now.get(child.dataset.flipKey);
      if (!from || !to) continue;
      const dx = from.x - to.x;
      const dy = from.y - to.y;
      if (Math.abs(dx) < 1 && Math.abs(dy) < 1) continue;
      child.animate([{ translate: `${dx}px ${dy}px` }, { translate: '0 0' }], { duration: 420, easing: EASE });
    }
    places.current = now;
  }, [ref, signature]);

  useLayoutEffect(() => {
    const container = ref.current;
    if (!container || typeof ResizeObserver !== 'function') return undefined;
    const observer = new ResizeObserver(() => {
      const now = readPlaces(container);
      if (now) places.current = now;
    });
    observer.observe(container);
    for (const child of container.children) observer.observe(child);
    return () => observer.disconnect();
  }, [ref, signature]);
}
