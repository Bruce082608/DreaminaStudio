import assert from 'node:assert/strict';
import test from 'node:test';
import {
  backDesktopNav,
  clearDesktopReturn,
  closeDesktopNav,
  desktopBackLabel,
  desktopEntry,
  desktopReturnLabel,
  initialDesktopNav,
  openDesktopNav,
  peekDesktopReturn,
  pushDesktopPageReturn,
  setDesktopReturnEntries,
  stashDesktopReturn,
  stashProfileAssetsReturn,
  takeDesktopPageReturn,
} from './desktopNavigation.js';

test('opening a drill-down view stacks the view it was opened from', () => {
  let nav = initialDesktopNav('agent');
  nav = openDesktopNav(nav, 'history');
  assert.equal(nav.current.view, 'history');
  assert.deepEqual(nav.stack.map((entry) => entry.view), ['agent']);
  assert.equal(desktopBackLabel(nav), '返回导演');
});

test('a switch between 创作 and AI 导演 replaces the view when asked to as a mode change', () => {
  const nav = openDesktopNav(initialDesktopNav('create'), 'agent', { mode: true });
  assert.equal(nav.current.view, 'agent');
  assert.equal(nav.current.primaryMode, 'agent');
  assert.deepEqual(nav.stack, []);
  assert.equal(desktopBackLabel(nav), '');
});

test('a handoff to AI 导演 from a subview stacks the subview, so 返回 comes back to it', () => {
  const inAssets = openDesktopNav(initialDesktopNav('create'), 'assets');
  const nav = openDesktopNav(inAssets, 'agent', { mode: true });
  assert.equal(nav.current.view, 'agent');
  assert.deepEqual(nav.stack.map((entry) => entry.view), ['create', 'assets']);
  assert.equal(desktopBackLabel(nav), '返回资产库');
  assert.equal(backDesktopNav(nav).current.view, 'assets');
});

test('opening the view already showing changes nothing', () => {
  const nav = initialDesktopNav('history');
  assert.equal(openDesktopNav(nav, 'history'), nav);
});

test('closing the current view returns to the view it was opened from', () => {
  let nav = openDesktopNav(initialDesktopNav('agent'), 'assets');
  nav = closeDesktopNav(nav, 'assets');
  assert.equal(nav.current.view, 'agent');
  assert.deepEqual(nav.stack, []);
});

test('closing a view that is not showing leaves the navigation alone', () => {
  const nav = openDesktopNav(initialDesktopNav('create'), 'history');
  assert.equal(closeDesktopNav(nav, 'assets'), nav);
});

test('返回 walks back through the stack and falls back to 创作台 when it is empty', () => {
  let nav = openDesktopNav(initialDesktopNav('create'), 'history');
  nav = openDesktopNav(nav, 'create');
  nav = backDesktopNav(nav);
  assert.equal(nav.current.view, 'history');
  nav = backDesktopNav(nav);
  assert.equal(nav.current.view, 'create');
  assert.deepEqual(nav.stack, []);
  nav = backDesktopNav(nav);
  assert.equal(nav.current.view, 'create');
});

test('the stack keeps the folder that 任务记录 had open', () => {
  let nav = openDesktopNav(initialDesktopNav('create'), 'history');
  nav = { ...nav, current: desktopEntry('history', { folderId: 'folder:abc' }) };
  nav = openDesktopNav(nav, 'create');
  nav = backDesktopNav(nav);
  assert.equal(nav.current.view, 'history');
  assert.equal(nav.current.folderId, 'folder:abc');
});

test('a folder is only remembered on 任务记录 entries', () => {
  assert.equal(desktopEntry('assets', { folderId: 'folder:abc' }).folderId, '');
});

test('the stack is capped so it cannot grow without limit', () => {
  let nav = initialDesktopNav('create');
  for (let index = 0; index < 40; index += 1) {
    nav = openDesktopNav(nav, index % 2 ? 'assets' : 'inspiration');
  }
  assert.equal(nav.stack.length, 20);
});

test('a subpage remembers the view the workspace was left on, for its 返回', () => {
  stashDesktopReturn('user-1', openDesktopNav(initialDesktopNav('agent'), 'history'));
  assert.equal(desktopReturnLabel('user-1'), '返回任务记录');
  const restored = peekDesktopReturn('user-1');
  assert.equal(restored.current.view, 'history');
  assert.deepEqual(restored.stack.map((entry) => entry.view), ['agent']);
  clearDesktopReturn();
  assert.equal(peekDesktopReturn('user-1'), null);
  assert.equal(desktopReturnLabel('user-1'), '返回创作台');
});

test('a library opened from 个人中心 goes back to the profile page, not to the creation view', () => {
  stashProfileAssetsReturn('user-1');
  const nav = peekDesktopReturn('user-1');
  assert.equal(nav.current.view, 'assets');
  assert.equal(desktopBackLabel(nav), '返回个人中心');
  assert.equal(backDesktopNav(nav).current.page, 'profile');
  assert.equal(closeDesktopNav(nav, 'assets').current.page, 'profile');
  clearDesktopReturn();
});

test('a view opened from 个人中心 returns through the profile page to the view beneath it', () => {
  stashDesktopReturn('user-1', openDesktopNav(initialDesktopNav('agent'), 'history'));
  stashProfileAssetsReturn('user-1');
  const opened = peekDesktopReturn('user-1');
  assert.equal(opened.current.view, 'assets');
  assert.deepEqual(opened.stack.map((entry) => entry.view ?? entry.page), ['agent', 'history', 'profile']);

  const profile = backDesktopNav(opened);
  assert.equal(profile.current.page, 'profile');
  setDesktopReturnEntries('user-1', profile.stack);
  assert.equal(desktopReturnLabel('user-1'), '返回任务记录');
  const restored = peekDesktopReturn('user-1');
  assert.equal(restored.current.view, 'history');
  assert.deepEqual(restored.stack.map((entry) => entry.view), ['agent']);
  clearDesktopReturn();
});

test('leaving the workspace for a subpage with nothing beneath it leaves no return to restore', () => {
  setDesktopReturnEntries('user-1', []);
  assert.equal(peekDesktopReturn('user-1'), null);
  assert.equal(desktopReturnLabel('user-1'), '返回创作台');
});

test('a remembered subpage return is only offered to the user who left the workspace', () => {
  stashDesktopReturn('user-1', initialDesktopNav('agent'));
  assert.equal(peekDesktopReturn('user-2'), null);
  assert.equal(desktopReturnLabel('user-2'), '返回创作台');
  clearDesktopReturn();
});

test('going from one subpage to another, 返回 comes back to the page that was left', () => {
  pushDesktopPageReturn('user-1', 'profile');
  assert.equal(desktopReturnLabel('user-1'), '返回个人中心');
  assert.equal(takeDesktopPageReturn('user-1'), 'profile');
  assert.equal(desktopReturnLabel('user-1'), '返回创作台');
  assert.equal(takeDesktopPageReturn('user-1'), null);
  clearDesktopReturn();
});

test('a chain of subpages keeps the workspace view beneath them', () => {
  // Director → tasks → 个人中心 → 管理后台: each 返回 steps back one place.
  stashDesktopReturn('user-1', openDesktopNav(initialDesktopNav('agent'), 'history'));
  pushDesktopPageReturn('user-1', 'profile');
  assert.equal(desktopReturnLabel('user-1'), '返回个人中心');
  assert.equal(peekDesktopReturn('user-1'), null, 'a subpage on top keeps the workspace unmounted');
  assert.equal(takeDesktopPageReturn('user-1'), 'profile');
  assert.equal(desktopReturnLabel('user-1'), '返回任务记录');
  const restored = peekDesktopReturn('user-1');
  assert.equal(restored.current.view, 'history');
  assert.deepEqual(restored.stack.map((entry) => entry.view), ['agent']);
  clearDesktopReturn();
});

test('the subpage return chain is capped like the workspace stack', () => {
  for (let index = 0; index < 25; index += 1) pushDesktopPageReturn('user-1', 'profile');
  let taken = 0;
  while (takeDesktopPageReturn('user-1')) taken += 1;
  assert.equal(taken, 20);
  clearDesktopReturn();
});
