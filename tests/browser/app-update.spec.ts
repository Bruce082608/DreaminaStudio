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

async function installDesktopBridgeMock(
  page: Page,
  { versionCode = 1, versionName = '1.0.0', webVersion = 0, routeId = '' } = {},
) {
  await page.addInitScript(({ vCode, vName, wVer, routeId }) => {
    let appliedOtaCount = 0;
    let confirmedOtaCount = 0;
    const routes: Record<string, unknown> = {};

    (window as unknown as Record<string, unknown>).__OTA_STATS__ = () => ({
      appliedOtaCount,
      confirmedOtaCount,
      routes,
    });

    const emit = (event: string, payload: unknown) => {
      const fn = (window as unknown as { __dreaminaDesktopEvent?: (msg: unknown) => void }).__dreaminaDesktopEvent;
      if (typeof fn === 'function') {
        fn({ event, payload });
      }
    };

    const reply = (id: string, result: unknown) => {
      const fn = (window as unknown as { __dreaminaDesktopReceive?: (msg: unknown) => void }).__dreaminaDesktopReceive;
      if (typeof fn === 'function') {
        fn({ id, result });
      }
    };

    (window as unknown as Record<string, unknown>).__DREAMINA_DESKTOP__ = true;
    (window as unknown as Record<string, unknown>).__DREAMINA_DESKTOP_INFO__ = {
      platform: 'windows',
      arch: 'x64',
      versionName: vName,
      versionCode: vCode,
      webVersion: wVer,
      autoCheckUpdates: true,
      serverUrl: 'https://dreamer3.com',
      apiPrefix: '/api',
    };

    (window as unknown as Record<string, unknown>).chrome = {
      webview: {
        postMessage(raw: string) {
          let msg: { id?: string; method?: string; params?: Record<string, unknown> } = {};
          try {
            msg = JSON.parse(raw);
          } catch {
            return;
          }
          const id = String(msg.id || '');
          const method = String(msg.method || '');
          const params = msg.params || {};
          if (!id) return;
          if (method.startsWith('ota:')) routes[method] = params.routeId;

          if (method === 'app:getInfo' || method === 'server:getConfig') {
            window.setTimeout(() => reply(id, {
              routeId,
              isNative: true,
              platform: 'windows',
              arch: 'x64',
              versionName: vName,
              versionCode: vCode,
              webVersion: wVer,
              webVersionLabel: wVer > 0 ? `热更 #${wVer}` : '',
              pendingWebVersion: 0,
              pendingWebVersionLabel: '',
              autoCheckUpdates: true,
              serverUrl: 'https://dreamer3.com',
              apiPrefix: '/api',
            }), 0);
            return;
          }
          if (method === 'localUpdate:check') {
            window.setTimeout(() => reply(id, { available: false, hasUpdate: false }), 0);
            return;
          }
          if (method === 'ota:confirm') {
            confirmedOtaCount += 1;
            window.setTimeout(() => reply(id, { confirmed: true, webVersion: wVer }), 0);
            return;
          }
          if (method === 'ota:download') {
            window.setTimeout(() => reply(id, {
              status: 'ready',
              bundleVersion: Number(params.bundleVersion || 1),
              label: String(params.label || '热更 #1'),
              sha256: String(params.sha256 || 'd'.repeat(64)),
            }), 40);
            return;
          }
          if (method === 'ota:apply') {
            appliedOtaCount += 1;
            window.setTimeout(() => reply(id, { applied: true, reloaded: true, webVersion: 1 }), 0);
            return;
          }
          if (method === 'update:downloadAndInstall') {
            window.setTimeout(() => {
              emit('appUpdateProgress', {
                status: 'downloading',
                downloadedBytes: 8_000_000,
                totalBytes: 20_000_000,
                percent: 40,
              });
              window.setTimeout(() => {
                emit('appUpdateProgress', {
                  status: 'verifying',
                  downloadedBytes: 20_000_000,
                  totalBytes: 20_000_000,
                  percent: 100,
                });
                window.setTimeout(() => {
                  emit('appUpdateProgress', {
                    status: 'installing',
                    downloadedBytes: 20_000_000,
                    totalBytes: 20_000_000,
                    percent: 100,
                  });
                  reply(id, { status: 'installing', sha256: 'a'.repeat(64) });
                }, 60);
              }, 80);
            }, 0);
            return;
          }
          if (method === 'update:cancelDownload') {
            window.setTimeout(() => reply(id, { cancelled: true }), 0);
            return;
          }
          if (method === 'window:getState') {
            window.setTimeout(() => reply(id, { maximized: false }), 0);
            return;
          }
          if (method === 'desktop:getShortcutStatus') {
            window.setTimeout(() => reply(id, {
              desktopExists: false,
              startMenuExists: false,
              desktopPath: '',
              startMenuPath: '',
              currentExePath: '',
              canonicalExePath: '',
              isInstalledCanonical: false,
              isRunningOnDesktop: false,
            }), 0);
            return;
          }
          if (method === 'desktop:getPreferences') {
            window.setTimeout(() => reply(id, { closeToTray: false, autoCheckUpdates: true }), 0);
            return;
          }
          if (method === 'file:getDownloadDir') {
            window.setTimeout(() => reply(id, { path: '' }), 0);
            return;
          }
          if (method === 'server:getConfig') {
            window.setTimeout(() => reply(id, {
              serverUrl: 'https://dreamer3.com',
              apiPrefix: '/api',
            }), 0);
            return;
          }
          window.setTimeout(() => reply(id, {}), 0);
        },
      },
    };
  }, { vCode: versionCode, vName: versionName, wVer: webVersion, routeId });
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
    localStorage.setItem('dreamina_studio_session_auth', JSON.stringify({
      ...session,
      ...('__DREAMINA_DESKTOP__' in window ? { desktopEndpoint: JSON.stringify(['https://dreamer3.com', '/api']) } : {}),
    }));
    localStorage.setItem('dreamina_studio_agent_open', '0');
    localStorage.setItem('dreamina_asset_library_open', '0');
  }, authSession);

  await page.route('**/downloads/desktop-manifest.json', (route) => route.fulfill({ status: 404, body: '' }));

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
    if (path === '/admin/credit-transactions') return reply([]);
    if (path === '/admin/notifications/config') return reply({});

    if (path === '/app/android/latest' || path === '/app/desktop/latest') {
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

test('native desktop auto-update sheet handles download, verification, and install', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await installDesktopBridgeMock(page, { versionCode: 1, versionName: '1.0.0' });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '1.1.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      platform: 'windows',
      releaseNotes: '- 新增应用内自动更新能力\n- 修复部分机型视频播放卡顿',
      downloadUrl: '/api/app/desktop/download/DreaminaStudio-v1.1.0-win-x64.exe',
      fileName: 'DreaminaStudio-v1.1.0-win-x64.exe',
      fileSize: 20_000_000,
      sha256: 'a'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');

  const dialog = page.locator('.app-update-sheet');
  await expect(dialog).toBeVisible({ timeout: 6000 });
  await expect(dialog).toContainText('梦之镜桌面端 v1.1.0');
  await expect(dialog).toContainText('新增应用内自动更新能力');
  await assertNoHorizontalOverflow(page);

  await dialog.getByRole('button', { name: /立即更新并重启/ }).click();
  await expect(dialog).toContainText('校验通过，正在自动替换并重启客户端');
  await assertNoHorizontalOverflow(page);
});

test('forced update dialog hides dismiss buttons on desktop', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await installDesktopBridgeMock(page, { versionCode: 1, versionName: '1.0.0' });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '2.0.0',
      minSupportedVersionCode: 2,
      forceUpdate: true,
      platform: 'windows',
      releaseNotes: '重大架构升级，需强制更新',
      downloadUrl: '/api/app/desktop/download/DreaminaStudio-v2.0.0-win-x64.exe',
      fileName: 'DreaminaStudio-v2.0.0-win-x64.exe',
      fileSize: 21_500_000,
      sha256: 'c'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');

  const dialog = page.locator('.app-update-sheet');
  await expect(dialog).toBeVisible({ timeout: 6000 });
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

test('ProfilePage manual update check reports up-to-date status on Windows desktop', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await installDesktopBridgeMock(page, { versionCode: 2, versionName: '1.1.0' });
  await mockCommonApi(page, {
    latestRelease: {
      versionCode: 2,
      versionName: '1.1.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      platform: 'windows',
      releaseNotes: '当前版本',
      downloadUrl: '/api/app/desktop/download/DreaminaStudio-v1.1.0-win-x64.exe',
      fileName: 'DreaminaStudio-v1.1.0-win-x64.exe',
      fileSize: 20_000_000,
      sha256: 'a'.repeat(64),
      sourceType: 'hosted',
      publishedAt: 1764500000,
    },
  });

  await page.goto('/#/profile');
  const section = page.locator('#profile-app-server');
  await expect(section).toBeVisible();
  await expect(section).toContainText('Windows v1.1.0 (Build 2)');

  await section.getByRole('button', { name: '检查更新' }).click();
  await expect(section).toContainText('当前已是最新版本（v1.1.0）');
  await assertNoHorizontalOverflow(page);
});

test('native desktop silently stages OTA hot-update and prompts a lightweight refresh banner', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 800 });
  await installDesktopBridgeMock(page, { versionCode: 2, versionName: '1.1.0', webVersion: 0, routeId: 'qa-route' });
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
  const stats = await page.evaluate(() => (window as unknown as {
    __OTA_STATS__: () => { appliedOtaCount: number; confirmedOtaCount: number; routes: Record<string, string> }
  }).__OTA_STATS__());
  expect(stats.confirmedOtaCount).toBeGreaterThanOrEqual(1);
  expect(stats.appliedOtaCount).toBe(1);
  expect(stats.routes).toEqual({ 'ota:confirm': 'qa-route', 'ota:download': 'qa-route', 'ota:apply': 'qa-route' });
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
