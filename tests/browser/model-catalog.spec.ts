import { readFileSync } from 'node:fs';
import { expect, test, type Page } from '@playwright/test';

const source = readFileSync('src/config/creationContract.generated.js', 'utf8');
const builtIn = JSON.parse(source.slice(source.indexOf('{')).trim().replace(/;$/, ''));
const uploadPolicy = {maxFileBytes:{image:10485760,video:209715200,audio:31457280},maxTotalBytes:524288000,maxReferences:60,maxLibraryAssets:200};
const MAINTENANCE = '服务器功能维护中，请稍等';
const MODEL = 'novel_vidu_q4';

function withNewModel() {
  const contract = structuredClone(builtIn);
  contract.videoModelSpecs[MODEL] = { resolutions: ['720p'], duration: [3, 20] };
  contract.videoTaskModels.text2video.push(MODEL);
  contract.modelProviders[MODEL] = 'novel';
  contract.modelLabels[MODEL] = 'Vidu Q4';
  return contract;
}

const detected = {
  key: 'vidu_q4', name: 'Vidu Q4', kind: 'video', siteModel: null, draft: false, site: null, differences: [],
  parsed: {
    resolutions: ['720p'], ratios: ['16:9', '9:16'], duration: [3, 20], references: null, firstFrame: null, lastFrame: null,
    unsupported: [], notes: [], missing: ['参考素材上限', '首帧', '尾帧'],
  },
  quotes: { '720p': 100 }, suggested: { '720p': 130 }, finalQuote: null, suggestedFinal: null, describeError: null, raw: '{"ratio": "x"}',
};

async function open(page: Page, role: 'admin' | 'user', state: Record<string, unknown>, path: string) {
  const session = { token: 'catalog-token', user: { id: role, name: role, email: `${role}@example.com`, role, status: 'active', creditBalance: 900 } };
  const posted: { path: string; body: unknown }[] = [];
  await page.addInitScript((auth) => localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(auth)), session);
  await page.route('**/api/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url()).pathname.replace(/^\/api/, '');
    const reply = (body: unknown, status = 200) => route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
    if (request.method() === 'POST') posted.push({ path: url, body: request.postDataJSON?.() });
    if (url === '/auth/refresh') return reply(session);
    if (url === '/health') return reply({ status: 'alive' });
    if (url === '/submission-control' || url === '/admin/submission-control') return reply({ paused: false, registrationEnabled: true, rechargeEnabled: true });
    if (url === '/models/availability' || url === '/admin/models/availability') {
      return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1, catalogUpdatedAt: null, locked: {}, ...state.availability as object });
    }
    if (url === '/creation-contract') return reply(withNewModel());
    if (url === '/pricing' || url === '/admin/pricing') return reply(state.pricing);
    if (url === '/billing/me') return reply({ balance: 900, packages: [], transactions: [], pricing: state.pricing, rechargeProductUrls: {} });
    if (url === '/admin/pricing/snapshot') return reply({ pricingSource: 'database', packagesSource: 'database' });
    if (url === '/admin/provider-locks') return reply({ locks: state.locks || [] });
    if (url === '/admin/provider-locks/clear') { state.locks = []; return reply({ locks: [] }); }
    if (url === '/admin/models/official/scan') { state.scanned = true; return reply({ scan: { running: true, done: 0, total: 0 }, models: [], withdrawn: [] }, 202); }
    if (url === '/admin/models/official' && request.method() === 'POST') {
      detectedState.siteModel = MODEL;
      (state.pricing as { novelVideoModels: Record<string, object> }).novelVideoModels = { [MODEL]: { '720p': 130 } };
      state.availability = { enabled: { [MODEL]: false }, catalogUpdatedAt: 5 };
      return reply({ model: MODEL, created: true });
    }
    if (url === '/admin/models/official') {
      return reply({
        scan: { running: false, done: 1, total: 1, error: null }, scannedAt: state.scanned ? 1_798_000_000 : null,
        cliVersion: '1.0.24', latestCliVersion: '1.0.25', withdrawn: [], models: state.scanned ? [detectedState] : [],
      });
    }
    if (url === '/admin/stats') return reply({ totalUsers: 1, activeUsers: 1, agentRuns: 0, generatedShots: 0 });
    if (url === '/admin/agent/config') return reply({ jimengMode: 'cli', jimengCliAvailable: true });
    if (url === '/admin/agent/status') return reply({ runningRuns: 0, failedRuns: 0, queueSize: 0, recentRuns: [] });
    if (url === '/admin/notification-config') return reply({ updatedAt: 1 });
    if (url === '/notifications/banner') return reply({ banner: null });
    if (url === '/auth/me/settings') return reply({ creationDefaults: {}, directorDefaults: {} });
    if (url === '/agent/upload-policy') return reply(uploadPolicy);
    if (['/agent/events', '/notifications/stream'].includes(url)) return route.fulfill({ contentType: 'text/event-stream', body: ': heartbeat\n\n' });
    if (url === '/agent/folders') return reply({ folders: [] });
    if (url === '/agent/history') return reply({ items: [], nextCursor: null, counts: { all: 0, single: 0, director: 0, failed: 0 }, total: 0 });
    if (['/agent/runs', '/agent/assets', '/notifications', '/admin/agent/runs', '/admin/users', '/admin/credit-transactions', '/studio-agent/conversations'].includes(url)) return reply([]);
    return reply({});
  });
  const detectedState: Record<string, unknown> = structuredClone(detected);
  await page.goto(path);
  return posted;
}

const pricing = () => ({
  videoModels: { 'seedance2.0fast': 10 }, videoResolutionMultipliers: { '720p': 1 }, imageModels: { '5.0': { '2k': 2 } }, imageUpscale: { '2k': 2 },
  novelVideoModels: {}, videoUpscale: {}, multiframePer5Seconds: 15, updatedAt: null,
});

test('an administrator reviews the actual changes before importing a pricing backup', async ({ page }) => {
  await open(page, 'admin', { pricing: pricing(), availability: {} }, '/#/admin');
  const saved: unknown[] = [];
  await page.route('**/api/admin/pricing/snapshot', route => {
    const request = route.request();
    if (request.method() === 'PUT') saved.push(request.postDataJSON());
    return route.fulfill({ json: {
      version: 1, pricing: pricing(), packages: [{ id: 'starter_100', label: 'Standard', credits: 126, priceCny: 9.5 }],
      pricingSource: 'database', packagesSource: 'database', revision: 'current-version',
    } });
  });
  await page.getByRole('button', { name: /积分与充值/ }).first().click();
  await page.getByRole('tab', { name: '充值套餐' }).click();
  const file = page.getByLabel('选择定价配置文件');
  const load = (data: object) => file.setInputFiles({
    name: '备份.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(data)),
  });
  await load({ pricing: {} });
  await expect(page.getByRole('alert').filter({ hasText: '模型定价配置不能为空' })).toBeVisible();
  const packages = { starter_100: { credits: 100, priceCny: 8 } };
  const data = { packages, expectedRevision: 'old-file-version' };
  await load(data);
  const review = page.getByRole('dialog', { name: '核对定价变更' });
  await expect(review).toContainText('共 2 项变化');
  await expect(review).toContainText('126 → 100');
  await expect(review).toContainText('9.5 → 8');
  await page.keyboard.press('Escape');
  await expect(review).toHaveCount(0);
  expect(saved).toHaveLength(0);
  await load(data);
  await review.getByRole('button', { name: '确认导入' }).click();
  await expect(page.getByText('定价 JSON 已导入并立即生效')).toBeVisible();
  expect(saved).toEqual([{ version: 1, packages, expectedRevision: 'current-version' }]);
});

test('an administrator detects an official model, fills the gaps and adds it', async ({ page }) => {
  const posted = await open(page, 'admin', { pricing: pricing(), availability: {} }, '/#/admin');
  await page.getByRole('button', { name: /积分与充值/ }).first().click();
  await page.getByRole('tab', { name: /模型定价/ }).click();
  const catalog = page.getByRole('region', { name: '官方模型检测' });
  await expect(catalog.getByText('还没有检测过')).toBeVisible();
  await catalog.getByRole('button', { name: '检测新模型' }).click();
  await expect(catalog.getByText('官方 CLI 已发布 1.0.25')).toBeVisible();
  await catalog.getByRole('button', { name: '添加' }).click();
  await expect(catalog.getByText('没有识别到：参考素材上限、首帧、尾帧')).toBeVisible();
  await expect(catalog.getByText('{"ratio": "x"}')).toBeVisible();
  await catalog.getByLabel('参考图片上限').fill('8');
  await catalog.getByLabel('支持首帧（图生视频）').check();
  await expect(catalog.getByLabel('Vidu Q4 720P价格')).toHaveValue('130');
  await catalog.getByRole('button', { name: '添加到站内' }).click();
  await expect(catalog.getByText('Vidu Q4 已添加，默认下架')).toBeVisible();
  // The price table and its switch appear without leaving the tab.
  await expect(page.getByRole('switch', { name: 'Vidu Q4上下架' })).toHaveAttribute('aria-checked', 'false');
  expect(posted.find((item) => item.path === '/admin/models/official')?.body).toMatchObject({
    key: 'vidu_q4', durationMin: 3, durationMax: 20, firstFrame: true, lastFrame: false,
    references: { image: 8, video: 0, audio: 0, total: 8 }, prices: { '720p': 130 },
  });
});

test('administrators see why a channel is locked and reopen it', async ({ page }) => {
  await open(page, 'admin', {
    pricing: pricing(), availability: { locked: { 'ark_seedance2.0': 'account overdue' } },
    locks: [{ key: 'ark', label: '火山方舟', model: null, reason: 'account overdue', code: 'AccountOverdueError', since: 1_798_000_000, clearable: true, blocking: true }],
  }, '/#/admin');
  await page.getByRole('button', { name: /积分与充值/ }).first().click();
  await page.getByRole('tab', { name: /模型定价/ }).click();
  const locks = page.getByRole('region', { name: '已锁定的生成通道' });
  await expect(locks.getByText('account overdue')).toBeVisible();
  await expect(page.getByTitle('已对用户锁定：account overdue')).toBeVisible();
  await locks.getByRole('button', { name: '已处理，恢复使用' }).click();
  await expect(locks).toHaveCount(0);
});

test('a locked model cannot be selected and explains itself on hover', async ({ page }) => {
  await open(page, 'user', {
    pricing: { ...pricing(), novelVideoModels: { [MODEL]: { '720p': 130 } } },
    availability: { enabled: { [MODEL]: false }, locked: { [MODEL]: MAINTENANCE }, catalogUpdatedAt: 5 },
  }, '/workspace');
  const trigger = page.locator('.single-dropdown-control.is-model .single-dropdown-trigger').first();
  await expect(trigger).toContainText('Seedance 2.0 Fast');
  await trigger.click();
  await page.getByRole('menuitem', { name: /即梦新版/ }).click();
  const option = page.getByRole('option', { name: /Vidu Q4/ });
  await expect(option).toContainText('维护中');
  await expect(option).toHaveAttribute('aria-disabled', 'true');
  await option.hover();
  await expect(page.getByRole('tooltip')).toHaveText(MAINTENANCE);
  await option.click({ force: true });
  await expect(option).toBeVisible();
  await expect(trigger).toContainText('Seedance 2.0 Fast');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('tooltip')).toHaveCount(0);
});
