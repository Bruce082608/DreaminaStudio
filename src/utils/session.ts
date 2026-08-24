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

export function readStoredAuth(): StoredAuth | null {
  if (typeof window === 'undefined') return null;

  try {
    return JSON.parse(window.sessionStorage.getItem(AUTH_STORAGE_KEY) ?? 'null') as StoredAuth | null;
  } catch {
    return null;
  }
}

export function writeStoredAuth(nextAuth: StoredAuth): void {
  if (typeof window === 'undefined') return;
  window.sessionStorage.setItem(AUTH_STORAGE_KEY, JSON.stringify(nextAuth));
  window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
}

export function clearStoredAuth(): void {
  if (typeof window === 'undefined') return;
  window.sessionStorage.removeItem(AUTH_STORAGE_KEY);
  window.localStorage.removeItem(LEGACY_AUTH_STORAGE_KEY);
}
