import { createHmac } from 'node:crypto';
import { expect, test, type Page } from '@playwright/test';

const user = { id: 'browser-user', name: 'Browser User', email: 'browser@example.com', role: 'user', status: 'active', creditBalance: 10000 };
const agents = [{ id: 'claude', name: 'Claude Code', problem: '', images: true, history: true }, { id: 'codex', name: 'Codex', problem: '', images: true, history: true }];
const bridge = { id: 'pc-1', name: '书房电脑', platform: 'win32', createdAt: 1, online: true, version: '1.0.0', agents };
const mode = { id: 'mode', name: 'Mode', category: 'mode', value: 'default', options: [{ value: 'default', name: 'Manual', description: '' }, { value: 'plan', name: 'Plan', description: '' }] };

/** The page with a fake site; `calls` collects what the browser asked the computer to do. */
async function open(page: Page, { paired = true, cwd = 'D:\\film', permissions = true, siteTools = false, role = 'user' } = {}) {
  const account = { ...user, role };
  const calls: { method: string; params: Record<string, unknown> }[] = [];
  let connected = paired;
  await page.addInitScript(({ user, paired }) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify({ token: 'test-token', user }));
    localStorage.setItem('dreamina_studio_agent_open', '1');
    localStorage.setItem('dreamina_asset_library_open', '0');
    if (paired) localStorage.setItem('dreamina_local_agent_keys', JSON.stringify({ 'browser-user:pc-1': 'A'.repeat(43) }));
  }, { user: account, paired });
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace('/api', '');
    const reply = (json: unknown) => route.fulfill({ json });
    if (path === '/auth/refresh') return reply({ token: 'test-token', user: account });
    if (path === '/billing/me') return reply({ balance: 10000, pricing: null, transactions: [], packages: [] });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/agent/folders') return reply({ folders: [], unfiledKey: 'folder:unfiled' });
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/submission-control') return reply({ paused: false });
    if (path === '/agent/upload-policy') return reply({ maxFileBytes: { image: 1, video: 1, audio: 1 }, maxTotalBytes: 1, maxReferences: 80, maxLibraryAssets: 200 });
    if (path === '/agent/history') return reply({ items: [], nextCursor: null, counts: { all: 0, single: 0, director: 0, failed: 0 }, total: 0 });
    if (['/notifications', '/agent/assets', '/agent/runs', '/studio-agent/conversations'].includes(path)) return reply([]);
    if (path.endsWith('/stream') || path === '/agent/events') return route.fulfill({ contentType: 'text/event-stream', body: ': ok\n\n' });
    if (path === '/local-agent/bridges') return reply({ bridges: connected ? [bridge] : [] });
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
      if (method === 'sessions') return reply({ result: { folders: ['D:\\film'], agent: agents[0], sessions: [{ sessionId: 's1', cwd: 'D:\\film', title: '桌面上的分镜讨论', updatedAt: null }] } });
      if (method === 'open') return reply({ result: { agent: 'claude', sessionId: 's1', seq: 7, cwd, siteTools, title: '桌面上的分镜讨论', running: false, images: true,
        config: [mode], commands: [{ name: 'compact', description: '压缩上下文' }], usage: null, resumeCommand: 'claude --resume s1',
        items: [{ id: 'u', type: 'user', text: calls.findLast((item) => item.method === 'prompt')?.params.text || '写第一镜' },
          { id: 'a', type: 'assistant', text: '好的：\n\n```\n雨夜街头，慢推镜头\n```' }] } });
      return reply({ result: {} });
    }
    return reply({});
  });
  await page.goto('/workspace');
  const panel = page.locator('.studio-agent-panel');
  await panel.getByRole('button', { name: '我的 agent' }).click();
  return { panel, calls };
}

test('connects a computer with one command and remembers the choice', async ({ page }) => {
  const { panel } = await open(page, { paired: false });
  await panel.getByRole('button', { name: '获取连接命令' }).click();
  const command = panel.locator('.local-agent-command code');
  await panel.getByRole('button', { name: 'Windows', exact: true }).click();
  await expect(command).toHaveText(/^irm .+\/downloads\/dreamina-agent-bridge\.mjs .+ --server http:\/\/127\.0\.0\.1:4178\/api --code ABCDEFGH2345\.[\w-]{43}$/);
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await page.reload();
  await expect(panel.getByRole('button', { name: '我的 agent' })).toHaveAttribute('aria-pressed', 'true');
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
});

test('a blocked clipboard offers manual copy and an expired pairing hides the command even when polling fails', async ({ page }) => {
  const { panel } = await open(page, { paired: false });
  await page.evaluate(() => Object.defineProperty(navigator, 'clipboard', { value: undefined }));
  await page.route('**/api/local-agent/pairings', route => route.fulfill({
    json: { id: 'offline', code: 'ABCDEFGH2345', expiresIn: 3 },
  }));
  await page.route('**/api/local-agent/pairings/offline', route => route.abort());
  await panel.getByRole('button', { name: '获取连接命令' }).click();
  await panel.getByRole('button', { name: '复制命令' }).click();
  const manual = panel.getByLabel('复制失败，请手动复制命令');
  await expect(manual).toHaveValue(/--code ABCDEFGH2345/);
  await expect(panel.getByText('上一个连接码已过期。')).toBeVisible({ timeout: 7000 });
  await expect(manual).toHaveCount(0);
  await expect(panel.locator('.local-agent-command')).toHaveCount(0);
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

test('the director comes back with its own conversation when chosen', async ({ page }) => {
  const { panel } = await open(page);
  await expect(panel.getByText('桌面上的分镜讨论')).toBeVisible();
  await panel.getByRole('button', { name: 'AI 导演', exact: true }).click();
  await expect(panel.getByLabel('给 AI 导演发消息')).toBeVisible();
  await expect(panel.getByText('桌面上的分镜讨论')).toBeHidden();
});

test('the Windows studio offers the same agents, and its new-chat button returns to the director', async ({ page }) => {
  await open(page);
  await page.goto('/?desktop=1#/create');
  await page.reload();
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
  const main = page.getByRole('main', { name: 'AI 导演' });
  await expect(main.getByText('桌面上的分镜讨论')).toBeVisible();
  await navigation.getByRole('button', { name: '新建会话' }).click();
  await expect(main.getByLabel('给 AI 导演发消息')).toBeVisible();
});
