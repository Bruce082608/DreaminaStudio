import {
  getSelectedTaskModel,
  getTaskDurationRange,
  getTaskModels,
  getTaskRatios,
  getTaskResolutions,
  isModelAvailable,
  isModelVisibleTo,
  taskMediaKind,
  taskTypeOptions,
} from '../config/creation';

// What the workspace starts with when the account has no saved defaults.
export const DEFAULT_CREATION = Object.freeze({
  taskType: 'text2video',
  model: null,
  ratio: '16:9',
  resolution: '720p',
  duration: 5,
  folderKey: 'folder:unfiled',
});

const TASK_TYPES = new Set(taskTypeOptions.map((option) => option.value));

export function clampToRange(value, range) {
  if (!range) return value;
  return Math.min(Math.max(value, range[0]), range[1]);
}

export function pickResolution(options, preferred, kind) {
  if (options.includes(preferred)) return preferred;
  const fallback = kind === 'image' ? '2k' : '720p';
  if (options.includes(fallback)) return fallback;
  return options[0] || '';
}

export function pickRatio(options, preferred) {
  if (!options.length) return '';
  if (options.includes(preferred)) return preferred;
  return options.includes('16:9') ? '16:9' : options[0];
}

/** Models offered for a task type: the ones this account may see and that are on sale. */
export function selectableTaskModels(taskType, availability, isAdmin) {
  return getTaskModels(taskType)
    .filter((model) => isModelVisibleTo(model, isAdmin) && isModelAvailable(taskType, model, availability));
}

/**
 * Turns saved creation defaults into workspace draft fields, applying the
 * workspace's own rules: a model that is no longer offered falls back to the
 * administrator's default, and ratio, resolution and duration are moved into
 * what the resulting model supports.
 */
export function creationDraftFromDefaults(defaults, availability, isAdmin = false) {
  const saved = { ...DEFAULT_CREATION, ...(defaults || {}) };
  const taskType = TASK_TYPES.has(saved.taskType) ? saved.taskType : DEFAULT_CREATION.taskType;
  const selectedModel = saved.model && selectableTaskModels(taskType, availability, isAdmin).includes(saved.model)
    ? saved.model
    : null;
  const model = getSelectedTaskModel(taskType, selectedModel, availability);
  const range = getTaskDurationRange(taskType, model);
  return {
    taskType,
    selectedModel,
    ratio: pickRatio(getTaskRatios(taskType, model), saved.ratio),
    draftResolution: pickResolution(getTaskResolutions(taskType, model), saved.resolution, taskMediaKind(taskType)),
    draftDuration: range ? clampToRange(Number(saved.duration) || DEFAULT_CREATION.duration, range) : DEFAULT_CREATION.duration,
  };
}
