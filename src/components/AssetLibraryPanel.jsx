import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  Bot,
  Check,
  ImagePlus,
  Images,
  Loader2,
  Pencil,
  Plus,
  Search,
  Trash2,
  Upload,
  X,
} from 'lucide-react';
import { apiRequest, apiRequestPolicies } from '../utils/api';
import { forgetAsset, loadAssetThumbUrl, rememberAssetBlob } from '../utils/assetBlobs';
import { formatAssetSize, writeDraggedAsset } from '../utils/assetLibrary';
import { formatUserError } from '../utils/userErrors';
import { clampWidth, sidebarMaxWidth } from '../utils/panelWidth';

const ASSET_ACCEPT = 'image/jpeg,image/png,image/webp,.jpg,.jpeg,.jpe,.jfif,.png,.webp';
const ASSET_IMAGE_PATTERN = /\.(?:jpe?g|jpe|jfif|png|webp)$/i;
const ASSET_IMAGE_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/pjpeg', 'image/png', 'image/x-png', 'image/webp']);

function isImageFile(file) {
  return ASSET_IMAGE_TYPES.has(String(file?.type || '').toLowerCase()) || ASSET_IMAGE_PATTERN.test(String(file?.name || ''));
}

/** Loads the thumbnail once the tile scrolls into view. */
function useAssetThumb(id, token, previewUrl) {
  const ref = useRef(null);
  const [state, setState] = useState({ id: '', url: '', failed: false });
  useEffect(() => {
    if (previewUrl || !id || !token) return undefined;
    const node = ref.current;
    let cancelled = false;
    const load = () => {
      loadAssetThumbUrl(id, token)
        .then((url) => !cancelled && setState({ id, url, failed: false }))
        .catch(() => !cancelled && setState({ id, url: '', failed: true }));
    };
    if (!node || typeof IntersectionObserver === 'undefined') {
      load();
      return () => {
        cancelled = true;
      };
    }
    const observer = new IntersectionObserver((entries) => {
      if (entries.some((entry) => entry.isIntersecting)) {
        observer.disconnect();
        load();
      }
    }, { rootMargin: '200px' });
    observer.observe(node);
    return () => {
      cancelled = true;
      observer.disconnect();
    };
  }, [id, token, previewUrl]);
  if (previewUrl) return { ref, url: previewUrl, failed: false };
  return { ref, url: state.id === id ? state.url : '', failed: state.id === id && state.failed };
}

function AssetTile({
  asset,
  token,
  canUseInComposer,
  composerHint,
  onUseInComposer,
  onPreview,
  onSendToAgent,
  onRename,
  onDelete,
}) {
  const { ref, url, failed } = useAssetThumb(asset.id, token, asset.previewUrl);
  const [renaming, setRenaming] = useState(false);
  const [draftName, setDraftName] = useState(asset.name);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const confirmTimer = useRef(null);
  const pending = asset.status === 'uploading';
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

  return (
    <li
      className={`asset-tile ${pending ? 'pending' : ''} ${errored ? 'error' : ''}`}
      draggable={!pending && !errored && !renaming}
      onDragStart={(event) => writeDraggedAsset(event.dataTransfer, asset)}
      title={errored ? formatUserError(asset.error) : asset.name}
    >
      <button
        type="button"
        className="asset-tile-thumb"
        ref={ref}
        disabled={pending || errored}
        onClick={() => onPreview(asset.id)}
        aria-label={`查看 ${asset.name} 全图`}
        aria-haspopup="dialog"
        title="点击查看全图"
      >
        {url && !failed ? <img src={url} alt="" draggable={false} /> : <Images size={18} aria-hidden="true" />}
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
            title="发给 AI 导演"
            aria-label={`将 ${asset.name} 发给 AI 导演`}
          >
            <Bot size={13} />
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

      {errored ? (
        <button type="button" className="asset-tile-dismiss" onClick={() => onDelete(asset)} aria-label="移除失败的上传">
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

function AssetImagePreview({ asset, token, onClose }) {
  // The cached URL contains the original upload, not a resized thumbnail.
  const { ref, url, failed } = useAssetThumb(asset.id, token, asset.previewUrl);
  const [imageFailed, setImageFailed] = useState(false);
  const titleId = useId();

  useEffect(() => {
    const dialog = ref.current;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    dialog.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      dialog.close();
      document.body.style.overflow = previousOverflow;
      if (previousFocus?.isConnected) previousFocus.focus({ preventScroll: true });
    };
  }, [ref]);

  return createPortal(
    <dialog
      ref={ref}
      className="asset-image-preview"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <header className="asset-image-preview-header">
        <h2 id={titleId} title={asset.name}>{asset.name}</h2>
        <button type="button" onClick={onClose} aria-label="关闭图片预览" title="关闭（Esc）" autoFocus>
          <X size={20} />
        </button>
      </header>
      <div className="asset-image-preview-stage">
        {failed || imageFailed ? (
          <p role="alert"><AlertTriangle size={20} />图片加载失败，请关闭后重试。</p>
        ) : url ? (
          <img src={url} alt={asset.name} onError={() => setImageFailed(true)} />
        ) : (
          <p role="status"><Loader2 className="spin" size={20} />正在加载原图…</p>
        )}
      </div>
    </dialog>,
    document.body,
  );
}

let uploadSequence = 0;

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
function usePanelWidth(panelRef) {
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
    apply(preferredRef.current);
    // Re-fit the saved width when the window shrinks or grows.
    const handleResize = () => apply(preferredRef.current);
    window.addEventListener('resize', handleResize);
    return () => window.removeEventListener('resize', handleResize);
  }, [apply]);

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

export default function AssetLibraryPanel({
  auth,
  open,
  onClose,
  canUseInComposer,
  composerHint,
  onUseInComposer,
  onSendToAgent,
  onAssetDeleted,
}) {
  const token = auth?.token;
  const [assets, setAssets] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState('');
  const [notice, setNotice] = useState('');
  const [query, setQuery] = useState('');
  const [dragging, setDragging] = useState(false);
  const [previewAssetId, setPreviewAssetId] = useState(null);
  const fileInputRef = useRef(null);
  const panelRef = useRef(null);
  const panelWidth = usePanelWidth(panelRef);
  const previewUrls = useRef(new Set());

  const refresh = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setLoadError('');
    try {
      const list = await apiRequest('/agent/assets', { authToken: token });
      setAssets((current) => [
        ...current.filter((item) => item.status === 'uploading'),
        ...(Array.isArray(list) ? list : []).map((item) => ({ ...item, status: 'ready' })),
      ]);
    } catch (error) {
      setLoadError(error.message || '资产库读取失败');
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    refresh();
  }, [refresh]);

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
    const formData = new FormData();
    formData.append('image', placeholder.file, placeholder.name);
    try {
      const saved = await apiRequest('/agent/assets', {
        method: 'POST',
        authToken: token,
        body: formData,
        requestPolicy: { ...apiRequestPolicies.uploadAgentReference, requestLabel: `上传「${placeholder.name}」到资产库` },
      });
      // Seed the cache with the local file so the new tile needs no download.
      rememberAssetBlob(saved.id, placeholder.file);
      setAssets((current) => current.map((item) => (
        // Keep the local preview: the tile shows at once and needs no download.
        item.id === placeholder.id ? { ...saved, previewUrl: placeholder.previewUrl, status: 'ready' } : item
      )));
    } catch (error) {
      setAssets((current) => current.map((item) => (
        item.id === placeholder.id ? { ...item, status: 'error', error: error.message } : item
      )));
    }
  }

  function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    const images = files.filter(isImageFile);
    setNotice(images.length < files.length ? `已忽略 ${files.length - images.length} 个文件：资产库只支持 JPG、PNG、WebP 图片。` : '');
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
        status: 'uploading',
      };
    });
    if (!placeholders.length) return;
    setAssets((current) => [...placeholders, ...current]);
    // One at a time keeps the per-user quota checks accurate.
    placeholders.reduce((chain, item) => chain.then(() => uploadOne(item)), Promise.resolve());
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

  const normalizedQuery = query.trim().toLocaleLowerCase();
  const visibleAssets = normalizedQuery
    ? assets.filter((item) => item.name.toLocaleLowerCase().includes(normalizedQuery))
    : assets;
  const readyCount = assets.filter((item) => item.status === 'ready').length;
  const totalBytes = assets.reduce((sum, item) => sum + (item.status === 'ready' ? Number(item.size) || 0 : 0), 0);
  const previewAsset = assets.find((item) => item.id === previewAssetId);

  return (
    <aside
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
        <span className="asset-library-mark"><Images size={16} /></span>
        <span className="asset-library-title">
          <strong>资产库</strong>
          <small>{readyCount ? `${readyCount} 张图片 · ${formatAssetSize(totalBytes)}` : '保存常用图片素材'}</small>
        </span>
        <span className="asset-library-actions">
          <button type="button" className="asset-icon-button" onClick={() => fileInputRef.current?.click()} title="添加图片" aria-label="添加图片">
            <Plus size={16} />
          </button>
          <button type="button" className="asset-icon-button" onClick={() => { setPreviewAssetId(null); onClose(); }} title="收起资产库" aria-label="收起资产库">
            <X size={16} />
          </button>
        </span>
        <input
          ref={fileInputRef}
          type="file"
          accept={ASSET_ACCEPT}
          multiple
          hidden
          onChange={(event) => {
            addFiles(event.target.files);
            event.target.value = '';
          }}
        />
      </header>

      {assets.length > 0 ? (
        <label className="asset-library-search">
          <Search size={13} aria-hidden="true" />
          <input
            type="search"
            placeholder="搜索素材名称"
            aria-label="搜索素材名称"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </label>
      ) : null}

      {notice ? (
        <p className="asset-library-notice" role="status">
          <span>{notice}</span>
          <button type="button" onClick={() => setNotice('')} aria-label="关闭提示"><X size={12} /></button>
        </p>
      ) : null}

      <div className="asset-library-body">
        {loading && assets.length === 0 ? (
          <p className="asset-library-state"><Loader2 className="spin" size={16} /> 正在读取资产库…</p>
        ) : loadError && assets.length === 0 ? (
          <div className="asset-library-state error">
            <AlertTriangle size={16} />
            <span>{formatUserError(loadError)}</span>
            <button type="button" onClick={refresh}>重试</button>
          </div>
        ) : assets.length === 0 ? (
          <button type="button" className="asset-library-empty" onClick={() => fileInputRef.current?.click()}>
            <Upload size={20} />
            <strong>拖入或点击上传图片</strong>
            <small>支持 JPG、PNG、WebP，单张 10MB 以内。保存后可在创作台和 AI 导演中反复引用。</small>
          </button>
        ) : visibleAssets.length === 0 ? (
          <p className="asset-library-state">没有名称包含「{query.trim()}」的素材</p>
        ) : (
          <ul className="asset-library-grid">
            {visibleAssets.map((asset) => (
              <AssetTile
                key={asset.id}
                asset={asset}
                token={token}
                canUseInComposer={canUseInComposer}
                composerHint={composerHint}
                onUseInComposer={onUseInComposer}
                onPreview={setPreviewAssetId}
                onSendToAgent={onSendToAgent}
                onRename={renameAsset}
                onDelete={deleteAsset}
              />
            ))}
          </ul>
        )}
      </div>

      {assets.length > 0 ? (
        <p className="asset-library-footer">点击图片查看全图；使用图片上的按钮，或拖到创作台 / AI 导演输入框添加参考</p>
      ) : null}

      {dragging ? (
        <div className="asset-library-dropzone" aria-hidden="true">
          <Upload size={22} />
          <span>松开即可添加到资产库</span>
        </div>
      ) : null}
      <PanelResizeHandle panelRef={panelRef} {...panelWidth} />
      {open && previewAsset ? (
        <AssetImagePreview key={previewAsset.id} asset={previewAsset} token={token} onClose={() => setPreviewAssetId(null)} />
      ) : null}
    </aside>
  );
}
