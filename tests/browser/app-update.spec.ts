import { expect, test, type Page } from '@playwright/test';

const adminUser = {
  id: 'update-admin',
  name: 'Release Admin',
  email: 'admin@example.com',
  role: 'admin',
  status: 'active',
  creditBalance: 5000,
  createdAt: 1735689600,
  emailVerifiedAt: 1735689600,
};

const authSession = { token: 'update-test-token', user: adminUser };

async function assertNoHorizontalOverflow(page: Page) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(metrics.scrollWidth, `overflow: ${metrics.scrollWidth} > ${metrics.innerWidth}`)
    .toBeLessThanOrEqual(metrics.innerWidth + 1);
}

async function installAndroidBridgeMock(
  page: Page,
  { versionCode = 1, versionName = '1.0.0', webVersion = 0, requireInstallPermission = false } = {},
) {
  await page.addInitScript(({ vCode, vName, wVer, needPerm }) => {
    const listeners = new Map<string, Array<(payload: unknown) => void>>();
    let permissionGranted = !needPerm;
    let hasPendingApk = false;
    let appliedOtaCount = 0;
    let confirmedOtaCount = 0;
    let cbSeq = 1;

    const emit = (eventName: string, payload: unknown) => {
      const list = listeners.get(eventName) || [];
      list.forEach((fn) => fn(payload));
    };

    (window as unknown as Record<string, unknown>).__OTA_STATS__ = () => ({
      appliedOtaCount,
      confirmedOtaCount,
    });
    (window as unknown as Record<string, unknown>).androidBridge = {};
    (window as unknown as Record<string, unknown>).Capacitor = {
      PluginHeaders: [
        {
          name: 'DreaminaNative',
          methods: [
            { name: 'getAppInfo', rtype: 'promise' },
            { name: 'syncSystemBars', rtype: 'promise' },
            { name: 'showToast', rtype: 'promise' },
            { name: 'hapticImpact', rtype: 'promise' },
            { name: 'openExternalUrl', rtype: 'promise' },
            { name: 'checkInstallPermission', rtype: 'promise' },
            { name: 'openInstallPermissionSettings', rtype: 'promise' },
            { name: 'downloadAndInstallUpdate', rtype: 'promise' },
            { name: 'cancelUpdateDownload', rtype: 'promise' },
            { name: 'installPendingUpdate', rtype: 'promise' },
            { name: 'downloadOtaUpdate', rtype: 'promise' },
            { name: 'applyOtaUpdate', rtype: 'promise' },
            { name: 'confirmOtaBundle', rtype: 'promise' },
            { name: 'resetOtaBundle', rtype: 'promise' },
            { name: 'addListener', rtype: 'callback' },
            { name: 'removeListener', rtype: 'promise' },
          ],
        },
      ],
      nativeCallback: (_plugin: string, method: string, options: { eventName?: string }, callback: (p: unknown) => void) => {
        if (method === 'addListener' && options?.eventName) {
          const arr = listeners.get(options.eventName) || [];
          arr.push(callback);
          listeners.set(options.eventName, arr);
        }
        return String(cbSeq++);
      },
      nativePromise: async (_plugin: string, method: string, options?: Record<string, unknown>) => {
        if (method === 'getAppInfo') {
          return {
            isNative: true,
            platform: 'android',
            packageName: 'xyz.dreaminastudio.app',
            versionName: vName,
            versionCode: vCode,
            webVersion: wVer,
            webVersionLabel: wVer > 0 ? `热更 #${wVer}` : '',
            pendingWebVersion: 0,
            pendingWebVersionLabel: '',
            serverUrl: 'https://dreaminastudio.xyz',
            apiPrefix: '/api',
          };
        }
        if (method === 'confirmOtaBundle') {
          confirmedOtaCount += 1;
          return { confirmed: true, webVersion: wVer };
        }
        if (method === 'downloadOtaUpdate') {
          await new Promise((r) => setTimeout(r, 40));
          return {
            status: 'ready',
            bundleVersion: Number(options?.bundleVersion || 1),
            label: String(options?.label || '热更 #1'),
            sha256: String(options?.sha256 || 'd'.repeat(64)),
          };
        }
        if (method === 'applyOtaUpdate') {
          appliedOtaCount += 1;
          return { applied: true, reloaded: true, webVersion: 1 };
        }
        if (method === 'checkInstallPermission') {
          return { canInstall: permissionGranted, hasPendingApk, pendingVersionCode: hasPendingApk ? 2 : 0 };
        }
        if (method === 'openInstallPermissionSettings') {
          permissionGranted = true;
          return {};
        }
        if (method === 'downloadAndInstallUpdate') {
          emit('appUpdateProgress', { status: 'downloading', downloadedBytes: 8_000_000, totalBytes: 20_000_000, percent: 40 });
          await new Promise((r) => setTimeout(r, 80));
          emit('appUpdateProgress', { status: 'verifying', downloadedBytes: 20_000_000, totalBytes: 20_000_000, percent: 100 });
          await new Promise((r) => setTimeout(r, 60));
          hasPendingApk = true;
          if (!permissionGranted) {
            emit('appUpdateProgress', { status: 'permission_required', downloadedBytes: 20_000_000, totalBytes: 20_000_000, percent: 100 });
            return { status: 'permission_required', sha256: 'a'.repeat(64) };
          }
          emit('appUpdateProgress', { status: 'installing', downloadedBytes: 20_000_000, totalBytes: 20_000_000, percent: 100 });
          return { status: 'installing', sha256: 'a'.repeat(64) };
        }
        if (method === 'installPendingUpdate') {
          if (!hasPendingApk) return { status: 'no_pending_apk' };
          if (!permissionGranted) return { status: 'permission_required' };
          emit('appUpdateProgress', { status: 'installing', downloadedBytes: 20_000_000, totalBytes: 20_000_000, percent: 100 });
          return { status: 'installing', sha256: 'a'.repeat(64) };
        }
        return {};
      },
    };
  }, { vCode: versionCode, vName: versionName, wVer: webVersion, needPerm: requireInstallPermission });
}

async function mockCommonApi(
  page: Page,
  {
    latestRelease = null,
    latestOta = null,
    initialAdminRelease = null,
  }: {
    latestRelease?: Record<string, unknown> | null;
    latestOta?: Record<string, unknown> | null;
    initialAdminRelease?: Record<string, unknown> | null;
  } = {},
) {
  let adminReleaseState: {
    current: Record<string, unknown> | null;
    history: Array<Record<string, unknown>>;
    maxUploadBytes: number;
    otaCurrent: Record<string, unknown> | null;
    otaHistory: Array<Record<string, unknown>>;
    webDist: Record<string, unknown>;
    cloudBuild: Record<string, unknown>;
  } = {
    current: initialAdminRelease,
    history: initialAdminRelease ? [initialAdminRelease] : [],
    maxUploadBytes: 150 * 1024 * 1024,
    otaCurrent: null,
    otaHistory: [],
    webDist: {
      available: true,
      path: '/app/web-dist',
      fileCount: 42,
      totalBytes: 1_150_000,
      excludedVideoBytes: 7_647_380,
      modifiedAt: Math.floor(Date.now() / 1000),
      contentHash: 'abcdef1234567890',
      hasUnpublishedChanges: true,
    },
    cloudBuild: {
      configured: false,
      repo: 'Bruce082608/DreaminaStudio',
      workflow: 'android-release.yml',
      hasUploadToken: true,
    },
  };

  await page.addInitScript((session) => {
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify(session));
    localStorage.setItem('dreamina_studio_agent_open', '0');
    localStorage.setItem('dreamina_asset_library_open', '0');
  }, authSession);

  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url());
    const path = url.pathname.replace(/^\/api/, '');
    const method = route.request().method();
    const reply = (body: unknown, status = 200) => route.fulfill({
      status,
      contentType: 'application/json',
      body: JSON.stringify(body),
    });

    if (path === '/auth/refresh') return reply(authSession);
    if (path === '/health') return reply({ status: 'alive' });
    if (path === '/submission-control') return reply({ paused: false, registrationEnabled: true, rechargeEnabled: true });
    if (path === '/models/availability') return reply({ enabled: {}, defaultVideoModel: 'seedance2.0fast', updatedAt: 1 });
    if (path === '/notifications') return reply([]);
    if (path === '/notifications/banner') return reply({ banner: null });
    if (path === '/auth/me/settings') return reply({ creationDefaults: {}, directorDefaults: {} });
    if (path === '/auth/me/usage') {
      return reply({
        monthStart: 1735689600,
        month: { runs: 2, creditsSpent: 30, images: 1, videos: 1 },
        total: { runs: 10, creditsSpent: 150, images: 5, videos: 5 },
        storage: {
          libraryBytes: 1024 * 1024,
          libraryLimitBytes: 1024 * 1024 * 500,
          libraryCount: 1,
          libraryLimitCount: 200,
        },
      });
    }
    if (path === '/auth/me/logins') return reply([]);
    if (path === '/auth/me/mfa') return reply({ enabled: false, requiredForRole: false, recoveryRemaining: 0 });
    if (path === '/agent/folders') return reply({ folders: [] });
    if (path === '/agent/runs' || path === '/admin/agent/runs') return reply([]);
    if (path === '/admin/stats') return reply({ totalUsers: 5, activeUsers: 5, agentRuns: 10, generatedShots: 10 });
    if (path === '/admin/users') return reply([adminUser]);
    if (path === '/admin/agent/config') return reply({ jimengMode: 'cli', jimengCliAvailable: true });
    if (path === '/admin/agent/status') return reply({ runningRuns: 0, failedRuns: 0, queueSize: 0, recentRuns: [] });
    if (path === '/admin/billing') return reply({ packages: [], pricing: {}, stats: {} });
    if (path === '/admin/recharge-requests' || path === '/admin/credit-transactions') return reply([]);
    if (path === '/admin/notifications/config') return reply({});

    if (path === '/app/android/latest') {
      const currentCode = Number(url.searchParams.get('currentVersionCode') || '0');
      const currentWeb = Number(url.searchParams.get('currentWebVersion') || '0');
      const latestCode = latestRelease ? Number(latestRelease.versionCode || 0) : 0;
      const hasUpdate = Boolean(latestRelease && currentCode > 0 && latestCode > currentCode);
      const mustUpdate = Boolean(hasUpdate && latestRelease?.forceUpdate);

      const otaMinNative = latestOta ? Number(latestOta.minNativeVersionCode || 2) : 2;
      const otaVer = latestOta ? Number(latestOta.bundleVersion || 0) : 0;
      const otaHasUpdate = Boolean(latestOta && !mustUpdate && currentCode >= otaMinNative && otaVer > currentWeb);
      const otaMustReload = Boolean(otaHasUpdate && latestOta?.forceReload);

      return reply({
        available: Boolean(latestRelease),
        latest: latestRelease,
        hasUpdate,
        mustUpdate,
        ota: {
          available: Boolean(latestOta),
          hasUpdate: otaHasUpdate,
          mustReload: otaMustReload,
          latest: latestOta,
        },
      });
    }

    if (path === '/admin/app-releases/android/ota/publish-live' && method === 'POST') {
      const body = route.request().postDataJSON() || {};
      const nextVer = (adminReleaseState.otaHistory.length || 0) + 1;
      const nextOta = {
        bundleVersion: nextVer,
        label: body.label || `热更 #${nextVer}`,
        minNativeVersionCode: 2,
        forceReload: Boolean(body.forceReload),
        releaseNotes: body.releaseNotes || '',
        fileName: `dreamina-ota-v${nextVer}-abcd1234.zip`,
        downloadUrl: `/api/app/android/ota/dreamina-ota-v${nextVer}-abcd1234.zip`,
        fileSize: 980_000,
        fileCount: 42,
        sha256: 'd'.repeat(64),
        publishedAt: Math.floor(Date.now() / 1000),
        publishedBy: adminUser.email,
        canRollback: true,
      };
      adminReleaseState = {
        ...adminReleaseState,
        otaCurrent: nextOta,
        otaHistory: [nextOta, ...adminReleaseState.otaHistory],
        webDist: { ...adminReleaseState.webDist, hasUnpublishedChanges: false },
      };
      return reply(adminReleaseState);
    }

    if (path === '/admin/app-releases/android/ota' && method === 'DELETE') {
      adminReleaseState = { ...adminReleaseState, otaCurrent: null };
      return reply(adminReleaseState);
    }

    if (path === '/admin/app-releases/android') {
      if (method === 'GET') return reply(adminReleaseState);
      if (method === 'POST') {
        const nextRecord = {
          versionCode: 3,
          versionName: '1.2.0',
          minSupportedVersionCode: 1,
          forceUpdate: false,
          releaseNotes: '支持外部 CDN 更新分发',
          sourceType: 'external',
          fileName: 'DreaminaStudio-v1.2.0.apk',
          downloadUrl: 'https://cdn.example.com/DreaminaStudio-v1.2.0.apk',
          fileSize: 22_000_000,
          sha256: 'b'.repeat(64),
          publishedAt: Math.floor(Date.now() / 1000),
          publishedBy: adminUser.email,
        };
        adminReleaseState = {
          ...adminReleaseState,
          current: nextRecord,
          history: [nextRecord, ...adminReleaseState.history],
        };
        return reply(adminReleaseState);
      }
      if (method === 'DELETE') {
        adminReleaseState = { ...adminReleaseState, current: null };
        return reply(adminReleaseState);
      }
    }

    return reply({});
  });
}

test('native Android auto-update sheet handles download, permission prompt, and install on 360px phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await installAndroidBridgeMock(page, { versionCode: 1, versionName: '1.0.0', requireInstallPermission: true });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '1.1.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      releaseNotes: '- 新增应用内自动更新能力\n- 修复部分机型视频播放卡顿',
      downloadUrl: '/api/app/android/download/dreamina-studio-v1.1.0.apk',
      fileName: 'dreamina-studio-v1.1.0.apk',
      fileSize: 20_000_000,
      sha256: 'a'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');

  const dialog = page.locator('.app-update-sheet');
  await expect(dialog).toBeVisible({ timeout: 5000 });
  await expect(dialog).toContainText('Dreamina Studio v1.1.0');
  await expect(dialog).toContainText('新增应用内自动更新能力');
  await assertNoHorizontalOverflow(page);

  await dialog.getByRole('button', { name: /立即更新/ }).click();
  await expect(dialog).toContainText('安装包已下载并校验完成');

  await dialog.getByRole('button', { name: '前往开启安装权限' }).click();
  await dialog.getByRole('button', { name: '我已开启，立即安装' }).click();
  await expect(dialog).toContainText('已拉起系统安装程序');
  await assertNoHorizontalOverflow(page);
});

test('forced update dialog hides dismiss buttons', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await installAndroidBridgeMock(page, { versionCode: 1, versionName: '1.0.0' });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '2.0.0',
      minSupportedVersionCode: 2,
      forceUpdate: true,
      releaseNotes: '重大架构升级，需强制更新',
      downloadUrl: '/api/app/android/download/dreamina-studio-v2.0.0.apk',
      fileName: 'dreamina-studio-v2.0.0.apk',
      fileSize: 21_500_000,
      sha256: 'c'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');

  const dialog = page.locator('.app-update-sheet');
  await expect(dialog).toBeVisible({ timeout: 5000 });
  await expect(dialog).toContainText('重要版本升级');
  await expect(dialog.getByRole('button', { name: '暂不更新' })).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: '稍后更新' })).toHaveCount(0);
});

test('Admin Console Android release panel publishes and withdraws cleanly on mobile viewport', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await mockCommonApi(page, { initialAdminRelease: null });

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '打开后台导航' }).click();
  await page.getByRole('button', { name: '系统配置', exact: true }).click();

  const panel = page.locator('.admin-release-panel');
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('尚未发布 Android 更新版本');
  await assertNoHorizontalOverflow(page);

  await panel.getByRole('tab', { name: '外部链接' }).click();
  await panel.getByLabel('版本名称（versionName）').fill('1.2.0');
  await panel.getByLabel('内部版本号（versionCode）').fill('3');
  await panel.getByLabel(/外部 APK 下载地址/).fill('https://cdn.example.com/DreaminaStudio-v1.2.0.apk');
  await panel.getByLabel(/更新说明/).fill('支持外部 CDN 更新分发');
  await panel.getByRole('button', { name: '发布 Android 新版本' }).click();

  await expect(panel).toContainText('v1.2.0');
  await expect(panel).toContainText('Build 3');
  await assertNoHorizontalOverflow(page);

  await panel.getByRole('button', { name: '下架当前版本' }).click();
  await panel.getByRole('button', { name: '确认下架推送' }).click();
  await expect(panel).toContainText('已下架当前 Android 更新推送');
});

test('ProfilePage manual update check reports up-to-date status on Android', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await installAndroidBridgeMock(page, { versionCode: 2, versionName: '1.1.0' });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '1.1.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      releaseNotes: '当前版本',
      downloadUrl: '/api/app/android/download/dreamina-studio-v1.1.0.apk',
      fileName: 'dreamina-studio-v1.1.0.apk',
      fileSize: 20_000_000,
      sha256: 'a'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');
  const section = page.locator('#profile-app-server');
  await expect(section).toBeVisible();
  await expect(section).toContainText('Android v1.1.0 (Build 2)');

  await section.getByRole('button', { name: '检查更新' }).click();
  await expect(section).toContainText('当前已是最新版本（v1.1.0）');
  await assertNoHorizontalOverflow(page);
});

test('native Android silently stages OTA hot-update and prompts a lightweight refresh banner', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await installAndroidBridgeMock(page, { versionCode: 2, versionName: '1.1.0', webVersion: 0 });
  await mockCommonApi(page, {
    latestOta: {
      bundleVersion: 1,
      label: '2026.12.02 体验优化',
      minNativeVersionCode: 2,
      forceReload: false,
      releaseNotes: '优化移动端视频预览与排队提示',
      downloadUrl: '/api/app/android/ota/dreamina-ota-v1-abcd1234.zip',
      fileName: 'dreamina-ota-v1-abcd1234.zip',
      fileSize: 980_000,
      sha256: 'd'.repeat(64),
      publishedAt: 1764600000,
    },
  });

  await page.goto('/#/profile');

  const banner = page.locator('.app-ota-banner');
  await expect(banner).toBeVisible({ timeout: 6000 });
  await expect(banner).toContainText('新版本 2026.12.02 体验优化 已就绪');
  await expect(banner).toContainText('优化移动端视频预览与排队提示');
  await assertNoHorizontalOverflow(page);

  await banner.getByRole('button', { name: '立即刷新' }).click();
  const stats = await page.evaluate(() => (window as unknown as { __OTA_STATS__: () => { appliedOtaCount: number; confirmedOtaCount: number } }).__OTA_STATS__());
  expect(stats.confirmedOtaCount).toBeGreaterThanOrEqual(1);
  expect(stats.appliedOtaCount).toBe(1);
});

test('Admin Console one-click OTA push updates status cleanly on 360px phone', async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await mockCommonApi(page, { initialAdminRelease: null });

  await page.goto('/#/admin');
  await page.getByRole('button', { name: '打开后台导航' }).click();
  await page.getByRole('button', { name: '系统配置', exact: true }).click();

  const otaCard = page.locator('.admin-release-ota-hero');
  await expect(otaCard).toBeVisible();
  await expect(otaCard).toContainText('检测到网站有新改动');
  await assertNoHorizontalOverflow(page);

  await otaCard.getByLabel(/更新摘要/).fill('修复创作台布局细节');
  await otaCard.getByRole('button', { name: '一键推送更新到所有 App' }).click();

  await expect(otaCard).toContainText('已推送热更新');
  await expect(otaCard).toContainText('已与线上网站同步');
  await assertNoHorizontalOverflow(page);
});
