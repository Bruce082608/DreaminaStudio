import { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  AlertTriangle,
  Check,
  Copy,
  Download,
  ExternalLink,
  Link2,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Trash2,
  Upload,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatFileSize, formatReleaseDate } from '../utils/appUpdater';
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

export default function AdminAppReleasePanel({ auth }) {
  const token = auth?.token || '';
  const formId = useId();
  const fileInputRef = useRef(null);

  const [loading, setLoading] = useState(true);
  const [releaseState, setReleaseState] = useState({ current: null, history: [], maxUploadBytes: 150 * 1024 * 1024 });
  const [loadError, setLoadError] = useState('');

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
    };
    setReleaseState(normalized);
    if (!initializedDefaultsRef.current) {
      initializedDefaultsRef.current = true;
      const nextCode = normalized.current?.versionCode ? Number(normalized.current.versionCode) + 1 : 2;
      setVersionCode(String(nextCode));
      if (!normalized.current?.versionName) {
        setVersionName('1.1.0');
      }
    }
  }, []);

  const loadReleaseState = useCallback(async () => {
    setLoading(true);
    setLoadError('');
    try {
      const data = await apiRequest('/admin/app-releases/android', { authToken: token });
      applyLoadedState(data);
    } catch (cause) {
      setLoadError(cause?.message || '无法读取 Android 客户端版本配置。');
    } finally {
      setLoading(false);
    }
  }, [applyLoadedState, token]);

  useEffect(() => {
    let cancelled = false;
    apiRequest('/admin/app-releases/android', { authToken: token })
      .then((data) => {
        if (cancelled) return;
        setLoadError('');
        applyLoadedState(data);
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
      setReleaseState({
        current: updated?.current || null,
        history: Array.isArray(updated?.history) ? updated.history : [],
        maxUploadBytes: Number(updated?.maxUploadBytes) || releaseState.maxUploadBytes,
      });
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
      setReleaseState({
        current: updated?.current || null,
        history: Array.isArray(updated?.history) ? updated.history : [],
        maxUploadBytes: Number(updated?.maxUploadBytes) || releaseState.maxUploadBytes,
      });
      setConfirmWithdraw(false);
      setActionMessage('已下架当前 Android 更新推送，客户端暂不会收到升级提示。');
    } catch (cause) {
      setActionError(cause?.message || '下架版本失败，请重试。');
    } finally {
      setWithdrawing(false);
    }
  }

  const current = releaseState.current;
  const currentDownloadUrl = current ? buildFullDownloadUrl(current.downloadUrl) : '';
  const maxUploadLabel = formatFileSize(releaseState.maxUploadBytes) || '150 MB';
  const canReuseHosted = Boolean(
    sourceMode === 'hosted'
    && !selectedFile
    && current?.sourceType === 'hosted'
    && !current?.fileMissing,
  );

  return (
    <section className="admin-release-panel" aria-label="Android 客户端版本发布">
      <div className="admin-section-title admin-release-section-head">
        <div>
          <h2>Android 客户端更新发布</h2>
          <p>上传新版本 APK 或配置外部下载链接后，手机客户端会自动检查更新并支持应用内直装</p>
        </div>
        <button
          className="secondary-link-button"
          disabled={loading}
          onClick={() => void loadReleaseState()}
          type="button"
        >
          {loading ? <Loader2 className="spin" size={15} /> : <RefreshCw size={15} />}
          刷新版本
        </button>
      </div>

      {loadError ? (
        <p className="agent-message error" role="alert">{loadError}</p>
      ) : null}

      <div className="admin-release-layout">
        <article className="admin-release-card admin-release-current">
          <div className="admin-release-card-head">
            <span className="admin-release-eyebrow">
              <Smartphone size={15} />
              当前线上版本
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
                <p>在右侧上传签名后的 APK 安装包或填写外部下载链接即可开启应用内升级推送。</p>
              </div>
            </div>
          )}
        </article>

        <article className="admin-release-card admin-release-form-card">
          <div className="admin-release-card-head">
            <span className="admin-release-eyebrow">
              <Upload size={15} />
              发布 / 更新版本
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
            <span className="admin-release-eyebrow">最近发布记录（{releaseState.history.length}）</span>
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
  );
}
