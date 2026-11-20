import assert from 'node:assert/strict';
import test from 'node:test';
import { deviceLabel } from './deviceLabel.js';

test('names common systems and browsers', () => {
  assert.equal(
    deviceLabel('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36 Edg/130.0'),
    'Windows · Edge',
  );
  assert.equal(
    deviceLabel('Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1'),
    'iOS · Safari',
  );
  assert.equal(
    deviceLabel('Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130.0 Mobile Safari/537.36 MicroMessenger/8.0'),
    'Android · 微信',
  );
  assert.equal(deviceLabel('Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) Gecko/20100101 Firefox/131.0'), 'macOS · Firefox');
});

test('falls back for missing or unknown agents', () => {
  assert.equal(deviceLabel(''), '未知设备');
  assert.equal(deviceLabel('curl/8.0'), '未知设备');
});
