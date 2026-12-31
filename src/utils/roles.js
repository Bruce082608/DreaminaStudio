export const SUPER_ADMIN_ROLE = 'super_admin';
export const ADMIN_ROLE = 'admin';
export const USER_ROLE = 'user';

export function isSuperAdminRole(role) {
  return role === SUPER_ADMIN_ROLE;
}

export function isAdminRole(role) {
  return role === ADMIN_ROLE || role === SUPER_ADMIN_ROLE;
}

export function roleDisplayLabel(role, { userLabel = '用户' } = {}) {
  if (role === SUPER_ADMIN_ROLE) return '超级管理员';
  if (role === ADMIN_ROLE) return '管理员';
  return userLabel;
}
