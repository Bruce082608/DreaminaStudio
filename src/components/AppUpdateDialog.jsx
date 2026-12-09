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
  checkForNativeUpdate,
  clearSkippedUpdate,
  formatFileSize,
  formatReleaseDate,
  markUpdateSkipped,
  openUpdateDialog,
  resolveBrowserDownloadUrl,
  subscribeOpenUpdateDialog,
  subscribeTriggerOtaUpdate,
  triggerOtaUpdate,
} from '../utils/appUpdater';
import {
  applyOtaUpdate,
  cancelUpdateDownload,
  checkInstallPermission,
  downloadAndInstallUpdate,
  downloadOtaUpdate,
  getNativeAppInfo,
  installPendingUpdate,
  isNativeAndroid,
  isNativeDesktop,
  isRealDesktopHost,
  onAppUpdateProgress,
  onNativeAppResume,
  openInstallPermissionSettings,
  openNativeExternalUrl,
  registerNativeBackHandler,
  showNativeToast,
  triggerNativeHaptic,
} from '../utils/nativeBridge';
import { desktopApplyLocalUpdate, onDesktopTrayCheckUpdate } from '../utils/desktopBridge';
import usePresence from '../hooks/usePresence';
import '../styles/app-update.css';

const ANDROID_AUTO_CHECK_DELAY_MS = 1400;
const ANDROID_RESUME_COOLDOWN_MS = 3 * 60 * 1000;
const DESKTOP_AUTO_CHECK_DELAY_MS = 1800;
const DESKTOP_RESUME_COOLDOWN_MS = 5 * 60 * 1000;
const DESKTOP_POLL_INTERVAL_MS = 30 * 60 * 1000;

export default function AppUpdateDialog() {
  const [updateState, setUpdateState] = useState({ open: false, data: null });
  const [otaState, setOtaState] = useState({ open: false, data: null });
  const lastCheckAtRef = useRef(0);
  const stagingRef = useRef(null);
  const mountedRef = useRef(true);
  const updateSheetRef = useRef(null);
  const otaBannerRef = useRef(null);

  const activeUpdate = updateState.data;
  const updateOpen = Boolean(updateState.open && activeUpdate?.latest);
  const updatePresence = usePresence(updateOpen, updateSheetRef);

  const otaBanner = otaState.data;
  const otaOpen = Boolean(otaState.open && otaBanner && !updateOpen);
  const otaPresence = usePresence(otaOpen, otaBannerRef);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  const applyStagedOta = useCallback(async (isLocal) => {
    try {
      const hash = window.location.hash || '';
      const result = isLocal ? await desktopApplyLocalUpdate(hash) : await applyOtaUpdate(hash);
      if (result?.applied === false) throw new Error('热更新尚未就绪，请重新检查更新。');
    } catch (cause) {
      if (mountedRef.current) {
        setOtaState((prev) => (prev.data ? { ...prev, data: { ...prev.data, status: 'ready' } } : prev));
        await showNativeToast(cause?.message || '刷新失败，请重试。');
      }
    }
  }, []);

  const stageOtaSilently = useCallback(async (otaInfo, { showDownloading = false } = {}) => {
    const latest = otaInfo?.latest;
    const isLocal = Boolean(otaInfo?.isLocal || latest?.sourceType === 'local');
    const bundleVersion = Number(latest?.bundleVersion) || 0;
    if (!isLocal && (!latest?.downloadUrl || bundleVersion <= 0)) return;

    const stagingKey = isLocal
      ? String(latest?.sha256 || `local-${bundleVersion}`)
      : String(bundleVersion);
    if (stagingRef.current?.downloading || (stagingRef.current?.key === stagingKey && !showDownloading)) return;
    const attempt = { key: stagingKey, downloading: !isLocal };
    stagingRef.current = attempt;

    const label = String(latest?.label || (isLocal ? '本地热更' : `热更 #${bundleVersion}`));
    const releaseNotes = String(latest?.releaseNotes || '').split('\n')[0]?.trim() || '';
    const mustReload = Boolean(otaInfo.mustReload || latest?.forceReload);

    if (isLocal) {
      if (mustReload) {
        if (mountedRef.current) {
          setOtaState({
            open: true,
            data: {
              status: 'applying',
              bundleVersion,
              label,
              releaseNotes,
              mustReload: true,
              isLocal: true,
            },
          });
        }
        window.setTimeout(() => {
          void applyStagedOta(true);
        }, 250);
      } else if (mountedRef.current) {
        setOtaState({
          open: true,
          data: {
            status: 'ready',
            bundleVersion,
            label,
            releaseNotes,
            mustReload: false,
            isLocal: true,
          },
        });
      }
      return;
    }

    if (showDownloading && mountedRef.current) {
      setOtaState({
        open: true,
        data: {
          status: 'downloading',
          bundleVersion,
          label,
          releaseNotes,
          mustReload,
        },
      });
    }

    try {
      const staged = await downloadOtaUpdate({
        url: latest.downloadUrl,
        bundleVersion,
        label,
        sha256: latest.sha256 || '',
      });
      if (!mountedRef.current) return;
      if (staged?.status === 'ready') {
        if (mustReload) {
          setOtaState({
            open: true,
            data: {
              status: 'applying',
              bundleVersion,
              label,
              releaseNotes,
              mustReload: true,
            },
          });
          window.setTimeout(() => {
            void applyStagedOta(false);
          }, 1100);
        } else {
          setOtaState({
            open: true,
            data: {
              status: 'ready',
              bundleVersion,
              label,
              releaseNotes,
              mustReload: false,
            },
          });
        }
      }
    } catch (cause) {
      stagingRef.current = null;
      if (showDownloading && mountedRef.current) {
        setOtaState((prev) => ({ ...prev, open: false }));
        const detail = cause?.message?.trim();
        await showNativeToast(detail || '热更新下载失败，请稍后重试');
      }
    } finally {
      attempt.downloading = false;
    }
  }, [applyStagedOta]);

  const runSilentCheck = useCallback((signal) => {
    lastCheckAtRef.current = Date.now();
    checkForNativeUpdate({ force: false, signal })
      .then((result) => {
        if (!mountedRef.current || !result) return;
        if (result.shouldPrompt && result.latest) {
          setUpdateState({ open: true, data: result });
        } else if (result.ota?.hasUpdate && result.ota?.latest) {
          void stageOtaSilently(result.ota, { showDownloading: false });
        } else if (result.pendingWebVersion > 0) {
          setOtaState((prev) => (prev.open && prev.data ? prev : {
            open: true,
            data: {
              status: 'ready',
              bundleVersion: result.pendingWebVersion,
              label: result.pendingWebVersionLabel || `热更 #${result.pendingWebVersion}`,
              releaseNotes: '',
              mustReload: false,
            },
          }));
        }
      })
      .catch(() => {
        // Silent background checks should never disrupt normal use.
      });
  }, [stageOtaSilently]);

  useEffect(() => {
    const androidHost = isNativeAndroid();
    const desktopHost = isNativeDesktop() && isRealDesktopHost();
    if (!androidHost && !desktopHost) return undefined;

    const unsubscribeOpen = subscribeOpenUpdateDialog((result) => {
      if (result?.latest) {
        setUpdateState({ open: true, data: result });
      }
    });

    const unsubscribeOta = subscribeTriggerOtaUpdate((otaInfo) => {
      void stageOtaSilently(otaInfo, { showDownloading: true });
    });

    const controller = new AbortController();
    let initialTimer = 0;
    let pollTimer = 0;
    let unsubscribeResume = () => {};
    let unsubscribeTray = () => {};

    if (androidHost) {
      initialTimer = window.setTimeout(() => {
        runSilentCheck(controller.signal);
      }, ANDROID_AUTO_CHECK_DELAY_MS);

      unsubscribeResume = onNativeAppResume(() => {
        if (Date.now() - lastCheckAtRef.current < ANDROID_RESUME_COOLDOWN_MS) return;
        runSilentCheck(undefined);
      });
    } else if (desktopHost) {
      unsubscribeTray = onDesktopTrayCheckUpdate(() => {
        checkForNativeUpdate({ force: true })
          .then((result) => {
            if (!mountedRef.current || !result) return;
            if (result.hasUpdate && result.latest) {
              openUpdateDialog(result);
            } else if (result.ota?.hasUpdate && result.ota?.latest) {
              triggerOtaUpdate(result.ota);
            } else {
              const ver = result.currentVersionName || '1.1.0';
              const webSuffix = result.localWebLabel
                ? ` · ${result.localWebLabel}`
                : (result.currentWebVersion > 0 ? ` · 热更 #${result.currentWebVersion}` : '');
              void showNativeToast(`当前已是最新版本（v${ver}${webSuffix}）`);
            }
          })
          .catch(() => {
            void showNativeToast('检查更新失败，请检查网络连接后重试');
          });
      });

      getNativeAppInfo()
        .then((info) => {
          if (!mountedRef.current || controller.signal.aborted) return;
          if (info?.autoCheckUpdates === false) return;

          initialTimer = window.setTimeout(() => {
            runSilentCheck(controller.signal);
          }, DESKTOP_AUTO_CHECK_DELAY_MS);

          pollTimer = window.setInterval(() => {
            runSilentCheck(undefined);
          }, DESKTOP_POLL_INTERVAL_MS);

          unsubscribeResume = onNativeAppResume(() => {
            if (Date.now() - lastCheckAtRef.current < DESKTOP_RESUME_COOLDOWN_MS) return;
            runSilentCheck(undefined);
          });
        })
        .catch(() => {});
    }

    return () => {
      unsubscribeOpen();
      unsubscribeOta();
      unsubscribeResume();
      unsubscribeTray();
      window.clearTimeout(initialTimer);
      window.clearInterval(pollTimer);
      controller.abort();
    };
  }, [runSilentCheck, stageOtaSilently]);

  const handleApplyOtaNow = useCallback(() => {
    if (!otaBanner || otaBanner.status === 'applying') return;
    setOtaState((prev) => (prev.data ? { ...prev, data: { ...prev.data, status: 'applying' } } : prev));
    void triggerNativeHaptic('light');
    void applyStagedOta(Boolean(otaBanner.isLocal));
  }, [applyStagedOta, otaBanner]);

  return (
    <>
      {activeUpdate?.latest && updatePresence.rendered ? (
        <AppUpdateSheet
          key={`${activeUpdate.latest.versionCode}-${activeUpdate.checkedAt || 0}`}
          update={activeUpdate}
          open={updateOpen}
          closing={updatePresence.closing}
          state={updatePresence.state}
          sheetRef={updateSheetRef}
          onClose={() => setUpdateState((prev) => ({ ...prev, open: false }))}
        />
      ) : null}
      {otaBanner && otaPresence.rendered ? createPortal(
        <aside
          ref={otaBannerRef}
          className={`app-ota-banner${otaBanner.mustReload ? ' is-force' : ''}`}
          data-state={otaPresence.state}
          inert={otaPresence.closing || undefined}
          role="status"
          aria-live="polite"
        >
          <span className="app-ota-banner-icon" aria-hidden="true">
            {otaBanner.status === 'ready' ? <Sparkles size={16} /> : <Loader2 size={16} className="spin" />}
          </span>
          <div className="app-ota-banner-copy">
            <strong>
              {otaBanner.status === 'downloading'
                ? `正在准备更新（${otaBanner.label}）…`
                : otaBanner.status === 'applying'
                  ? `正在刷新应用（${otaBanner.label}）…`
                  : `新版本 ${otaBanner.label} 已就绪`}
            </strong>
            {otaBanner.releaseNotes ? <small>{otaBanner.releaseNotes}</small> : null}
          </div>
          {otaBanner.status === 'ready' ? (
            <button
              type="button"
              className="app-ota-banner-action"
              onClick={() => void handleApplyOtaNow()}
            >
              <RefreshCw size={13} />
              立即刷新
            </button>
          ) : null}
          {!otaBanner.mustReload && otaBanner.status !== 'applying' ? (
            <button
              type="button"
              className="app-ota-banner-close"
              aria-label="稍后刷新"
              onClick={() => setOtaState((prev) => ({ ...prev, open: false }))}
            >
              <X size={16} />
            </button>
          ) : null}
        </aside>,
        document.body,
      ) : null}
    </>
  );
}

function AppUpdateSheet({ update, open, closing, state, sheetRef, onClose }) {
  const titleId = useId();
  const latest = update.latest;
  const mustUpdate = Boolean(update.mustUpdate);
  const isWindows = update.platform === 'windows';
  const isMacos = update.platform === 'macos';
  const isDesktop = isWindows || isMacos;

  const [phase, setPhase] = useState('available');
  const [progress, setProgress] = useState({
    downloadedBytes: 0,
    totalBytes: Number(latest.fileSize) || -1,
    percent: 0,
    speedBps: 0,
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
      speedBps: 0,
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
      speedBps: 0,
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
          speedBps: Number(event.speedBps) || 0,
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

    return () => {
      unsubscribeProgress();
      unsubscribeResume();
    };
  }, [handleInstallPending, latest.fileSize]);

  useEffect(() => {
    if (!open) return undefined;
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
      removeBack();
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [open, handleCancelDownload, handleDismiss, mustUpdate]);

  const sizeLabel = formatFileSize(latest.fileSize);
  const dateLabel = formatReleaseDate(latest.publishedAt);
  const downloadedLabel = formatFileSize(progress.downloadedBytes);
  const totalLabel = formatFileSize(progress.totalBytes > 0 ? progress.totalBytes : latest.fileSize);
  const speedLabel = progress.speedBps > 0 ? `${formatFileSize(progress.speedBps)}/s` : '';
  const determinate = progress.percent >= 0 && progress.percent <= 100;
  const noteLines = String(latest.releaseNotes || '')
    .split('\n')
    .map((line) => line.trim())
    .filter(Boolean);

  return createPortal(
    <div
      className="app-update-backdrop"
      data-state={state}
      inert={closing || undefined}
      onClick={(event) => {
        if (event.target === event.currentTarget && canDismiss && !closing) {
          handleDismiss();
        }
      }}
    >
      <section
        ref={sheetRef}
        className="app-update-sheet"
        data-state={state}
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
            <h2 id={titleId}>
              {isDesktop ? `Dreamina Studio 桌面端 v${latest.versionName}` : `Dreamina Studio v${latest.versionName}`}
            </h2>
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
              <p className="app-update-notes-empty">
                {isDesktop ? '优化桌面端体验与系统稳定性，建议及时更新。' : '优化移动端体验与系统稳定性，建议及时更新。'}
              </p>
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
              {phase === 'downloading' && (downloadedLabel || totalLabel || speedLabel) ? (
                <div className="app-update-progress-bytes">
                  {downloadedLabel || '0 KB'}{totalLabel ? ` / ${totalLabel}` : ''}{speedLabel ? ` · ${speedLabel}` : ''}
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
                <strong>
                  {isWindows
                    ? '校验通过，正在自动替换并重启客户端…'
                    : isMacos
                      ? '校验通过，正在打开 macOS 安装包…'
                      : '已拉起系统安装程序'}
                </strong>
                <p>
                  {isWindows
                    ? '程序将在几秒内完成自我替换并自动重新打开，请稍候。'
                    : isMacos
                      ? '请在打开的 .dmg 窗口中将 Dreamina Studio 拖入 Applications 完成替换升级。'
                      : '请在弹出的 Android 系统安装界面点击「更新 / 安装」。如不小心关闭，可点击下方按钮重新拉起。'}
                </p>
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
                  {isWindows ? '立即更新并重启' : '立即更新'}{sizeLabel ? `（${sizeLabel}）` : ''}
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

            {phase === 'installing' && !isWindows ? (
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
              {isWindows ? '改用浏览器下载 .exe' : '改用浏览器下载安装包'}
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
