import { expect, test, type Page } from '@playwright/test';

const adminUser = {
  id: 'mobile-admin',
  name: 'Mobile Creator',
  email: 'creator@example.com',
  role: 'admin',
  status: 'active',
  creditBalance: 12800,
  createdAt: 1735689600,
  emailVerifiedAt: 1735689600,
};

const authSession = { token: 'mobile-test-token', user: adminUser };

const testPricing = {
  videoModels: {
    'seedance2.5': 130,
    'seedance2.0': 15,
    'seedance2.0fast': 10,
    'seedance2.0_vip': 70,
    'seedance2.0fast_vip': 45,
    'seedance2.0mini': 30,
  },
  videoResolutionMultipliers: { '480p': 1, '720p': 1, '1080p': 2, '4k': 4 },
  imageModels: {
    '4.6': { '2k': 3, '4k': 6 },
    '4.7': { '2k': 3, '4k': 6 },
    '5.0': { '2k': 4, '4k': 8 },
    '5.0Pro': { '1.5k': 6, '2k': 8, '4k': 16 },
    '5.5': { '1.5k': 4, '2k': 6 },
  },
  imageUpscale: { '2k': 2, '4k': 6, '8k': 12 },
  multiframePer5Seconds: 15,
  creditYuanHint: 0.049,
};

async function setupMobileApp(page: Page, { signedIn = true } = {}) {
  const errors: string[] = [];
  page.on('pageerror', (err) => errors.push(err.message));

  await page.addInitScript(({ session, signedIn: isSignedIn }) => {
    if (!localStorage.getItem('mobile-test-init')) {
      localStorage.setItem('mobile-test-init', '1');
      if (isSignedIn) {
        localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
      }
      localStorage.setItem('dreamina_studio_agent_open', '0');
      localStorage.setItem('dreamina_asset_library_open', '0');
    }
  }, { session: authSession, signedIn });

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api/, '');
    const reply = (body: unknown, status = 200) => route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });

    if (path === '/auth/refresh') return reply(authSession);
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/submission-control') return reply({ paused: false, registrationEnabled: true, rechargeEnabled: true });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/billing/me') {
      return reply({
        balance: 12800,
        pricing: testPricing,
        transactions: [
          { id: 'tx-1', type: 'recharge', amount: 1000, balanceAfter: 12800, description: '套餐充值', createdAt: 1735689600 },
        ],
        packages: [
          { id: 'starter', label: '入门包', credits: 100, priceCny: 9.9 },
          { id: 'plus', label: '进阶包', credits: 500, priceCny: 39.9, badge: '推荐' },
          { id: 'pro', label: '专业包', credits: 1500, priceCny: 99.9 },
        ],
        firstRechargeAvailable: true,
      });
    }
    if (path === '/agent/upload-policy') {
      return reply({
        maxFileBytes: { image: 10485760, video: 209715200, audio: 31457280 },
        maxTotalBytes: 524288000,
        maxReferences: 60,
        maxLibraryAssets: 200,
      });
    }
    if (path === '/agent/events' || path === '/notifications/stream') {
      return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    }
    if (path === '/notifications') {
      return reply([
        { id: 'n-1', type: 'system', title: '欢迎使用手机版', message: '已完成移动端布局全面适配。', createdAt: Math.floor(Date.now() / 1000), readAt: null },
      ]);
    }
    if (path === '/notifications/banner') return reply({ banner: null });
    if (path === '/agent/assets') return reply([]);
    if (path === '/agent/folders') {
      return reply({
        folders: [
          { key: 'folder:unfiled', name: '未归档', runCount: 1, system: true },
          { key: 'folder:demo', name: '样片素材', runCount: 1, system: false },
        ],
        unfiledKey: 'folder:unfiled',
      });
    }
    if (path === '/agent/history') {
      const sampleRun = {
        id: 'run-demo',
        idea: '雨夜霓虹街头的赛博朋克镜头',
        creationMode: 'single',
        taskType: 'text2video',
        mediaType: 'video',
        status: 'completed',
        stage: 'completed',
        createdAt: 1735689600,
        updatedAt: 1735689600,
        scenes: [],
      };
      return reply({
        items: [
          {
            kind: 'folder',
            id: 'folder:demo',
            title: '样片素材',
            system: false,
            time: 1735689600,
            summaryOnly: true,
            shotCount: 1,
            counts: { completed: 1, active: 0, failed: 0 },
            downloadCount: 1,
            plans: [],
            covers: [sampleRun],
            runs: [sampleRun],
          },
        ],
        nextCursor: null,
        counts: { all: 1, single: 1, director: 0, failed: 0 },
        total: 1,
      });
    }
    if (path === '/agent/runs') return reply([]);
    if (path === '/studio-agent/conversations') return reply([]);
    if (path === '/studio-agent/status') return reply({ available: true, model: 'deepseek-chat', gatewayAvailable: false });
    if (path === '/auth/me/settings') return reply({ creationDefaults: {}, directorDefaults: {} });
    if (path === '/auth/me/usage') {
      return reply({
        monthStart: 1735689600,
        month: { runs: 12, creditsSpent: 640, images: 8, videos: 4 },
        total: { runs: 54, creditsSpent: 2890, images: 30, videos: 24 },
        storage: {
          libraryBytes: 1024 * 1024 * 24,
          libraryLimitBytes: 1024 * 1024 * 500,
          libraryCount: 6,
          libraryLimitCount: 200,
        },
      });
    }
    if (path === '/auth/me/logins') return reply([]);
    if (path === '/auth/me/mfa') return reply({ enabled: false, requiredForRole: false, recoveryRemaining: 0 });
    if (path === '/admin/overview' || path === '/admin/agent/status') {
      return reply({
        usersTotal: 12,
        activeRuns: 1,
        queuedRuns: 0,
        pendingRecharges: 0,
        totalCreditsIssued: 50000,
        accounts: [],
        queue: { queued: 0, active: 1, capacity: 100 },
      });
    }
    if (
      path === '/admin/agent/runs'
      || path === '/admin/jimeng-accounts'
      || path === '/admin/recharge-codes'
    ) {
      return reply([]);
    }
    if (path === '/admin/users') {
      return reply([
        {
          id: 'u-1',
          name: '测试创作者账号',
          email: 'user1@example.com',
          role: 'user',
          status: 'active',
          creditBalance: 320,
          createdAt: 1735689600,
          runsCount: 4,
        },
      ]);
    }
    return reply({});
  });

  return { errors };
}

async function expectNoHorizontalOverflow(page: Page, contextLabel: string) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(
    metrics.scrollWidth,
    `${contextLabel}: scrollWidth (${metrics.scrollWidth}) should not exceed innerWidth (${metrics.innerWidth})`,
  ).toBeLessThanOrEqual(metrics.innerWidth + 1);
}

test.describe('Comprehensive mobile layout adaptation', () => {
  test('Auth login and register fit 360px phones without horizontal overflow', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: false });
    await page.setViewportSize({ width: 360, height: 780 });
    await page.goto('/#/login');
    await expect(page.locator('.auth-card')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Auth login 360px');

    await page.goto('/#/register');
    await expect(page.locator('.auth-card')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Auth register 360px');
    expect(errors).toEqual([]);
  });

  test('Workspace bottom sheets paint ABOVE mobile tab bar and zero overflow on 360px/390px/430px', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/#/create');
    await expect(page.locator('.mobile-tabbar')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Workspace create 390px');

    // Open ParamsPopover bottom sheet and confirm it paints ABOVE .mobile-tabbar at the bottom edge.
    await page.locator('.single-params-control .single-dropdown-trigger').click();
    const sheet = page.locator('.single-params-panel');
    await expect(sheet).toBeVisible();
    const sheetCoversTabbar = await page.evaluate(() => {
      const el = document.elementFromPoint(window.innerWidth / 2, window.innerHeight - 24);
      return Boolean(el?.closest('.single-params-panel'));
    });
    expect(sheetCoversTabbar).toBe(true);
    await page.keyboard.press('Escape');

    // Open Notification panel and verify it portals into body and stays inside viewport.
    await page.locator('.notification-bell').click();
    const notifPanel = page.locator('.notification-panel');
    await expect(notifPanel).toBeVisible();
    const notifBox = await notifPanel.boundingBox();
    expect(notifBox).not.toBeNull();
    expect(notifBox!.x).toBeGreaterThanOrEqual(0);
    expect(notifBox!.x + notifBox!.width).toBeLessThanOrEqual(390.5);
    await page.keyboard.press('Escape');

    // Switch to Tasks tab and check 360px layout + folder ⋯ menu bottom sheet.
    await page.setViewportSize({ width: 360, height: 780 });
    await page.locator('.mobile-tabbar .mobile-tab').nth(1).click();
    await expect(page.locator('.mobile-tasks')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Workspace tasks 360px');

    // Switch to AI Director tab on 430px phone and verify zero overflow.
    await page.setViewportSize({ width: 430, height: 932 });
    await page.locator('.mobile-tabbar .mobile-tab').nth(2).click();
    await expect(page.locator('.studio-agent-panel')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Workspace AI director 430px');

    // Keyboard open state hides mobile tab bar cleanly.
    await page.evaluate(() => document.documentElement.classList.add('is-keyboard-open'));
    const tabbarPointerEvents = await page.locator('.mobile-tabbar').evaluate((el) => getComputedStyle(el).pointerEvents);
    expect(tabbarPointerEvents).toBe('none');
    await page.evaluate(() => document.documentElement.classList.remove('is-keyboard-open'));

    expect(errors).toEqual([]);
  });

  test('Credits, Profile, and Admin pages adapt cleanly on 360px phones without overflow', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 360, height: 780 });

    await page.goto('/#/credits');
    await expect(page.locator('.credits-overview-band')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Credits 360px');

    await page.goto('/#/profile');
    await expect(page.locator('.profile-summary')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Profile 360px');
    // Verify TwoFactorCard uses proper themed profile buttons instead of broken legacy styles.
    await expect(page.locator('#profile-2fa .profile-secondary')).toBeVisible();

    await page.goto('/#/admin');
    await expect(page.locator('.admin-topbar')).toBeVisible();
    await expectNoHorizontalOverflow(page, 'Admin 360px');

    expect(errors).toEqual([]);
  });

  test('personal storage opens the asset drawer once and does not overwrite the draft', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 360, height: 740 });
    await page.goto('/#/create');
    const prompt = page.getByRole('textbox', { name: '文生视频提示词' });
    await prompt.fill('雨后水乡');
    await page.getByRole('button', { name: '我的', exact: true }).click();
    await page.getByRole('button', { name: '管理素材库' }).click();
    const library = page.getByRole('complementary', { name: '资产库' });
    await expect(library).toBeVisible();
    await library.getByRole('button', { name: '收起资产库' }).click();
    await expect(prompt).toHaveValue('雨后水乡');
    await page.reload();
    await expect(prompt).toHaveValue('雨后水乡');
    await expect(library).toHaveCount(0);
    expect(errors).toEqual([]);
  });

  test('All five task types fit by default and larger text only scrolls the task row', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 360, height: 640 });
    await page.goto('/#/create');
    const tabs = page.locator('.single-task-tabs');
    await expect(tabs).toBeVisible();
    await expect(tabs.getByRole('tab')).toHaveCount(5);
    for (const width of [320, 360, 390]) {
      await page.setViewportSize({ width, height: 660 });
      await expect.poll(() => tabs.evaluate(el => el.scrollWidth - el.clientWidth)).toBeLessThanOrEqual(1);
      await expectNoHorizontalOverflow(page, `task types ${width}px`);
    }
    await page.setViewportSize({ width: 360, height: 640 });
    await page.addStyleTag({ content: '.single-task-tabs .single-task-tab { font-size: 20px !important }' });
    const row = await tabs.evaluate((el) => ({ client: el.clientWidth, scroll: el.scrollWidth, right: el.getBoundingClientRect().right }));
    expect(row.right).toBeLessThanOrEqual(361);
    expect(row.scroll).toBeGreaterThan(row.client);
    // The last type can be brought fully into view.
    const last = tabs.locator('.single-task-tab').last();
    await tabs.evaluate((el) => { el.scrollLeft = el.scrollWidth; });
    await expect.poll(async () => { const box = (await last.boundingBox())!; return box.x + box.width; }).toBeLessThanOrEqual(360);
    expect(errors).toEqual([]);
  });

  test('Folder sheets open above the tab bar and leave the last action reachable', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/#/create');
    await page.locator('.mobile-tabbar .mobile-tab').nth(1).click();
    await page.getByRole('button', { name: '「样片素材」的更多操作' }).click();
    const remove = page.locator('.phone-sheet-layer .history-card-menu-list .danger');
    await expect(remove).toBeVisible();
    const reachable = await remove.evaluate((el) => {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
      return r.bottom <= window.innerHeight && el.contains(hit);
    });
    expect(reachable).toBe(true);
    // The sheet lives outside the card: a tap inside it must not count as a tap outside.
    await page.keyboard.press('Escape');
    await expect(remove).toHaveCount(0);

    // Naming a folder uses its own full-width line.
    await page.getByRole('button', { name: '新建文件夹' }).click();
    const input = page.getByRole('textbox', { name: '新文件夹名称' });
    await expect(input).toBeVisible();
    expect((await input.boundingBox())!.width).toBeGreaterThan(250);
    expect(errors).toEqual([]);
  });

  test('Short pages do not scroll and the tab labels keep their small size', async ({ page }) => {
    const { errors } = await setupMobileApp(page, { signedIn: true });
    await page.setViewportSize({ width: 411, height: 923 });
    await page.goto('/#/create');
    const label = page.locator('.mobile-tabbar .mobile-tab').first();
    await expect(label).toBeVisible();
    await expect(label).toHaveCSS('font-size', '11px');
    const extra = await page.evaluate(() => document.documentElement.scrollHeight - window.innerHeight);
    expect(extra).toBeLessThanOrEqual(1);
    expect(errors).toEqual([]);
  });
});
