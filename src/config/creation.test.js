import assert from 'node:assert/strict';
import test from 'node:test';
import {
  calculateCreditCost,
  calculateTaskCreditCost,
  getJimengModelOption,
  getReferenceLimits,
  getTaskDurationRange,
  getTaskModels,
  getAvailableTaskModels,
  getDefaultTaskModel,
  getSelectedTaskModel,
  isModelAvailable,
  isTaskAvailable,
  getTaskRatios,
  getTaskResolutions,
  jimengModelOptions,
  modelDisplayName,
  taskMediaKind,
  taskRequiresPrompt,
  taskTypeOptions,
  validateGenerationDraft,
} from './creation.js';

test('administrator default applies to every model-based video task', () => {
  for (const defaultVideoModel of getTaskModels('text2video')) {
    for (const task of ['text2video', 'image2video', 'frames2video', 'multimodal2video']) {
      assert.equal(getDefaultTaskModel(task, { defaultVideoModel }), defaultVideoModel);
      assert.equal(getSelectedTaskModel(task, null, { defaultVideoModel }), defaultVideoModel);
    }
  }
  assert.equal(getDefaultTaskModel('text2image', { defaultVideoModel: 'seedance2.5' }), '5.0');
  assert.equal(getDefaultTaskModel('image2image', { defaultVideoModel: 'seedance2.5' }), '5.0');
  assert.equal(getDefaultTaskModel('multiframe2video', { defaultVideoModel: 'seedance2.5' }), '');
  assert.equal(getDefaultTaskModel('image_upscale', { defaultVideoModel: 'seedance2.5' }), '');
});

test('default refresh respects explicit choices, restored models and task compatibility', () => {
  assert.equal(getSelectedTaskModel('text2video', null, null), 'seedance2.0fast');
  const first = { defaultVideoModel: 'seedance2.5' };
  const changed = { defaultVideoModel: 'seedance2.0mini' };
  assert.equal(getSelectedTaskModel('text2video', null, first), 'seedance2.5');
  assert.equal(getSelectedTaskModel('text2video', null, changed), 'seedance2.0mini');
  assert.equal(getSelectedTaskModel('text2video', 'seedance2.0_vip', changed), 'seedance2.0_vip');
  assert.equal(getSelectedTaskModel('text2video', '5.0', changed), 'seedance2.0mini');
  changed.enabled = { 'seedance2.0_vip': false };
  assert.equal(getSelectedTaskModel('text2video', 'seedance2.0_vip', changed), 'seedance2.0_vip');
  // A new project clears the explicit choice and follows the current setting.
  assert.equal(getSelectedTaskModel('text2video', null, changed), 'seedance2.0mini');
});

test('unlisted or invalid defaults fall back to a listed compatible model', () => {
  assert.equal(getDefaultTaskModel('text2video', { defaultVideoModel: 'unknown' }), 'seedance2.0fast');
  const settings = { defaultVideoModel: 'seedance2.5', enabled: { 'seedance2.5': false } };
  assert.equal(getDefaultTaskModel('text2video', settings), 'seedance2.0fast');
  settings.enabled['seedance2.0fast'] = false;
  assert.equal(getDefaultTaskModel('text2video', settings), 'seedance2.0');
  settings.enabled = Object.fromEntries(getTaskModels('text2video').map((model) => [model, false]));
  assert.equal(getDefaultTaskModel('text2video', settings), '');
});

test('model listing controls are shared by every compatible task type', () => {
  const availability = { enabled: { 'seedance2.0_vip': false, '5.0': false, image_upscale: false } };
  for (const type of ['text2video', 'image2video', 'frames2video', 'multimodal2video']) {
    assert.equal(getAvailableTaskModels(type, availability).includes('seedance2.0_vip'), false);
    assert.equal(isTaskAvailable(type, availability), true);
  }
  assert.equal(getAvailableTaskModels('text2image', availability).includes('5.0'), false);
  assert.equal(getAvailableTaskModels('image2image', availability).includes('5.0'), false);
  assert.equal(isTaskAvailable('image_upscale', availability), false);
  assert.equal(isTaskAvailable('multiframe2video', availability), true);
  assert.equal(isModelAvailable('text2video', 'seedance2.0', availability), true);
});

test('listing defaults remain compatible and completely disabled model groups are unavailable', () => {
  assert.deepEqual(getAvailableTaskModels('text2video', null), getTaskModels('text2video'));
  const availability = { enabled: Object.fromEntries(getTaskModels('text2image').map((model) => [model, false])) };
  assert.equal(isTaskAvailable('text2image', availability), false);
  assert.equal(isTaskAvailable('image2image', availability), false);
  availability.enabled['5.0'] = true;
  assert.deepEqual(getAvailableTaskModels('text2image', availability), ['5.0']);
  assert.equal(isTaskAvailable('text2image', availability), true);
});

test('Seedance 2.5 is selectable and costs 130 credits per five seconds', () => {
  const model = getJimengModelOption('seedance2.5');

  assert.equal(model.label, 'Seedance 2.5');
  assert.equal(model.pricePer5, 130);
  assert.equal(jimengModelOptions.filter((item) => item.value === 'seedance2.5').length, 1);
  assert.equal(calculateCreditCost('seedance2.5', [5]), 130);
  assert.equal(calculateCreditCost('seedance2.5', [10]), 260);
  assert.equal(calculateCreditCost('seedance2.5', [15]), 390);
});

test('all six models advertised by the active Dreamina account are selectable', () => {
  assert.deepEqual(
    jimengModelOptions.map((item) => item.value),
    [
      'seedance2.0fast',
      'seedance2.0',
      'seedance2.0_vip',
      'seedance2.0fast_vip',
      'seedance2.5',
      'seedance2.0mini',
    ],
  );
  assert.equal(getJimengModelOption('seedance2.0_vip').pricePer5, 70);
  assert.equal(getJimengModelOption('seedance2.0fast_vip').pricePer5, 45);
});

test('all eight official task types are exposed with the correct media kind', () => {
  assert.deepEqual(
    taskTypeOptions.map((option) => option.value),
    [
      'text2video',
      'image2video',
      'multimodal2video',
      'frames2video',
      'multiframe2video',
      'text2image',
      'image2image',
      'image_upscale',
    ],
  );
  assert.equal(taskMediaKind('text2image'), 'image');
  assert.equal(taskMediaKind('image_upscale'), 'image');
  assert.equal(taskMediaKind('multiframe2video'), 'video');
});

test('per-task model lists only expose enabled site models', () => {
  assert.deepEqual(
    getTaskModels('text2image'),
    ['4.6', '4.7', '5.0', '5.0Pro'],
  );
  assert.deepEqual(getTaskModels('image2image'), ['4.6', '4.7', '5.0', '5.0Pro']);
  assert.ok(getTaskModels('text2video').includes('seedance2.5'));
  assert.ok(!getTaskModels('image2video').includes('seedance1.0fast'));
  assert.ok(!getTaskModels('image2video').includes('seedance1.5pro'));
  assert.ok(!getTaskModels('frames2video').includes('seedance1.5pro'));
  assert.ok(!getTaskModels('frames2video').includes('seedance1.0fast'));
  // 图片放大与智能多帧不提供 model_version。
  assert.deepEqual(getTaskModels('image_upscale'), []);
  assert.deepEqual(getTaskModels('multiframe2video'), []);
});

test('enabled model resolutions mirror the supported matrix', () => {
  assert.deepEqual(getTaskResolutions('text2image', '3.0'), []);
  assert.deepEqual(getTaskResolutions('text2image', '5.0'), ['2k', '4k']);
  // Seedream 5.0 Pro 支持 1.5k，且已移除 1k。
  assert.deepEqual(getTaskResolutions('text2image', '5.0Pro'), ['1.5k', '2k', '4k']);
  assert.deepEqual(getTaskResolutions('image_upscale', ''), ['2k', '4k', '8k']);
  // Seedance 2.5 支持 480P/720P/1080P；seedance2.0_vip 支持 4k。
  assert.deepEqual(getTaskResolutions('text2video', 'seedance2.5'), ['480p', '720p', '1080p']);
  assert.deepEqual(getTaskResolutions('text2video', 'seedance2.0_vip'), ['720p', '1080p', '4k']);
  assert.deepEqual(getTaskResolutions('text2video', 'seedance2.0fast'), ['720p']);
  // 智能多帧可指定 720P 或 1080P。
  assert.deepEqual(getTaskResolutions('multiframe2video', ''), ['720p', '1080p']);
});

test('duration ranges depend on the selected model', () => {
  assert.deepEqual(getTaskDurationRange('text2video', 'seedance2.5'), [4, 30]);
  assert.deepEqual(getTaskDurationRange('text2video', 'seedance2.0fast'), [4, 15]);
  assert.equal(getTaskDurationRange('image2video', 'seedance1.0fast'), null);
  assert.equal(getTaskDurationRange('frames2video', 'seedance1.5pro'), null);
  // 图像任务与智能多帧没有 duration 参数。
  assert.equal(getTaskDurationRange('text2image', '5.0'), null);
  assert.equal(getTaskDurationRange('multiframe2video', ''), null);
});

test('ratio lists are only offered where the official CLI accepts --ratio', () => {
  assert.deepEqual(
    getTaskRatios('text2image'),
    ['21:9', '16:9', '3:2', '4:3', '1:1', '3:4', '2:3', '9:16'],
  );
  assert.deepEqual(
    getTaskRatios('text2video'),
    ['1:1', '3:4', '16:9', '4:3', '9:16', '21:9'],
  );
  // 画幅由输入图片推断的命令不提供 --ratio。
  assert.deepEqual(getTaskRatios('image2video'), []);
  assert.deepEqual(getTaskRatios('frames2video'), []);
  assert.deepEqual(getTaskRatios('multiframe2video'), []);
  assert.deepEqual(getTaskRatios('image_upscale'), []);
});

test('reference limits follow the official per-command input rules', () => {
  assert.deepEqual(getReferenceLimits('image2image', '5.0').image, [1, 10]);
  assert.deepEqual(getReferenceLimits('image_upscale', '').image, [1, 1]);
  assert.deepEqual(getReferenceLimits('frames2video', 'seedance2.0_vip').image, [2, 2]);
  assert.deepEqual(getReferenceLimits('multiframe2video', '').image, [2, 20]);
  const defaultLimits = getReferenceLimits('multimodal2video', 'seedance2.0_vip');
  assert.deepEqual(defaultLimits.image, [0, 9]);
  assert.equal(defaultLimits.video, 3);
  assert.equal(defaultLimits.audio, 3);
  const seedance25Limits = getReferenceLimits('multimodal2video', 'seedance2.5');
  assert.deepEqual(seedance25Limits.image, [0, 30]);
  assert.equal(seedance25Limits.video, 10);
  assert.equal(seedance25Limits.audio, 10);
});

test('prompt requirements match the official commands', () => {
  assert.equal(taskRequiresPrompt('text2image'), true);
  assert.equal(taskRequiresPrompt('image_upscale'), false);
  assert.equal(taskRequiresPrompt('multimodal2video'), false);
  assert.equal(taskRequiresPrompt('multiframe2video', 2), true);
  assert.equal(taskRequiresPrompt('multiframe2video', 3), false);
});

const baseText2Image = {
  taskType: 'text2image',
  prompt: '一只猫',
  model: '5.0',
  ratio: '1:1',
  resolution: '2k',
  generateNum: 1,
};

test('a valid text2image draft passes validation', () => {
  assert.equal(validateGenerationDraft(baseText2Image), '');
});

test('ratio and custom width/height are mutually exclusive', () => {
  const error = validateGenerationDraft({
    ...baseText2Image,
    width: 1024,
    height: 1024,
  });
  assert.match(error, /不能同时使用/);
});

test('custom size requires both width and height and respects per-resolution limits', () => {
  assert.match(
    validateGenerationDraft({ ...baseText2Image, ratio: '', width: 1024 }),
    /同时提供/,
  );
  assert.match(
    validateGenerationDraft({ ...baseText2Image, ratio: '', width: 100, height: 100 }),
    /768-3072/,
  );
  assert.match(
    validateGenerationDraft({ ...baseText2Image, ratio: '', width: 3072, height: 3072 }),
    /总像素/,
  );
  assert.equal(
    validateGenerationDraft({ ...baseText2Image, ratio: '', width: 2048, height: 2048 }),
    '',
  );
  // 仅图像命令支持自定义宽高。
  assert.match(
    validateGenerationDraft({
      taskType: 'text2video',
      prompt: '一只猫',
      model: 'seedance2.0fast',
      resolution: '720p',
      duration: 5,
      width: 1024,
      height: 1024,
    }),
    /仅文生图 \/ 图生图/,
  );
});

test('generate_num must stay within 1-10 and is image-only', () => {
  assert.match(validateGenerationDraft({ ...baseText2Image, generateNum: 0 }), /1-10/);
  assert.match(validateGenerationDraft({ ...baseText2Image, generateNum: 11 }), /1-10/);
  assert.equal(validateGenerationDraft({ ...baseText2Image, generateNum: 10 }), '');
  assert.match(
    validateGenerationDraft({
      taskType: 'text2video',
      prompt: '一只猫',
      model: 'seedance2.0fast',
      resolution: '720p',
      duration: 5,
      generateNum: 2,
    }),
    /不支持一次生成多个结果/,
  );
});

test('resolution must be explicit and supported by the selected model', () => {
  assert.match(validateGenerationDraft({ ...baseText2Image, resolution: '' }), /分辨率/);
  // 5.0 不支持 1k。
  assert.match(validateGenerationDraft({ ...baseText2Image, resolution: '1k' }), /不支持分辨率 1k/);
  // seedance2.0fast 不支持 1080p。
  assert.match(
    validateGenerationDraft({
      taskType: 'text2video',
      prompt: '一只猫',
      model: 'seedance2.0fast',
      resolution: '1080p',
      duration: 5,
    }),
    /不支持分辨率 1080p/,
  );
});

test('video duration is clamped per model, up to 30 seconds on Seedance 2.5', () => {
  const seedance25 = {
    taskType: 'text2video',
    prompt: '一只猫',
    model: 'seedance2.5',
    resolution: '720p',
  };
  assert.equal(validateGenerationDraft({ ...seedance25, duration: 30 }), '');
  assert.match(validateGenerationDraft({ ...seedance25, duration: 31 }), /4-30 秒/);
  assert.match(
    validateGenerationDraft({
      ...seedance25,
      model: 'seedance2.0fast',
      duration: 16,
    }),
    /4-15 秒/,
  );
});

test('multimodal reference counts follow the per-model limits', () => {
  const base = {
    taskType: 'multimodal2video',
    model: 'seedance2.0_vip',
    resolution: '720p',
    duration: 5,
  };
  assert.match(validateGenerationDraft({ ...base }), /至少需要上传一个参考素材/);
  // 默认模型要求至少一个视觉素材，纯音频不行。
  assert.match(validateGenerationDraft({ ...base, audioCount: 1 }), /图片或一个视频/);
  assert.equal(validateGenerationDraft({ ...base, imageCount: 1 }), '');
  assert.match(validateGenerationDraft({ ...base, imageCount: 10 }), /最多上传 9 张图片/);
  assert.match(validateGenerationDraft({ ...base, imageCount: 1, videoCount: 4 }), /最多上传 3 个视频/);
  // Seedance 2.5 允许纯音频输入且上限更高。
  assert.equal(
    validateGenerationDraft({ ...base, model: 'seedance2.5', audioCount: 1 }),
    '',
  );
  assert.equal(
    validateGenerationDraft({ ...base, model: 'seedance2.5', imageCount: 30 }),
    '',
  );
});

test('non-multimodal tasks reject video/audio references and enforce image counts', () => {
  assert.match(
    validateGenerationDraft({
      taskType: 'text2video',
      prompt: '一只猫',
      model: 'seedance2.0fast',
      resolution: '720p',
      duration: 5,
      videoCount: 1,
    }),
    /不支持上传视频或音频素材/,
  );
  assert.match(
    validateGenerationDraft({
      taskType: 'frames2video',
      model: 'seedance2.0_vip',
      resolution: '720p',
      duration: 5,
      imageCount: 1,
    }),
    /首帧与尾帧两张图片/,
  );
  assert.match(
    validateGenerationDraft({
      taskType: 'image_upscale',
      model: '',
      resolution: '4k',
      imageCount: 0,
    }),
    /上传该任务需要的输入图片/,
  );
});

test('multiframe drafts follow the official transition rules', () => {
  const base = {
    taskType: 'multiframe2video',
    model: '',
    resolution: '1080p',
  };
  assert.match(
    validateGenerationDraft({ ...base, imageCount: 2, transitionDurations: [3] }),
    /需要填写提示词/,
  );
  assert.equal(
    validateGenerationDraft({
      ...base,
      prompt: '两帧过渡',
      imageCount: 2,
      transitionDurations: [3],
    }),
    '',
  );
  assert.match(
    validateGenerationDraft({
      ...base,
      imageCount: 3,
      transitionPrompts: ['只有一条'],
      transitionDurations: [3, 3],
    }),
    /2 条转场提示词/,
  );
  assert.equal(
    validateGenerationDraft({
      ...base,
      imageCount: 3,
      transitionPrompts: ['一到二', '二到三'],
      transitionDurations: [3, 3],
    }),
    '',
  );
  assert.match(
    validateGenerationDraft({
      ...base,
      imageCount: 3,
      transitionPrompts: ['一到二', '二到三'],
      transitionDurations: [9, 3],
    }),
    /1-8 秒/,
  );
});

test('credit estimates match the backend pricing tables', () => {
  assert.equal(
    calculateTaskCreditCost({ ...baseText2Image, generateNum: 3 }),
    12,
  );
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'image2image',
      model: '5.0Pro',
      resolution: '1.5k',
      generateNum: 2,
    }),
    12,
  );
  assert.equal(
    calculateTaskCreditCost({ taskType: 'image_upscale', resolution: '8k' }),
    12,
  );
  // seedance2.5 10 秒 1080p：2 个 5 秒块 × 130 × 2 = 520。
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'text2video',
      model: 'seedance2.5',
      resolution: '1080p',
      duration: 10,
    }),
    520,
  );
  // 智能多帧 6 秒 1080p：2 个 5 秒块 × 15 × 2 = 60。
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'multiframe2video',
      resolution: '1080p',
      imageCount: 3,
      transitionDurations: [3, 3],
    }),
    60,
  );
});

test('model display names cover enabled image and video models', () => {
  assert.equal(modelDisplayName('text2image', '5.0Pro'), 'Seedream 5.0 Pro');
  assert.equal(modelDisplayName('image2video', 'seedance2.5'), 'Seedance 2.5');
  assert.equal(modelDisplayName('image_upscale', ''), '官方默认');
});
