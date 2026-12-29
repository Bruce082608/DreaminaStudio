import { desktopEndpoint } from './desktopSession';

export interface StoredUser {
  id: string;
  name: string;
  email: string;
  role: string;
  status: string;
  creditBalance: number;
  [key: string]: unknown;
}

export interface StoredAuth {
  token: string;
  user: StoredUser;
  [key: string]: unknown;
}

const AUTH_STORAGE_KEY = 'dreamina_studio_session_auth';
const LEGACY_AUTH_STORAGE_KEY = 'dreamina_studio_auth';

export function subscribeStoredAuth(onChange: (auth: StoredAuth | null) => void) {
  const handle = (event: StorageEvent) => {
    if (event.key !== null && event.key !== AUTH_STORAGE_KEY) return;
    onChange(readStoredAuth());
  };
  const onRestore = (event: PageTransitionEvent) => {
    if (event.persisted) onChange(readStoredAuth());
  };
  const onVisibility = () => {
    if (document.visibilityState === 'visible') onChange(readStoredAuth());
  };
  window.addEventListener('storage', handle);
  window.addEventListener('pageshow', onRestore);
  document.addEventListener('visibilitychange', onVisibility);
  return () => {
    window.removeEventListener('storage', handle);
    window.removeEventListener('pageshow', onRestore);
    document.removeEventListener('visibilitychange', onVisibility);
  };
}

function readStorageValue(storage: Storage, key: string): string | null {
  try {
    return storage.getItem(key);
  } catch {
    return null;
  }
}

export function readStoredAuth(): StoredAuth | null {
  if (typeof window === 'undefined') return null;

  try {
    // Persist sessions across browser restarts. Fall back to the previous
    // sessionStorage location so an already-open tab can be migrated after
    // the next successful refresh.
    const raw = readStorageValue(window.localStorage, AUTH_STORAGE_KEY)
      ?? readStorageValue(window.sessionStorage, AUTH_STORAGE_KEY)
      ?? readStorageValue(window.localStorage, LEGACY_AUTH_STORAGE_KEY);
    const value = JSON.parse(raw ?? 'null') as Partial<StoredAuth> | null;
    // An old host session without a server association must sign in once.
    if ((value?.desktopEndpoint || '') !== desktopEndpoint()) return null;
    if (!value || typeof value.token !== 'string' || !value.token || !value.user
      || typeof value.user.id !== 'string' || !value.user.id || typeof value.user.role !== 'string') return null;
    return value as StoredAuth;
  } catch {
    return null;
  }
}

export function writeStoredAuth(nextAuth: StoredAuth): void {
  if (typeof window === 'undefined') return;
  try {
    const endpoint = desktopEndpoint();
    const stored = endpoint ? { ...nextAuth, desktopEndpoint: endpoint } : nextAuth;
    window.localStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(stored));
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
    window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
  } catch {
    // Storage can be unavailable in privacy-restricted browser contexts.
  }
}

export function clearStoredAuth(): void {
  if (typeof window === 'undefined') return;
  try {
    window.localStorage.removeItem(AUTH_STORAGE_KEY);
    window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
    window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
  } catch {
    // Storage can be unavailable in privacy-restricted browser contexts.
  }
}
