import { expect, test, type Page } from '@playwright/test';

const pricing = {
  zexiCreditsPerYuan: 21, zexiMinimumCredits: 10, creditYuanHint: 0.1,
  videoModels: {}, imageModels: {}, videoResolutionMultipliers: {}, imageUpscale: {},
};
const restricted = 'zexi_minimax-h3-high-768p';

async function mockApp(page: Page, role = 'user') {
  const auth = { token: 'mock-token', user: { id: 'mock', role, name: '测试', status: 'active', creditBalance: 10000 } };
  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
    localStorage.setItem('dreamina_studio_agent_open', '0');
    localStorage.setItem('dreamina_asset_library_open', '0');
  }, auth);
  const responses: Record<string, unknown> = {
    '/auth/refresh': auth, '/health': { status: 'alive' }, '/notifications': [],
    '/admin/users': [], '/admin/credit-transactions': [], '/admin/agent/runs': [], '/admin/pricing': pricing,
    '/admin/studio-agent/instructions': { instructions: '测试' },
    '/agent/upload-policy': { maxFileBytes: { image: 10485760, video: 209715200, audio: 31457280 }, maxTotalBytes: 524288000, maxReferences: 70, maxLibraryAssets: 200 },
    '/admin/providers/status': { minimax: {}, ark: {}, comfyui: { queued: 0, running: [] } },
    '/billing/me': { balance: 10000, pricing, transactions: [], packages: [] },
    '/models/availability': { enabled: { zexi_happywan: true }, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 },
    '/agent/assets': [], '/agent/runs': [], '/agent/folders': { folders: [] },
    '/agent/history': { items: [], counts: { all: 0, single: 0, director: 0, failed: 0 }, total: 0 },
  };
  await page.route('**/api/**', (route) => {
    const path = new URL(route.request().url()).pathname.slice(4);
    if (path === '/agent/events' || path === '/notifications/stream') return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    return route.fulfill({ json: responses[path] ?? {} });
  });
}

test('composer menus stay below the trigger across group changes and short windows', async ({ page }) => {
  await mockApp(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考' }).click();
  const trigger = page.getByRole('button', { name: /^模型：/ });
  const menu = page.locator('.single-choice-menu.model');
  await trigger.click();
  const top = (await menu.boundingBox())!.y;
  const triggerBox = (await trigger.boundingBox())!;
  expect(top).toBeGreaterThan(triggerBox.y + triggerBox.height);
  await page.getByRole('menuitem', { name: /泽西/ }).click();
  await expect(menu).toHaveAttribute('data-placement', 'below');
  expect((await menu.boundingBox())!.y).toBe(top);
  await page.setViewportSize({ width: 1280, height: 620 });
  await expect.poll(async () => {
    const box = (await menu.boundingBox())!;
    return box.y + box.height;
  }).toBeLessThanOrEqual(620);
  const shortTop = (await menu.boundingBox())!.y;
  const list = page.getByRole('listbox', { name: /泽西/ });
  await list.getByRole('option').first().press('End');
  await expect(list.getByRole('option').last()).toBeInViewport({ ratio: 0.95 });
  await page.keyboard.press('ArrowLeft');
  await expect(page.getByRole('menuitem', { name: /泽西/ })).toBeFocused();
  expect((await menu.boundingBox())!.y).toBe(shortTop);
  await page.getByRole('menuitem', { name: /即梦新版/ }).click();
  expect((await menu.boundingBox())!.y).toBe(shortTop);
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /^生成参数：/ }).click();
  await expect(page.getByRole('dialog', { name: '生成参数' })).toHaveAttribute('data-placement', 'below');
});

test('Zexi series filters work in a phone sheet without losing the provider icon or the selection', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await mockApp(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考' }).click();
  const trigger = page.getByRole('button', { name: /^模型：/ });
  await trigger.click();
  const provider = page.getByRole('menuitem', { name: /泽西/ });
  const logo = await provider.locator('img').getAttribute('src');
  expect(logo).toBeTruthy();
  await provider.click();
  const menu = page.locator('.single-choice-menu.model');
  await expect(menu).toHaveCSS('position', 'fixed');
  const options = page.getByRole('listbox', { name: /泽西/ }).getByRole('option');
  await expect(options.first()).toContainText('HappyWan 标准版');
  await expect(options.locator('img')).toHaveCount(24);
  const filters = page.getByRole('group', { name: '模型系列' });
  await filters.getByRole('button', { name: 'MiniMax' }).click();
  await expect(options).toHaveCount(7);
  await expect(options.first()).toHaveAttribute('aria-disabled', 'true');
  await filters.getByRole('button', { name: 'HappyWan' }).click();
  await expect(options).toHaveCount(2);
  await options.first().click();
  await expect(trigger.locator('img')).toHaveAttribute('src', logo!);
  await trigger.click();
  await provider.click();
  await expect(options).toHaveCount(24);
  await expect(options.first()).toHaveAttribute('aria-selected', 'true');
});

test('Zexi model menu shows restricted entries and quotes a listed HappyWan clip up to 45 seconds', async ({ page }) => {
  await mockApp(page);
  await page.goto('/#/create');
  await page.getByRole('tab', { name: '全能参考' }).click();
  await page.getByRole('button', { name: /^模型：/ }).click();
  await page.getByRole('menuitem', { name: /泽西/ }).click();
  const options = page.getByRole('listbox', { name: /泽西/ }).getByRole('option');
  await expect(options).toHaveCount(24);
  const maintenance = options.filter({ hasText: 'MiniMax H3 高质版' });
  await expect(maintenance).toHaveAttribute('aria-disabled', 'true');
  await expect(maintenance).toContainText('官网维护中');
  await options.filter({ hasText: 'HappyWan 标准版' }).click();
  await expect(page.locator('.single-submit-cost')).toHaveAttribute('title', /本条 32 积分/);
  await page.getByRole('button', { name: /^生成参数：/ }).click();
  const slider = page.getByRole('slider', { name: '视频时长（秒）' });
  await expect(slider).toHaveAttribute('max', '45');
  await slider.press('End');
  await expect(page.locator('.single-submit-cost')).toHaveAttribute('title', /本条 284 积分/);
});

test('Zexi admin key is write-only and entitlement queries send only the saved group', async ({ page }) => {
  await mockApp(page, 'super_admin');
  const path = '**/api/admin/providers/zexi';
  const mockKey = 'dummy-local-test-only';
  let configured = false;
  let checks = 0;
  let initialLoad = true;
  await page.route(path, (route) => {
    if (initialLoad) return route.fulfill({ json: {} });
    if (route.request().method() === 'PUT') {
      expect(route.request().postDataJSON()).toEqual(configured ? { group: 'default', clearApiKey: true } : { group: 'default', apiKey: mockKey });
      configured = !configured;
    }
    return route.fulfill({ json: { configured, maxConcurrency: 2, groups: [
      { group: 'select', label: '特价', configured: false, models: [], allowedModels: null },
      { group: 'default', label: '默认', configured, source: configured ? 'admin' : 'none', models: [restricted], allowedModels: null },
    ] } });
  });
  await page.route(path + '/check', (route) => {
    expect(route.request().method()).toBe('POST');
    expect(route.request().postDataJSON()).toEqual({ group: 'default' });
    checks += 1;
    return route.fulfill({ json: checks === 1 ? { ok: true, message: '匹配成功', allowedModels: [restricted] }
      : { ok: false, message: '没有模型权限', allowedModels: [] } });
  });
  await page.goto('/#/admin');
  await page.getByRole('button', { name: '服务配置', exact: true }).click();
  await page.getByRole('tab', { name: '第三方通道' }).click();
  await expect(page.getByText(/未读取到泽西分组/)).toBeVisible();
  initialLoad = false;
  await page.getByRole('button', { name: '刷新泽西状态' }).click();
  await page.getByLabel('泽西密钥分组').selectOption('default');
  const form = page.locator('form').filter({ hasText: '泽西密钥分组' });
  const key = form.getByLabel(/泽西 API Key/);
  const query = form.getByRole('button', { name: '查询模型权限' });
  await expect(query).toBeDisabled();
  await expect(key).toHaveAttribute('type', 'password');
  await key.fill(mockKey);
  await form.getByRole('button', { name: '保存密钥' }).click();
  await expect(key).toHaveValue('');
  await expect(form).toContainText('默认禁用');
  await query.click();
  await expect(form).toContainText('已授权');
  await query.click();
  await expect(form).toContainText('未授权');
  await form.getByRole('button', { name: '清除密钥' }).click();
  await expect(query).toBeDisabled();
  await expect(form).not.toContainText(mockKey);
  await expect(form.getByRole('button', { name: '清除密钥' })).toHaveCount(0);
});
