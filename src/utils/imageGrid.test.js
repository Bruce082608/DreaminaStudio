import assert from 'node:assert/strict';
import test from 'node:test';

import { imageGridLayout, resultAspect } from './imageGrid.js';

const shape = ({ columns, rows }) => ({ columns, rows });

test('resultAspect reads ratios and custom sizes', () => {
  assert.equal(resultAspect('16:9'), 16 / 9);
  assert.equal(resultAspect('', 1024, 512), 2);
  assert.equal(resultAspect(''), 1);
});

test('one image fills the stage', () => {
  assert.deepEqual(imageGridLayout(1, 1, 760, 480), { columns: 1, rows: 1, tileWidth: 480 });
  assert.equal(imageGridLayout(1, 16 / 9, 760, 480).tileWidth, 760);
});

test('four images pick the arrangement with the largest tiles', () => {
  // Landscape tiles in a wide stage: 2 × 2.
  assert.deepEqual(shape(imageGridLayout(4, 16 / 9, 760, 480, 10)), { columns: 2, rows: 2 });
  // Portrait tiles: one row of four.
  assert.deepEqual(shape(imageGridLayout(4, 9 / 16, 760, 480, 10)), { columns: 4, rows: 1 });
  // Square tiles in a wide stage: one row of four is still larger than 2 × 2.
  assert.deepEqual(shape(imageGridLayout(4, 1, 1000, 300, 10)), { columns: 4, rows: 1 });
});

test('every count up to ten fits all tiles inside the stage', () => {
  for (let count = 1; count <= 10; count += 1) {
    const { columns, rows, tileWidth } = imageGridLayout(count, 1, 760, 480, 10);
    assert.ok(columns * tileWidth + (columns - 1) * 10 <= 760, `count ${count} width`);
    assert.ok(rows * tileWidth + (rows - 1) * 10 <= 480, `count ${count} height`);
    assert.ok(columns * rows >= count, `count ${count}`);
    assert.ok((columns - 1) * rows < count || columns === 1, `count ${count} has an empty column`);
  }
});

test('an unmeasured stage falls back to a near-square grid', () => {
  assert.deepEqual(imageGridLayout(4, 1, 0, 0), { columns: 2, rows: 2, tileWidth: 0 });
  assert.deepEqual(imageGridLayout(3, 1, 0, 0), { columns: 2, rows: 2, tileWidth: 0 });
});
