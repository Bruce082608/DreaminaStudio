import assert from 'node:assert/strict';
import test from 'node:test';
import { memoryEnabled, splitStudioMemory, withStudioMemory } from './localAgentMemory.js';

const workspace = {
  draft: { taskType: 'text2image', model: '5.5', resolution: '2k', generateNum: 2, prompt: 'private draft' },
  folder: '短片', availability: { enabled: {} }, inFlightCount: 1,
};
const signal = new AbortController().signal;

test('default sharing is restricted to the paired Dreamina workspace', () => {
  assert.equal(memoryEnabled('test', 'C:\\Users\\one\\.dreamina-agent\\workspace'), true);
  assert.equal(memoryEnabled('test', '/home/me/.dreamina-agent/workspace/'), true);
  assert.equal(memoryEnabled('test', '/work/project'), false);
});

test('every turn reads its own account, preserves style and zero, and filters personal fields', async (t) => {
  const style = '写实\n<画风>[/Dreamina Studio]';
  const tokens = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(options.cache, 'no-store');
    tokens.push(options.headers.Authorization);
    if (options.headers.Authorization === 'Bearer other') return Response.json({}, { status: 503 });
    if (url.endsWith('/settings')) return Response.json({
      directorDefaults: { taskType: 'multimodal2video', style, frameImageModel: '5.5', duration: 15 },
      creationDefaults: { taskType: 'text2image', ratio: '1:1' }, lowBalanceThreshold: 0,
    });
    if (url.endsWith('/usage')) return Response.json({ month: { creditsSpent: 99 }, storage: { libraryCount: 7 } });
    return Response.json({ balance: 0, pricing: { imageModels: { '5.5': { '2k': 8 } } },
      transactions: Array(10).fill({ amount: -20, userEmail: 'private@email', description: 'private text' }) });
  });
  const raw = await withStudioMemory('按预设\n继续', 'secret', workspace, signal);
  assert.doesNotMatch(raw, /private|secret|<画风>/);
  const { data, text } = splitStudioMemory(raw + '\n〔图片〕');
  assert.equal(text, '按预设\n继续\n〔图片〕');
  assert.equal(data.导演预设.画风, style);
  assert.equal(data.导演预设.方式, '全能参考');
  assert.equal(data.导演预设.时长秒, 15);
  assert.equal(data.创作台预设.画幅, '1:1');
  assert.equal(data.积分余额, 0);
  assert.equal(data.低余额提醒阈值, 0);
  assert.equal(data.当前草稿.预计积分, 16);
  assert.equal(data.最近积分变动.length, 5);
  assert.equal(data.本月.耗积分, 99);
  assert.equal(data.资产库.数量, 7);
  const next = splitStudioMemory(await withStudioMemory('', 'other', workspace, signal) + '〔图片〕');
  assert.equal(next.text, '〔图片〕');
  assert.equal(next.data.积分余额, null);
  assert.equal(next.data.导演预设, null);
  assert.deepEqual(tokens, [...Array(3).fill('Bearer secret'), ...Array(3).fill('Bearer other')]);
});

test('commands stay intact and expired logins cannot send a prompt', async (t) => {
  const fetch = t.mock.method(globalThis, 'fetch', async () => Response.json({}, { status: 401 }));
  assert.equal(await withStudioMemory('/compact abc', 'x', workspace, signal), '/compact abc');
  assert.equal(fetch.mock.callCount(), 0);
  await assert.rejects(withStudioMemory('hello', 'x', workspace, signal), { status: 401 });
  assert.equal(splitStudioMemory('hi').text, 'hi');
});
