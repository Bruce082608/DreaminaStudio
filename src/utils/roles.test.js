import assert from 'node:assert/strict';
import test from 'node:test';
import {
  ADMIN_ROLE,
  SUPER_ADMIN_ROLE,
  USER_ROLE,
  isAdminRole,
  isSuperAdminRole,
  roleDisplayLabel,
} from './roles.js';

test('recognizes super_admin and admin roles accurately', () => {
  assert.equal(isSuperAdminRole(SUPER_ADMIN_ROLE), true);
  assert.equal(isSuperAdminRole(ADMIN_ROLE), false);
  assert.equal(isSuperAdminRole(USER_ROLE), false);
  assert.equal(isSuperAdminRole(undefined), false);

  assert.equal(isAdminRole(SUPER_ADMIN_ROLE), true);
  assert.equal(isAdminRole(ADMIN_ROLE), true);
  assert.equal(isAdminRole(USER_ROLE), false);
  assert.equal(isAdminRole(null), false);
});

test('formats Chinese display labels for each role', () => {
  assert.equal(roleDisplayLabel(SUPER_ADMIN_ROLE), '超级管理员');
  assert.equal(roleDisplayLabel(ADMIN_ROLE), '管理员');
  assert.equal(roleDisplayLabel(USER_ROLE), '用户');
  assert.equal(roleDisplayLabel(USER_ROLE, { userLabel: '创作者' }), '创作者');
});
