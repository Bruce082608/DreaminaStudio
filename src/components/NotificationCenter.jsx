import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, Bell, CheckCheck, CircleCheck, Coins, Megaphone, X } from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { formatDate } from '../utils/formatters';
import { goTo } from '../config/routes';
import '../styles/notifications.css';

function mergeNotifications(current, incoming) {
  const byId = new Map(current.map((item) => [item.id, item]));
  incoming.forEach((item) => byId.set(item.id, { ...byId.get(item.id), ...item }));
  return [...byId.values()]
    .sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0))
    .slice(0, 100);
}

function notificationIcon(type) {
  if (type === 'recharge_pending' || type === 'recharge_approved' || type === 'low_balance') return Coins;
  if (type === 'task_completed') return CircleCheck;
  if (type === 'admin_message') return Megaphone;
  return AlertTriangle;
}

export default function NotificationCenter({ auth, onNotification, onOpenNotification }) {
  const [notifications, setNotifications] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  const [toast, setToast] = useState(null);
  const [error, setError] = useState('');
  const [streamReadyToken, setStreamReadyToken] = useState('');
  const cursorRef = useRef(0);
  const centerRef = useRef(null);
  const bellRef = useRef(null);
  const onNotificationRef = useRef(onNotification);
  const onOpenNotificationRef = useRef(onOpenNotification);

  const visibleNotifications = useMemo(
    () => (streamReadyToken === auth?.token ? notifications : []),
    [auth?.token, notifications, streamReadyToken],
  );
  const visibleToast = streamReadyToken === auth?.token ? toast : null;
  const unreadCount = useMemo(
    () => visibleNotifications.filter((item) => !item.readAt).length,
    [visibleNotifications],
  );

  // Close on a tap/click outside or Escape, like the account menu.
  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!centerRef.current?.contains(event.target)) setIsOpen(false);
    };
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return;
      setIsOpen(false);
      bellRef.current?.focus();
    };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);

  useEffect(() => {
    onNotificationRef.current = onNotification;
    onOpenNotificationRef.current = onOpenNotification;
  }, [onNotification, onOpenNotification]);

  useEffect(() => {
    if (!auth?.token) return undefined;
    let isMounted = true;
    const activeToken = auth.token;

    cursorRef.current = 0;

    apiRequest('/notifications?limit=100', { authToken: auth.token })
      .then((items) => {
        if (!isMounted) return;
        const nextItems = Array.isArray(items) ? items : [];
        setNotifications(nextItems);
        cursorRef.current = Math.max(
          cursorRef.current,
          ...nextItems.map((item) => Number(item.createdAt || 0)),
        );
        setToast(null);
        setError('');
        setStreamReadyToken(activeToken);
      })
      .catch((requestError) => {
        if (isMounted) setError(requestError.message);
      });

    return () => {
      isMounted = false;
    };
  }, [auth?.token]);

  useEffect(() => {
    if (!auth?.token || streamReadyToken !== auth.token) return undefined;
    let cancelled = false;
    let activeController = null;
    let reconnectTimer = null;

    function acceptNotification(notification) {
      if (!notification?.id) return;
      cursorRef.current = Math.max(cursorRef.current, Number(notification.createdAt || 0));
      setNotifications((current) => mergeNotifications(current, [notification]));
      setToast(notification);
      setError('');
      onNotificationRef.current?.(notification);
    }

    async function connect() {
      while (!cancelled) {
        activeController = new AbortController();
        try {
          const response = await fetch(
            `${API_BASE_URL}/notifications/stream?after=${encodeURIComponent(cursorRef.current)}`,
            {
              headers: { Authorization: `Bearer ${auth.token}` },
              signal: activeController.signal,
              cache: 'no-store',
            },
          );
          if (!response.ok || !response.body) {
            throw new Error(`通知连接失败：${response.status}`);
          }
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = '';
          while (!cancelled) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
            let boundary = buffer.indexOf('\n\n');
            while (boundary >= 0) {
              const block = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              const data = block
                .split('\n')
                .filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trim())
                .join('\n');
              if (data) {
                try {
                  acceptNotification(JSON.parse(data));
                } catch {
                  // Ignore malformed events and keep the stream alive.
                }
              }
              boundary = buffer.indexOf('\n\n');
            }
          }
        } catch (streamError) {
          if (!cancelled && streamError.name !== 'AbortError') {
            setError('通知连接正在重试');
          }
        }
        if (!cancelled) {
          await new Promise((resolve) => {
            reconnectTimer = window.setTimeout(resolve, 2000);
          });
        }
      }
    }

    connect();
    return () => {
      cancelled = true;
      activeController?.abort();
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
    };
  }, [auth?.token, streamReadyToken]);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = window.setTimeout(() => setToast(null), 10000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  async function markRead(notification) {
    let nextNotification = notification;
    if (!notification.readAt) {
      try {
        nextNotification = await apiRequest(`/notifications/${encodeURIComponent(notification.id)}/read`, {
          method: 'POST',
          authToken: auth?.token,
        });
        setNotifications((current) => mergeNotifications(current, [nextNotification]));
      } catch (requestError) {
        setError(requestError.message);
      }
    }
    setToast((current) => (current?.id === notification.id ? null : current));
    setIsOpen(false);
    const handled = onOpenNotificationRef.current?.(nextNotification);
    if (!handled && nextNotification.actionPath) goTo(nextNotification.actionPath);
  }

  async function markAllRead() {
    try {
      await apiRequest('/notifications/read-all', {
        method: 'POST',
        authToken: auth?.token,
      });
      const readAt = Date.now() / 1000;
      setNotifications((current) => current.map((item) => (
        item.readAt ? item : { ...item, readAt }
      )));
      setToast(null);
      setError('');
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  return (
    <div className="notification-center" ref={centerRef}>
      <button
        ref={bellRef}
        aria-expanded={isOpen}
        aria-label={`通知${unreadCount ? `，${unreadCount}条未读` : ''}`}
        className={`notification-bell ${unreadCount ? 'has-unread' : ''}`}
        onClick={() => setIsOpen((current) => !current)}
        title="通知"
        type="button"
      >
        <Bell size={18} />
        {unreadCount ? <span>{unreadCount > 99 ? '99+' : unreadCount}</span> : null}
      </button>

      {isOpen ? (
        <div className="notification-panel">
          <div className="notification-panel-head">
            <div>
              <strong>通知</strong>
              <span>{unreadCount} 条未读</span>
            </div>
            <div>
              <button onClick={markAllRead} disabled={!unreadCount} title="全部已读" type="button">
                <CheckCheck size={16} />
              </button>
              <button onClick={() => setIsOpen(false)} title="关闭通知" type="button">
                <X size={16} />
              </button>
            </div>
          </div>
          {error ? <p className="notification-error">{formatUserError(error)}</p> : null}
          <div className="notification-list">
            {visibleNotifications.length === 0 ? <p className="notification-empty">暂无通知</p> : null}
            {visibleNotifications.map((notification) => {
              const Icon = notificationIcon(notification.type);
              return (
                <button
                  className={`${notification.readAt ? 'read' : 'unread'} ${notification.severity}`}
                  key={notification.id}
                  onClick={() => markRead(notification)}
                  type="button"
                >
                  <span><Icon size={16} /></span>
                  <div>
                    <strong>{notification.title}</strong>
                    <p>{notification.message}</p>
                    <small>{formatDate(notification.createdAt)}</small>
                  </div>
                </button>
              );
            })}
          </div>
        </div>
      ) : null}

      {visibleToast ? (
        <div className={`notification-toast ${visibleToast.severity}`} role="alert" aria-live="assertive">
          <span>{visibleToast.type.startsWith('recharge_') ? <Coins size={19} /> : <Bell size={19} />}</span>
          <div>
            <strong>{visibleToast.title}</strong>
            <p>{visibleToast.message}</p>
            <button onClick={() => markRead(visibleToast)} type="button">立即查看</button>
          </div>
          <button aria-label="关闭通知" onClick={() => setToast(null)} type="button">
            <X size={15} />
          </button>
        </div>
      ) : null}
    </div>
  );
}
