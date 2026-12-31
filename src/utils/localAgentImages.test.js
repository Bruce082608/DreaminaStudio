import assert from 'node:assert/strict';
import test from 'node:test';
import { addLibraryImages, prepareAgentImages, splitLibraryReferences } from './localAgentImages.js';
import { splitStudioMemory, withStudioMemory } from './localAgentMemory.js';

const catalog = Array.from({ length: 5 }, (_, i) => ({
  id: 'asset-' + i, name: '画面 ' + i + '.png', category: i ? 'scene' : 'character',
  thumbUrl: '/thumbs/private?signature=private-signature',
}));
const signal = new AbortController().signal;

test('library selection trusts the current catalog, deduplicates in order and shares the local image limit', () => {
  const local = { id: 'local-file', name: '上传.png' };
  const requested = [
    { id: 'asset-2', name: 'forged', thumbUrl: 'https://invalid.example/image' }, catalog[2], ...catalog,
  ];
  const { images, error } = addLibraryImages([local], requested, catalog);
  assert.match(error, /最多添加 4/);
  assert.deepEqual(images.map((image) => image.name), [local.name, catalog[2].name, catalog[0].name, catalog[1].name]);
  assert.doesNotMatch(JSON.stringify(images), /private|forged|https:/);
  const invalid = addLibraryImages([], [{ id: 'from-another-account' }], catalog);
  assert.equal(invalid.images.length, 0);
  assert.match(invalid.error, /找不到/);
});

test('asset metadata survives a work memory roundtrip without keys, raw URLs or duplicate image placeholders', async (t) => {
  const images = addLibraryImages([], [catalog[2], catalog[0]], catalog).images;
  const text = '按顺序使用这两张图片';
  const original = await prepareAgentImages({ text, images, catalog, vision: false, signal, token: 'secret' });
  assert.deepEqual(original.images, []);
  assert.match(original.text, /imageIds/);
  assert.doesNotMatch(original.text, /private|thumbUrl|secret/);
  t.mock.method(globalThis, 'fetch', async () => Response.json({ balance: 7 }));
  const memory = await withStudioMemory(original.text, 'secret', { draft: { taskType: 'text2image' } }, signal);
  const shown = splitStudioMemory(memory + '\n〔图片〕\n〔图片〕\n〔图片〕');
  assert.equal(shown.data.积分余额, 7);
  assert.deepEqual(splitLibraryReferences(shown.text), {
    text: text + '\n〔图片〕',
    references: [{ index: 1, id: catalog[2].id, name: catalog[2].name, category: '场景' },
      { index: 2, id: catalog[0].id, name: catalog[0].name, category: '角色' }],
  });
  const partial = original.text.slice(0, -8);
  assert.deepEqual(splitLibraryReferences(partial), { text: partial, references: [] });
});

test('removed images, slash commands and an aborted selection never turn into a partial prompt', async () => {
  const images = addLibraryImages([], [catalog[0]], catalog).images;
  const input = { images, catalog, text: '看看图', vision: false, signal };
  await assert.rejects(prepareAgentImages({ ...input, catalog: [] }), /已不在素材库/);
  await assert.rejects(prepareAgentImages({ ...input, text: '/compact' }), /斜杠命令/);
  await assert.rejects(prepareAgentImages({ ...input, signal: AbortSignal.abort() }), { name: 'AbortError' });
  const local = { mimeType: 'image/jpeg', data: 'payload', name: '本地文件' };
  assert.deepEqual(await prepareAgentImages({ ...input, images: [local], vision: true }), {
    text: input.text, images: [{ mimeType: 'image/jpeg', data: 'payload' }],
  });
});
