import { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  Check,
  CloudUpload,
  Copy,
  Download,
  ExternalLink,
  Loader2,
  Monitor,
  RefreshCw,
  Trash2,
  Upload,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatFileSize, formatReleaseDate } from '../utils/appUpdater';
import { AppleBrandIcon } from './StudioIcons';

function buildFullUrl(url) {
  const raw = String(url || '').trim();
  if (!raw) return '';
  if (/^https?:\/\//i.test(raw)) return raw;
  if (typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}${raw.startsWith('/') ? raw : `/${raw}`}`;
  }
  return raw;
}

function cloudRunStatusLabel(run) {
  if (!run) return { label: '未知', tone: 'idle' };
  if (run.status === 'completed') {
    if (run.conclusion === 'success') return { label: '构建成功', tone: 'good' };
    if (run.conclusion === 'cancelled') return { label: '已取消', tone: 'idle' };
    return { label: '构建失败', tone: 'bad' };
  }
  if (run.status === 'in_progress') return { label: '云端构建中', tone: 'active' };
  if (run.status === 'queued' || run.status === 'waiting') return { label: '排队中', tone: 'active' };
  return { label: run.status || '处理中', tone: 'idle' };
}

const DEFAULT_MAX_BYTES = 250 * 1024 * 1024;

const PLATFORM_SPECS = {
  windows: {
    key: 'windows',
    tabLabel: 'Windows (.exe)',
    eyebrow: 'Windows PC 桌面客户端 (.exe) 发布管理',
    subtitle: '上传本地构建的 DreaminaStudio .exe 程序，首页桌面版下载按钮及桌面客户端自动更新将实时同步',
    endpoint: '/admin/app-releases/desktop',
    cloudBuildEndpoint: '/admin/app-releases/desktop/cloud-build',
    cloudRunsEndpoint: '/admin/app-releases/desktop/cloud-build/runs?limit=5',
    defaultWorkflow: 'desktop-release.yml',
    emptyPill: '使用静态内置包',
    currentTitle: '当前线上 Windows 版本',
    hostedOptionLabel: '上传 .exe 到本站托管',
    fileFieldLabel: (maxBytes) => `选择 Windows .exe 文件（上限 ${formatFileSize(maxBytes) || '250 MB'}）`,
    fileAccept: '.exe',
    fileFormField: 'exe',
    missingFileMsg: '请选择 .exe 桌面端程序文件。',
    urlLabel: '外部 .exe 下载链接',
    urlPlaceholder: 'https://example.com/DreaminaStudio-v1.1.0-win-x64.exe',
    missingUrlMsg: '请填写外部 .exe 下载地址。',
    submitLabel: '发布 Windows 桌面版',
    publishVerb: '发布 Windows 桌面端',
    publishedNotice: (ver, code) => `已发布 Windows PC 桌面版 v${ver} (Build ${code})，首页下载入口及客户端自动更新将实时同步。`,
    withdrawnNotice: '已下架当前后台托管的 Windows 桌面版。',
    cloudTitle: 'GitHub 云端一键构建 Windows .exe',
    cloudDesc: '自动在 GitHub Actions 云端打包最新桌面端并推送发布到本服务器',
    cloudBtn: '一键云端打包 Windows 版',
    cloudDispatchedNotice: (ver, code) => `已触发 Windows 云端打包 v${ver} (Build ${code})，构建完成后将自动发布上线。`,
  },
  macos: {
    key: 'macos',
    tabLabel: 'macOS (.dmg / .zip)',
    eyebrow: 'macOS 桌面客户端 (.dmg / .zip) 发布管理',
    subtitle: '上传 Universal / Apple Silicon / Intel 版 .dmg 或触发 GitHub macOS 云端构建，首页下载入口将实时同步',
    endpoint: '/admin/app-releases/desktop/macos',
    cloudBuildEndpoint: '/admin/app-releases/desktop/macos/cloud-build',
    cloudRunsEndpoint: '/admin/app-releases/desktop/macos/cloud-build/runs?limit=5',
    defaultWorkflow: 'desktop-macos-release.yml',
    emptyPill: '尚未发布 macOS 包',
    currentTitle: '当前线上 macOS 版本',
    hostedOptionLabel: '上传 .dmg / .zip 到本站托管',
    fileFieldLabel: (maxBytes) => `选择 macOS .dmg / .zip 文件（上限 ${formatFileSize(maxBytes) || '250 MB'}）`,
    fileAccept: '.dmg,.zip',
    fileFormField: 'dmg',
    missingFileMsg: '请选择 .dmg 或 .zip 格式的 macOS 安装包文件。',
    urlLabel: '外部 .dmg / .zip 下载链接',
    urlPlaceholder: 'https://example.com/DreaminaStudio-v1.1.0-macos-universal.dmg',
    missingUrlMsg: '请填写外部 macOS 安装包下载地址。',
    submitLabel: '发布 macOS 桌面版',
    publishVerb: '发布 macOS 桌面端',
    publishedNotice: (ver, code) => `已发布 macOS 桌面版 v${ver} (Build ${code})，首页 macOS 下载入口与客户端更新已同步。`,
    withdrawnNotice: '已下架当前后台托管的 macOS 桌面版。',
    cloudTitle: 'GitHub 云端一键构建 macOS Universal .dmg',
    cloudDesc: '自动在 GitHub Actions macOS Runner 云端编译 Apple Silicon + Intel 通用版并推送上线',
    cloudBtn: '一键云端打包 macOS 版',
    cloudDispatchedNotice: (ver, code) => `已触发 macOS 云端打包 v${ver} (Build ${code})，构建完成后将自动发布上线。`,
  },
};

function createEmptyPlatformState(defaultWorkflow) {
  return {
    current: null,
    history: [],
    maxUploadBytes: DEFAULT_MAX_BYTES,
    cloudBuild: {
      configured: false,
      repo: 'Bruce082608/DreaminaStudio',
      workflow: defaultWorkflow,
      hasUploadToken: false,
    },
  };
}

export default function AdminDesktopReleaseCard({ token }) {
  const formId = useId();
  const fileRef = useRef(null);
  const [platform, setPlatform] = useState('windows');
  const [states, setStates] = useState(() => ({
    windows: createEmptyPlatformState(PLATFORM_SPECS.windows.defaultWorkflow),
    macos: createEmptyPlatformState(PLATFORM_SPECS.macos.defaultWorkflow),
  }));
  const [runsByPlatform, setRunsByPlatform] = useState({ windows: [], macos: [] });

  const [versionName, setVersionName] = useState('1.1.0');
  const [versionCode, setVersionCode] = useState('2');
  const [minSupportedVersionCode, setMinSupportedVersionCode] = useState('0');
  const [macArch, setMacArch] = useState('universal');
  const [forceUpdate, setForceUpdate] = useState(false);
  const [releaseNotes, setReleaseNotes] = useState('');
  const [externalUrl, setExternalUrl] = useState('');
  const [sourceMode, setSourceMode] = useState('hosted');
  const [file, setFile] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [copied, setCopied] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const [cloudVersionName, setCloudVersionName] = useState('1.1.0');
  const [cloudVersionCode, setCloudVersionCode] = useState('');
  const [cloudNotes, setCloudNotes] = useState('');
  const [cloudForceUpdate, setCloudForceUpdate] = useState(false);
  const [cloudDispatching, setCloudDispatching] = useState(false);
  const [cloudRunsLoading, setCloudRunsLoading] = useState(false);
  const [cloudMessage, setCloudMessage] = useState('');
  const [cloudError, setCloudError] = useState('');

  const spec = PLATFORM_SPECS[platform];
  const state = states[platform];
  const cloudRuns = runsByPlatform[platform] || [];

  const loadCloudRuns = useCallback(async (targetPlatform = platform) => {
    const targetSpec = PLATFORM_SPECS[targetPlatform];
    setCloudRunsLoading(true);
    try {
      const data = await apiRequest(targetSpec.cloudRunsEndpoint, { authToken: token });
      setRunsByPlatform((prev) => ({
        ...prev,
        [targetPlatform]: Array.isArray(data?.runs) ? data.runs : [],
      }));
    } catch {
      // Non-fatal.
    } finally {
      setCloudRunsLoading(false);
    }
  }, [platform, token]);

  useEffect(() => {
    let cancelled = false;
    (['windows', 'macos']).forEach((platKey) => {
      const targetSpec = PLATFORM_SPECS[platKey];
      apiRequest(targetSpec.endpoint, { authToken: token })
        .then((data) => {
          if (cancelled) return;
          setStates((prev) => ({
            ...prev,
            [platKey]: {
              current: data?.current || null,
              history: Array.isArray(data?.history) ? data.history : [],
              maxUploadBytes: Number(data?.maxUploadBytes) || DEFAULT_MAX_BYTES,
              cloudBuild: data?.cloudBuild || createEmptyPlatformState(targetSpec.defaultWorkflow).cloudBuild,
            },
          }));
          if (platKey === 'windows' && data?.current?.versionCode) {
            const nextCode = String(Number(data.current.versionCode) + 1);
            setVersionCode(nextCode);
            setCloudVersionCode(nextCode);
          }
          if (data?.cloudBuild?.configured) {
            apiRequest(targetSpec.cloudRunsEndpoint, { authToken: token })
              .then((runData) => {
                if (!cancelled && Array.isArray(runData?.runs)) {
                  setRunsByPlatform((prev) => ({ ...prev, [platKey]: runData.runs }));
                }
              })
              .catch(() => {});
          }
        })
        .catch(() => {
          // Non-fatal if desktop release API not yet enabled on backend.
        });
    });
    return () => {
      cancelled = true;
    };
  }, [token]);

  function handleSwitchPlatform(nextPlatform) {
    if (nextPlatform === platform) return;
    setPlatform(nextPlatform);
    setFile(null);
    if (fileRef.current) fileRef.current.value = '';
    setMessage('');
    setError('');
    setCloudMessage('');
    setCloudError('');
    setCopied(false);
    const nextCurrent = states[nextPlatform]?.current;
    if (nextCurrent?.versionCode) {
      const nextCode = String(Number(nextCurrent.versionCode) + 1);
      setVersionCode(nextCode);
      setCloudVersionCode(nextCode);
    }
  }

  async function handleTriggerCloudBuild(event) {
    event.preventDefault();
    if (cloudDispatching) return;
    setCloudMessage('');
    setCloudError('');
    const name = cloudVersionName.trim();
    if (!name) {
      setCloudError('请填写要构建的版本名称（例如 1.2.0）。');
      return;
    }
    const parsedCode = cloudVersionCode.trim() ? Number.parseInt(cloudVersionCode, 10) : undefined;
    if (parsedCode !== undefined && (!Number.isInteger(parsedCode) || parsedCode < 1)) {
      setCloudError('内部版本号必须是正整数。');
      return;
    }
    setCloudDispatching(true);
    try {
      const res = await apiRequest(spec.cloudBuildEndpoint, {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({
          versionName: name,
          versionCode: parsedCode,
          forceUpdate: cloudForceUpdate,
          releaseNotes: cloudNotes.trim(),
        }),
      });
      setCloudMessage(spec.cloudDispatchedNotice(res.versionName, res.versionCode));
      setCloudNotes('');
      window.setTimeout(() => void loadCloudRuns(platform), 3000);
    } catch (cause) {
      setCloudError(cause?.message || '触发 GitHub 云端打包失败。');
    } finally {
      setCloudDispatching(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;
    setMessage('');
    setError('');
    if (!versionName.trim()) {
      setError('请填写版本名称（例如 1.1.0）。');
      return;
    }
    const parsedCode = Number.parseInt(versionCode, 10);
    if (!Number.isInteger(parsedCode) || parsedCode < 1) {
      setError('内部版本号必须是正整数。');
      return;
    }
    const parsedMinCode = Number.parseInt(minSupportedVersionCode || '0', 10);
    if (!Number.isInteger(parsedMinCode) || parsedMinCode < 0 || parsedMinCode > parsedCode) {
      setError('最低兼容版本号必须在 0 到当前版本号之间。');
      return;
    }
    const canReuse = sourceMode === 'hosted' && !file && state.current?.sourceType === 'hosted' && !state.current?.fileMissing;
    if (sourceMode === 'hosted' && !file && !canReuse) {
      setError(spec.missingFileMsg);
      return;
    }
    if (sourceMode === 'external' && !externalUrl.trim()) {
      setError(spec.missingUrlMsg);
      return;
    }

    const body = new FormData();
    body.append('versionName', versionName.trim());
    body.append('versionCode', String(parsedCode));
    body.append('minSupportedVersionCode', String(parsedMinCode));
    body.append('forceUpdate', forceUpdate ? 'true' : 'false');
    body.append('releaseNotes', releaseNotes.trim());
    if (platform === 'macos') {
      body.append('arch', macArch);
    }
    if (sourceMode === 'hosted' && file) {
      body.append(spec.fileFormField, file);
    } else if (sourceMode === 'external') {
      body.append('externalUrl', externalUrl.trim());
    }

    setSubmitting(true);
    try {
      const updated = await apiRequest(spec.endpoint, {
        method: 'POST',
        authToken: token,
        body,
        requestPolicy: { requestLabel: spec.publishVerb, timeoutMs: 300000, maxRetries: 0 },
      });
      setStates((prev) => ({
        ...prev,
        [platform]: {
          ...prev[platform],
          current: updated?.current || null,
          history: Array.isArray(updated?.history) ? updated.history : [],
          maxUploadBytes: Number(updated?.maxUploadBytes) || DEFAULT_MAX_BYTES,
          cloudBuild: updated?.cloudBuild || prev[platform].cloudBuild,
        },
      }));
      setFile(null);
      if (fileRef.current) fileRef.current.value = '';
      setMessage(spec.publishedNotice(versionName.trim(), parsedCode));
    } catch (cause) {
      setError(cause?.message || '发布桌面端失败');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleWithdraw() {
    if (withdrawing) return;
    setWithdrawing(true);
    setMessage('');
    setError('');
    try {
      const updated = await apiRequest(spec.endpoint, {
        method: 'DELETE',
        authToken: token,
      });
      setStates((prev) => ({
        ...prev,
        [platform]: { ...prev[platform], current: updated?.current || null },
      }));
      setMessage(spec.withdrawnNotice);
    } catch (cause) {
      setError(cause?.message || '下架失败');
    } finally {
      setWithdrawing(false);
    }
  }

  const current = state.current;
  const fullUrl = current ? buildFullUrl(current.downloadUrl) : '';
  const cloudBuild = state.cloudBuild || {};
  const PlatformIcon = platform === 'macos' ? AppleBrandIcon : Monitor;
  const workflowUrl = cloudBuild.repo
    ? `https://github.com/${cloudBuild.repo}/actions/workflows/${cloudBuild.workflow || spec.defaultWorkflow}`
    : '';

  return (
    <article className="admin-release-card">
      <div className="admin-release-card-head">
        <div className="admin-release-ota-title">
          <span className="admin-release-eyebrow">
            <PlatformIcon size={15} />
            {spec.eyebrow}
          </span>
          <small>{spec.subtitle}</small>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
          <div className="admin-release-mode-switch" role="tablist" aria-label="桌面端平台选择">
            <button
              type="button"
              role="tab"
              aria-selected={platform === 'windows'}
              className={platform === 'windows' ? 'is-active' : ''}
              onClick={() => handleSwitchPlatform('windows')}
            >
              Windows (.exe)
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={platform === 'macos'}
              className={platform === 'macos' ? 'is-active' : ''}
              onClick={() => handleSwitchPlatform('macos')}
            >
              macOS (.dmg)
            </button>
          </div>
          <span className={`admin-release-pill${current ? ' is-synced' : ' is-idle'}`}>
            {current ? `v${current.versionName} (Build ${current.versionCode})` : spec.emptyPill}
          </span>
        </div>
      </div>

      {current ? (
        <div className="admin-release-ota-metrics">
          <div className="admin-release-metric-box">
            <span>{spec.currentTitle}</span>
            <strong>
              v{current.versionName}
              {current.arch ? ` (${current.arch})` : ''}
              {' · '}
              {formatFileSize(current.fileSize) || '外部直链'}
            </strong>
            <small>发布时间：{formatReleaseDate(current.publishedAt) || '—'} · {current.fileName}</small>
          </div>
          <div className="admin-release-metric-box" style={{ display: 'flex', flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {fullUrl ? (
              <>
                <a className="admin-release-copy-btn" href={fullUrl} download={current.fileName}>
                  <Download size={13} />
                  下载测试
                </a>
                <button
                  type="button"
                  className="admin-release-copy-btn"
                  onClick={() => {
                    void navigator.clipboard.writeText(fullUrl).then(() => {
                      setCopied(true);
                      window.setTimeout(() => setCopied(false), 1800);
                    });
                  }}
                >
                  {copied ? <Check size={13} /> : <Copy size={13} />}
                  {copied ? '已复制' : '复制直链'}
                </button>
              </>
            ) : null}
            <button
              type="button"
              className="admin-release-danger-btn"
              disabled={withdrawing}
              onClick={() => void handleWithdraw()}
            >
              <Trash2 size={13} />
              下架
            </button>
          </div>
        </div>
      ) : null}

      <form className="admin-release-form" onSubmit={(event) => void handleSubmit(event)}>
        <div className="admin-release-field-grid">
          <label className="admin-release-field" htmlFor={`${formId}-ver`}>
            <span>版本名称</span>
            <input
              id={`${formId}-ver`}
              type="text"
              value={versionName}
              onChange={(e) => setVersionName(e.target.value)}
              placeholder="1.1.0"
              required
            />
          </label>
          <label className="admin-release-field" htmlFor={`${formId}-code`}>
            <span>内部版本号</span>
            <input
              id={`${formId}-code`}
              type="number"
              min={1}
              value={versionCode}
              onChange={(e) => setVersionCode(e.target.value)}
              required
            />
          </label>
          <label className="admin-release-field" htmlFor={`${formId}-mode`}>
            <span>分发方式</span>
            <select id={`${formId}-mode`} value={sourceMode} onChange={(e) => setSourceMode(e.target.value)}>
              <option value="hosted">{spec.hostedOptionLabel}</option>
              <option value="external">外部直链（GitHub Releases / OSS）</option>
            </select>
          </label>
          {sourceMode === 'hosted' ? (
            <label className="admin-release-field" htmlFor={`${formId}-file`}>
              <span>{spec.fileFieldLabel(state.maxUploadBytes)}</span>
              <input
                ref={fileRef}
                id={`${formId}-file`}
                type="file"
                accept={spec.fileAccept}
                onChange={(e) => setFile(e.target.files?.[0] || null)}
              />
            </label>
          ) : (
            <label className="admin-release-field" htmlFor={`${formId}-url`}>
              <span>{spec.urlLabel}</span>
              <input
                id={`${formId}-url`}
                type="url"
                value={externalUrl}
                onChange={(e) => setExternalUrl(e.target.value)}
                placeholder={spec.urlPlaceholder}
              />
            </label>
          )}
          {platform === 'macos' ? (
            <label className="admin-release-field" htmlFor={`${formId}-arch`}>
              <span>macOS 芯片架构</span>
              <select id={`${formId}-arch`} value={macArch} onChange={(e) => setMacArch(e.target.value)}>
                <option value="universal">Universal（Apple Silicon + Intel 通用版）</option>
                <option value="arm64">arm64（仅 Apple Silicon M 系列）</option>
                <option value="x64">x64（仅 Intel Mac）</option>
              </select>
            </label>
          ) : null}
          <label className="admin-release-field" htmlFor={`${formId}-mincode`}>
            <span>最低兼容版本号（低于此版本强制升级）</span>
            <input
              id={`${formId}-mincode`}
              type="number"
              min={0}
              value={minSupportedVersionCode}
              onChange={(e) => setMinSupportedVersionCode(e.target.value)}
            />
          </label>
          <label className="admin-release-field is-full" htmlFor={`${formId}-notes`}>
            <span>更新说明（展示在首页下载弹窗与桌面端更新提示中）</span>
            <input
              id={`${formId}-notes`}
              type="text"
              value={releaseNotes}
              onChange={(e) => setReleaseNotes(e.target.value)}
              placeholder="例如：支持自动获取更新与静默热更新"
            />
          </label>
        </div>

        <label className="admin-release-inline-check" htmlFor={`${formId}-force`} style={{ marginTop: 8 }}>
          <input
            checked={forceUpdate}
            id={`${formId}-force`}
            onChange={(e) => setForceUpdate(e.target.checked)}
            type="checkbox"
          />
          <span>强制所有旧版本桌面端升级到此版本</span>
        </label>

        {message ? <p className="agent-message" role="status">{message}</p> : null}
        {error ? <p className="agent-message error" role="alert">{error}</p> : null}

        <div className="admin-release-submit-row">
          <button type="submit" className="primary-button" disabled={submitting}>
            {submitting ? <Loader2 size={15} className="spin" /> : <Upload size={15} />}
            <span>{submitting ? '正在上传发布…' : spec.submitLabel}</span>
          </button>
        </div>
      </form>

      <div style={{ marginTop: 18, paddingTop: 16, borderTop: '1px solid var(--studio-line)' }}>
        <div className="admin-release-card-head" style={{ marginBottom: 10 }}>
          <div className="admin-release-ota-title">
            <span className="admin-release-eyebrow">
              <CloudUpload size={15} />
              {spec.cloudTitle}
            </span>
            <small>{spec.cloudDesc}</small>
          </div>
          <span className={`admin-release-pill${cloudBuild.configured ? ' is-synced' : ' is-idle'}`}>
            {cloudBuild.configured ? '云端打包已就绪' : '待配置 GitHub 令牌'}
          </span>
        </div>

        {cloudBuild.configured ? (
          <>
            <form className="admin-release-form" onSubmit={(event) => void handleTriggerCloudBuild(event)}>
              <div className="admin-release-field-grid">
                <label className="admin-release-field" htmlFor={`${formId}-cloud-ver`}>
                  <span>新版名称</span>
                  <input
                    id={`${formId}-cloud-ver`}
                    maxLength={40}
                    onChange={(e) => setCloudVersionName(e.target.value)}
                    placeholder="例如 1.2.0"
                    required
                    type="text"
                    value={cloudVersionName}
                  />
                </label>
                <label className="admin-release-field" htmlFor={`${formId}-cloud-code`}>
                  <span>内部版本号（留空自动递增）</span>
                  <input
                    id={`${formId}-cloud-code`}
                    min={1}
                    onChange={(e) => setCloudVersionCode(e.target.value)}
                    placeholder="自动 +1"
                    type="number"
                    value={cloudVersionCode}
                  />
                </label>
                <label className="admin-release-field is-full" htmlFor={`${formId}-cloud-notes`}>
                  <span>更新日志</span>
                  <input
                    id={`${formId}-cloud-notes`}
                    maxLength={500}
                    onChange={(e) => setCloudNotes(e.target.value)}
                    placeholder="例如：新增桌面端自动更新与系统原生体验优化"
                    type="text"
                    value={cloudNotes}
                  />
                </label>
              </div>
              <div className="admin-release-ota-bar">
                <label className="admin-release-inline-check" htmlFor={`${formId}-cloud-force`}>
                  <input
                    checked={cloudForceUpdate}
                    id={`${formId}-cloud-force`}
                    onChange={(e) => setCloudForceUpdate(e.target.checked)}
                    type="checkbox"
                  />
                  <span>设为强制升级</span>
                </label>
                <div className="admin-release-ota-actions">
                  <button
                    className="secondary-link-button"
                    disabled={cloudRunsLoading}
                    onClick={() => void loadCloudRuns(platform)}
                    type="button"
                  >
                    {cloudRunsLoading ? <Loader2 className="spin" size={14} /> : <RefreshCw size={14} />}
                    刷新构建进度
                  </button>
                  <button className="primary-button" disabled={cloudDispatching} type="submit">
                    {cloudDispatching ? <Loader2 className="spin" size={15} /> : <CloudUpload size={15} />}
                    {cloudDispatching ? '正在触发…' : spec.cloudBtn}
                  </button>
                </div>
              </div>
            </form>
            {cloudMessage ? <p className="agent-message" role="status">{cloudMessage}</p> : null}
            {cloudError ? <p className="agent-message error" role="alert">{cloudError}</p> : null}
            {cloudRuns.length > 0 ? (
              <div className="admin-release-cloud-runs">
                {cloudRuns.map((run) => {
                  const st = cloudRunStatusLabel(run);
                  return (
                    <a
                      className="admin-release-cloud-run"
                      href={run.htmlUrl}
                      key={run.id}
                      rel="noopener noreferrer"
                      target="_blank"
                    >
                      <strong>#{run.runNumber} {run.displayTitle}</strong>
                      <span className={`admin-release-run-badge is-${st.tone}`}>{st.label}</span>
                      <small>{run.headSha}</small>
                      <ExternalLink size={13} />
                    </a>
                  );
                })}
              </div>
            ) : null}
          </>
        ) : (
          <div className="admin-release-cloud-setup">
            <p>
              工作流 <code>.github/workflows/{spec.defaultWorkflow}</code> 已就绪。如需在后台一键触发云端自动打包并上架：
            </p>
            <ol>
              <li>在 GitHub 仓库 Settings → Secrets 添加上传令牌 <code>DREAMINA_RELEASE_UPLOAD_TOKEN</code>。</li>
              <li>在服务器 <code>backend/.env</code> 添加 <code>DREAMINA_GITHUB_TOKEN</code>（具备 Actions 写入权限的 PAT）即可在此一键触发。</li>
            </ol>
            {workflowUrl ? (
              <a
                className="admin-release-copy-btn"
                href={workflowUrl}
                rel="noopener noreferrer"
                target="_blank"
              >
                <ExternalLink size={14} />
                打开 GitHub Actions 工作流
              </a>
            ) : null}
          </div>
        )}
      </div>
    </article>
  );
}
