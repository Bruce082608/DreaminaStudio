import test from 'node:test';
import assert from 'node:assert/strict';
import { formatUserError } from './userErrors.js';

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
