// Shared helpers for the asset library: drag payloads and default names.

// Custom drag type so only library tiles (not stray text) are accepted as assets.
export const ASSET_DRAG_TYPE = 'application/x-dreamina-asset';

export function writeDraggedAsset(dataTransfer, asset) {
  dataTransfer.setData(ASSET_DRAG_TYPE, JSON.stringify({ id: asset.id, name: asset.name }));
  dataTransfer.effectAllowed = 'copy';
}

export function isAssetDrag(dataTransfer) {
  return Array.from(dataTransfer?.types || []).includes(ASSET_DRAG_TYPE);
}

export function readDraggedAsset(dataTransfer) {
  const raw = dataTransfer?.getData?.(ASSET_DRAG_TYPE);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw);
    if (typeof parsed?.id !== 'string' || !parsed.id) return null;
    return { id: parsed.id, name: typeof parsed.name === 'string' ? parsed.name : parsed.id };
  } catch {
    return null;
  }
}

/** File name without its extension, e.g. "主角.png" -> "主角". */
export function assetStem(name) {
  const text = String(name || '').trim();
  const stem = text.replace(/\.[a-z0-9]{2,5}$/i, '').trim();
  return stem || text;
}

/**
 * A reference name for @-mentions: the file stem, cut to maxLength and made
 * unique among names already taken ("主角", "主角 2", ...).
 */
export function uniqueAssetRoleName(name, takenNames, maxLength = 24) {
  const base = assetStem(name).slice(0, maxLength).trim() || '参考图';
  const taken = new Set(Array.from(takenNames || [], (item) => String(item).trim().toLocaleLowerCase()));
  if (!taken.has(base.toLocaleLowerCase())) return base;
  for (let index = 2; index < 1000; index += 1) {
    const suffix = ` ${index}`;
    const candidate = `${base.slice(0, maxLength - suffix.length).trim()}${suffix}`;
    if (!taken.has(candidate.toLocaleLowerCase())) return candidate;
  }
  return base;
}

export function formatAssetSize(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  if (value >= 1024) return `${Math.round(value / 1024)} KB`;
  return `${value} B`;
}
