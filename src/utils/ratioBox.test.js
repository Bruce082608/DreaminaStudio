import assert from 'node:assert/strict';
import test from 'node:test';
import { ratioBox } from './ratioBox.js';

test('ratio glyphs keep their shape inside the box, wide or tall', () => {
  assert.deepEqual(ratioBox('16:9', 24, 20), { width: 24, height: 14 });
  assert.deepEqual(ratioBox('9:16', 24, 20), { width: 11, height: 20 });
  assert.deepEqual(ratioBox('1:1', 24, 20), { width: 20, height: 20 });
  assert.deepEqual(ratioBox('21:9', 24, 20), { width: 24, height: 10 });
  // Unparseable input falls back to a square instead of a zero-size box.
  assert.deepEqual(ratioBox('', 24, 20), { width: 20, height: 20 });
});
