import assert from 'node:assert/strict';
import test from 'node:test';
import { placeBubble } from './coachMark.js';

const viewport = { width: 1200, height: 800 };
const bubble = { width: 340, height: 220 };

test('the bubble sits below a target near the top, arrow under its centre', () => {
  const placed = placeBubble({ top: 10, bottom: 50, left: 900, right: 1000 }, bubble, viewport);
  assert.equal(placed.placement, 'bottom');
  assert.equal(placed.top, 66);
  assert.equal(placed.left, 780);
  assert.equal(placed.left + placed.arrowX, 950);
});

test('the bubble goes above a target near the bottom', () => {
  const placed = placeBubble({ top: 640, bottom: 690, left: 100, right: 200 }, bubble, viewport);
  assert.equal(placed.placement, 'top');
  assert.equal(placed.top, 640 - 16 - 220);
});

test('the bubble stays on screen and the arrow keeps off the rounded corner', () => {
  const placed = placeBubble({ top: 10, bottom: 50, left: 1170, right: 1195 }, bubble, viewport);
  assert.equal(placed.left, 1200 - 340 - 12);
  assert.equal(placed.arrowX, 340 - 22);
});

test('without a target, or without room, the bubble is centred without an arrow', () => {
  assert.deepEqual(placeBubble(null, bubble, viewport), { placement: 'center', left: 430, top: 290, arrowX: null });
  const tall = placeBubble({ top: 100, bottom: 700, left: 0, right: 1200 }, bubble, viewport);
  assert.equal(tall.placement, 'center');
});
