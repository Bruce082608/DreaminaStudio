import assert from 'node:assert/strict';
import test from 'node:test';
import { sameModelAvailability } from './modelAvailability.js';

test('sameModelAvailability treats identical payloads with reordered keys as equal', () => {
  const first = {
    defaultVideoModel: 'seedance2.0fast',
    updatedAt: 100,
    enabled: { 'seedance2.0': true, 'seedance2.5': false },
  };
  const second = {
    updatedAt: 100,
    defaultVideoModel: 'seedance2.0fast',
    enabled: { 'seedance2.5': false, 'seedance2.0': true },
  };
  assert.equal(sameModelAvailability(first, first), true);
  assert.equal(sameModelAvailability(first, second), true);
});

test('sameModelAvailability detects null, timestamp, default model, and flag changes', () => {
  const base = {
    defaultVideoModel: 'seedance2.0fast',
    updatedAt: 100,
    enabled: { 'seedance2.0': true, 'seedance2.5': false },
  };
  assert.equal(sameModelAvailability(null, base), false);
  assert.equal(sameModelAvailability(base, undefined), false);
  assert.equal(sameModelAvailability(base, { ...base, updatedAt: 101 }), false);
  assert.equal(sameModelAvailability(base, { ...base, defaultVideoModel: 'seedance2.5' }), false);
  assert.equal(
    sameModelAvailability(base, { ...base, enabled: { 'seedance2.0': true, 'seedance2.5': true } }),
    false,
  );
  assert.equal(
    sameModelAvailability(base, { ...base, enabled: { 'seedance2.0': true } }),
    false,
  );
});
