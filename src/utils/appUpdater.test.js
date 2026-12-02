import assert from 'node:assert/strict';
import test from 'node:test';
import {
  SKIP_COOLDOWN_MS,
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
