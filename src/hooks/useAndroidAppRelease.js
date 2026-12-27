import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';
import { formatFileSize, formatReleaseDate, resolveBrowserDownloadUrl } from '../utils/appUpdater';
import { isNativeAndroid } from '../utils/nativeBridge';
import {
  canPromptInstall,
  isIosSafari,
  isStandaloneDisplay,
  onInstallPromptChange,
  promptInstall,
} from '../utils/pwa';

function toAbsoluteUrl(url) {
  const raw = String(url || '').trim();
  if (!raw) return '';
  if (/^https?:\/\//i.test(raw)) return raw;
  if (typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}${raw.startsWith('/') ? raw : `/${raw}`}`;
  }
  return raw;
}

/**
 * Fetches the public Android APK release metadata (`GET /api/app/android/latest`)
 * and tracks browser PWA installation state for the landing/login App download CTAs.
 */
export default function useAndroidAppRelease({ enabled = true } = {}) {
  const nativeAndroid = isNativeAndroid();
  const [state, setState] = useState({
    loading: enabled && !nativeAndroid,
    available: false,
    release: null,
    otaAvailable: false,
  });
  const [canPwaInstall, setCanPwaInstall] = useState(canPromptInstall);
  const [revision, setRevision] = useState(0);
  const retry = () => {
    setState(current => ({ ...current, loading: true, failed: false }));
    setRevision(current => current + 1);
  };
  const [pwaInstalled, setPwaInstalled] = useState(isStandaloneDisplay);
  const iosSafari = isIosSafari();

  useEffect(() => {
    return onInstallPromptChange(() => {
      setCanPwaInstall(canPromptInstall());
      setPwaInstalled(isStandaloneDisplay());
    });
  }, []);

  useEffect(() => {
    if (!enabled || nativeAndroid) return undefined;
    const controller = new AbortController();
    apiRequest('/app/android/latest', {
      signal: controller.signal,
      requestPolicy: {
        requestLabel: '读取客户端版本',
        timeoutMs: 6000,
        maxRetries: 0,
      },
    })
      .then((payload) => {
        if (controller.signal.aborted) return;
        const available = Boolean(payload?.available && payload?.latest?.downloadUrl);
        setState({
          loading: false,
          available,
          release: available ? payload.latest : null,
          otaAvailable: Boolean(payload?.ota?.available),
        });
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        setState({
          loading: false,
          failed: true,
          available: false,
          release: null,
          otaAvailable: false,
        });
      });
    return () => controller.abort();
  }, [enabled, nativeAndroid, revision]);

  const downloadHref = state.available && state.release?.downloadUrl
    ? resolveBrowserDownloadUrl(state.release.downloadUrl)
    : '';
  const absoluteDownloadUrl = downloadHref ? toAbsoluteUrl(downloadHref) : '';
  const pageOriginUrl = typeof window !== 'undefined' && window.location?.origin
    ? window.location.origin
    : 'https://dreamer3.com';
  const qrTargetUrl = absoluteDownloadUrl || pageOriginUrl;

  const fileName = state.release?.fileName || '';

  const triggerApkDownload = useCallback(() => {
    if (!downloadHref || typeof document === 'undefined') return false;
    const anchor = document.createElement('a');
    anchor.href = downloadHref;
    anchor.rel = 'noopener noreferrer';
    if (fileName) {
      anchor.download = fileName;
    }
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    return true;
  }, [downloadHref, fileName]);

  const triggerPwaInstall = useCallback(async () => {
    const accepted = await promptInstall();
    if (accepted) {
      setCanPwaInstall(false);
      setPwaInstalled(true);
    }
    return accepted;
  }, []);

  return {
    loading: state.loading,
    failed: Boolean(state.failed),
    retry,
    available: state.available,
    release: state.release,
    otaAvailable: state.otaAvailable,
    downloadHref,
    absoluteDownloadUrl,
    qrTargetUrl,
    versionLabel: state.release?.versionName ? `v${state.release.versionName}` : '',
    sizeLabel: state.release?.fileSize ? formatFileSize(state.release.fileSize) : '',
    publishedLabel: state.release?.publishedAt ? formatReleaseDate(state.release.publishedAt) : '',
    canPwaInstall,
    pwaInstalled,
    iosSafari,
    triggerApkDownload,
    triggerPwaInstall,
  };
}
