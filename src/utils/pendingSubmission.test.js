import assert from 'node:assert/strict';
import { test } from 'node:test';
import { IDBFactory } from 'fake-indexeddb';
import { pendingSubmission } from './pendingSubmission.js';

function sessionStore(entries = new Map()) {
  return {
    getItem: key => entries.get(key),
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key),
  };
}

test('director turns share a key only for identical unresolved intent on one service, owner and conversation', async () => {
  const entries = new Map();
  globalThis.window = { sessionStorage: sessionStore(entries), indexedDB: new IDBFactory() };
  try {
    const claim = (server = '/api', user = 'alice', conversation = 'conv1', refs = ['first', 'last'], mode = 'confirm') =>
      pendingSubmission(server, user, ['director-chat', conversation, 'private intent', refs, { executionMode: mode }]);
    const first = await claim();
    const late = await claim();
    assert.equal(late.key, first.key);
    assert.notEqual((await claim('/other')).key, first.key);
    assert.notEqual((await claim('/api', 'bob')).key, first.key);
    assert.notEqual((await claim('/api', 'alice', 'conv2')).key, first.key);
    assert.notEqual((await claim('/api', 'alice', 'conv1', ['last', 'first'])).key, first.key);
    assert.notEqual((await claim('/api', 'alice', 'conv1', undefined, 'auto')).key, first.key);
    assert.doesNotMatch(JSON.stringify([...entries]), /alice|conv1|first|last|private intent/);
    await first.finishTurn();
    const next = await claim();
    assert.notEqual(next.key, first.key);
    await late.finishTurn();
    assert.equal((await claim()).key, next.key);
  } finally {
    delete globalThis.window;
  }
});

test('pending keys isolate servers, owners, prompts and ordered references without storing draft contents', async () => {
  const entries = new Map();
  globalThis.window = { sessionStorage: sessionStore(entries) };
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

test('concurrent claims and late acknowledgements are atomic across independent sessions', async () => {
  const indexedDB = new IDBFactory();
  const request = (user = 'private-owner', idea = 'private-idea', server = '/private-api') =>
    pendingSubmission(server, user, ['create', { idea, imageNames: ['alice.png'] }]);
  // A browser can deny sessionStorage and still provide IndexedDB.
  globalThis.window = { indexedDB };
  try {
    const claims = await Promise.all(Array.from({ length: 12 }, () => request()));
    const [first, late, retired] = claims;
    assert.equal(new Set(claims.map(value => value.key)).size, 1);
    const [[slot], [stored]] = await new Promise((resolve, reject) => {
      const open = indexedDB.open('dreamina-pending-submissions');
      open.onerror = () => reject(open.error);
      open.onsuccess = () => {
        const tx = open.result.transaction('attempts');
        const store = tx.objectStore('attempts');
        const keys = store.getAllKeys();
        const values = store.getAll();
        tx.oncomplete = () => resolve([keys.result, values.result]);
        open.result.close();
      };
    });
    assert.match(slot, /^dreamina-pending-v1:[a-f0-9]{64}$/);
    assert.equal(stored, first.key);
    assert.doesNotMatch(JSON.stringify([slot, stored]), /private|alice|png/);
    globalThis.window = { indexedDB, sessionStorage: sessionStore() };
    assert.notEqual((await request('other-owner')).key, first.key);
    assert.notEqual((await request(undefined, 'other-idea')).key, first.key);
    assert.notEqual((await request(undefined, undefined, '/other-api')).key, first.key);
    assert.throws(() => first.acknowledge({ id: 'run', userId: 'other-owner' }), /任务编号/);
    assert.equal(first.retire({ status: 409, requiredCredits: 12 }), false);
    assert.equal((await request()).key, first.key);
    await first.acknowledge({ id: 'accepted' });
    const next = await request();
    assert.notEqual(next.key, first.key);
    await late.acknowledge({ id: 'accepted' });
    const deleted = { status: 409, headers: new Headers({ 'X-Dreamina-Retired-Key': '1' }) };
    assert.equal(retired.retire(deleted), true);
    assert.equal((await request()).key, next.key);
    assert.equal(next.retire(deleted), true);
    assert.notEqual((await request()).key, next.key);
  } finally {
    delete globalThis.window;
  }
});

test('an outstanding v1 tab key migrates to durable storage before the tab closes', async () => {
  const entries = new Map();
  const request = () => pendingSubmission('/api', 'owner', ['follow-up', 'run', { kind: 'finalize' }]);
  globalThis.window = { sessionStorage: sessionStore(entries) };
  try {
    const first = await request();
    assert.equal(entries.size, 1);
    const indexedDB = new IDBFactory();
    window.indexedDB = indexedDB;
    assert.equal((await request()).key, first.key);
    globalThis.window = { indexedDB, sessionStorage: sessionStore() };
    const reopened = await request();
    assert.equal(reopened.key, first.key);
    await reopened.acknowledge({ id: 'accepted' });
    globalThis.window = { indexedDB, sessionStorage: sessionStore(entries) };
    assert.notEqual((await request()).key, first.key);
  } finally {
    delete globalThis.window;
  }
});

test('a temporary IndexedDB failure after a reload still recovers the tab key', async () => {
  const request = () => pendingSubmission('/api', 'owner', ['create', { idea: 'keep my pending charge' }]);
  const indexedDB = new IDBFactory();
  const entries = new Map();
  globalThis.window = { indexedDB, sessionStorage: sessionStore(entries) };
  try {
    const first = await request();
    window.indexedDB = { open() { throw new Error('temporarily unavailable'); } };
    const retry = await request();
    assert.equal(retry.key, first.key);
    assert.equal(retry.canRestore, true);
    assert.equal(retry.limitedStorage, true);
    assert.doesNotMatch(JSON.stringify([...entries]), /keep my|owner|api/);
    window.indexedDB = indexedDB;
    await retry.acknowledge({ id: 'run' });
    const next = await request();
    assert.notEqual(next.key, first.key);
    await first.acknowledge({ id: 'run' });
    assert.equal((await request()).key, next.key);
    window.indexedDB = undefined;
    assert.equal((await request()).key, next.key);
  } finally {
    delete globalThis.window;
  }
});

test('unavailable crypto still permits an in-memory retry without persisting the prompt', async t => {
  const entries = new Map();
  globalThis.window = { sessionStorage: sessionStore(entries) };
  t.mock.method(globalThis.crypto, 'randomUUID', () => { throw new Error('restricted'); });
  t.mock.method(globalThis.crypto.subtle, 'digest', async () => { throw new Error('restricted'); });
  try {
    const request = previous => pendingSubmission('/api', 'owner', ['create', { idea: 'private' }], previous);
    const first = await request();
    assert.equal(first.canRestore, false);
    assert.ok(first.key);
    assert.equal((await request(first)).key, first.key);
    assert.equal(entries.size, 0);
    await first.acknowledge({ id: 'run' });
    assert.notEqual((await request(first)).key, first.key);
  } finally {
    delete globalThis.window;
  }
});
