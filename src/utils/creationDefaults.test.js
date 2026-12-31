import assert from 'node:assert/strict';
import test from 'node:test';
import { creationDraftFromDefaults, pickRatio, selectableTaskModels } from './creationDefaults.js';

const allOn = { enabled: {}, defaultVideoModel: 'seedance2.0fast' };

test('without saved defaults the workspace starts on text to video', () => {
  assert.deepEqual(creationDraftFromDefaults(null, allOn), {
    taskType: 'text2video', selectedModel: null, ratio: '16:9', draftResolution: '720p', draftDuration: 5,
  });
});

test('saved values are kept when the chosen model supports them', () => {
  const draft = creationDraftFromDefaults(
    { taskType: 'text2image', model: '4.7', ratio: '3:4', resolution: '2k', duration: 5 },
    allOn,
  );
  assert.equal(draft.taskType, 'text2image');
  assert.equal(draft.selectedModel, '4.7');
  assert.equal(draft.ratio, '3:4');
});

test('a withdrawn model falls back to the default and values are moved into range', () => {
  const draft = creationDraftFromDefaults(
    { taskType: 'text2video', model: 'seedance2.0', ratio: '7:3', resolution: '8k', duration: 99 },
    { enabled: { 'seedance2.0': false }, defaultVideoModel: 'seedance2.0fast' },
  );
  assert.equal(draft.selectedModel, null);
  assert.equal(draft.ratio, '16:9');
  assert.equal(draft.draftResolution, '720p');
  assert.equal(draft.draftDuration, 15);
});

test('an unknown task type is replaced and tasks without ratios get none', () => {
  assert.equal(creationDraftFromDefaults({ taskType: 'not-a-task' }, allOn).taskType, 'text2video');
  assert.equal(creationDraftFromDefaults({ taskType: 'image2video' }, allOn).ratio, '');
  assert.equal(pickRatio(['1:1', '9:16'], '16:9'), '1:1');
});

test('only models on sale are selectable', () => {
  const models = selectableTaskModels('text2video', { enabled: { 'seedance2.0mini': false } }, false);
  assert.ok(models.includes('seedance2.0fast'));
  assert.ok(!models.includes('seedance2.0mini'));
});
