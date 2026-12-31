/**
 * Back navigation for the Windows client.
 *
 * The workspace views opened from 创作 (任务记录 and its folders, 资产库, 找灵感, AI 导演)
 * form a stack: 返回 pops it, and closing a view returns to the view it was opened from.
 * A switch between 创作 and AI 导演 is a mode change, so it replaces the current view
 * instead of stacking.
 *
 * Subpages (个人中心, 积分中心, 管理后台) are routes of their own. Moving between them and
 * the workspace keeps one return stack here, so each 返回 goes to the place the user came
 * from: a workspace view, or the subpage in front of the current one.
 */

const MAX_DEPTH = 20;
const PRIMARY_VIEWS = new Set(['create', 'agent']);
const VIEW_NAMES = {
  create: '创作台',
  agent: '导演',
  history: '任务记录',
  assets: '资产库',
  inspiration: '找灵感',
};
const PAGE_NAMES = {
  profile: '个人中心',
  credits: '积分中心',
  admin: '管理后台',
};

// { userId, entries } while a subpage is open. The last entry is where the next 返回 goes:
// a workspace view ({ view, primaryMode, folderId }) or a subpage ({ page }).
let returnTarget = null;

export function isDesktopPrimaryView(view) {
  return PRIMARY_VIEWS.has(view);
}

/** A workspace view and the mode it belongs to. 任务记录 also remembers the folder that was open. */
export function desktopEntry(view, { primaryMode = 'create', folderId = '' } = {}) {
  return {
    view,
    primaryMode: isDesktopPrimaryView(view) ? view : primaryMode,
    folderId: view === 'history' ? folderId : '',
  };
}

/** A subpage on the return stack. */
export function desktopPageEntry(page) {
  return { page };
}

function entryName(entry) {
  return entry.page ? PAGE_NAMES[entry.page] : VIEW_NAMES[entry.view];
}

/** A navigation that starts on `view` with nothing to go back to. */
export function initialDesktopNav(view = 'create') {
  return { current: desktopEntry(view), stack: [] };
}

/** Opens `view`. With `mode`, a switch between 创作 and AI 导演 replaces the current view. */
export function openDesktopNav(nav, view, { mode = false } = {}) {
  const { current, stack } = nav;
  if (current.view === view) return nav;
  if (mode && isDesktopPrimaryView(current.view) && isDesktopPrimaryView(view)) {
    return { current: desktopEntry(view), stack };
  }
  return {
    current: desktopEntry(view, { primaryMode: current.primaryMode }),
    stack: [...stack, current].slice(-MAX_DEPTH),
  };
}

/** Returns to the entry before the current one; with nothing before it, to 创作台. */
export function backDesktopNav(nav) {
  const { stack } = nav;
  if (stack.length === 0) return initialDesktopNav();
  return { current: stack[stack.length - 1], stack: stack.slice(0, -1) };
}

/** Closes `view` when it is the current view; any other view leaves the navigation as it is. */
export function closeDesktopNav(nav, view) {
  return nav.current.view === view ? backDesktopNav(nav) : nav;
}

/** Text of the 返回 button, or '' when there is nothing to return to. */
export function desktopBackLabel(nav) {
  const target = nav.stack[nav.stack.length - 1];
  return target ? `返回${entryName(target)}` : '';
}

function entriesFor(userId) {
  return returnTarget && returnTarget.userId === (userId || '') ? returnTarget.entries : [];
}

function storeEntries(userId, entries) {
  returnTarget = entries.length > 0
    ? { userId: userId || '', entries: entries.slice(-MAX_DEPTH) }
    : null;
}

/** The workspace leaves for a subpage: the navigation it was on is what 返回 restores. */
export function stashDesktopReturn(userId, nav) {
  storeEntries(userId, [...nav.stack, nav.current]);
}

/** A subpage leaves for another subpage: the page it leaves is what its 返回 goes back to. */
export function pushDesktopPageReturn(userId, page) {
  storeEntries(userId, [...entriesFor(userId), desktopPageEntry(page)]);
}

/** The workspace hands over to a subpage from its stack: the entries beneath that subpage are kept. */
export function setDesktopReturnEntries(userId, entries) {
  storeEntries(userId, entries);
}

/**
 * 个人中心 opens 资产库 in the workspace. The library's 返回 goes back to the profile page,
 * and the profile keeps whatever it was opened from beneath it.
 */
export function stashProfileAssetsReturn(userId) {
  storeEntries(userId, [...entriesFor(userId), desktopPageEntry('profile'), desktopEntry('assets')]);
}

/** The navigation to restore when the workspace remounts, or null (a subpage on top starts fresh). */
export function peekDesktopReturn(userId) {
  const entries = entriesFor(userId);
  const top = entries[entries.length - 1];
  if (!top || top.page) return null;
  return { current: top, stack: entries.slice(0, -1) };
}

/** A subpage's 返回 to another subpage: pops it and returns its name, or null when a workspace view is on top. */
export function takeDesktopPageReturn(userId) {
  const entries = entriesFor(userId);
  const top = entries[entries.length - 1];
  if (!top || !top.page) return null;
  storeEntries(userId, entries.slice(0, -1));
  return top.page;
}

export function clearDesktopReturn() {
  returnTarget = null;
}

/** The subpage's 返回 label: the place its 返回 goes to. */
export function desktopReturnLabel(userId) {
  const entries = entriesFor(userId);
  const top = entries[entries.length - 1];
  return top ? `返回${entryName(top)}` : '返回创作台';
}
