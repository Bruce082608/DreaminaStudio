// Shared helpers for the asset library: drag payloads and default names.

// Custom drag type so only library tiles (not stray text) are accepted as assets.
export const ASSET_DRAG_TYPE = 'application/x-dreamina-asset';

export function writeDraggedAsset(dataTransfer, asset) {
  const payload = { id: asset.id, name: asset.name };
  if (typeof asset.thumbUrl === 'string' && asset.thumbUrl) payload.thumbUrl = asset.thumbUrl;
  dataTransfer.setData(ASSET_DRAG_TYPE, JSON.stringify(payload));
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
    const result = { id: parsed.id, name: typeof parsed.name === 'string' ? parsed.name : parsed.id };
    if (typeof parsed.thumbUrl === 'string' && parsed.thumbUrl) result.thumbUrl = parsed.thumbUrl;
    return result;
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

function readLibraryAssetName(item, libraryAssetNames) {
  const uploadId = typeof item?.uploadId === 'string' ? item.uploadId : '';
  if (uploadId && libraryAssetNames) {
    const liveName = libraryAssetNames instanceof Map
      ? libraryAssetNames.get(uploadId)
      : libraryAssetNames[uploadId];
    if (typeof liveName === 'string' && liveName.trim()) return liveName;
  }
  if (typeof item?.libraryName === 'string' && item.libraryName.trim()) return item.libraryName;
  return '';
}

function uniqueDefaultRoleName(index, taken) {
  for (let number = index + 1; number < 1000; number += 1) {
    const candidate = `图${number}`;
    if (!taken.has(candidate.toLocaleLowerCase())) return candidate;
  }
  for (let number = 1; number <= index; number += 1) {
    const candidate = `图${number}`;
    if (!taken.has(candidate.toLocaleLowerCase())) return candidate;
  }
  return `图${index + 1}`;
}

/** True when two or more references have the same explicitly entered role name. */
export function hasDuplicateExplicitRoleNames(items) {
  const seen = new Set();
  for (const item of items || []) {
    const explicit = String(item?.roleName || '').trim().toLocaleLowerCase();
    if (!explicit) continue;
    if (seen.has(explicit)) return true;
    seen.add(explicit);
  }
  return false;
}

/**
 * Resolve final role names for multimodal reference images:
 * 1) explicitly typed roleName,
 * 2) asset library name (stem, made unique),
 * 3) positional default ("图1", "图2", ...), avoiding collisions.
 */
export function resolveReferenceRoleNames(items, libraryAssetNames = null, maxLength = 24) {
  const list = Array.from(items || []);
  const resolved = new Array(list.length).fill('');
  const taken = new Set();

  // Pass 1: preserve explicit user-entered names.
  list.forEach((item, index) => {
    const explicit = String(item?.roleName || '').trim();
    if (!explicit) return;
    resolved[index] = explicit;
    taken.add(explicit.toLocaleLowerCase());
  });

  // Pass 2: fill blanks that belong to the asset library with their library name.
  list.forEach((item, index) => {
    if (resolved[index]) return;
    const libraryName = readLibraryAssetName(item, libraryAssetNames);
    if (!libraryName || !assetStem(libraryName).slice(0, maxLength).trim()) return;
    const role = uniqueAssetRoleName(libraryName, taken, maxLength);
    resolved[index] = role;
    taken.add(role.toLocaleLowerCase());
  });

  // Pass 3: fill remaining blanks with positional default names (图1, 图2, ...).
  list.forEach((_item, index) => {
    if (resolved[index]) return;
    const role = uniqueDefaultRoleName(index, taken);
    resolved[index] = role;
    taken.add(role.toLocaleLowerCase());
  });

  return resolved;
}

// Explicit labels take precedence over positional aliases, as in resolve_reference_mentions.
function mentionTargets(references) {
  const targets = new Map();
  for (const ref of references) {
    if (ref.mediaKind === 'image' && ref.roleName?.trim()) targets.set(ref.roleName.trim(), ref.id);
  }
  const counts = { image: 0, video: 0, audio: 0 };
  for (const { id, mediaKind } of references) {
    const index = ++counts[mediaKind];
    const aliases = mediaKind === 'image' ? ['图', '图片'] : [mediaKind === 'video' ? '视频' : '音频'];
    for (const prefix of aliases) if (!targets.has(prefix + index)) targets.set(prefix + index, id);
    targets.set(mediaKind + '_file_' + index, id);
  }
  return targets;
}

export function changedReferenceMention(prompt, before, after) {
  if (!prompt.includes('@')) return '';
  const original = mentionTargets(before);
  const next = mentionTargets(after);
  const names = [...original.keys()].sort((a, b) => b.length - a.length);
  for (const { index } of prompt.matchAll(/@/g)) {
    const start = index + 1;
    const name = names.find(label => prompt.startsWith(label, start)
      && !/[a-zA-Z0-9_]/.test(prompt.charAt(start + label.length)));
    if (name && original.get(name) !== next.get(name)) return '@' + name;
  }
  return '';
}

export function formatAssetSize(bytes) {
  const value = Number(bytes) || 0;
  if (value >= 1024 * 1024) return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  if (value >= 1024) return `${Math.round(value / 1024)} KB`;
  return `${value} B`;
}

export const ASSET_IMAGE_ACCEPT = 'image/jpeg,image/png,image/webp,.jpg,.jpeg,.jpe,.jfif,.png,.webp';
const ASSET_IMAGE_PATTERN = /\.(?:jpe?g|jpe|jfif|png|webp)$/i;
const ASSET_IMAGE_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/pjpeg', 'image/png', 'image/x-png', 'image/webp']);

export function isAssetImageFile(file) {
  return ASSET_IMAGE_TYPES.has(String(file?.type || '').toLowerCase()) || ASSET_IMAGE_PATTERN.test(String(file?.name || ''));
}

// ---------- categories and order ----------

export const ASSET_CATEGORIES = [
  { value: 'character', label: '角色' },
  { value: 'scene', label: '场景' },
];

// Assets saved before categories existed come back as characters.
export const DEFAULT_ASSET_CATEGORY = 'character';

export function assetCategory(asset) {
  const value = asset?.category;
  return ASSET_CATEGORIES.some((item) => item.value === value) ? value : DEFAULT_ASSET_CATEGORY;
}

export function assetCategoryLabel(category) {
  return ASSET_CATEGORIES.find((item) => item.value === category)?.label || ASSET_CATEGORIES[0].label;
}

export function otherAssetCategory(category) {
  return category === 'scene' ? 'character' : 'scene';
}

/**
 * Move one asset into `category`, placed just before `beforeId` (an asset of
 * that category) or after the category's last asset when `beforeId` is empty.
 * The list mixes both categories; each category keeps its own relative order.
 * Returns the same array when nothing changes.
 */
export function moveAsset(assets, id, category, beforeId = '') {
  const from = assets.findIndex((item) => item.id === id);
  if (from < 0 || beforeId === id) return assets;
  const moved = { ...assets[from], category };
  const rest = assets.filter((item) => item.id !== id);
  let to = beforeId ? rest.findIndex((item) => item.id === beforeId) : -1;
  if (to < 0) {
    const last = rest.reduce((found, item, index) => (assetCategory(item) === category ? index : found), -1);
    to = last < 0 ? rest.length : last + 1;
  }
  const next = [...rest.slice(0, to), moved, ...rest.slice(to)];
  const order = (list) => list.filter((item) => assetCategory(item) === category).map((item) => item.id).join('\n');
  const unchanged = assetCategory(assets[from]) === category && order(next) === order(assets);
  return unchanged ? assets : next;
}

/** Saved asset ids of one category, in display order (pending uploads left out). */
export function categoryAssetIds(assets, category) {
  return assets
    .filter((item) => item.status === 'ready' && assetCategory(item) === category)
    .map((item) => item.id);
}
