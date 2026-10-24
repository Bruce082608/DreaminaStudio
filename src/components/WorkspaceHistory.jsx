import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowLeft,
  Bot,
  Download,
  ExternalLink,
  Film,
  FolderOpen,
  ImagePlus,
  Loader2,
  MessageSquareText,
  PencilLine,
  RotateCcw,
  Search,
  Trash2,
  X,
} from 'lucide-react';
import { getTaskTypeOption, taskMediaKind } from '../config/creation';
import { apiRequest } from '../utils/api';
import { activeRunStatuses, runStatusLabels } from '../utils/appConstants';
import {
  HISTORY_CATEGORIES,
  buildHistoryItems,
  countByCategory,
  coverRuns,
  filterHistoryItems,
  groupByDate,
  unknownPlanIds,
} from '../utils/historyGroups';
import { formatProjectDuration, formatProjectTime } from '../utils/queueFormat';
import { downloadHistoryItem, getHistoryDownloadFiles } from '../utils/historyDownloads';
import { formatUserError } from '../utils/userErrors';
import '../styles/workspace-history.css';

const DEFAULT_PAGE_SIZE = 12;

// Same rule as WorkspacePage: older runs have no taskType stored.
function inferProjectTaskType(project) {
  if (project?.taskType) return project.taskType;
  return (project?.imageIds || []).length > 0 ? 'multimodal2video' : 'text2video';
}

function HistoryPreviewVideo({ src }) {
  // 记录加载失败的地址；src 更新（如重新签名）后自动重试。
  const [failedSrc, setFailedSrc] = useState('');

  if (failedSrc === src) {
    return <span className="single-history-placeholder"><Film size={26} /></span>;
  }

  return (
    <video
      muted
      playsInline
      preload="metadata"
      src={src}
      onError={() => setFailedSrc(src)}
      onLoadedMetadata={(event) => {
        // preload=metadata 时部分浏览器不解码首帧，缩略图会是纯黑；
        // 主动 seek 一小段，强制浏览器绘制第一帧。
        const media = event.currentTarget;
        if (media.currentTime === 0) media.currentTime = 0.1;
      }}
    />
  );
}

function runMediaKind(run) {
  return run.mediaType || taskMediaKind(inferProjectTaskType(run));
}

function RunPreview({ run, iconSize = 26 }) {
  const previewUrl = run.scenes?.[0]?.mediaUrls?.[0] || run.finalVideoUrl || '';
  if (runMediaKind(run) === 'image') {
    return previewUrl
      ? <img src={previewUrl} alt="" loading="lazy" />
      : <span className="single-history-placeholder"><ImagePlus size={iconSize} /></span>;
  }
  return run.finalVideoUrl
    ? <HistoryPreviewVideo src={run.finalVideoUrl} />
    : <span className="single-history-placeholder"><Film size={iconSize} /></span>;
}

function DeleteRunButton({ run, label, actions }) {
  const { confirmDeleteId, deletingProjectId, deleteProject, requestDeleteConfirmation } = actions;
  if (activeRunStatuses.has(run.status)) return null;
  const confirming = confirmDeleteId === run.id;
  return (
    <button
      aria-label={confirming ? `确认删除${label}` : `删除${label}`}
      className={`history-delete-button ${confirming ? 'confirming' : ''}`}
      disabled={Boolean(deletingProjectId)}
      onClick={() => (confirming ? deleteProject(run) : requestDeleteConfirmation(run.id))}
      title={confirming ? '再次点击，确认删除该记录' : '删除该记录'}
      type="button"
    >
      {deletingProjectId === run.id ? <Loader2 className="spin" size={13} /> : <Trash2 size={13} />}
      {confirming ? <span>确认删除</span> : null}
    </button>
  );
}

function HistoryDownloadButton({ item, token }) {
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState('');
  const [error, setError] = useState('');
  const controllerRef = useRef(null);
  useEffect(() => () => controllerRef.current?.abort(), []);
  const count = getHistoryDownloadFiles(item).length;
  if (!count) return null;
  const folder = item.kind === 'director';
  const label = folder ? `下载全部视频（${count} 个，ZIP）` : count > 1 ? `下载全部文件（${count} 个，ZIP）` : '下载文件';

  async function handleDownload() {
    if (controllerRef.current) return;
    const controller = new AbortController();
    controllerRef.current = controller;
    setBusy(true);
    setProgress('');
    setError('');
    try {
      await downloadHistoryItem(item, {
        authToken: token,
        signal: controller.signal,
        onProgress: (done, total) => setProgress(`${done}/${total}`),
      });
    } catch (cause) {
      if (!controller.signal.aborted) {
        setError(cause instanceof TypeError ? '下载失败，请检查网络后重试。' : cause.message || '下载失败，请稍后重试。');
      }
    } finally {
      controllerRef.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return (
    <div className="history-download-control">
      <button
        className="history-download-button"
        type="button"
        aria-label={busy ? `正在下载 ${progress}` : label}
        title={busy ? `正在准备下载 ${progress}` : label}
        disabled={busy}
        onClick={handleDownload}
      >
        {busy ? <Loader2 className="spin" size={16} /> : <Download size={16} />}
        {busy && progress ? <span>{progress}</span> : null}
      </button>
      {error ? <span className="history-download-error" role="alert">{formatUserError(error)}</span> : null}
    </div>
  );
}

function RunCard({ run, shot, actions, children }) {
  const { activeRunId, openProject, restoreProjectForEditing, restoringProjectId } = actions;
  const taskLabel = getTaskTypeOption(inferProjectTaskType(run)).label;
  const mediaKind = runMediaKind(run);
  const title = run.idea || taskLabel;
  return (
    <article className={`single-history-card ${activeRunId === run.id ? 'active' : ''} ${shot ? 'shot' : ''}`}>
      <button className="single-history-preview" onClick={() => openProject(run)} type="button">
        <RunPreview run={run} />
        <em className={`single-run-status ${run.status}`}>{runStatusLabels[run.status] || run.status}</em>
        {shot?.attempt > 1 ? (
          <span className="history-attempt-badge"><RotateCcw size={10} />第 {shot.attempt} 次</span>
        ) : null}
      </button>
      <DeleteRunButton run={run} label={title} actions={actions} />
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
        <div className="history-card-actions">
          <button
            aria-label={`重新编辑${title}`}
            className="history-edit-button"
            disabled={Boolean(restoringProjectId)}
            onClick={() => restoreProjectForEditing(run)}
            type="button"
          >
            {restoringProjectId === run.id ? <Loader2 className="spin" size={14} /> : <PencilLine size={14} />}
            <span>{restoringProjectId === run.id ? '恢复中' : '重新编辑'}</span>
          </button>
          <HistoryDownloadButton item={{ kind: 'run', run }} token={actions.token} />
        </div>
        {children}
      </div>
    </article>
  );
}

function OlderAttempts({ shot, actions }) {
  if (!shot.olderRuns.length) return null;
  return (
    <details className="history-older-attempts">
      <summary>之前 {shot.olderRuns.length} 次尝试</summary>
      <ul>
        {shot.olderRuns.map((run) => (
          <li key={run.id}>
            <span>
              <em className={`single-run-status ${run.status}`}>{runStatusLabels[run.status] || run.status}</em>
              <small>{formatProjectTime(run.createdAt)}</small>
            </span>
            <p title={run.idea || ''}>{run.idea}</p>
            <div>
              <button type="button" onClick={() => actions.openProject(run)}>
                <ExternalLink size={12} />打开
              </button>
              <HistoryDownloadButton item={{ kind: 'run', run }} token={actions.token} />
              <DeleteRunButton run={run} label={run.idea || '这次尝试'} actions={actions} />
            </div>
          </li>
        ))}
      </ul>
    </details>
  );
}

function folderStatus(group) {
  if (group.counts.active) return { key: 'generating', label: '生成中' };
  if (group.counts.failed) return { key: 'failed', label: '有失败' };
  return { key: 'completed', label: '已完成' };
}

function folderProgress(group) {
  const parts = [`${group.counts.completed}/${group.shotCount} 已完成`];
  if (group.counts.active) parts.push(`${group.counts.active} 个生成中`);
  if (group.counts.failed) parts.push(`${group.counts.failed} 个失败`);
  return parts.join(' · ');
}

function FolderCard({ group, onOpen, active, token }) {
  const covers = coverRuns(group);
  const status = folderStatus(group);
  return (
    <article className={`single-history-card history-folder-card ${active ? 'active' : ''}`}>
      <button
        className="single-history-preview history-folder-cover"
        onClick={onOpen}
        type="button"
        aria-label={`打开「${group.title}」，${group.shotCount} 个镜头`}
      >
        <span className={`history-folder-tiles count-${Math.min(covers.length, 4)}`}>
          {covers.map((run) => (
            <span className="history-folder-tile" key={run.id}><RunPreview run={run} iconSize={18} /></span>
          ))}
        </span>
        <em className={`single-run-status ${status.key}`}>{status.label}</em>
        <span className="history-folder-count"><FolderOpen size={12} />{group.shotCount} 个镜头</span>
      </button>
      <div className="single-history-body">
        <span className="history-folder-kind"><Bot size={12} />AI 导演</span>
        <strong title={group.title}>{group.title}</strong>
        <small>{formatProjectTime(group.time)} · {folderProgress(group)}</small>
        <div className="history-card-actions">
          <button className="history-edit-button" onClick={onOpen} type="button">
            <FolderOpen size={14} />
            <span>查看全部镜头</span>
          </button>
          <HistoryDownloadButton item={group} token={token} />
        </div>
      </div>
    </article>
  );
}

function FolderView({ group, actions, onBack, onOpenConversation }) {
  const status = folderStatus(group);
  return (
    <div className="history-folder-view">
      <div className="history-folder-header">
        <button className="history-back-button" type="button" onClick={onBack}>
          <ArrowLeft size={14} />全部历史
        </button>
        <div className="history-folder-title">
          <span><Bot size={12} />AI 导演 · {group.shotCount} 个镜头</span>
          <strong title={group.title}>{group.title}</strong>
          <small>
            <em className={`single-run-status ${status.key}`}>{status.label}</em>
            {folderProgress(group)} · 最近 {formatProjectTime(group.time)}
          </small>
        </div>
        {group.conversationId && onOpenConversation ? (
          <button
            className="history-conversation-button"
            type="button"
            onClick={() => onOpenConversation(group.conversationId)}
          >
            <MessageSquareText size={14} />在 AI 导演中打开对话
          </button>
        ) : null}
      </div>
      {group.plans.map((plan) => (
        <section className="history-folder-plan" key={plan.actionId}>
          {group.plans.length > 1 ? <h4>{plan.title}</h4> : null}
          <div className="single-history-grid">
            {plan.shots.map((shot) => (
              <RunCard key={shot.run.id} run={shot.run} shot={shot} actions={actions}>
                <OlderAttempts shot={shot} actions={actions} />
              </RunCard>
            ))}
          </div>
        </section>
      ))}
    </div>
  );
}

/** Index of approved AI 导演 plans (plan -> conversation and titles), refreshed for new plans. */
function usePlanIndex(token, runs) {
  const [plans, setPlans] = useState([]);
  const [revision, setRevision] = useState(0);
  const requestedRef = useRef(new Set());

  useEffect(() => {
    if (!token) return undefined;
    let cancelled = false;
    apiRequest('/studio-agent/history', { authToken: token })
      .then((data) => {
        if (!cancelled) setPlans(data.plans || []);
      })
      // Without the index, plan runs still group by plan under a generic title.
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [token, revision]);

  const missing = useMemo(() => unknownPlanIds(runs, plans), [runs, plans]);
  useEffect(() => {
    const fresh = missing.filter((id) => !requestedRef.current.has(id));
    if (!fresh.length) return undefined;
    // A plan was just approved: load its title and conversation once.
    const timer = window.setTimeout(() => {
      fresh.forEach((id) => requestedRef.current.add(id));
      setRevision((value) => value + 1);
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [missing]);

  return plans;
}

export default function WorkspaceHistory({
  projects,
  loading,
  error,
  token,
  activeRunId,
  openProject,
  restoreProjectForEditing,
  restoringProjectId,
  deleteProject,
  deletingProjectId,
  confirmDeleteId,
  requestDeleteConfirmation,
  onOpenConversation,
  pageSize = DEFAULT_PAGE_SIZE,
}) {
  const plans = usePlanIndex(token, projects);
  const [category, setCategory] = useState('all');
  const [query, setQuery] = useState('');
  const [visibleCount, setVisibleCount] = useState(pageSize);
  const [openGroupId, setOpenGroupId] = useState('');

  const items = useMemo(() => buildHistoryItems(projects, plans), [projects, plans]);
  const counts = useMemo(() => countByCategory(items), [items]);
  const filtered = useMemo(() => filterHistoryItems(items, { category, query }), [items, category, query]);
  const sections = useMemo(() => groupByDate(filtered.slice(0, visibleCount)), [filtered, visibleCount]);
  // Falls back to the list once every run in the folder is deleted.
  const openGroup = items.find((item) => item.kind === 'director' && item.id === openGroupId) || null;

  const actions = {
    token,
    activeRunId,
    openProject,
    restoreProjectForEditing,
    restoringProjectId,
    deleteProject,
    deletingProjectId,
    confirmDeleteId,
    requestDeleteConfirmation,
  };

  function changeFilter(nextCategory, nextQuery) {
    setCategory(nextCategory);
    setQuery(nextQuery);
    setVisibleCount(pageSize);
  }

  if (loading) {
    return (
      <section className="single-history-panel">
        <div className="single-section-heading">
          <div>
            <span>历史</span>
            <strong>最近的生成任务</strong>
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

  return (
    <>
      {items.length > 0 ? (
        <section className="single-history-panel workspace-history">
          {openGroup ? (
            <FolderView
              group={openGroup}
              actions={actions}
              onBack={() => setOpenGroupId('')}
              onOpenConversation={onOpenConversation}
            />
          ) : (
            <>
              <div className="single-section-heading">
                <div>
                  <span>历史</span>
                  <strong>历史记录 · 共 {items.length} 条</strong>
                </div>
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
                      <small>{counts[key]}</small>
                    </button>
                  ))}
                </div>
                <label className="history-search">
                  <Search size={14} />
                  <input
                    type="search"
                    value={query}
                    placeholder="搜索提示词或标题"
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
              {sections.map((section) => (
                <div className="history-date-section" key={section.key}>
                  <h3>{section.label}</h3>
                  <div className="single-history-grid">
                    {section.items.map((item) => (item.kind === 'director' ? (
                      <FolderCard
                        key={item.id}
                        group={item}
                        token={token}
                        active={item.runs.some((run) => run.id === activeRunId)}
                        onOpen={() => setOpenGroupId(item.id)}
                      />
                    ) : (
                      <RunCard key={item.id} run={item.run} actions={actions} />
                    )))}
                  </div>
                </div>
              ))}
              {!filtered.length ? (
                <div className="history-empty">
                  <span>没有符合条件的记录</span>
                  <button type="button" onClick={() => changeFilter('all', '')}>清除筛选</button>
                </div>
              ) : null}
              {filtered.length > visibleCount ? (
                <button
                  className="history-load-more-button"
                  onClick={() => setVisibleCount((current) => current + pageSize)}
                  type="button"
                >
                  <span>加载更多（剩余 {filtered.length - visibleCount} 条）</span>
                </button>
              ) : null}
            </>
          )}
        </section>
      ) : null}
      {error ? <p className="project-list-state error">{formatUserError(error)}</p> : null}
    </>
  );
}
