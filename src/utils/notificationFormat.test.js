import assert from 'node:assert/strict';
import test from 'node:test';
import {
  formatNotificationTime,
  formatNotificationTimestamp,
  groupNotifications,
  notificationDay,
  notificationKind,
} from './notificationFormat.js';

// Local time, like the viewer's browser: 2026-11-20 16:50.
const now = new Date(2026, 10, 20, 16, 50, 0).getTime();
const at = (...parts) => new Date(...parts).getTime() / 1000;

test('recent rows read as relative time, older rows as clock or date', () => {
  assert.equal(formatNotificationTime(at(2026, 10, 20, 16, 49, 40), now), '刚刚');
  assert.equal(formatNotificationTime(at(2026, 10, 20, 16, 45, 0), now), '5 分钟前');
  assert.equal(formatNotificationTime(at(2026, 10, 20, 9, 5, 0), now), '09:05');
  assert.equal(formatNotificationTime(at(2026, 10, 19, 23, 59, 0), now), '23:59');
  assert.equal(formatNotificationTime(at(2026, 9, 25, 19, 39, 0), now), '10月25日 19:39');
  assert.equal(formatNotificationTime(at(2025, 11, 31, 8, 0, 0), now), '2025年12月31日 08:00');
  assert.equal(formatNotificationTimestamp(at(2026, 8, 17, 10, 18, 0)), '2026年9月17日 10:18');
});

test('day groups follow the calendar, not 24-hour windows', () => {
  assert.equal(notificationDay(at(2026, 10, 20, 0, 0, 1), now), 'today');
  assert.equal(notificationDay(at(2026, 10, 19, 0, 0, 1), now), 'yesterday');
  assert.equal(notificationDay(at(2026, 10, 18, 23, 59, 0), now), 'earlier');
  const groups = groupNotifications([
    { id: 'a', createdAt: at(2026, 10, 20, 16, 45, 0) },
    { id: 'b', createdAt: at(2026, 10, 19, 8, 0, 0) },
    { id: 'c', createdAt: at(2026, 9, 25, 19, 39, 0) },
    { id: 'd', createdAt: at(2026, 8, 17, 10, 18, 0) },
  ], now);
  assert.deepEqual(groups.map((group) => [group.label, group.items.map((item) => item.id)]),
    [['今天', ['a']], ['昨天', ['b']], ['更早', ['c', 'd']]]);
  assert.deepEqual(groupNotifications([], now), []);
});

test('each notification type gets a category and colour; unknown types fall back to severity', () => {
  assert.deepEqual(notificationKind({ type: 'recharge_pending', severity: 'urgent' }), { label: '充值审核', tone: 'warm' });
  assert.deepEqual(notificationKind({ type: 'task_failed', severity: 'warning' }), { label: '生成任务', tone: 'danger' });
  assert.deepEqual(notificationKind({ type: 'admin_message', severity: 'info' }), { label: '公告', tone: 'brand' });
  assert.deepEqual(notificationKind({ type: 'new_kind', severity: 'urgent' }), { label: '通知', tone: 'danger' });
  assert.deepEqual(notificationKind({}), { label: '通知', tone: 'neutral' });
});
