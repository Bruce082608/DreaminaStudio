import test from 'node:test';
import assert from 'node:assert/strict';
import {
  ASSET_DRAG_TYPE,
  assetStem,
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
