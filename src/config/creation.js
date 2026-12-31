import contract from './creationContract.generated.js';

// 后台可以在运行中添加官方新模型。下面的常量都直接引用契约里的对象，所以刷新契约
// 时就地替换内容，不需要重新发布前端。
const refreshableFields = [
  'imageModelOptions', 'image2imageModels', 'imageModelReferenceLimits', 'videoModelSpecs', 'videoTaskModels',
  'multimodalReferenceLimits', 'modelProviders', 'videoModelRatios', 'imageModelRatios', 'ratioRequiredModels', 'modelLabels',
];

function replaceContents(target, source) {
  if (Array.isArray(target)) {
    target.splice(0, target.length, ...source);
    return;
  }
  Object.keys(target).forEach((key) => { if (!(key in source)) delete target[key]; });
  Object.assign(target, source);
}

export function applyCreationContract(next) {
  refreshableFields.forEach((field) => {
    if (next?.[field] && contract[field]) replaceContents(contract[field], next[field]);
  });
  if (next?.novel?.draftFinalModels) replaceContents(contract.novel.draftFinalModels, next.novel.draftFinalModels);
}

export const singleClipDurationOptions = Array.from({ length: 11 }, (_, index) => index + 5);

export const ratioOptions = ['16:9', '9:16', '1:1'];

// ------------------------------------------------------------------
// 官方 dreamina CLI 任务类型与「模型 × 参数」能力矩阵（v1.4.17 / 2026-08-18）。
// 后端 backend/dreamina_capabilities.py 是同一矩阵的权威实现；此处仅用于
// 前端选项过滤与提交前的即时校验，后端仍会二次校验。
// ------------------------------------------------------------------

export const taskTypeOptions = [
  { value: 'text2video', label: '文生视频', kind: 'video' },
  { value: 'image2video', label: '图生视频', kind: 'video' },
  { value: 'multimodal2video', label: '全能参考', kind: 'video' },
  { value: 'frames2video', label: '首尾帧', kind: 'video' },
  { value: 'multiframe2video', label: '智能多帧', kind: 'video' },
  { value: 'text2image', label: '文生图', kind: 'image' },
  { value: 'image2image', label: '图生图', kind: 'image' },
  { value: 'image_upscale', label: '图片放大', kind: 'image' },
];

export const imageRatioOptions = contract.imageRatioOptions;
export const videoRatioOptions = contract.videoRatioOptions;

export const imageModelOptions = contract.imageModelOptions;

export const imageUpscaleResolutions = contract.imageUpscaleResolutions;

// 自定义宽高限制（仅 text2image / image2image；与 --ratio 互斥）。
export const customSizeLimits = contract.customSizeLimits;

// 每个视频模型的 video_resolution 与 duration 支持范围。
export const videoModelSpecs = contract.videoModelSpecs;


export const videoTaskModels = contract.videoTaskModels;

// 全能参考的素材数量与时长限制。
export const multimodalReferenceLimits = contract.multimodalReferenceLimits;

export const multiframeImageRange = contract.multiframeImageRange;
export const multiframeSegmentDurationRange = contract.multiframeSegmentDurationRange;
export const multiframeMinTotalDuration = contract.multiframeMinTotalDuration;
export const multiframeDefaultSegmentDuration = contract.multiframeDefaultSegmentDuration;
export const generateNumRange = contract.generateNumRange;
export const image2imageInputRange = contract.image2imageInputRange;

export const defaultTaskModels = contract.defaultTaskModels;
export const zexiModels = contract.zexiModels || {};
export const zexiPricing = contract.zexiPricing || {};
export const zexiStatusLabels = {
  available: '官网可用', untested: '官网未测试', unavailable: '官网维护中', unknown: '官网状态未知',
};
export const zexiUnitLabels = {
  second: '按成片秒数', request: '按次', combined: '按输入和成片秒数', token: '按 Token',
};

export const videoModelDisplayNames = {
  'seedance2.0': 'Seedance 2.0',
  'seedance2.0fast': 'Seedance 2.0 Fast',
  'seedance2.0_vip': 'Seedance 2.0 VIP',
  'seedance2.0fast_vip': 'Seedance 2.0 Fast VIP',
  'seedance2.0mini': 'Seedance 2.0 Mini',
  'seedance2.5': 'Seedance 2.5',
  minimax_h3: 'MiniMax H3',
  minimax_h3_highspeed: 'MiniMax H3 Highspeed',
  minimax_h3_lite: 'MiniMax H3 Lite',
  minimax_h3_max: 'MiniMax H3 Max',
  'ark_seedance2.0': 'Seedance 2.0 · 方舟按条',
  'ark_seedance2.0_fast': 'Seedance 2.0 Fast · 方舟按条',
  'ark_seedance2.0_mini': 'Seedance 2.0 Mini · 方舟按条',
  ...Object.fromEntries(Object.entries(zexiModels).map(([model, { label }]) => [model, `${label} · 泽西`])),
  'local_wan2.2': 'Wan2.2 · 本地',
  'novel_seedance2.5': 'Seedance 2.5 · 新版',
  'novel_seedance2.5_flash': 'Seedance 2.5 Flash',
  'novel_seedance2.5_draft': 'Seedance 2.5 样片',
  'novel_seedance2.0_vip': 'Seedance 2.0 VIP · 新版',
  'novel_seedance2.0fast_vip': 'Seedance 2.0 Fast VIP · 新版',
  'novel_seedance2.0mini': 'Seedance 2.0 Mini · 新版',
  'novel_wan3.0': 'Wan 3.0',
  'novel_happyhorse1.1': 'HappyHorse 1.1',
  novel_happywan: 'HappyWan',
  novel_happywan_prime: 'HappyWan Prime',
  'novel_kling4.5': '可灵 4.5 Preview',
  'novel_kling4.5_draft': '可灵 4.5 样片',
  'novel_kling4.0': '可灵 4.0',
  novel_pixverse_v7: 'PixVerse V7',
  // 后续服务的伪模型（只出现在历史记录与后台定价里）。
  'novel_seedance2.5_final': 'Seedance 2.5 正片',
  'novel_kling4.5_final': '可灵 4.5 正片',
  novel_video_upscale: '视频超分',
};

// 后台添加（或更新）的模型由服务器给出名称。
export const modelLabels = contract.modelLabels;

// 生成通道：未列出的模型走即梦账号池（dreamina CLI）；novel 是即梦短剧 CLI 通道
//（同一批即梦账号，新模型只在这里）；MiniMax 与方舟按条计价；本地 Wan2.2 仅管理员。
export const modelProviders = contract.modelProviders || {};
export const videoModelRatios = contract.videoModelRatios || {};
export const imageModelRatios = contract.imageModelRatios || {};
export const ratioRequiredModels = contract.ratioRequiredModels || [];
export const novelContract = contract.novel;
// 样片模型 → 转正片后上架与计价用的伪模型。
export const novelDraftFinalModels = novelContract.draftFinalModels;
export const novelUpscaleModel = novelContract.upscaleModel;
export const videoUpscaleResolutions = novelContract.upscaleResolutions;
export const videoUpscaleModes = novelContract.upscaleModes;
export const videoUpscaleModeLabels = { fast: '快速版', standard: '标准版', cinema: '影院版' };
export const followUpTaskLabels = { video_finalize: '样片转正片', video_upscale: '视频超分' };
export const arkPricing = contract.arkPricing;
export const minimaxPricing = contract.minimaxPricing;

// 创作台模型菜单的一级分组（顺序即展示顺序）。
export const modelProviderGroups = [
  { key: 'jimeng', label: '即梦', description: '即梦官方会员通道 · 按 5 秒计价' },
  { key: 'novel', label: '即梦新版', description: '即梦短剧 CLI 通道 · 新模型 · 按秒计价' },
  { key: 'minimax', label: 'MiniMax', description: 'MiniMax H3 官方 API · 按条计价' },
  { key: 'ark', label: '方舟', description: '火山方舟 Seedance 2.0 官方 API · 按条计价' },
  { key: 'zexi', label: '泽西', description: 'Seedance、MiniMax、万相等 · 按条报价' },
  { key: 'comfyui', label: '本地', description: '本机 ComfyUI Wan2.2 · 仅管理员' },
];

// 分组菜单里的二级名称（分组已经说明通道，去掉后缀更清爽）。
const modelMenuLabels = {
  minimax_h3: 'H3',
  minimax_h3_highspeed: 'H3 Highspeed',
  minimax_h3_lite: 'H3 Lite',
  minimax_h3_max: 'H3 Max',
  'ark_seedance2.0': 'Seedance 2.0',
  'ark_seedance2.0_fast': 'Seedance 2.0 Fast',
  'ark_seedance2.0_mini': 'Seedance 2.0 Mini',
  'local_wan2.2': 'Wan2.2',
  'novel_seedance2.5': 'Seedance 2.5',
  'novel_seedance2.0_vip': 'Seedance 2.0 VIP',
  'novel_seedance2.0fast_vip': 'Seedance 2.0 Fast VIP',
  'novel_seedance2.0mini': 'Seedance 2.0 Mini',
};

export function modelMenuLabel(taskType, model) {
  if (modelLabels[model]) return modelLabels[model];
  if (zexiModels[model]) return zexiModels[model].label;
  return modelMenuLabels[model] || modelDisplayName(taskType, model);
}

export function modelProvider(model) {
  return modelProviders[model] || 'jimeng';
}

export function isNovelModel(model) {
  return modelProvider(model) === 'novel';
}

// 按条计价的通道（MiniMax / 方舟 / 本地）。即梦短剧 CLI 通道与即梦一样按站内价目表计费。
export function isPerVideoModel(model) {
  return !['jimeng', 'novel'].includes(modelProvider(model));
}

export function isAdminOnlyModel(model) {
  return modelProvider(model) === 'comfyui';
}

export function isModelVisibleTo(model, isAdmin) {
  return isAdmin || !isAdminOnlyModel(model);
}

export function modelDisplayName(taskType, model) {
  if (!model) return '官方默认';
  if (taskMediaKind(taskType) === 'image') {
    const option = imageModelOptions.find((item) => item.value === model);
    return option ? option.label : `Seedream ${model}`;
  }
  return modelLabels[model] || videoModelDisplayNames[model] || model;
}

// 站内实际积分定价由后端 /pricing 与 /billing/me 动态下发，前端不再硬编码兜底价格。

export function taskMediaKind(taskType) {
  return ['text2image', 'image2image', 'image_upscale'].includes(taskType) ? 'image' : 'video';
}

export function isFollowUpTaskType(taskType) {
  return Object.prototype.hasOwnProperty.call(followUpTaskLabels, taskType);
}

export function getTaskTypeOption(taskType) {
  // 样片转正片 / 视频超分只出现在历史记录里，不是创作台可选的任务类型。
  if (isFollowUpTaskType(taskType)) {
    return { value: taskType, label: followUpTaskLabels[taskType], kind: 'video', followUp: true };
  }
  return taskTypeOptions.find((option) => option.value === taskType) || taskTypeOptions[0];
}

export function getTaskModels(taskType) {
  if (taskType === 'text2image') return imageModelOptions.map((option) => option.value);
  if (taskType === 'image2image') return contract.image2imageModels;
  return videoTaskModels[taskType] || [];
}

function availabilityKey(taskType, model) {
  return ['multiframe2video', 'image_upscale'].includes(taskType) ? taskType : model;
}

export function isModelAvailable(taskType, model, availability) {
  const key = availabilityKey(taskType, model);
  if (modelProvider(key) === 'zexi') return availability?.enabled?.[key] === true;
  return availability?.enabled?.[key] !== false;
}

// 通道暂时用不了（欠费、登录失效等）时的说明。普通用户只会收到统一的维护提示，
// 真实原因由服务器决定只发给管理员。
export function modelLockMessage(taskType, model, availability) {
  return availability?.locked?.[availabilityKey(taskType, model)] || '';
}

export function taskLockMessage(taskType, availability) {
  if (isTaskAvailable(taskType, availability)) return '';
  const models = getTaskModels(taskType);
  return (models.length > 0 ? models : ['']).map((model) => modelLockMessage(taskType, model, availability)).find(Boolean) || '';
}

export function getAvailableTaskModels(taskType, availability) {
  return getTaskModels(taskType).filter((model) => isModelAvailable(taskType, model, availability));
}

export function getDefaultTaskModel(taskType, settings) {
  const models = getAvailableTaskModels(taskType, settings);
  const configured = videoTaskModels[taskType] ? settings?.defaultVideoModel : '';
  // 与后端一致：回退时只选即梦（dreamina）模型，不自动落到其他通道的模型。
  const fallbacks = models.filter((model) => modelProvider(model) === 'jimeng').sort();
  return [configured, defaultTaskModels[taskType], ...fallbacks]
    .find((model) => models.includes(model)) || '';
}

// null means the user is still following the administrator's default. Keep
// explicit choices (including a restored, unlisted historical model) intact.
export function getSelectedTaskModel(taskType, selectedModel, settings) {
  return getTaskModels(taskType).includes(selectedModel)
    ? selectedModel
    : getDefaultTaskModel(taskType, settings);
}

export function isTaskAvailable(taskType, availability) {
  return getTaskModels(taskType).length > 0
    ? getAvailableTaskModels(taskType, availability).length > 0
    : isModelAvailable(taskType, '', availability);
}

export function getGenerateNumRange(model = '') {
  return isNovelModel(model) ? novelContract.generateNumRange : generateNumRange;
}

export function getTaskRatios(taskType, model = '') {
  if (['text2image', 'image2image'].includes(taskType)) return imageModelRatios[model] || imageRatioOptions;
  if (modelProvider(model) === 'zexi' && ['image2video', 'frames2video'].includes(taskType)) return videoModelRatios[model];
  if (['text2video', 'multimodal2video'].includes(taskType)) return videoModelRatios[model] || videoRatioOptions;
  // image2video / frames2video / multiframe2video 的画幅由输入图片推断；
  // image_upscale 不涉及画幅。
  return [];
}

export function getTaskResolutions(taskType, model) {
  const effectiveModel = model || defaultTaskModels[taskType] || '';
  if (['text2image', 'image2image'].includes(taskType)) {
    const option = imageModelOptions.find((item) => item.value === effectiveModel);
    return option ? option.resolutions : [];
  }
  if (taskType === 'image_upscale') return imageUpscaleResolutions;
  if (taskType === 'multiframe2video') return ['720p', '1080p'];
  const spec = videoModelSpecs[effectiveModel];
  return spec ? spec.resolutions : [];
}

export function getTaskDurationRange(taskType, model, videoCount = 0) {
  if (!['text2video', 'image2video', 'frames2video', 'multimodal2video'].includes(taskType)) {
    return null;
  }
  const spec = videoModelSpecs[model || defaultTaskModels[taskType]];
  const minimum = taskType === 'multimodal2video' && videoCount > 0 && multimodalReferenceLimits[model]?.minOutputWithVideo;
  if (minimum && spec) return [minimum, spec.duration[1]];
  return spec ? spec.duration : null;
}

export function getReferenceLimits(taskType, model, videoCount = 0) {
  if (taskType === 'multimodal2video') {
    const base = multimodalReferenceLimits[model] || multimodalReferenceLimits.default;
    const limits = videoCount > 0 && base.withVideo ? { ...base, ...base.withVideo } : base;
    return { ...limits, image: [limits.requiresImage ? 1 : 0, limits.image] };
  }
  if (taskType === 'image2image') {
    const [low, high] = image2imageInputRange;
    return { image: [low, contract.imageModelReferenceLimits[model] ?? high], video: 0, audio: 0 };
  }
  if (['image_upscale', 'image2video'].includes(taskType)) return { image: [1, 1], video: 0, audio: 0 };
  if (taskType === 'frames2video') return { image: [2, 2], video: 0, audio: 0 };
  if (taskType === 'multiframe2video') return { image: multiframeImageRange, video: 0, audio: 0 };
  return { image: [0, 0], video: 0, audio: 0 };
}

export function taskRequiresPrompt(taskType, imageCount = 0, model = '') {
  if (modelProvider(model) === 'zexi' && model !== 'zexi_magi-2') return true;
  if (['text2image', 'image2image', 'text2video', 'image2video'].includes(taskType)) return true;
  if (taskType === 'multiframe2video') return imageCount === 2;
  return false;
}

// 提交前的草稿校验；返回空字符串表示合法，否则返回中文错误信息。
export function validateGenerationDraft(draft) {
  const {
    taskType,
    prompt = '',
    model = '',
    ratio = '',
    resolution = '',
    duration = null,
    generateNum = 1,
    width = null,
    height = null,
    imageCount = 0,
    videoCount = 0,
    audioCount = 0,
    transitionPrompts = [],
    transitionDurations = [],
  } = draft;

  if (!taskTypeOptions.some((option) => option.value === taskType)) {
    return `不支持的任务类型：${taskType || '未指定'}`;
  }
  const effectiveModel = model || defaultTaskModels[taskType] || '';
  const supportedModels = getTaskModels(taskType);
  if ((supportedModels.length > 0 || modelProvider(effectiveModel) === 'zexi') && !supportedModels.includes(effectiveModel)) {
    return `${getTaskTypeOption(taskType).label}不支持模型 ${effectiveModel || '未指定'}`;
  }

  const hasCustomSize = width !== null || height !== null;
  if (hasCustomSize) {
    if (!['text2image', 'image2image'].includes(taskType)) return '仅文生图 / 图生图支持自定义宽高';
    if (isNovelModel(effectiveModel)) return `模型 ${effectiveModel} 不支持自定义宽高，请选择画幅比例`;
    if (width === null || height === null) return '自定义宽高必须同时提供宽度与高度';
    if (ratio) return '自定义宽高与画幅 ratio 不能同时使用';
    const limits = customSizeLimits[resolution];
    if (!limits) return `分辨率 ${resolution || '未指定'} 不支持自定义宽高`;
    if (width < limits.minSide || width > limits.maxSide || height < limits.minSide || height > limits.maxSide) {
      return `${resolution} 分辨率的宽高必须在 ${limits.minSide}-${limits.maxSide} 像素之间`;
    }
    if (width * height > limits.maxPixels) {
      return `${resolution} 分辨率的总像素不能超过 ${limits.maxPixels}`;
    }
  } else {
    const allowedRatios = getTaskRatios(taskType, effectiveModel);
    if (ratio && allowedRatios.length > 0 && !allowedRatios.includes(ratio)) {
      return `${getTaskTypeOption(taskType).label}不支持画幅 ${ratio}`;
    }
    if (!ratio && allowedRatios.length > 0 && ratioRequiredModels.includes(effectiveModel)) {
      return `模型 ${effectiveModel} 必须选择画幅比例`;
    }
  }

  if (!resolution) return '请先选择生成分辨率';
  const allowedResolutions = getTaskResolutions(taskType, effectiveModel);
  if (!allowedResolutions.includes(resolution)) {
    return `${getTaskTypeOption(taskType).label}${effectiveModel ? `模型 ${effectiveModel} ` : ''}不支持分辨率 ${resolution}`;
  }

  if (['text2image', 'image2image'].includes(taskType)) {
    const [minNum, maxNum] = getGenerateNumRange(effectiveModel);
    if (generateNum < minNum || generateNum > maxNum) return `生成张数必须在 ${minNum}-${maxNum} 之间`;
  } else if (Number(generateNum) !== 1) {
    return '该任务类型不支持一次生成多个结果';
  }

  const limits = getReferenceLimits(taskType, effectiveModel, videoCount);
  if (taskType === 'multimodal2video') {
    if (limits.requiresImage && !imageCount) return '当前模型的全能参考至少需要一张图片';
    if (imageCount > limits.image[1]) return `全能参考最多上传 ${limits.image[1]} 张图片`;
    if (videoCount > limits.video) return `全能参考最多上传 ${limits.video} 个视频`;
    if (audioCount > limits.audio) return `全能参考最多上传 ${limits.audio} 个音频`;
    const total = imageCount + videoCount + audioCount;
    if (total > limits.total) return `全能参考素材总数不能超过 ${limits.total} 个`;
    if (total === 0) return '全能参考至少需要上传一个参考素材';
    if (limits.requiresVisual && imageCount + videoCount === 0) {
      return '当前模型的全能参考至少需要一张图片或一个视频';
    }
    const videoDurations = draft.referenceVideoDurations || [];
    const provider = modelProvider(effectiveModel);
    const perSecondLabel = { ark: '方舟', minimax: 'MiniMax', zexi: '泽西' }[provider];
    if (provider === 'zexi' && videoDurations.length !== videoCount) return '请等待参考视频时长读取完成，若读取失败请重新上传';
    if (perSecondLabel && videoCount > 0 && videoDurations.length === videoCount) {
      const [min, max] = provider === 'zexi' ? limits.mediaDuration : [2, 15];
      const totalLimit = provider === 'zexi' ? limits.maxTotalVideoSeconds : 15;
      if (videoDurations.some((value) => !(Number(value) >= min && Number(value) <= max))) {
        return `${perSecondLabel}通道的每个参考视频时长必须在 ${min}-${max} 秒之间`;
      }
      if (totalLimit && videoDurations.reduce((sum, value) => sum + Number(value), 0) > totalLimit) {
        return `${perSecondLabel}通道的参考视频总时长不能超过 ${totalLimit} 秒`;
      }
    }
  } else {
    if (videoCount > 0 || audioCount > 0) return '该任务类型不支持上传视频或音频素材';
    const [minImages, maxImages] = limits.image;
    if (imageCount < minImages) {
      if (taskType === 'frames2video') return '首尾帧任务需要上传首帧与尾帧两张图片';
      if (taskType === 'multiframe2video') return '智能多帧至少需要上传 2 张图片';
      return '请先上传该任务需要的输入图片';
    }
    if (imageCount > maxImages) {
      if (maxImages === 0) return '该任务类型不支持上传图片素材';
      return `该任务最多上传 ${maxImages} 张图片`;
    }
  }

  if (taskType === 'multiframe2video') {
    const segmentCount = imageCount - 1;
    const durations = transitionDurations.length > 0
      ? transitionDurations
      : Array.from({ length: segmentCount }, () => multiframeDefaultSegmentDuration);
    if (!(imageCount === 2 && durations.length === 1) && durations.length !== segmentCount) {
      return `${imageCount} 张图片需要提供 ${segmentCount} 段转场时长`;
    }
    const [minSeg, maxSeg] = multiframeSegmentDurationRange;
    if (durations.some((value) => !(Number(value) >= minSeg && Number(value) <= maxSeg))) {
      return '每段转场时长必须在 1-8 秒之间';
    }
    const totalDuration = durations.reduce((sum, value) => sum + Number(value), 0);
    if (totalDuration < multiframeMinTotalDuration) return '智能多帧总时长必须不少于 2 秒';
    if (imageCount === 2) {
      if (!prompt.trim()) return '两张图片的智能多帧需要填写提示词';
    } else {
      const prompts = transitionPrompts.map((value) => String(value || '').trim());
      if (prompts.length !== segmentCount || prompts.some((value) => !value)) {
        return `${imageCount} 张图片需要提供 ${segmentCount} 条转场提示词`;
      }
    }
  } else {
    const durationRange = getTaskDurationRange(taskType, effectiveModel, videoCount);
    if (durationRange) {
      const effectiveDuration = duration === null ? 5 : Number(duration);
      if ((zexiModels[effectiveModel] && !Number.isInteger(effectiveDuration)) || effectiveDuration < durationRange[0] || effectiveDuration > durationRange[1]) {
        return `模型 ${effectiveModel} 的视频时长必须在 ${durationRange[0]}-${durationRange[1]} 秒之间`;
      }
    }
  }

  if (taskRequiresPrompt(taskType, imageCount, effectiveModel) && !prompt.trim()) {
    return '请先填写生成提示词';
  }
  return '';
}

// 方舟按条计价：与 backend/billing.py calculate_ark_credit_cost 完全一致的整数运算。
export function arkOutputPixels(resolution, ratio = '') {
  const table = arkPricing.outputPixels[resolution];
  if (!table) return null;
  if (table[ratio]) return table[ratio];
  return Object.values(table).reduce((largest, size) => (
    size[0] * size[1] > largest[0] * largest[1] ? size : largest
  ));
}

export function arkBilledSeconds(duration, inputVideoSeconds = 0) {
  const outputSeconds = Math.trunc(Number(duration) || 0);
  if (Number(inputVideoSeconds) > 0) {
    const inputSeconds = Math.max(Math.ceil(Number(inputVideoSeconds) - 1e-9), arkPricing.minInputVideoSeconds);
    return outputSeconds + inputSeconds;
  }
  return outputSeconds;
}

export function arkEstimatedCostYuan(model, resolution, ratio, duration, inputVideoSeconds = 0) {
  const prices = arkPricing.tokenPricesYuanPerMillion[model]?.[resolution];
  const size = arkOutputPixels(resolution, ratio);
  if (!prices || !size) return 0;
  const unit = Number(inputVideoSeconds) > 0 ? prices[1] : prices[0];
  const tokens = arkBilledSeconds(duration, inputVideoSeconds) * size[0] * size[1] * arkPricing.fps / 1024;
  return tokens * unit / 1_000_000;
}

export function calculateArkCreditCost(model, resolution, ratio, duration, inputVideoSeconds = 0, pricing = null) {
  const prices = arkPricing.tokenPricesYuanPerMillion[model]?.[resolution];
  const size = arkOutputPixels(resolution, ratio);
  if (!prices || !size || pricing?.arkCreditsPerYuan == null || pricing?.arkMinimumCredits == null) return null;
  const creditsPerYuan = Number(pricing.arkCreditsPerYuan);
  const minimumCredits = Number(pricing.arkMinimumCredits);
  if (!Number.isFinite(creditsPerYuan) || creditsPerYuan <= 0 || !Number.isFinite(minimumCredits)) return null;
  const unit = Number(inputVideoSeconds) > 0 ? prices[1] : prices[0];
  const hundredths = Math.floor(creditsPerYuan * 100 + 0.5);
  const numerator = arkBilledSeconds(duration, inputVideoSeconds) * size[0] * size[1] * arkPricing.fps * unit * hundredths;
  const denominator = 1024 * 1_000_000 * 100;
  return Math.max(Math.floor((numerator + denominator - 1) / denominator), minimumCredits);
}

export function zexiEstimatedCostYuan(model, resolution, ratio, duration, inputVideoSeconds = 0) {
  const spec = zexiPricing[model];
  const input = Number(inputVideoSeconds);
  const output = Number(duration);
  const rate = spec?.rates?.[resolution]?.[input > 0 ? 1 : 0];
  if (!Number.isFinite(rate) || rate < 0 || !Number.isInteger(output) || output <= 0
    || !Number.isFinite(input) || input < 0) return null;
  switch (spec.unit) {
    case 'second': return rate * output;
    case 'request': return rate;
    case 'combined': {
      const round = zexiModels[model]?.group === 'wan' ? Math.ceil : Math.round;
      return rate * (output + round(input));
    }
    case 'token': {
      const size = arkOutputPixels(resolution, ratio);
      if (!size) return null;
      const seconds = output + (input > 0 ? Math.max(4, Math.ceil(input)) : 0);
      return size[0] * size[1] * arkPricing.fps / 1024 * seconds * rate / 1_000_000;
    }
    default: return null;
  }
}

export function calculateZexiCreditCost(model, resolution, ratio, duration, inputVideoSeconds = 0, pricing = null) {
  const cost = zexiEstimatedCostYuan(model, resolution, ratio, duration, inputVideoSeconds);
  const multiplier = Number(pricing?.zexiCreditsPerYuan);
  const minimum = Number(pricing?.zexiMinimumCredits);
  if (cost == null || !Number.isFinite(multiplier) || multiplier <= 0 || !Number.isInteger(minimum) || minimum <= 0) return null;
  return Math.max(minimum, Math.ceil(cost * multiplier - 1e-9));
}

// MiniMax 按条计价：输出秒数 + 参考视频秒数 + 超出免费额度的参考图（单位：分），
// 与 backend/billing.py calculate_minimax_credit_cost 完全一致的整数运算。
export function minimaxEstimatedCostFen(model, resolution, duration, inputVideoSeconds = 0, imageCount = 0) {
  const prices = minimaxPricing.pricesFen[model]?.[resolution];
  if (!prices) return 0;
  const [outputFen, inputFen, imageFen] = prices;
  const inputSeconds = Number(inputVideoSeconds) > 0 ? Math.ceil(Number(inputVideoSeconds) - 1e-9) : 0;
  const freeImages = minimaxPricing.freeImages[model] ?? minimaxPricing.defaultFreeImages;
  const billableImages = Math.max(Math.trunc(Number(imageCount) || 0) - freeImages, 0);
  return outputFen * Math.trunc(Number(duration) || 0) + inputFen * inputSeconds + imageFen * billableImages;
}

export function calculateMinimaxCreditCost(model, resolution, duration, inputVideoSeconds = 0, imageCount = 0, pricing = null) {
  if (
    !minimaxPricing.pricesFen[model]?.[resolution]
    || pricing?.minimaxCreditsPerYuan == null
    || pricing?.minimaxMinimumCredits == null
  ) return null;
  const creditsPerYuan = Number(pricing.minimaxCreditsPerYuan);
  const minimumCredits = Number(pricing.minimaxMinimumCredits);
  if (!Number.isFinite(creditsPerYuan) || creditsPerYuan <= 0 || !Number.isFinite(minimumCredits)) return null;
  const costFen = minimaxEstimatedCostFen(model, resolution, duration, inputVideoSeconds, imageCount);
  const hundredths = Math.floor(creditsPerYuan * 100 + 0.5);
  const credits = Math.floor((costFen * hundredths + 9999) / 10000);
  return Math.max(credits, minimumCredits);
}

export function creditYuanHint(pricing = null) {
  const hint = Number(pricing?.creditYuanHint);
  return Number.isFinite(hint) && hint > 0 ? hint : null;
}

// 即梦短剧 CLI 通道：每 5 秒单价按「模型 × 分辨率」取值，按秒线性计费（向上取整）。
// 与 backend/billing.py calculate_novel_video_credit_cost 一致。
export function novelVideoPricePer5Seconds(model, resolution, pricing = null) {
  const price = pricing?.novelVideoModels?.[model]?.[resolution];
  return price == null ? null : price;
}

export function calculateNovelVideoCreditCost(model, resolution, duration, pricing = null) {
  const pricePer5 = novelVideoPricePer5Seconds(model, resolution, pricing);
  if (pricePer5 == null || pricePer5 <= 0) return null;
  const seconds = Math.max(Math.ceil(Number(duration || 0)), 1);
  return Math.max(Math.ceil((pricePer5 * seconds) / 5), 1);
}

// 视频超分：每秒单价按「版本 × 目标分辨率」取值。
export function calculateVideoUpscaleCreditCost(mode, resolution, duration, pricing = null) {
  const perSecond = pricing?.videoUpscale?.[mode]?.[resolution];
  if (perSecond == null || perSecond <= 0) return null;
  return perSecond * Math.max(Math.ceil(Number(duration || 0)), 1);
}

const resolutionShortSides = { '480p': 480, '720p': 720, '768p': 768, '1080p': 1080, '2k': 1440, '4k': 2160 };
// 样片 7 天内可转正片；与后端一致，提前 1 小时截止。
const draftValidSeconds = 7 * 24 * 3600 - 3600;

// 历史记录上的两项后续服务（与 backend/follow_up_service.py 的校验一致）。
export function canFinalizeRun(run, availability = null, nowSeconds = Date.now() / 1000) {
  return Boolean(
    run
    && run.status === 'completed'
    && novelDraftFinalModels[run.jimengModel]
    && nowSeconds - Number(run.createdAt || 0) <= draftValidSeconds
    && availability?.enabled?.[novelDraftFinalModels[run.jimengModel]] === true,
  );
}

export function getRunUpscaleTargets(run, mode = 'fast', pricing = null) {
  const modeTargets = novelContract.upscaleModeTargets?.[mode] || [];
  const pricedTargets = pricing?.videoUpscale?.[mode];
  const sourceSide = resolutionShortSides[String(run?.resolution || '').toLowerCase()] || 0;
  return modeTargets.filter(
    (target) => (!pricedTargets || pricedTargets[target] !== undefined) && resolutionShortSides[target] > sourceSide,
  );
}

export function canUpscaleRun(run, availability = null) {
  return Boolean(
    run
    && run.status === 'completed'
    && (run.mediaType || 'video') === 'video'
    && modelProvider(run.jimengModel) !== 'zexi'
    && availability?.enabled?.[novelUpscaleModel] === true
    && videoUpscaleModes.some((mode) => getRunUpscaleTargets(run, mode).length > 0),
  );
}

export function calculateFollowUpCreditCost(run, kind, { resolution = '', mode = 'fast' } = {}, pricing = null) {
  const seconds = Math.max(Number(run?.duration) || 0, 1);
  if (kind === 'finalize') {
    return calculateNovelVideoCreditCost(novelDraftFinalModels[run?.jimengModel], novelContract.finalizeResolution, seconds, pricing);
  }
  return calculateVideoUpscaleCreditCost(mode, resolution, seconds, pricing);
}

// 与 backend/billing.py 一致的任务级积分预估；价格未从服务端返回时返回 null。
export function calculateTaskCreditCost(draft, pricing = null) {
  if (!pricing) return null;
  const {
    taskType,
    model = '',
    resolution = '',
    duration = 5,
    generateNum = 1,
    imageCount = 0,
    transitionDurations = [],
  } = draft;
  const effectiveModel = model || defaultTaskModels[taskType] || '';
  if (['text2image', 'image2image'].includes(taskType)) {
    const perImage = pricing.imageModels?.[effectiveModel]?.[resolution];
    if (perImage == null) return null;
    return perImage * Math.max(Number(generateNum) || 1, 1);
  }
  if (taskType === 'image_upscale') {
    const cost = pricing.imageUpscale?.[resolution];
    return cost == null ? null : cost;
  }
  const provider = modelProvider(effectiveModel);
  const videoSeconds = (draft.referenceVideoDurations || []).reduce((sum, value) => sum + Number(value || 0), 0);
  if (provider === 'zexi') {
    if (draft.videoCount > (draft.referenceVideoDurations?.length || 0)) return null;
    return calculateZexiCreditCost(effectiveModel, resolution, draft.ratio || '', duration, videoSeconds, pricing);
  }
  if (provider === 'ark') {
    return calculateArkCreditCost(effectiveModel, resolution, draft.ratio || '', duration, videoSeconds, pricing);
  }
  if (provider === 'minimax') {
    return calculateMinimaxCreditCost(effectiveModel, resolution, duration, videoSeconds, imageCount, pricing);
  }
  if (provider === 'comfyui') {
    return pricing.localVideoPerVideo == null ? null : Number(pricing.localVideoPerVideo);
  }
  if (provider === 'novel') {
    return calculateNovelVideoCreditCost(effectiveModel, resolution, duration, pricing);
  }
  const multiplier = pricing.videoResolutionMultipliers?.[resolution || '720p'];
  if (multiplier == null) return null;
  if (taskType === 'multiframe2video') {
    const activeMultiframePrice = pricing.multiframePer5Seconds;
    if (activeMultiframePrice == null) return null;
    const segmentCount = Math.max(Number(imageCount) - 1, 1);
    const totalDuration = transitionDurations.length > 0
      ? transitionDurations.reduce((sum, value) => sum + Number(value || 0), 0)
      : segmentCount * multiframeDefaultSegmentDuration;
    const blocks = Math.max(Math.ceil(totalDuration / 5), 1);
    return blocks * activeMultiframePrice * multiplier;
  }
  const pricePer5 = pricing.videoModels?.[effectiveModel];
  if (pricePer5 == null) return null;
  const blocks = Math.max(Math.ceil(Number(duration || 0) / 5), 1);
  return blocks * pricePer5 * multiplier;
}

export const jimengModelOptions = [
  {
    value: 'seedance2.0fast',
    label: 'Seedance 2.0 Fast',
    shortLabel: 'Seedance 2.0 Fast',
    speed: '更快',
    quality: '标准',
  },
  {
    value: 'seedance2.0',
    label: 'Seedance 2.0',
    shortLabel: 'Seedance 2.0',
    speed: '均衡',
    quality: '高',
  },
  {
    value: 'seedance2.0_vip',
    label: 'Seedance 2.0 VIP',
    shortLabel: 'Seedance 2.0 VIP',
    speed: '较慢',
    quality: '最高',
  },
  {
    value: 'seedance2.0fast_vip',
    label: 'Seedance 2.0 Fast VIP',
    shortLabel: 'Seedance 2.0 Fast VIP',
    speed: '快',
    quality: '高',
  },
  {
    value: 'seedance2.5',
    label: 'Seedance 2.5',
    shortLabel: 'Seedance 2.5',
    speed: '旗舰',
    quality: '最高',
  },
  {
    value: 'seedance2.0mini',
    label: 'Seedance 2.0 Mini',
    shortLabel: 'Seedance 2.0 Mini',
    speed: '最快',
    quality: '轻量',
  },
];

export const jimengCliDocs = {
  tool: 'dreamina',
  tagline: '即梦官方 AIGC CLI 工具，覆盖登录、账号与生成工作流',
  source: '内容整理自官方 dreamina CLI 内置帮助与飞书体验指南更新日志（v1.4.17，2026-08-18）',
  quickStart: [
    '先运行 dreamina login 完成 OAuth 设备登录。',
    '无界面环境运行 dreamina login --headless，再执行 dreamina login checklogin --device_code=<device_code> 完成登录。',
    '运行生成命令，例如 dreamina text2image --prompt="a cat portrait" --resolution_type=2k。',
    '异步任务用 dreamina query_result --submit_id=<id> 查询；用 dreamina list_task 查看已保存任务。',
    '用 dreamina user_credit 查询当前账号剩余积分。',
  ],
  tips: [
    '任意子命令后加 -h 可查看该命令的详细帮助。',
    '登录采用 OAuth Device Flow，终端会输出 verification_uri、user_code 与 device_code。',
    '所有生成操作都会消耗积分。',
    '图片生成必须显式提供 --resolution_type；视频生成必须显式提供 --video_resolution。',
    'Seedance 2.5 是当前旗舰视频模型：480p/720p/1080p，时长 4-30 秒。',
    '全局参数 --version 可输出构建版本信息。',
  ],
  sections: [
    {
      title: '登录与账号',
      commands: [
        {
          name: 'login',
          summary:
            '本地 OAuth 登录态仍有效时直接复用，否则发起 OAuth Device Flow。默认输出 verification_uri、user_code、device_code 并等待授权完成；加 --headless 时仅输出授权信息并退出，不再轮询 checklogin。旧版浏览器回调与手动导入登录方式已停用。',
          flags: [
            { flag: '--headless', help: '输出 OAuth 授权信息后直接退出，不轮询 checklogin' },
          ],
          examples: [
            'dreamina login',
            'dreamina login --headless',
            'dreamina login checklogin --device_code=<device_code> --poll=30',
          ],
        },
        {
          name: 'login checklogin',
          summary:
            '检查上一次 headless OAuth Device Flow 登录的授权结果。传入 dreamina login --headless 或 dreamina relogin --headless 输出的 device_code；--poll=N 最多等待 N 秒，--poll=0 只检查一次。',
          flags: [
            { flag: '--device_code string', help: '上一次 headless OAuth 登录输出的 device code' },
            { flag: '--poll int', help: '超时前最多等待的秒数；0 表示只检查一次' },
          ],
          examples: [
            'dreamina login checklogin --device_code=<device_code>',
            'dreamina login checklogin --device_code=<device_code> --poll=30',
          ],
        },
        {
          name: 'relogin',
          summary:
            '先清除本地 OAuth 登录态，再强制重新走一次 OAuth Device Flow 登录。默认输出授权信息并等待授权完成；--headless 语义与 login 相同。',
          flags: [
            { flag: '--headless', help: '输出 OAuth 授权信息后直接退出，不轮询 checklogin' },
          ],
          examples: ['dreamina relogin', 'dreamina relogin --headless'],
        },
        {
          name: 'logout',
          summary: '移除本地 OAuth 登录态，不影响已保存任务与配置。',
          flags: [],
          examples: ['dreamina logout'],
        },
        {
          name: 'user_credit',
          summary: '查询当前登录用户的剩余 Dreamina 积分。',
          flags: [],
          examples: ['dreamina user_credit'],
        },
      ],
    },
    {
      title: '任务查询',
      commands: [
        {
          name: 'list_task',
          summary: '列出当前登录用户已保存的任务（含状态与结果摘要）。',
          flags: [
            { flag: '--gen_status string', help: '按 gen_status 过滤' },
            { flag: '--gen_task_type string', help: '按 gen_task_type 过滤' },
            { flag: '--limit int', help: '最多返回的任务数（默认 20）' },
            { flag: '--offset int', help: '分页偏移量' },
            { flag: '--submit_id string', help: '按 submit_id 过滤' },
          ],
          examples: ['dreamina list_task', 'dreamina list_task --gen_status=success'],
        },
        {
          name: 'query_result',
          summary: '按 submit_id 查询单个异步任务的当前结果。',
          flags: [
            { flag: '--download_dir string', help: '将结果媒体下载到指定目录' },
            { flag: '--submit_id string', help: '任务的 submit_id' },
          ],
          notes: [
            '已失败的任务再次查询会返回 fail 与失败原因，不会显示为 querying。',
          ],
          examples: ['dreamina query_result --submit_id=3f6eb41f425d23a3'],
        },
      ],
    },
    {
      title: '视频生成',
      commands: [
        {
          name: 'text2video',
          summary:
            '提交即梦文生视频任务。任务异步执行，--poll 可先短暂等待，超时后自动退回 query_result 查询。',
          combinations: [
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            'ratio：1:1、3:4、16:9、4:3、9:16、21:9',
            'seedance2.5：video_resolution 可选 480p、720p、1080p；duration 4-30 秒',
            'seedance2.0_vip：video_resolution 可选 720p、1080p、4k；duration 4-15 秒',
            '其余模型：video_resolution 仅 720p；duration 4-15 秒',
          ],
          flags: [
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--duration int',
              help: '视频时长（秒）；seedance2.5 支持 4-30，其余模型 4-15（默认 5）',
            },
            { flag: '--ratio string', help: '支持值：1:1、3:4、16:9、4:3、9:16、21:9' },
            {
              flag: '--video_resolution string',
              help: '必须显式提供；seedance2.5 可选 480p/720p/1080p，seedance2.0_vip 可选 720p/1080p/4k，其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5；默认 seedance2.0fast',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '默认 model_version 为 seedance2.0fast。',
            'v1.4.x 起视频生成必须显式提供 --video_resolution；省略 --ratio 时使用默认画幅。',
            '若返回 AigcComplianceConfirmationRequired，请管理员先为生成账号完成该模型的首次使用授权。',
          ],
          examples: ['dreamina text2video --prompt="a cat running" --duration=5 --video_resolution=720p'],
        },
        {
          name: 'multimodal2video',
          summary:
            '上传本地图片、视频与音频后，提交即梦旗舰多模态视频生成模式，对应网页端「全能参考」（All-around reference，原名 ref2video）功能。这是 CLI 目前开放的最强视频生成模式，支持全方位参考素材，支持 Seedance 2.0 全系与 seedance2.0mini。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '输入：--image、--video、--audio 任意组合',
            '默认模型：image<=9、video<=3、audio<=3（总数 <=12），且至少需要一个 --image 或 --video；参考音视频时长（单个与总计）2-15 秒',
            'seedance2.5：image<=30、video<=10、audio<=10（总数 <=50），允许纯音频输入；参考音视频时长（单个与总计）2-30 秒',
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            'ratio：1:1、3:4、16:9、4:3、9:16、21:9',
            'seedance2.5：video_resolution 480p/720p/1080p；duration 4-30 秒',
            'seedance2.0_vip：video_resolution 720p/1080p/4k；其余模型仅 720p；duration 4-15 秒',
          ],
          flags: [
            { flag: '--image stringArray', help: '每个本地输入图片路径重复一次' },
            { flag: '--video stringArray', help: '每个本地输入视频路径重复一次' },
            { flag: '--audio stringArray', help: '每个本地输入音频路径重复一次' },
            { flag: '--prompt string', help: '可选的多模态编辑提示词' },
            {
              flag: '--duration int',
              help: '视频时长（秒）；seedance2.5 支持 4-30，其余模型 4-15（默认 5）',
            },
            { flag: '--ratio string', help: '支持值：1:1、3:4、16:9、4:3、9:16、21:9' },
            {
              flag: '--video_resolution string',
              help: '必须显式提供；seedance2.5 可选 480p/720p/1080p，seedance2.0_vip 可选 720p/1080p/4k，其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '本地文件会在提交前自动上传。',
            '默认模型输入数量限制：image<=9、video<=3、audio<=3；seedance2.5 提升为 image<=30、video<=10、audio<=10。',
            '若返回 AigcComplianceConfirmationRequired，请管理员先为生成账号完成该模型的首次使用授权。',
          ],
          examples: [
            'dreamina multimodal2video --image ./input.png --prompt="turn this into a cinematic shot"',
            'dreamina multimodal2video --image ./input.png --audio ./music.mp3 --model_version=seedance2.0fast --duration=5',
            'dreamina multimodal2video --image ./input.png --video ./ref.mp4 --audio ./music.mp3 --model_version=seedance2.0fast --duration=5',
          ],
        },
        {
          name: 'image2video',
          summary:
            '上传一张本地图片后提交即梦图生视频任务。多图叙事请用 multiframe2video；全参考混合素材生成请用 multimodal2video。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '基础用法：--image + --prompt',
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            'seedance2.5：video_resolution 480p/720p/1080p；duration 4-30 秒',
            'seedance2.0_vip：video_resolution 720p/1080p/4k；其余 2.0 系模型仅 720p；duration 4-15 秒',
            'ratio 由输入图片推断，本命令不设置该参数',
          ],
          flags: [
            { flag: '--image string', help: '本地首帧图片路径' },
            { flag: '--prompt string', help: '生成提示词' },
            {
              flag: '--duration int',
              help: '按模型支持时长：seedance2.0 全系为 4-15，seedance2.5 为 4-30（默认 5）',
            },
            {
              flag: '--video_resolution string',
              help: '必须显式提供；seedance2.5 可选 480p/720p/1080p，seedance2.0_vip 可选 720p/1080p/4k，其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'duration、model_version、video_resolution 必须以受支持的组合同时提供。',
            '若返回 AigcComplianceConfirmationRequired，请管理员先为生成账号完成该模型的首次使用授权。',
          ],
          examples: ['dreamina image2video --image=./first.png --prompt="camera push in" --video_resolution=720p'],
        },
        {
          name: 'frames2video',
          summary:
            '上传两张本地图片作为首帧与尾帧，提交即梦视频生成任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5',
            'seedance2.5：video_resolution 480p/720p/1080p；duration 4-30 秒',
            'seedance2.0_vip：video_resolution 720p/1080p/4k；duration 4-15 秒',
            '其余 seedance2.0 模型：video_resolution 720p；duration 4-15 秒',
          ],
          flags: [
            { flag: '--first string', help: '本地首帧图片路径' },
            { flag: '--last string', help: '本地尾帧图片路径' },
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--duration int',
              help: '视频时长（秒），支持范围：seedance2.0 全系为 4-15，seedance2.5 为 4-30（默认 5）',
            },
            {
              flag: '--video_resolution string',
              help: '必须显式提供；seedance2.5 可选 480p/720p/1080p，seedance2.0_vip 可选 720p/1080p/4k，其余模型仅 720p',
            },
            {
              flag: '--model_version string',
              help: '支持值：seedance2.0、seedance2.0fast、seedance2.0_vip、seedance2.0fast_vip、seedance2.0mini、seedance2.5；默认 seedance2.0fast',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'ratio 由首帧图片尺寸推断。',
            '默认 model_version 为 seedance2.0fast；v1.4.x 起必须显式提供 --video_resolution。',
            '若返回 AigcComplianceConfirmationRequired，请管理员先为生成账号完成该模型的首次使用授权。',
          ],
          examples: [
            'dreamina frames2video --first=./start.png --last=./end.png --prompt="season changes" --video_resolution=720p',
          ],
        },
        {
          name: 'multiframe2video',
          summary:
            '上传多张本地图片，提交即梦智能多帧视频任务，生成连贯的视觉叙事。任务异步执行，--poll 可短暂等待。',
          combinations: [
            '输入：2-20 张图片',
            '恰好 2 张图：使用简写 --prompt 与可选 --duration',
            '3 张及以上：每个转场片段重复一次 --transition-prompt，描述上一帧如何演变到下一帧',
            '每个转场片段重复一次 --transition-duration；省略时每段默认 3 秒',
            'video_resolution：720p 或 1080p',
          ],
          flags: [
            { flag: '--images strings', help: '本地参考图片路径列表' },
            { flag: '--prompt string', help: '恰好 2 张图片时使用的简写提示词' },
            {
              flag: '--duration float',
              help: '恰好 2 张图片时的简写转场时长（秒）；每段限制在 [1, 8] 且要求总时长 >= 2（默认 3）',
            },
            {
              flag: '--transition-prompt stringArray',
              help: '每个转场片段重复一次；N 张图片需提供 N-1 条提示词',
            },
            {
              flag: '--transition-duration stringArray',
              help: '每个转场片段重复一次（秒）；N 张图片需提供 N-1 个时长，省略时每段默认 3 秒',
            },
            {
              flag: '--video_resolution string',
              help: '必须显式提供；支持值：720p、1080p',
            },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            '面向多图故事生成，不是完整的多模态编辑。',
            'N 张图片对应 N-1 个转场。',
            'ratio 由第一张图片推断。',
            '本命令不支持 model_version 覆盖；v1.4.x 起可通过 --video_resolution 指定 720p 或 1080p。',
            '每段时长限制在 [1, 8] 秒，且总时长必须 >= 2 秒。',
          ],
          examples: [
            'dreamina multiframe2video --images ./a.png,./b.png --prompt="character turns around" --video_resolution=720p',
            'dreamina multiframe2video --images ./a.png,./b.png,./c.png --transition-prompt="turn from A to B" --transition-prompt="turn from B to C" --video_resolution=1080p',
          ],
        },
      ],
    },
    {
      title: '图像生成与放大',
      commands: [
        {
          name: 'text2image',
          summary: '提交即梦文生图任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：4.6、4.7、5.0、5.0Pro',
            'ratio：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16；或成对 --width/--height（与 --ratio 互斥）',
            '4.6/4.7/5.0：resolution_type 可选 2k 或 4k',
            '5.0Pro：resolution_type 可选 1.5k、2k 或 4k（已移除 1k）',
            'generate_num：一次生成 1-10 张',
          ],
          flags: [
            { flag: '--prompt string', help: '生成提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            { flag: '--ratio string', help: '支持值：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16；不能与 --width/--height 同时使用' },
            { flag: '--width int', help: '自定义宽度（像素）；必须与 --height 成对出现，且不能与 --ratio 同时使用' },
            { flag: '--height int', help: '自定义高度（像素）；必须与 --width 成对出现，且不能与 --ratio 同时使用' },
            {
              flag: '--resolution_type string',
              help: '必须显式提供；4.6/4.7/5.0 可选 2k/4k，5.0Pro 可选 1.5k/2k/4k',
            },
            { flag: '--generate_num int', help: '一次生成的图片张数，1-10（默认 1）' },
            {
              flag: '--model_version string',
              help: '支持值：4.6、4.7、5.0、5.0Pro',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'v1.4.x 起必须显式提供 --resolution_type。',
            '自定义 --width/--height 的取值范围随 resolution_type 变化（例如 2k 为 768-3072 像素）。',
          ],
          examples: [
            'dreamina text2image --prompt="a cat portrait" --ratio=1:1 --resolution_type=2k',
            'dreamina text2image --prompt="a cat portrait" --width=2048 --height=1024 --resolution_type=2k --generate_num=4',
          ],
        },
        {
          name: 'image2image',
          summary: '上传 1-10 张本地图片后提交即梦图生图任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'model_version：4.6、4.7、5.0、5.0Pro',
            'ratio：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16；或成对 --width/--height（与 --ratio 互斥）',
            'resolution_type：2k、4k；5.0Pro 另支持 1.5k',
            'generate_num：一次生成 1-10 张',
          ],
          flags: [
            { flag: '--images strings', help: '本地输入图片路径列表（1-10 张）' },
            { flag: '--prompt string', help: '编辑提示词' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            { flag: '--ratio string', help: '支持值：21:9、16:9、3:2、4:3、1:1、3:4、2:3、9:16；不能与 --width/--height 同时使用' },
            { flag: '--width int', help: '自定义宽度（像素）；必须与 --height 成对出现，且不能与 --ratio 同时使用' },
            { flag: '--height int', help: '自定义高度（像素）；必须与 --width 成对出现，且不能与 --ratio 同时使用' },
            {
              flag: '--resolution_type string',
              help: '必须显式提供；支持值：2k、4k；5.0Pro 另支持 1.5k',
            },
            { flag: '--generate_num int', help: '一次生成的图片张数，1-10（默认 1）' },
            {
              flag: '--model_version string',
              help: '支持值：4.6、4.7、5.0、5.0Pro',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          notes: [
            'image2image 不支持 1k。',
            'v1.4.x 起必须显式提供 --resolution_type。',
            '一次最多上传 10 张图片，否则可能导致生图失败。',
          ],
          examples: ['dreamina image2image --images ./input.png --prompt="turn into watercolor" --resolution_type=2k'],
        },
        {
          name: 'image_upscale',
          summary: '上传一张本地图片后提交即梦图像放大任务。任务异步执行，--poll 可短暂等待。',
          combinations: [
            'resolution_type：2k、4k、8k',
            '2k 对非 VIP 用户可用；4k 与 8k 需要 VIP',
          ],
          flags: [
            { flag: '--image string', help: '本地输入图片路径' },
            { flag: '--session int', help: '会话 id（默认 0「默认对话」）' },
            {
              flag: '--resolution_type string',
              help: '支持值：2k、4k、8k；4k 与 8k 需要 VIP',
            },
            {
              flag: '--poll int',
              help: '提交后按 1 秒间隔轮询 query_result，最多 N 秒（0 表示不轮询）',
            },
          ],
          examples: ['dreamina image_upscale --image=./input.png --resolution_type=4k'],
        },
      ],
    },
    {
      title: '会话管理',
      commands: [
        {
          name: 'session',
          summary:
            '管理 Dreamina 会话（创建、列表、搜索、重命名、删除）。会话是组织创作历史的容器；所有生成命令都接受 --session=<id>，可将任务提交到指定会话。',
          flags: [
            { flag: 'session create [name]', help: '创建新会话（自动命名或自定义名称）' },
            { flag: 'session list', help: '列出最近的会话（别名 ls）' },
            { flag: 'session search <name>', help: '按名称查找会话 ID（别名 find）' },
            { flag: 'session rename <id> <name>', help: '重命名会话（别名 update）' },
            { flag: 'session delete <id>', help: '删除会话（别名 rm）' },
          ],
          notes: [
            '所有 session 命令都需要先登录（先运行 dreamina login）。',
            '会话 0 是默认会话，不能重命名或删除。',
            '删除会话会将其中的历史安全地移回默认会话。',
            '会话名称去除首尾空格后须为 1-50 个字符。',
            '列表默认返回 30 条；-n 由用户指定，上限 100。',
          ],
          examples: [
            'dreamina session create',
            'dreamina session create "My Video Project"',
            'dreamina session list',
            'dreamina session ls -n 100',
            'dreamina session search "Video"',
            'dreamina session rename 10086 "New Project Name"',
            'dreamina session rm 10086',
          ],
        },
      ],
    },
    {
      title: '其他内置命令',
      commands: [
        {
          name: 'version',
          summary: '输出构建版本与提交信息。',
          flags: [],
          examples: ['dreamina version'],
        },
        {
          name: 'help',
          summary: '查看任意命令的帮助。',
          flags: [],
          examples: ['dreamina help', 'dreamina <subcommand> -h'],
        },
      ],
    },
  ],
};

export function getJimengModelOption(value) {
  return jimengModelOptions.find((option) => option.value === value) || jimengModelOptions[0];
}
