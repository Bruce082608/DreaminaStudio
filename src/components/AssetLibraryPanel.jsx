import { memo, useCallback, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowRightLeft,
  Bot,
  Check,
  Grid2X2,
  ImagePlus,
  Images,
  Loader2,
  Mountain,
  PanelLeftClose,
  Pencil,
  Plus,
  Search,
  Trash2,
  Upload,
  UserRound,
  X,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { forgetAsset, rememberAssetBlob, sessionIdentity } from '../utils/assetBlobs';
import useAssetThumb from '../hooks/useAssetThumb';
import ImagePreviewDialog from './ImagePreviewDialog';
import portrait from '../assets/shot-templates/portrait.webp';
import street from '../assets/shot-templates/atmosphere.webp';
import forest from '../assets/jade-forest.webp';
import { StudioAssetsIcon } from './StudioIcons';
import useUploads from '../hooks/useUploads';
import { createUploadKey } from '../utils/uploads';
import {
  ASSET_CATEGORIES,
  ASSET_IMAGE_ACCEPT,
  DEFAULT_ASSET_CATEGORY,
  assetCategory,
  assetCategoryLabel,
  categoryAssetIds,
  formatAssetSize,
  isAssetImageFile,
  moveAsset,
  otherAssetCategory,
  writeDraggedAsset,
} from '../utils/assetLibrary';
import { formatUserError } from '../utils/userErrors';
import { clampWidth, sidebarMaxWidth } from '../utils/panelWidth';

const CATEGORY_ICONS = { character: UserRound, scene: Mountain };
// Long-press time before a finger drag starts reordering; moving earlier scrolls.
const TOUCH_HOLD_MS = 380;
const TOUCH_SLOP_PX = 8;
// Hovering a tab this long during a drag opens it, so the asset can be placed there.
const TAB_SPRING_MS = 550;
const AUTOSCROLL_EDGE_PX = 48;
const NOT_DRAGGABLE_SELECTOR = '.asset-tile-actions, input, .upload-retry, .asset-tile-dismiss';

function AssetTile({
  asset,
  token,
  sessionKey,
  enabled,
  scrollRootRef,
  canUseInComposer,
  composerHint,
  onUseInComposer,
  onPreview,
  onSendToAgent,
  agentTarget,
  onRename,
  onDelete,
  onRetry,
  onMoveCategory,
  reorder,
}) {
  const { ref, url, failed, onError } = useAssetThumb(asset.id, token, asset.previewUrl, false, {
    enabled,
    rootRef: scrollRootRef,
    thumbUrl: asset.thumbUrl,
    sessionKey,
  });
  const [renaming, setRenaming] = useState(false);
  const [draftName, setDraftName] = useState(asset.name);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const confirmTimer = useRef(null);
  const pending = ['queued', 'uploading'].includes(asset.status);
  const errored = asset.status === 'error';

  useEffect(() => () => clearTimeout(confirmTimer.current), []);

  function askDelete() {
    if (confirmDelete) {
      clearTimeout(confirmTimer.current);
      setConfirmDelete(false);
      onDelete(asset);
      return;
    }
    setConfirmDelete(true);
    clearTimeout(confirmTimer.current);
    confirmTimer.current = setTimeout(() => setConfirmDelete(false), 3000);
  }

  function commitRename() {
    const next = draftName.trim();
    setRenaming(false);
    if (next && next !== asset.name) onRename(asset, next);
    else setDraftName(asset.name);
  }

  const movable = !pending && !errored && !renaming;
  const otherCategory = otherAssetCategory(assetCategory(asset));
  const otherLabel = assetCategoryLabel(otherCategory);

  return (
    <li
      className={[
        'asset-tile',
        pending ? 'pending' : '',
        errored ? 'error' : '',
        reorder.dragging ? 'reordering' : '',
        reorder.dropSide ? `drop-${reorder.dropSide}` : '',
      ].filter(Boolean).join(' ')}
      data-asset-id={asset.id}
      draggable={movable}
      onDragStart={(event) => reorder.onDragStart(event, asset)}
      onDragOver={(event) => reorder.onDragOver(event, asset)}
      onDrop={reorder.onDrop}
      onDragEnd={reorder.onDragEnd}
      onTouchStart={movable ? (event) => reorder.onTouchStart(event, asset) : undefined}
      onContextMenu={reorder.onContextMenu}
      title={errored ? formatUserError(asset.error) : asset.name}
    >
      <button
        type="button"
        className="asset-tile-thumb"
        ref={ref}
        disabled={pending || errored}
        onClick={() => onPreview(asset.id)}
        onKeyDown={movable ? (event) => reorder.onKeyDown(event, asset) : undefined}
        aria-label={`查看 ${asset.name} 全图`}
        aria-haspopup="dialog"
        aria-keyshortcuts="Alt+ArrowLeft Alt+ArrowRight"
        title="点击查看全图；拖动调整顺序"
      >
        {url && !failed ? <img src={url} alt="" draggable={false} loading="lazy" decoding="async" onError={onError} /> : <Images size={18} aria-hidden="true" />}
        {pending ? <span className="asset-tile-overlay"><Loader2 className="spin" size={16} /></span> : null}
        {errored ? <span className="asset-tile-overlay"><AlertTriangle size={16} /></span> : null}
      </button>

      {!pending && !errored ? (
        <div className="asset-tile-actions">
          <button
            type="button"
            onClick={() => onUseInComposer(asset)}
            disabled={!canUseInComposer}
            title={canUseInComposer ? '用作创作台参考图' : composerHint}
            aria-label={`将 ${asset.name} 用作创作台参考图`}
          >
            <ImagePlus size={13} />
          </button>
          <button
            type="button"
            onClick={() => onSendToAgent(asset)}
            title={`发给 ${agentTarget}`}
            aria-label={`将 ${asset.name} 发给 ${agentTarget}`}
          >
            <Bot size={13} />
          </button>
          <button
            type="button"
            onClick={() => onMoveCategory(asset, otherCategory)}
            title={`移到「${otherLabel}」`}
            aria-label={`将 ${asset.name} 移到「${otherLabel}」`}
          >
            <ArrowRightLeft size={13} />
          </button>
          <button
            type="button"
            onClick={() => {
              setDraftName(asset.name);
              setRenaming(true);
            }}
            title="重命名"
            aria-label={`重命名 ${asset.name}`}
          >
            <Pencil size={13} />
          </button>
          <button
            type="button"
            className={confirmDelete ? 'danger confirm' : 'danger'}
            onClick={askDelete}
            title={confirmDelete ? '再次点击确认删除' : '删除'}
            aria-label={confirmDelete ? `确认删除 ${asset.name}` : `删除 ${asset.name}`}
          >
            {confirmDelete ? <Check size={13} /> : <Trash2 size={13} />}
          </button>
        </div>
      ) : null}

      {pending ? <small role="status">{asset.status === 'queued' ? '等待上传' : '上传中'}</small> : null}
      {errored ? <button type="button" className="upload-retry" onClick={() => onRetry(asset)}>重试上传</button> : null}
      {errored ? <small className="asset-upload-error" role="alert">{formatUserError(asset.error)}</small> : null}
      {errored || pending ? (
        <button type="button" className="asset-tile-dismiss" onClick={() => onDelete(asset)}
          aria-label={pending ? '取消上传' : '移除失败的上传'}>
          <X size={12} />
        </button>
      ) : null}

      {renaming ? (
        <input
          className="asset-tile-rename"
          aria-label="资产名称"
          value={draftName}
          maxLength={80}
          autoFocus
          onChange={(event) => setDraftName(event.target.value)}
          onBlur={commitRename}
          onKeyDown={(event) => {
            if (event.key === 'Enter' && !event.nativeEvent.isComposing) commitRename();
            if (event.key === 'Escape') {
              setDraftName(asset.name);
              setRenaming(false);
            }
          }}
        />
      ) : (
        <span className="asset-tile-name">{asset.name}</span>
      )}
    </li>
  );
}

function AssetImagePreview({ asset, token, sessionKey, onClose }) {
  // Card thumbnails are reduced; the modal explicitly requests original bytes.
  const { ref, url, failed } = useAssetThumb(asset.id, token, asset.previewUrl, true, { sessionKey });
  const [imageFailed, setImageFailed] = useState(false);

  return (
    <ImagePreviewDialog title={asset.name} onClose={onClose} stageRef={ref}>
      {failed || imageFailed ? (
        <p role="alert"><AlertTriangle size={20} />图片加载失败，请关闭后重试。</p>
      ) : url ? (
        <img src={url} alt={asset.name} onError={() => setImageFailed(true)} />
      ) : (
        <p role="status"><Loader2 className="spin" size={20} />正在加载原图…</p>
      )}
    </ImagePreviewDialog>
  );
}

let uploadSequence = 0;

const CATEGORY_STORAGE_KEY = 'dreamina_asset_library_category';

function readStoredCategory() {
  try {
    const value = window.localStorage.getItem(CATEGORY_STORAGE_KEY);
    return ASSET_CATEGORIES.some((item) => item.value === value) ? value : DEFAULT_ASSET_CATEGORY;
  } catch {
    return DEFAULT_ASSET_CATEGORY;
  }
}

function sameTarget(a, b) {
  return a?.kind === b?.kind && a?.overId === b?.overId && a?.after === b?.after && a?.tab === b?.tab;
}

/** Drop target under a point: a category tab, a tile (with side), or the end of the list. */
function targetAtPoint(panel, x, y) {
  const element = document.elementFromPoint(x, y);
  if (!element || !panel?.contains(element)) return null;
  const tab = element.closest('[data-asset-tab]');
  if (tab) return { kind: 'tab', tab: tab.dataset.assetTab };
  const tile = element.closest('[data-asset-id]');
  if (tile) {
    const rect = tile.getBoundingClientRect();
    return { kind: 'tile', overId: tile.dataset.assetId, after: x > rect.left + rect.width / 2 };
  }
  return element.closest('.asset-library-body') ? { kind: 'end' } : null;
}

const WIDTH_STORAGE_KEY = 'dreamina_asset_library_width';
const DEFAULT_PANEL_WIDTH = 264;
const MIN_PANEL_WIDTH = 200;
const MAX_PANEL_WIDTH = 640;
const KEYBOARD_RESIZE_STEP = 24;
const AGENT_DOCKED_SELECTOR = '.workspace-body.agent-open .studio-agent-panel';

function readStoredWidth() {
  try {
    return Number(window.localStorage.getItem(WIDTH_STORAGE_KEY)) || DEFAULT_PANEL_WIDTH;
  } catch {
    return DEFAULT_PANEL_WIDTH;
  }
}

function maxPanelWidth() {
  return sidebarMaxWidth({ min: MIN_PANEL_WIDTH, max: MAX_PANEL_WIDTH, otherSelector: AGENT_DOCKED_SELECTOR });
}

/** Width the user dragged to, kept per browser; the layout reads it as --asset-width. */
function usePanelWidth(panelRef, workspaceMode) {
  const [initialWidth] = useState(readStoredWidth);
  const preferredRef = useRef(initialWidth);
  const [width, setWidth] = useState(DEFAULT_PANEL_WIDTH);

  const apply = useCallback((next) => {
    const clamped = clampWidth(next, MIN_PANEL_WIDTH, maxPanelWidth());
    // Set on the shell so the docked grid column follows it.
    panelRef.current?.closest('.workspace-shell')?.style.setProperty('--asset-width', `${clamped}px`);
    setWidth(clamped);
    return clamped;
  }, [panelRef]);

  const commit = useCallback((next) => {
    preferredRef.current = next;
    try {
      if (next === DEFAULT_PANEL_WIDTH) window.localStorage.removeItem(WIDTH_STORAGE_KEY);
      else window.localStorage.setItem(WIDTH_STORAGE_KEY, String(next));
    } catch {
      // Storage may be unavailable; the width still applies for this visit.
    }
  }, []);

  useEffect(() => {
    if (workspaceMode) return undefined;
    apply(preferredRef.current);
    // Re-fit the saved width when the window shrinks or grows.
    const handleResize = () => apply(preferredRef.current);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [apply, workspaceMode]);

  return { width, apply, commit };
}

function PanelResizeHandle({ width, apply, commit, panelRef }) {
  const dragRef = useRef(null);

  function stopDrag(event) {
    if (!dragRef.current) return;
    dragRef.current = null;
    document.body.classList.remove('asset-panel-resizing');
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    commit(width);
  }

  return (
    <div
      className="asset-resize-handle"
      role="separator"
      aria-orientation="vertical"
      aria-label="拖动调整资产库宽度"
      aria-valuemin={MIN_PANEL_WIDTH}
      aria-valuemax={maxPanelWidth()}
      aria-valuenow={width}
      title="拖动调整宽度，双击恢复默认"
      tabIndex={0}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        const left = panelRef.current?.getBoundingClientRect().left ?? 0;
        dragRef.current = { left };
        event.currentTarget.setPointerCapture?.(event.pointerId);
        document.body.classList.add('asset-panel-resizing');
      }}
      onPointerMove={(event) => {
        if (dragRef.current) apply(event.clientX - dragRef.current.left);
      }}
      onPointerUp={stopDrag}
      onPointerCancel={stopDrag}
      onDoubleClick={() => commit(apply(DEFAULT_PANEL_WIDTH))}
      onKeyDown={(event) => {
        // The panel sits on the left, so ArrowRight makes it wider.
        const delta = { ArrowRight: KEYBOARD_RESIZE_STEP, ArrowLeft: -KEYBOARD_RESIZE_STEP }[event.key];
        if (delta) {
          event.preventDefault();
          commit(apply(width + delta));
        }
      }}
    />
  );
}

const AssetLibraryPanel = memo(function AssetLibraryPanel({
  auth,
  open,
  workspaceMode = false,
  revision,
  onClose,
  canUseInComposer,
  composerHint,
  referenceMode,
  onSwitchReferenceMode,
  onUseInComposer,
  onSendToAgent,
  agentTarget = 'AI 导演',
  onAssetDeleted,
  onAssetsChange,
}) {
  const token = auth?.token;
  const sessionKey = auth?.user?.id || sessionIdentity(token);
  const tokenRef = useRef(token);
  useEffect(() => { tokenRef.current = token; }, [token]);
  const uploads = useUploads(token);
  const selectionVersion = useRef(0);
  useEffect(() => () => { selectionVersion.current += 1; }, []);
  const [assets, setAssets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [largeTiles, setLargeTiles] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [previewAssetId, setPreviewAssetId] = useState(null);
  const fileInputRef = useRef(null);
  const panelRef = useRef(null);
  const panelWidth = usePanelWidth(panelRef, workspaceMode);
  const previewUrls = useRef(new Set());
  const bodyRef = useRef(null);
  const [category, setCategory] = useState(readStoredCategory);
  // Asset being reordered and where it would land: { id, target }.
  const [reorder, setReorder] = useState(null);
  const [touchGhost, setTouchGhost] = useState(null);
  const [announcement, setAnnouncement] = useState('');
  const reorderRef = useRef(null);
  const touchRef = useRef(null);
  const springRef = useRef({ tab: '', timer: 0 });
  const orderQueue = useRef(Promise.resolve());
  const focusAfterMove = useRef('');
  // Latest render values for listeners that outlive a render (touch, window).
  const latest = useRef({});
  useEffect(() => {
    latest.current = { assets, category };
  });

  const refresh = useCallback(async () => {
    const currentToken = tokenRef.current;
    if (!currentToken || !sessionKey) return;
    setLoading(true);
    setLoadError('');
    try {
      const list = await apiRequest('/agent/assets', { authToken: currentToken });
      setAssets((current) => [
        ...current.filter((item) => item.status !== 'ready'),
        ...(Array.isArray(list) ? list : []).map((item) => ({ ...item, status: 'ready' })),
      ]);
    } catch (error) {
      setLoadError(error.message || '资产库读取失败');
    } finally {
      setLoading(false);
    }
  }, [sessionKey]);

  useEffect(() => {
    refresh();
  }, [refresh, revision]);

  useEffect(() => {
    onAssetsChange?.(assets.filter((item) => item.status === 'ready'), { loading, error: loadError });
  }, [assets, loading, loadError, onAssetsChange]);

  useEffect(() => () => {
    previewUrls.current.forEach((url) => URL.revokeObjectURL(url));
  }, []);

  function dropPreview(item) {
    if (item?.previewUrl) {
      URL.revokeObjectURL(item.previewUrl);
      previewUrls.current.delete(item.previewUrl);
    }
  }

  async function uploadOne(placeholder) {
    try {
      const saved = await uploads.upload({
        file: placeholder.file, kind: 'image', key: placeholder.uploadKey, library: true, category: placeholder.category,
        onStatus: (status) => setAssets((current) => current.map((item) => item.id === placeholder.id ? { ...item, status, error: '' } : item)),
      });
      // Seed the cache with the local file so the new tile needs no download.
      rememberAssetBlob(saved.id, placeholder.file, tokenRef.current, sessionKey);
      setAssets((current) => current.map((item) => (
        item.id === placeholder.id ? { ...saved, previewUrl: '', status: 'ready' } : item
      )));
      dropPreview(placeholder);
    } catch (error) {
      setAssets((current) => current.map((item) => (
        item.id === placeholder.id ? { ...item, status: 'error', error: error.message } : item
      )));
    }
  }

  async function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const images = [];
    const invalid = [];
    const version = selectionVersion.current;
    const supported = files.filter(isAssetImageFile);
    for (const file of supported) {
      try {
        const error = await uploads.validate(file, 'image');
        if (error) invalid.push(error); else images.push(file);
      } catch (error) { invalid.push(error.message); }
    }
    if (version !== selectionVersion.current) return;
    if (supported.length < files.length) {
      invalid.unshift(`已忽略 ${files.length - supported.length} 个文件，资产库只支持 JPG、PNG、WebP 图片。`);
    }
    setNotice(invalid.join('；'));
    const placeholders = images.map((file) => {
      uploadSequence += 1;
      const previewUrl = URL.createObjectURL(file);
      previewUrls.current.add(previewUrl);
      return {
        id: `local-${uploadSequence}`,
        name: file.name,
        size: file.size,
        file,
        previewUrl,
        // New images go into the category shown when they were added.
        category,
        status: 'queued',
        uploadKey: createUploadKey(),
      };
    });
    if (!placeholders.length) return;
    // Otherwise the active search can hide the new files, including failed uploads.
    if (category === latest.current.category) {
      setQuery('');
      bodyRef.current?.scrollTo({ top: 0 });
    }
    setAssets((current) => [...placeholders, ...current]);
    placeholders.forEach(uploadOne);
  }

  async function renameAsset(asset, name) {
    setAssets((current) => current.map((item) => (item.id === asset.id ? { ...item, name } : item)));
    try {
      const saved = await apiRequest(`/agent/assets/${encodeURIComponent(asset.id)}`, {
        method: 'PATCH',
        authToken: token,
        body: JSON.stringify({ name }),
      });
      setAssets((current) => current.map((item) => (item.id === asset.id ? { ...item, ...saved } : item)));
    } catch (error) {
      setAssets((current) => current.map((item) => (item.id === asset.id ? { ...item, name: asset.name } : item)));
      setNotice(`重命名失败：${formatUserError(error.message)}`);
    }
  }

  async function deleteAsset(asset) {
    if (asset.status !== 'ready') {
      uploads.cancel(asset.uploadKey);
      dropPreview(asset);
      setAssets((current) => current.filter((item) => item.id !== asset.id));
      return;
    }
    setAssets((current) => current.filter((item) => item.id !== asset.id));
    try {
      await apiRequest(`/agent/assets/${encodeURIComponent(asset.id)}`, { method: 'DELETE', authToken: token });
      dropPreview(asset);
      forgetAsset(asset.id);
      onAssetDeleted?.(asset);
    } catch (error) {
      setNotice(`删除失败：${formatUserError(error.message)}`);
      refresh();
    }
  }

  function selectCategory(next) {
    if (next !== category) {
      setQuery('');
      setNotice('');
      bodyRef.current?.scrollTo({ top: 0 });
    }
    setCategory(next);
    try {
      window.localStorage.setItem(CATEGORY_STORAGE_KEY, next);
    } catch {
      // Storage may be unavailable; the tab still switches for this visit.
    }
  }

  /** Show `next` right away and save the new order of `target` on the server. */
  function saveOrder(next, previous, target) {
    if (next === previous) return;
    setAssets(next);
    const ids = categoryAssetIds(next, target);
    // One request at a time, so a slow earlier save cannot overwrite a later one.
    orderQueue.current = orderQueue.current
      .then(() => apiRequest('/agent/assets/order', {
        method: 'PUT',
        authToken: token,
        body: JSON.stringify({ category: target, ids }),
      }))
      .catch((error) => {
        setNotice(`顺序保存失败：${formatUserError(error.message)}`);
        refresh();
      });
  }

  async function moveToCategory(asset, target) {
    const current = latest.current.assets;
    const first = current.find((item) => item.id !== asset.id && assetCategory(item) === target);
    // The server puts a moved asset at the top of its new category too.
    setAssets(moveAsset(current, asset.id, target, first?.id || ''));
    setAnnouncement(`已将 ${asset.name} 移到「${assetCategoryLabel(target)}」`);
    try {
      await apiRequest(`/agent/assets/${encodeURIComponent(asset.id)}`, {
        method: 'PATCH',
        authToken: token,
        body: JSON.stringify({ category: target }),
      });
    } catch (error) {
      setNotice(`移动失败：${formatUserError(error.message)}`);
      refresh();
    }
  }

  /** Apply a drop: onto a tab (top of that category), a tile, or the list end. */
  function dropAsset(id, target) {
    const current = latest.current.assets;
    if (!target || !current.some((item) => item.id === id)) return;
    if (target.kind === 'tab') {
      const dragged = current.find((item) => item.id === id);
      if (assetCategory(dragged) === target.tab) return;
      moveToCategory(dragged, target.tab);
      return;
    }
    let destination = latest.current.category;
    let beforeId = '';
    if (target.kind === 'tile') {
      const over = current.find((item) => item.id === target.overId);
      if (!over) return;
      destination = assetCategory(over);
      const list = current.filter((item) => assetCategory(item) === destination);
      const index = list.findIndex((item) => item.id === target.overId);
      beforeId = target.after ? list[index + 1]?.id || '' : target.overId;
    }
    saveOrder(moveAsset(current, id, destination, beforeId), current, destination);
  }

  function cancelSpring() {
    clearTimeout(springRef.current.timer);
    springRef.current = { tab: '', timer: 0 };
  }

  function updateTarget(target) {
    const active = reorderRef.current;
    if (!active) return;
    const tab = target?.kind === 'tab' && target.tab !== latest.current.category ? target.tab : '';
    if (tab !== springRef.current.tab) {
      cancelSpring();
      if (tab) springRef.current = { tab, timer: setTimeout(() => selectCategory(tab), TAB_SPRING_MS) };
    }
    if (sameTarget(active.target, target)) return;
    reorderRef.current = { ...active, target };
    setReorder(reorderRef.current);
  }

  function beginReorder(id) {
    reorderRef.current = { id, target: null };
    setReorder(reorderRef.current);
  }

  function endReorder() {
    cancelSpring();
    reorderRef.current = null;
    setReorder(null);
    setTouchGhost(null);
  }

  function finishReorder() {
    const active = reorderRef.current;
    endReorder();
    if (active) dropAsset(active.id, active.target);
  }

  // ----- mouse / pen: native drag, which also drops into the composer -----

  function handleDragStart(event, asset) {
    if (touchRef.current) {
      // A finger drag is handled below; stop the browser's own drag.
      event.preventDefault();
      return;
    }
    writeDraggedAsset(event.dataTransfer, asset);
    event.dataTransfer.effectAllowed = 'copyMove';
    // Dim the tile after the browser has taken its drag image.
    requestAnimationFrame(() => beginReorder(asset.id));
    const reset = () => {
      window.removeEventListener('dragend', reset, true);
      window.removeEventListener('drop', reset);
      endReorder();
    };
    window.addEventListener('dragend', reset, true);
    window.addEventListener('drop', reset);
  }

  function handleDragOver(event, overAsset) {
    if (!reorderRef.current) return;
    event.preventDefault();
    event.stopPropagation();
    event.dataTransfer.dropEffect = 'move';
    if (overAsset) {
      const rect = event.currentTarget.getBoundingClientRect();
      updateTarget({ kind: 'tile', overId: overAsset.id, after: event.clientX > rect.left + rect.width / 2 });
    } else {
      updateTarget(targetAtPoint(panelRef.current, event.clientX, event.clientY));
    }
  }

  function handleDrop(event) {
    if (!reorderRef.current) return;
    event.preventDefault();
    event.stopPropagation();
    finishReorder();
  }

  // ----- touch: long-press, then drag; the page does not scroll meanwhile -----

  function handleTouchStart(event, asset) {
    if (event.touches.length !== 1 || touchRef.current || event.target.closest(NOT_DRAGGABLE_SELECTOR)) return;
    const tile = event.currentTarget;
    const start = event.touches[0];
    const session = { x: start.clientX, y: start.clientY, active: false, timer: 0, frame: 0 };
    const stop = () => {
      clearTimeout(session.timer);
      cancelAnimationFrame(session.frame);
      document.removeEventListener('touchmove', onMove);
      document.removeEventListener('touchend', onEnd);
      document.removeEventListener('touchcancel', onCancel);
      touchRef.current = null;
    };
    const track = () => {
      setTouchGhost((ghost) => ghost && { ...ghost, x: session.x, y: session.y });
      updateTarget(targetAtPoint(panelRef.current, session.x, session.y));
    };
    const autoscroll = () => {
      const body = bodyRef.current;
      if (body) {
        const rect = body.getBoundingClientRect();
        const step = session.y < rect.top + AUTOSCROLL_EDGE_PX ? -8 : session.y > rect.bottom - AUTOSCROLL_EDGE_PX ? 8 : 0;
        if (step && session.y > rect.top - AUTOSCROLL_EDGE_PX && session.y < rect.bottom + AUTOSCROLL_EDGE_PX) {
          body.scrollTop += step;
          track();
        }
      }
      session.frame = requestAnimationFrame(autoscroll);
    };
    function onMove(moveEvent) {
      const touch = moveEvent.touches[0];
      if (!touch) return;
      if (!session.active) {
        // Moved before the hold finished: this is a scroll, not a drag.
        if (Math.hypot(touch.clientX - session.x, touch.clientY - session.y) > TOUCH_SLOP_PX) stop();
        return;
      }
      moveEvent.preventDefault();
      session.x = touch.clientX;
      session.y = touch.clientY;
      track();
    }
    function onEnd(endEvent) {
      const wasActive = session.active;
      stop();
      if (!wasActive) return;
      // No click (preview) after a drag.
      endEvent.preventDefault();
      finishReorder();
    }
    function onCancel() {
      const wasActive = session.active;
      stop();
      if (wasActive) endReorder();
    }
    session.timer = setTimeout(() => {
      session.active = true;
      navigator.vibrate?.(12);
      const rect = tile.getBoundingClientRect();
      setTouchGhost({
        x: session.x, y: session.y, name: asset.name,
        url: tile.querySelector('img')?.getAttribute('src') || '',
        size: Math.min(rect.width, 112),
      });
      beginReorder(asset.id);
      session.frame = requestAnimationFrame(autoscroll);
    }, TOUCH_HOLD_MS);
    document.addEventListener('touchmove', onMove, { passive: false });
    document.addEventListener('touchend', onEnd, { passive: false });
    document.addEventListener('touchcancel', onCancel);
    touchRef.current = session;
  }

  // ----- keyboard: Alt+Arrow moves the focused asset one place -----

  function handleTileKeyDown(event, asset) {
    if (!event.altKey || event.ctrlKey || event.metaKey) return;
    const step = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
    if (!step) return;
    event.preventDefault();
    const current = latest.current.assets;
    const own = assetCategory(asset);
    const list = current.filter((item) => assetCategory(item) === own);
    const index = list.findIndex((item) => item.id === asset.id);
    if (index < 0 || (step < 0 && index === 0) || (step > 0 && index === list.length - 1)) return;
    const beforeId = step < 0 ? list[index - 1].id : list[index + 2]?.id || '';
    focusAfterMove.current = asset.id;
    saveOrder(moveAsset(current, asset.id, own, beforeId), current, own);
    setAnnouncement(`${asset.name} 已移到第 ${index + 1 + step} 位`);
  }

  useEffect(() => {
    const id = focusAfterMove.current;
    if (!id) return;
    focusAfterMove.current = '';
    panelRef.current?.querySelector(`[data-asset-id="${CSS.escape(id)}"] .asset-tile-thumb`)?.focus();
  }, [assets]);

  // A drag still running when the panel goes away must not leave timers behind.
  useEffect(() => () => {
    clearTimeout(springRef.current.timer);
  }, []);

  function tileReorderProps(asset) {
    return {
      dragging: reorder?.id === asset.id,
      dropSide: reorder && reorder.id !== asset.id && reorder.target?.kind === 'tile' && reorder.target.overId === asset.id
        ? (reorder.target.after ? 'after' : 'before')
        : '',
      onDragStart: handleDragStart,
      onDragOver: handleDragOver,
      onDrop: handleDrop,
      onDragEnd: endReorder,
      onTouchStart: handleTouchStart,
      onKeyDown: handleTileKeyDown,
      onContextMenu: (event) => {
        // Long-press opens the image menu on phones; it would end the drag.
        if (touchRef.current || reorderRef.current) event.preventDefault();
      },
    };
  }

  const categoryLabel = assetCategoryLabel(category);
  const categoryCounts = Object.fromEntries(ASSET_CATEGORIES.map(({ value }) => [
    value, assets.filter((item) => assetCategory(item) === value).length,
  ]));
  const categoryAssets = assets.filter((item) => assetCategory(item) === category);
  const normalizedQuery = query.trim().toLocaleLowerCase();
  const visibleAssets = normalizedQuery
    ? categoryAssets.filter((item) => item.name.toLocaleLowerCase().includes(normalizedQuery))
    : categoryAssets;
  const capacity = uploads.policy?.maxLibraryAssets;
  const byteCapacity = uploads.policy?.maxLibraryBytes;
  const readyCount = assets.filter((item) => item.status === 'ready').length;
  const totalBytes = assets.reduce((sum, item) => sum + (item.status === 'ready' ? Number(item.size) || 0 : 0), 0);
  const previewAsset = assets.find((item) => item.id === previewAssetId);

  const Panel = workspaceMode ? 'main' : 'aside';
  return (
    <Panel
      ref={panelRef}
      className={`asset-library-panel ${open ? 'open' : ''} ${dragging ? 'dragging' : ''}`}
      aria-label="资产库"
      aria-hidden={!open}
      inert={open ? undefined : true}
      onDragOver={(event) => {
        if (Array.from(event.dataTransfer?.types || []).includes('Files')) {
          event.preventDefault();
          event.dataTransfer.dropEffect = 'copy';
          setDragging(true);
        }
      }}
      onDragLeave={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false);
      }}
      onDrop={(event) => {
        if (!event.dataTransfer?.files?.length) return;
        event.preventDefault();
        setDragging(false);
        addFiles(event.dataTransfer.files);
      }}
    >
      <header className="asset-library-header">
        <span className="asset-library-mark"><StudioAssetsIcon size={22} /></span>
        <span className="asset-library-title">
          <strong>资产库</strong>
          {workspaceMode ? <small>{readyCount ? `${readyCount} 张图片 · ${formatAssetSize(totalBytes)}` : '保存常用图片素材'}</small> : null}
        </span>
        <span className="asset-library-actions">
          <button type="button" className="asset-icon-button" onClick={() => fileInputRef.current?.click()} title={`添加图片到「${categoryLabel}」`} aria-label={`添加图片到「${categoryLabel}」`}>
            <Plus size={16} />
          </button>
          {!workspaceMode ? (
            <button type="button" className="asset-icon-button" onClick={() => { setPreviewAssetId(null); onClose(); }} title="收起资产库" aria-label="收起资产库">
              <PanelLeftClose size={16} />
            </button>
          ) : null}
        </span>
        <input
          ref={fileInputRef}
          type="file"
          accept={ASSET_IMAGE_ACCEPT}
          multiple
          hidden
          onChange={(event) => {
            addFiles(event.target.files);
            event.target.value = '';
          }}
        />
      </header>

      <div className="asset-library-tabs" role="tablist" aria-label="资产分类">
        {ASSET_CATEGORIES.map(({ value, label }) => {
          const Icon = CATEGORY_ICONS[value];
          const selected = value === category;
          const dropTarget = reorder?.target?.kind === 'tab' && reorder.target.tab === value;
          return (
            <button
              key={value}
              type="button"
              role="tab"
              id={`asset-tab-${value}`}
              aria-selected={selected}
              aria-controls="asset-library-tabpanel"
              tabIndex={selected ? 0 : -1}
              className={`asset-library-tab ${selected ? 'active' : ''} ${dropTarget ? 'drop-target' : ''}`}
              data-asset-tab={value}
              title={reorder ? `拖到这里移到「${label}」，停留可打开` : undefined}
              onClick={() => selectCategory(value)}
              onKeyDown={(event) => {
                const step = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
                if (!step) return;
                event.preventDefault();
                const index = ASSET_CATEGORIES.findIndex((item) => item.value === value);
                const next = ASSET_CATEGORIES[(index + step + ASSET_CATEGORIES.length) % ASSET_CATEGORIES.length].value;
                selectCategory(next);
                event.currentTarget.parentElement?.querySelector(`[data-asset-tab="${next}"]`)?.focus();
              }}
              onDragOver={(event) => {
                if (!reorderRef.current) return;
                event.preventDefault();
                event.dataTransfer.dropEffect = 'move';
                updateTarget({ kind: 'tab', tab: value });
              }}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) updateTarget(null);
              }}
              onDrop={handleDrop}
            >
              <Icon size={14} aria-hidden="true" />
              <span>{label}</span>
              <small>{categoryCounts[value]}</small>
            </button>
          );
        })}
      </div>

      {categoryAssets.length > 0 ? (
        <div className="asset-library-filter">
          <label className="asset-library-search">
            <Search size={13} aria-hidden="true" />
            <input
              type="search"
              placeholder={`搜索${categoryLabel}名称`}
              aria-label={`搜索${categoryLabel}名称`}
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
          </label>
          {!workspaceMode ? (
            <button type="button" className="asset-icon-button" aria-pressed={largeTiles}
              aria-label="大图模式" title={largeTiles ? '切换为小图' : '切换为大图'}
              onClick={() => setLargeTiles(!largeTiles)}>
              <Grid2X2 size={16} />
            </button>
          ) : null}
        </div>
      ) : null}

      {notice ? (
        <p className="asset-library-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice('')} aria-label="关闭提示"><X size={12} /></button>
        </p>
      ) : null}

      {!workspaceMode && referenceMode && categoryAssets.length > 0 ? (
        <button type="button" className="asset-reference-mode" onClick={onSwitchReferenceMode}>
          <ImagePlus size={15} aria-hidden="true" />
          切换到{referenceMode}，使用参考图
        </button>
      ) : null}

      <div
        className="asset-library-body"
        ref={bodyRef}
        id="asset-library-tabpanel"
        role="tabpanel"
        aria-labelledby={`asset-tab-${category}`}
        onDragOver={(event) => handleDragOver(event, null)}
        onDrop={handleDrop}
      >
        {loading && assets.length === 0 ? (
          <p className="asset-library-state"><Loader2 className="spin" size={16} /> 正在读取资产库…</p>
        ) : loadError && assets.length === 0 ? (
          <div className="asset-library-state error">
            <AlertTriangle size={16} />
            <span>{formatUserError(loadError)}</span>
            <button type="button" onClick={refresh}>重试</button>
          </div>
        ) : categoryAssets.length === 0 ? (
          <button
            type="button"
            className={`asset-library-empty ${reorder?.target?.kind === 'end' ? 'drop-target' : ''}`}
            onClick={() => fileInputRef.current?.click()}
          >
            <span className="asset-photo-stack" aria-hidden="true">
              <img src={street} alt="" draggable="false" />
              <img src={category === 'scene' ? portrait : forest} alt="" draggable="false" />
              <img src={category === 'scene' ? forest : portrait} alt="" draggable="false" />
            </span>
            <strong>{reorder ? `松开移到「${categoryLabel}」` : `拖入${categoryLabel}图片`}</strong>
            <span className="asset-upload-label"><Upload size={14} />上传图片</span>
          </button>
        ) : visibleAssets.length === 0 ? (
          <p className="asset-library-state" role="status">
            没有名称包含「{query.trim()}」的素材
            <button type="button" onClick={() => setQuery('')}>清除搜索</button>
          </p>
        ) : (
          <ul className={largeTiles ? 'asset-library-grid large-tiles' : 'asset-library-grid'}>
            {visibleAssets.map((asset) => (
              <AssetTile
                key={asset.id}
                asset={asset}
                token={token}
                sessionKey={sessionKey}
                enabled={open}
                scrollRootRef={bodyRef}
                canUseInComposer={canUseInComposer}
                composerHint={composerHint}
                onUseInComposer={onUseInComposer}
                onPreview={setPreviewAssetId}
                onSendToAgent={onSendToAgent}
                agentTarget={agentTarget}
                onRename={renameAsset}
                onDelete={deleteAsset}
                onRetry={uploadOne}
                onMoveCategory={moveToCategory}
                reorder={tileReorderProps(asset)}
              />
            ))}
          </ul>
        )}
      </div>

      {!loading && !loadError && !workspaceMode ? (
        <footer className="asset-library-footer">
          <div className="asset-library-usage">
            <Images size={14} />
            <span>{readyCount}{capacity ? ` / ${capacity}` : ''} 张</span>
            <span>{formatAssetSize(totalBytes)}{byteCapacity ? ` / ${formatAssetSize(byteCapacity)}` : ''}</span>
          </div>
          {capacity ? <progress aria-label="资产库图片容量" value={readyCount} max={capacity} /> : null}
          <span>{assets.length && composerHint && !referenceMode ? composerHint
            : assets.length ? '拖动图片可排序，拖到分类上可移动。' : '支持 JPG、PNG 和 WebP 图片。'}</span>
        </footer>
      ) : assets.length > 0 ? (
        <p className="asset-library-footer">点击查看全图，拖动可排序、切换分类或添加参考。</p>
      ) : null}

      {dragging ? (
        <div className="asset-library-dropzone" aria-hidden="true">
          <Upload size={22} />
          <span>松开即可添加到「{categoryLabel}」</span>
        </div>
      ) : null}
      <p className="sr-only" aria-live="polite">{announcement}</p>
      {touchGhost ? createPortal(
        <div
          className="asset-drag-ghost"
          aria-hidden="true"
          style={{ left: touchGhost.x, top: touchGhost.y, width: touchGhost.size, height: touchGhost.size }}
        >
          {touchGhost.url ? <img src={touchGhost.url} alt="" draggable={false} /> : <Images size={18} />}
        </div>,
        document.body,
      ) : null}
      {!workspaceMode ? <PanelResizeHandle panelRef={panelRef} {...panelWidth} /> : null}
      {open && previewAsset ? (
        <AssetImagePreview key={previewAsset.id} asset={previewAsset} token={token} sessionKey={sessionKey} onClose={() => setPreviewAssetId(null)} />
      ) : null}
    </Panel>
  );
});

export default AssetLibraryPanel;
