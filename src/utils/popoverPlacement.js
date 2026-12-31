/**
 * Computes viewport- and composer-clamped popover placement relative to the
 * menu's offsetParent so secondary popovers never overflow off-screen edges.
 */
export function computePopoverPlacement({
  triggerRect,
  parentRect,
  menuWidth,
  desiredHeight,
  viewportWidth,
  viewportHeight,
  boundsRect = null,
  align = 'start',
  direction = 'auto',
  padding = 12,
}) {
  const maxWidth = Math.max(200, viewportWidth - padding * 2);
  const effectiveWidth = Math.min(menuWidth, maxWidth);

  const below = viewportHeight - triggerRect.bottom;
  const top = triggerRect.top;
  const above = direction === 'above' || (direction === 'auto' && below < desiredHeight + 16 && top > below);
  const availableHeight = Math.max(direction === 'auto' ? 120 : 0, (above ? top : below) - 16);

  let minLeft = padding;
  let maxRight = viewportWidth - padding;
  if (boundsRect) {
    const bLeft = Math.max(padding, boundsRect.left);
    const bRight = Math.min(viewportWidth - padding, boundsRect.right);
    if (bRight - bLeft >= effectiveWidth) {
      minLeft = bLeft;
      maxRight = bRight;
    }
  }

  const preferredLeft = align === 'end' ? triggerRect.right - effectiveWidth : triggerRect.left;
  const clampedViewportLeft = Math.min(
    Math.max(preferredLeft, minLeft),
    Math.max(minLeft, maxRight - effectiveWidth),
  );
  const left = Math.round(clampedViewportLeft - parentRect.left);
  const shiftedLeft = clampedViewportLeft < triggerRect.left - 8;
  const transformOrigin = `${above ? 'bottom' : 'top'} ${align === 'end' || shiftedLeft ? 'right' : 'left'}`;

  return {
    above,
    availableHeight: Math.round(availableHeight),
    left,
    maxWidth: Math.round(maxWidth),
    transformOrigin,
  };
}

/**
 * Measures and applies viewport-safe popover placement for desktop/tablet
 * viewports (> 720px). Mobile viewports (<= 720px) keep fixed bottom-sheet
 * styling untouched.
 */
export function placePopoverWithinViewport(menuEl, triggerEl, {
  align = 'start', padding = 12, scrollSelector = '', direction = 'auto', reveal = false,
} = {}) {
  if (!menuEl || !triggerEl) return;

  if (window.innerWidth <= 720) {
    delete menuEl.dataset.placement;
    menuEl.style.removeProperty('--dropdown-available-height');
    menuEl.style.removeProperty('left');
    menuEl.style.removeProperty('right');
    menuEl.style.removeProperty('max-width');
    menuEl.style.removeProperty('transform-origin');
    return;
  }

  menuEl.style.removeProperty('left');
  menuEl.style.removeProperty('right');
  menuEl.style.removeProperty('max-width');

  // Make room for the composer menu on short screens. Do this only on open
  // and resize so scrolling the page never fights the user's scroll position.
  if (direction === 'below' && reveal) {
    const minSpace = Math.min(272, window.innerHeight * 0.55);
    const overflow = triggerEl.getBoundingClientRect().bottom + minSpace - window.innerHeight;
    if (overflow > 0) window.scrollBy({ top: Math.ceil(overflow), behavior: 'instant' });
  }

  const menuWidth = menuEl.offsetWidth;
  const scrollEl = direction === 'auto' && scrollSelector ? menuEl.querySelector(scrollSelector) : null;
  const extraScroll = scrollEl ? Math.max(0, scrollEl.scrollHeight - scrollEl.clientHeight) : 0;
  const desiredHeight = menuEl.offsetHeight + extraScroll;

  const triggerRect = triggerEl.getBoundingClientRect();
  const offsetParent = menuEl.offsetParent instanceof HTMLElement ? menuEl.offsetParent : null;
  const parentRect = offsetParent
    ? offsetParent.getBoundingClientRect()
    : { left: 0, width: window.innerWidth };
  const composerEl = triggerEl.closest('.single-composer');
  const boundsRect = composerEl ? composerEl.getBoundingClientRect() : null;

  const placement = computePopoverPlacement({
    triggerRect,
    parentRect,
    menuWidth,
    desiredHeight,
    viewportWidth: window.innerWidth,
    viewportHeight: window.innerHeight,
    boundsRect,
    align,
    direction,
    padding,
  });

  menuEl.dataset.placement = placement.above ? 'above' : 'below';
  menuEl.style.setProperty('--dropdown-available-height', `${placement.availableHeight}px`);
  menuEl.style.maxWidth = `${placement.maxWidth}px`;
  menuEl.style.left = `${placement.left}px`;
  menuEl.style.right = 'auto';
  menuEl.style.transformOrigin = placement.transformOrigin;
}
