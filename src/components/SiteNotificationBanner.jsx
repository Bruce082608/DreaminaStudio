import { useEffect, useRef, useState } from 'react';
import { Megaphone, X } from 'lucide-react';
import { apiRequest } from '../utils/api';
import usePresence from '../hooks/usePresence';
import { bannerActionHref, BANNER_CHANGED_EVENT } from '../utils/notificationFormat';
import '../styles/site-notification-banner.css';

export function NotificationBanner({ title, message, actionLabel, actionPath, bannerColor, onDismiss }) {
  const actionHref = bannerActionHref(actionPath);
  const isExternal = actionHref?.startsWith('https:');
  const hasCustomColor = /^#[0-9a-f]{6}$/i.test(bannerColor);
  return (
    <div className={`site-notification-banner${hasCustomColor ? ' has-custom-color' : ''}`}
      style={hasCustomColor ? { '--site-notification-banner-color': bannerColor } : undefined}>
      <div className="site-notification-banner-content">
        <Megaphone className="site-notification-banner-icon" aria-hidden="true" size={17} />
        <div className="site-notification-banner-text" role={onDismiss ? 'status' : undefined}>
          <strong>{title}</strong>
          <span>{message}</span>
        </div>
        {actionLabel && actionHref ? (
          onDismiss ? (
            <a className="site-notification-banner-action" href={actionHref}
              target={isExternal ? '_blank' : undefined} rel={isExternal ? 'noopener noreferrer' : undefined}>
              {actionLabel}
            </a>
          ) : <span className="site-notification-banner-action">{actionLabel}</span>
        ) : null}
      </div>
      {onDismiss ? (
        <button className="site-notification-banner-close" type="button" aria-label="关闭横幅通知"
          onClick={onDismiss}>
          <X aria-hidden="true" size={18} />
        </button>
      ) : <span className="site-notification-banner-close" aria-hidden="true"><X size={18} /></span>}
    </div>
  );
}

export default function SiteNotificationBanner({ token }) {
  const [banner, setBanner] = useState(null);
  const [revision, setRevision] = useState(0);
  const [failedId, setFailedId] = useState(null);
  const dismissedIds = useRef(new Set());
  // The banner folds open when it arrives and folds shut when dismissed,
  // showing the last banner while it closes.
  const shellRef = useRef(null);
  const presence = usePresence(Boolean(banner), shellRef);
  const [shownBanner, setShownBanner] = useState(null);
  if (banner && banner !== shownBanner) setShownBanner(banner);

  useEffect(() => {
    function reload() {
      setRevision((current) => current + 1);
    }
    window.addEventListener(BANNER_CHANGED_EVENT, reload);
    window.addEventListener('focus', reload);
    window.addEventListener('online', reload);
    return () => {
      window.removeEventListener(BANNER_CHANGED_EVENT, reload);
      window.removeEventListener('focus', reload);
      window.removeEventListener('online', reload);
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest('/notifications/banner', { authToken: token, cache: 'no-store', signal: controller.signal })
      .then((nextBanner) => {
        if (!controller.signal.aborted) {
          setBanner(nextBanner?.id && !dismissedIds.current.has(nextBanner.id) ? nextBanner : null);
        }
      })
      .catch(() => {
        // Keep the current banner if reconnecting.
      });
    return () => controller.abort();
  }, [token, revision]);

  async function dismiss() {
    const closingBanner = banner;
    const { id } = closingBanner;
    if (dismissedIds.current.has(id)) return;

    // Hide immediately and ignore stale fetches while the dismissal is being saved.
    dismissedIds.current.add(id);
    setBanner(null);
    setFailedId(null);
    try {
      await apiRequest(`/notifications/banner/${encodeURIComponent(id)}/dismiss`, {
        authToken: token,
        method: 'POST',
        keepalive: true,
        requestPolicy: { timeoutMs: 10000 },
      });
      setRevision((current) => current + 1);
    } catch {
      dismissedIds.current.delete(id);
      setBanner((current) => current || closingBanner);
      setFailedId(id);
    }
  }

  if (!presence.rendered || !shownBanner) return null;
  return (
    <section aria-label="横幅通知" className="site-notification-banner-shell" data-state={presence.state}
      inert={presence.closing} ref={shellRef}>
      <div className="site-notification-banner-fold">
        <NotificationBanner {...shownBanner} onDismiss={dismiss} />
        {failedId === shownBanner.id ? <p className="site-notification-banner-error" role="alert">未能保存关闭状态，请重试。</p> : null}
      </div>
    </section>
  );
}
