import { CREATE_ROUTE, CREDITS_ROUTE, PROFILE_ROUTE } from '../config/routes';

// Display rules for the notification panel: what kind of notice a row is, how
// its time reads, and the day groups the list is split into.

const MINUTE = 60 * 1000;
const HOUR = 60 * MINUTE;

export const BANNER_CHANGED_EVENT = 'dreamina:notification-banner-changed';
export const ACCOUNT_CHANGED_EVENT = 'dreamina:account-changed';
export const SITE_CONTROL_EVENT = 'dreamina:site-control';

export function currentSiteControl(previous, next) {
  const version = value => Math.max(value?.updatedAt || 0, value?.registrationUpdatedAt || 0, value?.rechargeUpdatedAt || 0);
  return version(previous) > version(next) ? previous : next;
}
export const BANNER_MESSAGE_LIMIT = 160;

export function bannerActionHref(path) {
  if ([CREATE_ROUTE, CREDITS_ROUTE, PROFILE_ROUTE].includes(path)) return path;
  if (!path || !/^https:\/\//i.test(path) || /[\\\s]/u.test(path)) return null;
  try {
    const url = new URL(path);
    return url.hostname && !url.username && !url.password ? url.href : null;
  } catch {
    return null;
  }
}

// type -> [short category label, colour tone]. Tones map to the studio palette:
// success green, warm amber (needs attention), danger red, brand indigo.
const KINDS = {
  recharge_pending: ['充值审核', 'warm'],
  recharge_approved: ['充值', 'success'],
  recharge_rejected: ['充值', 'warm'],
  low_balance: ['余额提醒', 'warm'],
  task_completed: ['生成任务', 'success'],
  task_failed: ['生成任务', 'danger'],
  admin_message: ['公告', 'brand'],
  provider_alert: ['服务告警', 'danger'],
  submission_paused: ['系统', 'warm'],
};

const SEVERITY_TONES = { success: 'success', warning: 'warm', urgent: 'danger', info: 'brand' };

/** `{ label, tone }` for a notification row. */
export function notificationKind(notification) {
  const known = KINDS[notification?.type];
  if (known) return { label: known[0], tone: known[1] };
  return { label: '通知', tone: SEVERITY_TONES[notification?.severity] || 'neutral' };
}

function toDate(seconds) {
  return new Date(Number(seconds || 0) * 1000);
}

function startOfDay(date) {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

function clock(date) {
  return `${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`;
}

/** 'today' | 'yesterday' | 'earlier', by the viewer's calendar day. */
export function notificationDay(createdAt, now = Date.now()) {
  const day = startOfDay(toDate(createdAt));
  const today = startOfDay(new Date(now));
  if (day >= today) return 'today';
  // Calendar arithmetic, so a daylight-saving day still counts as one day.
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  return day >= startOfDay(yesterday) ? 'yesterday' : 'earlier';
}

/**
 * Short time for a row. The day group already says 今天 / 昨天, so those rows
 * only need the clock; older rows carry their date.
 */
export function formatNotificationTime(createdAt, now = Date.now()) {
  const date = toDate(createdAt);
  const elapsed = now - date.getTime();
  const day = notificationDay(createdAt, now);
  if (day === 'today') {
    if (elapsed < MINUTE) return '刚刚';
    if (elapsed < HOUR) return `${Math.floor(elapsed / MINUTE)} 分钟前`;
    return clock(date);
  }
  if (day === 'yesterday') return clock(date);
  const sameYear = date.getFullYear() === new Date(now).getFullYear();
  return `${sameYear ? '' : `${date.getFullYear()}年`}${date.getMonth() + 1}月${date.getDate()}日 ${clock(date)}`;
}

/** Full timestamp for the tooltip, e.g. 2026年11月20日 16:45. */
export function formatNotificationTimestamp(createdAt) {
  const date = toDate(createdAt);
  return `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${clock(date)}`;
}

const DAY_LABELS = { today: '今天', yesterday: '昨天', earlier: '更早' };

/** Newest-first notifications split into 今天 / 昨天 / 更早; empty groups are left out. */
export function groupNotifications(notifications, now = Date.now()) {
  const groups = [];
  for (const notification of notifications) {
    const key = notificationDay(notification.createdAt, now);
    let group = groups.find((item) => item.key === key);
    if (!group) {
      group = { key, label: DAY_LABELS[key], items: [] };
      groups.push(group);
    }
    group.items.push(notification);
  }
  const order = Object.keys(DAY_LABELS);
  return groups.sort((left, right) => order.indexOf(left.key) - order.indexOf(right.key));
}
