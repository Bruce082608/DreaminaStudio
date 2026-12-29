import assert from 'node:assert/strict';
import { test } from 'node:test';
import { pendingSubmission } from './pendingSubmission.js';

test('pending keys isolate servers, owners, prompts and ordered references without storing draft contents', async () => {
  const entries = new Map();
  globalThis.window = { sessionStorage: {
    getItem: key => entries.get(key),
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key),
  } };
  try {
    const draft = { idea: 'private-idea', imageIds: ['red', 'blue'], imageNames: ['alice.png', 'bob.png'] };
    const request = (server, user, options = draft) => pendingSubmission(server, user, ['create', options]);
    const first = await request('/api', 'alice');
    assert.equal(first.canRestore, true);
    assert.equal((await request('/api', 'alice')).key, first.key);
    assert.notEqual((await request('/api', 'bob')).key, first.key);
    assert.notEqual((await request('/v2', 'alice')).key, first.key);
    assert.notEqual((await request('/api', 'alice', { ...draft, idea: 'edited' })).key, first.key);
    assert.notEqual((await request('/api', 'alice', { ...draft, imageIds: ['blue', 'red'] })).key, first.key);
    assert.doesNotMatch(JSON.stringify([...entries]), /private-idea|alice|bob|\.png|edited/);
    for (const invalid of [null, {}, { id: ' ' }, { id: 'run', userId: 'bob' }]) {
      assert.throws(() => first.acknowledge(invalid), /任务编号/);
      assert.equal((await request('/api', 'alice')).key, first.key);
    }
    first.acknowledge({ id: 'accepted', userId: 'alice' });
    const second = await request('/api', 'alice');
    assert.notEqual(second.key, first.key);
    first.acknowledge({ id: 'accepted', userId: 'alice' });
    assert.equal((await request('/api', 'alice')).key, second.key);
    const error = (status, flag) => ({ status, headers: new Headers({ 'X-Dreamina-Retired-Key': flag }) });
    for (const invalid of [{}, { status: 409 }, error(500, '1'), error(409, '0'), error(409, 'true'), error(409, '1,1')]) {
      assert.equal(second.retire(invalid), false);
      assert.equal((await request('/api', 'alice')).key, second.key);
    }
    assert.equal(first.retire(error(409, '1')), true);
    assert.equal((await request('/api', 'alice')).key, second.key);
    assert.equal(second.retire(error(409, '1')), true);
    assert.notEqual((await request('/api', 'alice')).key, second.key);
  } finally {
    delete globalThis.window;
  }
});
