import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeReasoning, estimateDraftTokens, composerContext, contextTitle } from './studioContext.js';

test('reasoning exposes only low/high/max and defaults to high', () => {
  for (const level of ['low', 'high', 'max']) assert.equal(normalizeReasoning(level), level);
  for (const level of ['off', 'medium', undefined]) assert.equal(normalizeReasoning(level), 'high');
});

test('draft estimate follows the server units for Chinese and ASCII text', () => {
  assert.equal(estimateDraftTokens(''), 0);
  assert.equal(estimateDraftTokens('中文'), 3);
  assert.equal(estimateDraftTokens('abcdefghij'), 3);
  assert.equal(estimateDraftTokens('中文 abc'), Math.ceil(2 * 1.5 + 4 * 0.3));
});

test('context adds the unsent draft through the calibration scale', () => {
  const usage = { usedTokens: 100, maxTokens: 10000, scale: 0.5, calibrated: true, calibrationSamples: 3, omittedTurns: 0 };
  const draft = '中文'.repeat(100);
  const result = composerContext(usage, draft);
  assert.equal(result.used, 100 + Math.ceil(estimateDraftTokens(draft) * 0.5));
  assert.equal(result.max, 10000);
  assert.equal(result.calibrated, true);
  assert.equal(result.samples, 3);
  assert.equal(result.omittedTurns, 0);

  // Older servers send no scale: the draft is added as estimated.
  assert.equal(composerContext({ usedTokens: 100, maxTokens: 10000 }, draft).used, 100 + estimateDraftTokens(draft));
  assert.equal(composerContext(null, ''), null);
  assert.equal(composerContext({ usedTokens: 1, maxTokens: 0 }, ''), null);
  assert.equal(composerContext({ usedTokens: 11000, maxTokens: 10000 }, '').percent, 100);
});

test('the tooltip explains calibration, the 100% point and omitted turns', () => {
  const calibrated = composerContext({ usedTokens: 9900, maxTokens: 40960, windowTokens: 131072, reservedTokens: 90112, scale: 0.5, calibrated: true, calibrationSamples: 6, omittedTurns: 4 }, '');
  const title = contextTitle(calibrated);
  assert.match(title, /对话历史预算为 40,960 tokens/);
  assert.match(title, /网站按 131,072 tokens 规划，其中 90,112 tokens 预留/);
  assert.match(title, /最近 6 次实际用量校准/);
  assert.match(title, /100% 后会自动省略较早的对话/);
  assert.match(title, /已省略较早的 4 轮对话/);

  const fresh = contextTitle(composerContext({ usedTokens: 10, maxTokens: 10000 }, ''));
  assert.match(fresh, /暂无实际用量数据/);
  assert.doesNotMatch(fresh, /已省略/);
  assert.equal(contextTitle(null), '正在读取上下文占用');
});
