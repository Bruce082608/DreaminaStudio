import { flushSync } from 'react-dom';
import { motionReduced } from './motionPreference';

/** True when this browser can run a View Transition and the user wants full motion. */
export function canViewTransition() {
  return typeof document !== 'undefined'
    && typeof document.startViewTransition === 'function'
    && document.visibilityState === 'visible'
    && !motionReduced();
}

let active = null;

/**
 * Runs `update` inside a View Transition when allowed, otherwise right away.
 * `update` may return a promise (for example to wait for an image to decode);
 * the new state is captured once it settles. React state changes inside it
 * should go through flushSync so the DOM is current when the browser captures it.
 * `kind` marks html[data-transition] for the CSS in motion.css.
 */
export function runViewTransition(update, { kind = 'route', before } = {}) {
  if (!canViewTransition()) {
    update();
    return null;
  }
  active?.skipTransition?.();
  const root = document.documentElement;
  before?.();
  root.dataset.transition = kind;
  let transition;
  try {
    transition = document.startViewTransition(update);
  } catch {
    delete root.dataset.transition;
    update();
    return null;
  }
  active = transition;
  transition.finished.catch(() => {}).finally(() => {
    if (active === transition) {
      active = null;
      delete root.dataset.transition;
    }
  });
  transition.ready.catch(() => {});
  transition.updateCallbackDone.catch(() => {});
  return transition;
}

/** Shorthand for a React state change inside a View Transition. */
export function transitionState(change, options) {
  return runViewTransition(() => flushSync(change), options);
}

/** Resolves once `image` (or the first image matching `selector`) has decoded, or after `timeout` ms. */
export function imageReady(target, timeout = 280) {
  const image = typeof target === 'string' ? document.querySelector(target) : target;
  if (!image) return Promise.resolve();
  const decoded = image.complete && image.naturalWidth
    ? (image.decode?.() || Promise.resolve())
    : new Promise((resolve) => {
      image.addEventListener('load', resolve, { once: true });
      image.addEventListener('error', resolve, { once: true });
    });
  return Promise.race([decoded.catch(() => {}), new Promise((resolve) => setTimeout(resolve, timeout))]);
}

/** Waits for the finite CSS animations running on `node` itself, at most `timeout` ms. */
export function animationsSettled(node, timeout = 600) {
  if (!node?.getAnimations) return Promise.resolve();
  const running = node.getAnimations().filter((animation) => {
    const end = animation.effect?.getComputedTiming?.().endTime;
    return animation.playState !== 'finished' && Number.isFinite(end) && end > 0;
  });
  if (!running.length) return Promise.resolve();
  return Promise.race([
    Promise.allSettled(running.map((animation) => animation.finished)),
    new Promise((resolve) => setTimeout(resolve, timeout)),
  ]);
}
