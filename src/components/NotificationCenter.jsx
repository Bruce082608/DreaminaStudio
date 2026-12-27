import { useContext, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  Bell,
  CheckCheck,
  CircleCheck,
  CirclePause,
  CircleX,
  Coins,
  Megaphone,
  Wallet,
  X,
} from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import usePresence from '../hooks/usePresence';
import useMediaQuery from '../hooks/useMediaQuery';
import { PHONE_QUERY } from '../utils/mobileNav';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import { formatUserError } from '../utils/userErrors';
import {
  ACCOUNT_CHANGED_EVENT,
  BANNER_CHANGED_EVENT,
  SITE_CONTROL_EVENT,
  formatNotificationTime,
  formatNotificationTimestamp,
  groupNotifications,
  notificationKind,
} from '../utils/notificationFormat';
import { CREATE_ROUTE, goTo } from '../config/routes';
import { TaskNotificationContext } from '../utils/taskNotification';
import '../styles/notifications.css';

function mergeNotifications(current, incoming) {
  const byId = new Map(current.map((item) => [item.id, item]));
  incoming.forEach((item) => byId.set(item.id, { ...byId.get(item.id), ...item }));
  return [...byId.values()]
    .sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0))
    .slice(0, 100);
}

const ICONS = {
  recharge_pending: Coins,
  recharge_approved: Coins,
  recharge_rejected: Coins,
  low_balance: Wallet,
  task_completed: CircleCheck,
  task_failed: CircleX,
  admin_message: Megaphone,
  provider_alert: AlertTriangle,
  submission_paused: CirclePause,
};

function NotificationIcon({ type, size }) {
  const Icon = ICONS[type] || Bell;
  return <span className="notification-icon" aria-hidden="true"><Icon size={size} /></span>;
}

function NotificationRow({ notification, now, onOpen }) {
  const kind = notificationKind(notification);
  const unread = !notification.readAt;
  return (
    <button
      className={`notification-item tone-${kind.tone} ${unread ? 'is-unread' : ''}`}
      onClick={() => onOpen(notification)}
      type="button"
    >
      <NotificationIcon type={notification.type} size={17} />
      <span className="notification-item-body">
        <span className="notification-item-title">
          {unread ? <span className="notification-sr">未读：</span> : null}
          <strong>{notification.title}</strong>
          {unread ? <i className="notification-dot" aria-hidden="true" /> : null}
        </span>
        {notification.message ? <span className="notification-item-message">{notification.message}</span> : null}
        <span className="notification-item-meta">
          <span>{kind.label}</span>
          <span aria-hidden="true">·</span>
          <time
            dateTime={new Date(Number(notification.createdAt || 0) * 1000).toISOString()}
            title={formatNotificationTimestamp(notification.createdAt)}
          >
            {formatNotificationTime(notification.createdAt, now)}
          </time>
        </span>
      </span>
    </button>
  );
}

function EmptyState({ filter }) {
  return (
    <div className="notification-empty">
      <span aria-hidden="true">{filter === 'unread' ? <CheckCheck size={20} /> : <Bell size={20} />}</span>
      <strong>{filter === 'unread' ? '没有未读通知' : '暂无通知'}</strong>
      <small>{filter === 'unread' ? '新的通知到达时会显示在这里。' : '充值进度、生成结果和系统公告会显示在这里。'}</small>
    </div>
  );
}

export default function NotificationCenter({ auth, onNotification, onOpenNotification }) {
  const [, selectTask] = useContext(TaskNotificationContext);
  const [notifications, setNotifications] = useState([]);
  const [isOpen, setIsOpen] = useState(false);
  // Relative times ("5 分钟前") are measured from when the panel opened.
  const [openedAt, setOpenedAt] = useState(0);
  const [filter, setFilter] = useState('all');
  const [toast, setToast] = useState(null);
  const [error, setError] = useState('');
  const [streamReadyToken, setStreamReadyToken] = useState('');
  const [revision, setRevision] = useState(0);
  const [markingAll, setMarkingAll] = useState(false);
  const cursorRef = useRef(0);
  const centerRef = useRef(null);
  const bellRef = useRef(null);
  const onNotificationRef = useRef(onNotification);
  const onOpenNotificationRef = useRef(onOpenNotification);

  const visibleNotifications = useMemo(
    () => (streamReadyToken === auth?.token ? notifications : []),
    [auth?.token, notifications, streamReadyToken],
  );
  const visibleToast = !isOpen && streamReadyToken === auth?.token ? toast : null;
  // The panel and the toast animate out before unmounting; the toast keeps
  // showing the last notification while it leaves.
  const panelRef = useRef(null);
  const panel = usePresence(isOpen, panelRef);
  const toastRef = useRef(null);
  const toastPresence = usePresence(Boolean(visibleToast), toastRef);
  const [shownToast, setShownToast] = useState(null);
  if (visibleToast && visibleToast !== shownToast) setShownToast(visibleToast);
  const unreadCount = useMemo(
    () => visibleNotifications.filter((item) => !item.readAt).length,
    [visibleNotifications],
  );
  const groups = useMemo(
    () => groupNotifications(
      filter === 'unread' ? visibleNotifications.filter((item) => !item.readAt) : visibleNotifications,
      openedAt,
    ),
    [filter, openedAt, visibleNotifications],
  );

  const isPhone = useMediaQuery(PHONE_QUERY);
  // Close on a tap/click outside or Escape, like the account menu.
  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!centerRef.current?.contains(event.target) && !panelRef.current?.contains(event.target)) {
        setIsOpen(false);
      }
    };
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return;
      setIsOpen(false);
      bellRef.current?.focus();
    };
    const removeBackHandler = registerNativeBackHandler(() => {
      setIsOpen(false);
      return true;
    });
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      removeBackHandler();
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
    const controller = new AbortController();
    const activeToken = auth.token;

    cursorRef.current = 0;

    apiRequest('/notifications?limit=100', {
      authToken: auth.token, signal: controller.signal,
      requestPolicy: { requestLabel: '读取通知', timeoutMs: 12000, maxRetries: 1, retryDelayMs: 500 },
    })
      .then((items) => {
        if (controller.signal.aborted) return;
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
        if (!controller.signal.aborted) setError(requestError.message);
      });

    return () => controller.abort();
  }, [auth?.token, revision]);

  useEffect(() => {
    if (!auth?.token || streamReadyToken !== auth.token) return undefined;
    let cancelled = false;
    let activeController = null;
    let reconnectTimer = null;
    let finishReconnect;

    function acceptNotification(notification) {
      if (!notification?.id) return;
      cursorRef.current = Math.max(cursorRef.current, Number(notification.createdAt || 0));
      setNotifications((current) => mergeNotifications(current, [notification]));
      if (!panelRef.current) setToast(notification);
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
          if (cancelled) break;
          setError((message) => message === '通知连接正在重试' ? '' : message);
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
              const lines = block.split('\n');
              if (lines.includes('event: account')) {
                window.dispatchEvent(new Event(ACCOUNT_CHANGED_EVENT));
                boundary = buffer.indexOf('\n\n');
                continue;
              }
              if (lines.includes('event: banner')) {
                window.dispatchEvent(new Event(BANNER_CHANGED_EVENT));
                boundary = buffer.indexOf('\n\n');
                continue;
              }
              const data = lines
                .filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trim())
                .join('\n');
              if (data) {
                try {
                  const value = JSON.parse(data);
                  if (lines.includes('event: control')) {
                    if (!value.paused) setToast(current => current?.type === 'submission_paused' ? null : current);
                    window.dispatchEvent(new CustomEvent(SITE_CONTROL_EVENT, { detail: value }));
                  } else {
                    acceptNotification(value);
                  }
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
            finishReconnect = resolve;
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
      finishReconnect?.();
    };
  }, [auth?.token, streamReadyToken]);

  useEffect(() => {
    if (!toast) return undefined;
    const timer = window.setTimeout(() => setToast(null), 10000);
    return () => window.clearTimeout(timer);
  }, [toast]);

  async function markRead(notification) {
    setToast((current) => (current?.id === notification.id ? null : current));
    setIsOpen(false);
    let nextNotification = notification;
    if (!notification.readAt) {
      try {
        nextNotification = await apiRequest(`/notifications/${encodeURIComponent(notification.id)}/read`, {
          method: 'POST',
          authToken: auth?.token,
          requestPolicy: { requestLabel: '标记已读', timeoutMs: 5000 },
        });
        setNotifications((current) => mergeNotifications(current, [nextNotification]));
      } catch (requestError) {
        setError(requestError.message);
      }
    }
    if (!centerRef.current?.isConnected) return;
    const handled = onOpenNotificationRef.current?.(nextNotification);
    if (handled) return;
    if (nextNotification.actionPath === CREATE_ROUTE && nextNotification.entityId
      && ['task_completed', 'task_failed'].includes(nextNotification.type)) {
      selectTask?.({ userId: auth.user.id, id: nextNotification.entityId,
        status: nextNotification.type === 'task_completed' ? 'completed' : 'failed' });
    }
    if (nextNotification.actionPath) goTo(nextNotification.actionPath);
  }

  async function markAllRead() {
    if (markingAll) return;
    setMarkingAll(true);
    const visibleIds = new Set(visibleNotifications.map((item) => item.id));
    try {
      await apiRequest('/notifications/read-all', {
        method: 'POST',
        authToken: auth?.token,
        requestPolicy: { requestLabel: '标记全部已读', timeoutMs: 8000 },
      });
      const readAt = Date.now() / 1000;
      setNotifications((current) => current.map((item) => (
        item.readAt || !visibleIds.has(item.id) ? item : { ...item, readAt }
      )));
      setToast((current) => visibleIds.has(current?.id) ? null : current);
      setError('');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setMarkingAll(false);
    }
  }

  function togglePanel() {
    setToast(null);
    setOpenedAt(Date.now());
    setIsOpen((current) => !current);
  }

  const toastKind = shownToast ? notificationKind(shownToast) : null;

  return (
    <div className="notification-center" ref={centerRef}>
      <button
        ref={bellRef}
        aria-expanded={isOpen}
        aria-label={`通知${unreadCount ? `，${unreadCount}条未读` : ''}`}
        className={`notification-bell ${unreadCount ? 'has-unread' : ''}`}
        onClick={togglePanel}
        title="通知"
        type="button"
      >
        <Bell size={18} />
        {unreadCount ? <span key={unreadCount > 99 ? '99+' : unreadCount}>{unreadCount > 99 ? '99+' : unreadCount}</span> : null}
      </button>

      {(() => {
        const panelNode = panel.rendered ? (
          <div className="notification-panel" data-state={panel.state} inert={panel.closing} ref={panelRef} role="dialog" aria-label="通知">
            <div className="notification-panel-head">
              <div className="notification-panel-title">
                <strong>通知</strong>
                <span>{unreadCount ? `${unreadCount} 条未读` : '全部已读'}</span>
              </div>
              <div className="notification-panel-actions">
                {unreadCount ? (
                  <button className="notification-text-button" onClick={markAllRead} disabled={markingAll} type="button">
                    <CheckCheck size={15} />全部已读
                  </button>
                ) : null}
                <button className="notification-close" aria-label="关闭通知" onClick={() => {
                  setIsOpen(false);
                  bellRef.current?.focus();
                }} title="关闭" type="button">
                  <X size={16} />
                </button>
              </div>
            </div>
            <div className="notification-tabs" role="tablist" aria-label="筛选通知">
              {[['all', '全部'], ['unread', '未读']].map(([key, label]) => (
                <button
                  aria-selected={filter === key}
                  className={filter === key ? 'active' : ''}
                  key={key}
                  onClick={() => setFilter(key)}
                  role="tab"
                  type="button"
                >
                  {label}
                  {key === 'unread' && unreadCount ? <small>{unreadCount > 99 ? '99+' : unreadCount}</small> : null}
                </button>
              ))}
            </div>
            {error ? (
              <div className="notification-error" role="alert">
                <AlertTriangle size={14} />{formatUserError(error)}
                {streamReadyToken !== auth?.token ? (
                  <button className="notification-text-button" type="button" onClick={() => {
                    setError('');
                    setRevision((value) => value + 1);
                  }}>重新加载</button>
                ) : null}
              </div>
            ) : null}
            <div className="notification-list">
              {streamReadyToken !== auth?.token ? (
                error ? null : <div className="notification-empty" role="status">正在读取通知…</div>
              ) : groups.length === 0 ? <EmptyState filter={filter} /> : groups.map((group) => (
                <section className="notification-group" key={group.key} aria-label={group.label}>
                  <h3>{group.label}</h3>
                  {group.items.map((notification) => (
                    <NotificationRow key={notification.id} notification={notification} now={openedAt} onOpen={markRead} />
                  ))}
                </section>
              ))}
            </div>
          </div>
        ) : null;
        return panelNode && isPhone ? createPortal(panelNode, document.body) : panelNode;
      })()}

      {!isOpen && toastPresence.rendered && shownToast ? createPortal(
        <div className={`notification-toast tone-${toastKind.tone}`} data-state={toastPresence.state} inert={toastPresence.closing}
          ref={toastRef} role="alert" aria-live="assertive">
          <NotificationIcon type={shownToast.type} size={18} />
          <div>
            <strong>{shownToast.title}</strong>
            {shownToast.message ? <p>{shownToast.message}</p> : null}
            <button onClick={() => markRead(shownToast)} type="button">立即查看</button>
          </div>
          <button className="notification-close" aria-label="关闭通知" onClick={() => setToast(null)} type="button">
            <X size={15} />
          </button>
        </div>,
        document.body,
      ) : null}
    </div>
  );
}
