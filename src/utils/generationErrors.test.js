import assert from 'node:assert/strict';
import test from 'node:test';
import catalog from '../../backend/generation_error_catalog.json' with { type: 'json' };
import samples from '../../backend/generation_error_samples.json' with { type: 'json' };
import { formatGenerationError } from './generationErrors.js';
import { formatUserError } from './userErrors.js';

test('the precise Jimeng refusal survives wrapped, historical and already formatted task errors', () => {
  const fail_reason = '生成结果未通过即梦内容审核，请调整提示词或参考素材';
  const detail = '第2张参考图中的"蓝发角色"涉及游戏IP，未通过本次版权审核。';
  const result = { fail_reason, upstream: { data: { items: [{ status: 'failed', error_message: detail, runId: 'private' }] } } };
  const stored = `视频生成失败：${fail_reason}\n${detail}\n${JSON.stringify(result)}`;
  const expected = '即梦反馈：' + detail;
  for (const input of [stored, result, JSON.stringify(result), `${fail_reason}\n${detail}`, expected]) {
    assert.equal(formatGenerationError(input), expected);
    assert.equal(formatUserError(input), expected);
  }
  assert.equal(formatGenerationError(stored + ' 已自动退回 90 积分。'), expected + '已自动退回 90 积分。');
  assert.equal(formatGenerationError({ fail_reason }), '未通过即梦审核，平台未提供更具体的原因。');
  assert.equal(formatGenerationError('即梦反馈：第1张参考图中的图案未通过内容审核。'), '即梦反馈：第1张参考图中的图案未通过内容审核。');
});

test('node feedback cannot expose private diagnostics or account details', () => {
  for (const detail of ['授权 token=private', '核对 https://private/path', '日志 logid=private', '文件 /app/data/private']) {
    const value = { fail_reason: '输入内容未通过即梦内容审核，请调整提示词或参考素材',
      upstream: { data: { items: [{ error_message: detail }] } } };
    assert.doesNotMatch(formatGenerationError(value), /private/);
  }
  assert.equal(formatGenerationError({ fail_reason: '即梦生成账号的会员权益不足',
    upstream: { data: { items: [{ error_message: '第2张参考图涉及版权审核' }] } } }), catalog[0].message);
});

test('observed official reasons have distinct accurate Chinese translations', () => {
  for (const { input, kind } of samples) {
    const expected = catalog.find(rule => rule.id === kind).message;
    assert.equal(formatGenerationError(input), expected, input);
    assert.equal(formatUserError(input), expected, input);
    assert.equal(formatUserError(expected), expected, `idempotent: ${kind}`);
    assert.doesNotMatch(expected, /logid|\/app\/|CLI/);
  }
});

test('nested terminal fail_reason wins over outer success and generic errors', () => {
  const expected = catalog.find(rule => rule.id === 'pre_moderation').message;
  for (const input of [
    { message: 'success', data: { gen_status: 'fail', fail_reason: 'pre-TNS check did not pass' } },
    { detail: { error: { fail_reason: 'pre-TNS check did not pass' } } },
    { responseBody: '{"message":"success","data":{"fail_reason":"pre-TNS check did not pass"}}' },
    '视频生成失败：即梦 CLI 生成失败：{"gen_status":"fail","fail_reason":"pre-TNS check did not pass","queue_info":{',
  ]) assert.equal(formatGenerationError(input), expected);
});

test('unknown upstream errors retain their real identifier and code without guessing', () => {
  assert.equal(formatGenerationError('api error: ret=9898, message=NewProviderFailure, logid=private-log'), '即梦返回错误 9898：NewProviderFailure');
  assert.equal(formatGenerationError({ ret: 9898, message: 'NewProviderFailure' }), '即梦返回错误 9898：NewProviderFailure');
  assert.equal(formatGenerationError({ fail_reason: 'new rendering failure' }), '即梦返回的失败原因：new rendering failure');
  assert.equal(formatGenerationError('图像生成失败：参考图片宽度必须大于 320 像素'), '参考图片宽度必须大于 320 像素');
  assert.doesNotMatch(formatGenerationError('task 4013'), /绑定|审核|异常行为/);
  assert.doesNotMatch(formatGenerationError('task 4010'), /合规/);
});

test('CLI validation translates missing fields, type checks and range limits', () => {
  for (const [input, expected] of [
    ['resolution_type is required', '缺少图片分辨率，请补充后重试。'],
    ['video_resolution is required', '缺少视频分辨率，请补充后重试。'],
    ['generate_num must be an int', '生成数量必须为整数，请调整后重试。'],
    ['duration must be between 4 and 30', '时长超出允许范围（4 至 30），请调整后重试。'],
    ['ratio is not supported', '画幅比例不符合所选模型要求，请调整后重试。'],
  ]) assert.equal(formatGenerationError(input), expected);
});

test('refund remains factual and is never duplicated or invented', () => {
  const raw = 'api error ret=4010 AigcComplianceConfirmationRequired 已自动退回 30 积分。';
  const expected = `${catalog[0].message}已自动退回 30 积分。`;
  assert.equal(formatUserError(raw), expected);
  assert.equal(formatGenerationError(raw), expected);
  assert.equal(formatUserError(expected), expected);
  assert.equal(formatUserError('任务失败，生成服务暂不可用 已自动退回 10 积分。'), '任务失败，生成服务暂不可用。已自动退回 10 积分。');
  assert.doesNotMatch(formatGenerationError('pre-TNS check did not pass'), /退款|退回/);
});

test('missing official detail is stated honestly and private diagnostics stay hidden', () => {
  for (const raw of [null, '未知错误', '视频生成失败：即梦 CLI 命令失败：未知错误', 'Traceback: File /app/main.py', '}']) {
    assert.equal(formatGenerationError(raw), '即梦未提供具体失败原因，请联系管理员查询任务详情。');
  }
  assert.doesNotMatch(formatGenerationError('new failure /app/data/users/private.png logid=private'), /\/app\/|logid|private/);
});

test('site session and billing errors remain separate from upstream account errors', () => {
  for (const [raw, expected] of [
    ['Failed to fetch', '网络连接异常，请稍后重试。'],
    ['Unauthorized', '登录已过期，请重新登录。'],
    ['Invalid credentials', '账号或密码错误，请重新输入。'],
    ['积分不足，还需要 30 积分', '积分不足，请充值后重试。'],
    ['Output link is invalid or expired', '下载链接已过期，请刷新后重试。'],
    ['连接临时中断，正在自动重试（第 5 次）：api error', '连接暂时中断，正在自动重试。'],
    ['请先添加参考图片。', '请先添加参考图片。'],
  ]) assert.equal(formatUserError(raw), expected);
  assert.equal(formatUserError({ responseBody: '{"detail":"积分不足"}' }), '积分不足，请充值后重试。');
  assert.equal(formatUserError(null), '操作失败，请稍后重试。');
});
