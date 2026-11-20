// Where a coach-mark bubble goes relative to the element it points at.
// Below the target when there is room, otherwise above; with no target (or
// no room either way) the bubble is centred and drawn without an arrow.

const EDGE = 12;
const ARROW_INSET = 22;

function clamp(value, min, max) {
  return Math.min(Math.max(value, min), Math.max(min, max));
}

/**
 * @param {{top:number,bottom:number,left:number,right:number}|null} target  viewport rect of the target
 * @param {{width:number,height:number}} bubble  measured bubble size
 * @param {{width:number,height:number}} viewport
 * @param {number} gap  space between target and bubble (the arrow sits in it)
 */
export function placeBubble(target, bubble, viewport, gap = 16) {
  const centred = {
    placement: 'center',
    left: Math.max(EDGE, (viewport.width - bubble.width) / 2),
    top: Math.max(EDGE, (viewport.height - bubble.height) / 2),
    arrowX: null,
  };
  if (!target) return centred;

  const below = viewport.height - target.bottom - gap - EDGE;
  const above = target.top - gap - EDGE;
  let placement;
  if (below >= bubble.height) placement = 'bottom';
  else if (above >= bubble.height) placement = 'top';
  else return centred;

  const centerX = (target.left + target.right) / 2;
  const left = clamp(centerX - bubble.width / 2, EDGE, viewport.width - bubble.width - EDGE);
  return {
    placement,
    left,
    top: placement === 'bottom' ? target.bottom + gap : target.top - gap - bubble.height,
    arrowX: clamp(centerX - left, ARROW_INSET, bubble.width - ARROW_INSET),
  };
}

/** The first element matching one of the selectors that is actually on screen. */
export function findVisibleTarget(selectors, root = document) {
  for (const selector of selectors) {
    for (const element of root.querySelectorAll(selector)) {
      const rect = element.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0 && getComputedStyle(element).visibility !== 'hidden') return element;
    }
  }
  return null;
}
