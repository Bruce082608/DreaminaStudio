import { expect, test, type Page } from '@playwright/test';

// Pictures of the desktop client for reviewing its look, not regressions. They only run when
// DESKTOP_SCREENSHOTS names a folder (see .github/workflows/desktop-screenshots.yml), all data is made up.
const output = process.env.DESKTOP_SCREENSHOTS || '';
test.skip(!output, 'Set DESKTOP_SCREENSHOTS to a folder to take the pictures.');

const user = { id: 'browser-user', name: '林间', email: 'browser@example.com', role: 'admin', status: 'active', creditBalance: 8640 };
const now = Math.floor(Date.now() / 1000);
const run = (id: string, idea: string, hoursAgo: number, extra: Record<string, unknown> = {}) => ({
  id, idea, creationMode: 'single', taskType: 'text2image', mediaType: 'image', status: 'completed', stage: 'completed',
  jimengModel: '5.0', ratio: '16:9', resolution: '2k', createdAt: now - hoursAgo * 3600, updatedAt: now - hoursAgo * 3600,
  previewUrl: `/shot-${id}.svg`, scenes: [{ status: 'completed', mediaUrls: [`/shot-${id}.svg`] }], ...extra,
});
const runs = [
  run('a', '海边长镜头，傍晚逆光', 0.1, { taskType: 'text2video', mediaType: 'video', status: 'generating', stage: 'jimeng_generating', progress: 45, previewUrl: '', scenes: [] }),
  run('b', '雨后街道的电影海报', 2),
  run('c', '晨雾中的石桥，远处有一盏灯', 5),
  run('d', '沙漠公路上的旧皮卡', 26),
  run('e', '雪山脚下的木屋', 50),
];
const folders = [
  { key: 'folder:unfiled', name: '未归档', runCount: 3, system: true },
  { key: 'folder:film', name: '晨雾短片', runCount: 6 },
];
const conversations = [
  { id: 'chat-1', title: '晨雾短片分镜', updatedAt: now },
  { id: 'chat-2', title: '雨夜街头广告', updatedAt: now - 9000 },
];
const text = (id: string, role: string, value: string) => ({ id, role, parts: [{ type: 'text', text: value }] });
const messages = [
  text('m1', 'user', '帮我把晨雾短片拆成三个镜头，节奏慢一点。'),
  text('m2', 'assistant', '可以。三个镜头这样安排：\n\n1. **桥下推镜**：晨雾贴着水面，镜头缓慢前推。\n2. **灯光特写**：桥头的灯在雾里忽明忽暗。\n3. **远景收尾**：人影走过石桥，镜头静止。\n\n每个镜头 5 秒，画幅 16:9。'),
  text('m3', 'user', '第二个镜头再暗一些。'),
  text('m4', 'assistant', '好的，我把第二个镜头的环境光压低，只保留灯的暖色。'),
];

async function open(page: Page, theme: string, { signedOut = false } = {}) {
  await page.addInitScript(({ session, mode }) => {
    if (session) localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
    localStorage.setItem('dreamina_studio_theme', mode);
    localStorage.setItem('dreamina_studio_agent_conversation', 'chat-1');
  }, { session: signedOut ? null : { token: 'test-token', user }, mode: theme });
  await page.route('**/shot-*.svg', (route) => {
    const hue = ({ b: 215, c: 160, d: 28, e: 200 } as Record<string, number>)[route.request().url().slice(-5, -4)] ?? 250;
    return route.fulfill({ contentType: 'image/svg+xml', body: `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 180" width="1280" height="720"><defs><linearGradient id="g" x2="0" y2="1"><stop stop-color="hsl(${hue} 45% 72%)"/><stop offset="1" stop-color="hsl(${hue} 40% 28%)"/></linearGradient></defs><path fill="url(#g)" d="M0 0h320v180H0z"/><circle cx="236" cy="54" r="18" fill="#fff" opacity=".7"/><path d="M0 134l80-38 70 30 72-48 98 52v50H0z" fill="#000" opacity=".28"/></svg>` });
  });
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '');
    const reply = (body: unknown) => route.fulfill({ contentType: 'application/json', body: JSON.stringify(body) });
    if (path === '/auth/refresh') return reply({ token: 'test-token', user });
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/billing/me') return reply({ balance: 8640, pricing: {}, transactions: [], packages: [] });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/agent/upload-policy') return reply({ maxFileBytes: { image: 10485760, video: 209715200, audio: 31457280 }, maxTotalBytes: 524288000, maxReferences: 60, maxLibraryAssets: 200 });
    if (path === '/submission-control') return reply({ paused: false });
    if (path === '/agent/events' || path === '/notifications/stream') return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    if (path === '/notifications' || path === '/agent/assets' || path === '/admin/users') return reply([]);
    if (path === '/agent/folders') return reply({ folders, unfiledKey: 'folder:unfiled' });
    if (path === '/auth/me/usage') {
      const totals = { videos: 12, images: 38, creditsSpent: 1360 };
      return reply({ monthStart: now - 86400 * 20, month: totals, total: totals, storage: { libraryBytes: 52428800, libraryLimitBytes: 209715200, libraryCount: 14, libraryLimitCount: 200 } });
    }
    if (path === '/agent/history') {
      const item = (key: string, title: string, list: typeof runs, system = false) => ({ kind: 'folder', id: key, title, system, time: now, summaryOnly: true,
        shotCount: list.length, counts: { completed: list.length, active: 0, failed: 0 }, downloadCount: 0, plans: [], covers: list, runs: list });
      return reply({ items: [item('folder:film', '晨雾短片', runs.slice(1, 5)), item('folder:unfiled', '未归档', runs.slice(1, 3), true)],
        nextCursor: null, counts: { all: 2, single: 2, director: 0, failed: 0 }, total: 2 });
    }
    if (path === '/agent/runs') return reply(route.request().url().includes('active=true') ? [runs[0]] : runs);
    if (path.startsWith('/agent/runs/')) return reply(runs.find(({ id }) => id === path.split('/').pop()) || runs[1]);
    if (path === '/studio-agent/conversations') return reply(conversations);
    if (path === '/studio-agent/models') return reply({ uncensoredEnabled: false, uncensoredEligible: false });
    if (path.endsWith('/activity')) return reply({ exists: true, messageCount: 4, uiMessageCount: 4, updatedAt: 1, directorWorking: false, following: false, contextUsage: { usedTokens: 900, maxTokens: 10000 } });
    if (path === '/studio-agent/conversations/chat-1') return reply({ id: 'chat-1', title: '晨雾短片分镜', updatedAt: 1, version: 1, before: null, totalMessages: 4, reasoningEffort: 'high', contextUsage: { usedTokens: 900, maxTokens: 10000 }, messages });
    return reply({});
  });
}

for (const theme of ['light', 'dark']) {
  test.describe(theme, () => {
    const shot = async (page: Page, name: string) => {
      await page.waitForTimeout(700);
      await page.screenshot({ path: `${output}/${theme}-${name}.png` });
    };
    const nav = (page: Page) => page.getByRole('navigation', { name: '工作台导航' });
    test.use({ viewport: { width: 1280, height: 800 } });

    test('sign-in', async ({ page }) => {
      await open(page, theme, { signedOut: true });
      await page.goto('/?desktop=1#/login');
      await expect(page.locator('.dt-auth-submit')).toBeVisible();
      await shot(page, '01-login');
    });

    test('creation', async ({ page }) => {
      await open(page, theme);
      await page.goto('/?desktop=1#/create');
      await expect(page.locator('.dt-welcome')).toBeVisible();
      await expect(nav(page).getByText('雪山脚下的木屋')).toBeVisible();
      await shot(page, '02-create');
      const taskType = page.getByRole('button', { name: /^任务类型：/ });
      if (await taskType.count()) {
        await taskType.click();
        await shot(page, '02b-task-types');
        await page.getByRole('tab', { name: '全能参考' }).click();
        await shot(page, '02c-references');
      }
      await page.locator('.dt-composer-foot .single-dropdown-control.is-model .single-dropdown-trigger').click();
      await shot(page, '03-model-menu');
      await page.keyboard.press('Escape');
      await nav(page).getByRole('button', { name: '设置', exact: true }).click();
      await shot(page, '04-settings');
      await page.keyboard.press('Escape');
      await nav(page).getByRole('button', { name: /雨后街道的电影海报/ }).click();
      await expect(page.locator('.single-result-panel')).toBeVisible();
      await shot(page, '05-task');
      await page.locator('.dt-stage-scroll').evaluate((node) => { node.scrollTop = 0; });
      await shot(page, '05b-earlier-tasks');
      await page.setViewportSize({ width: 920, height: 620 });
      await page.getByRole('button', { name: '收起侧栏' }).click();
      await shot(page, '06-small-window');
    });

    test('director', async ({ page }) => {
      await open(page, theme);
      await page.goto('/?desktop=1#/create');
      await page.getByRole('radiogroup', { name: '工作模式' }).getByRole('radio', { name: '导演' }).click();
      await expect(page.getByText('第二个镜头再暗一些。')).toBeVisible();
      await shot(page, '07-director');
      await nav(page).getByRole('button', { name: '新建会话' }).click();
      await shot(page, '08-director-new');
    });

    test('history and assets', async ({ page }) => {
      await open(page, theme);
      await page.goto('/?desktop=1#/create');
      await nav(page).getByRole('button', { name: /^任务记录/ }).click();
      await shot(page, '09-history');
      await nav(page).getByRole('button', { name: '打开资产库' }).click();
      await shot(page, '10-assets');
    });

    test('account pages', async ({ page }) => {
      await open(page, theme);
      await page.goto('/?desktop=1#/create');
      await nav(page).getByRole('button', { name: '设置', exact: true }).click();
      await page.getByRole('button', { name: '账号与偏好' }).click();
      await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('个人中心');
      await shot(page, '11-profile');
      await page.getByRole('button', { name: '充值' }).first().click();
      await shot(page, '12-credits');
      await page.getByRole('button', { name: '返回个人中心' }).click();
      await page.locator('.dt-titlebar').getByRole('button', { name: '设置' }).click();
      await page.getByRole('button', { name: '管理后台' }).click();
      await expect(page.locator('.dt-titlebar-crumb-text')).toHaveText('管理后台');
      await shot(page, '13-admin');
    });
  });
}
