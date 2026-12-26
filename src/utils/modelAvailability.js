function sameEntries(left = {}, right = {}) {
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) => left[key] === right[key]);
}

export function sameModelAvailability(left, right) {
  if (left === right) return true;
  if (!left || !right) return false;
  if (['updatedAt', 'defaultVideoModel', 'catalogUpdatedAt'].some((field) => (left[field] ?? null) !== (right[field] ?? null))) {
    return false;
  }
  return sameEntries(left.enabled, right.enabled) && sameEntries(left.locked, right.locked);
}
