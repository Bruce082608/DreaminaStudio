import { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, Check, Loader2, Lock, Plus, RefreshCw, Sparkles, X } from 'lucide-react';
import { applyCreationContract, getTaskModels, imageRatioOptions, modelDisplayName, novelDraftFinalModels, videoRatioOptions } from '../config/creation';
import { apiRequest } from '../utils/api';
import { formatDate } from '../utils/formatters';
import '../styles/admin-model-catalog.css';

const VIDEO_RESOLUTIONS = ['480p', '720p', '768p', '1080p', '2k', '4k'];
const IMAGE_RESOLUTIONS = ['1k', '1.5k', '2k', '4k'];
const REFERENCE_FIELDS = [['image', '图片'], ['video', '视频'], ['audio', '音频']];
const POLL_MS = 1500;

function siteModelName(model) {
  return modelDisplayName(getTaskModels('text2image').includes(model) ? 'text2image' : 'text2video', model);
}

function displayName(entry) {
  return entry.siteModel ? siteModelName(entry.siteModel) : entry.name;
}

// 官方识别到的值优先，其次是站内现有的值；两边都没有就留空，由管理员填写。
function initialForm(entry, pricing) {
  const { parsed, site } = entry;
  const pick = (name, fallback) => parsed[name] ?? site?.[name] ?? fallback;
  const resolutions = pick('resolutions', []);
  const sitePrices = entry.siteModel
    ? (entry.kind === 'image' ? pricing?.imageModels : pricing?.novelVideoModels)?.[entry.siteModel] || {} : {};
  const options = entry.kind === 'image' ? IMAGE_RESOLUTIONS : VIDEO_RESOLUTIONS;
  const [durationMin, durationMax] = pick('duration', ['', '']);
  return {
    label: displayName(entry),
    resolutions,
    ratios: pick('ratios', []),
    ratioRequired: Boolean(site?.ratioRequired),
    durationMin,
    durationMax,
    firstFrame: Boolean(pick('firstFrame', false)),
    lastFrame: Boolean(pick('lastFrame', false)),
    references: { image: 0, video: 0, audio: 0, ...pick('references', {}) },
    draft: entry.draft,
    prices: Object.fromEntries(options.map((resolution) => [resolution, sitePrices[resolution] ?? entry.suggested[resolution] ?? ''])),
    finalPrice: entry.draft ? pricing?.novelVideoModels?.[novelDraftFinalModels[entry.siteModel]]?.['1080p'] ?? entry.suggestedFinal ?? '' : '',
  };
}

function ChipGroup({ label, options, selected, onChange, single = false }) {
  return (
    <fieldset className="model-catalog-chips">
      <legend>{label}</legend>
      <div>
        {options.map((option) => (
          <label className={selected.includes(option) ? 'is-on' : ''} key={option}>
            <input
              checked={selected.includes(option)}
              onChange={(event) => onChange(event.target.checked
                ? (single ? [option] : options.filter((item) => item === option || selected.includes(item)))
                : selected.filter((item) => item !== option))}
              type="checkbox"
            />
            {option.toUpperCase()}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function ModelForm({ entry, pricing, saving, onCancel, onSubmit }) {
  const [form, setForm] = useState(() => initialForm(entry, pricing));
  const isImage = entry.kind === 'image';
  const { missing, notes, unsupported } = entry.parsed;
  const set = (field) => (value) => setForm((current) => ({ ...current, [field]: value }));

  function submit(event) {
    event.preventDefault();
    const counted = REFERENCE_FIELDS.reduce((sum, [kind]) => sum + Number(form.references[kind] || 0), 0);
    onSubmit({
      key: entry.key,
      label: form.label.trim(),
      resolutions: form.resolutions,
      ratios: form.ratios,
      ratioRequired: form.ratioRequired,
      ...(isImage ? {} : { durationMin: Number(form.durationMin), durationMax: Number(form.durationMax) }),
      firstFrame: form.firstFrame,
      lastFrame: form.firstFrame && form.lastFrame,
      references: {
        ...Object.fromEntries(REFERENCE_FIELDS.map(([kind]) => [kind, isImage && kind !== 'image' ? 0 : Number(form.references[kind] || 0)])),
        total: Math.min(Number(form.references.total) || counted, counted),
      },
      draft: form.draft,
      prices: Object.fromEntries(form.resolutions.map((resolution) => [resolution, Number(form.prices[resolution])])),
      finalPrice: form.draft ? Number(form.finalPrice) : null,
    });
  }

  return (
    <form className="model-catalog-form" onSubmit={submit}>
      {missing.length > 0 ? (
        <p className="model-catalog-warning"><AlertTriangle size={14} />官方返回里没有识别到：{missing.join('、')}。请对照下面的官方原文填写或核对。</p>
      ) : null}
      {notes.map((note) => <p className="model-catalog-note" key={note}>{note}，已按站内上限填写。</p>)}
      {unsupported.length > 0 ? <p className="model-catalog-note">站内没有对应选项，已忽略：{unsupported.join('、')}</p> : null}
      <label className="model-catalog-field">
        <span>显示名称</span>
        <input maxLength="40" onChange={(event) => set('label')(event.target.value)} required value={form.label} />
      </label>
      <ChipGroup label="分辨率" onChange={set('resolutions')} options={isImage ? IMAGE_RESOLUTIONS : VIDEO_RESOLUTIONS} selected={form.resolutions} single={form.draft} />
      <ChipGroup label="画幅" onChange={set('ratios')} options={isImage ? imageRatioOptions : videoRatioOptions} selected={form.ratios} />
      <div className="model-catalog-row">
        {isImage ? null : (
          <>
            <label className="model-catalog-field"><span>最短时长（秒）</span>
              <input max="60" min="1" onChange={(event) => set('durationMin')(event.target.value)} required step="1" type="number" value={form.durationMin} />
            </label>
            <label className="model-catalog-field"><span>最长时长（秒）</span>
              <input max="60" min={form.durationMin || 1} onChange={(event) => set('durationMax')(event.target.value)} required step="1" type="number" value={form.durationMax} />
            </label>
          </>
        )}
        {REFERENCE_FIELDS.filter(([kind]) => !isImage || kind === 'image').map(([kind, label]) => (
          <label className="model-catalog-field" key={kind}><span>参考{label}上限</span>
            <input max={kind === 'image' && !isImage ? 50 : 10} min="0" onChange={(event) => set('references')({ ...form.references, [kind]: event.target.value, total: 0 })} required step="1" type="number" value={form.references[kind]} />
          </label>
        ))}
      </div>
      {isImage ? null : (
        <div className="model-catalog-toggles">
          <label><input checked={form.firstFrame} onChange={(event) => set('firstFrame')(event.target.checked)} type="checkbox" />支持首帧（图生视频）</label>
          <label><input checked={form.firstFrame && form.lastFrame} disabled={!form.firstFrame} onChange={(event) => set('lastFrame')(event.target.checked)} type="checkbox" />支持尾帧（首尾帧）</label>
          <label><input checked={form.ratioRequired} onChange={(event) => set('ratioRequired')(event.target.checked)} type="checkbox" />必须选择画幅</label>
        </div>
      )}
      {form.resolutions.length > 0 ? (
        <div className="model-catalog-row">
          {form.resolutions.map((resolution) => (
            <label className="model-catalog-field" key={resolution}>
              <span>{resolution.toUpperCase()} 积分 / {isImage ? '张' : '5 秒'} · 官方 {entry.quotes[resolution] ?? '未报价'}</span>
              <input aria-label={`${form.label} ${resolution.toUpperCase()}价格`} max="1000000" min="1" onChange={(event) => set('prices')({ ...form.prices, [resolution]: event.target.value })} required step="1" type="number" value={form.prices[resolution]} />
            </label>
          ))}
          {form.draft ? (
            <label className="model-catalog-field"><span>转 1080P 正片 积分 / 5 秒 · 官方 {entry.finalQuote ?? '未报价'}</span>
              <input aria-label={`${form.label} 正片价格`} max="1000000" min="1" onChange={(event) => set('finalPrice')(event.target.value)} required step="1" type="number" value={form.finalPrice} />
            </label>
          ) : null}
        </div>
      ) : null}
      {entry.raw || entry.describeError ? (
        <details className="model-catalog-raw" open={missing.length > 0}><summary>查看官方原文</summary><pre>{entry.raw || entry.describeError}</pre></details>
      ) : null}
      <div className="model-catalog-actions">
        <button className="secondary-link-button" disabled={saving} onClick={onCancel} type="button"><X size={14} />取消</button>
        <button className="primary-button" disabled={saving || form.resolutions.length === 0 || form.ratios.length === 0} type="submit">
          {saving ? <Loader2 className="spin" size={14} /> : <Check size={14} />}{entry.siteModel ? '更新模型' : '添加到站内'}
        </button>
      </div>
    </form>
  );
}

function summary(entry) {
  const { parsed, site } = entry;
  const resolutions = parsed.resolutions || site?.resolutions;
  const duration = parsed.duration || site?.duration;
  return [
    entry.key,
    resolutions?.map((item) => item.toUpperCase()).join(' / '),
    duration ? `${duration[0]}-${duration[1]} 秒` : null,
  ].filter(Boolean).join(' · ');
}

/** 检测官方目录里的新模型，核对参数与报价后加入站内；不需要改代码或重新部署。 */
export default function AdminModelCatalog({ authToken, pricing, unsavedPrices, onQuotes, onModelsChanged }) {
  const [catalog, setCatalog] = useState(null);
  const [starting, setStarting] = useState(false);
  const [editing, setEditing] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const running = Boolean(catalog?.scan?.running);

  const apply = useCallback((next) => {
    setCatalog(next);
    onQuotes(Object.fromEntries((next.models || []).filter((entry) => entry.siteModel).map((entry) => [entry.siteModel, entry.quotes])));
  }, [onQuotes]);

  const load = useCallback(() => apiRequest('/admin/models/official', { authToken, cache: 'no-store' })
    .then(apply)
    .catch((cause) => setError(cause.message || '读取官方模型失败')), [apply, authToken]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!running) return undefined;
    const timer = window.setInterval(load, POLL_MS);
    return () => window.clearInterval(timer);
  }, [running, load]);

  async function scan() {
    setStarting(true);
    setError('');
    setMessage('');
    setEditing('');
    try {
      apply(await apiRequest('/admin/models/official/scan', { method: 'POST', authToken }));
    } catch (cause) {
      setError(cause.message || '启动检测失败');
    } finally {
      setStarting(false);
    }
  }

  async function save(entry, payload) {
    setSaving(true);
    setError('');
    setMessage('');
    try {
      const saved = await apiRequest('/admin/models/official', { method: 'POST', authToken, body: JSON.stringify(payload) });
      applyCreationContract(await apiRequest('/creation-contract', { cache: 'no-store' }));
      setEditing('');
      setMessage(saved.created
        ? `${payload.label} 已添加，默认下架。确认价格后，在下方打开它的开关即可上架。`
        : `${payload.label} 的参数已更新，上下架状态不变。`);
      await Promise.all([load(), onModelsChanged()]);
    } catch (cause) {
      setError(cause.message || '保存失败');
    } finally {
      setSaving(false);
    }
  }

  const models = catalog?.models || [];
  const added = models.filter((entry) => !entry.siteModel);
  const changed = models.filter((entry) => entry.siteModel && entry.differences.length > 0);
  const { done = 0, total = 0, error: scanError } = catalog?.scan || {};
  const outdated = catalog?.latestCliVersion && catalog.cliVersion && catalog.latestCliVersion !== catalog.cliVersion;

  function card(entry, action, icon) {
    const open = editing === entry.key;
    return (
      <li className={open ? 'is-open' : ''} key={entry.key}>
        <div className="model-catalog-item">
          <div>
            <strong>{displayName(entry)}<em>{entry.kind === 'image' ? '图片' : entry.draft ? '样片' : '视频'}</em></strong>
            <small>{summary(entry)}</small>
            {entry.differences.map((line) => <small className="is-difference" key={line}>{line}</small>)}
          </div>
          {open ? null : (
            <button className="secondary-link-button" disabled={saving || unsavedPrices} onClick={() => { setEditing(entry.key); setMessage(''); }} type="button">
              {icon}{action}
            </button>
          )}
        </div>
        {open ? <ModelForm entry={entry} onCancel={() => setEditing('')} onSubmit={(payload) => save(entry, payload)} pricing={pricing} saving={saving} /> : null}
      </li>
    );
  }

  return (
    <section aria-label="官方模型检测" className="model-catalog">
      <header>
        <div>
          <strong><Sparkles size={15} />官方新模型</strong>
          <small>
            从即梦短剧 CLI 读取官方模型、参数和报价，不消耗积分。
            {catalog?.scannedAt ? ` 上次检测：${formatDate(catalog.scannedAt)}` : ' 还没有检测过。'}
          </small>
        </div>
        <button className="primary-button" disabled={starting || running} onClick={scan} type="button">
          {starting || running ? <Loader2 className="spin" size={15} /> : <RefreshCw size={15} />}
          {running ? (total ? `正在检测 ${done} / ${total}` : '正在读取目录') : '检测新模型'}
        </button>
      </header>
      {error || (!running && scanError) ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={15} />{error || scanError}</div> : null}
      {message ? <div className="admin-billing-message success" role="status"><Check size={15} />{message}</div> : null}
      {outdated ? (
        <p className="model-catalog-warning"><AlertTriangle size={14} />官方 CLI 已发布 {catalog.latestCliVersion}，服务器安装的是 {catalog.cliVersion}。部分新模型可能要升级服务器镜像后才能生成。</p>
      ) : null}
      {unsavedPrices && (added.length > 0 || changed.length > 0) ? <p className="model-catalog-note">下方有未保存的定价，请先保存再添加或更新模型。</p> : null}
      {catalog?.scannedAt && !running ? (
        <>
          <h4>可添加 <span>{added.length}</span></h4>
          {added.length > 0 ? <ul>{added.map((entry) => card(entry, '添加', <Plus size={14} />))}</ul> : <p className="model-catalog-note">官方目录里的模型站内都有了。</p>}
          {changed.length > 0 ? (
            <><h4>参数与官方不同 <span>{changed.length}</span></h4><ul>{changed.map((entry) => card(entry, '核对并更新', <RefreshCw size={14} />))}</ul></>
          ) : null}
          {catalog.withdrawn.length > 0 ? (
            <p className="model-catalog-note">官方目录里已经没有：{catalog.withdrawn.map(siteModelName).join('、')}。如果仍在上架，建议下架。</p>
          ) : null}
        </>
      ) : null}
    </section>
  );
}

/** 对用户锁定的通道，只有管理员能看到真实原因。 */
export function AdminProviderLocks({ authToken, refreshKey, onChanged }) {
  const [locks, setLocks] = useState([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    apiRequest('/admin/provider-locks', { authToken, cache: 'no-store' })
      .then((result) => { if (active) setLocks(result.locks); })
      .catch(() => {});
    return () => { active = false; };
  }, [authToken, refreshKey]);

  async function clear(key) {
    setBusy(key);
    setError('');
    try {
      setLocks((await apiRequest('/admin/provider-locks/clear', { method: 'POST', authToken, body: JSON.stringify({ key }) })).locks);
      await onChanged();
    } catch (cause) {
      setError(cause.message || '恢复失败');
    } finally {
      setBusy('');
    }
  }

  if (locks.length === 0) return null;
  return (
    <section aria-label="已锁定的生成通道" className="provider-locks">
      <strong><Lock size={15} />有通道暂时用不了</strong>
      <small>用户看到的是锁定状态和「服务器功能维护中，请稍等」。下面的原因只有管理员能看到。</small>
      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
      <ul>
        {locks.map((lock) => (
          <li key={lock.key}>
            <div>
              <strong>{lock.model ? `模型 ${siteModelName(lock.model)}` : lock.label}</strong>
              <small>{lock.reason}</small>
              <small>
                {lock.since ? `${formatDate(lock.since)} 起` : ''}
                {lock.blocking ? '' : `${lock.since ? ' · ' : ''}还有其他账号可用，暂未对用户锁定`}
              </small>
            </div>
            {lock.clearable ? (
              <button className="secondary-link-button" disabled={Boolean(busy)} onClick={() => clear(lock.key)} type="button">
                {busy === lock.key ? <Loader2 className="spin" size={14} /> : <Check size={14} />}已处理，恢复使用
              </button>
            ) : null}
          </li>
        ))}
      </ul>
    </section>
  );
}
