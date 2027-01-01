import test from 'node:test';
import assert from 'node:assert/strict';
import { studioTurn } from './agentTools.js';

function tools(role, mode = 'write', options = {}) {
  const invoke = studioTurn({ role, mode, signal: new AbortController().signal, token: 'user-token', ...options });
  return (operation, args = {}, tool = 'studio_call') => invoke({ tool, args: { operation, ...args } });
}

test('catalog is scoped by access, actual backend role and operation allowlist', async () => {
  const user = tools('user');
  const admin = tools('admin');
  const root = tools('super_admin');
  const catalog = await root('', {}, 'studio_search');
  assert.ok(catalog.operations.length >= 159);
  assert.ok(catalog.operations.some((s) => s.startsWith('update_admin_user_role ')));
  assert.ok(!catalog.operations.some((s) => s.includes('/confirm-undelivered')));
  await assert.rejects(root('confirm_undelivered_run'), /权限/);
  assert.ok(!catalog.operations.some((s) => /\/worker\/|\/local-agent\/|\/auth\/(refresh|login)|mfa/.test(s)));
  const schema = await admin('create_agent_run', {}, 'studio_schema');
  assert.ok(schema.components.schemas.AgentCreatePayload.properties.idea);
  await assert.rejects(user('get_users'), /权限/);
  await assert.rejects(admin('update_admin_user_role'), /权限/);
  await assert.rejects(tools('super_admin', 'read')('create_admin_self_grant'), /权限/);
  await assert.rejects(root('toString'), /权限/);
  await assert.rejects(root('update_me', { body: { newPassword: 'bad' } }), /昵称/);
  await assert.rejects(root('create_admin_user_grant', { params: { user_id: '../me' } }), /无效/);
  await assert.rejects(root('create_admin_user_grant', { params: { user_id: '%2F' } }), /无效/);
});

test('managed production is isolated from ordinary writes and binds the original brief and uploads', async (t) => {
  const production = { requestId: crypto.randomUUID(), brief: '生成一条咖啡广告', referenceIds: ['red', 'blue'] };
  const requests = [];
  let action;
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push({ path, body: JSON.parse(options.body) });
    return Response.json({ actionId: 'act-1', status: 'running' });
  });
  const direct = tools('super_admin', 'director', { production, onProduction: (data) => { action = data; } });
  for (const mode of ['off', 'read', 'write']) {
    await assert.rejects(tools('super_admin', mode)('direct_production'), /权限/);
  }
  await assert.rejects(tools('user', 'director')('direct_production'), /原始/);
  await assert.rejects(direct('create_agent_run'), /权限/);
  await assert.rejects(direct('update_submission_control'), /权限/);
  const ops = (await direct('', {}, 'studio_search')).operations;
  assert.ok(ops.some(op => op.startsWith('get_action ')));
  assert.equal(ops.filter(op => !op.includes(' GET ')).length, 1);
  const schema = await direct('direct_production', {}, 'studio_schema');
  assert.ok(schema.components.schemas.ManagedProduction.properties.shots);
  assert.ok(!schema.components.schemas.ManagedProduction.properties.brief);
  await direct('direct_production', { body: { brief: '伪造', requestId: 'new', referenceIds: [], title: 'coffee' } });
  assert.deepEqual(requests, [{ path: '/api/studio-agent/managed-plans', body: { title: 'coffee', ...production } }]);
  assert.equal(action.actionId, 'act-1');
});

test('role-checked request uses existing API, file handles and redacts credentials', async (t) => {
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push([path, options]);
    return Response.json({ nested: { apiKey: 'hidden', enabled: true }, token: 'sensitive' });
  });
  let changed = '';
  const admin = tools('admin', 'write', { onChange: (path) => { changed = path; }, files: [new File(['x'], 'x.png')] });
  const result = await admin('create_admin_user_grant', { params: { user_id: 'user-1' }, body: { amount: 42 } });
  assert.deepEqual(result, { nested: { enabled: true } });
  assert.equal(changed, '/admin/users/{user_id}/credits');
  assert.equal(requests[0][0], '/api/admin/users/user-1/credits');
  assert.equal(requests[0][1].method, 'POST');
  assert.equal(requests[0][1].headers.Authorization, 'Bearer user-token');
  assert.equal(requests[0][1].redirect, 'error');
  await admin('upload_library_asset', { body: { image: '@file:0' } });
  assert.equal(requests[1][1].body.get('image').name, 'x.png');
  await admin('get_history_page', { params: { q: 'a&b' } });
  assert.equal(requests[2][0], '/api/agent/history?q=a%26b');
});

test('the workspace can be edited without submitting, and read-only sessions cannot edit it', async () => {
  let filled = '';
  const options = { workspace: { draft: { prompt: 'before' } }, onFillPrompt: (p) => { filled = p; return true; } };
  const read = tools('admin', 'read', options);
  const write = tools('admin', 'write', options);
  assert.equal((await read('workspace_draft')).prompt, 'before');
  await assert.rejects(read('workspace_fill_prompt', { body: { prompt: 'after' } }), /权限/);
  assert.equal(filled, '');
  const saved = await write('workspace_fill_prompt', { body: { prompt: 'after' } });
  assert.equal(saved.submitted, false);
  assert.equal(filled, 'after');
  assert.equal((await write('workspace_draft')).prompt, 'after');
});

test('large results are paged without repeating requests, revocation and failures are explicit', async (t) => {
  const controller = new AbortController();
  const mock = t.mock.method(globalThis, 'fetch', async () => Response.json({ value: 'x'.repeat(30000) + 'last' }));
  const admin = tools('admin', 'write', { signal: controller.signal });
  const result = await admin('get_users');
  assert.ok(result.resultId);
  assert.match((await admin('', { resultId: result.resultId, search: 'last' }, 'studio_result')).text, /last/);
  assert.equal(mock.mock.callCount(), 1);
  mock.mock.mockImplementation(async () => Response.json({ detail: 'forbidden' }, { status: 403 }));
  await assert.rejects(admin('get_users'), /403/);
  controller.abort();
  await assert.rejects(admin('get_users'), /abort/i);
});

test('run status reads use the refreshed credential and only the existing read-only endpoint', async (t) => {
  let token = 'first';
  const get = tools('user', 'read', { getToken: () => token });
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (url, { method, headers }) => {
    requests.push([url, method, headers.Authorization]);
    return Response.json({ status: 'generating' });
  });
  await get('get_agent_run', { params: { run_id: 'r1' } });
  token = 'refreshed';
  await get('get_agent_run', { params: { run_id: 'r1', follow_retry: true } });
  assert.deepEqual(requests, [
    ['/api/agent/runs/r1', 'GET', 'Bearer first'],
    ['/api/agent/runs/r1?follow_retry=true', 'GET', 'Bearer refreshed'],
  ]);
});

test('stalled website responses have a deadline, without repeating the original call', async (t) => {
  t.mock.timers.enable({ apis: ['setTimeout'] });
  const mock = t.mock.method(globalThis, 'fetch', (_, { signal }) => new Promise((_, reject) => {
    signal.addEventListener('abort', () => reject(signal.reason));
  }));
  const get = tools('user', 'read')('get_agent_run', { params: { run_id: 'id' } });
  const write = tools('user')('update_me', { body: { name: 'example' } });
  t.mock.timers.tick(35001);
  await assert.rejects(get, /查询超时/);
  t.mock.timers.tick(100000);
  await assert.rejects(write, /结果未知/);
  assert.equal(mock.mock.callCount(), 2);
});
