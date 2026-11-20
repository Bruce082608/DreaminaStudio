import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ASSET_DRAG_TYPE,
  assetCategory,
  assetStem,
  categoryAssetIds,
  moveAsset,
  formatAssetSize,
  isAssetDrag,
  readDraggedAsset,
  uniqueAssetRoleName,
  writeDraggedAsset,
} from './assetLibrary.js';

function fakeDataTransfer() {
  const store = new Map();
  return {
    effectAllowed: 'all',
    get types() {
      return Array.from(store.keys());
    },
    setData(type, value) {
      store.set(type, value);
    },
    getData(type) {
      return store.get(type) || '';
    },
  };
}

test('drag payload round-trips and ignores foreign drags', () => {
  const transfer = fakeDataTransfer();
  writeDraggedAsset(transfer, { id: 'ref-1', name: '主角.png', size: 10 });
  assert.equal(transfer.effectAllowed, 'copy');
  assert.ok(isAssetDrag(transfer));
  assert.deepEqual(readDraggedAsset(transfer), { id: 'ref-1', name: '主角.png' });

  const other = fakeDataTransfer();
  other.setData('text/plain', 'hello');
  assert.equal(isAssetDrag(other), false);
  assert.equal(readDraggedAsset(other), null);

  const broken = fakeDataTransfer();
  broken.setData(ASSET_DRAG_TYPE, '{not json');
  assert.equal(readDraggedAsset(broken), null);
});

test('role names use the file stem and stay unique', () => {
  assert.equal(assetStem('主角.png'), '主角');
  assert.equal(assetStem('scene.final.webp'), 'scene.final');
  assert.equal(uniqueAssetRoleName('主角.png', []), '主角');
  assert.equal(uniqueAssetRoleName('主角.png', ['主角']), '主角 2');
  assert.equal(uniqueAssetRoleName('主角.png', ['主角', '主角 2']), '主角 3');
  assert.equal(uniqueAssetRoleName('Hero.PNG', ['hero']), 'Hero 2');
  assert.equal(uniqueAssetRoleName('.png', []), '.png');
  const long = uniqueAssetRoleName(`${'长'.repeat(30)}.png`, ['长'.repeat(24)]);
  assert.ok(long.length <= 24);
  assert.ok(long.endsWith(' 2'));
});

test('sizes are readable', () => {
  assert.equal(formatAssetSize(512), '512 B');
  assert.equal(formatAssetSize(2048), '2 KB');
  assert.equal(formatAssetSize(3 * 1024 * 1024), '3.0 MB');
});

test('assets without a category read as characters', () => {
  assert.equal(assetCategory({}), 'character');
  assert.equal(assetCategory({ category: 'prop' }), 'character');
  assert.equal(assetCategory({ category: 'scene' }), 'scene');
});

const library = [
  { id: 'a', category: 'character', status: 'ready' },
  { id: 's1', category: 'scene', status: 'ready' },
  { id: 'b' , status: 'ready' },
  { id: 'up', category: 'character', status: 'uploading' },
  { id: 's2', category: 'scene', status: 'ready' },
];
const ids = (list) => list.map((item) => item.id);

test('moveAsset reorders within a category', () => {
  const next = moveAsset(library, 'b', 'character', 'a');
  assert.deepEqual(ids(next), ['b', 'a', 's1', 'up', 's2']);
  assert.deepEqual(categoryAssetIds(next, 'character'), ['b', 'a']);
  assert.deepEqual(categoryAssetIds(next, 'scene'), ['s1', 's2']);
  // Dropping onto itself, or at the end where it already is, changes nothing.
  assert.equal(moveAsset(library, 'a', 'character', 'a'), library);
  assert.equal(moveAsset(library, 's2', 'scene'), library);
});

test('moveAsset moves into the other category', () => {
  const before = moveAsset(library, 'a', 'scene', 's2');
  assert.deepEqual(categoryAssetIds(before, 'scene'), ['s1', 'a', 's2']);
  assert.deepEqual(categoryAssetIds(before, 'character'), ['b']);
  const atEnd = moveAsset(library, 's1', 'character');
  assert.deepEqual(ids(atEnd), ['a', 'b', 'up', 's1', 's2']);
  assert.equal(assetCategory(atEnd[3]), 'character');
  const intoEmpty = moveAsset([{ id: 'x', category: 'character', status: 'ready' }], 'x', 'scene');
  assert.deepEqual(categoryAssetIds(intoEmpty, 'scene'), ['x']);
  assert.equal(moveAsset(library, 'missing', 'scene'), library);
});
