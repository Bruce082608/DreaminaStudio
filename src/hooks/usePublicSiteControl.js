import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';

// Signed-out visitors do not have the account notification stream.
export default function usePublicSiteControl(enabled = true, serverRevision = 0) {
  const [control, setControl] = useState(null);
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision(value => value + 1), []);
  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    let timer;
    let loading = false;
    async function load() {
      if (loading || document.hidden) return;
      loading = true;
      clearTimeout(timer);
      let delay = 60000;
      try {
        const next = await apiRequest('/submission-control', { signal: controller.signal,
          cache: 'no-store', requestPolicy: { timeoutMs: 10000 } });
        if (!controller.signal.aborted) setControl(next);
        if (next.registrationEnabled === false) delay = 15000;
      } catch {
        // Login stays available during a temporary status outage.
        delay = 15000;
      } finally {
        loading = false;
        if (!controller.signal.aborted) timer = setTimeout(load, delay);
      }
    }
    load();
    window.addEventListener('online', load);
    document.addEventListener('visibilitychange', load);
    return () => {
      controller.abort();
      clearTimeout(timer);
      window.removeEventListener('online', load);
      document.removeEventListener('visibilitychange', load);
    };
  }, [enabled, serverRevision, revision]);
  return { control, refresh };
}
