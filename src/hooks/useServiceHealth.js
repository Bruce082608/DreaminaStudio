import { useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';

// Creation progress and network health are independent: a local edit or an
// old task message must not turn the connection indicator green or red.
export default function useServiceHealth() {
  const [state, setState] = useState('pending');
  useEffect(() => {
    let active;
    let timer;
    let healthy = false;
    function probe() {
      clearTimeout(timer);
      active?.abort();
      const controller = new AbortController();
      active = controller;
      apiRequest('/health', { signal: controller.signal, cache: 'no-store', requestPolicy: { timeoutMs: 8000 } })
        .then(() => {
          if (controller.signal.aborted) return;
          healthy = true;
          setState('online');
        })
        .catch(() => {
          if (controller.signal.aborted) return;
          healthy = false;
          setState('offline');
          if (!document.hidden && navigator.onLine !== false) timer = setTimeout(probe, 15000);
        });
    }
    function disconnected() {
      clearTimeout(timer);
      active?.abort();
      healthy = false;
      setState('offline');
    }
    function resume() {
      if (!healthy && !document.hidden) probe();
    }
    probe();
    window.addEventListener('offline', disconnected);
    window.addEventListener('online', probe);
    window.addEventListener('focus', resume);
    document.addEventListener('visibilitychange', resume);
    return () => {
      clearTimeout(timer);
      active?.abort();
      window.removeEventListener('offline', disconnected);
      window.removeEventListener('online', probe);
      window.removeEventListener('focus', resume);
      document.removeEventListener('visibilitychange', resume);
    };
  }, []);
  return state;
}
