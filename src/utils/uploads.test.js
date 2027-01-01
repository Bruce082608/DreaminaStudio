import assert from 'node:assert/strict';
import test from 'node:test';
import { createUploadKey, createUploadQueue, uploadMedia, validateUploadFile } from './uploads.js';

const policy = { maxFileBytes: { image: 10, video: 200, audio: 30 }, maxTotalBytes: 500 };
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

test('picking another reference gets a distinct key even when randomUUID is denied', t => {
  t.mock.method(globalThis.crypto, 'randomUUID', () => { throw new Error('restricted'); });
  assert.notEqual(createUploadKey(), createUploadKey());
});

test('upload limits respect exact boundaries, empty files and smaller total quotas', () => {
  assert.equal(validateUploadFile({ name: 'a', size: 10 }, 'image', policy), '');
  assert.match(validateUploadFile({ name: 'a', size: 11 }, 'image', policy), /大小限制/);
  assert.match(validateUploadFile({ name: 'a', size: 0 }, 'image', policy), /为空/);
  assert.match(validateUploadFile({ name: 'a', size: 10 }, 'image', { ...policy, maxTotalBytes: 5 }), /总容量/);
  assert.notEqual(createUploadKey(), createUploadKey());
});

test('shared queue admits two transfers, preserves order, cancels waiting jobs and recovers on failure', async () => {
  const queue = createUploadQueue(2);
  const releases = [];
  const starts = [];
  let running = 0;
  let peak = 0;
  const run = (index, signal) => queue.run(async () => {
    starts.push(index);
    peak = Math.max(peak, ++running);
    await new Promise((resolve) => releases.push(resolve));
    running -= 1;
    if (index === 1) throw new Error('failed transfer');
    return index;
  }, signal);
  const controller = new AbortController();
  const jobs = [run(0), run(1), run(2, controller.signal), run(3)];
  const settled = Promise.allSettled(jobs);
  await tick();
  assert.deepEqual(starts, [0, 1]);
  controller.abort();
  releases[0](); releases[1]();
  await tick();
  assert.deepEqual(starts, [0, 1, 3]);
  releases[2]();
  const results = await settled;
  assert.equal(peak, 2);
  assert.equal(results[2].reason.code, 'REQUEST_ABORTED');
  assert.equal(results[3].value, 3);
});

test('all upload entrypoints share slots and keep stable keys across partial failure and retry', async (context) => {
  const original = globalThis.fetch;
  context.after(() => { globalThis.fetch = original; });
  let active = 0;
  let peak = 0;
  const attempts = new Map();
  globalThis.fetch = async (url, options) => {
    if (url.endsWith('/agent/upload-policy')) return new Response(JSON.stringify(policy));
    const key = options.headers['Idempotency-Key'];
    attempts.set(key, (attempts.get(key) || 0) + 1);
    peak = Math.max(peak, ++active);
    await tick();
    active -= 1;
    if (key === 'second' && attempts.get(key) === 1) return new Response(JSON.stringify({ detail: 'retry manually' }), { status: 400 });
    return new Response(JSON.stringify({ id: key, mediaType: 'image' }));
  };
  const file = new File(['small'], 'a.png', { type: 'image/png' });
  const upload = (key, library = false) => uploadMedia({ file, key, library, kind: 'image', authToken: 'uploads-test' });
  const results = await Promise.allSettled([upload('first'), upload('second'), upload('third', true)]);
  assert.equal(results[0].value.id, 'first');
  assert.equal(results[1].status, 'rejected');
  assert.equal((await upload('second')).id, 'second');
  assert.deepEqual([...attempts], [['first', 1], ['second', 2], ['third', 1]]);
  assert.equal(peak, 2);
});
