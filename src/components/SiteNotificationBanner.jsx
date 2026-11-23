import { useEffect, useRef, useState } from 'react';
import { Megaphone, X } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { bannerActionHref, BANNER_CHANGED_EVENT } from '../utils/notificationFormat';
import '../styles/site-notification-banner.css';

export function NotificationBanner({ title, message, actionLabel, actionPath, onDismiss, isDismissing }) {
  const actionHref = bannerActionHref(actionPath);
  const isExternal = actionHref?.startsWith('https:');
  return (
    <div className="site-notification-banner">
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
          disabled={isDismissing} onClick={onDismiss}>
          <X aria-hidden="true" size={18} />
        </button>
      ) : <span className="site-notification-banner-close" aria-hidden="true"><X size={18} /></span>}
    </div>
  );
}

export default function SiteNotificationBanner({ token }) {
  const [banner, setBanner] = useState(null);
  const [revision, setRevision] = useState(0);
  const [isDismissing, setIsDismissing] = useState(false);
  const [failedId, setFailedId] = useState(null);
  const dismissedIds = useRef(new Set());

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
    const id = banner.id;
    setIsDismissing(true);
    setFailedId(null);
    try {
      await apiRequest(`/notifications/banner/${encodeURIComponent(id)}/dismiss`, {
        authToken: token,
        method: 'POST',
        keepalive: true,
      });
      dismissedIds.current.add(id);
      setBanner((current) => (current?.id === id ? null : current));
      setRevision((current) => current + 1);
    } catch {
      setFailedId(id);
    } finally {
      setIsDismissing(false);
    }
  }

  if (!banner) return null;
  return (
    <section aria-label="横幅通知">
      <NotificationBanner {...banner} onDismiss={dismiss} isDismissing={isDismissing} />
      {failedId === banner.id ? <p className="site-notification-banner-error" role="alert">未能保存关闭状态，请重试。</p> : null}
    </section>
  );
}
