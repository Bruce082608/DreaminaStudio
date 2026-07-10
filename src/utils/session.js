const AUTH_STORAGE_KEY = 'dreamina_studio_session_auth';
const LEGACY_AUTH_STORAGE_KEY = 'dreamina_studio_auth';

export function readStoredAuth() {
  if (typeof window === 'undefined') return null;

  try {
    return JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY));
  } catch {
    return null;
  }
}

export function writeStoredAuth(nextAuth) {
  if (typeof window === 'undefined') return;
  window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(nextAuth));
  window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
}

export function clearStoredAuth() {
  if (typeof window === 'undefined') return;
  window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
  window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
}
