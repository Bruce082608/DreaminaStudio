import { useId, useState } from 'react';
import {
  getDefaultTaskModel,
  getSelectedTaskModel,
  getTaskDurationRange,
  getTaskModels,
  getTaskRatios,
  getTaskResolutions,
  isModelAvailable,
  modelLockMessage,
  isModelVisibleTo,
  modelDisplayName,
  taskMediaKind,
  taskTypeOptions,
} from '../../config/creation';
import {
  DEFAULT_CREATION,
  clampToRange,
  pickRatio,
  pickResolution,
  selectableTaskModels,
} from '../../utils/creationDefaults';
import { ProfileSection, SaveFooter, SettingRow } from './ProfileParts';
import { resolutionLabel } from './profileFormat';

const UNFILED = 'folder:unfiled';
const DEFAULT_DIRECTOR = { taskType: null, model: null, ratio: null, resolution: null, duration: null, style: '', frameImageModel: '5.5' };
const DIRECTOR_TASK_TYPES = taskTypeOptions.filter((option) => option.kind === 'video');

function directorDurationRange(taskType, model, availability, isAdmin) {
  if (model) return getTaskDurationRange(taskType || DEFAULT_CREATION.taskType, model);
  const tasks = taskType ? [taskType] : DIRECTOR_TASK_TYPES.map(({ value }) => value);
  const ranges = tasks.flatMap((task) => selectableTaskModels(task, availability, isAdmin)
    .map((candidate) => getTaskDurationRange(task, candidate)).filter(Boolean));
  return ranges.length ? [
    Math.min(...ranges.map(([minimum]) => minimum)),
    Math.max(...ranges.map(([, maximum]) => maximum)),
  ] : null;
}

function presetRatios(taskType, model, isDirector) {
  // For first/last-frame plans the ratio sizes the generated images.
  return isDirector && taskType === 'frames2video' ? getTaskRatios('text2image') : getTaskRatios(taskType, model);
}

// Keeps model, ratio, resolution and duration valid for the chosen task type.
function normalize(form, availability, isAdmin, isDirector) {
  const taskType = form.taskType || DEFAULT_CREATION.taskType;
  const model = selectableTaskModels(taskType, availability, isAdmin).includes(form.model) ? form.model : null;
  const effective = getSelectedTaskModel(taskType, model, availability);
  const ratios = presetRatios(taskType, effective, isDirector);
  const resolutions = getTaskResolutions(taskType, effective);
  const range = getTaskDurationRange(taskType, effective);
  if (isDirector) {
    return {
      ...form,
      model,
      ratio: ratios.includes(form.ratio) ? form.ratio : null,
      resolution: resolutions.includes(form.resolution) ? form.resolution : null,
    };
  }
  return {
    ...form,
    model,
    ratio: pickRatio(ratios, form.ratio),
    resolution: pickResolution(resolutions, form.resolution, taskMediaKind(taskType)),
    duration: range ? clampToRange(Number(form.duration) || DEFAULT_CREATION.duration, range) : DEFAULT_CREATION.duration,
  };
}

function Placeholder({ children }) {
  return <span className="profile-readonly is-muted">{children}</span>;
}

export default function CreationDefaultsCard({ availability, defaults, directorDefaults, folders, id, isAdmin, onSave }) {
  const fieldId = useId();
  const [isDirector, setIsDirector] = useState(false);
  const [drafts, setDrafts] = useState({});
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const settingsKey = isDirector ? 'directorDefaults' : 'creationDefaults';
  const initial = isDirector ? DEFAULT_DIRECTOR : DEFAULT_CREATION;
  const saved = normalize({ ...initial, ...(isDirector ? directorDefaults : defaults) }, availability, isAdmin, isDirector);
  const draft = drafts[settingsKey];
  const form = draft ? normalize(draft, availability, isAdmin, isDirector) : saved;
  const changed = Object.keys(initial).some((key) => form[key] !== saved[key]);

  const taskType = form.taskType || DEFAULT_CREATION.taskType;
  const effectiveModel = getSelectedTaskModel(taskType, form.model, availability);
  const hasModels = getTaskModels(taskType).length > 0;
  const models = selectableTaskModels(taskType, availability, isAdmin);
  const ratios = presetRatios(taskType, effectiveModel, isDirector);
  const resolutions = getTaskResolutions(taskType, effectiveModel);
  const range = isDirector
    ? directorDurationRange(form.taskType, form.model, availability, isAdmin)
    : getTaskDurationRange(taskType, effectiveModel);
  const durationOutsideRange = isDirector && form.duration != null
    && (!range || form.duration < range[0] || form.duration > range[1]);
  const folderOptions = folders === null
    ? [{ key: form.folderKey || UNFILED, name: '暂未读取，保留当前设置' }]
    : folders.length ? folders : [{ key: UNFILED, name: '未归档' }];
  const folderKey = folderOptions.some((folder) => folder.key === form.folderKey) ? form.folderKey : UNFILED;
  const automaticOption = isDirector ? <option value="">由 AI 导演选择</option> : null;

  function selectPreset(director) {
    setIsDirector(director);
    setStatus(null);
  }

  function update(key, value) {
    setStatus(null);
    setDrafts((current) => ({ ...current, [settingsKey]: { ...form, [key]: value } }));
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setStatus(null);
    try {
      const values = isDirector ? form : { ...form, folderKey };
      await onSave({ [settingsKey]: values });
      setDrafts((current) => current[settingsKey] === draft ? { ...current, [settingsKey]: null } : current);
      setStatus({ tone: 'success', text: isDirector ? 'AI 导演预设已保存' : '创作偏好已保存' });
    } catch (requestError) {
      setStatus({ tone: 'error', text: requestError.message });
    } finally {
      setBusy(false);
    }
  }

  const ids = {
    task: `${fieldId}-task`, model: `${fieldId}-model`, ratio: `${fieldId}-ratio`,
    resolution: `${fieldId}-resolution`, duration: `${fieldId}-duration`, folder: `${fieldId}-folder`,
    style: `${fieldId}-style`, frameModel: `${fieldId}-frame-model`,
  };

  return (
    <ProfileSection
      description={isDirector
        ? 'AI 导演按预设制作新方案。对话中明确提出的要求优先，预设冲突时会先询问。'
        : '新设备首次打开创作台，或点击「清空」开始新创作时，会使用这些设置。'}
      id={id}
      onSubmit={handleSubmit}
      title="创作偏好"
    >
      <div className="profile-preset-switch" role="group" aria-label="预设类型">
        <button aria-pressed={!isDirector} disabled={busy} onClick={() => selectPreset(false)} type="button">创作台</button>
        <button aria-pressed={isDirector} disabled={busy} onClick={() => selectPreset(true)} type="button">AI 导演</button>
      </div>
      <div className={isDirector ? 'profile-director-fields' : undefined}>
      <SettingRow htmlFor={ids.task} label={isDirector ? '分镜生成方式' : '创作方式'}>
        <select id={ids.task} onChange={(event) => update('taskType', event.target.value || null)} value={form.taskType || ''}>
          {automaticOption}
          {(isDirector ? DIRECTOR_TASK_TYPES : taskTypeOptions).map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </select>
      </SettingRow>
      <SettingRow htmlFor={hasModels ? ids.model : undefined} label={isDirector ? '视频模型' : '模型'}>
        {hasModels ? (
          <select id={ids.model} onChange={(event) => update('model', event.target.value || null)} value={form.model || ''}>
            {automaticOption || (
              <option value="">跟随系统默认（{modelDisplayName(taskType, getDefaultTaskModel(taskType, availability))}）</option>
            )}
            {models.map((model) => (
              <option key={model} value={model}>{modelDisplayName(taskType, model)}</option>
            ))}
          </select>
        ) : <Placeholder>该创作方式无需选择模型</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={ratios.length ? ids.ratio : undefined} label="画幅">
        {ratios.length ? (
          <select id={ids.ratio} onChange={(event) => update('ratio', event.target.value || null)} value={form.ratio || ''}>
            {automaticOption}
            {ratios.map((ratio) => <option key={ratio} value={ratio}>{ratio}</option>)}
          </select>
        ) : <Placeholder>由上传的图片决定</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={resolutions.length ? ids.resolution : undefined} label="分辨率">
        {resolutions.length ? (
          <select id={ids.resolution} onChange={(event) => update('resolution', event.target.value || null)} value={form.resolution || ''}>
            {automaticOption}
            {resolutions.map((value) => <option key={value} value={value}>{resolutionLabel(value)}</option>)}
          </select>
        ) : <Placeholder>不需要设置</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={range || durationOutsideRange ? ids.duration : undefined}
        label={isDirector ? '单镜头时长' : '时长'}
        hint={durationOutsideRange ? '当前方式或模型不支持已选时长' : undefined}>
        {range || durationOutsideRange ? (
          <select id={ids.duration} onChange={(event) => update('duration', event.target.value ? Number(event.target.value) : null)} value={form.duration ?? ''}>
            {automaticOption}
            {durationOutsideRange ? <option value={form.duration}>{form.duration} 秒（当前选择）</option> : null}
            {range && Array.from({ length: range[1] - range[0] + 1 }, (_, index) => range[0] + index).map((seconds) => (
              <option key={seconds} value={seconds}>{seconds} 秒</option>
            ))}
          </select>
        ) : <Placeholder>{taskMediaKind(taskType) === 'image' ? '图片不需要设置' : '按上传的图片计算'}</Placeholder>}
      </SettingRow>
      {isDirector ? (
        <>
        <SettingRow htmlFor={ids.frameModel} label="首尾帧生图模型"
          hint={isModelAvailable('text2image', form.frameImageModel, availability)
            ? '补帧时优先使用，实际模型见方案。'
            : '当前预设暂不可用。导演会尝试使用支持该画幅的其他模型，请在方案中核对模型和积分。'}>
          <select id={ids.frameModel} onChange={(event) => update('frameImageModel', event.target.value)} value={form.frameImageModel}>
            {getTaskModels('text2image').filter((model) => isModelVisibleTo(model, isAdmin)).map((model) => {
              const listed = isModelAvailable('text2image', model, availability);
              return <option key={model} value={model} disabled={!listed}>{modelDisplayName('text2image', model)}{listed ? '' : modelLockMessage('text2image', model, availability) ? '（维护中）' : '（已下架）'}</option>;
            })}
          </select>
        </SettingRow>
        <SettingRow htmlFor={ids.style} label="画风预设" hint="填写后，导演会在分镜和参考图提示词中原样使用。">
          <textarea id={ids.style} maxLength={500} onChange={(event) => update('style', event.target.value)} rows={3} value={form.style} />
        </SettingRow>
        </>
      ) : (
        <SettingRow htmlFor={ids.folder} label="输出文件夹">
          <select id={ids.folder} disabled={folders === null} onChange={(event) => update('folderKey', event.target.value)} value={folderKey}>
            {folderOptions.map((folder) => <option key={folder.key} value={folder.key}>{folder.name}</option>)}
          </select>
        </SettingRow>
      )}
      </div>
      <SaveFooter busy={busy} disabled={durationOutsideRange || (!changed && (isDirector || folderKey === saved.folderKey))} status={status} />
    </ProfileSection>
  );
}
