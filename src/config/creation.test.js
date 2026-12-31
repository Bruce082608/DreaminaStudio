import assert from 'node:assert/strict';
import test from 'node:test';
import {
  calculateTaskCreditCost,
  creditYuanHint,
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
  calculateArkCreditCost,
  calculateMinimaxCreditCost,
  minimaxEstimatedCostFen,
  modelMenuLabel,
  modelProviderGroups,
  arkEstimatedCostYuan,
  isAdminOnlyModel,
  isModelVisibleTo,
  isPerVideoModel,
  modelProvider,
  calculateFollowUpCreditCost,
  calculateNovelVideoCreditCost,
  calculateVideoUpscaleCreditCost,
  canFinalizeRun,
  canUpscaleRun,
  getGenerateNumRange,
  getRunUpscaleTargets,
  getTaskTypeOption,
  isNovelModel,
} from './creation.js';

test('administrator default applies to every model-based video task', () => {
  // The local Wan2.2 lane is admin-only and cannot be the site default.
  for (const defaultVideoModel of getTaskModels('text2video').filter((model) => !isAdminOnlyModel(model))) {
    for (const task of ['text2video', 'image2video', 'frames2video', 'multimodal2video']) {
      // A few models are reference-only (no first / last frame); the default
      // applies wherever the model exists and falls back elsewhere.
      if (!getTaskModels(task).includes(defaultVideoModel)) {
        assert.equal(modelProvider(getDefaultTaskModel(task, { defaultVideoModel })), 'jimeng');
        continue;
      }
      const settings = { defaultVideoModel, enabled: { [defaultVideoModel]: true } };
      assert.equal(getDefaultTaskModel(task, settings), defaultVideoModel);
      assert.equal(getSelectedTaskModel(task, null, settings), defaultVideoModel);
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
  assert.deepEqual(getAvailableTaskModels('text2video', null), getTaskModels('text2video').filter((model) => modelProvider(model) !== 'zexi'));
  const availability = { enabled: Object.fromEntries(getTaskModels('text2image').map((model) => [model, false])) };
  assert.equal(isTaskAvailable('text2image', availability), false);
  assert.equal(isTaskAvailable('image2image', availability), false);
  availability.enabled['5.0'] = true;
  assert.deepEqual(getAvailableTaskModels('text2image', availability), ['5.0']);
  assert.equal(isTaskAvailable('text2image', availability), true);
});

test('Seedance 2.5 is selectable in the jimeng model catalog without hardcoded prices', () => {
  const model = getJimengModelOption('seedance2.5');

  assert.equal(model.label, 'Seedance 2.5');
  assert.equal('pricePer5' in model, false);
  assert.equal(jimengModelOptions.filter((item) => item.value === 'seedance2.5').length, 1);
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
  assert.equal(getJimengModelOption('seedance2.0_vip').label, 'Seedance 2.0 VIP');
  assert.equal(getJimengModelOption('seedance2.0fast_vip').label, 'Seedance 2.0 Fast VIP');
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
    ['4.6', '4.7', '5.0', '5.0Pro', '5.5'],
  );
  assert.deepEqual(getTaskModels('image2image'), ['4.6', '4.7', '5.0', '5.0Pro', '5.5']);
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
  // Seedream 5.5 走即梦短剧 CLI 通道：只有 1.5K / 2K，文生图 / 图生图均可选。
  assert.deepEqual(getTaskResolutions('text2image', '5.5'), ['1.5k', '2k']);
  assert.deepEqual(getTaskResolutions('image2image', '5.5'), ['1.5k', '2k']);
  assert.ok(getTaskModels('text2image').includes('5.5'));
  assert.ok(getTaskModels('image2image').includes('5.5'));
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

const samplePricing = {
  videoModels: {
    'seedance2.5': 130, 'seedance2.0': 15, 'seedance2.0fast': 10,
    'seedance2.0_vip': 70, 'seedance2.0fast_vip': 45, 'seedance2.0mini': 30,
  },
  videoResolutionMultipliers: { '480p': 1, '720p': 1, '1080p': 2, '4k': 4 },
  imageModels: {
    '4.6': { '2k': 3, '4k': 6 }, '4.7': { '2k': 3, '4k': 6 }, '5.0': { '2k': 4, '4k': 8 },
    '5.0Pro': { '1.5k': 6, '2k': 8, '4k': 16 }, '5.5': { '1.5k': 4, '2k': 6 },
  },
  imageUpscale: { '2k': 2, '4k': 6, '8k': 12 },
  novelVideoModels: {
    'novel_seedance2.5': { '480p': 80, '720p': 130, '1080p': 420, '4k': 645 },
    'novel_seedance2.5_flash': { '480p': 60, '720p': 125 },
    'novel_seedance2.5_draft': { '480p': 60 },
    'novel_seedance2.5_final': { '1080p': 420 },
    'novel_seedance2.0_vip': { '480p': 40, '720p': 70, '1080p': 165, '4k': 400 },
    'novel_seedance2.0fast_vip': { '480p': 25, '720p': 45 },
    'novel_seedance2.0mini': { '480p': 25, '720p': 30 },
    'novel_wan3.0': { '480p': 45, '720p': 90, '1080p': 215 },
    'novel_happyhorse1.1': { '720p': 90, '1080p': 120 },
  },
  videoUpscale: {
    fast: { '720p': 2, '1080p': 2, '2k': 4, '4k': 8 },
    standard: { '720p': 4, '1080p': 4, '2k': 8 },
    cinema: { '720p': 8, '1080p': 8, '2k': 16, '4k': 32 },
  },
  multiframePer5Seconds: 15,
  arkCreditsPerYuan: 21,
  arkMinimumCredits: 10,
  minimaxCreditsPerYuan: 21,
  minimaxMinimumCredits: 10,
  localVideoPerVideo: 10,
  creditYuanHint: 0.049,
};

test('credit estimates return null until live server pricing is loaded and match provided tables', () => {
  assert.equal(calculateTaskCreditCost({ ...baseText2Image, generateNum: 3 }), null);
  assert.equal(calculateArkCreditCost('ark_seedance2.0', '720p', '16:9', 5), null);
  assert.equal(calculateMinimaxCreditCost('minimax_h3', '2k', 5), null);
  assert.equal(calculateNovelVideoCreditCost('novel_seedance2.5', '720p', 5), null);
  assert.equal(calculateVideoUpscaleCreditCost('fast', '1080p', 6), null);
  assert.equal(creditYuanHint(null), null);
  assert.equal(creditYuanHint(samplePricing), 0.049);

  assert.equal(
    calculateTaskCreditCost({ ...baseText2Image, generateNum: 3 }, samplePricing),
    12,
  );
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'image2image',
      model: '5.0Pro',
      resolution: '1.5k',
      generateNum: 2,
    }, samplePricing),
    12,
  );
  assert.equal(
    calculateTaskCreditCost({ taskType: 'image_upscale', resolution: '8k' }, samplePricing),
    12,
  );
  // seedance2.5 10 秒 1080p：2 个 5 秒块 × 130 × 2 = 520。
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'text2video',
      model: 'seedance2.5',
      resolution: '1080p',
      duration: 10,
    }, samplePricing),
    520,
  );
  // 智能多帧 6 秒 1080p：2 个 5 秒块 × 15 × 2 = 60。
  assert.equal(
    calculateTaskCreditCost({
      taskType: 'multiframe2video',
      resolution: '1080p',
      imageCount: 3,
      transitionDurations: [3, 3],
    }, samplePricing),
    60,
  );
});

test('model display names cover enabled image and video models', () => {
  assert.equal(modelDisplayName('text2image', '5.0Pro'), 'Seedream 5.0 Pro');
  assert.equal(modelDisplayName('image2image', '5.5'), 'Seedream 5.5');
  assert.equal(modelDisplayName('image2video', 'seedance2.5'), 'Seedance 2.5');
  assert.equal(modelDisplayName('image_upscale', ''), '官方默认');
});

test('per-video providers: model mapping, visibility and task support', () => {
  assert.equal(modelProvider('ark_seedance2.0'), 'ark');
  assert.equal(modelProvider('local_wan2.2'), 'comfyui');
  assert.equal(modelProvider('seedance2.0'), 'jimeng');
  assert.ok(isPerVideoModel('ark_seedance2.0_mini'));
  assert.ok(!isPerVideoModel('seedance2.5'));
  assert.ok(isAdminOnlyModel('local_wan2.2'));
  assert.ok(!isModelVisibleTo('local_wan2.2', false));
  assert.ok(isModelVisibleTo('local_wan2.2', true));
  assert.ok(isModelVisibleTo('ark_seedance2.0', false));
  assert.ok(getTaskModels('image2video').includes('local_wan2.2'));
  assert.ok(!getTaskModels('frames2video').includes('local_wan2.2'));
  assert.ok(!getTaskModels('multimodal2video').includes('local_wan2.2'));
  assert.deepEqual(getTaskRatios('text2video', 'local_wan2.2'), ['9:16', '16:9', '1:1']);
  assert.equal(modelDisplayName('text2video', 'ark_seedance2.0_fast'), 'Seedance 2.0 Fast · 方舟按条');
  // Default fallback never lands on a per-video model.
  assert.equal(getDefaultTaskModel('text2video', { enabled: { 'seedance2.0fast': false } }) .startsWith('ark_'), false);
});

test('ark per-video quotes follow the official token formula', () => {
  assert.equal(Number(arkEstimatedCostYuan('ark_seedance2.0', '720p', '16:9', 5).toFixed(2)), 4.97);
  assert.equal(Number(arkEstimatedCostYuan('ark_seedance2.0', '4k', '16:9', 5).toFixed(2)), 25.27);
  assert.equal(Number(arkEstimatedCostYuan('ark_seedance2.0', '720p', '16:9', 5, 15).toFixed(2)), 12.1);
  assert.equal(calculateArkCreditCost('ark_seedance2.0', '720p', '16:9', 5, 0, samplePricing), 105);
  assert.equal(calculateArkCreditCost('ark_seedance2.0_mini', '480p', '16:9', 5, 0, samplePricing), 25);
  assert.equal(calculateArkCreditCost('ark_seedance2.0_mini', '480p', '16:9', 4, 0, { arkCreditsPerYuan: 1, arkMinimumCredits: 10 }), 10);
  assert.equal(calculateTaskCreditCost({
    taskType: 'multimodal2video', model: 'ark_seedance2.0', resolution: '720p', ratio: '16:9', duration: 5,
    imageCount: 1, videoCount: 1, referenceVideoDurations: [2.4],
  }, samplePricing), calculateArkCreditCost('ark_seedance2.0', '720p', '16:9', 5, 2.4, samplePricing));
  assert.equal(calculateTaskCreditCost({ taskType: 'text2video', model: 'local_wan2.2', resolution: '480p', duration: 5 }, samplePricing), 10);
  assert.equal(calculateTaskCreditCost({ taskType: 'text2video', model: 'local_wan2.2', resolution: '480p', duration: 5 }, { localVideoPerVideo: 3 }), 3);
  assert.equal(validateGenerationDraft({
    taskType: 'multimodal2video', model: 'ark_seedance2.0', resolution: '720p', ratio: '16:9', duration: 5,
    prompt: 'x', imageCount: 0, videoCount: 2, audioCount: 0, referenceVideoDurations: [9, 8],
  }), '方舟通道的参考视频总时长不能超过 15 秒');
});

test('minimax per-video quotes and grouped model menu metadata', () => {
  assert.equal(modelProvider('minimax_h3'), 'minimax');
  assert.ok(isPerVideoModel('minimax_h3_lite'));
  assert.equal(minimaxEstimatedCostFen('minimax_h3', '768p', 5), 250);
  assert.equal(minimaxEstimatedCostFen('minimax_h3', '768p', 5, 6.2, 7), 640);
  assert.equal(minimaxEstimatedCostFen('minimax_h3_max', '768p', 5, 4, 3), 250 + 97 * 4 + 50);
  assert.equal(calculateMinimaxCreditCost('minimax_h3', '2k', 5, 0, 0, samplePricing), 84);
  assert.equal(calculateMinimaxCreditCost('minimax_h3_lite', '480p', 4, 0, 0, { minimaxCreditsPerYuan: 1, minimaxMinimumCredits: 10 }), 10);
  assert.equal(calculateTaskCreditCost({
    taskType: 'multimodal2video', model: 'minimax_h3', resolution: '768p', ratio: '16:9', duration: 5,
    imageCount: 7, videoCount: 1, referenceVideoDurations: [6.2],
  }, samplePricing), calculateMinimaxCreditCost('minimax_h3', '768p', 5, 6.2, 7, samplePricing));
  assert.deepEqual(getTaskResolutions('text2video', 'minimax_h3'), ['768p', '2k']);
  assert.deepEqual(getTaskDurationRange('text2video', 'minimax_h3_max'), [5, 15]);
  assert.deepEqual(modelProviderGroups.map((group) => group.label), ['即梦', '即梦新版', 'MiniMax', '方舟', '泽西', '本地']);
  assert.equal(modelMenuLabel('text2video', 'minimax_h3_highspeed'), 'H3 Highspeed');
  assert.equal(modelMenuLabel('text2video', 'ark_seedance2.0_fast'), 'Seedance 2.0 Fast');
  assert.equal(modelMenuLabel('text2video', 'seedance2.5'), 'Seedance 2.5');
  const groups = new Set(getTaskModels('text2video').map(modelProvider));
  assert.deepEqual([...groups].sort(), ['ark', 'comfyui', 'jimeng', 'minimax', 'novel', 'zexi']);
});

test('jimeng-novel models follow their own limits and per-second pricing', () => {
  assert.ok(isNovelModel('novel_seedance2.5'));
  assert.ok(isNovelModel('5.5'));
  assert.equal(isPerVideoModel('novel_seedance2.5'), false);
  assert.equal(modelMenuLabel('text2video', 'novel_seedance2.5'), 'Seedance 2.5');
  assert.equal(modelDisplayName('text2video', 'novel_seedance2.5_draft'), 'Seedance 2.5 样片');
  assert.deepEqual(getTaskResolutions('text2video', 'novel_seedance2.5'), ['480p', '720p', '1080p', '4k']);
  assert.deepEqual(getTaskResolutions('text2video', 'novel_seedance2.5_draft'), ['480p']);
  assert.deepEqual(getTaskDurationRange('text2video', 'novel_happyhorse1.1'), [3, 15]);
  // Reference-only models are not offered for first / last frame tasks.
  assert.ok(getTaskModels('frames2video').includes('novel_seedance2.5_flash'));
  assert.equal(getTaskModels('frames2video').includes('novel_seedance2.0mini'), false);
  assert.equal(getTaskModels('image2video').includes('novel_happyhorse1.1'), false);
  assert.equal(getTaskRatios('text2video', 'novel_wan3.0').includes('21:9'), false);
  assert.equal(getTaskRatios('text2image', '5.5').includes('3:2'), false);
  assert.ok(getTaskRatios('text2image', '5.0').includes('3:2'));
  assert.equal(getReferenceLimits('multimodal2video', 'novel_seedance2.5_draft').audio, 0);

  // Linear per second from the model x resolution table (no shared multiplier).
  assert.equal(calculateNovelVideoCreditCost('novel_seedance2.5', '720p', 5, samplePricing), 130);
  assert.equal(calculateNovelVideoCreditCost('novel_seedance2.5', '720p', 6, samplePricing), 156);
  assert.equal(calculateNovelVideoCreditCost('novel_seedance2.5', '1080p', 10, samplePricing), 840);
  const draft = { taskType: 'text2video', model: 'novel_seedance2.5', resolution: '720p', duration: 4, prompt: 'x', ratio: '16:9' };
  assert.equal(calculateTaskCreditCost(draft, samplePricing), 104);
  assert.equal(calculateTaskCreditCost(draft, { novelVideoModels: { 'novel_seedance2.5': { '720p': 150 } } }), 120);
  assert.equal(validateGenerationDraft(draft), '');
  assert.equal(
    validateGenerationDraft({ ...draft, model: 'novel_happyhorse1.1', ratio: '' }),
    '模型 novel_happyhorse1.1 必须选择画幅比例',
  );

  // Seedream 5.5: ratio only, at most four images per task.
  assert.deepEqual(getGenerateNumRange('5.5'), [1, 4]);
  assert.deepEqual(getGenerateNumRange('5.0'), [1, 10]);
  const image = { taskType: 'text2image', model: '5.5', resolution: '2k', ratio: '1:1', prompt: 'x', generateNum: 4 };
  assert.equal(validateGenerationDraft(image), '');
  assert.equal(calculateTaskCreditCost(image, samplePricing), 24);
  assert.equal(validateGenerationDraft({ ...image, generateNum: 5 }), '生成张数必须在 1-4 之间');
  assert.equal(
    validateGenerationDraft({ ...image, ratio: '', width: 1024, height: 1024 }),
    '模型 5.5 不支持自定义宽高，请选择画幅比例',
  );
  // The fallback default never lands on the new channel by itself.
  const onlyNovel = Object.fromEntries(
    getTaskModels('text2video').filter((model) => modelProvider(model) === 'jimeng').map((model) => [model, false]),
  );
  assert.equal(getDefaultTaskModel('text2video', { enabled: onlyNovel }), '');
});

test('history follow-ups: sample to final video and video upscale', () => {
  const now = 1_800_000_000;
  const listed = { enabled: { 'novel_seedance2.5_final': true, novel_video_upscale: true } };
  const sample = {
    status: 'completed', jimengModel: 'novel_seedance2.5_draft', resolution: '480p', duration: 6,
    mediaType: 'video', createdAt: now - 3600,
  };
  assert.ok(canFinalizeRun(sample, listed, now));
  assert.equal(canFinalizeRun(sample, { enabled: {} }, now), false);
  assert.equal(canFinalizeRun(sample, null, now), false);
  assert.equal(canFinalizeRun({ ...sample, createdAt: now - 7 * 24 * 3600 }, listed, now), false);
  assert.equal(canFinalizeRun({ ...sample, status: 'generating' }, listed, now), false);
  assert.equal(canFinalizeRun({ ...sample, jimengModel: 'novel_seedance2.5' }, listed, now), false);
  // 1080p price per 5 seconds, billed for the sample's 6 seconds.
  assert.equal(calculateFollowUpCreditCost(sample, 'finalize'), null);
  assert.equal(calculateFollowUpCreditCost(sample, 'finalize', {}, samplePricing), 504);

  assert.ok(canUpscaleRun(sample, listed));
  assert.equal(canUpscaleRun({ ...sample, mediaType: 'image' }, listed), false);
  assert.equal(canUpscaleRun({ ...sample, resolution: '4k' }, listed), false);
  assert.deepEqual(getRunUpscaleTargets(sample, 'fast'), ['720p', '1080p', '2k', '4k']);
  assert.deepEqual(getRunUpscaleTargets({ ...sample, resolution: '1080p' }, 'standard'), ['2k']);
  assert.deepEqual(getRunUpscaleTargets({ ...sample, resolution: '768p' }, 'cinema'), ['1080p', '2k', '4k']);
  assert.equal(calculateVideoUpscaleCreditCost('fast', '1080p', 6, samplePricing), 12);
  assert.equal(calculateFollowUpCreditCost(sample, 'upscale', { resolution: '2k', mode: 'cinema' }, samplePricing), 96);
  assert.equal(
    calculateFollowUpCreditCost(sample, 'upscale', { resolution: '1080p', mode: 'fast' }, { videoUpscale: { fast: { '1080p': 3 } } }),
    18,
  );

  assert.equal(getTaskTypeOption('video_finalize').label, '样片转正片');
  assert.equal(getTaskTypeOption('video_upscale').label, '视频超分');
  assert.equal(taskTypeOptions.some((option) => option.value === 'video_upscale'), false);
  assert.equal(taskMediaKind('video_upscale'), 'video');
});
