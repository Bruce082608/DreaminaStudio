import { memo, useCallback, useEffect, useImperativeHandle, useRef, useState } from 'react';
import {
  ArrowLeft,
  Check,
  Download,
  Ellipsis,
  ExternalLink,
  FolderInput,
  FolderOpen,
  FolderPlus,
  ListChecks,
  Loader2,
  MessageSquareText,
  PencilLine,
  RotateCcw,
  Search,
  Target,
  Trash2,
  X,
} from 'lucide-react';
import {
  ComposerImageIcon,
  ComposerVideoIcon,
  StudioDirectorIcon,
  StudioFolderIcon,
  StudioInboxIcon,
} from './StudioIcons';
import { getTaskTypeOption, taskMediaKind } from '../config/creation';
import { apiRequest } from '../utils/api';
import { activeRunStatuses, runStatusLabels } from '../utils/appConstants';
import {
  HISTORY_CATEGORIES,
  UNFILED_FOLDER_KEY,
  buildFolderItem,
  buildHistoryItems,
  coverRuns,
  parsePlanKey,
} from '../utils/historyGroups';
import { formatGenerationError } from '../utils/generationErrors';
import { formatProjectDuration, formatProjectTime } from '../utils/queueFormat';
import { downloadHistoryItem, downloadLocationMessage, getHistoryDownloadFiles } from '../utils/historyDownloads';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import { PHONE_QUERY } from '../utils/mobileNav';
import { isInsideSheet } from '../utils/phoneSheet';
import { formatUserError } from '../utils/userErrors';
import useHistory from '../hooks/useHistory';
import useFlip from '../hooks/useFlip';
import PhoneSheetPortal from './PhoneSheetPortal';
import RunMedia from './RunMedia';
import FolderPicker from './workspace/FolderPicker';
import '../styles/workspace-history.css';

const DEFAULT_PAGE_SIZE = 12;
const FOLDER_PAGE_SIZE = 48;
const FOLDER_REQUEST_LIMIT = 200;

// Same rule as WorkspacePage: older runs have no taskType stored.
function inferProjectTaskType(project) {
  if (project?.taskType) return project.taskType;
  return (project?.imageIds || []).length > 0 ? 'multimodal2video' : 'text2video';
}

function runMediaKind(run) {
  return run.mediaType || taskMediaKind(inferProjectTaskType(run));
}

function isFolderKey(key) {
  return String(key || '').startsWith('folder:');
}

// The server's small cover (a cached JPEG of tens of KB) instead of the
// original output; any load error falls back to the original file.
function CoverImage({ src, fallback }) {
  const [state, setState] = useState('loading');
  // Covers already in the browser cache show at once; fresh ones focus in.
  const showIfCached = useCallback((node) => {
    if (node?.complete && node.naturalWidth) setState((current) => (current === 'loading' ? 'cached' : current));
  }, []);
  if (state === 'failed') return fallback;
  return (
    <img
      alt=""
      className={`history-cover motion-fade ${state === 'loaded' ? 'is-loaded is-focusing' : state === 'cached' ? 'is-loaded' : ''}`}
      decoding="async"
      loading="lazy"
      onError={() => setState('failed')}
      onLoad={() => setState('loaded')}
      ref={showIfCached}
      src={src}
    />
  );
}

function RunPreview({ run, iconSize = 26, token }) {
  const media = <RunOriginalPreview run={run} iconSize={iconSize} token={token} />;
  // The URL changes once a day; a new one starts over with a fresh fallback.
  return run.previewUrl ? <CoverImage key={run.previewUrl} src={run.previewUrl} fallback={media} /> : media;
}

function RunOriginalPreview({ run, iconSize, token }) {
  const scene = run.scenes?.[0];
  if (runMediaKind(run) === 'image') {
    const previewUrl = scene?.mediaUrls?.[0] || run.finalVideoUrl || scene?.videoUrl;
    return previewUrl
      ? <RunMedia runId={run.id} token={token} src={previewUrl} kind="image" preview />
      : <span className="single-history-placeholder"><ComposerImageIcon size={iconSize} /></span>;
  }
  const previewUrl = run.finalVideoUrl || scene?.videoUrl || scene?.mediaUrls?.[0];
  return previewUrl
    ? <RunMedia runId={run.id} token={token} src={previewUrl} iconSize={iconSize} preview />
    : <span className="single-history-placeholder"><ComposerVideoIcon size={iconSize} /></span>;
}

// A finished result needs no badge; only states that want attention get one.
function RunStatusBadge({ status, retryPending }) {
  if (status === 'completed') return null;
  if (retryPending) return <em className="single-run-status queued">等待重试</em>;
  return <em className={`single-run-status ${status}`}>{runStatusLabels[status] || status}</em>;
}

function DeleteRunButton({ run, label, actions, deletesAttempts = false }) {
  const { confirmDeleteId, deletingProjectId, deleteProject, requestDeleteConfirmation } = actions;
  if (activeRunStatuses.has(run.status)) return null;
  const confirming = confirmDeleteId === run.id;
  return (
    <button
      aria-label={confirming ? `确认删除${label}` : `删除${label}`}
      className={`history-delete-button ${confirming ? 'confirming' : ''}`}
      disabled={Boolean(deletingProjectId)}
      onClick={() => (confirming ? deleteProject(run) : requestDeleteConfirmation(run.id))}
      title={confirming ? (deletesAttempts ? '再次点击，确认删除该镜头及其重试记录' : '再次点击，确认删除该记录') : '删除该记录'}
      type="button"
    >
      {deletingProjectId === run.id ? <Loader2 className="spin" size={13} /> : <Trash2 size={13} />}
      {confirming ? <span>确认删除</span> : null}
    </button>
  );
}

function HistoryDownloadButton({ item, token, userId }) {
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState('');
  const [feedback, setFeedback] = useState(null);
  const controllerRef = useRef(null);
  useEffect(() => () => controllerRef.current?.abort(), []);
  useEffect(() => {
    if (!feedback || feedback.error) return undefined;
    const timer = window.setTimeout(() => setFeedback(null), 5000);
    return () => window.clearTimeout(timer);
  }, [feedback]);
  const count = item.kind === 'folder'
    ? item.counts.completed
    : item.summaryOnly ? item.downloadCount : getHistoryDownloadFiles(item).length;
  if (!count) return null;
  const label = item.kind === 'director'
    ? `下载全部视频（${count} 个，ZIP）`
    : item.kind === 'folder'
      ? `下载文件夹内全部结果（${count} 条，ZIP）`
      : count > 1 ? `下载全部文件（${count} 个，ZIP）` : '下载文件';

  async function handleDownload() {
    if (controllerRef.current) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setBusy(true);
    setProgress('');
    setFeedback(null);
    try {
      const result = await downloadHistoryItem(item, {
        authToken: token,
        userId,
        signal: controller.signal,
        onProgress: (done, total) => setProgress(`${done}/${total}`),
      });
      const message = downloadLocationMessage(result);
      if (message && !controller.signal.aborted) setFeedback({ message });
    } catch (cause) {
      if (!controller.signal.aborted) {
        setFeedback({
          error: true,
          message: cause instanceof TypeError ? '下载失败，请检查网络后重试。' : cause.message || '下载失败，请稍后重试。',
        });
      }
    } finally {
      controllerRef.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="history-download-control">
      <button
        className="history-icon-button history-download-button"
        type="button"
        aria-label={busy ? `正在下载 ${progress}` : label}
        title={busy ? `正在准备下载 ${progress}` : label}
        disabled={busy}
        onClick={handleDownload}
      >
        {busy ? <Loader2 className="spin" size={15} /> : <Download size={15} />}
        {busy && progress ? <span>{progress}</span> : null}
      </button>
      {feedback ? (
        <span className={`history-download-feedback${feedback.error ? ' is-error' : ''}`}
          role={feedback.error ? 'alert' : 'status'}>
          {feedback.error ? formatUserError(feedback.message) : feedback.message}
        </span>
      ) : null}
    </div>
  );
}

/** Edits a name in place: Enter saves, Escape or leaving the field cancels. */
function InlineRename({ label, onCancel, onSubmit, placeholder = '', value }) {
  const [name, setName] = useState(value);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inputRef = useRef(null);
  useEffect(() => {
    inputRef.current?.focus({ preventScroll: true });
    inputRef.current?.select();
  }, []);

  async function submit(event) {
    event.preventDefault();
    const trimmed = name.trim();
    if (busy) return;
    if (!trimmed || trimmed === value) {
      onCancel();
      return;
    }
    setBusy(true);
    try {
      await onSubmit(trimmed);
    } catch (cause) {
      setError(cause.message);
      setBusy(false);
      inputRef.current?.focus();
    }
  }

  return (
    <form className="history-rename" onSubmit={submit}>
      <input
        aria-label={label}
        disabled={busy}
        maxLength={60}
        onBlur={() => { if (!busy && !error) onCancel(); }}
        onChange={(event) => { setName(event.target.value); setError(''); }}
        onKeyDown={(event) => { if (event.key === 'Escape') { event.stopPropagation(); onCancel(); } }}
        placeholder={placeholder}
        ref={inputRef}
        type="text"
        value={name}
      />
      <button
        aria-label="保存名称"
        disabled={busy}
        onPointerDown={(event) => event.preventDefault()}
        onMouseDown={(event) => event.preventDefault()}
        type="submit"
      >
        {busy ? <Loader2 className="spin" size={13} /> : <Check size={13} />}
      </button>
      {error ? <small role="alert">{formatUserError(error)}</small> : null}
    </form>
  );
}

/** The ⋯ menu on a folder card. */
function CardMenu({ items, label }) {
  const [isOpen, setIsOpen] = useState(false);
  const rootRef = useRef(null);
  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!isInsideSheet(rootRef.current, event.target)) setIsOpen(false);
    };
    const handleEscape = (event) => { if (event.key === 'Escape') setIsOpen(false); };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);
  const visible = items.filter(Boolean);
  if (!visible.length) return null;
  return (
    <div className={`history-card-menu ${isOpen ? 'is-open' : ''}`} ref={rootRef}>
      <button
        aria-expanded={isOpen}
        aria-haspopup="menu"
        aria-label={label}
        className="history-icon-button"
        onClick={() => setIsOpen((open) => !open)}
        title="更多操作"
        type="button"
      >
        <Ellipsis size={15} />
      </button>
      {isOpen ? (
        <PhoneSheetPortal>
          <div className="history-card-menu-backdrop" aria-hidden="true" onClick={() => setIsOpen(false)} />
          <div className="history-card-menu-list" role="menu">
            <div className="history-card-menu-sheet-title" aria-hidden="true">{label}</div>
            {visible.map((item) => (
              <button
                className={item.danger ? 'danger' : ''}
                key={item.label}
                onClick={() => {
                  // A destructive item asks once more in place before it runs.
                  if (!item.keepOpen) setIsOpen(false);
                  item.onSelect();
                }}
                role="menuitem"
                type="button"
              >
                <item.icon size={14} />
                <span>{item.label}</span>
                {item.hint ? <small>{item.hint}</small> : null}
              </button>
            ))}
          </div>
        </PhoneSheetPortal>
      ) : null}
    </div>
  );
}

function RunCard({ run, shot, actions, selection, children }) {
  const { activeRunId, openProject, restoreProjectForEditing, restoringProjectId } = actions;
  const taskLabel = getTaskTypeOption(inferProjectTaskType(run)).label;
  const mediaKind = runMediaKind(run);
  const title = run.idea || taskLabel;
  const selecting = Boolean(selection?.active);
  const selected = selecting && selection.ids.has(run.id);
  return (
    <article className={`single-history-card ${activeRunId === run.id ? 'active' : ''} ${shot ? 'shot' : ''} ${selected ? 'selected' : ''}`}
      data-flip-key={run.id}>
      <button
        aria-label={selecting ? `${selected ? '取消选择' : '选择'}${title}` : `查看${title}`}
        aria-pressed={selecting ? selected : undefined}
        className="single-history-preview"
        disabled={selection?.busy}
        onClick={() => (selecting ? selection.toggle(run.id) : openProject(run))}
        type="button"
      >
        <RunPreview run={run} token={actions.token} />
        <RunStatusBadge status={run.status} retryPending={run.retryPending} />
        {selecting ? <span className="history-select-mark" aria-hidden="true">{selected ? <Check size={13} /> : null}</span> : null}
        {shot?.attempt > 1 ? (
          <span className="history-attempt-badge"><RotateCcw size={10} />第 {shot.attempt} 次</span>
        ) : null}
      </button>
      {selecting ? null : <DeleteRunButton run={run} label={title} actions={actions} deletesAttempts={Boolean(shot)} />}
      <div className="single-history-body">
        {shot ? (
          <span className="history-shot-label">
            <b>{String(shot.index + 1).padStart(2, '0')}</b>
            {shot.title}
          </span>
        ) : null}
        <strong title={run.idea || ''}>{title}</strong>
        <small>
          {formatProjectTime(run.createdAt)}
          {' · '}
          {taskLabel}
          {mediaKind === 'video' ? ` · ${formatProjectDuration(run.duration)}` : ''}
          {mediaKind === 'image' && Number(run.generateNum) > 1 ? ` · ${run.generateNum} 张` : ''}
          {run.ratio ? ` · ${run.ratio}` : ''}
        </small>
        {run.status === 'failed' && (
          <div className="history-failure">{formatGenerationError(run.error || run.scenes?.find(scene => scene.error)?.error)}</div>
        )}
        <div className="history-card-actions">
          <button
            aria-label={`重新编辑${title}`}
            className="history-edit-button"
            disabled={Boolean(restoringProjectId) || selecting}
            onClick={() => restoreProjectForEditing(run)}
            type="button"
          >
            {restoringProjectId === run.id ? <Loader2 className="spin" size={14} /> : <PencilLine size={14} />}
            <span>{restoringProjectId === run.id ? '恢复中' : '重新编辑'}</span>
          </button>
          <HistoryDownloadButton item={{ kind: 'run', run }} token={actions.token} userId={actions.userId} />
        </div>
        {run.autoRetry?.enabled && !selecting ? (
          <button className="run-stop-retry" type="button" disabled={Boolean(actions.retryChangingRunId)}
            aria-busy={actions.retryChangingRunId === run.id} onClick={() => actions.stopAutoRetry(run.id)}>
            {actions.retryChangingRunId === run.id ? <Loader2 className="spin" size={14} /> : <X size={14} />}
            取消自动提交
          </button>
        ) : run.autoRetry?.stopped ? <small>已取消自动提交</small> : null}
        {actions.retryRequestError?.runId === run.id && run.autoRetry?.enabled ? (
          <small className="single-result-retry-error" role="alert">{formatUserError(actions.retryRequestError.message)}</small>
        ) : null}
        {run.previousFailures?.length > 0 && !selecting && (
          <details className="history-older-attempts">
            <summary>查看之前 {run.previousFailures.length} 次失败原因</summary>
            <ul>{run.previousFailures.map(item => (
              <li key={item.attempt}>
                <span>第 {item.attempt} 次 · {formatProjectTime(item.createdAt)}</span>
                <div className="history-failure">{formatGenerationError(item.error)}</div>
              </li>
            ))}</ul>
          </details>
        )}
        {children}
      </div>
    </article>
  );
}

function OlderAttempts({ shot, actions }) {
  if (!shot.olderRuns.length) return null;
  return (
    <details className="history-older-attempts">
      <summary>之前 {shot.olderRuns.length} 次尝试{shot.olderRuns.some(run => run.status === 'failed') ? ' · 查看失败原因' : ''}</summary>
      <ul>
        {shot.olderRuns.map((run) => (
          <li key={run.id}>
            <span>
              <strong>第 {parsePlanKey(run.idempotencyKey).attempt + 1} 次</strong>
              <em className={`single-run-status ${run.status}`}>{runStatusLabels[run.status] || run.status}</em>
              <small>{formatProjectTime(run.createdAt)}</small>
            </span>
            {run.status === 'failed' && <div className="history-failure">{formatGenerationError(run.error)}</div>}
            <p title={run.idea || ''}>{run.idea}</p>
            <div>
              <button type="button" onClick={() => actions.openProject(run)}>
                <ExternalLink size={12} />打开
              </button>
              <HistoryDownloadButton item={{ kind: 'run', run }} token={actions.token} userId={actions.userId} />
              <DeleteRunButton run={run} label={run.idea || '这次尝试'} actions={actions} />
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

function groupStatus(group) {
  if (group.counts.active) return { key: 'generating', label: `${group.counts.active} 个生成中` };
  if (group.counts.failed) return { key: 'failed', label: `${group.counts.failed} 个失败` };
  return null;
}

function groupUnit(group) {
  return group.kind === 'director' ? '个镜头' : '条';
}

function groupProgress(group) {
  if (!group.shotCount) return '还没有内容';
  const parts = [`${group.counts.completed}/${group.shotCount} 已完成`];
  if (group.counts.active) parts.push(`${group.counts.active} 个生成中`);
  if (group.counts.failed) parts.push(`${group.counts.failed} 个失败`);
  return parts.join(' · ');
}

function GroupKind({ group }) {
  if (group.kind === 'director') return <span className="history-folder-kind"><StudioDirectorIcon size={14} />AI 导演</span>;
  if (group.system) return <span className="history-folder-kind"><StudioInboxIcon size={14} />默认文件夹</span>;
  return <span className="history-folder-kind"><StudioFolderIcon size={14} />文件夹</span>;
}

function FolderCard({ group, active, isOutput, token, userId, renaming, confirmingDelete, handlers, index = 0 }) {
  const covers = coverRuns(group);
  const status = groupStatus(group);
  const isUserFolder = group.kind === 'folder' && !group.system;
  return (
    <article className={`single-history-card history-folder-card ${active ? 'active' : ''} ${isOutput ? 'is-output' : ''}`}
      data-flip-key={group.id} style={{ '--i': index }}>
      <button
        className="single-history-preview history-folder-cover"
        onClick={handlers.onOpen}
        type="button"
        aria-label={`打开「${group.title}」，${group.shotCount} ${groupUnit(group)}`}
      >
        {covers.length ? (
          <span className={`history-folder-tiles count-${Math.min(covers.length, 4)}`}>
            {covers.map((run) => (
              <span className="history-folder-tile" key={run.id}><RunPreview run={run} token={token} iconSize={18} /></span>
            ))}
          </span>
        ) : (
          <span className="history-folder-blank"><FolderOpen size={24} /><small>空文件夹</small></span>
        )}
        {status ? <em className={`single-run-status ${status.key}`}>{status.label}</em> : null}
        {group.shotCount ? (
          <span className="history-folder-count">{group.shotCount} {groupUnit(group)}</span>
        ) : null}
      </button>
      <div className="single-history-body">
        <div className="history-folder-tags">
          <GroupKind group={group} />
          {isOutput ? <span className="history-output-tag"><Target size={11} />当前输出</span> : null}
        </div>
        {renaming ? (
          <InlineRename
            label={`重命名「${group.title}」`}
            onCancel={handlers.onRenameCancel}
            onSubmit={handlers.onRename}
            value={group.title}
          />
        ) : (
          <strong onDoubleClick={handlers.onRenameStart} title={`${group.title}（双击重命名）`}>{group.title}</strong>
        )}
        <small>{group.time ? `${formatProjectTime(group.time)} · ` : ''}{groupProgress(group)}</small>
        <div className="history-card-actions">
          <button className="history-edit-button" onClick={handlers.onOpen} type="button">
            <FolderOpen size={14} />
            <span>打开</span>
          </button>
          <HistoryDownloadButton item={group} token={token} userId={userId} />
          <CardMenu
            label={`「${group.title}」的更多操作`}
            items={[
              { label: '重命名', icon: PencilLine, onSelect: handlers.onRenameStart },
              group.kind === 'folder' && !isOutput
                ? { label: '设为输出文件夹', icon: Target, onSelect: handlers.onUse }
                : null,
              group.kind === 'director' && group.conversationId && handlers.onOpenConversation
                ? { label: '打开对话', icon: MessageSquareText, onSelect: handlers.onOpenConversation }
                : null,
              isUserFolder ? {
                label: confirmingDelete ? '再点一次确认删除' : '删除文件夹',
                hint: '记录移到未归档',
                icon: Trash2,
                danger: true,
                keepOpen: !confirmingDelete,
                onSelect: handlers.onDelete,
              } : null,
            ]}
          />
        </div>
      </div>
    </article>
  );
}

function FolderView({ group, actions, folders, handlers, renaming, isOutput, loadingMore, confirmingDelete }) {
  const status = groupStatus(group);
  const isFolder = group.kind === 'folder';
  const [selecting, setSelecting] = useState(false);
  const [selectedIds, setSelectedIds] = useState(() => new Set());
  const [selectionError, setSelectionError] = useState('');
  const [deleteConfirmation, setDeleteConfirmation] = useState(null);
  const [deleting, setDeleting] = useState(false);
  const [deletingShotId, setDeletingShotId] = useState('');
  const cardActions = { ...actions, deletingProjectId: deletingShotId || actions.deletingProjectId };
  const selection = {
    active: selecting,
    busy: deleting,
    ids: selectedIds,
    toggle: (id) => {
      setDeleteConfirmation(null);
      setSelectedIds((current) => {
        const next = new Set(current);
        if (next.has(id)) next.delete(id); else next.add(id);
        return next;
      });
    },
  };
  // Records that left the folder are no longer selectable.
  const displayedRuns = isFolder ? group.runs : group.plans.flatMap((plan) => plan.shots.map((shot) => shot.run));
  const selectedRuns = displayedRuns.filter((run) => selectedIds.has(run.id));
  const selectedHere = selectedRuns.map((run) => run.id);
  const confirming = deleteConfirmation === JSON.stringify(selectedHere);
  const selectedActive = selectedRuns.some((run) => activeRunStatuses.has(run.status));
  const allSelected = selectedHere.length === displayedRuns.length;
  const runGridRef = useRef(null);
  useFlip(runGridRef, isFolder ? group.runs.map((run) => run.id) : []);

  function stopSelecting() {
    setSelecting(false);
    setSelectedIds(new Set());
    setSelectionError('');
    setDeleteConfirmation(null);
  }

  const viewRef = useRef(null);
  useEffect(() => (selecting ? registerNativeBackHandler(() => {
    if (!viewRef.current?.getClientRects().length) return false;
    stopSelecting();
    return true;
  }, { layer: 'view' }) : undefined), [selecting]);

  async function moveSelected(key) {
    await handlers.onMove(selectedHere, key);
    stopSelecting();
  }

  async function deleteSelected() {
    setSelectionError('');
    if (!confirming) {
      setDeleteConfirmation(JSON.stringify(selectedHere));
      return;
    }
    setDeleting(true);
    try {
      await handlers.onDeleteRuns(selectedHere);
      stopSelecting();
    } catch (cause) {
      setSelectionError(cause.message);
    } finally {
      setDeleting(false);
      setDeleteConfirmation(null);
    }
  }

  async function deleteDirectorShot(run) {
    if (cardActions.deletingProjectId) return;
    actions.requestDeleteConfirmation('');
    setSelectionError('');
    setDeletingShotId(run.id);
    try {
      await handlers.onDeleteRuns([run.id]);
    } catch (cause) {
      setSelectionError(cause.message);
    } finally {
      setDeletingShotId('');
    }
  }

  return (
    <div className="history-folder-view" ref={viewRef}>
      <div className="history-folder-header">
        <button className="history-back-button" type="button" onClick={handlers.onBack}>
          <ArrowLeft size={14} />全部文件夹
        </button>
        <div className="history-folder-title">
          <GroupKind group={group} />
          {renaming ? (
            <InlineRename
              label={`重命名「${group.title}」`}
              onCancel={handlers.onRenameCancel}
              onSubmit={handlers.onRename}
              value={group.title}
            />
          ) : (
            <h3>
              <span title={group.title}>{group.title}</span>
              <button aria-label={`重命名「${group.title}」`} onClick={handlers.onRenameStart} title="重命名" type="button">
                <PencilLine size={13} />
              </button>
            </h3>
          )}
          <small>
            {status ? <em className={`single-run-status ${status.key}`}>{status.label}</em> : null}
            {groupProgress(group)}{group.time ? ` · 最近 ${formatProjectTime(group.time)}` : ''}
          </small>
        </div>
        <div className="history-folder-actions">
          {displayedRuns.length > 0 ? (
            <button
              aria-pressed={selecting}
              className={`history-ghost-button ${selecting ? 'active' : ''}`}
              disabled={deleting || Boolean(cardActions.deletingProjectId)}
              onClick={() => (selecting ? stopSelecting() : setSelecting(true))}
              type="button"
            >
              <ListChecks size={14} />{selecting ? '取消选择' : '批量整理'}
            </button>
          ) : null}
          <HistoryDownloadButton item={group} token={actions.token} userId={actions.userId} />
          {isFolder ? (
            <button className="history-primary-button" disabled={isOutput} onClick={handlers.onUse} type="button">
              <Target size={14} />{isOutput ? '当前输出文件夹' : '在此文件夹创作'}
            </button>
          ) : null}
          {isFolder && !group.system ? (
            <button className="history-ghost-button danger" disabled={deleting} onClick={handlers.onDelete} type="button">
              <Trash2 size={14} />{confirmingDelete ? '确认删除文件夹' : '删除文件夹'}
            </button>
          ) : null}
          {group.kind === 'director' && group.conversationId && handlers.onOpenConversation ? (
            <button className="history-primary-button" type="button" onClick={handlers.onOpenConversation}>
              <MessageSquareText size={14} />在 AI 导演中打开对话
            </button>
          ) : null}
        </div>
      </div>
      {confirmingDelete ? <p className="history-notice" role="status">文件夹内的记录将移到「未归档」。</p> : null}
      {!selecting && selectionError ? <p className="history-notice" role="alert">{formatUserError(selectionError)}</p> : null}

      {selecting ? (
        <div className="history-selection-bar" role="status">
          <span>已选 {selectedHere.length} 条</span>
          <button
            className="history-ghost-button"
            disabled={deleting}
            onClick={() => {
              setDeleteConfirmation(null);
              setSelectedIds(new Set(allSelected ? [] : displayedRuns.map((run) => run.id)));
            }}
            type="button"
          >
            {allSelected ? '取消全选' : '全选已加载'}
          </button>
          <button
            className="history-ghost-button danger"
            disabled={!selectedHere.length || deleting || selectedActive}
            onClick={deleteSelected}
            type="button"
          >
            {deleting ? <Loader2 className="spin" size={14} /> : <Trash2 size={14} />}
            {deleting ? '正在删除…' : confirming ? `确认删除 ${selectedHere.length} 条` : '删除所选'}
          </button>
          {isFolder ? <FolderPicker
            align="end"
            disabled={!selectedHere.length || deleting}
            disabledKey={group.id}
            folders={folders.folders}
            menuTitle="移动到文件夹"
            onCreate={folders.create}
            onSelect={(key) => moveSelected(key).catch((cause) => { setSelectionError(cause.message); throw cause; })}
            selectedKey={group.id}
            triggerClassName="history-primary-button"
            triggerLabel={`把选中的 ${selectedHere.length} 条移动到其他文件夹`}
          >
            <FolderInput size={14} />移动到…
          </FolderPicker> : null}
          {confirming ? <small>所选卡片及其重试记录和生成文件将永久删除。</small> : null}
          {selectedActive ? <small>请先取消所选卡片中正在处理的任务。</small> : null}
          {selectionError ? <small role="alert">{formatUserError(selectionError)}</small> : null}
        </div>
      ) : null}

      {isFolder ? (
        group.runs.length ? (
          <>
            <div className="single-history-grid" ref={runGridRef}>
              {group.runs.map((run) => <RunCard key={run.id} run={run} actions={actions} selection={selection} />)}
            </div>
            {group.runs.length < group.total ? (
              <button className="history-load-more-button" disabled={loadingMore} onClick={handlers.onLoadMore} type="button">
                <span>{loadingMore ? '加载中…' : `加载更多（还有 ${group.total - group.runs.length} 条）`}</span>
              </button>
            ) : null}
          </>
        ) : (
          <div className="history-empty">
            <span>这个文件夹还没有内容。把它设为输出文件夹后，新的生成结果会保存到这里。</span>
            {isOutput ? null : <button type="button" onClick={handlers.onUse}>在此文件夹创作</button>}
          </div>
        )
      ) : group.plans.map((plan) => (
        <section className="history-folder-plan" key={plan.actionId}>
          {group.plans.length > 1 ? <h4>{plan.title}</h4> : null}
          <div className="single-history-grid">
            {plan.shots.map((shot) => (
              <RunCard key={shot.run.id} run={shot.run} shot={shot} actions={{ ...cardActions, deleteProject: deleteDirectorShot }} selection={selection}>
                {selecting ? null : <OlderAttempts shot={shot} actions={cardActions} />}
              </RunCard>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

function NewFolderButton({ onCreate }) {
  const [open, setOpen] = useState(false);
  if (!open) {
    return (
      <button className="history-ghost-button" onClick={() => setOpen(true)} type="button">
        <FolderPlus size={14} />新建文件夹
      </button>
    );
  }
  return (
    <InlineRename
      label="新文件夹名称"
      onCancel={() => setOpen(false)}
      onSubmit={async (name) => { await onCreate(name); setOpen(false); }}
      placeholder="文件夹名称，如：咖啡广告"
      value=""
    />
  );
}

const WorkspaceHistory = memo(function WorkspaceHistory({
  projects,
  loading,
  error,
  token,
  userId,
  activeRunId,
  openProject,
  restoreProjectForEditing,
  restoringProjectId,
  deleteProject,
  deletingProjectId,
  confirmDeleteId,
  requestDeleteConfirmation,
  onRunsDeleted,
  onStopAutoRetry,
  retryChangingRunId,
  retryRequestError,
  onOpenConversation,
  onTotalChanged,
  onUseFolder,
  folders,
  navigationRef,
  pageSize = DEFAULT_PAGE_SIZE,
}) {
  const history = useHistory(token, projects, pageSize);
  const { items, counts, category, query, changeFilter, refresh } = history;
  const folderGridRef = useRef(null);
  useFlip(folderGridRef, items.map((item) => item.id));
  useEffect(() => {
    if (!query && counts.all !== undefined) onTotalChanged?.(counts.all);
  }, [query, counts.all, onTotalChanged]);

  // Folder changes made anywhere (composer picker, this list) reload the list.
  const folderRevision = folders.revision;
  const seenFolderRevision = useRef(folderRevision);
  useEffect(() => {
    if (seenFolderRevision.current === folderRevision) return;
    seenFolderRevision.current = folderRevision;
    refresh();
  }, [folderRevision, refresh]);

  const [openGroupId, setOpenGroupId] = useState('');
  // Read by the workspace when it leaves this list, so 返回 can reopen the same folder.
  const openGroupIdRef = useRef('');
  useEffect(() => {
    openGroupIdRef.current = openGroupId;
  }, [openGroupId]);
  const [groupState, setGroupState] = useState(null);
  const [groupError, setGroupError] = useState('');
  const [folderLimit, setFolderLimit] = useState(FOLDER_PAGE_SIZE);
  const [loadingMore, setLoadingMore] = useState(false);
  const [renamingId, setRenamingId] = useState('');
  const [deleteFolderId, setDeleteFolderId] = useState('');
  const [notice, setNotice] = useState('');
  const openGroup = groupState?.id === openGroupId ? groupState : null;

  useEffect(() => {
    if (!openGroupId) return undefined;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        let item = null;
        if (isFolderKey(openGroupId)) {
          // Reload everything already on screen, a page at a time.
          for (let offset = 0; offset < folderLimit; offset += FOLDER_REQUEST_LIMIT) {
            const data = await apiRequest('/agent/history/group?' + new URLSearchParams({
              key: openGroupId,
              limit: String(Math.min(FOLDER_REQUEST_LIMIT, folderLimit - offset)),
              offset: String(offset),
            }), { authToken: token, signal: controller.signal });
            item = buildFolderItem(openGroupId, data, item);
            if (!data.runs?.length || item.runs.length >= item.total) break;
          }
        } else {
          const data = await apiRequest('/agent/history/group?' + new URLSearchParams({ key: openGroupId }), {
            authToken: token, signal: controller.signal,
          });
          item = buildHistoryItems(data.runs, data.plans)[0] || null;
          if (item && data.title) item = { ...item, title: data.title };
        }
        setGroupState(item);
        setGroupError('');
      } catch (cause) {
        if (controller.signal.aborted) return;
        if (cause.status === 404) { setOpenGroupId(''); setGroupState(null); }
        else setGroupError(cause.message);
      } finally {
        if (!controller.signal.aborted) setLoadingMore(false);
      }
    }, 150);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [openGroupId, token, folderLimit, history.revision, history.items]);

  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(''), 4000);
    return () => clearTimeout(timer);
  }, [notice]);

  useEffect(() => {
    if (!deleteFolderId) return undefined;
    const timer = setTimeout(() => setDeleteFolderId(''), 3200);
    return () => clearTimeout(timer);
  }, [deleteFolderId]);

  const openFolder = useCallback((id) => {
    setFolderLimit(FOLDER_PAGE_SIZE);
    setRenamingId('');
    setGroupError('');
    openGroupIdRef.current = id;
    setOpenGroupId(id);
    // On phones the folder takes over the 任务 tab, so it starts at its top.
    if (window.matchMedia?.(PHONE_QUERY).matches) window.scrollTo({ top: 0, behavior: 'auto' });
  }, []);

  const closeFolder = useCallback(() => {
    openGroupIdRef.current = '';
    setOpenGroupId('');
    setRenamingId('');
  }, []);
  useImperativeHandle(navigationRef, () => ({
    openFolder,
    closeFolder,
    currentFolderId: () => openGroupIdRef.current,
  }), [openFolder, closeFolder]);

  // Back closes the open folder before it leaves 任务; hidden panels don't take the press.
  const panelRef = useRef(null);
  useEffect(() => (openGroupId ? registerNativeBackHandler(() => {
    if (!panelRef.current?.getClientRects().length) return false;
    setOpenGroupId('');
    setRenamingId('');
    return true;
  }, { layer: 'view' }) : undefined), [openGroupId]);

  const actions = {
    token,
    userId,
    activeRunId,
    openProject,
    restoreProjectForEditing,
    restoringProjectId,
    retryChangingRunId,
    retryRequestError,
    stopAutoRetry: async (runId) => { if (await onStopAutoRetry(runId)) await refresh(); },
    deleteProject: async (project) => { await deleteProject(project); await refresh(); },
    deletingProjectId,
    confirmDeleteId,
    requestDeleteConfirmation,
  };

  function folderName(key) {
    return folders.folders.find((folder) => folder.key === key)?.name || '未归档';
  }

  function groupHandlers(group) {
    return {
      onOpen: () => openFolder(group.id),
      onBack: closeFolder,
      onRenameStart: () => setRenamingId(group.id),
      onRenameCancel: () => setRenamingId(''),
      onRename: async (name) => {
        await folders.rename(group.id, name);
        setRenamingId('');
        setGroupState((current) => (current?.id === group.id ? { ...current, title: name } : current));
      },
      onUse: () => {
        onUseFolder?.(group.id);
        setNotice(`已将「${group.title}」设为输出文件夹，新的生成结果会保存到这里`);
      },
      onOpenConversation: group.conversationId && onOpenConversation
        ? () => onOpenConversation(group.conversationId)
        : null,
      onDelete: async () => {
        if (deleteFolderId !== group.id) {
          setDeleteFolderId(group.id);
          return;
        }
        setDeleteFolderId('');
        try {
          const result = await folders.remove(group.id);
          if (openGroupId === group.id) closeFolder();
          setNotice(result.moved
            ? `已删除「${group.title}」，其中 ${result.moved} 条记录移到了「${folderName(UNFILED_FOLDER_KEY)}」`
            : `已删除「${group.title}」`);
        } catch (cause) {
          setNotice(`删除文件夹失败：${cause.message}`);
        }
      },
      onMove: async (runIds, key) => {
        await folders.move(runIds, key);
        setNotice(`已把 ${runIds.length} 条记录移动到「${folderName(key)}」`);
      },
      onDeleteRuns: async (runIds) => {
        try {
          const result = await apiRequest('/agent/history/delete', {
            method: 'POST',
            authToken: token,
            body: JSON.stringify({ groupKey: group.id, runIds }),
          });
          onRunsDeleted?.(result.runIds);
          setNotice(`已删除 ${result.deleted} 条记录`);
          await folders.refresh();
        } finally {
          await refresh();
        }
      },
      onLoadMore: () => {
        setLoadingMore(true);
        setFolderLimit((current) => current + FOLDER_PAGE_SIZE);
      },
    };
  }

  if (loading && history.loading) {
    return (
      <section className="single-history-panel">
        <div className="single-section-heading">
          <div>
            <strong>历史记录</strong>
          </div>
        </div>
        <div className="single-history-grid">
          {Array.from({ length: 4 }, (_, index) => (
            <div className="single-history-skeleton" key={`history-skeleton-${index}`} />
          ))}
        </div>
      </section>
    );
  }

  const hasContent = navigationRef || items.length > 0 || history.loading || history.error || query || category !== 'all' || openGroupId;

  return (
    <>
      {hasContent ? (
        <section className="single-history-panel workspace-history" ref={panelRef}>
          {openGroup ? (
            <FolderView
              actions={actions}
              confirmingDelete={deleteFolderId === openGroup.id}
              folders={folders}
              group={openGroup}
              handlers={groupHandlers(openGroup)}
              isOutput={openGroup.id === folders.selectedKey}
              key={openGroup.id}
              loadingMore={loadingMore}
              renaming={renamingId === openGroup.id}
            />
          ) : openGroupId ? (
            <div className="history-empty">
              <span>{groupError ? formatUserError(groupError) : '正在打开文件夹…'}</span>
              <button type="button" onClick={closeFolder}>返回全部文件夹</button>
            </div>
          ) : null}
          <div className="history-folder-browser" hidden={Boolean(openGroupId)}>
            <div className="single-section-heading">
              <div>
                <strong>历史记录</strong>
                <span>{history.total} 个文件夹 · 每次生成都会保存到所选的输出文件夹</span>
              </div>
              <NewFolderButton onCreate={folders.create} />
            </div>
            <div className="history-toolbar">
              <div className="history-filters" role="tablist" aria-label="历史记录分类">
                {HISTORY_CATEGORIES.map(({ key, label }) => (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={category === key}
                    className={category === key ? 'active' : ''}
                    onClick={() => changeFilter(key, query)}
                  >
                    {label}
                    <small>{counts[key] || 0}</small>
                  </button>
                ))}
              </div>
              <label className="history-search">
                <Search size={14} />
                <input
                  type="search"
                  value={query}
                  placeholder="搜索文件夹名或提示词"
                  aria-label="搜索历史记录"
                  onChange={(event) => changeFilter(category, event.target.value)}
                />
                {query ? (
                  <button type="button" aria-label="清除搜索" onClick={() => changeFilter(category, '')}>
                    <X size={13} />
                  </button>
                ) : null}
              </label>
            </div>
            <div className="single-history-grid history-folder-grid" aria-busy={history.loading} ref={folderGridRef}>
              {items.map((item, index) => (
                <FolderCard
                  index={index}
                  active={item.runs.some((run) => run.id === activeRunId)}
                  confirmingDelete={deleteFolderId === item.id}
                  group={item}
                  handlers={groupHandlers(item)}
                  isOutput={item.id === folders.selectedKey}
                  key={item.id}
                  renaming={renamingId === item.id}
                  token={token}
                  userId={userId}
                />
              ))}
            </div>
            {!items.length ? (
              <div className="history-empty">
                {history.loading ? <span>正在加载历史…</span> : null}
                {!history.loading && (query || category !== 'all') ? (
                  <>
                    <span>没有符合条件的文件夹</span>
                    <button type="button" onClick={() => changeFilter('all', '')}>清除筛选</button>
                  </>
                ) : null}
                {!history.loading && !query && category === 'all' ? (
                  <span>还没有生成记录。完成的作品会保存到所选的输出文件夹，并显示在这里。</span>
                ) : null}
              </div>
            ) : null}
            {history.nextCursor ? (
              <button
                className="history-load-more-button"
                onClick={history.loadMore}
                disabled={history.loadingMore}
                type="button"
              >
                <span>{history.loadingMore ? '加载中…' : '加载更多文件夹'}</span>
              </button>
            ) : null}
          </div>
          {notice ? <p className="history-notice" role="status">{notice}</p> : null}
        </section>
      ) : null}
      {error ? <p className="project-list-state error">{formatUserError(error)}</p> : null}
      {history.error ? <p className="project-list-state error">{formatUserError(history.error)} <button type="button" onClick={history.refresh}>重试</button></p> : null}
      {openGroup && groupError ? <p className="project-list-state error" role="alert">{formatUserError(groupError)}</p> : null}
    </>
  );
});

export default WorkspaceHistory;
