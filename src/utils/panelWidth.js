// Width limits shared by the two docked workspace sidebars (资产库 left, AI 导演 right).

// Must match the docked breakpoint in studio-agent.css / asset-library.css.
export const DOCKED_QUERY = '(min-width: 1180px), (min-width: 900px) and (hover: hover) and (pointer: fine)';
// The composer column never gets narrower than this while both sidebars are docked.
export const MIN_COMPOSER_WIDTH = 480;

/** Width the other docked sidebar takes right now (0 when it is closed or a drawer). */
export function dockedSidebarWidth(selector) {
  if (typeof document === 'undefined') return 0;
  const node = document.querySelector(selector);
  if (!node || getComputedStyle(node).position !== 'sticky') return 0;
  return node.getBoundingClientRect().width;
}

/**
 * Largest width a sidebar may take: on phones the whole screen, as a drawer
 * all but a strip to tap outside, docked whatever leaves the composer room.
 */
export function sidebarMaxWidth({ min, max, otherSelector }) {
  const viewport = window.innerWidth;
  if (viewport <= 640) return viewport;
  const docked = window.matchMedia(DOCKED_QUERY).matches;
  const limit = docked
    ? Math.min(max, viewport - MIN_COMPOSER_WIDTH - dockedSidebarWidth(otherSelector))
    : viewport - 40;
  return Math.max(min, limit);
}

export function clampWidth(width, min, maxWidth) {
  return Math.round(Math.min(Math.max(width, min), maxWidth));
}
