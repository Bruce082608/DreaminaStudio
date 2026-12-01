import assert from 'node:assert/strict';
import test from 'node:test';
import {
  clearMediaCache,
  createBlobCache,
  loadAssetBlob,
  loadAssetThumbBlob,
  sessionIdentity,
} from './mediaCache.js';

function makeAuthToken(email, nonce) {
  const payload = Buffer.from(JSON.stringify({ email, nonce }), 'utf8').toString('base64url');
  return `${payload}.sig-${nonce}`;
}

test('LRU evicts old bytes and never retains oversized files', async () => {
  const cache = createBlobCache(10, 3); let calls = 0;
  const load = (key, size) => cache.get(key, () => { calls++; return new Blob(['x'.repeat(size)]); });
  await load('a', 4); await load('b', 4); await load('a', 4); await load('c', 4);
  assert.equal(calls, 3); assert.equal(cache.stats().bytes, 8);
  await load('b', 4); assert.equal(calls, 4);
  await load('large', 50); assert.ok(cache.stats().bytes <= 10);
});

test('pending requests deduplicate and clearing prevents late repopulation', async () => {
  const cache = createBlobCache(); let resolve;
  const pending = cache.get('a', () => new Promise((done) => { resolve = done; }));
  assert.equal(cache.get('a', () => { throw new Error('duplicated'); }), pending);
  await Promise.resolve(); cache.clear(); resolve(new Blob(['data'])); await pending;
  assert.deepEqual(cache.stats(), { bytes: 0, entries: 0 });
  await assert.rejects(cache.get('failure', () => { throw new Error('network'); }), /network/);
  assert.equal((await cache.get('failure', () => new Blob(['retry']))).size, 5);
});

test('ref-counted abort cancels loader only when all waiters abort', async () => {
  const cache = createBlobCache();
  let loaderSignal = null;
  let resolveLoader;
  const firstController = new AbortController();
  const secondController = new AbortController();
  const first = cache.get('shared', (signal) => {
    loaderSignal = signal;
    return new Promise((resolve) => { resolveLoader = resolve; });
  }, firstController.signal);
  const second = cache.get('shared', () => { throw new Error('duplicated'); }, secondController.signal);

  firstController.abort();
  await assert.rejects(first, /AbortError|已取消/);
  assert.equal(loaderSignal.aborted, false);

  resolveLoader(new Blob(['ok']));
  assert.equal((await second).size, 2);

  // Sole waiter aborting cancels the underlying loader signal.
  let soleSignal = null;
  const soleController = new AbortController();
  const sole = cache.get('sole', (signal) => {
    soleSignal = signal;
    return new Promise((_resolve, reject) => {
      signal.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')), { once: true });
    });
  }, soleController.signal);
  await Promise.resolve();
  soleController.abort();
  await assert.rejects(sole, /AbortError|已取消/);
  assert.equal(soleSignal.aborted, true);
});

test('sessionIdentity keeps cache warm across token refresh for the same user and clears across users', async (context) => {
  const originalFetch = globalThis.fetch;
  context.after(() => {
    globalThis.fetch = originalFetch;
    clearMediaCache();
  });
  clearMediaCache();

  const token1 = makeAuthToken('Alice@Example.com', '1');
  const token2 = makeAuthToken('alice@example.com', '2');
  const otherToken = makeAuthToken('bob@example.com', '3');
  assert.equal(sessionIdentity(token1), sessionIdentity(token2));
  assert.notEqual(sessionIdentity(token1), sessionIdentity(otherToken));

  let fetches = 0;
  globalThis.fetch = async () => {
    fetches += 1;
    return new Response(new Blob(['img'], { type: 'image/png' }), {
      status: 200,
      headers: { 'Content-Type': 'image/png' },
    });
  };

  await loadAssetBlob('asset-1', token1);
  await loadAssetBlob('asset-1', token2);
  assert.equal(fetches, 1);

  await loadAssetBlob('asset-1', otherToken);
  assert.equal(fetches, 2);
});

test('loadAssetThumbBlob prefers server thumbnail and falls back to original when unavailable', async (context) => {
  const originalFetch = globalThis.fetch;
  context.after(() => {
    globalThis.fetch = originalFetch;
    clearMediaCache();
  });
  clearMediaCache();

  const token = makeAuthToken('thumb@example.com', '1');
  const seen = [];
  globalThis.fetch = async (url) => {
    seen.push(String(url));
    if (String(url).endsWith('/asset-fast/thumb')) {
      return new Response(new Blob(['webp-thumb'], { type: 'image/webp' }), {
        status: 200,
        headers: { 'Content-Type': 'image/webp' },
      });
    }
    if (String(url).endsWith('/asset-fallback/thumb')) {
      return new Response(JSON.stringify({ detail: 'missing' }), {
        status: 404,
        headers: { 'Content-Type': 'application/json' },
      });
    }
    return new Response(new Blob(['full-original'], { type: 'image/png' }), {
      status: 200,
      headers: { 'Content-Type': 'image/png' },
    });
  };

  const fast = await loadAssetThumbBlob('asset-fast', token);
  assert.equal(await fast.text(), 'webp-thumb');
  assert.deepEqual(seen, ['/api/agent/uploads/asset-fast/thumb']);

  seen.length = 0;
  const fallback = await loadAssetThumbBlob('asset-fallback', token);
  assert.equal(await fallback.text(), 'full-original');
  assert.deepEqual(seen, [
    '/api/agent/uploads/asset-fallback/thumb',
    '/api/agent/uploads/asset-fallback',
  ]);
});

test('a synchronous re-request after aborting the sole waiter starts a fresh load instead of reusing the aborted entry', async () => {
  const cache = createBlobCache(1024, 8);
  let calls = 0;
  const loader = (signal) => new Promise((resolve, reject) => {
    calls += 1;
    if (signal.aborted) {
      reject(new DOMException('aborted', 'AbortError'));
      return;
    }
    const timer = setTimeout(() => resolve(new Blob([`ok-${calls}`])), 10);
    signal.addEventListener('abort', () => {
      clearTimeout(timer);
      reject(new DOMException('aborted', 'AbortError'));
    }, { once: true });
  });

  const c1 = new AbortController();
  const first = cache.get('k1', loader, c1.signal);
  c1.abort();

  // Immediately re-request on the same tick (e.g. StrictMode double-effect or remount).
  const c2 = new AbortController();
  const second = cache.get('k1', loader, c2.signal);

  await assert.rejects(first, { name: 'AbortError' });
  const blob = await second;
  assert.equal(await blob.text(), 'ok-2');
  assert.equal(calls, 2);
});
