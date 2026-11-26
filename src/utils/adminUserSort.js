// Client-side sorting for the admin user list (the API returns every user).

const SORT_VALUES = {
  credits: (user) => Number(user.creditBalance ?? 0),
  recharge: (user) => Number(user.lifetimeRechargeCny ?? 0),
  createdAt: (user) => Number(user.createdAt ?? 0),
  lastActive: (user) => Number(user.lastActiveAt ?? user.lastLoginAt ?? 0),
};

// Same order the API already uses: newest registration first.
export const DEFAULT_USER_SORT = Object.freeze({ key: 'createdAt', direction: 'desc' });

export function isSortableUserField(key) {
  return Object.prototype.hasOwnProperty.call(SORT_VALUES, key);
}

// A new column starts descending (largest / most recent first); clicking the
// active column again flips the direction.
export function nextUserSort(current, key) {
  if (current?.key === key) {
    return { key, direction: current.direction === 'desc' ? 'asc' : 'desc' };
  }
  return { key, direction: 'desc' };
}

export function sortAdminUsers(users, sort = DEFAULT_USER_SORT) {
  const list = Array.isArray(users) ? users : [];
  if (!sort || !isSortableUserField(sort.key)) return list;
  const valueOf = SORT_VALUES[sort.key];
  const factor = sort.direction === 'asc' ? 1 : -1;
  return list
    .map((user, index) => ({ user, index }))
    .sort((left, right) => {
      const difference = (valueOf(left.user) - valueOf(right.user)) * factor;
      if (difference) return difference;
      if (sort.key === 'recharge') {
        const countDifference = (Number(left.user.rechargeCount ?? 0) - Number(right.user.rechargeCount ?? 0)) * factor;
        if (countDifference) return countDifference;
      }
      // Stable: keep the API order for ties.
      return left.index - right.index;
    })
    .map(({ user }) => user);
}
