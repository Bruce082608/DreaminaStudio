import assert from 'node:assert/strict';
import test from 'node:test';
import { isProgressSimulated, liveRunProgress, simulatedProgress } from './generationProgress.js';

// Same points as backend/test_generation_timing.py.
const CURVE_SAMPLES = [
  [0, 5], [25, 38.8125], [50, 64.25], [75, 81.3125], [100, 90],
  [150, 95.689], [200, 97.782], [300, 98.835], [1000, 99],
];

test('curve matches the backend samples', () => {
  for (const [elapsed, expected] of CURVE_SAMPLES) {
    assert.ok(Math.abs(simulatedProgress(elapsed, 100) - expected) < 0.01, `${elapsed}s`);
  }
});

test('curve rises steadily and never claims done', () => {
  let previous = -1;
  for (let second = 0; second < 2000; second += 1) {
    const value = simulatedProgress(second, 120);
    assert.ok(value >= previous);
    assert.ok(value <= 99);
    previous = value;
  }
});

const STARTED = 1_000_000;
const generating = {
  status: 'generating', stage: 'jimeng_generating', progress: 20,
  generationStartedAt: STARTED, expectedGenerationSeconds: 200,
};

test('live progress advances with the clock', () => {
  assert.equal(Math.floor(liveRunProgress(generating, (STARTED + 100) * 1000)), 64);
  assert.equal(Math.floor(liveRunProgress(generating, (STARTED + 200) * 1000)), 90);
  assert.ok(liveRunProgress(generating, (STARTED + 10000) * 1000) < 100);
});

test('server value is a floor when the client clock lags', () => {
  assert.equal(liveRunProgress({ ...generating, progress: 70 }, (STARTED - 30) * 1000), 70);
});

test('runs without timing data or outside generation keep the reported value', () => {
  assert.equal(isProgressSimulated({ ...generating, expectedGenerationSeconds: null }), false);
  assert.equal(isProgressSimulated({ ...generating, generationStartedAt: null }), false);
  assert.equal(isProgressSimulated({ ...generating, status: 'completed' }), false);
  assert.equal(isProgressSimulated({ ...generating, stage: 'result_ready' }), false);
  assert.equal(liveRunProgress({ ...generating, status: 'failed', progress: 95 }, (STARTED + 100) * 1000), 95);
  assert.equal(liveRunProgress(null), 0);
});
