// Whether the site animates in full or keeps only short fades.
// html[data-motion] is 'reduce' when the user chose 减少动态效果 in 个人中心,
// or chose 跟随系统 (the default) and the system asks for reduced motion.
// motion.css and src/utils/motion.js read the attribute, never the media query.

const STORAGE_KEY = 'dreamina_studio_motion';
const QUERY = '(prefers-reduced-motion: reduce)';
export const MOTION_SETTINGS = ['system', 'reduce', 'full'];

const listeners = new Set();
let setting = 'system';
let systemReduced = false;

function readSetting() {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return MOTION_SETTINGS.includes(stored) ? stored : 'system';
  } catch {
    return 'system';
  }
}

function apply() {
  const reduce = setting === 'reduce' || (setting === 'system' && systemReduced);
  document.documentElement.dataset.motion = reduce ? 'reduce' : 'full';
  listeners.forEach((listener) => listener());
}

let snapshot = null;
function currentSnapshot() {
  const reduced = document.documentElement.dataset.motion === 'reduce';
  if (!snapshot || snapshot.setting !== setting || snapshot.systemReduced !== systemReduced || snapshot.reduced !== reduced) {
    snapshot = { setting, systemReduced, reduced };
  }
  return snapshot;
}

/** Runs once from main.jsx, before the first render, so nothing animates before the choice applies. */
export function initMotionPreference() {
  if (typeof window === 'undefined') return;
  setting = readSetting();
  const query = window.matchMedia?.(QUERY);
  systemReduced = Boolean(query?.matches);
  query?.addEventListener?.('change', (event) => {
    systemReduced = event.matches;
    apply();
  });
  window.addEventListener('storage', (event) => {
    if (event.key !== STORAGE_KEY && event.key !== null) return;
    setting = readSetting();
    apply();
  });
  apply();
}

export function setMotionSetting(next) {
  setting = MOTION_SETTINGS.includes(next) ? next : 'system';
  try {
    if (setting === 'system') localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, setting);
  } catch {
    // The choice still applies for this visit without storage.
  }
  apply();
}

export function subscribeMotion(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getMotionSnapshot() {
  return currentSnapshot();
}

export function motionReduced() {
  return typeof document !== 'undefined' && document.documentElement.dataset.motion === 'reduce';
}
