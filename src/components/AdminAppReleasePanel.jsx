import { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CloudUpload,
  Copy,
  Download,
  ExternalLink,
  History,
  Link2,
  Loader2,
  RefreshCw,
  Rocket,
  RotateCcw,
  ShieldCheck,
  Smartphone,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatFileSize, formatReleaseDate } from '../utils/appUpdater';
import AdminDesktopReleaseCard from './AdminDesktopReleaseCard';
import '../styles/admin-app-release.css';

function buildFullDownloadUrl(downloadUrl) {
  const raw = String(downloadUrl || '').trim();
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

export default function AdminAppReleasePanel({ auth }) {
  const token = auth?.token || '';
  const formId = useId();
  const fileInputRef = useRef(null);

  const [loading, setLoading] = useState(true);
  const [releaseState, setReleaseState] = useState({
    current: null,
    history: [],
    maxUploadBytes: 150 * 1024 * 1024,
    otaCurrent: null,
    otaHistory: [],
    webDist: null,
    cloudBuild: { configured: false, repo: 'Bruce082608/DreaminaStudio', workflow: 'android-release.yml', hasUploadToken: false },
  });
  const [loadError, setLoadError] = useState('');

  // Track A: One-click OTA hot-update state
  const [otaLabel, setOtaLabel] = useState('');
  const [otaNotes, setOtaNotes] = useState('');
  const [otaForceReload, setOtaForceReload] = useState(false);
  const [otaPublishing, setOtaPublishing] = useState(false);
  const [otaRollingBack, setOtaRollingBack] = useState(0);
  const [otaWithdrawing, setOtaWithdrawing] = useState(false);
  const [confirmWithdrawOta, setConfirmWithdrawOta] = useState(false);
  const [otaMessage, setOtaMessage] = useState('');
  const [otaError, setOtaError] = useState('');

  // Track B: GitHub Cloud APK build state
  const [cloudVersionName, setCloudVersionName] = useState('');
  const [cloudVersionCode, setCloudVersionCode] = useState('');
  const [cloudNotes, setCloudNotes] = useState('');
  const [cloudForceUpdate, setCloudForceUpdate] = useState(false);
  const [cloudDispatching, setCloudDispatching] = useState(false);
  const [cloudRuns, setCloudRuns] = useState([]);
  const [cloudRunsLoading, setCloudRunsLoading] = useState(false);
  const [cloudMessage, setCloudMessage] = useState('');
  const [cloudError, setCloudError] = useState('');

  // Manual APK upload / external URL fallback state
  const [sourceMode, setSourceMode] = useState('hosted');
  const [versionName, setVersionName] = useState('');
  const [versionCode, setVersionCode] = useState('');
  const [minSupportedVersionCode, setMinSupportedVersionCode] = useState('0');
  const [forceUpdate, setForceUpdate] = useState(false);
  const [releaseNotes, setReleaseNotes] = useState('');
  const [externalUrl, setExternalUrl] = useState('');
  const [externalSha256, setExternalSha256] = useState('');
  const [externalFileSize, setExternalFileSize] = useState('');
  const [selectedFile, setSelectedFile] = useState(null);

  const [submitting, setSubmitting] = useState(false);
  const [withdrawing, setWithdrawing] = useState(false);
  const [confirmWithdraw, setConfirmWithdraw] = useState(false);
  const [actionMessage, setActionMessage] = useState('');
  const [actionError, setActionError] = useState('');
  const [copiedKey, setCopiedKey] = useState('');

  const initializedDefaultsRef = useRef(false);

  const applyLoadedState = useCallback((data) => {
    const normalized = {
      current: data?.current || null,
      history: Array.isArray(data?.history) ? data.history : [],
      maxUploadBytes: Number(data?.maxUploadBytes) || 150 * 1024 * 1024,
      otaCurrent: data?.otaCurrent || null,
      otaHistory: Array.isArray(data?.otaHistory) ? data.otaHistory : [],
      webDist: data?.webDist || null,
      cloudBuild: data?.cloudBuild || {
        configured: false,
        repo: 'Bruce082608/DreaminaStudio',
        workflow: 'android-release.yml',
        hasUploadToken: false,
      },
    };
    setReleaseState(normalized);
    if (!initializedDefaultsRef.current) {
      initializedDefaultsRef.current = true;
      const nextCode = normalized.current?.versionCode ? Number(normalized.current.versionCode) + 1 : 2;
      setVersionCode(String(nextCode));
      setCloudVersionCode(String(nextCode));
      if (!normalized.current?.versionName) {
        setVersionName('1.1.0');
        setCloudVersionName('1.1.0');
      } else {
        const parts = String(normalized.current.versionName).split('.');
        const lastNum = Number.parseInt(parts[parts.length - 1], 10);
        const suggestedName = Number.isInteger(lastNum)
          ? [...parts.slice(0, -1), String(lastNum + 1)].join('.')
          : `${normalized.current.versionName}.1`;
        setCloudVersionName(suggestedName);
      }
    }
  }, []);

  const loadCloudRuns = useCallback(async () => {
    setCloudRunsLoading(true);
    try {
      const data = await apiRequest('/admin/app-releases/android/cloud-build/runs?limit=5', { authToken: token });
      setCloudRuns(Array.isArray(data?.runs) ? data.runs : []);
    } catch {
      // Non-fatal: cloud run list can be retried manually.
    } finally {
      setCloudRunsLoading(false);
    }
  }, [token]);

  const loadReleaseState = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const data = await apiRequest('/admin/app-releases/android', { authToken: token });
      applyLoadedState(data);
      if (data?.cloudBuild?.configured) {
        void loadCloudRuns();
      }
    } catch (cause) {
      setLoadError(cause?.message || '无法读取 Android 客户端版本配置。');
    } finally {
      setLoading(false);
    }
  }, [applyLoadedState, loadCloudRuns, token]);

  useEffect(() => {
    let cancelled = false;
    apiRequest('/admin/app-releases/android', { authToken: token })
      .then((data) => {
        if (cancelled) return;
        setLoadError('');
        applyLoadedState(data);
        if (data?.cloudBuild?.configured) {
          apiRequest('/admin/app-releases/android/cloud-build/runs?limit=5', { authToken: token })
            .then((runData) => {
              if (!cancelled && Array.isArray(runData?.runs)) setCloudRuns(runData.runs);
            })
            .catch(() => {});
        }
      })
      .catch((cause) => {
        if (cancelled) return;
        setLoadError(cause?.message || '无法读取 Android 客户端版本配置。');
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [applyLoadedState, token]);

  async function handlePublishOtaLive(event) {
    event?.preventDefault?.();
    if (otaPublishing) return;
    setOtaPublishing(true);
    setOtaMessage('');
    setOtaError('');
    setConfirmWithdrawOta(false);
    try {
      const updated = await apiRequest('/admin/app-releases/android/ota/publish-live', {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({
          label: otaLabel.trim(),
          releaseNotes: otaNotes.trim(),
          forceReload: otaForceReload,
          minNativeVersionCode: 2,
        }),
      });
      applyLoadedState(updated);
      const published = updated?.otaCurrent;
      setOtaLabel('');
      setOtaNotes('');
      setOtaMessage(
        `已推送热更新 ${published?.label || `#${published?.bundleVersion || ''}`}（${formatFileSize(published?.fileSize) || ''}），所有 v1.1.0+ 客户端将在打开或切回前台时自动静默下载并提示刷新！`,
      );
    } catch (cause) {
      setOtaError(cause?.message || '推送热更新失败，请确认服务器已部署最新前端目录。');
    } finally {
      setOtaPublishing(false);
    }
  }

  async function handleRollbackOta(bundleVersion) {
    if (otaRollingBack || !bundleVersion) return;
    setOtaRollingBack(bundleVersion);
    setOtaMessage('');
    setOtaError('');
    try {
      const updated = await apiRequest('/admin/app-releases/android/ota/rollback', {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({ bundleVersion }),
      });
      applyLoadedState(updated);
      setOtaMessage(`已将所有客户端热更新回滚至历史版本 #${bundleVersion}（新编号 #${updated?.otaCurrent?.bundleVersion}）。`);
    } catch (cause) {
      setOtaError(cause?.message || '回滚热更新失败。');
    } finally {
      setOtaRollingBack(0);
    }
  }

  async function handleWithdrawOta() {
    if (otaWithdrawing) return;
    if (!confirmWithdrawOta) {
      setConfirmWithdrawOta(true);
      return;
    }
    setOtaWithdrawing(true);
    setOtaMessage('');
    setOtaError('');
    try {
      const updated = await apiRequest('/admin/app-releases/android/ota', {
        method: 'DELETE',
        authToken: token,
      });
      applyLoadedState(updated);
      setConfirmWithdrawOta(false);
      setOtaMessage('已暂停热更新推送，新安装的客户端将直接使用 APK 内置版本。');
    } catch (cause) {
      setOtaError(cause?.message || '撤回热更新失败。');
    } finally {
      setOtaWithdrawing(false);
    }
  }

  async function handleTriggerCloudBuild(event) {
    event.preventDefault();
    if (cloudDispatching) return;
    setCloudMessage('');
    setCloudError('');
    const name = cloudVersionName.trim();
    if (!name) {
      setCloudError('请填写要打包的版本名称（例如 1.2.0）。');
      return;
    }
    const parsedCode = cloudVersionCode.trim() ? Number.parseInt(cloudVersionCode, 10) : undefined;
    if (parsedCode !== undefined && (!Number.isInteger(parsedCode) || parsedCode < 1)) {
      setCloudError('内部版本号必须是正整数。');
      return;
    }
    setCloudDispatching(true);
    try {
      const res = await apiRequest('/admin/app-releases/android/cloud-build', {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({
          versionName: name,
          versionCode: parsedCode,
          forceUpdate: cloudForceUpdate,
          releaseNotes: cloudNotes.trim(),
        }),
      });
      setCloudMessage(`已触发云端打包 v${res.versionName} (Build ${res.versionCode})，约 2–3 分钟后将自动签名并发布上线。`);
      setCloudNotes('');
      window.setTimeout(() => void loadCloudRuns(), 3000);
    } catch (cause) {
      setCloudError(cause?.message || '触发 GitHub 云端构建失败。');
    } finally {
      setCloudDispatching(false);
    }
  }

  function fillFormFromCurrent() {
    const current = releaseState.current;
    if (!current) return;
    setSourceMode(current.sourceType === 'external' ? 'external' : 'hosted');
    setVersionName(String(current.versionName || ''));
    setVersionCode(String(current.versionCode || ''));
    setMinSupportedVersionCode(String(current.minSupportedVersionCode || 0));
    setForceUpdate(Boolean(current.forceUpdate));
    setReleaseNotes(String(current.releaseNotes || ''));
    setExternalUrl(current.sourceType === 'external' ? String(current.downloadUrl || '') : '');
    setExternalSha256(current.sourceType === 'external' ? String(current.sha256 || '') : '');
    setExternalFileSize(current.sourceType === 'external' && current.fileSize ? String(current.fileSize) : '');
    setSelectedFile(null);
    if (fileInputRef.current) fileInputRef.current.value = '';
    setActionMessage('已将当前线上版本信息载入表单，可直接修改说明或强制更新策略并保存。');
    setActionError('');
  }

  function handleFileChange(event) {
    const file = event.target.files?.[0] || null;
    setActionError('');
    if (!file) {
      setSelectedFile(null);
      return;
    }
    if (!file.name.toLowerCase().endsWith('.apk')) {
      setSelectedFile(null);
      event.target.value = '';
      setActionError('请选择 .apk 格式的 Android 安装包文件。');
      return;
    }
    if (file.size > releaseState.maxUploadBytes) {
      setSelectedFile(null);
      event.target.value = '';
      setActionError(`APK 文件大小超过 ${formatFileSize(releaseState.maxUploadBytes)} 上限，请精简包体或改用外部下载链接。`);
      return;
    }
    setSelectedFile(file);
  }

  async function handleCopyText(key, text) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      window.setTimeout(() => {
        setCopiedKey((current) => (current === key ? '' : current));
      }, 2000);
    } catch {
      setActionError('浏览器未授予剪贴板权限，请手动选择复制。');
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    if (submitting) return;
    setActionMessage('');
    setActionError('');

    const trimmedName = versionName.trim();
    const parsedCode = Number.parseInt(versionCode, 10);
    const parsedMinCode = Number.parseInt(minSupportedVersionCode || '0', 10);

    if (!trimmedName) {
      setActionError('请填写版本名称（例如 1.1.0）。');
      return;
    }
    if (!Number.isInteger(parsedCode) || parsedCode < 1) {
      setActionError('版本号（versionCode）必须是大于 0 的整数，且应高于旧版本。');
      return;
    }
    if (!Number.isInteger(parsedMinCode) || parsedMinCode < 0 || parsedMinCode > parsedCode) {
      setActionError('最低兼容版本号必须在 0 到当前版本号之间。');
      return;
    }

    const canReuseHostedApk = Boolean(
      sourceMode === 'hosted'
      && !selectedFile
      && releaseState.current?.sourceType === 'hosted'
      && !releaseState.current?.fileMissing,
    );

    if (sourceMode === 'hosted' && !selectedFile && !canReuseHostedApk) {
      setActionError('请先选择要上传的 APK 安装包文件。');
      return;
    }
    if (sourceMode === 'external' && !externalUrl.trim()) {
      setActionError('请填写完整的外部 APK 下载链接（https://...）。');
      return;
    }

    const formData = new FormData();
    formData.append('versionName', trimmedName);
    formData.append('versionCode', String(parsedCode));
    formData.append('minSupportedVersionCode', String(parsedMinCode));
    formData.append('forceUpdate', forceUpdate ? 'true' : 'false');
    formData.append('releaseNotes', releaseNotes.trim());

    if (sourceMode === 'hosted' && selectedFile) {
      formData.append('apk', selectedFile);
    } else if (sourceMode === 'external') {
      formData.append('externalUrl', externalUrl.trim());
      if (externalSha256.trim()) formData.append('sha256', externalSha256.trim());
      if (externalFileSize.trim()) formData.append('fileSize', externalFileSize.trim());
    }

    setSubmitting(true);
    try {
      const updated = await apiRequest('/admin/app-releases/android', {
        method: 'POST',
        authToken: token,
        body: formData,
        requestPolicy: {
          requestLabel: '发布 Android 客户端版本',
          timeoutMs: 300000,
          maxRetries: 0,
        },
      });
      applyLoadedState(updated);
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      setConfirmWithdraw(false);
      setActionMessage(`已发布 Android v${trimmedName} (Build ${parsedCode})，客户端下次检查即可获取更新。`);
    } catch (cause) {
      setActionError(cause?.message || '发布 Android 版本失败，请检查表单内容后重试。');
    } finally {
      setSubmitting(false);
    }
  }

  async function handleWithdraw() {
    if (withdrawing) return;
    if (!confirmWithdraw) {
      setConfirmWithdraw(true);
      return;
    }
    setWithdrawing(true);
    setActionMessage('');
    setActionError('');
    try {
      const updated = await apiRequest('/admin/app-releases/android', {
        method: 'DELETE',
        authToken: token,
      });
      applyLoadedState(updated);
      setConfirmWithdraw(false);
      setActionMessage('已下架当前 Android 更新推送，客户端暂不会收到升级提示。');
    } catch (cause) {
      setActionError(cause?.message || '下架版本失败，请重试。');
    } finally {
      setWithdrawing(false);
    }
  }

  const current = releaseState.current;
  const otaCurrent = releaseState.otaCurrent;
  const webDist = releaseState.webDist;
  const cloudBuild = releaseState.cloudBuild || {};
  const currentDownloadUrl = current ? buildFullDownloadUrl(current.downloadUrl) : '';
  const maxUploadLabel = formatFileSize(releaseState.maxUploadBytes) || '150 MB';
  const canReuseHosted = Boolean(
    sourceMode === 'hosted'
    && !selectedFile
    && current?.sourceType === 'hosted'
    && !current?.fileMissing,
  );
  const actionsWorkflowUrl = cloudBuild.repo
    ? `https://github.com/${cloudBuild.repo}/actions/workflows/${cloudBuild.workflow || 'android-release.yml'}`
    : '';

  return (
    <>
    <section className="admin-release-panel" aria-label="Android 客户端版本发布">
      <div className="admin-section-title admin-release-section-head">
        <div>
          <h2>Android 客户端自动化更新中心</h2>
          <p>日常功能更新点一下即可秒推热更新（无需打 APK）；原生代码变动支持 GitHub 云端自动签名打包上架</p>
        </div>
        <button
          className="secondary-link-button"
          disabled={loading}
          onClick={() => void loadReleaseState()}
          type="button"
        >
          {loading ? <Loader2 className="spin" size={15} /> : <RefreshCw size={15} />}
          刷新状态
        </button>
      </div>

      {loadError ? (
        <p className="agent-message error" role="alert">{loadError}</p>
      ) : null}

      {/* Track A: One-Click Instant OTA Hot-Update */}
      <article className="admin-release-card admin-release-ota-hero">
        <div className="admin-release-card-head">
          <div className="admin-release-ota-title">
            <span className="admin-release-eyebrow">
              <Sparkles size={15} />
              一键秒推热更新（OTA · 推荐日常使用）
            </span>
            <small>直接打包服务器当前已上线的前端资源（约 1 MB），手机 App 自动静默预下载并轻提示刷新，免重装、内置崩溃自动回滚</small>
          </div>
          {webDist?.available ? (
            webDist.hasUnpublishedChanges ? (
              <span className="admin-release-pill is-highlight">检测到网站有新改动</span>
            ) : (
              <span className="admin-release-pill is-synced">
                已与线上网站同步{otaCurrent ? ` · #${otaCurrent.bundleVersion}` : ''}
              </span>
            )
          ) : (
            <span className="admin-release-pill is-idle">待挂载网站目录</span>
          )}
        </div>

        <div className="admin-release-ota-metrics">
          <div className="admin-release-metric-box">
            <span>线上网站构建状态</span>
            <strong>
              {webDist?.available
                ? `${webDist.fileCount} 个文件 · ${formatFileSize(webDist.totalBytes) || '—'}`
                : '未检测到 index.html'}
            </strong>
            <small>
              {webDist?.available
                ? `最近部署：${formatReleaseDate(webDist.modifiedAt) || '—'}${webDist.excludedVideoBytes ? `（自动跳过 ${formatFileSize(webDist.excludedVideoBytes)} 静态背景视频）` : ''}`
                : `检查目录：${webDist?.path || '/app/web-dist'}`}
            </small>
          </div>

          <div className="admin-release-metric-box">
            <span>当前推送给 App 的热更版本</span>
            <strong>
              {otaCurrent
                ? `${otaCurrent.label || `热更 #${otaCurrent.bundleVersion}`}（#${otaCurrent.bundleVersion}）`
                : '尚未推送过热更新'}
            </strong>
            <small>
              {otaCurrent
                ? `包体 ${formatFileSize(otaCurrent.fileSize) || '—'} · ${otaCurrent.forceReload ? '强制立即刷新' : '静默预下载 + 轻提示'} · ${formatReleaseDate(otaCurrent.publishedAt)}`
                : '点下方按钮即可将当前线上站点同步推送给所有 v1.1.0+ 客户端'}
            </small>
          </div>
        </div>

        <form className="admin-release-ota-form" onSubmit={(event) => void handlePublishOtaLive(event)}>
          <div className="admin-release-ota-inputs">
            <label className="admin-release-field" htmlFor={`${formId}-ota-notes`}>
              <span>更新摘要（可选，展示在手机刷新轻提示中）</span>
              <input
                id={`${formId}-ota-notes`}
                maxLength={200}
                onChange={(event) => setOtaNotes(event.target.value)}
                placeholder="例如：优化创作台排版与视频预览速度"
                type="text"
                value={otaNotes}
              />
            </label>
            <label className="admin-release-field" htmlFor={`${formId}-ota-label`}>
              <span>版本标签（可选）</span>
              <input
                id={`${formId}-ota-label`}
                maxLength={40}
                onChange={(event) => setOtaLabel(event.target.value)}
                placeholder={`默认：热更 #${(otaCurrent?.bundleVersion || 0) + 1}`}
                type="text"
                value={otaLabel}
              />
            </label>
          </div>

          <div className="admin-release-ota-bar">
            <label className="admin-release-inline-check" htmlFor={`${formId}-ota-force`}>
              <input
                checked={otaForceReload}
                id={`${formId}-ota-force`}
                onChange={(event) => setOtaForceReload(event.target.checked)}
                type="checkbox"
              />
              <span>强制立即刷新（默认关闭：后台静默下好后弹轻提示让用户点刷新）</span>
            </label>

            <div className="admin-release-ota-actions">
              {otaCurrent ? (
                <>
                  <button
                    className={`admin-release-danger-btn${confirmWithdrawOta ? ' is-confirm' : ''}`}
                    disabled={otaWithdrawing}
                    onClick={() => void handleWithdrawOta()}
                    type="button"
                  >
                    {otaWithdrawing ? <Loader2 className="spin" size={14} /> : <Trash2 size={14} />}
                    {otaWithdrawing ? '正在撤回…' : (confirmWithdrawOta ? '确认撤回热更' : '暂停热更')}
                  </button>
                  {confirmWithdrawOta ? (
                    <button
                      className="secondary-link-button"
                      onClick={() => setConfirmWithdrawOta(false)}
                      type="button"
                    >
                      取消
                    </button>
                  ) : null}
                </>
              ) : null}

              <button
                className="primary-button admin-release-ota-push-btn"
                disabled={otaPublishing || !webDist?.available}
                type="submit"
              >
                {otaPublishing ? <Loader2 className="spin" size={16} /> : <Rocket size={16} />}
                {otaPublishing ? '正在打包并推送…' : '一键推送更新到所有 App'}
              </button>
            </div>
          </div>
        </form>

        {otaMessage ? <p className="agent-message" role="status">{otaMessage}</p> : null}
        {otaError ? <p className="agent-message error" role="alert">{otaError}</p> : null}

        {releaseState.otaHistory.length > 0 ? (
          <details className="admin-release-ota-history">
            <summary>
              <History size={14} />
              热更新历史记录与一键回滚（最近 {releaseState.otaHistory.length} 次）
            </summary>
            <div className="admin-release-history-list">
              {releaseState.otaHistory.map((item) => {
                const isLive = otaCurrent?.bundleVersion === item.bundleVersion;
                return (
                  <div className="admin-release-history-item" key={`ota-${item.bundleVersion}`}>
                    <div className="admin-release-history-top">
                      <strong>#{item.bundleVersion} {item.label}</strong>
                      <span>{formatFileSize(item.fileSize)}</span>
                      {isLive ? <em className="is-live">当前生效</em> : null}
                      {item.forceReload ? <em className="is-force">强制刷新</em> : null}
                      <time>{formatReleaseDate(item.publishedAt)}</time>
                      {!isLive && item.canRollback ? (
                        <button
                          className="admin-release-copy-btn"
                          disabled={Boolean(otaRollingBack)}
                          onClick={() => void handleRollbackOta(item.bundleVersion)}
                          type="button"
                        >
                          {otaRollingBack === item.bundleVersion
                            ? <Loader2 className="spin" size={13} />
                            : <RotateCcw size={13} />}
                          回滚到此版本
                        </button>
                      ) : null}
                    </div>
                    {item.releaseNotes ? (
                      <p className="admin-release-history-notes">{item.releaseNotes}</p>
                    ) : null}
                  </div>
                );
              })}
            </div>
          </details>
        ) : null}
      </article>

      {/* Track B: GitHub Actions Cloud Signed APK Build */}
      <article className="admin-release-card admin-release-cloud-card">
        <div className="admin-release-card-head">
          <div className="admin-release-ota-title">
            <span className="admin-release-eyebrow">
              <CloudUpload size={15} />
              GitHub 云端一键打包签名 APK（改动底层原生代码时使用）
            </span>
            <small>自动在 GitHub Actions 云端拉取代码、使用正式签名证书编译 Release APK，并自动上传发布到本后台</small>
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
                  <span>新版名称（versionName）</span>
                  <input
                    id={`${formId}-cloud-ver`}
                    maxLength={40}
                    onChange={(event) => setCloudVersionName(event.target.value)}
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
                    onChange={(event) => setCloudVersionCode(event.target.value)}
                    placeholder="自动 +1"
                    step={1}
                    type="number"
                    value={cloudVersionCode}
                  />
                </label>
                <label className="admin-release-field is-full" htmlFor={`${formId}-cloud-notes`}>
                  <span>更新日志（展示在客户端 APK 升级弹窗中）</span>
                  <input
                    id={`${formId}-cloud-notes`}
                    maxLength={500}
                    onChange={(event) => setCloudNotes(event.target.value)}
                    placeholder="例如：新增应用内一键热更新能力与底层性能优化"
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
                    onChange={(event) => setCloudForceUpdate(event.target.checked)}
                    type="checkbox"
                  />
                  <span>将本次 APK 设为强制升级</span>
                </label>
                <div className="admin-release-ota-actions">
                  <button
                    className="secondary-link-button"
                    disabled={cloudRunsLoading}
                    onClick={() => void loadCloudRuns()}
                    type="button"
                  >
                    {cloudRunsLoading ? <Loader2 className="spin" size={14} /> : <RefreshCw size={14} />}
                    刷新构建进度
                  </button>
                  <button className="primary-button" disabled={cloudDispatching} type="submit">
                    {cloudDispatching ? <Loader2 className="spin" size={15} /> : <CloudUpload size={15} />}
                    {cloudDispatching ? '正在触发云端构建…' : '一键云端打包并推送 APK'}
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
              工作流 <code>.github/workflows/android-release.yml</code> 已就绪。如需在后台一键触发云端自动签名打 APK 并自动上架：
            </p>
            <ol>
              <li>在 GitHub 仓库 Settings → Secrets 添加签名证书与上传令牌（<code>ANDROID_KEYSTORE_BASE64</code>、<code>ANDROID_KEYSTORE_PASSWORD</code>、<code>ANDROID_KEY_ALIAS</code>、<code>ANDROID_KEY_PASSWORD</code>、<code>DREAMINA_RELEASE_UPLOAD_TOKEN</code>）。</li>
              <li>在服务器 <code>backend/.env</code> 添加 <code>DREAMINA_GITHUB_TOKEN</code>（具备 Actions 写入权限的 Fine-grained PAT）即可在上方一键触发。</li>
            </ol>
            {actionsWorkflowUrl ? (
              <a
                className="admin-release-copy-btn"
                href={actionsWorkflowUrl}
                rel="noopener noreferrer"
                target="_blank"
              >
                <ExternalLink size={14} />
                打开 GitHub Actions 打包页
              </a>
            ) : null}
          </div>
        )}
      </article>

      {/* APK Current Version + Manual Upload / External URL Fallback */}
      <div className="admin-release-layout">
        <article className="admin-release-card admin-release-current">
          <div className="admin-release-card-head">
            <span className="admin-release-eyebrow">
              <Smartphone size={15} />
              当前线上 APK 整包版本
            </span>
            {current ? (
              <span className={`admin-release-pill${current.forceUpdate ? ' is-force' : ''}`}>
                {current.forceUpdate ? '强制更新' : '可选更新'}
              </span>
            ) : (
              <span className="admin-release-pill is-idle">未发布</span>
            )}
          </div>

          {loading && !current ? (
            <div className="admin-release-empty">
              <Loader2 className="spin" size={18} />
              <span>正在读取版本配置…</span>
            </div>
          ) : current ? (
            <div className="admin-release-current-body">
              <div className="admin-release-version-row">
                <strong>v{current.versionName}</strong>
                <span>Build {current.versionCode}</span>
                <span>{current.sourceType === 'hosted' ? '本站托管 APK' : '外部下载链接'}</span>
              </div>

              {current.fileMissing ? (
                <div className="admin-release-warning" role="alert">
                  <AlertTriangle size={15} />
                  <span>服务器磁盘上未找到该 APK 文件，客户端检查更新时将自动忽略此版本，请重新上传。</span>
                </div>
              ) : null}

              <dl className="admin-release-facts">
                <div>
                  <dt>包体大小</dt>
                  <dd>{formatFileSize(current.fileSize) || '未填写'}</dd>
                </div>
                <div>
                  <dt>最低兼容 Build</dt>
                  <dd>{current.minSupportedVersionCode > 0 ? `Build ${current.minSupportedVersionCode}` : '不限制'}</dd>
                </div>
                <div>
                  <dt>发布时间</dt>
                  <dd>{formatReleaseDate(current.publishedAt) || '—'}</dd>
                </div>
                <div>
                  <dt>发布人</dt>
                  <dd>{current.publishedBy || '管理员'}</dd>
                </div>
              </dl>

              {current.sha256 ? (
                <div className="admin-release-code-row">
                  <span className="admin-release-code-label">
                    <ShieldCheck size={13} />
                    SHA-256
                  </span>
                  <code>{current.sha256}</code>
                  <button
                    className="admin-release-copy-btn"
                    onClick={() => void handleCopyText('sha256', current.sha256)}
                    type="button"
                  >
                    {copiedKey === 'sha256' ? <Check size={14} /> : <Copy size={14} />}
                    {copiedKey === 'sha256' ? '已复制' : '复制'}
                  </button>
                </div>
              ) : null}

              {currentDownloadUrl ? (
                <div className="admin-release-code-row">
                  <span className="admin-release-code-label">
                    <Download size={13} />
                    下载地址
                  </span>
                  <code>{currentDownloadUrl}</code>
                  <div className="admin-release-link-actions">
                    <button
                      className="admin-release-copy-btn"
                      onClick={() => void handleCopyText('url', currentDownloadUrl)}
                      type="button"
                    >
                      {copiedKey === 'url' ? <Check size={14} /> : <Copy size={14} />}
                      {copiedKey === 'url' ? '已复制' : '复制链接'}
                    </button>
                    <a
                      className="admin-release-copy-btn"
                      href={currentDownloadUrl}
                      rel="noopener noreferrer"
                      target="_blank"
                    >
                      <ExternalLink size={14} />
                      下载
                    </a>
                  </div>
                </div>
              ) : null}

              {current.releaseNotes ? (
                <div className="admin-release-notes-preview">
                  <span>更新说明</span>
                  <pre>{current.releaseNotes}</pre>
                </div>
              ) : null}

              <div className="admin-release-current-actions">
                <button className="secondary-link-button" onClick={fillFormFromCurrent} type="button">
                  载入表单编辑
                </button>
                <button
                  className={`admin-release-danger-btn${confirmWithdraw ? ' is-confirm' : ''}`}
                  disabled={withdrawing}
                  onClick={() => void handleWithdraw()}
                  type="button"
                >
                  {withdrawing ? <Loader2 className="spin" size={14} /> : <Trash2 size={14} />}
                  {withdrawing ? '正在下架…' : (confirmWithdraw ? '确认下架推送' : '下架当前版本')}
                </button>
                {confirmWithdraw ? (
                  <button
                    className="secondary-link-button"
                    onClick={() => setConfirmWithdraw(false)}
                    type="button"
                  >
                    取消
                  </button>
                ) : null}
              </div>
            </div>
          ) : (
            <div className="admin-release-empty">
              <Smartphone size={22} />
              <div>
                <strong>尚未发布 Android 更新版本</strong>
                <p>在右侧上传签名后的 APK 安装包、填写外部下载链接，或使用上方云端打包即可推送整包更新。</p>
              </div>
            </div>
          )}
        </article>

        <article className="admin-release-card admin-release-form-card">
          <div className="admin-release-card-head">
            <span className="admin-release-eyebrow">
              <Upload size={15} />
              手动上传 APK / 外部链接发布
            </span>
            <div className="admin-release-mode-switch" role="tablist" aria-label="安装包来源">
              <button
                aria-selected={sourceMode === 'hosted'}
                className={sourceMode === 'hosted' ? 'is-active' : ''}
                onClick={() => {
                  setSourceMode('hosted');
                  setActionError('');
                }}
                role="tab"
                type="button"
              >
                <Upload size={14} />
                上传 APK
              </button>
              <button
                aria-selected={sourceMode === 'external'}
                className={sourceMode === 'external' ? 'is-active' : ''}
                onClick={() => {
                  setSourceMode('external');
                  setActionError('');
                }}
                role="tab"
                type="button"
              >
                <Link2 size={14} />
                外部链接
              </button>
            </div>
          </div>

          <form className="admin-release-form" onSubmit={(event) => void handleSubmit(event)}>
            <div className="admin-release-field-grid">
              <label className="admin-release-field" htmlFor={`${formId}-version-name`}>
                <span>版本名称（versionName）</span>
                <input
                  id={`${formId}-version-name`}
                  maxLength={40}
                  onChange={(event) => setVersionName(event.target.value)}
                  placeholder="例如 1.1.0"
                  required
                  type="text"
                  value={versionName}
                />
              </label>

              <label className="admin-release-field" htmlFor={`${formId}-version-code`}>
                <span>内部版本号（versionCode）</span>
                <input
                  id={`${formId}-version-code`}
                  min={1}
                  onChange={(event) => setVersionCode(event.target.value)}
                  placeholder="正整数，需大于旧版本"
                  required
                  step={1}
                  type="number"
                  value={versionCode}
                />
              </label>

              <label className="admin-release-field" htmlFor={`${formId}-min-code`}>
                <span>最低兼容版本号（可选）</span>
                <input
                  id={`${formId}-min-code`}
                  min={0}
                  onChange={(event) => setMinSupportedVersionCode(event.target.value)}
                  placeholder="0 表示不限制"
                  step={1}
                  type="number"
                  value={minSupportedVersionCode}
                />
                <small>低于此 versionCode 的旧客户端将强制升级</small>
              </label>

              <label className="admin-release-toggle-field" htmlFor={`${formId}-force-update`}>
                <div>
                  <span>强制更新</span>
                  <small>开启后旧版客户端不可跳过，必须更新后继续使用</small>
                </div>
                <input
                  checked={forceUpdate}
                  id={`${formId}-force-update`}
                  onChange={(event) => setForceUpdate(event.target.checked)}
                  type="checkbox"
                />
              </label>
            </div>

            {sourceMode === 'hosted' ? (
              <div className="admin-release-field">
                <span>Android APK 文件（最大 {maxUploadLabel}）</span>
                <label className={`admin-release-dropzone${selectedFile ? ' has-file' : ''}`}>
                  <input
                    accept=".apk,application/vnd.android.package-archive"
                    onChange={handleFileChange}
                    ref={fileInputRef}
                    type="file"
                  />
                  <Upload size={18} />
                  <div>
                    <strong>{selectedFile ? selectedFile.name : '点击选择 .apk 安装包文件'}</strong>
                    <small>
                      {selectedFile
                        ? `文件大小：${formatFileSize(selectedFile.size)}（上传后自动校验 APK 结构并生成 SHA-256）`
                        : (canReuseHosted
                          ? '留空时保留当前线上 APK，仅更新上方版本信息与更新日志'
                          : '请使用同一签名证书打包 release APK，确保用户可直接覆盖安装')}
                    </small>
                  </div>
                </label>
              </div>
            ) : (
              <div className="admin-release-field-grid">
                <label className="admin-release-field is-full" htmlFor={`${formId}-external-url`}>
                  <span>外部 APK 下载地址（CDN / GitHub Releases / OSS）</span>
                  <input
                    id={`${formId}-external-url`}
                    onChange={(event) => setExternalUrl(event.target.value)}
                    placeholder="https://example.com/releases/DreaminaStudio-v1.1.0.apk"
                    required
                    type="url"
                    value={externalUrl}
                  />
                </label>
                <label className="admin-release-field" htmlFor={`${formId}-external-sha`}>
                  <span>SHA-256 校验值（建议填写）</span>
                  <input
                    id={`${formId}-external-sha`}
                    maxLength={64}
                    onChange={(event) => setExternalSha256(event.target.value)}
                    placeholder="64 位十六进制字符"
                    type="text"
                    value={externalSha256}
                  />
                </label>
                <label className="admin-release-field" htmlFor={`${formId}-external-size`}>
                  <span>文件大小（字节，可选）</span>
                  <input
                    id={`${formId}-external-size`}
                    min={0}
                    onChange={(event) => setExternalFileSize(event.target.value)}
                    placeholder="例如 22450176"
                    step={1}
                    type="number"
                    value={externalFileSize}
                  />
                </label>
              </div>
            )}

            <label className="admin-release-field" htmlFor={`${formId}-notes`}>
              <span>更新说明（每行一条，将展示在手机升级弹窗中）</span>
              <textarea
                id={`${formId}-notes`}
                onChange={(event) => setReleaseNotes(event.target.value)}
                placeholder={'- 新增应用内自动检测与一键安装更新\n- 优化移动端生成队列与视频预览流畅度'}
                rows={4}
                value={releaseNotes}
              />
            </label>

            {actionMessage ? <p className="agent-message" role="status">{actionMessage}</p> : null}
            {actionError ? <p className="agent-message error" role="alert">{actionError}</p> : null}

            <div className="admin-release-submit-row">
              <button className="primary-button" disabled={submitting} type="submit">
                {submitting ? <Loader2 className="spin" size={16} /> : <Upload size={16} />}
                {submitting
                  ? '正在上传并发布…'
                  : (canReuseHosted ? '保存版本配置' : '发布 Android 新版本')}
              </button>
            </div>
          </form>
        </article>
      </div>

      {releaseState.history.length > 0 ? (
        <article className="admin-release-card admin-release-history">
          <div className="admin-release-card-head">
            <span className="admin-release-eyebrow">APK 整包发布记录（{releaseState.history.length}）</span>
          </div>
          <div className="admin-release-history-list">
            {releaseState.history.map((item, idx) => (
              <div className="admin-release-history-item" key={`${item.versionCode}-${item.publishedAt || idx}`}>
                <div className="admin-release-history-top">
                  <strong>v{item.versionName}</strong>
                  <span>Build {item.versionCode}</span>
                  <span>{item.sourceType === 'hosted' ? '本站托管' : '外部链接'}</span>
                  {item.fileSize ? <span>{formatFileSize(item.fileSize)}</span> : null}
                  {item.forceUpdate ? <em className="is-force">强制更新</em> : null}
                  <time>{formatReleaseDate(item.publishedAt)}</time>
                </div>
                {item.releaseNotes ? (
                  <p className="admin-release-history-notes">{item.releaseNotes}</p>
                ) : null}
              </div>
            ))}
          </div>
        </article>
      ) : null}
    </section>
    {/* Its own section, so the Android panel holds only Android fields. */}
    <section className="admin-release-panel-desktop" aria-label="Windows 客户端版本发布">
      <div className="admin-section-title">
        <h2>Windows 桌面客户端发布</h2>
        <p>上传本地构建的 .exe 后，首页下载与桌面端自动更新即时同步</p>
      </div>
      <AdminDesktopReleaseCard token={token} />
    </section>
    </>
  );
}
