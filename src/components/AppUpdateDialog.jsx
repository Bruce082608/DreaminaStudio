import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowDownToLine,
  CheckCircle2,
  ExternalLink,
  Loader2,
  RefreshCw,
  Settings,
  ShieldCheck,
  Sparkles,
  X,
} from 'lucide-react';
import {
  checkForAndroidUpdate,
  clearSkippedUpdate,
  formatFileSize,
  formatReleaseDate,
  markUpdateSkipped,
  resolveBrowserDownloadUrl,
  subscribeOpenUpdateDialog,
} from '../utils/appUpdater';
import {
  cancelUpdateDownload,
  checkInstallPermission,
  downloadAndInstallUpdate,
  installPendingUpdate,
  isNativeAndroid,
  onAppUpdateProgress,
  onNativeAppResume,
  openInstallPermissionSettings,
  openNativeExternalUrl,
  registerNativeBackHandler,
  showNativeToast,
  triggerNativeHaptic,
} from '../utils/nativeBridge';
import '../styles/app-update.css';

const AUTO_CHECK_DELAY_MS = 1400;

export default function AppUpdateDialog() {
  const [activeUpdate, setActiveUpdate] = useState(null);

  useEffect(() => {
    if (!isNativeAndroid()) return undefined;

    const unsubscribeOpen = subscribeOpenUpdateDialog((result) => {
      if (result?.latest) {
        setActiveUpdate(result);
      }
    });

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      checkForAndroidUpdate({ force: false, signal: controller.signal })
        .then((result) => {
          if (result?.shouldPrompt) {
            setActiveUpdate(result);
          }
        })
        .catch(() => {
          // Silent background startup check should never disrupt normal launch.
        });
    }, AUTO_CHECK_DELAY_MS);

    return () => {
      unsubscribeOpen();
      window.clearTimeout(timer);
      controller.abort();
    };
  }, []);

  if (!activeUpdate?.latest) return null;

  return (
    <AppUpdateSheet
      key={`${activeUpdate.latest.versionCode}-${activeUpdate.checkedAt || 0}`}
      update={activeUpdate}
      onClose={() => setActiveUpdate(null)}
    />
  );
}

function AppUpdateSheet({ update, onClose }) {
  const titleId = useId();
  const latest = update.latest;
  const mustUpdate = Boolean(update.mustUpdate);

  const [phase, setPhase] = useState('available');
  const [progress, setProgress] = useState({
    downloadedBytes: 0,
    totalBytes: Number(latest.fileSize) || -1,
    percent: 0,
    message: '',
  });
  const [errorMessage, setErrorMessage] = useState('');

  const phaseRef = useRef(phase);
  const waitingForPermissionRef = useRef(false);
  const mountedRef = useRef(true);

  useEffect(() => {
    phaseRef.current = phase;
  }, [phase]);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const canDismiss = !mustUpdate && phase !== 'downloading' && phase !== 'verifying';

  const handleDismiss = useCallback(() => {
    if (mustUpdate) return;
    if (phaseRef.current === 'downloading' || phaseRef.current === 'verifying') return;
    if (latest.versionCode) {
      markUpdateSkipped(latest.versionCode);
    }
    onClose();
  }, [latest.versionCode, mustUpdate, onClose]);

  const handleCancelDownload = useCallback(async () => {
    await cancelUpdateDownload();
    if (!mountedRef.current) return;
    setPhase('available');
    setProgress({
      downloadedBytes: 0,
      totalBytes: Number(latest.fileSize) || -1,
      percent: 0,
      message: '',
    });
  }, [latest.fileSize]);

  const startDownload = useCallback(async () => {
    setErrorMessage('');
    setPhase('downloading');
    setProgress({
      downloadedBytes: 0,
      totalBytes: Number(latest.fileSize) || -1,
      percent: 0,
      message: '正在连接下载服务器…',
    });
    clearSkippedUpdate();
    void triggerNativeHaptic('light');

    try {
      const outcome = await downloadAndInstallUpdate({
        url: latest.downloadUrl,
        fileName: latest.fileName || '',
        sha256: latest.sha256 || '',
        versionCode: Number(latest.versionCode) || 0,
      });
      if (!mountedRef.current) return;
      if (outcome?.status === 'cancelled') {
        setPhase('available');
        return;
      }
      if (outcome?.status === 'permission_required') {
        setPhase('permission_required');
        void triggerNativeHaptic('medium');
        return;
      }
      if (outcome?.status === 'installing') {
        setPhase('installing');
        void triggerNativeHaptic('confirm');
      }
    } catch (cause) {
      if (!mountedRef.current) return;
      setPhase('error');
      setErrorMessage(cause?.message || '下载更新包失败，请检查网络连接后重试。');
      void triggerNativeHaptic('error');
    }
  }, [latest.downloadUrl, latest.fileName, latest.fileSize, latest.sha256, latest.versionCode]);

  const handleInstallPending = useCallback(async () => {
    setErrorMessage('');
    try {
      const outcome = await installPendingUpdate();
      if (!mountedRef.current) return;
      if (outcome?.status === 'installing') {
        waitingForPermissionRef.current = false;
        setPhase('installing');
        void triggerNativeHaptic('confirm');
        return;
      }
      if (outcome?.status === 'permission_required') {
        setPhase('permission_required');
        await showNativeToast('请先开启「允许安装未知应用」权限');
        return;
      }
      // Cached APK cleared by OS; restart clean download.
      await startDownload();
    } catch (cause) {
      if (!mountedRef.current) return;
      setPhase('error');
      setErrorMessage(cause?.message || '拉起系统安装程序失败，请重试或改用浏览器下载。');
    }
  }, [startDownload]);

  const handleOpenPermissionSettings = useCallback(async () => {
    waitingForPermissionRef.current = true;
    try {
      await openInstallPermissionSettings();
    } catch (cause) {
      waitingForPermissionRef.current = false;
      if (!mountedRef.current) return;
      setErrorMessage(cause?.message || '无法自动打开系统安装权限设置，请在系统设置中手动允许。');
    }
  }, []);

  const handleBrowserDownload = useCallback(async () => {
    const resolved = resolveBrowserDownloadUrl(latest.downloadUrl, update.serverUrl, update.apiPrefix);
    if (!resolved) {
      await showNativeToast('未获取到有效的下载地址');
      return;
    }
    await openNativeExternalUrl(resolved);
  }, [latest.downloadUrl, update.apiPrefix, update.serverUrl]);

  useEffect(() => {
    const unsubscribeProgress = onAppUpdateProgress((event) => {
      if (!mountedRef.current || !event) return;
      const status = String(event.status || '');
      if (status === 'downloading') {
        setPhase('downloading');
        setProgress({
          downloadedBytes: Number(event.downloadedBytes) || 0,
          totalBytes: Number(event.totalBytes) || Number(latest.fileSize) || -1,
          percent: typeof event.percent === 'number' ? event.percent : -1,
          message: String(event.message || ''),
        });
      } else if (status === 'verifying') {
        setPhase('verifying');
        setProgress((prev) => ({
          ...prev,
          percent: 100,
          message: String(event.message || '正在校验安装包完整性…'),
        }));
      } else if (status === 'permission_required') {
        setPhase('permission_required');
      } else if (status === 'installing') {
        setPhase('installing');
      } else if (status === 'cancelled') {
        setPhase('available');
      } else if (status === 'error') {
        setPhase('error');
        if (event.message) setErrorMessage(String(event.message));
      }
    });

    const unsubscribeResume = onNativeAppResume(() => {
      if (!waitingForPermissionRef.current && phaseRef.current !== 'permission_required') return;
      checkInstallPermission()
        .then((status) => {
          if (!mountedRef.current) return;
          if (status?.canInstall && status?.hasPendingApk) {
            waitingForPermissionRef.current = false;
            void handleInstallPending();
          }
        })
        .catch(() => {});
    });

    const removeBack = registerNativeBackHandler(() => {
      if (mustUpdate) {
        if (phaseRef.current === 'downloading') {
          void handleCancelDownload();
        }
        return true;
      }
      if (phaseRef.current === 'downloading') {
        void handleCancelDownload();
        return true;
      }
      if (phaseRef.current === 'verifying') {
        return true;
      }
      handleDismiss();
      return true;
    }, { layer: 'overlay' });

    const handleKeyDown = (event) => {
      if (event.key === 'Escape' && !mustUpdate && phaseRef.current !== 'downloading' && phaseRef.current !== 'verifying') {
        handleDismiss();
      }
    };
    window.addEventListener('keydown', handleKeyDown);

    return () => {
      unsubscribeProgress();
      unsubscribeResume();
      removeBack();
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [handleCancelDownload, handleDismiss, handleInstallPending, latest.fileSize, mustUpdate]);

  const sizeLabel = formatFileSize(latest.fileSize);
  const dateLabel = formatReleaseDate(latest.publishedAt);
  const downloadedLabel = formatFileSize(progress.downloadedBytes);
  const totalLabel = formatFileSize(progress.totalBytes > 0 ? progress.totalBytes : latest.fileSize);
  const determinate = progress.percent >= 0 && progress.percent <= 100;
  const noteLines = String(latest.releaseNotes || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

  return createPortal(
    <div
      className="app-update-backdrop"
      onClick={(event) => {
        if (event.target === event.currentTarget && canDismiss) {
          handleDismiss();
        }
      }}
    >
      <section
        className="app-update-sheet"
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        data-must-update={mustUpdate ? 'true' : 'false'}
      >
        <div className="app-update-handle" aria-hidden="true" />

        <header className="app-update-header">
          <div className="app-update-heading">
            <span className={`app-update-eyebrow${mustUpdate ? ' is-force' : ''}`}>
              {mustUpdate ? <AlertTriangle size={13} /> : <Sparkles size={13} />}
              {mustUpdate ? '重要版本升级' : '发现新版本'}
            </span>
            <h2 id={titleId}>Dreamina Studio v{latest.versionName}</h2>
            <p className="app-update-meta">
              <span>当前 v{update.currentVersionName || '1.0.0'}</span>
              <span aria-hidden="true">→</span>
              <strong>v{latest.versionName} (Build {latest.versionCode})</strong>
              {sizeLabel ? <span>· {sizeLabel}</span> : null}
              {dateLabel ? <span>· {dateLabel}</span> : null}
            </p>
          </div>
          {canDismiss ? (
            <button
              type="button"
              className="app-update-close"
              aria-label="稍后更新"
              onClick={handleDismiss}
            >
              <X size={19} />
            </button>
          ) : null}
        </header>

        <div className="app-update-body">
          {mustUpdate ? (
            <div className="app-update-notice is-warning" role="alert">
              <AlertTriangle size={16} />
              <span>当前版本过低或包含关键安全修复，请升级到最新版本后继续使用。</span>
            </div>
          ) : null}

          <div className="app-update-notes">
            <div className="app-update-notes-label">本次更新内容</div>
            {noteLines.length ? (
              <ul className="app-update-notes-list">
                {noteLines.map((line, idx) => (
                  <li key={`${idx}-${line.slice(0, 16)}`}>{line.replace(/^[-*•]\s*/, '')}</li>
                ))}
              </ul>
            ) : (
              <p className="app-update-notes-empty">优化移动端体验与系统稳定性，建议及时更新。</p>
            )}
          </div>

          {phase === 'downloading' || phase === 'verifying' ? (
            <div className="app-update-progress" role="status" aria-live="polite">
              <div className="app-update-progress-row">
                <span className="app-update-progress-label">
                  <Loader2 size={14} className="spin" />
                  {phase === 'verifying'
                    ? (progress.message || '正在校验安装包完整性…')
                    : (progress.message || '正在下载安装包…')}
                </span>
                <span className="app-update-progress-stat">
                  {phase === 'verifying'
                    ? 'SHA-256'
                    : (determinate ? `${progress.percent}%` : (downloadedLabel || '下载中'))}
                </span>
              </div>
              <div className={`app-update-progress-track${!determinate && phase === 'downloading' ? ' is-indeterminate' : ''}`}>
                <div
                  className="app-update-progress-fill"
                  style={determinate || phase === 'verifying' ? { width: `${phase === 'verifying' ? 100 : progress.percent}%` } : undefined}
                />
              </div>
              {phase === 'downloading' && (downloadedLabel || totalLabel) ? (
                <div className="app-update-progress-bytes">
                  {downloadedLabel || '0 KB'}{totalLabel ? ` / ${totalLabel}` : ''}
                </div>
              ) : null}
            </div>
          ) : null}

          {phase === 'permission_required' ? (
            <div className="app-update-notice is-info" role="status">
              <ShieldCheck size={17} />
              <div>
                <strong>安装包已下载并校验完成</strong>
                <p>请点击下方按钮前往系统设置，开启「允许来自此来源的应用」权限；开启后返回本应用即可自动安装。</p>
              </div>
            </div>
          ) : null}

          {phase === 'installing' ? (
            <div className="app-update-notice is-success" role="status">
              <CheckCircle2 size={17} />
              <div>
                <strong>已拉起系统安装程序</strong>
                <p>请在弹出的 Android 系统安装界面点击「更新 / 安装」。如不小心关闭，可点击下方按钮重新拉起。</p>
              </div>
            </div>
          ) : null}

          {phase === 'error' ? (
            <div className="app-update-notice is-error" role="alert">
              <AlertTriangle size={16} />
              <span>{errorMessage || '更新失败，请重试或改用浏览器下载安装。'}</span>
            </div>
          ) : null}

          <div className="app-update-actions">
            {phase === 'available' ? (
              <>
                <button
                  type="button"
                  className="app-update-primary"
                  onClick={() => void startDownload()}
                >
                  <ArrowDownToLine size={16} />
                  立即更新{sizeLabel ? `（${sizeLabel}）` : ''}
                </button>
                {!mustUpdate ? (
                  <button
                    type="button"
                    className="app-update-secondary"
                    onClick={handleDismiss}
                  >
                    暂不更新
                  </button>
                ) : null}
              </>
            ) : null}

            {phase === 'downloading' ? (
              <button
                type="button"
                className="app-update-secondary"
                onClick={() => void handleCancelDownload()}
              >
                取消下载
              </button>
            ) : null}

            {phase === 'verifying' ? (
              <button type="button" className="app-update-primary" disabled>
                <Loader2 size={16} className="spin" />
                正在校验安装包…
              </button>
            ) : null}

            {phase === 'permission_required' ? (
              <>
                <button
                  type="button"
                  className="app-update-primary"
                  onClick={() => void handleOpenPermissionSettings()}
                >
                  <Settings size={16} />
                  前往开启安装权限
                </button>
                <button
                  type="button"
                  className="app-update-secondary"
                  onClick={() => void handleInstallPending()}
                >
                  我已开启，立即安装
                </button>
              </>
            ) : null}

            {phase === 'installing' ? (
              <>
                <button
                  type="button"
                  className="app-update-primary"
                  onClick={() => void handleInstallPending()}
                >
                  <RefreshCw size={15} />
                  重新拉起安装程序
                </button>
                {!mustUpdate ? (
                  <button
                    type="button"
                    className="app-update-secondary"
                    onClick={onClose}
                  >
                    稍后安装
                  </button>
                ) : null}
              </>
            ) : null}

            {phase === 'error' ? (
              <>
                <button
                  type="button"
                  className="app-update-primary"
                  onClick={() => void startDownload()}
                >
                  <RefreshCw size={15} />
                  重新下载
                </button>
                {!mustUpdate ? (
                  <button
                    type="button"
                    className="app-update-secondary"
                    onClick={handleDismiss}
                  >
                    暂不更新
                  </button>
                ) : null}
              </>
            ) : null}
          </div>

          <div className="app-update-footer-links">
            <button
              type="button"
              className="app-update-link-btn"
              onClick={() => void handleBrowserDownload()}
            >
              <ExternalLink size={13} />
              改用浏览器下载安装包
            </button>
            {latest.sha256 ? (
              <span className="app-update-sha-tag" title={`SHA-256: ${latest.sha256}`}>
                <ShieldCheck size={12} />
                SHA-256 已校验
              </span>
            ) : null}
          </div>
        </div>
      </section>
    </div>,
    document.body,
  );
}
