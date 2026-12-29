// Launched by workspace_e2e.py against two loopback listeners and a disposable profile.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { chromium, expect } from '@playwright/test';

const [origin, serverUrl, routeId, mailbox, receipt] = process.argv.slice(2);
for (const value of [origin, serverUrl]) assert.equal(new URL(value).hostname, '127.0.0.1');
const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined });
const context = await browser.newContext({ reducedMotion: 'reduce', serviceWorkers: 'block' });
const errors = [], posts = [], turns = [];
let directed;
async function openPage() {
  const tab = await context.newPage();
  tab.setDefaultTimeout(10000);
  tab.on('pageerror', error => errors.push(error.message));
  tab.on('response', response => {
    const path = new URL(response.url()).pathname;
    if (response.status() >= 400 && path.startsWith('/api/')) console.warn('API', response.status(), path);
  });
  return tab;
}
let page = await openPage();
await context.route('**/*', async route => {
  const request = route.request();
  const url = new URL(request.url());
  if (url.origin !== origin) return route.abort('blockedbyclient');
  if (url.pathname === '/api/studio-agent/chat' && request.method() === 'POST') {
    const response = await route.fetch({ maxRedirects: 0 });
    const wire = request.postDataJSON();
    const sse = await response.text();
    assert.equal(response.status(), 200, sse);
    const events = sse.split(/\r?\n/).filter(line => line.startsWith('data: {')).map(line => JSON.parse(line.slice(6)));
    const output = events.find(event => event.type === 'tool-output-available')?.output;
    assert.ok(wire.messageId && wire.messageId === wire.messages[0].id);
    assert.equal(wire.executionMode, 'auto');
    turns.push(wire);
    if (turns.length === 1) {
      assert.ok(output?.id, JSON.stringify(events));
      directed = output.id;
      // The model and scheduler have accepted the order. Lose the entire SSE response.
      return route.abort('connectionreset');
    }
    if (turns.length === 2) {
      assert.equal(wire.id, turns[0].id);
      assert.equal(wire.messageId, turns[0].messageId);
      assert.deepEqual(wire.messages[0].metadata.referenceIds, turns[0].messages[0].metadata.referenceIds);
      assert.ok(sse.includes(directed), sse);
    } else {
      assert.equal(turns.length, 3);
      assert.notEqual(wire.messageId, turns[0].messageId);
      assert.ok(output?.error && !output?.actionId, JSON.stringify(events));
    }
    return route.fulfill({ response });
  }
  if (url.pathname === '/api/agent/runs' && request.method() === 'POST') {
    const response = await route.fetch({ maxRedirects: 0 });
    if (!response.ok()) throw new Error('Generation request failed ' + response.status() + ' ' + await response.text());
    posts.push({ id: (await response.json()).id, key: request.headers()['idempotency-key'] });
    // Lose every automatic reply after FastAPI committed, then retry from a new tab.
    if (posts.length <= 3) return route.abort('connectionreset');
    return route.fulfill({ response });
  }
  return route.continue();
});
await context.addInitScript(({ serverUrl, routeId }) => {
  const info = { platform: 'windows', versionName: '1.1.0', versionCode: 2, webVersion: 0,
    serverUrl, apiPrefix: '', routeId, autoCheckUpdates: false };
  window.__DREAMINA_DESKTOP__ = true;
  window.__DREAMINA_DESKTOP_INFO__ = info;
  window.chrome = { webview: { postMessage: raw => {
    const { id } = JSON.parse(raw);
    queueMicrotask(() => window.__dreaminaDesktopReceive({ id, result: info }));
  } } };
}, { serverUrl, routeId });

try {
  await page.goto(origin + '/#/login');
  await page.getByRole('button', { name: '注册新账号' }).click();
  await page.getByPlaceholder('输入你的创作者名称').fill('本地测试创作者');
  await page.locator('.dt-auth input[type="email"]').fill('offline-creator@example.test');
  const sent = page.waitForResponse(r => r.url().endsWith('/api/auth/register/code'));
  await page.locator('.dt-auth-code-btn').click();
  assert.equal((await sent).status(), 200);
  await page.locator('.dt-auth-code-row input').fill(readFileSync(mailbox, 'ascii'));
  for (const input of await page.locator('.dt-auth input[type="password"]').all()) await input.fill('Demo-password-42');
  await page.locator('.dt-auth-submit').click();
  const prompt = page.locator('.single-composer textarea').first();
  await expect(prompt).toBeEnabled({ timeout: 10000 });
  const skip = page.getByRole('button', { name: '跳过', exact: true });
  await skip.click({ timeout: 1800 }).catch(() => {});
  const idea = '灰蓝海面的缓慢推镜，三盏浮标灯次第亮起。';
  await prompt.fill(idea);
  await page.getByRole('button', { name: '生成', exact: true }).click();
  await expect(page.locator('.single-api-message')).toContainText(/网络|重试/, { timeout: 12000 });
  assert.equal(posts.length, 3);
  await page.close();
  page = await openPage();
  await page.goto(origin + '/#/create');
  await expect(page.locator('.single-composer textarea').first()).toHaveValue(idea);
  await page.locator('.single-submit-button').click();
  await expect.poll(() => posts.length, { timeout: 12000 }).toBe(4);
  for (const post of posts) assert.deepEqual(post, posts[0]);
  assert.ok(posts[0].key && posts[0].id);
  const id = posts[0].id;
  const readStatus = (runId = id) => page.evaluate(async ({ id, routeId }) => {
    const session = JSON.parse(localStorage.getItem('dreamina_studio_session_auth'));
    const response = await fetch('/api/agent/runs/' + id, {
      headers: { Authorization: 'Bearer ' + session.token, 'X-Dreamina-Route': routeId },
    });
    return response.json();
  }, { id: runId, routeId });
  await expect.poll(async () => (await readStatus()).status, { timeout: 10000 }).toBe('completed');
  const result = await readStatus();
  const media = new URL(result.finalVideoUrl, origin);
  assert.equal(media.origin, origin);
  assert.ok(media.searchParams.get('signature'));
  const playback = await context.request.get(media.href, { headers: { Range: 'bytes=0-31' }, maxRedirects: 0 });
  assert.equal(playback.status(), 206);
  assert.equal((await playback.body()).length, 32);
  const history = page.waitForResponse(r => new URL(r.url()).pathname === '/api/agent/history');
  await page.reload();
  const saved = await history;
  assert.equal(saved.status(), 200);
  assert.ok(JSON.stringify(await saved.json()).includes(id));
  assert.equal(posts.length, 4);

  const openDirector = async () => {
    const button = page.locator('.dt-mode-switch-btn[title^="导演模式"]');
    await button.click();
    const composer = page.locator('.agent-composer');
    const input = composer.getByLabel('给 AI 导演发消息');
    await expect(input).toBeEnabled({ timeout: 10000 });
    return { composer, input, send: composer.getByRole('button', { name: '发送', exact: true }) };
  };
  const brief = '请用这两张图生成一条五秒的咖啡广告视频';
  const first = await openDirector();
  await first.input.fill(brief);
  await first.composer.locator('input[type=file]').setInputFiles(['cup.png', 'room.png'].map(file => join(dirname(mailbox), file)));
  await expect(first.send).toBeEnabled();
  await first.send.click();
  await expect(page.locator('.agent-error')).toBeVisible({ timeout: 10000 });
  assert.ok(directed);
  await page.close();
  page = await openPage();
  await page.goto(origin + '/#/create');
  const retry = await openDirector();
  await expect(retry.input).toHaveValue(brief);
  await retry.send.click();
  await expect(page.locator('.agent-message-list')).toContainText(directed);
  await expect(retry.input).toHaveValue('');
  await expect.poll(async () => (await readStatus(directed)).status, { timeout: 10000 }).toBe('completed');
  await retry.input.fill('谢谢，我知道了。');
  await retry.send.click();
  await expect(page.locator('.agent-message-list')).toContainText('已核对任务记录。');
  assert.equal((await readStatus(directed)).status, 'completed');
  assert.equal(turns.length, 3);
  assert.deepEqual(errors, []);
  writeFileSync(receipt, JSON.stringify({ id, posts: posts.length, playback: playback.status(), history: saved.status(),
    directed, chatRequests: turns.length, refs: turns[0].messages[0].metadata.referenceIds.length }));
} catch (error) {
  console.error('Page state', await page.locator('body').innerText().then(s => s.slice(0, 850)), 'errors', errors);
  throw error;
} finally {
  await browser.close();
}
