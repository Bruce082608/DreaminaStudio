import { useCallback, useEffect, useState } from 'react';
import { apiRequest } from '../utils/api';
import { formatFileSize, formatReleaseDate, resolveBrowserDownloadUrl } from '../utils/appUpdater';

function toAbsoluteUrl(url) {
  const raw = String(url || '').trim();
  if (!raw) return '';
  if (/^https?:\/\//i.test(raw)) return raw;
  if (typeof window !== 'undefined' && window.location?.origin) {
    return `${window.location.origin}${raw.startsWith('/') ? raw : `/${raw}`}`;
  }
  return raw;
}

function normalizePlatform(platform) {
  return String(platform || '').trim().toLowerCase() === 'macos' ? 'macos' : 'windows';
}

function formatArchLabel(platform, arch) {
  const cleanArch = String(arch || '').trim().toLowerCase();
  if (platform === 'macos') {
    if (cleanArch === 'arm64') return 'Apple Silicon';
    if (cleanArch === 'x64') return 'Intel x64';
    return 'Apple Silicon & Intel';
  }
  return cleanArch || 'x64';
}

export function detectPreferredDesktopPlatform() {
  if (typeof navigator === 'undefined') return 'windows';
  const ua = `${navigator.userAgent || ''} ${navigator.platform || ''}`;
  if (/Mac OS X|Macintosh|MacIntel|MacPPC|Mac68K/i.test(ua) && !/iPhone|iPad|iPod/i.test(ua)) {
    return 'macos';
  }
  return 'windows';
}

async function fetchStaticDesktopManifest(platform, signal) {
  const manifestPath = platform === 'macos'
    ? '/downloads/desktop-macos-manifest.json'
    : '/downloads/desktop-manifest.json';
  const defaultFileName = platform === 'macos'
    ? 'DreaminaStudio-v1.1.0-macos-universal.dmg'
    : 'DreaminaStudio-v1.0.0-win-x64.exe';
  const defaultArch = platform === 'macos' ? 'universal' : 'x64';

  try {
    const response = await fetch(manifestPath, {
      signal,
      cache: 'no-cache',
    });
    if (!response.ok) return null;
    const data = await response.json();
    if (!data || !data.downloadUrl) return null;
    return {
      versionCode: Number(data.versionCode) || 1,
      versionName: String(data.versionName || '1.0.0'),
      fileName: String(data.fileName || defaultFileName),
      fileSize: Number(data.fileSize) || 0,
      sha256: String(data.sha256 || ''),
      releaseNotes: String(data.releaseNotes || ''),
      downloadUrl: String(data.downloadUrl),
      platform,
      arch: String(data.arch || defaultArch),
      sourceType: 'static',
      publishedAt: Number(data.publishedAt) || 0,
    };
  } catch {
    return null;
  }
}

/**
 * Fetches the latest PC Desktop release metadata for the requested platform ('windows' | 'macos').
 * Priority:
 *   1) Backend release endpoint (`GET /api/app/desktop/latest` or `?platform=macos`)
 *   2) Static bundled fallback (`/downloads/desktop-manifest.json` or `desktop-macos-manifest.json`)
 */
export default function useDesktopAppRelease({ enabled = true, platform = 'windows' } = {}) {
  const normalizedPlatform = normalizePlatform(platform);
  const [state, setState] = useState({
    loading: enabled,
    available: false,
    release: null,
  });

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    const endpoint = normalizedPlatform === 'macos'
      ? '/app/desktop/latest?platform=macos'
      : '/app/desktop/latest';

    async function load() {
      try {
        const payload = await apiRequest(endpoint, {
          signal: controller.signal,
          requestPolicy: {
            requestLabel: normalizedPlatform === 'macos' ? '读取 macOS 桌面端版本' : '读取桌面端版本',
            timeoutMs: 5000,
            maxRetries: 0,
          },
        });
        if (controller.signal.aborted) return;
        if (payload?.available && payload?.latest?.downloadUrl) {
          setState({
            loading: false,
            available: true,
            release: payload.latest,
          });
          return;
        }
      } catch {
        if (controller.signal.aborted) return;
      }

      const fallback = await fetchStaticDesktopManifest(normalizedPlatform, controller.signal);
      if (controller.signal.aborted) return;
      setState({
        loading: false,
        available: Boolean(fallback?.downloadUrl),
        release: fallback,
      });
    }

    void load();
    return () => controller.abort();
  }, [enabled, normalizedPlatform]);

  const rawDownloadUrl = state.available && state.release?.downloadUrl ? state.release.downloadUrl : '';
  const downloadHref = rawDownloadUrl
    ? (rawDownloadUrl.startsWith('/downloads/') ? rawDownloadUrl : resolveBrowserDownloadUrl(rawDownloadUrl))
    : '';
  const absoluteDownloadUrl = downloadHref ? toAbsoluteUrl(downloadHref) : '';
  const defaultFileName = normalizedPlatform === 'macos'
    ? 'DreaminaStudio-macos-universal.dmg'
    : 'DreaminaStudio-win-x64.exe';
  const fileName = state.release?.fileName || defaultFileName;
  const arch = state.release?.arch || (normalizedPlatform === 'macos' ? 'universal' : 'x64');
  const formatExt = normalizedPlatform === 'macos'
    ? (fileName.toLowerCase().endsWith('.zip') ? '.zip' : '.dmg')
    : '.exe';

  const triggerDownload = useCallback(() => {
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

  return {
    loading: state.loading,
    available: state.available,
    release: state.release,
    platform: normalizedPlatform,
    arch,
    archLabel: formatArchLabel(normalizedPlatform, arch),
    formatExt,
    downloadHref,
    absoluteDownloadUrl,
    fileName,
    versionLabel: state.release?.versionName ? `v${state.release.versionName}` : '',
    sizeLabel: state.release?.fileSize ? formatFileSize(state.release.fileSize) : '',
    publishedLabel: state.release?.publishedAt ? formatReleaseDate(state.release.publishedAt) : '',
    sha256: state.release?.sha256 || '',
    triggerDownload,
    triggerExeDownload: triggerDownload,
  };
}
