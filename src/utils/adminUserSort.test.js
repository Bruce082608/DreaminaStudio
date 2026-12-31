import assert from 'node:assert/strict';
import test from 'node:test';
import { DEFAULT_USER_SORT, nextUserSort, sortAdminUsers } from './adminUserSort.js';

const users = [
  { id: 'a', creditBalance: 30, lifetimeRechargeCny: 0, rechargeCount: 0, createdAt: 300, lastActiveAt: 900 },
  { id: 'b', creditBalance: 200, lifetimeRechargeCny: 50.8, rechargeCount: 3, createdAt: 200, lastActiveAt: null, lastLoginAt: 950 },
  { id: 'c', creditBalance: 6, lifetimeRechargeCny: 16.9, rechargeCount: 4, createdAt: 100 },
  { id: 'd', creditBalance: 200, lifetimeRechargeCny: 16.9, rechargeCount: 2, createdAt: 400, lastActiveAt: 100 },
];
const ids = (list) => list.map((user) => user.id);

test('defaults to newest registration first', () => {
  assert.deepEqual(ids(sortAdminUsers(users)), ['d', 'a', 'b', 'c']);
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'createdAt', direction: 'asc' })), ['c', 'b', 'a', 'd']);
});

test('sorts credits both ways and keeps ties in API order', () => {
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'credits', direction: 'desc' })), ['b', 'd', 'a', 'c']);
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'credits', direction: 'asc' })), ['c', 'a', 'b', 'd']);
});

test('sorts recharge by amount, then by count', () => {
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'recharge', direction: 'desc' })), ['b', 'c', 'd', 'a']);
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'recharge', direction: 'asc' })), ['a', 'd', 'c', 'b']);
});

test('last activity falls back to last login and treats no record as oldest', () => {
  assert.deepEqual(ids(sortAdminUsers(users, { key: 'lastActive', direction: 'desc' })), ['b', 'a', 'd', 'c']);
});

test('a new column starts descending and the active column flips', () => {
  assert.deepEqual(nextUserSort(DEFAULT_USER_SORT, 'credits'), { key: 'credits', direction: 'desc' });
  assert.deepEqual(nextUserSort({ key: 'credits', direction: 'desc' }, 'credits'), { key: 'credits', direction: 'asc' });
  assert.deepEqual(nextUserSort({ key: 'credits', direction: 'asc' }, 'credits'), { key: 'credits', direction: 'desc' });
});

test('does not mutate the input list', () => {
  const copy = [...users];
  sortAdminUsers(users, { key: 'credits', direction: 'asc' });
  assert.deepEqual(users, copy);
});
