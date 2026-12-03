import assert from 'node:assert/strict';
import test from 'node:test';
import {
  isDesktopDefaultVisibleRun,
  normalizeDesktopTaskPrefs,
  pruneDesktopTaskPrefs,
  renameDesktopRun,
  resolveDesktopRunTitle,
  selectDesktopRuns,
  togglePinnedRun,
} from './desktopTaskPrefs.js';

const sampleRuns = [
  { id: 'r1', status: 'completed', idea: '成片一' },
  { id: 'r2', status: 'queued', idea: '排队中任务' },
  { id: 'r3', status: 'generating', idea: '生成中任务' },
  { id: 'r4', status: 'reconciling', idea: '回收结果任务' },
  { id: 'r5', status: 'failed', idea: '失败任务' },
  { id: 'r6', status: 'cancelled', idea: '已取消任务' },
];

test('isDesktopDefaultVisibleRun keeps completed and in-flight runs only', () => {
  assert.deepEqual(
    sampleRuns.filter(isDesktopDefaultVisibleRun).map((run) => run.id),
    ['r1', 'r2', 'r3', 'r4'],
  );
});

test('selectDesktopRuns hides failed and cancelled runs by default and reveals them on toggle', () => {
  const defaultResult = selectDesktopRuns(sampleRuns, null);
  assert.deepEqual(defaultResult.sidebarRuns.map((run) => run.id), ['r1', 'r2', 'r3', 'r4']);
  assert.deepEqual(defaultResult.feedRuns.map((run) => run.id), ['r1', 'r2', 'r3', 'r4']);
  assert.equal(defaultResult.hiddenFailedCount, 2);

  const revealedResult = selectDesktopRuns(sampleRuns, { showFailed: true });
  assert.deepEqual(revealedResult.sidebarRuns.map((run) => run.id), ['r1', 'r2', 'r3', 'r4', 'r5', 'r6']);
  assert.deepEqual(revealedResult.feedRuns.map((run) => run.id), ['r1', 'r2', 'r3', 'r4', 'r5', 'r6']);
  assert.equal(revealedResult.hiddenFailedCount, 2);
});

test('togglePinnedRun orders pinned items at the top of sidebarRuns without reordering feedRuns', () => {
  let prefs = normalizeDesktopTaskPrefs(null);
  prefs = togglePinnedRun(prefs, 'r3');
  prefs = togglePinnedRun(prefs, 'r4');

  const selected = selectDesktopRuns(sampleRuns, prefs);
  assert.deepEqual(selected.sidebarRuns.map((run) => run.id), ['r4', 'r3', 'r1', 'r2']);
  assert.deepEqual(selected.feedRuns.map((run) => run.id), ['r1', 'r2', 'r3', 'r4']);
  assert.deepEqual([...selected.pinnedSet].sort(), ['r3', 'r4']);

  prefs = togglePinnedRun(prefs, 'r4');
  assert.deepEqual(selectDesktopRuns(sampleRuns, prefs).sidebarRuns.map((run) => run.id), ['r3', 'r1', 'r2', 'r4']);
});

test('renameDesktopRun updates, trims, clears, and prunes custom titles', () => {
  let prefs = renameDesktopRun(null, 'r1', '  新标题  ');
  assert.equal(resolveDesktopRunTitle(sampleRuns[0], prefs.titles, 'fallback'), '新标题');

  prefs = renameDesktopRun(prefs, 'r1', '   ');
  assert.equal(resolveDesktopRunTitle(sampleRuns[0], prefs.titles, 'fallback'), '成片一');

  prefs = togglePinnedRun(renameDesktopRun(prefs, 'r1', '待清理'), 'r1');
  const pruned = pruneDesktopTaskPrefs(prefs, ['r1']);
  assert.deepEqual(pruned.titles, {});
  assert.deepEqual(pruned.pinned, []);
});
