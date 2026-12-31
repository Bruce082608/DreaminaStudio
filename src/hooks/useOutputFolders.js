import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { apiRequest } from '../utils/api';
import { backendKey } from '../utils/desktopSession';

export const UNFILED_FOLDER_KEY = 'folder:unfiled';
const UNFILED_FOLDER = { key: UNFILED_FOLDER_KEY, name: '未归档', runCount: 0, system: true };

function storageKey(userId) {
  return backendKey(`dreamina_output_folder:${userId || 'anonymous'}`);
}

function readStoredKey(userId) {
  try {
    return window.localStorage.getItem(storageKey(userId)) || UNFILED_FOLDER_KEY;
  } catch {
    return UNFILED_FOLDER_KEY;
  }
}

/**
 * Output folders: where a generation is filed in the history. The chosen
 * folder is remembered per account on this device; every change bumps
 * `revision` so the history list can reload.
 */
export default function useOutputFolders(token, userId) {
  const [folders, setFolders] = useState([UNFILED_FOLDER]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState('');
  const [storedKey, setStoredKey] = useState(() => readStoredKey(userId));
  const [revision, setRevision] = useState(0);
  const requestRef = useRef(0);

  const refresh = useCallback(async () => {
    const request = ++requestRef.current;
    try {
      const data = await apiRequest('/agent/folders', { authToken: token });
      if (request !== requestRef.current) return;
      setFolders(Array.isArray(data?.folders) && data.folders.length ? data.folders : [UNFILED_FOLDER]);
      setLoaded(true);
      setError('');
    } catch (cause) {
      if (request === requestRef.current) setError(cause.message);
    }
  }, [token]);

  useEffect(() => {
    const timer = setTimeout(refresh, 0);
    return () => clearTimeout(timer);
  }, [refresh]);

  // Never submit a cached key before this server confirms the folder exists.
  const selectedKey = loaded && folders.some((folder) => folder.key === storedKey) ? storedKey : UNFILED_FOLDER_KEY;
  const selected = useMemo(
    () => folders.find((folder) => folder.key === selectedKey) || UNFILED_FOLDER,
    [folders, selectedKey],
  );

  const select = useCallback((key) => {
    setStoredKey(key);
    try {
      window.localStorage.setItem(storageKey(userId), key);
    } catch {
      // Storage may be unavailable; the choice still holds for this visit.
    }
  }, [userId]);

  const changed = useCallback(async () => {
    setRevision((current) => current + 1);
    await refresh();
  }, [refresh]);

  const create = useCallback(async (name) => {
    const folder = await apiRequest('/agent/folders', {
      method: 'POST', authToken: token, body: JSON.stringify({ name }),
    });
    await changed();
    return folder;
  }, [token, changed]);

  const rename = useCallback(async (key, name) => {
    const result = await apiRequest('/agent/history/group', {
      method: 'PATCH', authToken: token, body: JSON.stringify({ key, name }),
    });
    await changed();
    return result;
  }, [token, changed]);

  const remove = useCallback(async (key) => {
    const result = await apiRequest('/agent/folders?' + new URLSearchParams({ key }), {
      method: 'DELETE', authToken: token,
    });
    await changed();
    return result;
  }, [token, changed]);

  const move = useCallback(async (runIds, folderKey) => {
    const result = await apiRequest('/agent/history/move', {
      method: 'POST', authToken: token, body: JSON.stringify({ runIds, folderKey }),
    });
    await changed();
    return result;
  }, [token, changed]);

  return useMemo(() => ({
    folders,
    loaded,
    error,
    selected,
    selectedKey,
    select,
    create,
    rename,
    remove,
    move,
    refresh,
    revision,
  }), [folders, loaded, error, selected, selectedKey, select, create, rename, remove, move, refresh, revision]);
}
