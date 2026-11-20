import { useId, useState } from 'react';
import {
  getDefaultTaskModel,
  getSelectedTaskModel,
  getTaskDurationRange,
  getTaskModels,
  getTaskRatios,
  getTaskResolutions,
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

// Keeps model, ratio, resolution and duration valid for the chosen task type.
function normalize(form, availability, isAdmin) {
  const model = selectableTaskModels(form.taskType, availability, isAdmin).includes(form.model) ? form.model : null;
  const effective = getSelectedTaskModel(form.taskType, model, availability);
  const range = getTaskDurationRange(form.taskType, effective);
  return {
    ...form,
    model,
    ratio: pickRatio(getTaskRatios(form.taskType, effective), form.ratio),
    resolution: pickResolution(getTaskResolutions(form.taskType, effective), form.resolution, taskMediaKind(form.taskType)),
    duration: range ? clampToRange(Number(form.duration) || DEFAULT_CREATION.duration, range) : DEFAULT_CREATION.duration,
  };
}

function sameForm(left, right) {
  return ['taskType', 'model', 'ratio', 'resolution', 'duration', 'folderKey']
    .every((key) => (left[key] ?? null) === (right[key] ?? null));
}

function Placeholder({ children }) {
  return <span className="profile-readonly is-muted">{children}</span>;
}

/** Defaults for a new creation: on a new device, and after 清空. */
export default function CreationDefaultsCard({ availability, defaults, folders, id, isAdmin, onSave }) {
  const fieldId = useId();
  const saved = normalize({ ...DEFAULT_CREATION, ...(defaults || {}) }, availability, isAdmin);
  const [draft, setDraft] = useState(null);
  const [busy, setBusy] = useState(false);
  const [status, setStatus] = useState(null);
  const form = draft ? normalize(draft, availability, isAdmin) : saved;
  const changed = !sameForm(form, saved);

  const effectiveModel = getSelectedTaskModel(form.taskType, form.model, availability);
  const hasModels = getTaskModels(form.taskType).length > 0;
  const models = selectableTaskModels(form.taskType, availability, isAdmin);
  const ratios = getTaskRatios(form.taskType, effectiveModel);
  const resolutions = getTaskResolutions(form.taskType, effectiveModel);
  const range = getTaskDurationRange(form.taskType, effectiveModel);
  const folderOptions = folders.length ? folders : [{ key: UNFILED, name: '未归档' }];
  const folderKey = folderOptions.some((folder) => folder.key === form.folderKey) ? form.folderKey : UNFILED;

  function update(key, value) {
    setStatus(null);
    setDraft({ ...form, [key]: value });
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setStatus(null);
    try {
      await onSave({ creationDefaults: { ...form, folderKey } });
      setDraft(null);
      setStatus({ tone: 'success', text: '创作偏好已保存' });
    } catch (requestError) {
      setStatus({ tone: 'error', text: requestError.message });
    } finally {
      setBusy(false);
    }
  }

  const ids = {
    task: `${fieldId}-task`, model: `${fieldId}-model`, ratio: `${fieldId}-ratio`,
    resolution: `${fieldId}-resolution`, duration: `${fieldId}-duration`, folder: `${fieldId}-folder`,
  };

  return (
    <ProfileSection
      description="新设备首次打开创作台，或点击「清空」开始新创作时，会使用这些设置。"
      id={id}
      onSubmit={handleSubmit}
      title="创作偏好"
    >
      <SettingRow htmlFor={ids.task} label="创作方式">
        <select id={ids.task} onChange={(event) => update('taskType', event.target.value)} value={form.taskType}>
          {taskTypeOptions.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </select>
      </SettingRow>
      <SettingRow htmlFor={hasModels ? ids.model : undefined} label="模型">
        {hasModels ? (
          <select id={ids.model} onChange={(event) => update('model', event.target.value || null)} value={form.model || ''}>
            <option value="">
              跟随系统默认（{modelDisplayName(form.taskType, getDefaultTaskModel(form.taskType, availability))}）
            </option>
            {models.map((model) => (
              <option key={model} value={model}>{modelDisplayName(form.taskType, model)}</option>
            ))}
          </select>
        ) : <Placeholder>该创作方式无需选择模型</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={ratios.length ? ids.ratio : undefined} label="画幅">
        {ratios.length ? (
          <select id={ids.ratio} onChange={(event) => update('ratio', event.target.value)} value={form.ratio}>
            {ratios.map((ratio) => <option key={ratio} value={ratio}>{ratio}</option>)}
          </select>
        ) : <Placeholder>由上传的图片决定</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={resolutions.length ? ids.resolution : undefined} label="分辨率">
        {resolutions.length ? (
          <select id={ids.resolution} onChange={(event) => update('resolution', event.target.value)} value={form.resolution}>
            {resolutions.map((value) => <option key={value} value={value}>{resolutionLabel(value)}</option>)}
          </select>
        ) : <Placeholder>不需要设置</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={range ? ids.duration : undefined} label="时长">
        {range ? (
          <select id={ids.duration} onChange={(event) => update('duration', Number(event.target.value))} value={form.duration}>
            {Array.from({ length: range[1] - range[0] + 1 }, (_, index) => range[0] + index).map((seconds) => (
              <option key={seconds} value={seconds}>{seconds} 秒</option>
            ))}
          </select>
        ) : <Placeholder>{taskMediaKind(form.taskType) === 'image' ? '图片不需要设置' : '按上传的图片计算'}</Placeholder>}
      </SettingRow>
      <SettingRow htmlFor={ids.folder} label="输出文件夹">
        <select id={ids.folder} onChange={(event) => update('folderKey', event.target.value)} value={folderKey}>
          {folderOptions.map((folder) => <option key={folder.key} value={folder.key}>{folder.name}</option>)}
        </select>
      </SettingRow>
      <SaveFooter busy={busy} disabled={!changed && folderKey === saved.folderKey} status={status} />
    </ProfileSection>
  );
}
