import { expect, test, type Page } from '@playwright/test';

// Back navigation in the Windows client: 返回 always goes to the place a page was opened from.
const user = { id: 'browser-user', name: 'Browser User', email: 'browser@example.com', role: 'user', status: 'active', creditBalance: 10000 };
const policy = { maxFileBytes: { image: 10485760, video: 209715200, audio: 31457280 }, maxTotalBytes: 524288000, maxReferences: 60, maxLibraryAssets: 200 };

async function app(page: Page, options: { role?: string } = {}) {
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  const auth = { token: 'test-token', user: { ...user, role: options.role ?? user.role } };
  await page.addInitScript((session) => {
    if (!localStorage.getItem('test-initialized')) {
      localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
      localStorage.setItem('test-initialized', '1');
      localStorage.setItem('dreamina_studio_agent_open', '0');
      localStorage.setItem('dreamina_asset_library_open', '0');
    }
  }, auth);
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace('/api', '');
    const reply = (body: unknown) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    if (path === '/auth/refresh') return reply(auth);
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/billing/me') return reply({ balance: 10000, pricing: {}, transactions: [], packages: [] });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/agent/upload-policy') return reply(policy);
    if (path === '/submission-control') return reply({ paused: false });
    if (path === '/agent/events' || path === '/notifications/stream') {
      return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    }
    if (path === '/notifications' || path === '/agent/assets') return reply([]);
    if (path === '/agent/folders') return reply({ folders: [{ key: 'folder:unfiled', name: '未归档', runCount: 0, system: true }], unfiledKey: 'folder:unfiled' });
    // The profile's 管理素材库 link is part of the usage card, which renders once this loads.
    if (path === '/auth/me/usage') {
      const totals = { videos: 0, images: 0, creditsSpent: 0 };
      return reply({
        monthStart: 1796112000,
        month: totals,
        total: totals,
        storage: { libraryBytes: 0, libraryLimitBytes: 209715200, libraryCount: 0, libraryLimitCount: 200 },
      });
    }
    if (path === '/agent/history') return reply({ items: [], nextCursor: null, counts: { all: 0, single: 0, director: 0, failed: 0 }, total: 0 });
    if (path === '/agent/runs' && request.method() === 'GET') return reply([]);
    if (path === '/studio-agent/conversations') return reply([]);
    if (path === '/studio-agent/models') return reply({ uncensoredEnabled: false, uncensoredEligible: false });
    if (path === '/admin/users') return reply([]);
    return reply({});
  });
  return { errors };
}

test('Windows studio returns from 任务记录 to the AI 导演 view it was opened from', async ({ page }) => {
  const { errors } = await app(page);
  await page.goto('/?desktop=1#/create');
  const modes = page.getByRole('radiogroup', { name: '工作模式' });
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const prompt = page.getByRole('textbox', { name: '给 AI 导演发消息' });
  const back = page.getByRole('button', { name: '返回导演' });

  await modes.getByRole('radio', { name: '导演' }).click();
  await expect(prompt).toBeVisible();
  await navigation.getByRole('button', { name: '任务记录' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('任务记录');
  await expect(prompt).toBeHidden();
  await expect(back).toBeVisible();

  await back.click();
  await expect(prompt).toBeVisible();
  await expect(back).toHaveCount(0);
  await expect(modes.getByRole('radio', { name: '导演' })).toHaveAttribute('aria-checked', 'true');
  expect(errors).toEqual([]);
});

test('Windows studio returns to the AI 导演 view when the asset library it opened is closed', async ({ page }) => {
  const { errors } = await app(page);
  await page.goto('/?desktop=1#/create');
  const modes = page.getByRole('radiogroup', { name: '工作模式' });
  const navigation = page.getByRole('navigation', { name: '工作台导航' });
  const prompt = page.getByRole('textbox', { name: '给 AI 导演发消息' });

  await modes.getByRole('radio', { name: '导演' }).click();
  await expect(prompt).toBeVisible();
  await navigation.getByRole('button', { name: '打开资产库' }).click();
  await expect(page.getByRole('main', { name: '资产库' })).toBeVisible();
  await expect(page.getByRole('button', { name: '返回导演' })).toBeVisible();

  await navigation.getByRole('button', { name: '收起资产库' }).click();
  await expect(prompt).toBeVisible();
  await expect(page.getByRole('button', { name: '返回导演' })).toHaveCount(0);
  await expect(modes.getByRole('radio', { name: '导演' })).toHaveAttribute('aria-checked', 'true');
  expect(errors).toEqual([]);
});

test('Windows studio returns from an asset library opened on 个人中心 to that profile page, then to AI 导演', async ({ page }) => {
  const { errors } = await app(page);
  await page.goto('/?desktop=1#/create');
  const modes = page.getByRole('radiogroup', { name: '工作模式' });
  const prompt = page.getByRole('textbox', { name: '给 AI 导演发消息' });

  await modes.getByRole('radio', { name: '导演' }).click();
  await expect(prompt).toBeVisible();
  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '账号与偏好' }).click();
  await expect(page.getByRole('button', { name: '返回导演' })).toBeVisible();

  await page.getByRole('button', { name: '管理素材库' }).click();
  await expect(page.getByRole('main', { name: '资产库' })).toBeVisible();
  await page.getByRole('button', { name: '返回个人中心' }).click();
  await expect(page.locator('.dt-subpage')).toBeVisible();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');

  await page.getByRole('button', { name: '返回导演' }).click();
  await expect(prompt).toBeVisible();
  await expect(page.getByRole('button', { name: '返回导演' })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('Windows studio returns from 积分中心 to 个人中心, then to the workspace', async ({ page }) => {
  const { errors } = await app(page);
  await page.goto('/?desktop=1#/create');
  const prompt = page.locator('.single-composer').getByRole('textbox', { name: /提示词/ });

  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '账号与偏好' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
  await page.getByRole('button', { name: '充值' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('积分中心');
  await expect(page.getByRole('button', { name: '返回个人中心' })).toBeVisible();

  await page.getByRole('button', { name: '返回个人中心' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
  await expect(page.getByRole('button', { name: '返回创作台' })).toBeVisible();

  await page.getByRole('button', { name: '返回创作台' }).click();
  await expect(prompt).toBeVisible();
  expect(errors).toEqual([]);
});

test('Windows studio walks back from 管理后台 through 个人中心 to the workspace', async ({ page }) => {
  const { errors } = await app(page, { role: 'admin' });
  await page.goto('/?desktop=1#/create');
  const prompt = page.locator('.single-composer').getByRole('textbox', { name: /提示词/ });

  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '账号与偏好' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');

  await page.locator('.dt-titlebar').getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '管理后台' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('管理后台');
  // The admin page was opened from 个人中心, so 返回 goes there rather than to 创作台.
  await expect(page.getByRole('button', { name: '返回个人中心' })).toBeVisible();

  await page.getByRole('button', { name: '返回个人中心' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
  await page.getByRole('button', { name: '返回创作台' }).click();
  await expect(prompt).toBeVisible();
  expect(errors).toEqual([]);
});

const testWithScrollbars = test.extend({
  launchOptions: async ({ launchOptions }, use) => {
    await use({ ...launchOptions, ignoreDefaultArgs: ['--hide-scrollbars'] });
  },
});

testWithScrollbars('Windows admin keeps the wide user table scrollable inside a window', async ({ page }) => {
  const { errors } = await app(page, { role: 'admin' });
  await page.setViewportSize({ width: 1180, height: 640 });
  const users = Array.from({ length: 79 }, (_, index) => ({
    ...user, id: `user-${index}`, name: `Test user ${index}`, createdAt: 1800000000 - index,
  }));
  await page.route('**/api/admin/users', (route) => route.fulfill({ json: users }));
  await page.goto('/?desktop=1#/admin');
  await page.getByRole('button', { name: '用户管理', exact: true }).click();
  const table = page.getByRole('region', { name: '用户列表' });
  await expect(table.getByText('Test user 24', { exact: true })).toBeAttached();
  const next = page.getByRole('navigation', { name: '用户翻页' }).getByRole('button', { name: '下一页' });
  await expect(next).toBeInViewport();
  const before = await table.evaluate((element) => {
    const bounds = element.getBoundingClientRect();
    const trackLeft = bounds.left + element.clientLeft;
    const trackTop = bounds.top + element.clientTop + element.clientHeight;
    return {
      bottom: bounds.bottom,
      availableX: element.scrollWidth - element.clientWidth,
      availableY: element.scrollHeight - element.clientHeight,
      thumbX: trackLeft + element.clientWidth ** 2 / element.scrollWidth / 2,
      trackEnd: trackLeft + element.clientWidth - 2,
      scrollbarY: (trackTop + bounds.bottom - element.clientTop) / 2,
    };
  });
  expect(before.bottom).toBeLessThan(640);
  expect(before.availableX).toBeGreaterThan(0);
  expect(before.availableY).toBeGreaterThan(0);
  await page.mouse.move(before.thumbX, before.scrollbarY);
  await page.mouse.down();
  await page.mouse.move(before.trackEnd, before.scrollbarY, { steps: 8 });
  await page.mouse.up();
  await expect.poll(() => table.evaluate((element) => element.scrollLeft)).toBeGreaterThanOrEqual(before.availableX - 1);
  await table.evaluate((element) => { element.scrollTop = element.scrollHeight; });
  const lastAction = table.locator('.user-row').last().getByRole('button', { name: '加积分' });
  await expect(lastAction).toBeInViewport();
  for (const first of [25, 50, 75]) {
    await next.click();
    await expect(table.getByText(`Test user ${first}`, { exact: true })).toBeInViewport();
    await expect.poll(() => table.evaluate(el => el.scrollTop + el.scrollLeft)).toBe(0);
  }
  await expect(next).toBeDisabled();
  await expect(table.getByText('Test user 78', { exact: true })).toBeAttached();
  await lastAction.scrollIntoViewIfNeeded();
  await expect(lastAction).toBeInViewport();
  await lastAction.click();
  await expect(page.getByRole('dialog', { name: 'Test user 78' })).toBeVisible();
  expect(errors).toEqual([]);
});

test('Windows studio walks from 管理后台 back through 个人中心 to the AI 导演 conversation', async ({ page }) => {
  const { errors } = await app(page, { role: 'admin' });
  await page.goto('/?desktop=1#/create');
  const modes = page.getByRole('radiogroup', { name: '工作模式' });
  const prompt = page.getByRole('textbox', { name: '给 AI 导演发消息' });

  await modes.getByRole('radio', { name: '导演' }).click();
  await expect(prompt).toBeVisible();
  await page.getByRole('navigation', { name: '工作台导航' }).getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '账号与偏好' }).click();
  await expect(page.getByRole('button', { name: '返回导演' })).toBeVisible();

  await page.locator('.dt-titlebar').getByRole('button', { name: '设置' }).click();
  await page.getByRole('button', { name: '管理后台' }).click();
  await expect(page.getByRole('button', { name: '返回个人中心' })).toBeVisible();

  await page.getByRole('button', { name: '返回个人中心' }).click();
  await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
  await page.getByRole('button', { name: '返回导演' }).click();
  await expect(prompt).toBeVisible();
  await expect(modes.getByRole('radio', { name: '导演' })).toHaveAttribute('aria-checked', 'true');
  expect(errors).toEqual([]);
});
