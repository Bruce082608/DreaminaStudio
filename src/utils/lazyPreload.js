import { lazy } from 'react';

/**
 * React.lazy whose code can be fetched ahead of time with `Component.preload()`.
 * Once loaded it renders without suspending, so a state change inside a View
 * Transition (or any flushSync) shows the component rather than its fallback.
 */
export default function lazyPreload(load) {
  let loaded = null;
  let pending = null;
  const preload = () => {
    pending ??= load().then((module) => { loaded = module; return module; }, (error) => { pending = null; throw error; });
    return pending;
  };
  const Component = lazy(() => (loaded ? { then: (resolve) => resolve(loaded) } : preload()));
  Component.preload = preload;
  Component.isLoaded = () => Boolean(loaded);
  return Component;
}
