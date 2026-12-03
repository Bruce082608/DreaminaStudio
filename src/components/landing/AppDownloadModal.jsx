import { useEffect, useId, useState } from 'react';
import { createPortal } from 'react-dom';
import { AnimatePresence, motion as Motion } from 'motion/react';
import QRCode from 'qrcode';
import {
  Check,
  Copy,
  Download,
  FolderDown,
  Globe,
  Monitor,
  RefreshCw,
  Share,
  ShieldCheck,
  Smartphone,
  Sparkles,
  SquarePlus,
  X,
  Zap,
} from 'lucide-react';
import { AppleBrandIcon } from '../StudioIcons';

function parseReleaseNotes(rawNotes) {
  return String(rawNotes || '')
    .split('\n')
    .map((line) => line.replace(/^[-*•]\s*/, '').trim())
    .filter(Boolean)
    .slice(0, 4);
}

const DESKTOP_PANEL_SPECS = {
  windows: {
    tabLabel: 'Windows 桌面版 (.exe)',
    badgeText: 'Windows 10 / 11 (64 位)',
    heading: '极简优雅的 PC 原生创作工作台',
    perks: [
      {
        icon: Sparkles,
        text: '还原首页极简无边框工作室 UI：左栏任务与文件夹，右栏沉浸出图与底部创作栏',
      },
      {
        icon: Zap,
        text: '单文件绿色 .exe 秒启免安装，原生硬件加速流畅播放 4K / H.264 成片',
      },
      {
        icon: RefreshCw,
        text: '自动获取新版本并无感替换重启，支持一键放到桌面快捷启动与秒级热更新',
      },
      {
        icon: FolderDown,
        text: '支持一键保存作品到本地并在资源管理器定位，后台出片自动系统托盘提醒',
      },
    ],
    downloadStartedLabel: '已开始下载 Windows 桌面版 (.exe)',
    downloadCtaPrefix: '立即下载 Windows 桌面版',
    fallbackFormat: 'EXE',
    copyLabel: '复制 Windows 版下载链接',
    unavailableTitle: 'Windows 桌面端安装包准备中',
    unavailableBody: (
      <>
        运行 <code>scripts\release_desktop.ps1</code> 构建并在后台发布后，此处将自动提供最新 .exe 直链。
      </>
    ),
    envDescription:
      '适用于 Windows 10 / Windows 11 (x64)。基于系统内置 Edge WebView2 运行时，无需额外安装 Chromium 体积，双击即可直接使用。',
    switchDesktopTarget: 'macos',
    switchDesktopLabel: '切换到 macOS 桌面版 (.dmg)',
  },
  macos: {
    tabLabel: 'macOS 桌面版 (.dmg)',
    badgeText: 'macOS 12+ · Apple Silicon & Intel',
    heading: '为 Mac 打造的原生通用创作工作台',
    perks: [
      {
        icon: Sparkles,
        text: 'Universal 通用二进制，原生适配 M1–M4 Apple Silicon 与 Intel 处理器',
      },
      {
        icon: Zap,
        text: '基于 macOS 原生 AppKit + WKWebView 渲染，流畅播放 4K 成片并联动系统深浅色',
      },
      {
        icon: RefreshCw,
        text: '支持应用内静默热更新与版本检查，无需反复重新打包即可同步网站新能力',
      },
      {
        icon: FolderDown,
        text: '支持一键保存原画与视频到本地目录，并在 Finder 中直接高亮定位文件',
      },
    ],
    downloadStartedLabel: '已开始下载 macOS 桌面版 (.dmg)',
    downloadCtaPrefix: '立即下载 macOS 桌面版',
    fallbackFormat: 'DMG',
    copyLabel: '复制 macOS 版下载链接',
    unavailableTitle: 'macOS 桌面端安装包准备中',
    unavailableBody: (
      <>
        在后台「桌面客户端发布管理 → macOS」触发云端打包或上传 <code>.dmg</code> 后，此处将自动提供最新下载直链。
      </>
    ),
    envDescription:
      '适用于 macOS 12 Monterey 及以上版本（Apple Silicon M 系列与 Intel x64 通用）。打开 .dmg 后将 Dreamina Studio 拖入「应用程序」，首次启动若提示未知开发者可右键选择「打开」。',
    switchDesktopTarget: 'windows',
    switchDesktopLabel: '切换到 Windows 桌面版 (.exe)',
  },
};

function DesktopPlatformModalBody({
  platform,
  releaseState,
  downloadStarted,
  copiedUrl,
  onDownload,
  onCopyLink,
  onSwitchTab,
}) {
  const spec = DESKTOP_PANEL_SPECS[platform];
  const Icon = platform === 'macos' ? AppleBrandIcon : Monitor;
  const SwitchIcon = platform === 'macos' ? Monitor : AppleBrandIcon;
  const available = Boolean(releaseState?.available);
  const release = releaseState?.release || null;
  const downloadHref = releaseState?.downloadHref || '';
  const absoluteUrl = releaseState?.absoluteDownloadUrl || '';
  const versionLabel = releaseState?.versionLabel || '';
  const sizeLabel = releaseState?.sizeLabel || '';
  const publishedLabel = releaseState?.publishedLabel || '';
  const sha256 = releaseState?.sha256 || '';
  const notes = parseReleaseNotes(release?.releaseNotes);
  const badge = platform === 'macos' && releaseState?.archLabel
    ? `macOS 12+ · ${releaseState.archLabel}`
    : spec.badgeText;

  return (
    <div className="codex-modal-grid">
      <div className="codex-modal-android-card">
        <div className="codex-modal-card-top">
          <span className="codex-modal-badge">
            <Icon size={14} aria-hidden="true" />
            {badge}
          </span>
          {available ? (
            <span className="codex-modal-version">
              {versionLabel}
              {sizeLabel ? ` · ${sizeLabel}` : ''}
            </span>
          ) : (
            <span className="codex-modal-version is-muted">安装包准备中</span>
          )}
        </div>

        <h3>{spec.heading}</h3>
        <ul className="codex-modal-perks">
          {spec.perks.map((perk) => {
            const PerkIcon = perk.icon;
            return (
              <li key={perk.text}>
                <PerkIcon size={14} aria-hidden="true" />
                <span>{perk.text}</span>
              </li>
            );
          })}
        </ul>

        {notes.length > 0 ? (
          <div className="codex-modal-notes">
            <strong>
              本次更新
              {publishedLabel ? ` · ${publishedLabel}` : ''}
            </strong>
            <ul>
              {notes.map((line) => <li key={line}>{line}</li>)}
            </ul>
          </div>
        ) : null}

        <div className="codex-modal-actions">
          {available && downloadHref ? (
            <button
              type="button"
              className="codex-pill-primary codex-modal-dl-btn"
              onClick={onDownload}
            >
              {downloadStarted === platform ? <Check size={16} aria-hidden="true" /> : <Download size={16} aria-hidden="true" />}
              <span>
                {downloadStarted === platform
                  ? spec.downloadStartedLabel
                  : `${spec.downloadCtaPrefix} (${versionLabel || spec.fallbackFormat})`}
              </span>
            </button>
          ) : (
            <div className="codex-modal-unavailable">
              <strong>{spec.unavailableTitle}</strong>
              <p>{spec.unavailableBody}</p>
            </div>
          )}

          <button
            type="button"
            className="codex-pill-secondary codex-modal-copy-btn"
            onClick={() => void onCopyLink(absoluteUrl || window.location.origin)}
          >
            {copiedUrl ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
            <span>{copiedUrl ? '下载链接已复制' : spec.copyLabel}</span>
          </button>
        </div>
      </div>

      <div className="codex-modal-side">
        <div className="codex-modal-pwa-box">
          <div className="codex-modal-pwa-head">
            <ShieldCheck size={15} aria-hidden="true" />
            <strong>运行环境与校验信息</strong>
          </div>
          <p>{spec.envDescription}</p>
          {sha256 ? (
            <div className="codex-modal-sha" title={sha256}>
              <span>SHA-256</span>
              <code>{sha256.slice(0, 18)}…{sha256.slice(-10)}</code>
            </div>
          ) : null}
        </div>

        <div className="codex-modal-pwa-box">
          <div className="codex-modal-pwa-head">
            <Smartphone size={15} aria-hidden="true" />
            <strong>需要其他设备版本？</strong>
          </div>
          <p>
            可切换为另一桌面系统安装包，或前往 Android 客户端获取 APK 安装包与 iOS Safari 网页轻应用指引。
          </p>
          <button
            type="button"
            className="codex-pill-secondary is-compact"
            style={{ marginTop: '0.7rem', width: '100%' }}
            onClick={() => onSwitchTab(spec.switchDesktopTarget)}
          >
            <SwitchIcon size={14} aria-hidden="true" />
            <span>{spec.switchDesktopLabel}</span>
          </button>
          <button
            type="button"
            className="codex-pill-secondary is-compact"
            style={{ marginTop: '0.5rem', width: '100%' }}
            onClick={() => onSwitchTab('android')}
          >
            <Smartphone size={14} aria-hidden="true" />
            <span>查看 Android / 扫码下载</span>
          </button>
        </div>
      </div>
    </div>
  );
}

export default function AppDownloadModal({
  open,
  initialTab = 'windows',
  onClose,
  appRelease,
  desktopRelease,
  macosRelease,
  reducedMotion = false,
}) {
  const [selectedTab, setSelectedTab] = useState(null);
  const activeTab = open ? (selectedTab || initialTab || 'windows') : (initialTab || 'windows');
  const titleId = useId();
  const [qrDataUrl, setQrDataUrl] = useState('');
  const [copiedUrl, setCopiedUrl] = useState(false);
  const [downloadStarted, setDownloadStarted] = useState('');

  function handleClose() {
    setSelectedTab(null);
    setCopiedUrl(false);
    setDownloadStarted('');
    onClose();
  }

  const {
    available: androidAvailable,
    release: androidRelease,
    downloadHref: androidDownloadHref,
    qrTargetUrl,
    versionLabel: androidVersionLabel,
    sizeLabel: androidSizeLabel,
    publishedLabel: androidPublishedLabel,
    canPwaInstall,
    iosSafari,
    triggerApkDownload,
    triggerPwaInstall,
  } = appRelease;

  useEffect(() => {
    if (!open || !qrTargetUrl) return undefined;
    let active = true;
    QRCode.toDataURL(qrTargetUrl, {
      width: 240,
      margin: 1,
      color: {
        dark: '#0f1014',
        light: '#ffffff',
      },
      errorCorrectionLevel: 'M',
    })
      .then((dataUrl) => {
        if (active) setQrDataUrl(dataUrl);
      })
      .catch(() => {
        if (active) setQrDataUrl('');
      });
    return () => {
      active = false;
    };
  }, [open, qrTargetUrl]);

  useEffect(() => {
    if (!open) return undefined;
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') {
        setSelectedTab(null);
        onClose();
      }
    };
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [open, onClose]);

  async function handleCopyLink(urlToCopy) {
    if (!urlToCopy) return;
    try {
      await navigator.clipboard.writeText(urlToCopy);
      setCopiedUrl(true);
      window.setTimeout(() => setCopiedUrl(false), 2000);
    } catch {
      // Clipboard unavailable in restricted contexts.
    }
  }

  function handleDesktopDownload(platformKey, releaseObj) {
    if (releaseObj?.triggerDownload?.()) {
      setDownloadStarted(platformKey);
      window.setTimeout(() => setDownloadStarted(''), 3200);
    }
  }

  function handleAndroidDownload() {
    if (triggerApkDownload()) {
      setDownloadStarted('android');
      window.setTimeout(() => setDownloadStarted(''), 3200);
    }
  }

  function switchTab(nextTab) {
    setSelectedTab(nextTab);
    setCopiedUrl(false);
  }

  const androidNotes = parseReleaseNotes(androidRelease?.releaseNotes);
  const winVersionLabel = desktopRelease?.versionLabel || '';
  const macVersionLabel = macosRelease?.versionLabel || '';

  const modalContent = (
    <AnimatePresence>
      {open ? (
        <Motion.div
          className="codex-modal-backdrop"
          role="presentation"
          initial={reducedMotion ? false : { opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={reducedMotion ? { opacity: 0 } : { opacity: 0 }}
          transition={{ duration: reducedMotion ? 0.08 : 0.22 }}
          onClick={(event) => {
            if (event.target === event.currentTarget) handleClose();
          }}
        >
          <Motion.div
            className="codex-download-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby={titleId}
            initial={reducedMotion ? false : { opacity: 0, y: 18, scale: 0.96 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={reducedMotion ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.97 }}
            transition={{ duration: reducedMotion ? 0.08 : 0.28, ease: [0.16, 1, 0.3, 1] }}
          >
            <div className="codex-modal-header">
              <div className="codex-modal-brand">
                <span className="codex-modal-app-icon">
                  <img src="/dreamina-logo-192.png" alt="" width="40" height="40" />
                </span>
                <div>
                  <h2 id={titleId}>下载 Dreamina Studio 客户端</h2>
                  <p>PC、Mac、网页与手机端同一账号体系，作品、草稿与积分实时同步</p>
                </div>
              </div>
              <button
                type="button"
                className="codex-modal-close"
                aria-label="关闭下载窗口"
                onClick={handleClose}
              >
                <X size={18} aria-hidden="true" />
              </button>
            </div>

            <div className="codex-modal-tabs" role="tablist" aria-label="客户端平台选择">
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'windows'}
                className={`codex-modal-tab${activeTab === 'windows' ? ' is-active' : ''}`}
                onClick={() => switchTab('windows')}
              >
                <Monitor size={15} aria-hidden="true" />
                <span>Windows (.exe)</span>
                {winVersionLabel ? <em>{winVersionLabel}</em> : null}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'macos'}
                className={`codex-modal-tab${activeTab === 'macos' ? ' is-active' : ''}`}
                onClick={() => switchTab('macos')}
              >
                <AppleBrandIcon size={15} />
                <span>macOS (.dmg)</span>
                {macVersionLabel ? <em>{macVersionLabel}</em> : null}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === 'android'}
                className={`codex-modal-tab${activeTab === 'android' ? ' is-active' : ''}`}
                onClick={() => switchTab('android')}
              >
                <Smartphone size={15} aria-hidden="true" />
                <span>Android (.apk)</span>
                {androidVersionLabel ? <em>{androidVersionLabel}</em> : null}
              </button>
            </div>

            {activeTab === 'windows' || activeTab === 'macos' ? (
              <DesktopPlatformModalBody
                platform={activeTab}
                releaseState={activeTab === 'macos' ? macosRelease : desktopRelease}
                downloadStarted={downloadStarted}
                copiedUrl={copiedUrl}
                onDownload={() => handleDesktopDownload(activeTab, activeTab === 'macos' ? macosRelease : desktopRelease)}
                onCopyLink={handleCopyLink}
                onSwitchTab={switchTab}
              />
            ) : (
              <div className="codex-modal-grid">
                <div className="codex-modal-android-card">
                  <div className="codex-modal-card-top">
                    <span className="codex-modal-badge">
                      <Smartphone size={14} aria-hidden="true" />
                      Android 原生客户端
                    </span>
                    {androidAvailable ? (
                      <span className="codex-modal-version">
                        {androidVersionLabel}
                        {androidSizeLabel ? ` · ${androidSizeLabel}` : ''}
                      </span>
                    ) : (
                      <span className="codex-modal-version is-muted">安装包准备中</span>
                    )}
                  </div>

                  <h3>装进口袋里的 AI 导演工作台</h3>
                  <ul className="codex-modal-perks">
                    <li>
                      <RefreshCw size={14} aria-hidden="true" />
                      <span>安装一次，后续体验升级支持应用内静默热更新</span>
                    </li>
                    <li>
                      <ShieldCheck size={14} aria-hidden="true" />
                      <span>官方签名直链下载，支持 SHA-256 完整性校验</span>
                    </li>
                    <li>
                      <Sparkles size={14} aria-hidden="true" />
                      <span>生成进度、AI 导演分镜与成片下载全端实时同步</span>
                    </li>
                  </ul>

                  {androidNotes.length > 0 ? (
                    <div className="codex-modal-notes">
                      <strong>
                        本次更新
                        {androidPublishedLabel ? ` · ${androidPublishedLabel}` : ''}
                      </strong>
                      <ul>
                        {androidNotes.map((line) => <li key={line}>{line}</li>)}
                      </ul>
                    </div>
                  ) : null}

                  <div className="codex-modal-actions">
                    {androidAvailable && androidDownloadHref ? (
                      <button
                        type="button"
                        className="codex-pill-primary codex-modal-dl-btn"
                        onClick={handleAndroidDownload}
                      >
                        {downloadStarted === 'android' ? <Check size={16} aria-hidden="true" /> : <Download size={16} aria-hidden="true" />}
                        <span>{downloadStarted === 'android' ? '已开始下载 APK 安装包' : `立即下载 Android 版 (${androidVersionLabel || 'APK'})`}</span>
                      </button>
                    ) : (
                      <div className="codex-modal-unavailable">
                        <strong>当前站点尚未上传 APK 安装包</strong>
                        <p>管理员在「后台 → 系统配置 → 客户端更新」发布后，此处会自动显示最新直链；你现在可以直接使用右侧 PWA 添加到手机桌面。</p>
                      </div>
                    )}

                    <button
                      type="button"
                      className="codex-pill-secondary codex-modal-copy-btn"
                      onClick={() => void handleCopyLink(qrTargetUrl)}
                    >
                      {copiedUrl ? <Check size={15} aria-hidden="true" /> : <Copy size={15} aria-hidden="true" />}
                      <span>{copiedUrl ? '链接已复制' : androidAvailable ? '复制下载链接' : '复制网页访问链接'}</span>
                    </button>
                  </div>
                </div>

                <div className="codex-modal-side">
                  <div className="codex-modal-qr-box">
                    <div className="codex-modal-qr-frame">
                      {qrDataUrl ? (
                        <img src={qrDataUrl} alt="手机扫码获取 Dreamina Studio" width="164" height="164" />
                      ) : (
                        <div className="codex-modal-qr-placeholder">生成二维码中…</div>
                      )}
                    </div>
                    <strong>{androidAvailable ? '手机扫码直接下载 APK' : '手机扫码直达移动网页'}</strong>
                    <p>{androidAvailable ? '使用系统相机或浏览器扫码，即刻安装 Android 客户端。' : '在手机浏览器打开即可沉浸体验并一键添加到主屏幕。'}</p>
                  </div>

                  <div className="codex-modal-pwa-box">
                    <div className="codex-modal-pwa-head">
                      <Globe size={15} aria-hidden="true" />
                      <strong>iOS / 浏览器轻量应用（PWA）</strong>
                    </div>
                    {canPwaInstall ? (
                      <>
                        <p>当前浏览器支持一键安装为独立应用窗口，全屏运行、打开即用。</p>
                        <button
                          type="button"
                          className="codex-pill-primary is-compact"
                          onClick={() => {
                            void triggerPwaInstall().then((ok) => {
                              if (ok) onClose();
                            });
                          }}
                        >
                          <Download size={15} aria-hidden="true" />
                          <span>立即安装到桌面</span>
                        </button>
                      </>
                    ) : iosSafari ? (
                      <p className="codex-modal-ios-tip">
                        在 iPhone / iPad Safari 底部轻点
                        <Share size={13} aria-hidden="true" />
                        「分享」，再选择「添加到主屏幕」
                        <SquarePlus size={13} aria-hidden="true" />
                        即可像原生 App 一样全屏使用。
                      </p>
                    ) : (
                      <p>
                        在 iOS Safari 中点击「分享 → 添加到主屏幕」，或在 Chrome / Edge 地址栏点击安装图标即可独立窗口运行。
                      </p>
                    )}
                  </div>
                </div>
              </div>
            )}
          </Motion.div>
        </Motion.div>
      ) : null}
    </AnimatePresence>
  );

  if (typeof document === 'undefined') return null;
  return createPortal(modalContent, document.body);
}
