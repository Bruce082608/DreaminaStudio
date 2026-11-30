export function sameModelAvailability(left, right) {
  if (left === right) return true;
  if (!left || !right) return false;
  if (left.updatedAt !== right.updatedAt || left.defaultVideoModel !== right.defaultVideoModel) {
    return false;
  }
  const leftEnabled = left.enabled || {};
  const rightEnabled = right.enabled || {};
  const leftKeys = Object.keys(leftEnabled);
  const rightKeys = Object.keys(rightEnabled);
  if (leftKeys.length !== rightKeys.length) return false;
  return leftKeys.every((key) => leftEnabled[key] === rightEnabled[key]);
}
