import { useEffect, useId, useRef, useState } from 'react';
import QRCode from 'qrcode';
import { Check, ChevronDown, Download, Link2, Monitor, Smartphone, X } from 'lucide-react';
import { AppleBrandIcon } from '../StudioIcons';
import '../../styles/download-modal.css';

const platforms = [
  { id: 'windows', label: 'Windows', icon: Monitor },
  { id: 'macos', label: 'macOS', icon: AppleBrandIcon },
  { id: 'android', label: 'Android', icon: Smartphone },
];

function MobileOptions({ release, onClose }) {
  const [qr, setQr] = useState('');
  const { qrTargetUrl, available, canPwaInstall, triggerPwaInstall } = release;
  const loopback = /^https?:\/\/(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?(?:\/|$)/i.test(qrTargetUrl);
  useEffect(() => {
    if (loopback || !qrTargetUrl) return undefined;
    let active = true;
    QRCode.toDataURL(qrTargetUrl, { width: 256, margin: 3 })
      .then(url => { if (active) setQr(url); })
      .catch(() => { if (active) setQr(''); });
    return () => { active = false; };
  }, [qrTargetUrl, loopback]);

  return (
    <div className="download-mobile">
      {!loopback && qr && <img width="112" height="112" src={qr} alt="手机扫码获取梦之镜" />}
      <div>
        {loopback ? <strong>当前预览仅限本机使用</strong> : qr && <strong>{available ? '扫码下载 APK' : '扫码打开网页版'}</strong>}
        {canPwaInstall ? (
          <button type="button" onClick={async () => { if (await triggerPwaInstall()) onClose(); }}>安装网页版到桌面</button>
        ) : <p>iOS：在 Safari 中选择「分享 → 添加到主屏幕」。</p>}
      </div>
    </div>
  );
}

function ReleasePanel({ platform, release, onClose, onStart }) {
  const [feedback, setFeedback] = useState('');
  const android = platform.id === 'android';
  const available = release.available && Boolean(release.downloadHref);
  const link = available ? release.absoluteDownloadUrl : android ? release.qrTargetUrl : '';
  const system = {
    windows: 'Windows 10 / 11 · 64 位',
    macos: `macOS 12+ · ${release.archLabel}`,
    android: 'Android',
  }[platform.id];
  const notes = release.release?.releaseNotes?.trim();
  const checksum = release.release?.sha256;

  useEffect(() => {
    if (!feedback || feedback === '请手动复制') return;
    const timer = setTimeout(() => setFeedback(''), 2600);
    return () => clearTimeout(timer);
  }, [feedback]);

  function download() {
    const started = android ? release.triggerApkDownload() : release.triggerDownload();
    if (started) setFeedback('已开始下载');
  }

  async function copyLink() {
    try {
      await navigator.clipboard.writeText(link);
      setFeedback('已复制链接');
    } catch {
      setFeedback('请手动复制');
    }
  }

  if (release.loading) return <p className="download-info" role="status">正在获取版本…</p>;

  return (
    <>
      <p className="download-info" role={release.failed ? 'alert' : undefined}>
        {available ? [system, release.versionLabel, release.sizeLabel].filter(Boolean).join(' · ')
          : release.failed ? `暂时无法获取 ${platform.label} 版本信息。` : `${platform.label} 安装包暂未发布，可先使用网页版。`}
        {release.failed && <button className="download-retry" type="button" onClick={release.retry}>重新获取</button>}
      </p>
      {android && <MobileOptions release={release} onClose={onClose} />}
      <div className="download-actions">
        {!available && (
          <button type="button" className="download-now" onClick={() => { onClose(); onStart(); }}>使用网页版</button>
        )}
        {available && (
          <button type="button" className="download-now" onClick={download}>
            {feedback === '已开始下载' ? <><Check size={18} />已开始下载</> : (
              <><Download size={18} />下载 {platform.label} 版 <small>{release.formatExt || '.apk'}</small></>
            )}
          </button>
        )}
        {link && (
          <button type="button" className="download-link" onClick={copyLink}
            aria-label={available ? '复制下载链接' : '复制网页链接'} title={available ? '复制下载链接' : '复制网页链接'}>
            {feedback === '已复制链接' ? <Check size={19} /> : <Link2 size={19} />}
          </button>
        )}
        <span role="status">{feedback}</span>
      </div>
      {feedback === '请手动复制' && <input className="download-url" readOnly value={link} aria-label="请手动复制链接" onFocus={event => event.target.select()} />}
      {available && (notes || checksum || release.publishedLabel) && (
        <details className="download-details">
          <summary>版本详情 <ChevronDown size={14} /></summary>
          {release.publishedLabel && <time>{release.publishedLabel}</time>}
          {notes && <p>{notes}</p>}
          {checksum && <code>SHA-256: {checksum}</code>}
        </details>
      )}
    </>
  );
}

export default function AppDownloadModal({ initialTab, onClose, onStart, appRelease, desktopRelease, macosRelease }) {
  const [selected, setSelected] = useState(initialTab);
  const dialog = useRef(null);
  const id = useId();
  const platform = platforms.find(item => item.id === selected);
  const releases = { windows: desktopRelease, macos: macosRelease, android: appRelease };

  useEffect(() => {
    const element = dialog.current;
    element.showModal();
    return () => element.close();
  }, []);

  function navigateTabs(event) {
    const index = platforms.indexOf(platform);
    const next = { ArrowLeft: index - 1, ArrowRight: index + 1, Home: 0, End: platforms.length - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    const tab = platforms[(next + platforms.length) % platforms.length];
    setSelected(tab.id);
    document.getElementById(`${id}-${tab.id}`).focus();
  }

  return (
    <dialog ref={dialog} className="codex-download-modal" aria-labelledby={id} onCancel={onClose}
      onClick={event => { if (event.target === dialog.current) onClose(); }}>
      <div>
        <header className="download-banner">
          <h2 id={id}><span>梦之镜</span>下载客户端</h2>
          <button type="button" className="download-close" aria-label="关闭下载窗口" onClick={onClose}><X size={18} /></button>
        </header>
        <div className="download-body">
          <div className="download-tabs" role="tablist" aria-label="客户端平台选择" onKeyDown={navigateTabs}>
            {platforms.map(({ id: key, label, icon: Icon }) => (
              <button key={key} type="button" id={`${id}-${key}`} role="tab" aria-selected={selected === key}
                tabIndex={selected === key ? 0 : -1} aria-controls={`${id}-panel`} onClick={() => setSelected(key)}>
                <Icon size={17} aria-hidden="true" />{label}
              </button>
            ))}
          </div>
          <div role="tabpanel" id={`${id}-panel`} aria-labelledby={`${id}-${selected}`}>
            <ReleasePanel key={selected} platform={platform} release={releases[selected]} onClose={onClose} onStart={onStart} />
          </div>
        </div>
      </div>
    </dialog>
  );
}
