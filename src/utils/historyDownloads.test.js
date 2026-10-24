import assert from 'node:assert/strict';
import test from 'node:test';
import { unzipSync, strFromU8 } from 'fflate';
import { createDownloadBlob, downloadHistoryItem, getHistoryDownloadFiles, getRunDownloadFiles } from './historyDownloads.js';

const video = (id, fields = {}) => ({ id, idea: id, status: 'completed', finalVideoUrl: `/out/${id}.mp4`, ...fields });
const shot = (index, run, olderRuns = []) => ({ index, title: `画面${index + 1}`, run, olderRuns });
const folder = (shots) => ({ kind: 'director', title: '橘猫短片', plans: [{ shots }] });

function mockFetch(context, implementation) {
  const original = globalThis.fetch;
  context.after(() => { globalThis.fetch = original; });
  globalThis.fetch = implementation;
}

test('video downloads prefer the final result and exclude pending or failed runs', () => {
  const run = video('clip', { idea: '../猫:追逐/夜景', scenes: [{ status: 'completed', mediaUrls: ['/scene.mp4'] }] });
  assert.deepEqual(getRunDownloadFiles(run), [{ url: '/out/clip.mp4', runId: 'clip', filename: '_猫_追逐_夜景.mp4' }]);
  for (const status of ['queued', 'generating', 'failed']) {
    assert.deepEqual(getRunDownloadFiles({ ...run, status }), []);
  }
  assert.deepEqual(getRunDownloadFiles(video('empty', { finalVideoUrl: null })), []);
});

test('legacy scene videos and multiple images are downloadable without duplicate URLs', () => {
  assert.equal(getRunDownloadFiles(video('legacy', { finalVideoUrl: null, scenes: [{ status: 'completed', videoUrl: '/legacy.webm' }] }))[0].filename, 'legacy.webm');
  const images = video('images', { taskType: 'text2image', finalVideoUrl: '/a.jpg', scenes: [{ status: 'completed', mediaUrls: ['/a.jpg', '/b.webp', '/a.jpg'] }] });
  assert.deepEqual(getRunDownloadFiles(images).map((file) => file.filename), ['images_01.jpg', 'images_02.webp']);
});

test('folder downloads include one success per shot in plan order and skip images and failures', () => {
  const item = folder([
    shot(0, video('first')),
    shot(1, video('retry-failed', { status: 'failed' }), [video('old-success')]),
    shot(2, video('pending', { status: 'generating' })),
    shot(3, video('image', { mediaType: 'image' })),
  ]);
  item.plans.push({ shots: [shot(0, video('ending'))] });
  const files = getHistoryDownloadFiles(item);
  assert.deepEqual(files.map((file) => file.runId), ['first', 'old-success', 'ending']);
  assert.deepEqual(files.map((file) => file.filename), ['方案01_镜头01_画面1.mp4', '方案01_镜头02_画面2.mp4', '方案02_镜头01_画面1.mp4']);
  assert.equal(new Set(files.map((file) => file.filename)).size, 3);
});

test('single download preserves original bytes without ZIP wrapping', async (context) => {
  mockFetch(context, async () => new Response('video bytes', { headers: { 'content-type': 'video/mp4' } }));
  const progress = [];
  const blob = await createDownloadBlob(getRunDownloadFiles(video('clip')), { onProgress: (...args) => progress.push(args) });
  assert.equal(await blob.text(), 'video bytes');
  assert.equal(blob.type, 'video/mp4');
  assert.deepEqual(progress, [[1, 1]]);
});

test('batch download creates a readable ZIP with Chinese names and exact bytes', async (context) => {
  const files = getHistoryDownloadFiles(folder([shot(0, video('a')), shot(1, video('b'))]));
  mockFetch(context, async (url) => new Response(`video:${url}`, { headers: { 'content-type': 'video/mp4' } }));
  const progress = [];
  const blob = await createDownloadBlob(files, { archive: true, onProgress: (...args) => progress.push(args) });
  const entries = unzipSync(new Uint8Array(await blob.arrayBuffer()));
  assert.equal(blob.type, 'application/zip');
  assert.deepEqual(Object.keys(entries), files.map((file) => file.filename));
  for (const file of files) assert.equal(strFromU8(entries[file.filename]), `video:${file.url}`);
  assert.deepEqual(progress, [[1, 2], [2, 2]]);
});

test('a folder with one completed video still downloads a ZIP', async (context) => {
  mockFetch(context, async () => new Response('only video', { headers: { 'content-type': 'video/mp4' } }));
  const blob = await createDownloadBlob(getHistoryDownloadFiles(folder([shot(0, video('a'))])), { archive: true });
  assert.equal(Object.keys(unzipSync(new Uint8Array(await blob.arrayBuffer()))).length, 1);
});

test('downloads reject empty lists, expired links and invalid media payloads', async (context) => {
  await assert.rejects(createDownloadBlob([]), /暂无可下载/);
  mockFetch(context, async () => new Response('', { status: 403 }));
  await assert.rejects(createDownloadBlob(getRunDownloadFiles(video('a'))), /已过期/);
  globalThis.fetch = async () => new Response('<html>error</html>', { headers: { 'content-type': 'text/html' } });
  await assert.rejects(createDownloadBlob(getRunDownloadFiles(video('a'))), /未返回媒体/);
  globalThis.fetch = async () => new Response(new Uint8Array());
  await assert.rejects(createDownloadBlob(getRunDownloadFiles(video('a'))), /文件为空/);
});

test('a failed file aborts the archive instead of silently saving a partial batch', async (context) => {
  mockFetch(context, async (url) => url.includes('b.mp4') ? new Response('', { status: 404 }) : new Response('ok', { headers: { 'content-type': 'video/mp4' } }));
  const files = getHistoryDownloadFiles(folder([shot(0, video('a')), shot(1, video('b'))]));
  await assert.rejects(createDownloadBlob(files, { archive: true }), /HTTP 404/);
});

test('a network failure and abort are propagated for retry or cancellation', async (context) => {
  mockFetch(context, async (_url, options) => {
    if (options.signal?.aborted) throw new DOMException('aborted', 'AbortError');
    throw new TypeError('Failed to fetch');
  });
  const files = getRunDownloadFiles(video('a'));
  await assert.rejects(createDownloadBlob(files), /Failed to fetch/);
  const controller = new AbortController();
  controller.abort();
  await assert.rejects(createDownloadBlob(files, { signal: controller.signal }), { name: 'AbortError' });
});

test('download refreshes signed URLs with auth and saves media without sending auth to the media host', async (context) => {
  const originals = { document: globalThis.document, window: globalThis.window, create: URL.createObjectURL, revoke: URL.revokeObjectURL };
  context.after(() => {
    globalThis.document = originals.document;
    globalThis.window = originals.window;
    URL.createObjectURL = originals.create;
    URL.revokeObjectURL = originals.revoke;
  });
  const calls = [];
  let clicked = false;
  let removed = false;
  let savedBlob;
  const anchor = { click() { clicked = true; }, remove() { removed = true; } };
  globalThis.document = { body: { append() {} }, createElement: () => anchor };
  globalThis.window = { setTimeout(callback) { callback(); } };
  URL.createObjectURL = (blob) => { savedBlob = blob; return 'blob:download'; };
  URL.revokeObjectURL = () => {};
  mockFetch(context, async (url, options) => {
    calls.push({ url, options });
    if (url === '/api/agent/runs/a') {
      return new Response(JSON.stringify(video('a', { finalVideoUrl: 'https://media.example/fresh.mp4?signature=new' })), { headers: { 'content-type': 'application/json' } });
    }
    return new Response('fresh video bytes', { headers: { 'content-type': 'video/mp4' } });
  });
  await downloadHistoryItem({ kind: 'run', run: video('a') }, { authToken: 'private-token' });
  assert.equal(calls[0].options.headers.Authorization, 'Bearer private-token');
  assert.equal(calls[1].url, 'https://media.example/fresh.mp4?signature=new');
  assert.equal(calls[1].options.headers, undefined);
  assert.equal(await savedBlob.text(), 'fresh video bytes');
  assert.equal(anchor.download, 'a.mp4');
  assert.equal(clicked && removed, true);
});
