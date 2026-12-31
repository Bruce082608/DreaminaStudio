import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { applyCreationContract } from '../config/creation';
import { apiRequest } from '../utils/api';
import { sameModelAvailability } from '../utils/modelAvailability';

// Which version of the model catalog this page already shows. The contract that
// ships with the page covers the built-in models (null).
let appliedCatalog = null;

// Load models an administrator added at runtime before anything renders with
// an availability that names them.
async function syncCatalog(settings) {
  const version = settings.catalogUpdatedAt ?? null;
  if (version === appliedCatalog) return;
  applyCreationContract(await apiRequest('/creation-contract', { cache: 'no-store' }));
  appliedCatalog = version;
}

// The server checks every submission. Refresh open pages as well, including
// when returning from the administrator console in another tab.
export default function useModelAvailability(authToken, admin = false) {
  const [availability, setAvailability] = useState(null);
  const [error, setError] = useState('');
  const requestVersion = useRef(0);
  const refresh = useCallback(async () => {
    const version = ++requestVersion.current;
    try {
      const result = await apiRequest(admin ? '/admin/models/availability' : '/models/availability', { authToken, cache: 'no-store' });
      await syncCatalog(result);
      if (requestVersion.current === version) {
        setAvailability((current) => (sameModelAvailability(current, result) ? current : result));
        setError('');
      }
      return result;
    } catch (requestError) {
      if (requestVersion.current === version) setError(requestError.message);
      throw requestError;
    }
  }, [authToken, admin]);

  useEffect(() => {
    const update = () => { refresh().catch(() => {}); };
    const updateVisible = () => { if (document.visibilityState === 'visible') update(); };
    update();
    const timer = window.setInterval(updateVisible, 15000);
    window.addEventListener('focus', update);
    window.addEventListener('online', update);
    document.addEventListener('visibilitychange', updateVisible);
    return () => {
      requestVersion.current += 1;
      window.clearInterval(timer);
      window.removeEventListener('focus', update);
      window.removeEventListener('online', update);
      document.removeEventListener('visibilitychange', updateVisible);
    };
  }, [refresh]);

  const mergeSaved = useCallback((model, result) => {
    requestVersion.current += 1;
    setAvailability((current) => ({
      ...(current || result),
      enabled: { ...(current?.enabled || result.enabled), [model]: result.enabled[model] },
      updatedAt: Math.max(current?.updatedAt || 0, result.updatedAt || 0),
    }));
  }, []);

  return useMemo(
    () => ({ availability, error, refresh, mergeSaved }),
    [availability, error, refresh, mergeSaved],
  );
}
