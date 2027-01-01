import assert from 'node:assert/strict';
import { test } from 'node:test';
import { saveNativeMedia } from './nativeBridge.js';
import { backendFetch, beginServerChange, bindDesktopSession, resumeIfUnchanged } from './desktopSession';
import { readStoredAuth, writeStoredAuth } from './session';
import { pendingSubmission } from './pendingSubmission.js';
import { browserKey, saveBrowserKey } from './localAgent.js';
import { readDesktopTaskPrefs, writeDesktopTaskPrefs } from './desktopTaskPrefs.js';
import { createDownloadBlob } from './historyDownloads.js';

test('desktop downloads pass a login token only to media on the local API proxy', async (t) => {
  const previous = globalThis.window;
  t.after(() => { globalThis.window = previous; });
  const calls = [];
  globalThis.window = {
    __DREAMINA_DESKTOP__: true, location: { origin: 'http://127.0.0.1:41938' },
    setTimeout, clearTimeout,
    chrome: { webview: { postMessage(raw) {
      const { id, method, params } = JSON.parse(raw);
      assert.equal(method, 'file:saveMedia');
      calls.push(params);
      window.__dreaminaDesktopReceive({ id, result: { saved: true } });
    } } },
  };
  for (const url of ['/api/outputs/clip.mp4', 'https://media.example/demo.mp4', 'http://127.0.0.1:41939/api/outputs/x']) {
    await saveNativeMedia({ url, filename: 'clip.mp4', authToken: 'synthetic-token' });
  }
  assert.deepEqual(calls.map(call => call.authToken || ''), ['synthetic-token', '', '']);
});

test('a desktop endpoint binds storage and stops traffic until the host confirms an unchanged route', async (t) => {
  const oldWindow = globalThis.window;
  const oldFetch = globalThis.fetch;
  t.after(() => { globalThis.window = oldWindow; globalThis.fetch = oldFetch; });
  const storage = (entries = new Map()) => ({
    getItem: key => entries.get(key) ?? null,
    setItem: (key, value) => entries.set(key, value),
    removeItem: key => entries.delete(key),
  });
  globalThis.window = { localStorage: storage(), sessionStorage: storage(), location: { origin: 'http://127.0.0.1:41938' } };
  const requests = [];
  globalThis.fetch = async (_, init) => requests.push(init.headers.get('X-Dreamina-Route'));
  const config = { serverUrl: 'http://127.0.0.1:8100', apiPrefix: '/api', routeId: 'route-a' };
  const auth = { token: 'synthetic-token', user: { id: 'shared', role: 'user' } };
  writeStoredAuth(auth);
  bindDesktopSession(config);
  assert.equal(readStoredAuth(), null, 'previous unbound credentials require login');
  writeStoredAuth(auth);
  const attempt = () => pendingSubmission('/api', 'shared', ['create', { idea: 'sample' }]);
  const first = await attempt();
  saveBrowserKey('shared', 'bridge', 'test-key');
  writeDesktopTaskPrefs('shared', { titles: { sharedRun: '服务A的私有标题' } });
  beginServerChange();
  await assert.rejects(backendFetch('/api/me'), { status: 409 });
  assert.equal(resumeIfUnchanged(config), true);
  await backendFetch('/api/me');
  beginServerChange();
  assert.equal(resumeIfUnchanged(null), false);
  assert.equal(resumeIfUnchanged({ ...config, routeId: 'route-b' }), false);
  await assert.rejects(backendFetch('/api/me'), { status: 409 });
  assert.deepEqual(requests, ['route-a']);
  bindDesktopSession({ ...config, apiPrefix: '', routeId: 'route-b' });
  assert.equal(readStoredAuth(), null);
  assert.equal(browserKey('shared', 'bridge'), '');
  assert.deepEqual(readDesktopTaskPrefs('shared').titles, {});
  assert.notEqual((await attempt()).key, first.key);
  bindDesktopSession({ ...config, routeId: 'after-restart' });
  assert.equal(readStoredAuth().token, auth.token);
  assert.equal(browserKey('shared', 'bridge'), 'test-key');
  assert.equal(readDesktopTaskPrefs('shared').titles.sharedRun, '服务A的私有标题');
  assert.equal((await attempt()).key, first.key);
});

test('backend requests never use a cached answer such as an old permanent redirect', async (t) => {
  const [oldFetch, oldWindow] = [globalThis.fetch, globalThis.window];
  t.after(() => { globalThis.fetch = oldFetch; globalThis.window = oldWindow; });
  globalThis.window = { location: { origin: 'http://127.0.0.1:41938' } };
  const modes = [];
  globalThis.fetch = async (_, init) => modes.push(init.cache);
  await backendFetch('/api/billing/me');
  await backendFetch('/api/agent/runs', { method: 'POST' });
  assert.deepEqual(modes, ['no-store', 'no-store']);
});

test('late desktop ZIP downloads must not send signed paths to the next server', async (t) => {
  const oldWindow = globalThis.window;
  const oldFetch = globalThis.fetch;
  t.after(() => { globalThis.window = oldWindow; globalThis.fetch = oldFetch; });
  globalThis.window = { location: { origin: 'http://127.0.0.1:41938' } };
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push([url, init.headers?.get('X-Dreamina-Route')]);
    return new Response('bytes', { headers: { 'Content-Type': 'video/mp4' } });
  };
  bindDesktopSession({ serverUrl: 'http://127.0.0.1:8100', apiPrefix: '/api', routeId: 'route-a' });
  const local = '/api/outputs/clip.mp4?signature=mock';
  const external = 'https://media.example/other.mp4';
  const items = [local, external].map((url, index) => ({ url, filename: index + '.mp4' }));
  await createDownloadBlob(items, { archive: true });
  assert.deepEqual(requests, [[local, 'route-a'], [external, undefined]]);
  beginServerChange();
  await assert.rejects(createDownloadBlob(items, { archive: true }), /切换/);
  assert.equal(requests.length, 2);
});
