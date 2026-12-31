/** Whether an outside-click check should treat ``target`` as inside ``root``'s popover. */
export function isInsideSheet(root, target) {
  return Boolean(root?.contains(target) || target?.closest?.('.phone-sheet-layer'));
}
