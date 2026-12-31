/**
 * Order of one Android back press: overlays that registered a handler, then any
 * other open menu, sheet or dialog (closed with Escape, like on a keyboard),
 * then the layers below. Pages re-register whenever their state changes, so
 * registration order alone cannot keep an overlay above the page behind it.
 *
 * drawer-view: a step inside an open drawer (AI 导演 的历史对话、展开的方案)
 * drawer: 找灵感、资产库、AI 导演
 * view: a step inside the page (打开的文件夹、批量整理)
 * page: the page's own tab
 */
const LAYERS_BELOW_OVERLAYS = ['drawer-view', 'drawer', 'view', 'page'];

const entries = [];

// Everything that covers the page while it is open. Closing ones are inert or
// carry data-state="closing" until their exit animation ends.
const OVERLAY_SELECTOR = [
  'dialog[open]',
  '[role="dialog"]',
  '[role="alertdialog"]',
  '[role="menu"]',
  '[role="listbox"]',
  '.single-dropdown-menu',
  '.notification-panel',
].join(',');

let lastEscaped = null;

export function registerBackHandler(handler, { layer = 'overlay' } = {}) {
  if (typeof handler !== 'function') return () => {};
  const entry = { handler, layer };
  entries.push(entry);
  return () => {
    const index = entries.indexOf(entry);
    if (index >= 0) entries.splice(index, 1);
  };
}

export async function runBackHandlers(layer) {
  const stack = entries.filter((entry) => entry.layer === layer).reverse();
  for (const { handler } of stack) {
    try {
      if (await handler()) return true;
    } catch {
      // Continue down the stack.
    }
  }
  return false;
}

function isOpenOverlay(element) {
  if (element.closest('[inert], [hidden], [data-state="closing"]')) return false;
  const style = window.getComputedStyle(element);
  if (style.display === 'none' || style.visibility === 'hidden') return false;
  const box = element.getBoundingClientRect();
  return box.width > 0 && box.height > 0;
}

/** Sends Escape to the last open overlay in the document; false when nothing is open. */
export function closeOpenOverlay() {
  const open = Array.from(document.querySelectorAll(OVERLAY_SELECTOR)).filter(isOpenOverlay);
  const overlay = open[open.length - 1];
  if (!overlay) {
    lastEscaped = null;
    return false;
  }
  // An overlay that ignored Escape must not make the back key feel dead.
  if (overlay === lastEscaped) {
    lastEscaped = null;
    return false;
  }
  lastEscaped = overlay;
  // A modal <dialog> reports Escape as a cancel event; a synthetic key press never becomes one.
  if (overlay.tagName === 'DIALOG') {
    if (overlay.dispatchEvent(new Event('cancel', { cancelable: true }))) overlay.close();
    return true;
  }
  const target = overlay.contains(document.activeElement) ? document.activeElement : overlay;
  target.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true }));
  return true;
}

/** Runs one back press; false when nothing consumed it. */
export async function handleBackPress() {
  if (await runBackHandlers('overlay')) return true;
  if (closeOpenOverlay()) return true;
  for (const layer of LAYERS_BELOW_OVERLAYS) {
    if (await runBackHandlers(layer)) return true;
  }
  return false;
}
