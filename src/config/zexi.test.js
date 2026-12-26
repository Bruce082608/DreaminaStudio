import assert from 'node:assert/strict';
import test from 'node:test';
import {
  calculateTaskCreditCost, canUpscaleRun, getReferenceLimits, getTaskDurationRange, getTaskModels,
  getTaskRatios, getTaskResolutions, isModelAvailable, isPerVideoModel, modelDisplayName,
  modelMenuLabel, modelProvider, validateGenerationDraft, zexiEstimatedCostYuan, zexiModels, zexiStatusLabels,
} from './creation.js';
import { runStageLabel } from '../utils/appConstants.js';
import { providerQueueLabels } from '../utils/queueFormat.js';
import { normalizeDraft } from '../utils/draftStorage.ts';

const pricing = { zexiCreditsPerYuan: 21, zexiMinimumCredits: 10 };
const draft = { taskType: 'multimodal2video', model: 'zexi_seedance-select-2.0', prompt: '水波', ratio: '16:9', resolution: '720p', duration: 5 };
const withVideo = { ...draft, videoCount: 1, referenceVideoDurations: [2.3] };

test('Zexi catalogue defaults off and supports explicit listing independently of public status', () => {
  assert.equal(Object.keys(zexiModels).length, 24);
  for (const [model, { id, label, status }] of Object.entries(zexiModels)) {
    assert.equal(model, `zexi_${id}`);
    assert.equal(modelProvider(model), 'zexi');
    assert.ok(isPerVideoModel(model));
    assert.ok(getTaskModels('text2video').includes(model));
    assert.ok(!getTaskModels('text2image').includes(model));
    assert.equal(modelMenuLabel('text2video', model), label);
    assert.equal(modelDisplayName('text2video', model), `${label} · 泽西`);
    assert.ok(zexiStatusLabels[status]);
    assert.equal(isModelAvailable('text2video', model, { enabled: {} }), false);
    assert.equal(isModelAvailable('text2video', model, { enabled: { [model]: true } }), true);
    for (const resolution of getTaskResolutions('text2video', model)) {
      assert.ok(calculateTaskCreditCost({ ...draft, model, resolution }, pricing) >= 10);
    }
  }
  assert.equal(zexiStatusLabels.unavailable, '官网维护中');
  assert.equal(canUpscaleRun({ jimengModel: draft.model, status: 'completed', resolution: '720p' }, { enabled: { novel_video_upscale: true } }), false);
  assert.equal(providerQueueLabels({ source: 'zexi' }).name, '泽西');
  for (const stage of ['queued', 'waiting_external', 'generating']) assert.match(runStageLabel(`zexi_${stage}`), /泽西/);
});

test('Zexi request, second and combined quotes honor input tiers, total seconds and minimum', () => {
  const quote = (options, config = pricing) => calculateTaskCreditCost({ ...draft, ...options }, config);
  assert.equal(quote({}), 53);
  assert.equal(quote(withVideo), 58);
  assert.equal(quote({ ...withVideo, referenceVideoDurations: [] }), null);
  assert.equal(quote({ resolution: 'invalid' }), null);
  assert.equal(quote({}, null), null);
  assert.equal(quote({}, { ...pricing, zexiCreditsPerYuan: 1 }), 10);
  assert.equal(quote({ model: 'zexi_minimax-h3', duration: 15 }), 21);
  assert.equal(quote({ model: 'zexi_minimax-h3', duration: 4 }, { ...pricing, zexiCreditsPerYuan: 21.5 }), 22);
  assert.equal(quote({ model: 'zexi_happywan', referenceVideoDurations: [2.2, 2.2] }), 57);
  assert.equal(quote({ model: 'zexi_happywan', referenceVideoDurations: [2.2, 2.3] }), 63);
  assert.equal(quote({ model: 'zexi_wan3.0-video', referenceVideoDurations: [2.2, 2.2] }), 51);
});

test('Zexi token quotes use Ark dimensions, video rate and four-second input floor', () => {
  const model = 'zexi_doubao-seedance-2-5-flash-261115';
  const cost = (input) => zexiEstimatedCostYuan(model, '720p', '16:9', 5, input);
  const perSecond = 1280 * 720 * 24 / 1024;
  assert.equal(cost(0), perSecond * 5 * 32.87018 / 1e6);
  assert.equal(cost(2.3), perSecond * 9 * 20.191682 / 1e6);
  assert.equal(cost(4.1), perSecond * 10 * 20.191682 / 1e6);
  assert.equal(calculateTaskCreditCost({ ...withVideo, model }, pricing), Math.ceil(cost(2.3) * 21));
});

test('Zexi frame ratios, prompts and conditional media limits follow the contract', () => {
  const validate = (options) => validateGenerationDraft({ ...withVideo, ...options });
  const flash = 'zexi_seedance-select-flash';
  const mini = 'zexi_seedance-select-mini';
  assert.deepEqual(getTaskRatios('frames2video', mini), getTaskRatios('text2video', mini));
  assert.match(validateGenerationDraft({ ...draft, taskType: 'frames2video', ratio: '', imageCount: 2 }), /画幅/);
  assert.match(validate({ model: 'zexi_sd2.5-速抛' }), /至少需要一张图片/);
  assert.match(validate({ model: 'zexi_minimax-h3' }), /视频/);
  assert.match(validate({ prompt: '' }), /提示词/);
  assert.equal(validate({ prompt: '', model: 'zexi_magi-2', resolution: '1080p' }), '');
  assert.deepEqual(getReferenceLimits(draft.taskType, flash).image, [0, 30]);
  assert.deepEqual(getReferenceLimits(draft.taskType, flash, 1).image, [0, 10]);
  assert.match(validate({ model: flash, imageCount: 11 }), /10 张/);
  assert.match(validate({ model: flash, audioCount: 6 }), /5 个音频/);
  assert.deepEqual(getTaskDurationRange(draft.taskType, mini, 1), [5, 15]);
  assert.match(validate({ model: mini, duration: 4 }), /5-15/);
  assert.match(validate({ referenceVideoDurations: [] }), /读取/);
  assert.match(validate({ videoCount: 2, referenceVideoDurations: [8, 8] }), /总时长/);
});

test('HappyWan accepts 45 seconds and restores all 70 references including video metadata', () => {
  const model = 'zexi_happywan';
  const full = { ...draft, model, duration: 45, imageCount: 50, audioCount: 10, videoCount: 10, referenceVideoDurations: Array(10).fill(45) };
  assert.equal(validateGenerationDraft(full), '');
  assert.match(validateGenerationDraft({ ...full, imageCount: 51 }), /50 张/);
  assert.match(validateGenerationDraft({ ...full, duration: 46 }), /4-45/);
  assert.match(validateGenerationDraft({ ...withVideo, model, referenceVideoDurations: [46] }), /2-45/);
  const references = Array.from({ length: 70 }, (_, index) => ({
    id: String(index), name: `ref-${index}`, mediaKind: index < 50 ? 'image' : index < 60 ? 'video' : 'audio', durationSeconds: 45,
  }));
  const restored = normalizeDraft({ selectedModel: model, draftDuration: 45, taskType: draft.taskType, references });
  assert.equal(restored.references.length, 70);
  assert.equal(restored.references[59].durationSeconds, 45);
  assert.equal(restored.draftDuration, 45);
});
