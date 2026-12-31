import { createHmac } from 'node:crypto';
import { readFile } from 'node:fs/promises';
import { expect, test, type Locator, type Page } from '@playwright/test';
import { CommandVerifier, StudioPipe } from '../../public/downloads/dreamina-agent-bridge.mjs';

const user = { id: 'browser-user', name: 'Browser User', email: 'browser@example.com', role: 'user', status: 'active', creditBalance: 10000 };
const agents = [{ id: 'claude', name: 'Claude Code', problem: '', images: true, history: true },
  { id: 'codex', name: 'Codex', problem: '', images: true, history: true },
  { id: 'dsh', name: 'DeepSeek Harness', problem: '', images: false, history: false }];
const bridge = { id: 'pc-1', name: '书房电脑', platform: 'win32', createdAt: 1, online: true, version: '1.4.0', quickStart: true, agents };
const mode = { id: 'mode', name: 'Mode', category: 'mode', value: 'default', options: [{ value: 'default', name: 'Manual', description: '' }, { value: 'plan', name: 'Plan', description: '' }] };
const photos = [
  { id: 'portrait', name: '旅人.webp', category: 'character' },
  { id: 'atmosphere', name: '雨夜街头.webp', category: 'scene' },
  { id: 'product', name: '保温杯.webp', category: 'character' },
  { id: 'turntable', name: '白色运动鞋.webp', category: 'scene' },
].map((asset) => ({ ...asset, size: 32064, mediaType: 'image', thumbUrl: `/api/thumbs/_assets/${asset.id}?signature=private-thumb` }));

async function selectModel(panel: Locator, name: string) {
  await panel.getByRole('button', { name: /^导演模型：/ }).click();
  await panel.getByRole('listbox', { name: '选择导演模型' }).getByRole('option', { name, exact: true }).click();
}

/** The page with a fake site; `calls` collects what the browser asked the computer to do. */
async function open(page: Page, { paired = true, cwd = 'D:\\film', permissions = true, siteTools = false, role = 'user', quickStart = true, library = false, token = 'test-token', startLocal = true } = {}) {
  const account = { ...user, role };
  const calls: { method: string; params: Record<string, unknown> }[] = [];
  let connected = paired;
  const pc = { ...bridge, quickStart, disconnects: 0 };
  await page.addInitScript(({ user, paired, token }) => {
    if (window !== window.top) return;
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify({ token, user }));
    localStorage.setItem('dreamina_studio_agent_open', '1');
    localStorage.setItem('dreamina_asset_library_open', '0');
    if (paired) localStorage.setItem('dreamina_local_agent_keys', JSON.stringify({ 'browser-user:pc-1': 'A'.repeat(43) }));
  }, { user: account, paired, token });
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace('/api', '');
    const reply = (json: unknown) => route.fulfill({ json });
    if (path === '/auth/refresh') return reply({ token, user: account });
    if (path === '/billing/me') return reply({ balance: 10000, pricing: null, transactions: [], packages: [] });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/agent/folders') return reply({ folders: [], unfiledKey: 'folder:unfiled' });
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/submission-control') return reply({ paused: false });
    if (path === '/agent/upload-policy') return reply({ maxFileBytes: { image: 1, video: 1, audio: 1 }, maxTotalBytes: 1, maxReferences: 80, maxLibraryAssets: 200 });
    if (path === '/agent/history') return reply({ items: [], nextCursor: null, counts: { all: 0, single: 0, director: 0, failed: 0 }, total: 0 });
    if (library && path === '/agent/assets') return reply(photos);
    if (library && (path.startsWith('/thumbs/_assets/') || path.startsWith('/agent/uploads/'))) {
      const asset = photos.find((item) => path.endsWith('/' + item.id));
      if (!asset) return route.fulfill({ status: 404 });
      if (path.startsWith('/agent/uploads/')) expect(request.headers().authorization).toBe('Bearer test-token');
      return route.fulfill({ path: `src/assets/shot-templates/${asset.id}.webp`, contentType: 'image/webp' });
    }
    if (['/notifications', '/agent/assets', '/agent/runs', '/studio-agent/conversations'].includes(path)) return reply([]);
    if (path.endsWith('/stream') || path === '/agent/events') return route.fulfill({ contentType: 'text/event-stream', body: ': ok\n\n' });
    if (path === '/local-agent/bridges') return reply({ bridges: connected ? [{ ...pc, agents: pc.online ? agents : [] }] : [] });
    if (path === '/local-agent/bridges/pc-1/disconnect' && request.method() === 'POST') {
      pc.online = false;
      pc.disconnects++;
      return reply({ disconnected: true });
    }
    if (path === '/local-agent/pairings') return reply({ id: 'pair-1', code: 'ABCDEFGH2345', expiresIn: 600 });
    if (path === '/local-agent/pairings/pair-1') { connected = true; return reply({ status: 'paired', bridgeId: 'pc-1' }); }
    if (path === '/local-agent/events') {
      // One permission request, then the stream stays quiet until the page reconnects.
      const opened = permissions && calls.some(({ method }) => method === 'prompt');
      const event = { type: 'update', bridgeId: 'pc-1', event: { type: 'session', agent: 'claude', sessionId: 's1', seq: 8, ops: [
        { op: 'state', state: { running: true } },
        { op: 'item', item: { id: 'p1', type: 'permission', title: 'npm test', state: 'pending', options: [{ id: 'yes', name: '允许一次', kind: 'allow_once' }, { id: 'no', name: '拒绝', kind: 'reject_once' }] } },
      ] } };
      return route.fulfill({ contentType: 'text/event-stream', body: opened ? `data: ${JSON.stringify(event)}\n\n` : ': ok\n\n' });
    }
    if (path === '/local-agent/bridges/pc-1/call') {
      const { method, params } = JSON.parse(request.postDataJSON().payload);
      calls.push({ method, params });
      if (method === 'sessions') return reply({ result: { folders: ['D:\\film', 'D:\\work\\剪辑'], agent: agents.find(a => a.id === params.agent), sessions: [{ sessionId: 's1', cwd: 'D:\\film', title: '桌面上的分镜讨论', updatedAt: null }] } });
      if (method === 'create' && params.agent === 'dsh') return reply({ result: {
        sessionId: 'dsh1', agent: 'dsh', cwd: params.cwd, seq: 0, title: '', running: false, images: false, siteTools: true, items: [],
        config: [{ id: 'model', category: 'model', value: 'api', options: [
          { provider: 'deepseek-official', name: 'deepseek-v4-flash', value: 'api' },
          { provider: 'deepseek-account', name: 'DeepSeek-V4.1-Flash', value: 'account' },
        ] }],
      } });
      if (method === 'create') return reply({ result: { agent: params.agent, sessionId: 'new-session', cwd: params.cwd,
        seq: 0, siteTools, title: '', running: false, images: true, items: [], config: [mode] } });
      if (method === 'open') return reply({ result: { agent: params.agent, sessionId: params.sessionId, seq: 7, cwd, siteTools, title: '桌面上的分镜讨论', running: false, images: true,
        config: [mode], commands: [{ name: 'compact', description: '压缩上下文' }], usage: null, resumeCommand: 'claude --resume s1',
        items: [{ id: 'u', type: 'user', text: calls.findLast((item) => item.method === 'prompt')?.params.text || '写第一镜' },
          { id: 'a', type: 'assistant', text: '好的：\n\n```\n雨夜街头，慢推镜头\n```' }] } });
      return reply({ result: {} });
    }
    return reply({});
  });
  await page.goto('/workspace');
  const panel = page.locator('.studio-agent-panel');
  if (startLocal) await selectModel(panel, paired ? 'Claude Code' : '本机 Agent');
  return { panel, calls, pc };
}

const questionTitle = '剧本和三张参考图都收到了。你希望这次做到哪一步？视频试生成会用积分，工作记忆里的余额不代表扣费授权。';
const choices = ['先给四段可直接复制的提示词、分镜和预排字幕，不扣积分', '核对报价和参考图后，先试生成第一段 15 秒', '先试第一段，通过后再做完整 60 秒成片'];
async function workingSession(page: Page, { native = true, steering = true, ask = true } = {}) {
  const { panel, calls } = await open(page, { permissions: false, siteTools: true });
  await selectModel(panel, 'Codex');
  const question = { type: 'question', id: 'form-1', message: questionTitle, async: true, state: 'pending', fields: [
    { key: 'question_0', title: questionTitle, type: 'string', options: [...choices, 'None of the above'].map((label) => ({ value: label, label })) },
    { key: 'question_0_note', title: 'Additional answer or note', type: 'string', options: [], noteFor: 'question_0' },
  ] };
  const snapshot = {
    agent: 'codex', sessionId: 's1', seq: 9, running: true, runId: 'turn-1', images: true, forms: native, steering,
    cwd: 'D:\\film', title: '分镜创作测试', siteTools: true, config: [mode], stopReason: '',
    items: [
      { id: 'u', type: 'user', text: '根据剧本和参考图设计分镜' },
      ...(ask ? [{ type: 'assistant', id: 'a', text: questionTitle + '\n\n- ' + choices.join('\n- ') }] : []),
      ...(ask && native ? [question] : []),
      { id: 'tool', type: 'tool', kind: 'other', title: '正在读取素材信息', status: 'in_progress' },
    ],
  };
  const control = { outcome: 'injected', fail: false };
  await page.route('**/api/local-agent/bridges/pc-1/call', async (route) => {
    const { payload, signature } = route.request().postDataJSON();
    const { method, params } = JSON.parse(payload);
    if (method === 'sessions') return route.fallback();
    expect(signature).toBe(createHmac('sha256', Buffer.from('A'.repeat(43), 'base64url')).update(payload).digest('base64url'));
    calls.push({ method, params });
    if (method === 'open') return route.fulfill({ json: { result: snapshot } });
    if (control.fail) return route.fulfill({ status: 422, json: { detail: '未能确认送达' } });
    if (method === 'answer') question.state = 'answered';
    if (method === 'cancel') { snapshot.running = false; snapshot.stopReason = 'cancelled'; snapshot.seq++; }
    if (method === 'steer') return route.fulfill({ json: { result: { outcome: control.outcome } } });
    return route.fulfill({ json: { result: {} } });
  });
  await panel.getByText('桌面上的分镜讨论').click();
  const composer = panel.getByLabel('给 Codex 发消息');
  await expect(composer).toBeVisible();
  return { panel, calls, composer, snapshot, control };
}

test('Codex async form stays accessible while tools stream, with explicit answers and a separate draft', async ({ page }) => {
  const { panel, calls, composer } = await workingSession(page);
  const section = panel.getByRole('region', { name: 'Agent 向你提问' });
  await expect(section).toBeVisible();
  await expect(panel.locator('.local-agent-process > summary')).toContainText('1 次工具调用');
  await expect(panel.getByText('正在读取素材信息')).toHaveCount(0);
  await expect(panel.getByText(questionTitle, { exact: true })).toHaveCount(1);
  await expect(section.getByRole('button', { name: '提交回答' })).toBeDisabled();
  await composer.fill('保留的补充说明');
  await section.getByRole('button', { name: choices[0] }).click();
  await section.getByLabel(/其他回答/).fill('先看方案');
  await section.getByRole('button', { name: '提交回答' }).click();
  await expect(section).toBeHidden();
  expect(calls.filter((item) => item.method === 'answer').map((item) => item.params)).toEqual([{
    agent: 'codex', sessionId: 's1', id: 'form-1', action: 'accept', answers: { question_0: choices[0], question_0_note: '先看方案' },
  }]);
  expect(calls.some((item) => ['cancel', 'prompt', 'permission'].includes(item.method))).toBe(false);
  await expect(composer).toHaveValue('保留的补充说明');
});

test('a long local turn collapses tool output, thoughts and plans without hiding failures or final results', async ({ page }) => {
  const { panel } = await open(page, { permissions: false, siteTools: true });
  const steps = Array.from({ length: 45 }, (_, index) => ({
    type: 'tool', id: 'tool-' + index, kind: 'execute', title: '运行脚本 ' + index,
    command: 'node render.cjs --shot ' + index, text: '日志第 ' + index + ' 行',
    status: index === 4 ? 'failed' : 'completed',
  }));
  await page.route('**/api/local-agent/bridges/pc-1/call', (route) => {
    const { method } = JSON.parse(route.request().postDataJSON().payload);
    if (method !== 'open') return route.fallback();
    return route.fulfill({ json: { result: {
      agent: 'claude', sessionId: 's1', seq: 56, cwd: 'D:\\film', running: false, siteTools: true, images: true,
      title: '桌面上的分镜讨论', items: [
        { id: 'u', type: 'user', text: '请整理分镜和字幕。' },
        { id: 'plan', type: 'plan', entries: [{ text: '检查字幕', status: 'completed' }] },
        ...steps.slice(0, 20),
        { id: 'thought', type: 'thought', text: '准备下一步' },
        { id: 'err', type: 'error', text: '第 5 段字幕文件缺失' },
        ...steps.slice(20),
        { id: 'out', type: 'assistant', text: '已整理全部分镜，缺失的字幕已标注。' },
      ],
    } } });
  });
  await panel.getByText('桌面上的分镜讨论').click();
  const process = panel.locator('.local-agent-process');
  const summary = process.locator(':scope > summary');
  await expect(process).toHaveCount(1);
  await expect(summary).toContainText('45 次工具调用');
  await expect(summary).toContainText('1 次失败');
  await expect(panel.getByRole('alert')).toContainText('第 5 段字幕文件缺失');
  await expect(panel.getByText('已整理全部分镜，缺失的字幕已标注。')).toBeVisible();
  await expect(process.locator('.local-agent-tool, .agent-reasoning, .local-agent-plan')).toHaveCount(0);
  await summary.click();
  await expect(process.locator('.local-agent-tool')).toHaveCount(45);
  await expect(process.locator('.local-agent-tool.is-failed')).toHaveCount(1);
  await expect(process.getByText('思考过程')).toBeVisible();
  await expect(process.getByText('检查字幕')).toBeVisible();
  await process.getByText('运行脚本 0', { exact: true }).click();
  await expect(process.getByText('日志第 0 行', { exact: true })).toBeVisible();
  await panel.getByRole('button', { name: '同步本机最新内容' }).click();
  await expect(process).toHaveAttribute('open', '');
  await summary.click();
  await expect(process.locator('.local-agent-tool')).toHaveCount(0);
  await page.setViewportSize({ width: 375, height: 740 });
  await expect(summary).toBeInViewport();
  await expect(panel.getByText('已整理全部分镜，缺失的字幕已标注。')).toBeInViewport();
});

test('an expanded process stays open across live tool updates and the end of the turn', async ({ page }) => {
  const { panel, snapshot } = await workingSession(page, { ask: false });
  const process = panel.locator('.local-agent-process');
  const summary = process.locator(':scope > summary');
  await expect(summary).toContainText('正在处理');
  await expect(panel.locator('.local-agent .agent-typing')).toHaveCount(0);
  await summary.click();
  await expect(process.getByText('正在读取素材信息')).toBeVisible();
  snapshot.items.push({ id: 'second', type: 'tool', title: '整理输出', kind: 'other', status: 'completed' });
  snapshot.running = false;
  snapshot.stopReason = 'end_turn';
  snapshot.seq++;
  await expect(summary).toContainText('2 次工具调用', { timeout: 10000 });
  await expect(summary).toContainText('处理过程');
  await expect(process.getByText('整理输出')).toBeVisible();
  await expect(process.locator('.spin')).toHaveCount(0);
});

test('a narrow panel keeps the answer, stop and steer controls reachable and accepts a custom response', async ({ page }) => {
  const { panel, calls, composer } = await workingSession(page);
  const section = panel.getByRole('region', { name: 'Agent 向你提问' });
  await page.setViewportSize({ width: 375, height: 740 });
  await expect(section.getByRole('button', { name: choices[2] })).toBeInViewport();
  await page.setViewportSize({ width: 375, height: 500 });
  await expect(section.getByRole('button', { name: '提交回答' })).toBeInViewport();
  await expect(panel.getByRole('button', { name: '停止', exact: true })).toBeInViewport();
  await expect(panel.getByRole('button', { name: '立即插话' })).toBeInViewport();
  await section.getByLabel(/其他回答/).fill('只写字幕');
  await section.getByRole('button', { name: '提交回答' }).click();
  await expect(section).toBeHidden();
  expect(calls.find((item) => item.method === 'answer')?.params.answers).toEqual({
    question_0: 'None of the above', question_0_note: '只写字幕',
  });
  await expect(composer).toHaveValue('');
});

test('sending while busy steers without stopping the task and a failed send retains the text', async ({ page }) => {
  const { panel, calls, composer, control } = await workingSession(page, { ask: false });
  await expect(panel.getByRole('button', { name: '停止', exact: true })).toBeVisible();
  await composer.fill('先不用配音');
  await composer.press('Enter');
  await expect(composer).toHaveValue('');
  expect(calls.find((item) => item.method === 'steer')?.params).toEqual({
    agent: 'codex', sessionId: 's1', text: '先不用配音', images: [], runId: 'turn-1',
  });
  control.fail = true;
  await composer.fill('加一段空镜');
  await panel.getByRole('button', { name: '立即插话' }).click();
  await expect(panel.getByText('未能确认送达')).toBeVisible();
  await expect(composer).toHaveValue('加一段空镜');
  expect(calls.filter(({ method }) => ['prompt', 'cancel'].includes(method))).toHaveLength(0);
  await expect(panel.getByRole('region', { name: '待发送消息' })).toHaveCount(0);
});

test('legacy question choices and typed notes queue until the current turn finishes and support withdrawal', async ({ page }) => {
  const { panel, calls, composer, snapshot } = await workingSession(page, { native: false, steering: false });
  const section = panel.getByRole('region', { name: '快捷回复' });
  await section.getByRole('button', { name: choices[0] }).click();
  await section.getByRole('button', { name: '加入待发送' }).click();
  const queued = panel.getByRole('region', { name: '待发送消息' });
  await expect(queued).toContainText(choices[0]);
  await composer.fill('第二条消息');
  await composer.press('Enter');
  await expect(queued).toContainText('第二条消息');
  await queued.getByRole('button', { name: '撤回第 1 条待发送消息' }).click();
  expect(calls.some(({ method }) => ['answer', 'prompt', 'steer', 'cancel'].includes(method))).toBe(false);
  snapshot.running = false;
  snapshot.seq++;
  snapshot.stopReason = 'end_turn';
  await expect(queued).toBeHidden({ timeout: 10000 });
  expect(calls.filter(({ method }) => method === 'prompt').map((item) => item.params.text)).toEqual(['第二条消息']);
});

test('a steering race queues only on promptRequired and Stop pauses further sends', async ({ page }) => {
  const { panel, calls, composer, control } = await workingSession(page, { ask: false });
  control.outcome = 'promptRequired';
  await composer.fill('等这一轮结束再修改');
  await composer.press('Enter');
  const queue = panel.getByRole('region', { name: '待发送消息' });
  await expect(queue).toContainText('等这一轮结束再修改');
  await panel.getByRole('button', { name: '停止', exact: true }).click();
  await expect(queue).toContainText('暂停');
  await expect(panel.getByRole('button', { name: '停止', exact: true })).toBeHidden({ timeout: 10000 });
  expect(calls.filter((c) => c.method === 'prompt')).toHaveLength(0);
  await queue.getByRole('button', { name: /撤回/ }).click();
  await expect(queue).toBeHidden();
});

test('first local selection explains pairing without starting it or losing the director draft', async ({ page }) => {
  const { panel, calls } = await open(page, { paired: false, startLocal: false });
  await expect(panel.getByRole('button', { name: '我的 Agent' })).toHaveCount(0);
  const draft = panel.getByRole('textbox', { name: '给 AI 导演发消息' });
  await draft.fill('只保留在站内的导演草稿');
  let pairings = 0;
  await page.route('**/api/local-agent/pairings', (route) => { pairings++; return route.fallback(); });
  await selectModel(panel, '本机 Agent');
  await expect(panel.getByRole('heading', { name: '连接本机 Agent' })).toBeVisible();
  await expect(panel.getByText(/首次使用本机模型/)).toBeVisible();
  await expect(panel.getByRole('button', { name: '开始连接' })).toBeVisible();
  await panel.getByRole('button', { name: '返回', exact: true }).click();
  await expect(draft).toHaveValue('只保留在站内的导演草稿');
  expect(pairings).toBe(0);
  expect(calls).toEqual([]);
});

test('the director model list routes straight to the paired engine and keeps both drafts', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 740 });
  const { panel, calls } = await open(page, { startLocal: false, permissions: false });
  await page.getByRole('navigation', { name: '主导航' }).getByRole('button', { name: 'AI 导演', exact: true }).click();
  const draft = panel.getByRole('textbox', { name: '给 AI 导演发消息' });
  await draft.fill('站内草稿');
  await selectModel(panel, 'Claude Code');
  await panel.getByText('桌面上的分镜讨论').click();
  const localDraft = panel.getByLabel('给 Claude Code 发消息');
  await expect(localDraft).toHaveValue('');
  await localDraft.fill('本机草稿');
  await selectModel(panel, '正常');
  await expect(draft).toHaveValue('站内草稿');
  await selectModel(panel, 'Claude Code');
  await expect(localDraft).toHaveValue('本机草稿');
  expect(calls.some(call => call.method === 'prompt')).toBe(false);
  expect(calls.filter(call => call.method === 'sessions').every(call => call.params.agent === 'claude')).toBe(true);
});

test('choosing a local director model provides a composer and binds the first send to exactly one new session', async ({ page }) => {
  const { panel, calls } = await open(page, { startLocal: false, permissions: false, siteTools: true });
  await panel.getByLabel('给 AI 导演发消息').fill('根据这份剧本列出分镜');
  await selectModel(panel, 'Codex');
  const input = panel.getByLabel('给 Codex 发消息');
  await expect(input).toBeVisible();
  await expect(panel.getByRole('button', { name: '导演模型：Codex' })).toBeVisible();
  expect(calls.map(call => call.method)).toEqual(['sessions']);
  expect(calls[0].params.agent).toBe('codex');
  await expect(input).toHaveValue('');
  await panel.getByRole('button', { name: '带入站内草稿' }).click();
  await expect(input).toHaveValue('根据这份剧本列出分镜');
  expect(calls.some(call => call.method === 'prompt')).toBe(false);
  await input.press('Enter');
  await expect.poll(() => calls.filter(call => call.method === 'prompt').length).toBe(1);
  expect(calls.filter(call => call.method === 'create')).toEqual([{ method: 'create', params: { agent: 'codex', cwd: 'D:\\film' } }]);
  expect(calls.find(call => call.method === 'prompt')?.params).toMatchObject({
    agent: 'codex', sessionId: 'new-session', text: '根据这份剧本列出分镜',
  });
  await expect(input).toHaveValue('');
  await expect(panel.getByRole('button', { name: '全部对话' })).toBeVisible();
});

test('an unsuccessful local session creation does not forward the draft or silently fall back to the cloud', async ({ page }) => {
  const { panel, calls } = await open(page, { permissions: false });
  const input = panel.getByLabel('给 Claude Code 发消息');
  await expect(input).toBeVisible();
  let attempts = 0;
  let cloudCalls = 0;
  await page.route('**/api/studio-agent/chat', (route) => { cloudCalls++; return route.abort(); });
  await page.route('**/api/local-agent/bridges/pc-1/call', (route) => {
    const { method } = JSON.parse(route.request().postDataJSON().payload);
    if (method !== 'create') return route.fallback();
    attempts++;
    return route.fulfill({ status: 409, json: { detail: '本机不可用' } });
  });
  await input.fill('这条消息只发给本机');
  await input.press('Enter');
  await expect(panel.getByText(/消息尚未发送/)).toBeVisible();
  await expect(input).toHaveValue('这条消息只发给本机');
  expect(attempts).toBe(1);
  expect(calls.some(c => c.method === 'prompt')).toBe(false);
  expect(cloudCalls).toBe(0);
});

test('local models remain reachable if the online director is unavailable', async ({ page }) => {
  const { panel } = await open(page, { startLocal: false, permissions: false });
  await page.route('**/api/studio-agent/conversations', (route) => route.fulfill({ status: 503, json: { detail: '暂时维护' } }));
  await page.reload();
  await expect(panel.getByText('AI 导演暂不可用')).toBeVisible();
  await selectModel(panel, 'Codex');
  await expect(panel.getByLabel('给 Codex 发消息')).toBeVisible();
  await expect(panel.getByText('AI 导演暂不可用')).toBeHidden();
});

test('connects a computer with one command and remembers the choice', async ({ page }) => {
  const { panel } = await open(page, { paired: false });
  await panel.getByRole('button', { name: '开始连接' }).click();
  const command = panel.locator('.local-agent-command code');
  await panel.getByRole('button', { name: 'Windows', exact: true }).click();
  await panel.getByText('终端连接与高级设置').click();
  await expect(command).toHaveText(/^irm .+\/downloads\/dreamina-agent-bridge\.mjs .+ --install --server http:\/\/127\.0\.0\.1:4178\/api --code ABCDEFGH2345\.[\w-]{43}$/);
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await page.reload();
  await expect(panel.getByRole('button', { name: '导演模型：Claude Code' })).toBeVisible();
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
});

test('a blocked clipboard offers manual copy and an expired pairing hides the command even when polling fails', async ({ page }) => {
  const { panel } = await open(page, { paired: false });
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
  await page.route('**/api/local-agent/pairings', route => route.fulfill({
    json: { id: 'offline', code: 'ABCDEFGH2345', expiresIn: 3 },
  }));
  await page.route('**/api/local-agent/pairings/offline', route => route.abort());
  await panel.getByRole('button', { name: '开始连接' }).click();
  await panel.getByRole('button', { name: 'Windows', exact: true }).click();
  await panel.getByText('终端连接与高级设置').click();
  await panel.getByRole('button', { name: '复制命令' }).click();
  const manual = panel.getByLabel('复制失败，请手动复制命令');
  await expect(manual).toHaveValue(/--code ABCDEFGH2345/);
  await expect(panel.getByText('上一个连接码已过期。')).toBeVisible({ timeout: 7000 });
  await expect(manual).toHaveCount(0);
  await expect(panel.locator('.local-agent-command')).toHaveCount(0);
});

test('a downloaded Windows assistant never contains the authorization secret', async ({ page }) => {
  const { panel } = await open(page, { paired: false });
  await page.route('**/api/local-agent/pairings/pair-1', route => route.fulfill({ json: { status: 'waiting' } }));
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
  await panel.getByRole('button', { name: '开始连接' }).click();
  await panel.getByRole('button', { name: 'Windows', exact: true }).click();
  const downloading = page.waitForEvent('download');
  await panel.getByRole('button', { name: '复制授权码并下载助手' }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toBe('Dreamina-Agent-Setup.cmd');
  const file = await readFile(await download.path(), 'utf8');
  const code = await panel.getByLabel('请手动复制授权码').inputValue();
  expect(code).toMatch(/^ABCDEFGH2345\.[\w-]{43}$/);
  expect(file).not.toContain(code.split('.')[1]);
  expect(file).toContain('InputBox');
});

test('local outputs render inline and open through signed file IDs with a sandboxed HTML preview', async ({ page }) => {
  const { panel } = await open(page, { permissions: false });
  const root = 'C:/Users/test/.dreamina-agent/workspace/';
  const files = [
    { id: 'pic', name: '封面.webp', mime: 'image/webp', inline: true },
    { id: 'doc', name: '提示词 1.txt', mime: 'text/plain' },
    { id: 'html', name: '预演.html', mime: 'text/html' },
    { id: 'archive', name: '完整制作包.zip', mime: 'application/zip' },
  ].map((file) => ({ ...file, href: root + file.name }));
  const content = new Map([
    ['pic', await readFile('src/assets/shot-templates/portrait.webp')],
    ['doc', Buffer.from('测试提示词\n保留原有画面和构图。')],
    ['html', Buffer.from('<button onclick="this.textContent = self.origin">下一镜</button>')],
    ['archive', Buffer.from([80, 75, 3, 4, 255, 7, 0, 15])],
  ]);
  const text = `![预览](${files[0].href})\n\n[查看提示词](${files[1].href}) · [交互预演](${files[2].href}) · [下载制作包](${files[3].href})`
    + '\n\n![外部图片](https://example.invalid/example.png) [安全链接](https://example.org/) [危险链接](javascript:alert)';
  const requested: string[] = [];
  const previewPolicy = (await readFile('dreamina_studio_tls.conf', 'utf8')).split('location = /agent-preview.html')[1]
    .match(/Content-Security-Policy "([^"]+)"/)![1];
  await page.route('**/agent-preview.html', async (route) => route.fulfill({
    path: 'public/agent-preview.html', contentType: 'text/html; charset=utf-8',
    headers: { 'Content-Security-Policy': previewPolicy, 'X-Frame-Options': 'SAMEORIGIN' },
  }));
  await page.route('**/api/local-agent/bridges/pc-1/call', async (route) => {
    const { payload, signature } = route.request().postDataJSON();
    const { method, params } = JSON.parse(payload);
    if (method === 'sessions') return route.fallback();
    if (method === 'open') return route.fulfill({ json: { result: {
      agent: 'claude', sessionId: 's1', seq: 2, cwd: root, running: false, fileLinks: true, siteTools: true,
      items: [
        { id: 'edit', type: 'tool', title: 'Editing files', kind: 'edit', status: 'completed', paths: ['story.js', 'build.js'],
          diffs: [{ path: 'story.js', oldText: '', newText: '写入分镜' }] },
        { id: 'output', type: 'assistant', text, files },
      ],
    } } });
    expect(method).toBe('file');
    expect(params).toMatchObject({ itemId: 'output', sessionId: 's1', agent: 'claude' });
    expect(payload).not.toMatch(/C:|workspace|test-token/);
    const sign = (s: string) => createHmac('sha256', Buffer.from('A'.repeat(43), 'base64url')).update(s).digest('base64url');
    expect(signature).toBe(sign(payload));
    const file = files.find((entry) => entry.id === params.fileId)!;
    requested.push(file.id);
    const bytes = content.get(file.id)!;
    const body = JSON.stringify({ fileId: file.id, name: file.name, mime: file.mime, size: bytes.length, version: '1',
      offset: params.offset, data: bytes.subarray(params.offset, params.offset + 8192).toString('base64') });
    return route.fulfill({ json: { result: { payload: body, signature: sign('studio-file-v1:' + body) } } });
  });
  await panel.getByText('桌面上的分镜讨论').click();
  const image = panel.getByRole('img', { name: '预览', exact: true });
  await expect(panel.getByText('Editing files', { exact: true })).toHaveCount(0);
  await expect.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0);
  expect(requested).toEqual(['pic', 'pic']);
  await expect(panel.locator('.agent-markdown img')).toHaveCount(1);
  await expect(panel.getByRole('link', { name: '安全链接' })).toHaveAttribute('href', 'https://example.org/');
  await expect(panel.getByRole('link', { name: '危险链接' })).toHaveCount(0);
  await image.click();
  await page.getByRole('button', { name: '关闭图片预览' }).click();
  await panel.getByRole('button', { name: '查看提示词' }).click();
  await expect(page.getByRole('dialog').locator('pre')).toContainText('保留原有画面和构图');
  await page.getByRole('button', { name: '关闭文件预览' }).click();
  await panel.getByRole('button', { name: '交互预演' }).click();
  const demo = page.frameLocator('.agent-result-dialog iframe').frameLocator('iframe').getByRole('button');
  await demo.click();
  await expect(demo).toHaveText('null');
  expect(await demo.evaluate(() => {
    try { return !!window.top?.document; } catch { return false; }
  })).toBe(false);
  await page.getByRole('button', { name: '关闭文件预览' }).click();
  const [zip] = await Promise.all([page.waitForEvent('download'), panel.getByRole('button', { name: '下载制作包' }).click()]);
  expect(zip.suggestedFilename()).toBe('完整制作包.zip');
  expect(await readFile(await zip.path())).toEqual(content.get('archive'));
  await panel.getByText('已编辑 2 个文件').click();
  await panel.locator('.agent-result-changes summary').filter({ hasText: 'story.js' }).click();
  await expect(panel.locator('.agent-result-changes pre')).toContainText('写入分镜');
});

test('disconnect from a chat, keep pairing, recover the selected agent and its own working folder', async ({ page }) => {
  const { panel, calls, pc } = await open(page, { permissions: false });
  await selectModel(panel, 'DeepSeek Harness');
  const folders = panel.getByRole('button', { name: /工作文件夹/ });
  await folders.click();
  await panel.getByRole('option', { name: /剪辑/ }).click();
  await selectModel(panel, 'Claude Code');
  await expect(folders).toContainText('film');
  await selectModel(panel, 'DeepSeek Harness');
  await expect(folders).toContainText('剪辑');
  await panel.getByRole('button', { name: '新对话', exact: true }).click();
  await panel.getByRole('button', { name: /切换至登录账号/ }).click();
  await expect.poll(() => calls.find((call) => call.method === 'configure')?.params).toMatchObject({ agent: 'dsh', id: 'model', value: 'account' });
  await panel.getByRole('button', { name: '断开', exact: true }).click();
  await expect(panel.getByText('已断开连接')).toBeVisible();
  expect(pc.disconnects).toBe(1);
  await expect(panel.locator('.local-agent-saved')).toContainText('剪辑');
  expect(await page.evaluate(() => JSON.parse(localStorage.getItem('dreamina_local_agent_keys')!)['browser-user:pc-1'])).toBe('A'.repeat(43));
  pc.online = true;
  await page.reload();
  await expect(panel.getByRole('button', { name: '导演模型：DeepSeek Harness' })).toBeVisible();
  await expect(folders).toContainText('剪辑');
});

test('an older bridge can disconnect from home and upgrade without another pairing code', async ({ page }) => {
  const { panel } = await open(page, { quickStart: false });
  await panel.getByRole('button', { name: '断开', exact: true }).click();
  await expect(panel.getByRole('button', { name: '下载连接助手' })).toBeVisible();
  const command = panel.locator('.local-agent-command code').first();
  await expect(command).toContainText('--install --server');
  await expect(command).not.toContainText('--code');
});

test('a failed disconnect keeps the computer available and shows the actual error', async ({ page }) => {
  const { panel } = await open(page);
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await page.route('**/api/local-agent/bridges/pc-1/disconnect', route => route.fulfill({
    status: 409, json: { detail: '电脑已重新连接，请确认后再断开' },
  }));
  await panel.getByRole('button', { name: '断开', exact: true }).click();
  await expect(panel.getByRole('alert')).toContainText('请确认后再断开');
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await expect(panel.getByRole('button', { name: '断开', exact: true })).toBeEnabled();
});

test('library picker sends original images in selection order, without the thumbnail URL or another upload', async ({ page }) => {
  const { panel, calls } = await open(page, { library: true, permissions: false, siteTools: true });
  const originals: string[] = [];
  page.on('request', request => {
    const path = new URL(request.url()).pathname;
    if (path.includes('/agent/uploads/')) originals.push(request.method() + ' ' + path);
  });
  await panel.getByText('桌面上的分镜讨论').click();
  await panel.getByRole('button', { name: '从素材库选择图片' }).click();
  const dialog = page.getByRole('dialog', { name: '从素材库选择图片' });
  await dialog.getByRole('button', { name: '场景', exact: true }).click();
  await expect(dialog.getByRole('button', { name: '旅人.webp' })).toHaveCount(0);
  await dialog.getByRole('button', { name: '雨夜街头.webp' }).click();
  await dialog.getByRole('button', { name: '全部', exact: true }).click();
  await dialog.getByLabel('搜索素材库图片').fill('旅');
  await dialog.getByRole('button', { name: '旅人.webp' }).click();
  await dialog.getByRole('button', { name: '添加 2 / 4' }).click();
  const composer = panel.locator('form.agent-composer:visible');
  await expect(composer.locator('.local-agent-images img')).toHaveCount(2);
  await expect(composer.getByRole('button', { name: '网站权限：关闭' })).toBeVisible();
  expect(originals).toEqual([]);
  await composer.getByRole('textbox').fill('用这两张图设计一组镜头');
  await composer.getByRole('button', { name: '发送', exact: true }).click();
  await expect(composer.locator('.local-agent-images')).toHaveCount(0);
  const prompt = calls.find(({ method }) => method === 'prompt')!.params;
  expect(originals).toEqual(['GET /api/agent/uploads/atmosphere', 'GET /api/agent/uploads/portrait']);
  expect(prompt.images).toEqual(Array(2).fill({ data: expect.stringMatching(/^\/9j\//), mimeType: 'image/jpeg' }));
  expect(prompt.text).toMatch(/^用这两张图设计一组镜头[\s\S]+atmosphere.+portrait/);
  expect(JSON.stringify(prompt)).not.toMatch(/private-thumb|test-token|thumbUrl|siteTurn/);
  await panel.getByRole('button', { name: '同步本机最新内容' }).click();
  await expect(panel.locator('.agent-message.user p')).toHaveText('用这两张图设计一组镜头');
  await expect(panel.locator('.agent-message.user .local-agent-images img')).toHaveCount(2);
});

test('the shared AI director asset button routes to the selected model without duplicating or mixing drafts', async ({ page }) => {
  const { panel } = await open(page, { library: true });
  await panel.getByText('桌面上的分镜讨论').click();
  await page.getByRole('button', { name: '打开资产库', exact: true }).click();
  const card = page.locator('[data-asset-id="portrait"]');
  await card.hover();
  await card.getByRole('button', { name: '将 旅人.webp 发给 AI 导演' }).click();
  const form = panel.locator('form.agent-composer:visible');
  await expect(form.getByRole('button', { name: '移除 旅人.webp' })).toBeVisible();
  await card.locator('.asset-tile-thumb').dragTo(form.getByRole('textbox'));
  await expect(form.locator('.local-agent-images img')).toHaveCount(1);
  await page.locator('[data-asset-id="product"] .asset-tile-thumb').dragTo(form.getByRole('textbox'));
  await expect(form.locator('.local-agent-images img')).toHaveCount(2);
  await form.getByRole('button', { name: '移除 旅人.webp' }).click();
  await selectModel(panel, '正常');
  await expect(panel.getByLabel('给 AI 导演发消息')).toBeVisible();
  await expect(form.locator('.agent-reference-tile')).toHaveCount(0);
  await card.hover();
  await card.getByRole('button', { name: '将 旅人.webp 发给 AI 导演' }).click();
  await expect(form.getByRole('button', { name: '移除 旅人.webp' })).toBeVisible();
  await selectModel(panel, 'Claude Code');
  await expect(form.getByRole('button', { name: '移除 保温杯.webp' })).toBeVisible();
  await expect(form.locator('.local-agent-images img')).toHaveCount(1);
});

test('Harness accepts a library reference with no text or vision support and does not change permissions', async ({ page }) => {
  const { panel, calls } = await open(page, { library: true, permissions: false });
  await selectModel(panel, 'DeepSeek Harness');
  await panel.getByRole('button', { name: '新对话', exact: true }).click();
  await panel.getByRole('button', { name: '从素材库选择图片' }).click();
  const dialog = page.getByRole('dialog', { name: '从素材库选择图片' });
  await dialog.getByRole('button', { name: '雨夜街头.webp' }).click();
  await dialog.getByRole('button', { name: /添加 1/ }).click();
  await expect(panel.getByText(/仅发送素材名称/)).toBeVisible();
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => calls.find((c) => c.method === 'prompt')?.params).toMatchObject({
    agent: 'dsh', images: [], text: expect.stringMatching(/imageIds[\s\S]+atmosphere.+雨夜街头\.webp.+场景/),
  });
  expect(JSON.stringify(calls)).not.toMatch(/private-thumb|test-token|siteTurn/);
});

test('Windows workspace stages an asset before choosing a local chat and handles mixed attachments', async ({ page }) => {
  const { calls } = await open(page, { library: true, permissions: false });
  await page.goto('/?desktop=1#/create');
  await page.reload();
  await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
  const panel = page.getByRole('main', { name: 'AI 导演' });
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '打开资产库' }).click();
  await page.getByRole('button', { name: '将 旅人.webp 发给 AI 导演' }).click();
  await expect(panel.getByRole('button', { name: '移除 旅人.webp' })).toBeVisible();
  await panel.getByText('桌面上的分镜讨论').click();
  await expect(panel.getByRole('button', { name: '移除 旅人.webp' })).toBeVisible();
  await panel.locator('.local-agent .agent-composer-footer input[type=file]').setInputFiles('src/assets/shot-templates/turntable.webp');
  await expect(panel.getByRole('button', { name: '移除 turntable.webp' })).toBeVisible();
  const button = panel.getByRole('button', { name: '从素材库选择图片' });
  await button.click();
  const dialog = page.getByRole('dialog', { name: '从素材库选择图片' });
  await expect(dialog.getByRole('button', { name: '旅人.webp' })).toBeDisabled();
  await dialog.getByRole('button', { name: '雨夜街头.webp' }).click();
  await dialog.getByRole('button', { name: '保温杯.webp' }).click();
  await expect(dialog.getByRole('button', { name: '白色运动鞋.webp' })).toBeDisabled();
  await dialog.getByRole('button', { name: '添加 2 / 2' }).click();
  await expect(button).toBeDisabled();
  await panel.getByRole('button', { name: '发送', exact: true }).click();
  await expect.poll(() => calls.find(({ method }) => method === 'prompt')?.params.images).toHaveLength(4);
  expect(calls.find(({ method }) => method === 'prompt')?.params.text).toContain('"index":3,"id":"atmosphere"');
});

test('a failed original download preserves the draft and never sends a partial message', async ({ page }) => {
  const { panel, calls } = await open(page, { library: true, permissions: false });
  await panel.getByText('桌面上的分镜讨论').click();
  await panel.getByRole('button', { name: '从素材库选择图片' }).click();
  const dialog = page.getByRole('dialog', { name: '从素材库选择图片' });
  await dialog.getByRole('button', { name: '旅人.webp' }).click();
  await dialog.getByRole('button', { name: /添加 1/ }).click();
  await page.route('**/api/agent/uploads/portrait', route => route.fulfill({ status: 404, json: { detail: '文件已删除' } }), { times: 1 });
  const composer = panel.getByLabel('给 Claude Code 发消息');
  await composer.fill('描述这张图片');
  await composer.press('Enter');
  await expect(panel.getByRole('alert')).toContainText('无法读取「旅人.webp」');
  expect(calls.some(({ method }) => method === 'prompt')).toBe(false);
  await expect(composer).toHaveValue('描述这张图片');
  await expect(panel.getByRole('button', { name: '移除 旅人.webp' })).toBeVisible();
  await composer.press('Enter');
  await expect(composer).toHaveValue('');
  expect(calls.filter(({ method }) => method === 'prompt')).toHaveLength(1);
});

test('continues a desktop conversation, answers a permission request and fills a prompt', async ({ page }) => {
  const { panel, calls } = await open(page);
  await panel.getByText('桌面上的分镜讨论').click();
  await expect(panel.getByText('写第一镜')).toBeVisible();
  await panel.getByRole('button', { name: '填入创作台' }).click();
  await expect(page.getByRole('textbox', { name: /提示词|描述/ }).first()).toContainText('雨夜街头，慢推镜头');

  const composer = panel.getByLabel('给 Claude Code 发消息');
  await composer.fill('/com');
  await panel.getByRole('button', { name: '/compact' }).click();
  await expect(composer).toHaveValue('/compact ');
  await composer.fill('继续第二镜');
  await composer.press('Enter');
  await panel.getByRole('button', { name: '允许一次' }).click();
  await expect.poll(() => calls.find(({ method }) => method === 'permission')?.params).toEqual({ agent: 'claude', sessionId: 's1', id: 'p1', optionId: 'yes' });
  expect(calls.find(({ method }) => method === 'prompt')?.params).toMatchObject({ agent: 'claude', sessionId: 's1', text: '继续第二镜', images: [] });
});

test('workspace memory refreshes before signing, supports opt-out and leaves slash commands alone', async ({ page }) => {
  const { panel, calls } = await open(page, { cwd: 'C:\\Users\\test\\.dreamina-agent\\workspace', permissions: false });
  let balance = 723;
  let style = '固定机位';
  await page.route('**/api/auth/me/settings', (route) => route.fulfill({ json: {
    directorDefaults: { style, taskType: 'multimodal2video', duration: 15 }, creationDefaults: { taskType: 'text2video' },
  } }));
  await page.route('**/api/billing/me', (route) => route.fulfill({ json: { balance, transactions: [{ userEmail: 'private@example.com' }] } }));
  await panel.getByText('桌面上的分镜讨论').click();
  const toggle = panel.getByRole('checkbox', { name: /工作记忆/ });
  await expect(toggle).toBeChecked();
  const composer = panel.getByLabel('给 Claude Code 发消息');
  const prompts = () => calls.filter(({ method }) => method === 'prompt');
  async function send(text: string) {
    const index = prompts().length;
    await composer.fill(text);
    await composer.press('Enter');
    await expect(composer).toHaveValue('');
    return prompts()[index].params.text;
  }
  const first = await send('给我分镜');
  expect(first).toContain('固定机位');
  expect(first).toContain('"积分余额":723');
  expect(first).toContain('当前草稿');
  expect(first).not.toMatch(/private@example|test-token/);
  await panel.getByRole('button', { name: '同步本机最新内容' }).click();
  await panel.getByText('工作记忆 · 723 积分').click();
  await expect(panel.locator('.local-agent-snapshot dl')).toContainText('固定机位');
  await expect(panel.locator('.agent-message.user p')).toHaveText('给我分镜');
  balance = 0;
  style = '';
  const second = await send('再查一次');
  expect(second).toContain('"积分余额":0');
  expect(second).not.toContain('固定机位');
  expect(await send('/compact')).toBe('/compact');
  await toggle.uncheck();
  expect(await send('普通对话')).toBe('普通对话');
  await panel.getByRole('button', { name: '全部对话' }).click();
  await panel.getByText('桌面上的分镜讨论').click();
  await expect(toggle).not.toBeChecked();
});

test('the compact toolbar keeps permissions, memory, uploads and library on one row', async ({ page }) => {
  const { panel } = await open(page, { permissions: false, siteTools: true, role: 'super_admin' });
  await panel.getByText('桌面上的分镜讨论').click();
  const row = panel.getByRole('group', { name: '网站权限与参考素材' });
  await expect(row.getByRole('button', { name: '网站权限：关闭' })).toHaveText('网站工具关闭');
  await row.getByRole('button', { name: '网站权限：关闭' }).click();
  const write = row.getByRole('option', { name: '读写 · 超级管理员' });
  await expect(write).toHaveAccessibleDescription(/消耗积分/);
  await write.click();
  const access = row.getByRole('button', { name: '网站权限：读写 · 超级管理员' });
  await expect(access).toHaveText('网站读写');
  await expect(access).toHaveAccessibleDescription(/消耗积分/);
  await row.getByRole('checkbox', { name: '工作记忆' }).check();
  await row.getByLabel('网站工具文件').setInputFiles({ name: 'script.txt', mimeType: 'text/plain', buffer: Buffer.from('draft') });
  const remove = row.getByRole('button', { name: '清空站内文件' });
  const library = row.getByRole('button', { name: '从素材库选择图片' });
  for (const width of [1440, 375, 320]) {
    await page.setViewportSize({ width, height: 740 });
    await expect(remove).toBeInViewport();
    await expect(library).toBeInViewport({ ratio: 0.99 });
    await expect.poll(() => row.evaluate((bar) => {
      const label = bar.querySelector('strong')!;
      return bar.scrollWidth <= bar.clientWidth && bar.clientHeight < 50 && label.scrollWidth <= label.clientWidth;
    })).toBe(true);
  }
  await remove.click();
  await expect(remove).toBeHidden();
  await access.click();
  await row.getByRole('option', { name: '仅读取' }).click();
  await expect(row.getByLabel('网站工具文件')).toHaveCount(0);
  await expect(row.getByRole('checkbox', { name: '工作记忆' })).toBeChecked();
  await library.click();
  await expect(page.getByRole('dialog', { name: '从素材库选择图片' })).toBeVisible();
});

test('only this tab can execute signed site tools, once, and return the result through the bridge', async ({ page }) => {
  const { panel, calls } = await open(page, { siteTools: true, role: 'super_admin', permissions: false });
  await panel.getByText('桌面上的分镜讨论').click();
  const mode = panel.getByRole('button', { name: '网站权限：关闭' });
  await expect(mode).toBeVisible();
  await mode.click();
  await panel.getByRole('option', { name: /读写 · 超级管理员/ }).click();
  await expect(panel.getByRole('button', { name: '网站权限：读写 · 超级管理员' })).toBeVisible();
  let writes = 0;
  await page.route('**/api/admin/submission-control', async (route) => {
    expect(route.request().method()).toBe('PUT');
    expect(route.request().headers().authorization).toBe('Bearer test-token');
    expect(route.request().postDataJSON()).toEqual({ paused: false });
    writes++;
    return route.fulfill({ json: { paused: false, apiKey: 'hidden' } });
  });
  await page.route('**/api/local-agent/events', async (route) => {
    const turn = calls.find(({ method }) => method === 'prompt')?.params.siteTurn;
    const event = (id: string, key: string, turnId: unknown) => {
      const payload = JSON.stringify({ turn: turnId, id, tool: 'studio_call', at: Date.now(),
        args: { operation: 'update_submission_control', body: { paused: false } } });
      const signature = createHmac('sha256', Buffer.from(key.repeat(43), 'base64url'))
        .update('studio-tool-v1:' + payload).digest('base64url');
      return 'data: ' + JSON.stringify({ type: 'update', bridgeId: 'pc-1', event: { type: 'studioTool', payload, signature } }) + '\n\n';
    };
    const body = turn ? event('bad', 'B', turn) + event('other', 'A', 'other-tab')
      + event('valid', 'A', turn).repeat(2) : ': ok\n\n';
    return route.fulfill({ contentType: 'text/event-stream', body });
  });
  const composer = panel.getByLabel('给 Claude Code 发消息');
  await composer.fill('恢复创作提交');
  await composer.press('Enter');
  await expect.poll(() => calls.find(({ method }) => method === 'siteResult')?.params, { timeout: 10000 })
    .toMatchObject({ id: 'valid', result: { paused: false } });
  expect(writes).toBe(1);
  expect(JSON.stringify(calls)).not.toMatch(/test-token|hidden/);
});

test('hidden Agent handles a lost event, renewed login and lost acknowledgements without repeating a write', async ({ page }) => {
  const token = (nonce: string) => Buffer.from(JSON.stringify({ email: user.email, tv: 1, nonce })).toString('base64url') + '.sig';
  const { panel } = await open(page, { token: token('first'), siteTools: true, permissions: false });
  const key = 'A'.repeat(43);
  const verify = new CommandVerifier(() => [key]);
  const pipe = new StudioPipe(() => {}); // Simulate an event stream with every tool event dropped.
  let writes = 0, claims = 0, results = 0;
  let authorized = '';
  await page.route('**/api/local-agent/bridges/pc-1/call', async (route) => {
    const { payload, signature } = route.request().postDataJSON();
    const { method, params, signingKey } = verify.verify(payload, signature);
    if (method === 'prompt') {
      expect(params.siteProtocol).toBe(2);
      pipe.begin(params.siteTurn, signingKey, params.siteMode);
      return route.fulfill({ json: { result: { runId: 'turn', siteProtocol: 2 } } });
    }
    if (method === 'siteSync') return route.fulfill({ json: { result: pipe.sync(params.turn, signingKey) } });
    if (method === 'siteClaim') {
      const result = pipe.claim(params, signingKey);
      if (++claims === 1) return route.abort('failed');
      return route.fulfill({ json: { result } });
    }
    if (method === 'siteResult') {
      pipe.answer(params, signingKey);
      if (++results === 1) return route.abort('failed');
      return route.fulfill({ json: { result: {} } });
    }
    return route.fallback();
  });
  await page.route('**/api/auth/me', async (route) => {
    writes++;
    authorized = route.request().headers().authorization;
    return route.fulfill({ json: { user: { name: 'new-name' } } });
  });
  try {
    await panel.getByText('桌面上的分镜讨论').click();
    await panel.getByRole('button', { name: '网站权限：关闭' }).click();
    await panel.getByRole('option', { name: '读写' }).click();
    const input = panel.getByLabel('给 Claude Code 发消息');
    await input.fill('更改昵称');
    await input.press('Enter');
    await expect.poll(() => pipe.active?.mode).toBe('write');
    await panel.getByRole('button', { name: '全部对话' }).click();
    await selectModel(panel, '正常');
    await page.route('**/api/auth/refresh', (route) => route.fulfill({ json: { token: token('next'), user } }));
    await page.evaluate(() => window.dispatchEvent(new Event('online')));
    await expect.poll(() => page.evaluate(() => JSON.parse(localStorage.getItem('dreamina_studio_session_auth') || '{}').token)).toBe(token('next'));
    const task = pipe.request({ tool: 'studio_call', args: { operation: 'update_me', body: { name: 'new-name' } } });
    await expect.poll(() => results, { timeout: 12000 }).toBe(2);
    expect((await task).result).toEqual({ user: { name: 'new-name' } });
    expect(claims).toBe(2);
    expect(writes).toBe(1);
    expect(authorized).toBe('Bearer ' + token('next'));
  } finally {
    pipe.end();
  }
});

test('a reopened page can explicitly restore tools for the running turn with the original access only', async ({ page }) => {
  const { panel } = await open(page, { permissions: false, siteTools: true });
  let resume: Record<string, unknown> | null = null;
  await page.route('**/api/local-agent/bridges/pc-1/call', async (route) => {
    const { method, params } = JSON.parse(route.request().postDataJSON().payload);
    if (method === 'open') return route.fulfill({ json: { result: {
      agent: 'claude', sessionId: 's1', seq: 7, cwd: 'D:\\film', siteTools: true, siteAccess: 'read', running: true,
      runId: 'running', config: [mode], items: [], title: '原对话',
    } } });
    if (method === 'siteResume') {
      resume = params;
      return route.fulfill({ json: { result: { siteProtocol: 2, runId: 'running' } } });
    }
    return route.fallback();
  });
  await panel.getByText('桌面上的分镜讨论').click();
  const restore = panel.getByRole('button', { name: '在此页恢复网站工具' });
  await expect(restore).toBeVisible();
  expect(resume).toBeNull();
  await expect(panel.getByRole('button', { name: '网站权限：仅读取' })).toBeDisabled();
  await restore.click();
  await expect.poll(() => resume).toMatchObject({ siteMode: 'read', runId: 'running', sessionId: 's1', siteProtocol: 2 });
  await expect(restore).toBeHidden();
  expect(JSON.stringify(resume)).not.toContain('test-token');
});

test('managed local production hands off one signed plan and restores its live review card', async ({ page }) => {
  const { panel } = await open(page, { siteTools: true, permissions: false, library: true });
  await panel.getByText('桌面上的分镜讨论').click();
  const form = panel.locator('.local-agent .agent-composer');
  await form.getByRole('button', { name: '网站权限：关闭' }).click();
  await form.getByRole('option', { name: /全托管/ }).click();
  await form.getByRole('button', { name: '从素材库选择图片' }).click();
  const dialog = page.getByRole('dialog', { name: '从素材库选择图片' });
  await dialog.getByRole('button', { name: /旅人/ }).first().click();
  await dialog.getByRole('button', { name: /添加|插入/ }).last().click();
  const key = 'A'.repeat(43);
  const verify = new CommandVerifier(() => [key]);
  const events: unknown[] = [];
  const pipe = new StudioPipe((event: unknown) => events.push(event));
  let submitted = 0;
  const plan = { kind: 'generation_plan', actionId: 'act-managed', title: '山谷晨光', updatedAt: 2, status: 'running',
    autoFollow: true, autoExecute: true, totalCredits: 20, managedQuality: { threshold: 90 },
    directorBook: { cast: '蓝衣旅人', look: '清晨逆光' }, filmReview: { status: 'reviewing' },
    shots: [1, 2].map(i => ({ title: '旅人 ' + i, index: i-1, mediaType: 'video', taskType: 'text2video', duration: 5,
      credits: 10, references: [], attempt: 1, state: 'succeeded', prompt: '旅人穿过晨雾',
      quality: { status: 'passed', score: 95, reason: '主体清晰' }, run: { id: 'run-' + i, status: 'completed' } })) };
  await page.route('**/api/studio-agent/actions/act-managed', (route) => route.fulfill({ json: plan }));
  await page.route('**/api/studio-agent/managed-plans', (route) => {
    const body = route.request().postDataJSON();
    expect(body.brief).toBe('制作一条旅人短片');
    expect(body.referenceIds).toEqual(['portrait']);
    expect(body.requestId).not.toBe('from-model');
    submitted++;
    return route.fulfill({ json: plan });
  });
  await page.route('**/api/local-agent/events', (route) => route.fulfill({ contentType: 'text/event-stream',
    body: events.map(event => 'data: ' + JSON.stringify({ type: 'update', bridgeId: 'pc-1', event }) + '\n\n').join('') || ': ok\n\n' }));
  await page.route('**/api/local-agent/bridges/pc-1/call', async (route) => {
    const { payload, signature } = route.request().postDataJSON();
    const { method, params, signingKey } = verify.verify(payload, signature);
    if (method === 'prompt') {
      expect(params.siteMode).toBe('director');
      expect(params.text).toContain('direct_production');
      pipe.begin(params.siteTurn, signingKey, params.siteMode);
      return route.fulfill({ json: { result: { siteProtocol: 2, runId: 'running' } } });
    }
    if (method === 'siteSync') return route.fulfill({ json: { result: pipe.sync(params.turn, signingKey) } });
    if (method === 'siteClaim') return route.fulfill({ json: { result: pipe.claim(params, signingKey) } });
    if (method === 'siteResult') {
      pipe.answer(params, signingKey);
      return route.fulfill({ json: { result: {} } });
    }
    return route.fallback();
  });
  try {
    await form.getByRole('textbox').fill('制作一条旅人短片');
    await form.getByRole('textbox').press('Enter');
    await expect.poll(() => pipe.active?.mode).toBe('director');
    const task = pipe.request({ tool: 'studio_call', args: { operation: 'direct_production',
      body: { title: '山谷晨光', requestId: 'from-model', brief: '伪造指令', referenceIds: [] } } });
    await expect.poll(() => submitted, { timeout: 9000 }).toBe(1);
    expect((await task).result.actionId).toBe('act-managed');
    pipe.end();
    await expect(panel.locator('.agent-pinned-status')).toContainText('整片联审中');
    await panel.getByRole('button', { name: /山谷晨光/ }).first().click();
    await panel.locator('.director-review summary').click();
    await expect(panel.locator('.director-review')).toContainText('蓝衣旅人');
    await panel.getByRole('button', { name: '全部对话' }).click();
    await panel.getByText('桌面上的分镜讨论').click();
    await expect(panel.locator('.agent-pinned-status')).toContainText('整片联审中');
    expect(submitted).toBe(1);
  } finally {
    pipe.end();
  }
});

test('the director comes back with its own conversation when chosen', async ({ page }) => {
  const { panel } = await open(page);
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await selectModel(panel, '正常');
  await expect(panel.getByLabel('给 AI 导演发消息')).toBeVisible();
  await expect(panel.getByText('桌面上的分镜讨论')).toBeHidden();
});

test('the Windows studio keeps the chosen director model when starting a new chat', async ({ page }) => {
  await open(page);
  await page.goto('/?desktop=1#/create');
  await page.reload();
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
  const main = page.getByRole('main', { name: 'AI 导演' });
  await expect(main.getByText('桌面上的分镜讨论')).toBeVisible();
  await main.getByText('桌面上的分镜讨论').click();
  await expect(main.getByRole('button', { name: '全部对话' })).toBeVisible();
  await navigation.getByRole('button', { name: '新建会话' }).click();
  await expect(main.getByRole('button', { name: '导演模型：Claude Code' })).toBeVisible();
  await expect(main.getByLabel('给 Claude Code 发消息')).toHaveAttribute('placeholder', /开始新对话/);
  await selectModel(main, '正常');
  await expect(main.getByLabel('给 AI 导演发消息')).toBeVisible();
});
