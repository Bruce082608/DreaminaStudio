import assert from 'node:assert/strict';
import test from 'node:test';
import {
  SKIP_COOLDOWN_MS,
  buildLocalDesktopUpdateResult,
  clearSkippedUpdate,
  evaluateUpdateResponse,
  formatFileSize,
  isUpdateSkipped,
  markUpdateSkipped,
  resolveBrowserDownloadUrl,
} from './appUpdater.js';

function createMemoryStorage() {
  const map = new Map();
  return {
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    setItem: (key, value) => map.set(key, String(value)),
    removeItem: (key) => map.delete(key),
  };
}

test('formats byte sizes cleanly', () => {
  assert.equal(formatFileSize(0), '');
  assert.equal(formatFileSize(512), '512 B');
  assert.equal(formatFileSize(1536), '1.5 KB');
  assert.equal(formatFileSize(18 * 1024 * 1024), '18.0 MB');
});

test('resolves browser download URLs for production, local backend, and external CDN', () => {
  assert.equal(
    resolveBrowserDownloadUrl('/api/app/android/download/app-v1.1.apk', 'https://dreaminastudio.xyz', '/api'),
    'https://dreaminastudio.xyz/api/app/android/download/app-v1.1.apk',
  );
  assert.equal(
    resolveBrowserDownloadUrl('/api/app/android/download/app-v1.1.apk', 'http://10.0.2.2:8000', ''),
    'http://10.0.2.2:8000/app/android/download/app-v1.1.apk',
  );
  assert.equal(
    resolveBrowserDownloadUrl('https://cdn.example.com/app.apk', 'https://dreaminastudio.xyz', '/api'),
    'https://cdn.example.com/app.apk',
  );
  assert.equal(
    resolveBrowserDownloadUrl('/downloads/DreaminaStudio-v1.1.0-win-x64.exe', 'https://dreaminastudio.xyz', '/api'),
    'https://dreaminastudio.xyz/downloads/DreaminaStudio-v1.1.0-win-x64.exe',
  );
  assert.equal(
    resolveBrowserDownloadUrl('/api/app/desktop/download/DreaminaStudio-v1.1.0-macos-universal.dmg', 'https://dreaminastudio.xyz', '/api'),
    'https://dreaminastudio.xyz/api/app/desktop/download/DreaminaStudio-v1.1.0-macos-universal.dmg',
  );
});

test('respects 24h skip cooldown for optional updates but never skips forced updates or manual checks', () => {
  const storage = createMemoryStorage();
  const now = 1_700_000_000_000;
  const payload = {
    available: true,
    hasUpdate: true,
    mustUpdate: false,
    latest: {
      versionCode: 3,
      versionName: '1.2.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      releaseNotes: '性能优化',
      downloadUrl: '/api/app/android/download/v1.2.0.apk',
    },
  };

  const initial = evaluateUpdateResponse(payload, {
    currentVersionCode: 1,
    currentVersionName: '1.0.0',
    nowMs: now,
    storage,
  });
  assert.equal(initial.hasUpdate, true);
  assert.equal(initial.mustUpdate, false);
  assert.equal(initial.shouldPrompt, true);

  markUpdateSkipped(3, now, storage);
  assert.equal(isUpdateSkipped(3, now + 1000, storage), true);

  const suppressed = evaluateUpdateResponse(payload, {
    currentVersionCode: 1,
    currentVersionName: '1.0.0',
    nowMs: now + 60_000,
    storage,
  });
  assert.equal(suppressed.skipped, true);
  assert.equal(suppressed.shouldPrompt, false);

  const manual = evaluateUpdateResponse(payload, {
    currentVersionCode: 1,
    currentVersionName: '1.0.0',
    force: true,
    nowMs: now + 60_000,
    storage,
  });
  assert.equal(manual.shouldPrompt, true);

  const afterCooldown = evaluateUpdateResponse(payload, {
    currentVersionCode: 1,
    currentVersionName: '1.0.0',
    nowMs: now + SKIP_COOLDOWN_MS + 1000,
    storage,
  });
  assert.equal(afterCooldown.skipped, false);
  assert.equal(afterCooldown.shouldPrompt, true);

  const forced = evaluateUpdateResponse(
    { ...payload, mustUpdate: true, latest: { ...payload.latest, forceUpdate: true } },
    {
      currentVersionCode: 1,
      currentVersionName: '1.0.0',
      nowMs: now + 60_000,
      storage,
    },
  );
  assert.equal(forced.mustUpdate, true);
  assert.equal(forced.skipped, false);
  assert.equal(forced.shouldPrompt, true);

  clearSkippedUpdate(storage);
  assert.equal(isUpdateSkipped(3, now + 1000, storage), false);
});

test('triggers mustUpdate when currentVersionCode is below minSupportedVersionCode', () => {
  const storage = createMemoryStorage();
  const res = evaluateUpdateResponse(
    {
      available: true,
      latest: {
        versionCode: 5,
        versionName: '2.0.0',
        minSupportedVersionCode: 3,
        forceUpdate: false,
      },
    },
    { currentVersionCode: 2, currentVersionName: '1.1.0', storage },
  );
  assert.equal(res.hasUpdate, true);
  assert.equal(res.mustUpdate, true);
  assert.equal(res.shouldPrompt, true);
});

test('evaluates OTA web bundle updates respecting minNativeVersionCode and mustUpdate precedence', () => {
  const storage = createMemoryStorage();
  const otaPayload = {
    available: false,
    latest: null,
    ota: {
      available: true,
      latest: {
        bundleVersion: 4,
        label: '2026.12.01 #4',
        minNativeVersionCode: 2,
        forceReload: false,
        downloadUrl: '/api/app/android/ota/dreamina-ota-v4.zip',
        sha256: 'a'.repeat(64),
      },
    },
  };

  // Build 1 below minNativeVersionCode -> no OTA
  const oldNative = evaluateUpdateResponse(otaPayload, {
    currentVersionCode: 1,
    currentWebVersion: 0,
    storage,
  });
  assert.equal(oldNative.ota.hasUpdate, false);

  // Build 2 on webVersion 2 -> gets OTA #4
  const eligible = evaluateUpdateResponse(otaPayload, {
    currentVersionCode: 2,
    currentWebVersion: 2,
    storage,
  });
  assert.equal(eligible.ota.hasUpdate, true);
  assert.equal(eligible.ota.mustReload, false);

  // Already on webVersion 4 -> up to date
  const current = evaluateUpdateResponse(otaPayload, {
    currentVersionCode: 2,
    currentWebVersion: 4,
    storage,
  });
  assert.equal(current.ota.hasUpdate, false);

  // Forced APK update suppresses OTA so user upgrades APK first
  const forcedApk = evaluateUpdateResponse(
    {
      ...otaPayload,
      available: true,
      hasUpdate: true,
      mustUpdate: true,
      latest: { versionCode: 3, versionName: '2.0.0', forceUpdate: true },
    },
    { currentVersionCode: 2, currentWebVersion: 0, storage },
  );
  assert.equal(forcedApk.mustUpdate, true);
  assert.equal(forcedApk.ota.hasUpdate, false);
});

test('evaluates desktop native exe and OTA updates symmetrically', () => {
  const storage = createMemoryStorage();
  const desktopPayload = {
    available: true,
    hasUpdate: true,
    mustUpdate: false,
    latest: {
      versionCode: 3,
      versionName: '1.2.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      platform: 'windows',
      downloadUrl: '/api/app/desktop/download/DreaminaStudio-v1.2.0.exe',
    },
    ota: {
      available: true,
      hasUpdate: true,
      mustReload: false,
      latest: {
        bundleVersion: 5,
        label: '2026.12.02 #5',
        minNativeVersionCode: 2,
        forceReload: false,
        downloadUrl: '/api/app/android/ota/dreamina-ota-v5.zip',
      },
    },
  };

  const res = evaluateUpdateResponse(desktopPayload, {
    currentVersionCode: 2,
    currentVersionName: '1.1.0',
    currentWebVersion: 2,
    storage,
  });
  assert.equal(res.hasUpdate, true);
  assert.equal(res.shouldPrompt, true);
  assert.equal(res.ota.hasUpdate, true);
});

test('builds local desktop hot-update results with manual and background reload modes', () => {
  const manual = buildLocalDesktopUpdateResult(
    {
      available: true,
      hasUpdate: true,
      shortHash: 'a1b2c3d4',
      label: '本地热更 a1b2c3d4',
      fingerprint: 'f'.repeat(64),
      revision: 3,
      built: true,
    },
    { currentVersionCode: 2, currentVersionName: '1.1.0', force: true, nowMs: 12345 },
  );
  assert.equal(manual.hasUpdate, false);
  assert.equal(manual.shouldPrompt, false);
  assert.equal(manual.ota.hasUpdate, true);
  assert.equal(manual.ota.mustReload, true);
  assert.equal(manual.ota.isLocal, true);
  assert.equal(manual.ota.latest.sourceType, 'local');
  assert.equal(manual.ota.latest.bundleVersion, 3);
  assert.match(manual.ota.latest.releaseNotes, /自动编译/);

  const silent = buildLocalDesktopUpdateResult(
    {
      available: true,
      hasUpdate: true,
      shortHash: 'deadbeef',
      fingerprint: 'e'.repeat(64),
      revision: 1,
      built: false,
    },
    { currentVersionCode: 2, currentVersionName: '1.1.0', force: false, nowMs: 12346 },
  );
  assert.equal(silent.ota.hasUpdate, true);
  assert.equal(silent.ota.mustReload, false);
  assert.equal(silent.ota.isLocal, true);
  assert.equal(silent.ota.latest.label, '本地热更 deadbeef');
  assert.match(silent.ota.latest.releaseNotes, /无需重启/);
});

test('evaluates macOS desktop DMG and OTA updates cleanly', () => {
  const storage = createMemoryStorage();
  const macPayload = {
    available: true,
    hasUpdate: true,
    mustUpdate: false,
    latest: {
      versionCode: 3,
      versionName: '1.2.0',
      minSupportedVersionCode: 1,
      forceUpdate: false,
      platform: 'macos',
      arch: 'universal',
      downloadUrl: '/api/app/desktop/download/DreaminaStudio-v1.2.0-macos-universal.dmg',
    },
    ota: {
      available: true,
      hasUpdate: true,
      mustReload: false,
      latest: {
        bundleVersion: 6,
        label: '2026.12.03 #6',
        minNativeVersionCode: 2,
        forceReload: false,
        downloadUrl: '/api/app/android/ota/dreamina-ota-v6.zip',
      },
    },
  };

  const res = evaluateUpdateResponse(macPayload, {
    currentVersionCode: 2,
    currentVersionName: '1.1.0',
    currentWebVersion: 3,
    storage,
  });
  assert.equal(res.available, true);
  assert.equal(res.hasUpdate, true);
  assert.equal(res.shouldPrompt, true);
  assert.equal(res.latest.platform, 'macos');
  assert.equal(res.latest.arch, 'universal');
  assert.equal(res.ota.hasUpdate, true);
});
