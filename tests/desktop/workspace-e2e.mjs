// Launched by workspace_e2e.py against two loopback listeners and a disposable profile.
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { chromium, expect } from '@playwright/test';
import { unzipSync } from 'fflate';

const [origin, serverUrl, routeId, mailbox, receipt] = process.argv.slice(2);
for (const value of [origin, serverUrl]) assert.equal(new URL(value).hostname, '127.0.0.1');
const launch = () => chromium.launch({ executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined });
const browser = await launch();
const context = await browser.newContext({ reducedMotion: 'reduce', serviceWorkers: 'block' });
const errors = [], posts = [], turns = [];
let directed, proposal, peerBrowser, peer;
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
    assert.equal(wire.executionMode, turns.length < 3 ? 'auto' : 'confirm');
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
    } else if (turns.length === 3) {
      assert.notEqual(wire.messageId, turns[0].messageId);
      assert.ok(output?.error && !output?.actionId, JSON.stringify(events));
    } else {
      assert.equal(turns.length, 4);
      assert.ok(output?.actionId && !output.autoExecuted, JSON.stringify(events));
      proposal = output;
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
const installBridge = ctx => ctx.addInitScript(({ serverUrl, routeId }) => {
  const info = { platform: 'windows', versionName: '1.1.0', versionCode: 2, webVersion: 0,
    serverUrl, apiPrefix: '', routeId, autoCheckUpdates: false };
  window.__DREAMINA_DESKTOP__ = true;
  window.__DREAMINA_DESKTOP_INFO__ = info;
  window.chrome = { webview: { postMessage: raw => {
    const { id, method, params } = JSON.parse(raw);
    if (method === 'file:saveMedia') window.__qaArchive = params;
    queueMicrotask(() => window.__dreaminaDesktopReceive({ id, result: info }));
  } } };
}, { serverUrl, routeId });
await installBridge(context);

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
  await expect(page.locator('.single-submit-cost')).toHaveText('10 积分');
  await page.getByRole('button', { name: '生成', exact: true }).click();
  await expect(page.locator('.single-api-message')).toContainText(/网络|重试/, { timeout: 12000 });
  assert.equal(posts.length, 3);
  await page.close();
  page = await openPage();
  await page.goto(origin + '/#/create');
  await expect(page.locator('.single-composer textarea').first()).toHaveValue(idea);
  await expect(page.locator('.single-submit-cost')).toHaveText('10 积分');
  await page.locator('.single-submit-button').click();
  await expect.poll(() => posts.length, { timeout: 12000 }).toBe(4);
  for (const post of posts) assert.deepEqual(post, posts[0]);
  assert.ok(posts[0].key && posts[0].id);
  const id = posts[0].id;
  const readJson = (tab, path) => tab.evaluate(async ({ path, routeId }) => {
    const session = JSON.parse(localStorage.getItem('dreamina_studio_session_auth'));
    const response = await fetch(path, {
      headers: { Authorization: 'Bearer ' + session.token, 'X-Dreamina-Route': routeId },
    });
    if (!response.ok) throw new Error('GET ' + path + ' failed ' + response.status);
    return response.json();
  }, { path, routeId });
  const readStatus = (runId = id) => readJson(page, '/api/agent/runs/' + runId);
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

  const openDirector = async (tab = page) => {
    const button = tab.locator('.dt-mode-switch-btn[title^="导演模式"]');
    await button.click();
    const composer = tab.locator('.agent-composer');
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

  // The first browser approves an old price-equivalent revision. Hold that
  // request on the wire while another browser edits the actual proposal.
  await retry.composer.getByRole('button', { name: /^执行模式/ }).click();
  await retry.composer.getByRole('option', { name: /确认/ }).click();
  await retry.input.fill('请新建一条视频，不用之前的参考图。先给我浮标灯分镜，等我确认。');
  await retry.send.click();
  const approve = tab => tab.locator('.agent-action-primary:visible').filter({ hasText: /确认.*生成/ }).first();
  await expect(approve(page)).toBeEnabled({ timeout: 10000 });
  const actionPath = '/api/studio-agent/actions/' + proposal.actionId;
  const isApproval = response => new URL(response.url()).pathname === actionPath + '/approve';
  peerBrowser = await launch();
  const other = await peerBrowser.newContext({
    storageState: await context.storageState(), reducedMotion: 'reduce', serviceWorkers: 'block',
  });
  await installBridge(other);
  await other.route('**/*', route => new URL(route.request().url()).origin === origin
    ? route.continue() : route.abort('blockedbyclient'));
  peer = await other.newPage();
  peer.on('pageerror', error => errors.push(error.message));
  peer.setDefaultTimeout(10000);
  await peer.goto(origin + '/#/create');
  await openDirector(peer);
  await expect(approve(peer)).toBeEnabled({ timeout: 10000 });
  let held;
  await page.route('**' + actionPath + '/approve', route => { held = route; }, { times: 1 });
  await approve(page).click();
  await expect.poll(() => Boolean(held)).toBe(true);
  const original = held.request().postDataJSON();
  assert.equal(original.expectedUpdatedAt, proposal.updatedAt);
  const shot = peer.locator('.agent-plan-shot:visible').first();
  const toggle = shot.locator('.plan-shot-toggle');
  if (await toggle.getAttribute('aria-expanded') !== 'true') await toggle.click();
  await shot.getByRole('button', { name: '编辑', exact: true }).click();
  const revisedPrompt = '黄昏，海面上亮起五盏浮标灯';
  await shot.getByLabel('生成提示词').fill(revisedPrompt);
  const changed = peer.waitForResponse(r => new URL(r.url()).pathname === actionPath + '/shots/0/edit');
  await shot.getByRole('button', { name: /^保存/ }).click();
  const edit = await changed;
  assert.equal(edit.status(), 200, await edit.text());
  const revised = await edit.json();
  assert.equal(revised.shots[0].prompt, revisedPrompt);
  assert.equal(revised.totalCredits, original.expectedCredits);
  assert.notEqual(revised.updatedAt, original.expectedUpdatedAt);
  const staleReply = page.waitForResponse(isApproval);
  await held.continue();
  const stale = await staleReply;
  assert.equal(stale.status(), 409, await stale.text());
  const card = peer.locator('.studio-plan:visible').filter({ has: peer.locator('.agent-action-primary') }).last();
  await card.getByRole('button', { name: '生成设置', exact: true }).click();
  const follow = card.locator('.agent-follow-toggle input');
  let revision = revised.updatedAt;
  const followPath = actionPath + '/autopilot';
  async function setFollow(enabled) {
    const change = peer.waitForResponse(r => new URL(r.url()).pathname === followPath);
    await follow.click();
    const response = await change;
    assert.equal(response.status(), 200, await response.text());
    const body = response.request().postDataJSON();
    assert.equal(body.enabled, enabled);
    if (enabled) assert.equal(body.expectedUpdatedAt, revision);
    const current = await response.json();
    assert.equal(current.autoFollow, enabled);
    assert.ok(current.updatedAt > revision);
    revision = current.updatedAt;
    await expect(follow).toBeChecked({ checked: enabled });
    return body;
  }
  if (await follow.isChecked()) await setFollow(false);
  const priorEnable = await setFollow(true);
  await setFollow(false);
  const lateEnable = await page.evaluate(async ({ path, routeId, priorEnable }) => {
    const session = JSON.parse(localStorage.getItem('dreamina_studio_session_auth'));
    const response = await fetch(path, {
      method: 'POST', body: JSON.stringify(priorEnable),
      headers: { Authorization: 'Bearer ' + session.token, 'X-Dreamina-Route': routeId, 'Content-Type': 'application/json' },
    });
    return response.status;
  }, { path: followPath, routeId, priorEnable });
  assert.equal(lateEnable, 409);
  const stopped = await readJson(page, actionPath);
  assert.equal(stopped.autoFollow, false);
  assert.equal(stopped.updatedAt, revision);
  await setFollow(true);
  await card.getByLabel('画面审阅自动重拍次数').selectOption('1');
  await expect(card).toContainText('审阅重拍最多另需 10 积分');
  const accepted = peer.waitForResponse(isApproval);
  await approve(peer).click();
  const approved = await accepted;
  assert.equal(approved.status(), 200, await approved.text());
  assert.equal(approved.request().postDataJSON().expectedUpdatedAt, revision);
  assert.equal(approved.request().postDataJSON().reviewRetries, 1);
  const edited = (await approved.json()).shots[0].run.id;
  await expect.poll(async () => (await readStatus(edited)).status, { timeout: 10000 }).toBe('completed');
  await expect.poll(async () => {
    const state = await readJson(peer, actionPath);
    const current = state.shots[0];
    return [state.status, current.qualityRetakes, current.quality?.status, current.run?.id !== edited];
  }, { timeout: 18000 }).toEqual(['completed', 1, 'passed', true]);
  const final = await readJson(peer, actionPath);
  const retake = final.shots[0].run.id;
  assert.equal(final.shots[0].prompt, revisedPrompt);
  assert.equal((await readStatus(retake)).status, 'completed');
  await expect(peer.locator('.agent-message-list')).toContainText('五盏浮标灯已通过复审并交付。', { timeout: 15000 });
  await expect(peer.locator('.agent-message-list')).toContainText('咖啡广告已交付。', { timeout: 15000 });
  await peer.reload();
  await openDirector(peer);
  await expect(peer.locator('.agent-message-list')).toContainText('五盏浮标灯已通过复审并交付。');
  await peer.locator('.studio-plan:visible').filter({ hasText: '浮标灯' }).first()
    .getByRole('button', { name: /预览第 1 镜/ }).click();
  const player = peer.getByRole('dialog', { name: '方案审片' }).locator('.reel-stage video');
  await expect(player).toBeVisible();
  await expect.poll(() => player.evaluate(video => video.currentSrc)).toContain(retake);
  await expect.poll(() => player.evaluate(video => video.currentTime), { timeout: 8000 }).toBeGreaterThan(0.1);
  // The first take is blue. The decoder should show the green retake after reload.
  const rgb = await player.evaluate(video => {
    const canvas = document.createElement('canvas');
    canvas.width = canvas.height = 1;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(video, 0, 0, 1, 1);
    return Array.from(ctx.getImageData(0, 0, 1, 1).data.slice(0, 3));
  });
  assert.ok(rgb[1] > 90 && rgb[0] < 25 && rgb[2] < 25, JSON.stringify(rgb));
  await peer.getByRole('button', { name: '关闭预览' }).click();
  await page.reload();
  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '任务记录' }).click();
  const group = page.locator('.history-folder-card').filter({ hasText: 'AI 导演' }).first();
  await group.getByRole('button', { name: '打开', exact: true }).click();
  const archive = page.locator('.history-folder-view').getByRole('button', { name: /下载全部视频/ });
  await expect(archive).toBeVisible();
  // Select the first (blue) version from another browser while the first
  // browser's history has the green version. Do not issue a fifth generation.
  const completedShot = peer.locator('.studio-plan:visible').filter({ hasText: '浮标灯' }).first()
    .locator('.agent-plan-shot').first();
  const expander = completedShot.locator('.plan-shot-toggle');
  if (await expander.getAttribute('aria-expanded') !== 'true') await expander.click();
  await completedShot.getByRole('button', { name: /比较版本/ }).click();
  const versions = completedShot.locator('.agent-take-grid video');
  // Wait for the two players' intrinsic sizes before clicking the button
  // underneath. The second player can resize the grid after it is mounted.
  await expect(versions).toHaveCount(2);
  await expect.poll(() => versions.evaluateAll(players =>
    players.every(player => player.readyState >= 1 && player.videoWidth > 0))).toBe(true);
  const adopt = completedShot.getByRole('button', { name: '采用此版本' });
  await expect(adopt).toBeEnabled();
  const selecting = peer.waitForResponse(response => new URL(response.url()).pathname === actionPath + '/shots/0/takes/select');
  await adopt.click();
  const selected = await selecting;
  assert.equal(selected.status(), 200, await selected.text());
  assert.equal((await selected.json()).shots[0].preferredRunId, edited);
  await archive.click();
  await expect.poll(() => page.evaluate(() => window.__qaArchive?.mimeType)).toBe('application/zip');
  const savedZip = await page.evaluate(() => window.__qaArchive);
  assert.equal(savedZip.authToken, '');
  const files = unzipSync(Buffer.from(savedZip.base64Data, 'base64'));
  const blue = await context.request.get(new URL((await readStatus(edited)).finalVideoUrl, origin).href, { maxRedirects: 0 });
  assert.equal(blue.status(), 200);
  assert.equal(Object.keys(files).length, 1);
  assert.equal(Buffer.compare(Object.values(files)[0], await blue.body()), 0, 'ZIP should contain the adopted blue take');
  await page.close();
  page = await openPage();
  await page.goto(origin + '/#/create');
  const editor = page.locator('.single-composer textarea').first();
  await editor.fill('傍晚的山间公路，镜头缓慢向前。');
  await expect(page.locator('.single-submit-cost')).toHaveText('10 积分');
  await page.locator('.single-submit-button').click();
  await expect.poll(() => posts.length).toBe(5);
  const failed = posts[4].id;
  assert.notEqual(posts[4].key, posts[0].key);
  const resultCard = page.locator('.single-result-panel');
  const startRetry = resultCard.getByRole('button', { name: '自动重试', exact: true });
  const stopRetry = resultCard.getByRole('button', { name: '取消自动提交' });
  await expect(startRetry).toBeVisible({ timeout: 15000 });
  await editor.fill('保留新草稿，不能传给旧任务。');
  const switchPath = runId => '/api/agent/runs/' + runId + '/auto-retry';
  async function toggleRetry(button, runId, body) {
    const changed = page.waitForResponse(r => new URL(r.url()).pathname === switchPath(runId));
    await button.click();
    const response = await changed;
    assert.equal(response.status(), 200, await response.text());
    assert.deepEqual(response.request().postDataJSON(), body);
    return response.json();
  }
  const firstToggle = { enabled: true, expectedRevision: 0 };
  await toggleRetry(startRetry, failed, firstToggle);
  const paused = await toggleRetry(stopRetry, failed, { enabled: false });
  assert.ok(paused.autoRetry.revision > 0);
  const replayedSwitch = await peer.evaluate(async ({ path, routeId, firstToggle }) => {
    const session = JSON.parse(localStorage.getItem('dreamina_studio_session_auth'));
    const response = await fetch(path, {
      method: 'PATCH', body: JSON.stringify(firstToggle),
      headers: { Authorization: 'Bearer ' + session.token, 'X-Dreamina-Route': routeId, 'Content-Type': 'application/json' },
    });
    return response.status;
  }, { path: switchPath(failed), routeId, firstToggle });
  assert.equal(replayedSwitch, 409);
  await toggleRetry(startRetry, failed, { enabled: true, expectedRevision: paused.autoRetry.revision });
  const followRetry = () => readJson(page, '/api/agent/runs/' + failed + '?follow_retry=true');
  await expect.poll(async () => (await followRetry()).status, { timeout: 10000 }).toBe('generating');
  const child = (await followRetry()).id;
  assert.notEqual(child, failed);
  await expect(resultCard.getByText('已重试 1 次')).toBeVisible({ timeout: 18000 });
  const ended = await toggleRetry(stopRetry, child, { enabled: false });
  assert.equal(ended.autoRetry.enabled, false);
  await expect(resultCard.locator('video')).toBeVisible({ timeout: 15000 });
  await expect(stopRetry).toHaveCount(0);
  await expect(editor).toHaveValue('保留新草稿，不能传给旧任务。');
  assert.equal((await followRetry()).status, 'completed');
  assert.deepEqual(errors, []);
  writeFileSync(receipt, JSON.stringify({ id, posts: posts.length, failed, child, replayedSwitch,
    playback: playback.status(), history: saved.status(),
    directed, chatRequests: turns.length, refs: turns[0].messages[0].metadata.referenceIds.length,
    edited, staleApproval: stale.status(), staleEnable: lateEnable, newApproval: approved.status(), action: proposal.actionId,
    retake, rgb, quality: final.shots[0].quality.status, retakes: final.shots[0].qualityRetakes,
    archive: Object.keys(files), adopted: edited }));
} catch (error) {
  console.error('Page state', await page.locator('body').innerText().then(s => s.slice(0, 850)), 'errors', errors);
  if (peer) console.error('Peer state', await peer.locator('body').innerText().then(s => s.slice(-850)));
  throw error;
} finally {
  await peerBrowser?.close();
  await browser.close();
}
