import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildHistoryItems,
  countByCategory,
  coverRuns,
  filterHistoryItems,
  groupByDate,
  parsePlanKey,
  unknownPlanIds,
} from './historyGroups.js';

const NOW = new Date(2026, 9, 24, 15, 0, 0).getTime();
const at = (hoursAgo) => (NOW - hoursAgo * 3600 * 1000) / 1000;

function run(id, { key = null, status = 'completed', idea = id, hoursAgo = 1, video = true } = {}) {
  return {
    id,
    status,
    idea,
    idempotencyKey: key,
    createdAt: at(hoursAgo),
    finalVideoUrl: video && status === 'completed' ? `/out/${id}.mp4` : null,
  };
}

const PLANS = [
  {
    actionId: 'act-cat',
    conversationId: 'conv-cat',
    conversationTitle: '橘猫短片',
    title: '屋顶双猫',
    createdAt: at(5),
    shots: [{ index: 0, title: '相遇' }, { index: 1, title: '追逐' }],
  },
  {
    actionId: 'act-cat-2',
    conversationId: 'conv-cat',
    conversationTitle: '橘猫短片',
    title: '加一个结尾',
    createdAt: at(3),
    shots: [{ index: 0, title: '落日' }],
  },
];

test('plan keys are parsed, including retries', () => {
  assert.deepEqual(parsePlanKey('studio-plan:act-1a:2'), { actionId: 'act-1a', index: 2, attempt: 0 });
  assert.deepEqual(parsePlanKey('studio-plan:act-1a:0:r3'), { actionId: 'act-1a', index: 0, attempt: 3 });
  for (const value of [null, '', 'workspace-123', 'studio-plan:act-1a', 'studio-plan:act:1:x2']) {
    assert.equal(parsePlanKey(value), null);
  }
});

test('server folder covers can render without loading every attempt', () => {
  const covers = [run('cover-a'), run('cover-b')];
  assert.deepEqual(coverRuns({ summaryOnly: true, covers, plans: [] }, 1), covers.slice(0, 1));
});

test('one item per conversation, shots in order, failed retries folded', () => {
  const runs = [
    run('single-1', { hoursAgo: 0.5, idea: '一杯咖啡' }),
    run('cat-0', { key: 'studio-plan:act-cat:0', hoursAgo: 4.5 }),
    run('cat-1-a', { key: 'studio-plan:act-cat:1', status: 'failed', hoursAgo: 4.4 }),
    run('cat-1-b', { key: 'studio-plan:act-cat:1:r1', status: 'failed', hoursAgo: 4.2 }),
    run('cat-1-c', { key: 'studio-plan:act-cat:1:r2', hoursAgo: 4 }),
    run('end-0', { key: 'studio-plan:act-cat-2:0', status: 'generating', hoursAgo: 2 }),
  ];
  const items = buildHistoryItems(runs, PLANS);
  assert.deepEqual(items.map((item) => item.kind), ['run', 'director']);

  const folder = items[1];
  assert.equal(folder.title, '橘猫短片');
  assert.equal(folder.conversationId, 'conv-cat');
  assert.deepEqual(folder.plans.map((plan) => plan.title), ['屋顶双猫', '加一个结尾']);
  const [meet, chase] = folder.plans[0].shots;
  assert.equal(meet.title, '相遇');
  assert.equal(chase.title, '追逐');
  assert.equal(chase.run.id, 'cat-1-c');
  assert.equal(chase.attempt, 3);
  assert.deepEqual(chase.olderRuns.map((item) => item.id), ['cat-1-b', 'cat-1-a']);
  assert.equal(folder.shotCount, 3);
  assert.deepEqual(folder.counts, { completed: 2, active: 1, failed: 0 });
  assert.equal(folder.time, at(2), 'sorted by its newest run');
  assert.equal(folder.runs.length, 5);
});

test('runs of plans missing from the index still group by plan', () => {
  const items = buildHistoryItems([
    run('x-1', { key: 'studio-plan:act-unknown:1', hoursAgo: 1 }),
    run('x-0', { key: 'studio-plan:act-unknown:0', hoursAgo: 2 }),
  ], []);
  assert.equal(items.length, 1);
  assert.equal(items[0].title, 'AI 导演方案');
  assert.equal(items[0].conversationId, null);
  assert.deepEqual(items[0].plans[0].shots.map((shot) => [shot.index, shot.title]), [[0, '镜头 1'], [1, '镜头 2']]);
  assert.deepEqual(unknownPlanIds([run('a', { key: 'studio-plan:act-cat:0' }), run('b', { key: 'studio-plan:act-new:0' })], PLANS), ['act-new']);
});

test('filters by category and search text', () => {
  const items = buildHistoryItems([
    run('single-ok', { idea: '一杯拿铁特写' }),
    run('single-bad', { idea: '城市夜景', status: 'failed' }),
    run('cat-0', { key: 'studio-plan:act-cat:0', idea: '两只猫相遇' }),
    run('cat-1', { key: 'studio-plan:act-cat:1', idea: '两只猫追逐', status: 'failed' }),
  ], PLANS);
  assert.deepEqual(countByCategory(items), { all: 3, director: 1, single: 2, failed: 2 });
  assert.deepEqual(filterHistoryItems(items, { category: 'single' }).map((item) => item.id), ['single-ok', 'single-bad']);
  assert.equal(filterHistoryItems(items, { category: 'failed' }).length, 2);
  assert.deepEqual(filterHistoryItems(items, { query: '追逐' }).map((item) => item.kind), ['director']);
  assert.deepEqual(filterHistoryItems(items, { query: '橘猫' }).map((item) => item.kind), ['director']);
  assert.deepEqual(filterHistoryItems(items, { query: '拿铁', category: 'director' }), []);
  assert.equal(filterHistoryItems(items, { query: '  ' }).length, 3);
});

test('date sections follow local day boundaries', () => {
  const items = buildHistoryItems([
    run('today', { hoursAgo: 14 }),
    run('yesterday', { hoursAgo: 16 }),
    run('week', { hoursAgo: 24 * 5 }),
    run('old', { hoursAgo: 24 * 30 }),
  ]);
  const sections = groupByDate(items, NOW);
  assert.deepEqual(sections.map((section) => [section.label, section.items.map((item) => item.id)]), [
    ['今天', ['today']],
    ['昨天', ['yesterday']],
    ['最近 7 天', ['week']],
    ['更早', ['old']],
  ]);
  assert.deepEqual(groupByDate([], NOW), []);
});

test('folder covers prefer shots that have media', () => {
  const [folder] = buildHistoryItems([
    run('cat-0', { key: 'studio-plan:act-cat:0', status: 'generating' }),
    run('cat-1', { key: 'studio-plan:act-cat:1' }),
  ], PLANS);
  assert.deepEqual(coverRuns(folder).map((item) => item.id), ['cat-1', 'cat-0']);
});

test('an output folder item merges pages, counts states and feeds the cover', async () => {
  const { buildFolderItem, matchesCategory } = await import('./historyGroups.js');
  const first = buildFolderItem('folder:a', { title: '咖啡广告', total: 3, runs: [run('r1'), run('r2', { status: 'failed', video: false })] });
  const item = buildFolderItem('folder:a', { title: '咖啡广告', total: 3, runs: [run('r2', { status: 'failed', video: false }), run('r3', { status: 'generating', video: false })] }, first);
  assert.equal(item.kind, 'folder');
  assert.deepEqual(item.runs.map((entry) => entry.id), ['r1', 'r2', 'r3']);
  assert.deepEqual(item.counts, { completed: 1, active: 1, failed: 1 });
  assert.equal(item.total, 3);
  assert.equal(coverRuns(item)[0].id, 'r1');
  assert.equal(matchesCategory(item, 'single'), true);
  assert.equal(matchesCategory(item, 'director'), false);
  assert.equal(matchesCategory(item, 'failed'), true);
  assert.equal(buildFolderItem('folder:unfiled', { title: '未归档', system: true, total: 0, runs: [] }).time, 0);
});
