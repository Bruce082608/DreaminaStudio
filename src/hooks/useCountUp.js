import { useEffect, useRef, useState } from 'react';
import { motionReduced } from '../utils/motionPreference';

/**
 * Rolls a displayed number to its new value (ease-out over `duration` ms), so
 * a balance visibly goes down after a purchase and up after a top-up.
 * Non-numbers, the first value and reduced motion show the value at once.
 */
export default function useCountUp(value, duration = 650) {
  const [frame, setFrame] = useState(null);
  const shown = useRef(value);

  useEffect(() => {
    const from = shown.current;
    const to = value;
    const numeric = typeof from === 'number' && typeof to === 'number' && Number.isFinite(from) && Number.isFinite(to);
    if (!numeric || from === to || motionReduced()) {
      shown.current = to;
      return undefined;
    }
    let raf = 0;
    const start = performance.now();
    const tick = (now) => {
      const progress = Math.min(1, (now - start) / duration);
      const eased = 1 - (1 - progress) ** 3;
      const current = Math.round(from + (to - from) * eased);
      shown.current = current;
      setFrame(progress < 1 ? { target: to, current } : null);
      if (progress < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, duration]);

  return frame && frame.target === value ? frame.current : value;
}
