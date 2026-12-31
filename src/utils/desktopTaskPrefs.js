import { activeRunStatuses } from './appConstants.js';
import { backendKey } from './desktopSession';

export const DESKTOP_TASK_PREFS_PREFIX = 'dreamina_desktop_task_prefs';
export const MAX_DESKTOP_TASK_TITLE = 80;

/** Returns true when a run belongs in the default desktop sidebar and timeline feed. */
export function isDesktopDefaultVisibleRun(run) {
  return Boolean(run) && (run.status === 'completed' || activeRunStatuses.has(run.status));
}

/** Sanitizes persisted desktop task preferences into a predictable shape. */
export function normalizeDesktopTaskPrefs(raw) {
  const source = raw && typeof raw === 'object' ? raw : {};
  const titles = {};
  if (source.titles && typeof source.titles === 'object') {
    for (const [runId, title] of Object.entries(source.titles)) {
      if (typeof title !== 'string') continue;
      const trimmed = title.trim().slice(0, MAX_DESKTOP_TASK_TITLE);
      if (trimmed) titles[runId] = trimmed;
    }
  }
  const seen = new Set();
  const pinned = [];
  if (Array.isArray(source.pinned)) {
    for (const item of source.pinned) {
      if (typeof item !== 'string' || !item || seen.has(item)) continue;
      seen.add(item);
      pinned.push(item);
    }
  }
  return {
    titles,
    pinned,
    showFailed: Boolean(source.showFailed),
  };
}

function prefsStorageKey(userId) {
  return backendKey(`${DESKTOP_TASK_PREFS_PREFIX}:${userId || 'guest'}`);
}

/** Reads per-user desktop task preferences from localStorage safely. */
export function readDesktopTaskPrefs(userId) {
  try {
    const raw = window.localStorage.getItem(prefsStorageKey(userId));
    return normalizeDesktopTaskPrefs(raw ? JSON.parse(raw) : null);
  } catch {
    return normalizeDesktopTaskPrefs(null);
  }
}

/** Persists normalized per-user desktop task preferences to localStorage. */
export function writeDesktopTaskPrefs(userId, prefs) {
  const normalized = normalizeDesktopTaskPrefs(prefs);
  try {
    window.localStorage.setItem(prefsStorageKey(userId), JSON.stringify(normalized));
  } catch {
    // Preference state still works in-memory when storage is restricted.
  }
  return normalized;
}

/** Resolves display title, preferring a user rename over the original prompt. */
export function resolveDesktopRunTitle(run, titles, fallbackLabel = '') {
  const custom = run?.id ? titles?.[run.id] : '';
  if (typeof custom === 'string' && custom.trim()) return custom.trim();
  return run?.idea?.trim() || fallbackLabel;
}

/** Filters failed/cancelled runs by default and orders pinned items at the top of the sidebar. */
export function selectDesktopRuns(runs, prefs) {
  const list = Array.isArray(runs) ? runs : [];
  const normalized = normalizeDesktopTaskPrefs(prefs);
  let hiddenFailedCount = 0;
  for (const run of list) {
    if (!isDesktopDefaultVisibleRun(run)) hiddenFailedCount += 1;
  }
  const visibleRuns = normalized.showFailed
    ? list
    : list.filter(isDesktopDefaultVisibleRun);

  const pinRank = new Map(normalized.pinned.map((id, index) => [id, index]));
  const pinnedRuns = [];
  const unpinnedRuns = [];
  const pinnedSet = new Set();
  for (const run of visibleRuns) {
    if (pinRank.has(run.id)) {
      pinnedRuns.push(run);
      pinnedSet.add(run.id);
    } else {
      unpinnedRuns.push(run);
    }
  }
  pinnedRuns.sort((left, right) => (pinRank.get(left.id) ?? 0) - (pinRank.get(right.id) ?? 0));

  return {
    sidebarRuns: [...pinnedRuns, ...unpinnedRuns],
    feedRuns: visibleRuns,
    pinnedSet,
    hiddenFailedCount,
  };
}

/** Toggles a run at the front of the pinned list. */
export function togglePinnedRun(prefs, runId) {
  const normalized = normalizeDesktopTaskPrefs(prefs);
  if (!runId) return normalized;
  const exists = normalized.pinned.includes(runId);
  return {
    ...normalized,
    pinned: exists
      ? normalized.pinned.filter((id) => id !== runId)
      : [runId, ...normalized.pinned],
  };
}

/** Sets or clears a custom title for a run on desktop. */
export function renameDesktopRun(prefs, runId, nextTitle) {
  const normalized = normalizeDesktopTaskPrefs(prefs);
  if (!runId) return normalized;
  const titles = { ...normalized.titles };
  const trimmed = typeof nextTitle === 'string' ? nextTitle.trim().slice(0, MAX_DESKTOP_TASK_TITLE) : '';
  if (trimmed) titles[runId] = trimmed;
  else delete titles[runId];
  return {
    ...normalized,
    titles,
  };
}

/** Drops deleted run IDs from titles and pinned state. */
export function pruneDesktopTaskPrefs(prefs, deletedIds) {
  const normalized = normalizeDesktopTaskPrefs(prefs);
  const removed = new Set(Array.isArray(deletedIds) ? deletedIds : [deletedIds]);
  if (removed.size === 0) return normalized;
  const titles = { ...normalized.titles };
  for (const runId of removed) delete titles[runId];
  return {
    ...normalized,
    titles,
    pinned: normalized.pinned.filter((id) => !removed.has(id)),
  };
}
