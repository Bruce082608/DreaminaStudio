import assert from 'node:assert/strict';
import test from 'node:test';
import { unzipSync, strFromU8 } from 'fflate';
import { buildHistoryItems } from './historyGroups.js';
import { createDownloadBlob, downloadHistoryItem, getHistoryDownloadFiles, getRunDownloadFiles, shareFile, toShareFile } from './historyDownloads.js';

const video = (id, fields = {}) => ({ id, idea: id, status: 'completed', finalVideoUrl: `/out/${id}.mp4`, ...fields });
const shot = (index, run, olderRuns = []) => ({ index, title: `画面${index + 1}`, run, olderRuns });
const folder = (shots) => ({ kind: 'director', title: '橘猫短片', plans: [{ shots }] });

test('archive sink streams valid ZIP chunks without retaining a final Blob',async(context)=>{
  mockFetch(context,async(url)=>new Response('bytes:'+url,{headers:{'content-type':'video/mp4'}}));
  const written=[];
  const files=getHistoryDownloadFiles(folder([shot(0,video('a')),shot(1,video('b'))]));
  const result=await createDownloadBlob(files,{archive:true,sink:{async write(chunk){written.push(chunk);}}});
  assert.equal(result,null);
  const archive=new Uint8Array(await new Blob(written).arrayBuffer());
  const entries=unzipSync(archive);
  assert.equal(Object.keys(entries).length,2);
  assert.equal(strFromU8(entries[files[0].filename]),'bytes:/out/a.mp4');
});

test('failed streaming write is surfaced rather than producing a partial successful download',async(context)=>{
  mockFetch(context,async()=>new Response('video',{headers:{'content-type':'video/mp4'}}));
  await assert.rejects(createDownloadBlob(getRunDownloadFiles(video('a')),{archive:true,sink:{async write(){throw new Error('disk full');}}}),/disk full/);
});

test('a partial response cannot pass as a complete download or ZIP entry', async (context) => {
  const files = getRunDownloadFiles(video('a'));
  let range = 'bytes 0-3/4';
  mockFetch(context, async () => new Response('clip', {
    status: 206, headers: { 'content-type': 'video/mp4', ...(range && { 'content-range': range }) },
  }));
  assert.equal(await (await createDownloadBlob(files)).text(), 'clip');
  for (range of ['bytes 0-3/24', 'bytes 4-7/8', 'bytes 0-9/10', '']) {
    await assert.rejects(createDownloadBlob(files), /文件不完整/);
    await assert.rejects(createDownloadBlob(files, { archive: true }), /文件不完整/);
  }
});

test('HTTP 200 cannot disguise partial files or structured API errors as media', async (context) => {
  const files = getRunDownloadFiles(video('a'));
  let headers;
  mockFetch(context, async () => new Response('clip', { status: 200, headers }));
  for (headers of [
    { 'content-range': 'bytes 0-3/480' },
    { 'content-range': 'bytes 1-4/5' },
    { 'content-range': 'bytes 0-3/480, bytes 0-3/4' },
    { 'content-range': 'invalid' },
    { 'content-type': 'application/problem+json; charset=utf-8' },
    { 'content-type': 'multipart/byteranges; boundary=abc' },
  ]) {
    headers['content-type'] ??= 'video/mp4';
    await assert.rejects(createDownloadBlob(files), /文件不完整|未返回媒体文件/);
    await assert.rejects(createDownloadBlob(files, { archive: true }), /文件不完整|未返回媒体文件/);
  }
  headers = { 'content-type': 'video/mp4', 'content-range': 'bytes 0-3/4' };
  assert.equal(await (await createDownloadBlob(files)).text(), 'clip');
});

test('a cancelled desktop ZIP cannot be sent to the native bridge after encoding', async (context) => {
  const controller = new AbortController();
  const previous = { window: globalThis.window, FileReader: globalThis.FileReader };
  context.after(() => Object.assign(globalThis, previous));
  const calls = [];
  globalThis.window = {
    __DREAMINA_DESKTOP__: true, location: { origin: 'http://127.0.0.1:41938' }, setTimeout, clearTimeout,
    chrome: { webview: { postMessage(raw) {
      const { id, method } = JSON.parse(raw);
      calls.push(method);
      window.__dreaminaDesktopReceive({ id, result: { saved: true } });
    } } },
  };
  globalThis.FileReader = class {
    readAsDataURL(blob) {
      assert.equal(blob.type, 'application/zip');
      controller.abort();
      this.result = 'data:application/zip;base64,UEs=';
      this.onloadend();
    }
  };
  mockFetch(context, async () => new Response('clip', { headers: { 'content-type': 'video/mp4' } }));
  const item = folder([shot(0, video('a')), shot(1, video('b'))]);
  await assert.rejects(downloadHistoryItem(item, { signal: controller.signal }), { name: 'AbortError' });
  assert.deepEqual(calls, []);
});

function mockFetch(context, implementation) {
  const original = globalThis.fetch;
  context.after(() => { globalThis.fetch = original; });
  globalThis.fetch = implementation;
}

test('single image button refreshes signatures and downloads only the selected image', async (context) => {
  const calls=[];
  const run={id:'images',status:'completed',mediaType:'image',idea:'Images',scenes:[{status:'completed',mediaUrls:['/one.png','/two.png']}]};
  mockFetch(context,async(url)=>{
    calls.push(url);
    return url.includes('/agent/runs/') ? new Response(JSON.stringify(run)) : new Response('selected',{headers:{'content-type':'image/png'}});
  });
  const oldDocument=globalThis.document,oldWindow=globalThis.window,oldCreate=URL.createObjectURL;
  let picked=false; let saved;
  globalThis.document={createElement:()=>({click(){},remove(){}}),body:{append(){}}};
  globalThis.window={showSaveFilePicker:()=>{picked=true;},setTimeout(){}};
  URL.createObjectURL=(blob)=>{saved=blob;return 'blob:selected';};
  context.after(()=>{globalThis.document=oldDocument;globalThis.window=oldWindow;URL.createObjectURL=oldCreate;});
  await downloadHistoryItem({kind:'run',run},{authToken:'token',fileIndex:1});
  assert.deepEqual(calls,['/api/agent/runs/images','/two.png']);
  assert.equal(picked,false); assert.equal(await saved.text(),'selected');
});

test('archive file writer is aborted on failed media and no incomplete file is committed',async(context)=>{
  mockFetch(context,async()=>new Response('failure',{status:503}));
  const previous=globalThis.window;let aborted=0,closed=0;
  globalThis.window={showSaveFilePicker:async()=>({createWritable:async()=>({write:async()=>{},close:async()=>{closed++;},abort:async()=>{aborted++;}})})};
  context.after(()=>{globalThis.window=previous;});
  await assert.rejects(downloadHistoryItem(folder([shot(0,video('a'))])),/HTTP 503/);
  assert.equal(aborted,1);assert.equal(closed,0);
});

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

function selectedGroup(selected = 'old') {
  const runs = [
    video('old', { idempotencyKey: 'studio-plan:film:0', createdAt: 1 }),
    video('new', { idempotencyKey: 'studio-plan:film:0:r1', createdAt: 2 }),
    video('unselected', { idempotencyKey: 'studio-plan:film:1', createdAt: 3 }),
  ];
  return { runs, plans: [{ actionId: 'film', conversationId: 'c', title: '短片', shots: [
    { index: 0, title: '收尾', videoPosition: 2, preferredRunId: selected },
    { index: 1, title: '开场', videoPosition: 1, preferredRunId: 'trial', preferredTake: video('trial') },
  ] }] };
}

test('director archive uses the approved versions in playback order without rewriting attempt history', () => {
  const { runs, plans } = selectedGroup();
  const [item] = buildHistoryItems(runs, plans);
  assert.equal(item.plans[0].shots[0].run.id, 'new');
  assert.equal(item.plans[0].shots[0].olderRuns[0].id, 'old');
  const files = getHistoryDownloadFiles(item);
  assert.deepEqual(files.map(f => f.runId), ['trial', 'old']);
  assert.deepEqual(files.map(f => f.filename), ['镜头01_开场.mp4', '镜头02_收尾.mp4']);
});

test('an unavailable or unrelated selection never silently exports a different take', () => {
  const { runs, plans } = selectedGroup('unselected');
  plans[0].shots[1].reselectTake = true;
  assert.deepEqual(getHistoryDownloadFiles(buildHistoryItems(runs, plans)[0]), []);
});

test('an adopted trial may be the only take for a new shot, including legacy image-to-video results', () => {
  const { runs, plans } = selectedGroup();
  plans[0].shots[1].preferredTake.taskType = 'image2video';
  const [item] = buildHistoryItems(runs.slice(0, 2), plans);
  assert.deepEqual(getHistoryDownloadFiles(item).map(f => f.runId), ['trial', 'old']);
  assert.deepEqual(item.runs.map(run => run.id), ['new', 'old']);
});

test('a deleted selection blocks a partial archive with instructions and no media fetches', async (context) => {
  const current = selectedGroup();
  current.plans[0].shots[0] = { index: 0, title: '收尾', videoPosition: 2, reselectTake: true };
  const calls = [];
  mockFetch(context, async url => {
    calls.push(url);
    return Response.json(current);
  });
  const item = { kind: 'director', id: 'conversation:c', summaryOnly: true, plans: [] };
  await assert.rejects(downloadHistoryItem(item, { authToken: 'test' }), /收尾.*重新选择/);
  assert.equal(calls.length, 1);
});

test('expanded director folder re-reads the picked take and signs the ZIP in one snapshot', async (context) => {
  const cached = selectedGroup('new');
  const [item] = buildHistoryItems(cached.runs, cached.plans);
  const calls = [];
  mockFetch(context, async url => {
    calls.push(url);
    if (url.includes('/agent/history/group?')) return Response.json({ ...selectedGroup(), title: '手动命名' });
    if (url.includes('/agent/runs/')) return Response.json(cached.runs.find(run => url.endsWith(run.id)));
    return new Response('bytes:' + url, { headers: { 'content-type': 'video/mp4' } });
  });
  const chunks = [];
  const originalWindow = globalThis.window;
  globalThis.window = { showSaveFilePicker: async () => ({
    createWritable: async () => ({ write(part) { chunks.push(part); }, close() {} }),
  }) };
  context.after(() => { globalThis.window = originalWindow; });
  await downloadHistoryItem(item, { authToken: 'test' });
  const files = unzipSync(new Uint8Array(await new Blob(chunks).arrayBuffer()));
  assert.deepEqual(Object.values(files).map(data => strFromU8(data)), ['bytes:/out/trial.mp4', 'bytes:/out/old.mp4']);
  assert.equal(calls.filter(url => url.includes('/agent/history/group?')).length, 1);
  assert.equal(calls.filter(url => url.includes('/agent/runs/')).length, 0);
});

test('summary folder download fetches all signed shots without per-run requests', async (context) => {
  const calls = [];
  const runs = Array.from({ length: 6 }, (_, index) => ({ ...video('shot-' + index),
    idempotencyKey: 'studio-plan:plan-full:' + index, createdAt: index + 1 }));
  mockFetch(context, async (url) => {
    calls.push(url);
    if (url.includes('/agent/history/group?')) return new Response(JSON.stringify({ runs,
      plans: [{ actionId: 'plan-full', conversationId: 'conversation-full', title: 'Full plan', shots: [] }] }));
    if (url.includes('/agent/runs/')) return new Response(JSON.stringify(runs.find((run) => url.endsWith(run.id))));
    return new Response('video', { headers: { 'content-type': 'video/mp4' } });
  });
  const originalDocument = globalThis.document;
  const originalWindow = globalThis.window;
  const originalCreate = URL.createObjectURL;
  let saved;
  globalThis.document = { createElement: () => ({ click() {}, remove() {} }), body: { append() {} } };
  globalThis.window = { setTimeout() {} };
  URL.createObjectURL = (blob) => { saved = blob; return 'blob:test'; };
  context.after(() => { globalThis.document = originalDocument; globalThis.window = originalWindow; URL.createObjectURL = originalCreate; });
  await downloadHistoryItem({ kind: 'director', id: 'conversation:conversation-full', summaryOnly: true, covers: [], plans: [] }, { authToken: 'test' });
  assert.equal(Object.keys(unzipSync(new Uint8Array(await saved.arrayBuffer()))).length, 6);
  assert.equal(calls.filter((url) => url.includes('/agent/runs/')).length, 0);
});

test('an output folder downloads every completed record with numbered, unique names', () => {
  const files = getHistoryDownloadFiles({ kind: 'folder', title: '咖啡广告', runs: [
    video('a', { idea: '同一句提示词' }),
    video('b', { idea: '同一句提示词' }),
    video('c', { status: 'failed' }),
    { id: 'd', idea: '海报', status: 'completed', mediaType: 'image',
      scenes: [{ status: 'completed', mediaUrls: ['/out/d-1.png', '/out/d-2.png'] }] },
  ] });
  assert.deepEqual(files.map((file) => file.filename), [
    '01_同一句提示词.mp4', '02_同一句提示词.mp4', '04_海报_01.png', '04_海报_02.png',
  ]);
  assert.equal(new Set(files.map((file) => file.filename)).size, files.length);
});

function mockNavigator(context, value) {
  const original = Object.getOwnPropertyDescriptor(globalThis, 'navigator');
  Object.defineProperty(globalThis, 'navigator', { value, configurable: true, writable: true });
  context.after(() => {
    if (original) Object.defineProperty(globalThis, 'navigator', original);
    else delete globalThis.navigator;
  });
}

test('share files carry a media type the share sheet can save', () => {
  assert.equal(toShareFile(new Blob(['v']), '镜头.mp4').type, 'video/mp4');
  assert.equal(toShareFile(new Blob(['i']), 'a.PNG').type, 'image/png');
  assert.equal(toShareFile(new Blob(['x'], { type: 'text/plain' }), 'notes').type, 'text/plain');
});

test('phone save hands one video to the share sheet instead of downloading it', async (context) => {
  const run = video('clip', { idea: '海边' });
  mockFetch(context, async (url) => (url.includes('/agent/runs/')
    ? new Response(JSON.stringify(run))
    : new Response('mp4-bytes', { headers: { 'content-type': 'application/octet-stream' } })));
  const shared = [];
  mockNavigator(context, { canShare: ({ files }) => files.length === 1, share: async ({ files }) => { shared.push(files[0]); } });
  const result = await downloadHistoryItem({ kind: 'run', run }, { authToken: 'token', preferShare: true });
  assert.deepEqual(result, { outcome: 'shared' });
  assert.equal(shared.length, 1);
  assert.equal(shared[0].name, '海边.mp4');
  assert.equal(shared[0].type, 'video/mp4');
  assert.equal(await shared[0].text(), 'mp4-bytes');
});

test('an expired tap returns the file so the page can ask for one more tap', async (context) => {
  const run = video('late');
  mockFetch(context, async (url) => (url.includes('/agent/runs/') ? new Response(JSON.stringify(run)) : new Response('bytes', { headers: { 'content-type': 'video/mp4' } })));
  mockNavigator(context, {
    canShare: () => true,
    share: async () => { throw new DOMException('no activation', 'NotAllowedError'); },
  });
  const result = await downloadHistoryItem({ kind: 'run', run }, { authToken: 'token', preferShare: true });
  assert.equal(result.outcome, 'needs-tap');
  assert.equal(result.file.name, 'late.mp4');

  mockNavigator(context, { share: async () => { throw new DOMException('closed', 'AbortError'); } });
  assert.equal(await shareFile(result.file), 'cancelled');
});
