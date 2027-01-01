import test from 'node:test';
import assert from 'node:assert/strict';
import { formatUserError } from './userErrors.js';

test('a stale output folder identifies the selection that needs to be changed', () => {
  assert.equal(formatUserError('输出文件夹不存在或已删除，请重新选择'), '输出文件夹不存在或已删除，请重新选择输出位置。');
  assert.equal(formatUserError('文件夹不存在或已删除'), '文件夹不存在或已删除，请刷新文件夹列表。');
});

test('stale reference errors are never mislabeled as admin permission errors', () => {
  assert.equal(
    formatUserError('存在无效或无权访问的参考图片'),
    '部分参考素材已失效或不存在，请重新选择或上传后再试。',
  );
  assert.equal(
    formatUserError('参考图片 ref-abc123 不存在或已失效，请重新核对或上传参考素材'),
    '部分参考素材已失效或不存在，请重新选择或上传后再试。',
  );
  assert.equal(
    formatUserError('permission denied'),
    '暂无操作权限，请联系管理员。',
  );
  assert.equal(
    formatUserError('无权限访问管理后台'),
    '暂无操作权限，请联系管理员。',
  );
});

test('an unreachable site is not reported as a Jimeng failure', () => {
  assert.equal(formatUserError('请求失败。当前网络连接不稳定，请检查网络后重试。'), '无法连接到服务器，请检查网络后重试。');
  assert.equal(formatUserError(new Error('创建任务超时，系统已自动重试 2 次。当前网络连接不稳定，请检查网络后重试。')), '服务器响应超时，请检查网络后重试。');
  assert.equal(formatUserError('无法连接至后端服务：timeout'), '无法连接到服务器，请检查网络后重试。');
  assert.equal(formatUserError('dial tcp: no such host'), '连接即梦服务失败，请稍后重试。');
});
