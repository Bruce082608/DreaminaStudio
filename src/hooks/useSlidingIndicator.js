import { useLayoutEffect } from 'react';

/**
 * Slides one shared pill (the container's ::before) to the active child.
 *
 * The child marked data-indicator-active="true" is measured and the container
 * gets --indicator-x / -y / -w / -h and data-indicator="ready"; the pill
 * appears in place and only animates on later changes. The container must
 * be position: relative.
 */
export default function useSlidingIndicator(ref, activeKey) {
  useLayoutEffect(() => {
    const container = ref.current;
    if (!container) return undefined;
    const place = () => {
      const active = container.querySelector(':scope > [data-indicator-active="true"]');
      if (!active || !active.offsetWidth) {
        delete container.dataset.indicator;
        return;
      }
      container.style.setProperty('--indicator-x', `${active.offsetLeft}px`);
      container.style.setProperty('--indicator-y', `${active.offsetTop}px`);
      container.style.setProperty('--indicator-w', `${active.offsetWidth}px`);
      container.style.setProperty('--indicator-h', `${active.offsetHeight}px`);
      if (container.dataset.indicator !== 'ready') {
        // Commit the first position before transitions apply, so the pill
        // appears in place instead of sliding in from the corner.
        container.dataset.indicator = 'placed';
        void getComputedStyle(container, '::before').translate;
        container.dataset.indicator = 'ready';
      }
    };
    place();
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(place) : null;
    if (observer) {
      observer.observe(container);
      Array.from(container.children).forEach((child) => observer.observe(child));
    }
    return () => observer?.disconnect();
  }, [ref, activeKey]);
}
