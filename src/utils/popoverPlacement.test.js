import assert from 'node:assert/strict';
import test from 'node:test';
import { computePopoverPlacement } from './popoverPlacement.js';

test('a fixed composer direction ignores list height and caps the scroll area on that side', () => {
  for (const desiredHeight of [150, 384, 1450]) {
    const input = {
      triggerRect: { left: 250, right: 380, top: 490, bottom: 530 },
      parentRect: { left: 250 }, menuWidth: 400, desiredHeight, viewportWidth: 1280, viewportHeight: 900,
    };
    const web = computePopoverPlacement({ ...input, direction: 'below' });
    assert.equal(web.above, false);
    assert.equal(web.availableHeight, 354);
    assert.equal(web.transformOrigin, 'top left');
    const desktop = computePopoverPlacement({ ...input, direction: 'above' });
    assert.equal(desktop.above, true);
    assert.equal(desktop.availableHeight, 474);
  }
});

test('clamps right-overflowing params panel inside composer and viewport', () => {
  // Reproduces Image 1: trigger near right edge of a 760px window, menuWidth=344px.
  const res = computePopoverPlacement({
    triggerRect: { left: 570, right: 608, top: 530, bottom: 568 },
    parentRect: { left: 570 },
    menuWidth: 344,
    desiredHeight: 420,
    viewportWidth: 760,
    viewportHeight: 620,
    boundsRect: { left: 224, right: 744 },
    align: 'start',
    padding: 12,
  });

  // Should shift left so right edge <= 744 (viewportLeft = 744 - 344 = 400; relative left = 400 - 570 = -170).
  assert.equal(res.left, -170);
  assert.equal(res.above, true);
  assert.equal(res.availableHeight, 514);
  assert.equal(res.transformOrigin, 'bottom right');
});

test('clamps left-overflowing popover to composer/viewport left padding', () => {
  const res = computePopoverPlacement({
    triggerRect: { left: 10, right: 48, top: 400, bottom: 438 },
    parentRect: { left: 10 },
    menuWidth: 320,
    desiredHeight: 280,
    viewportWidth: 920,
    viewportHeight: 800,
    boundsRect: { left: 224, right: 900 },
    align: 'end',
    padding: 12,
  });

  // align='end' would put viewportLeft = 48 - 320 = -272; clamped to minLeft = 224 (relative left = 214).
  assert.equal(res.left, 214);
  assert.equal(res.above, false);
  assert.equal(res.availableHeight, 346);
  assert.equal(res.transformOrigin, 'top right');
});

test('falls back to viewport bounds when composer is narrower than menuWidth', () => {
  const res = computePopoverPlacement({
    triggerRect: { left: 400, right: 438, top: 120, bottom: 158 },
    parentRect: { left: 400 },
    menuWidth: 344,
    desiredHeight: 240,
    viewportWidth: 760,
    viewportHeight: 680,
    boundsRect: { left: 300, right: 560 },
    align: 'start',
    padding: 12,
  });

  // Composer is 260px < 344px, so viewport bounds [12, 748] are used -> left stays 0 (viewportLeft=400).
  assert.equal(res.left, 0);
  assert.equal(res.above, false);
  assert.equal(res.maxWidth, 736);
  assert.equal(res.transformOrigin, 'top left');
});
