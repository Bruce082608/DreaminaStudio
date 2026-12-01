import { useEffect, useState } from 'react';
import { Download, Share, SquarePlus, X } from 'lucide-react';
import {
  canPromptInstall,
  isIosSafari,
  isStandaloneDisplay,
  isTouchPhone,
  onInstallPromptChange,
  promptInstall,
} from '../utils/pwa';
import { isNativeApp } from '../utils/nativeBridge';

const DISMISS_KEY = 'dreamina_studio_install_hint_dismissed_at';
// Ask again a month after "以后再说".
const DISMISS_MS = 30 * 24 * 60 * 60 * 1000;

function wasDismissedRecently() {
  try {
    const at = Number(window.localStorage.getItem(DISMISS_KEY));
    return Number.isFinite(at) && at > 0 && Date.now() - at < DISMISS_MS;
  } catch {
    return false;
  }
}

function rememberDismissal() {
  try {
    window.localStorage.setItem(DISMISS_KEY, String(Date.now()));
  } catch {
    // Hidden for this visit only.
  }
}

/** Phone-only banner that offers to install the site as an app. */
export default function InstallAppHint() {
  const [dismissed, setDismissed] = useState(() => (
    isNativeApp() || isStandaloneDisplay() || !isTouchPhone() || wasDismissedRecently()
  ));
  const [canPrompt, setCanPrompt] = useState(canPromptInstall);
  const iosSafari = isIosSafari();

  useEffect(() => onInstallPromptChange(() => setCanPrompt(canPromptInstall())), []);

  if (dismissed || (!canPrompt && !iosSafari)) return null;

  function close() {
    rememberDismissal();
    setDismissed(true);
  }

  async function install() {
    const accepted = await promptInstall();
    if (accepted) setDismissed(true);
  }

  return (
    <aside className="install-hint studio-layer" role="dialog" aria-label="安装 Dreamina Studio">
      <img className="install-hint-icon" src="/icons/apple-touch-icon.png" alt="" />
      <div className="install-hint-body">
        <strong>装到手机桌面</strong>
        {canPrompt ? (
          <span>全屏打开，随时提交任务、查看进度。</span>
        ) : (
          <span>
            点底部 <Share size={14} aria-label="分享" className="install-hint-glyph" />，
            再选「添加到主屏幕」<SquarePlus size={14} aria-hidden="true" className="install-hint-glyph" />
          </span>
        )}
      </div>
      {canPrompt ? (
        <button type="button" className="install-hint-action" onClick={install}>
          <Download size={15} aria-hidden="true" />
          安装
        </button>
      ) : null}
      <button type="button" className="install-hint-close" onClick={close} aria-label="以后再说">
        <X size={16} aria-hidden="true" />
      </button>
    </aside>
  );
}
