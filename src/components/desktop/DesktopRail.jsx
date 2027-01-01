import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Check, ChevronDown, ChevronLeft, Folder, FolderInput, FolderPlus, History, Images, Inbox, Lightbulb, Loader2, MoreHorizontal, Pencil, Pin, PinOff, Plus, Trash2, X,
} from 'lucide-react';
import { getTaskTypeOption } from '../../config/creation';
import usePresence from '../../hooks/usePresence';
import { activeRunStatuses, runStatusLabels } from '../../utils/appConstants';
import { groupConversations, shortTitle, UNFILED_FOLDER } from '../../utils/conversationFolders';
import { MAX_DESKTOP_TASK_TITLE, resolveDesktopRunTitle } from '../../utils/desktopTaskPrefs';
import { formatNumber } from '../../utils/formatters';
import { formatUserError } from '../../utils/userErrors';
import CountUpNumber from '../CountUpNumber';

const FOLDER_PREVIEW = 5;
const RAIL_SECTIONS_KEY = 'dreamina_desktop_rail_sections';

function railProjectType(project) {
  return getTaskTypeOption(project.taskType || (project.imageIds?.length ? 'multimodal2video' : 'text2video'));
}

function readRailSections() {
  try {
    const raw = JSON.parse(localStorage.getItem(RAIL_SECTIONS_KEY) || '{}');
    return {
      folders: Boolean(raw?.folders),
      recent: Boolean(raw?.recent),
      conversations: Boolean(raw?.conversations),
      chatFolders: raw?.chatFolders && typeof raw.chatFolders === 'object' ? raw.chatFolders : {},
    };
  } catch {
    return { folders: false, recent: false, conversations: false, chatFolders: {} };
  }
}

export default function DesktopRail({
  auth,
  creditBalance,
  onShowCredits,
  settings,
  collapsed,
  railWidth = null,
  railMinWidth = 176,
  railMaxWidth = 420,
  onResize,
  onResizeEnd,
  onResetWidth,
  view,
  primaryMode,
  agentHistory,
  onOpenConversation,
  onUpdateConversation,
  onDeleteConversation,
  onCreateFolder,
  projects,
  customTitles = {},
  pinnedIds = new Set(),
  hiddenFailedCount = 0,
  showFailedRuns = false,
  deletingProjectId = '',
  activeRunId,
  folders,
  newSessionDisabled,
  assetsOpen,
  inspirationOpen,
  taskCount,
  onNewSession,
  onShowTasks,
  onOpenProject,
  onRenameProject,
  onTogglePinProject,
  onDeleteProject,
  onToggleShowFailedRuns,
  onOpenFolder,
  onToggleAssets,
  onToggleInspiration,
  onPreloadInspiration,
}) {
  const [sectionCollapsed, setSectionCollapsed] = useState(readRailSections);
  const [resizing, setResizing] = useState(false);
  const [openMenu, setOpenMenu] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [choosingFolder, setChoosingFolder] = useState(false);
  const [expandedFolders, setExpandedFolders] = useState(() => new Set());
  // The conversation to file in the folder being named, '' for none, null while not naming one.
  const [newFolderFor, setNewFolderFor] = useState(null);
  const [folderError, setFolderError] = useState('');
  const [editingId, setEditingId] = useState('');
  const [editingValue, setEditingValue] = useState('');
  const railRef = useRef(null);
  const navRef = useRef(null);
  const folderListRef = useRef(null);
  const recentListRef = useRef(null);
  const conversationListRef = useRef(null);
  const menuRef = useRef(null);
  const renameInputRef = useRef(null);

  function handleResizePointerDown(event) {
    if (collapsed || event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = railRef.current?.getBoundingClientRect().width || railWidth || 224;
    let latestWidth = startWidth;
    const prevCursor = document.body.style.cursor;
    const prevUserSelect = document.body.style.userSelect;
    document.body.style.cursor = 'col-resize';
    document.body.style.userSelect = 'none';
    setResizing(true);

    const onMove = (moveEvent) => {
      latestWidth = startWidth + (moveEvent.clientX - startX);
      onResize?.(latestWidth);
    };

    const onFinish = () => {
      window.removeEventListener('pointermove', onMove);
      window.removeEventListener('pointerup', onFinish);
      window.removeEventListener('pointercancel', onFinish);
      document.body.style.cursor = prevCursor;
      document.body.style.userSelect = prevUserSelect;
      setResizing(false);
      onResizeEnd?.(latestWidth);
    };

    window.addEventListener('pointermove', onMove);
    window.addEventListener('pointerup', onFinish);
    window.addEventListener('pointercancel', onFinish);
  }

  function handleResizeKeyDown(event) {
    if (collapsed) return;
    if (event.key === 'Home') {
      event.preventDefault();
      onResetWidth?.();
      return;
    }
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const step = event.shiftKey ? 24 : 12;
    const current = railRef.current?.getBoundingClientRect().width || railWidth || 224;
    const nextWidth = current + (event.key === 'ArrowRight' ? step : -step);
    onResize?.(nextWidth);
    onResizeEnd?.(nextWidth);
  }

  function toggleSection(section) {
    changeSections((current) => ({ ...current, [section]: !current[section] }));
  }

  function toggleChatFolder(key) {
    changeSections((current) => ({ ...current, chatFolders: { ...current.chatFolders, [key]: !current.chatFolders[key] } }));
  }

  function changeSections(change) {
    setSectionCollapsed((current) => {
      const next = change(current);
      try {
        localStorage.setItem(RAIL_SECTIONS_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors in restricted environments.
      }
      return next;
    });
  }

  const directorMode = primaryMode === 'agent';
  const { conversations = [], loading: historyLoading = true, error: historyError, activeId: activeConversationId, pendingIds } = agentHistory || {};
  const newSessionLabel = directorMode ? '新建会话' : '新建创作';
  const onNewPage = view === 'create' ? !activeRunId : view === 'agent' && !conversations.some(({ id }) => id === activeConversationId);
  const foldersCollapsed = Boolean(sectionCollapsed.folders);
  const recentCollapsed = Boolean(sectionCollapsed.recent);
  const conversationsCollapsed = Boolean(sectionCollapsed.conversations);
  const hasFolders = !directorMode && folders.length > 0;
  // Recent tasks are listed in both modes; the director mode lists its conversations above them.
  const hasRecentSection = projects.length > 0 || hiddenFailedCount > 0 || showFailedRuns;
  const folderList = usePresence(!collapsed && hasFolders && !foldersCollapsed, folderListRef, { timeout: 240 });
  const conversationList = usePresence(!collapsed && directorMode && !conversationsCollapsed, conversationListRef, { timeout: 240 });
  const recentList = usePresence(!collapsed && hasRecentSection && !recentCollapsed, recentListRef, { timeout: 240 });

  useEffect(() => {
    if (!editingId) return undefined;
    const frame = window.requestAnimationFrame(() => {
      const input = renameInputRef.current;
      if (input) {
        input.focus();
        input.select();
      }
    });
    return () => window.cancelAnimationFrame(frame);
  }, [editingId]);

  useEffect(() => {
    if (!openMenu) return undefined;
    const closeMenu = () => {
      setOpenMenu(null);
      setConfirmDelete(false);
    };
    const handlePointerDown = (event) => {
      if (menuRef.current?.contains(event.target)) return;
      if (event.target instanceof Element && event.target.closest('.dt-rail-project-more')) return;
      closeMenu();
    };
    const handleKeyDown = (event) => {
      if (event.key === 'Escape' || ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'j')) closeMenu();
    };
    const rail = railRef.current;
    document.addEventListener('pointerdown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', closeMenu);
    rail?.addEventListener('scroll', closeMenu, { capture: true, passive: true });
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', closeMenu);
      rail?.removeEventListener('scroll', closeMenu, true);
    };
  }, [openMenu]);

  function openMenuAtRect(item, rect, clientPoint = null) {
    const menuWidth = 152;
    const menuHeight = item.conversation ? 260 : 132;
    const rawX = clientPoint ? clientPoint.x : rect.right - menuWidth;
    const rawY = clientPoint ? clientPoint.y : rect.bottom + 4;
    const x = Math.round(Math.max(8, Math.min(rawX, window.innerWidth - menuWidth - 8)));
    const y = Math.round(Math.max(8, Math.min(rawY, window.innerHeight - menuHeight - 8)));
    setConfirmDelete(false);
    setChoosingFolder(false);
    setOpenMenu({ key: item.key, id: item.id, conversation: item.conversation, x, y });
  }

  function handleMenuTriggerClick(event, item) {
    event.stopPropagation();
    if (openMenu?.key === item.key) {
      setOpenMenu(null);
      setConfirmDelete(false);
      return;
    }
    openMenuAtRect(item, event.currentTarget.getBoundingClientRect());
  }

  function handleItemContextMenu(event, item) {
    if (editingId === item.key || item.pending) return;
    event.preventDefault();
    openMenuAtRect(item, event.currentTarget.getBoundingClientRect(), { x: event.clientX, y: event.clientY });
  }

  function startRename(item) {
    setOpenMenu(null);
    setConfirmDelete(false);
    setEditingId(item.key);
    setEditingValue(item.title);
  }

  function commitRename(item) {
    if (editingId !== item.key) return;
    if (item.conversation) {
      const title = editingValue.trim();
      if (title && title !== item.title) onUpdateConversation(item.id, { title });
    } else {
      onRenameProject?.(item.id, editingValue);
    }
    cancelRename();
  }

  function cancelRename() {
    setEditingId('');
    setEditingValue('');
  }

  function moveConversation(id, folderKey) {
    setOpenMenu(null);
    if (sectionCollapsed.chatFolders[folderKey]) toggleChatFolder(folderKey);
    onUpdateConversation(id, { folderKey });
  }

  function startNewFolder(conversationId = '') {
    setOpenMenu(null);
    setFolderError('');
    setNewFolderFor(conversationId);
    if (sectionCollapsed.conversations) toggleSection('conversations');
  }

  async function createFolder(event) {
    event.preventDefault();
    const name = new FormData(event.currentTarget).get('name').trim();
    const conversationId = newFolderFor;
    if (!name) return;
    try {
      const folder = await onCreateFolder(name);
      setNewFolderFor(null);
      if (conversationId) onUpdateConversation(conversationId, { folderKey: folder.key });
    } catch (cause) {
      setFolderError(formatUserError(cause));
    }
  }

  function renderManagedRow({ item, current, detail, status, placeholder, onOpen }) {
    const isMenuOpen = openMenu?.key === item.key;
    return (
      <li
        key={item.key}
        className={`dt-rail-project-row${item.pinned ? ' is-pinned' : ''}${isMenuOpen ? ' is-menu-open' : ''}`}
        data-pinned={item.pinned ? 'true' : undefined}
        onContextMenu={(event) => handleItemContextMenu(event, item)}
      >
        {editingId === item.key ? (
          <form
            className="dt-rail-rename-form"
            onSubmit={(event) => {
              event.preventDefault();
              commitRename(item);
            }}
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget)) commitRename(item);
            }}
          >
            <input
              ref={renameInputRef}
              type="text"
              className="dt-rail-rename-input"
              aria-label={item.conversation ? '重命名会话' : '重命名任务'}
              maxLength={item.conversation ? 80 : MAX_DESKTOP_TASK_TITLE}
              placeholder={placeholder}
              value={editingValue}
              onChange={(event) => setEditingValue(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === 'Escape') {
                  event.preventDefault();
                  cancelRename();
                }
              }}
            />
            <button type="submit" className="dt-rail-rename-btn" aria-label="保存名称" title="保存"
              onMouseDown={(event) => event.preventDefault()}>
              <Check size={13} aria-hidden="true" />
            </button>
            <button type="button" className="dt-rail-rename-btn" aria-label="取消重命名" title="取消"
              onMouseDown={(event) => event.preventDefault()} onClick={cancelRename}>
              <X size={13} aria-hidden="true" />
            </button>
          </form>
        ) : (
          <>
            <button
              type="button"
              className={`dt-rail-item ${item.conversation ? 'dt-rail-conversation' : 'dt-rail-project'}`}
              aria-current={current ? 'true' : undefined}
              aria-label={shortTitle(item.title) === item.title ? undefined
                : [item.title, detail && !item.active && status !== 'completed' ? runStatusLabels[status] || status : ''].filter(Boolean).join('，')}
              title={detail ? `${item.title}\n${detail}` : item.title}
              onClick={onOpen}
            >
              {/* One line per task: finished ones need no status, so it stays for screen readers only. */}
              {detail ? (
                <span>
                  <strong>{shortTitle(item.title)}</strong>
                  <small className={status === 'completed' || item.active ? 'sr-only' : undefined}>{runStatusLabels[status] || status}</small>
                </span>
              ) : <span>{shortTitle(item.title)}</span>}
              {item.pinned ? <Pin size={12} className="dt-rail-pin-mark" aria-hidden="true" /> : null}
              {item.active ? <i className="dt-rail-live" aria-hidden="true" /> : null}
            </button>
            <button
              type="button"
              className="dt-rail-project-more"
              aria-label={item.conversation ? '会话操作' : '任务操作'}
              aria-haspopup="menu"
              aria-expanded={isMenuOpen}
              title="重命名、置顶或删除"
              disabled={item.pending}
              onClick={(event) => handleMenuTriggerClick(event, item)}
            >
              <MoreHorizontal size={14} aria-hidden="true" />
            </button>
          </>
        )}
      </li>
    );
  }

  function projectItem(project, type) {
    return {
      key: `project:${project.id}`,
      id: project.id,
      title: resolveDesktopRunTitle(project, customTitles, type.label),
      pinned: pinnedIds.has(project.id),
      active: activeRunStatuses.has(project.status),
      deleting: deletingProjectId === project.id,
      project,
    };
  }

  function conversationItem({ id, title, pinnedAt, folderKey }) {
    return { key: `conversation:${id}`, id, title, folderKey: folderKey || UNFILED_FOLDER.key, pinned: Boolean(pinnedAt), pending: pendingIds?.has(id), conversation: true };
  }

  let menuItem = null;
  if (openMenu?.conversation && directorMode && !conversationsCollapsed && !collapsed) {
    const selected = conversations.find(({ id }) => id === openMenu.id);
    if (selected) menuItem = conversationItem(selected);
  } else if (openMenu && !openMenu.conversation && !recentCollapsed && !collapsed) {
    const selected = projects.find(({ id }) => id === openMenu.id);
    if (selected) menuItem = projectItem(selected, railProjectType(selected));
  }
  const menuLabel = menuItem?.conversation ? '会话操作' : '任务操作';

  useLayoutEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    const place = () => {
      const active = nav.querySelector('[data-indicator-active="true"]');
      if (!active || !active.offsetWidth) {
        delete nav.dataset.indicator;
        return;
      }
      const navRect = nav.getBoundingClientRect();
      const activeRect = active.getBoundingClientRect();
      nav.style.setProperty('--indicator-x', `${activeRect.left - navRect.left}px`);
      nav.style.setProperty('--indicator-y', `${activeRect.top - navRect.top}px`);
      nav.style.setProperty('--indicator-w', `${activeRect.width}px`);
      nav.style.setProperty('--indicator-h', `${activeRect.height}px`);
      if (nav.dataset.indicator !== 'ready') {
        nav.dataset.indicator = 'placed';
        void getComputedStyle(nav, '::before').translate;
        nav.dataset.indicator = 'ready';
      }
    };
    place();
    const observer = typeof ResizeObserver === 'function' ? new ResizeObserver(place) : null;
    if (observer) {
      observer.observe(nav);
      nav.querySelectorAll('.dt-rail-item').forEach((item) => observer.observe(item));
    }
    return () => observer?.disconnect();
  }, [view, assetsOpen, inspirationOpen, collapsed]);

  const user = auth.user;
  const name = user.name || '创作者';
  const initial = Array.from(String(user.name || user.email || 'D').trim())[0]?.toUpperCase() || 'D';
  return (
    <nav
      id="desktop-workspace-nav"
      ref={railRef}
      className={`dt-rail${collapsed ? ' is-collapsed' : ''}${resizing ? ' is-resizing' : ''}`}
      aria-label="工作台导航"
    >
      <div className="dt-rail-head">
        <button
          type="button"
          className={`dt-rail-item dt-rail-add${onNewPage ? ' is-current' : ''}`}
          title={`${newSessionLabel} (Ctrl+N)`}
          aria-label={newSessionLabel}
          data-shortcut="Ctrl N"
          disabled={newSessionDisabled}
          onClick={onNewSession}
        >
          <Plus size={16} aria-hidden="true" />
          <span>{newSessionLabel}</span>
        </button>
      </div>

      <div className="dt-rail-content">
        <div className="dt-rail-nav" ref={navRef}>
          <div className="dt-rail-group">
            <button
              type="button"
              className="dt-rail-item"
              title={taskCount ? `任务记录 · ${taskCount} 个进行中` : '任务记录'}
              aria-label={taskCount ? `任务记录，${taskCount} 个进行中` : '任务记录'}
              aria-current={view === 'history' ? 'page' : undefined}
              data-indicator-active={view === 'history' ? 'true' : undefined}
              onClick={onShowTasks}
            >
              <History size={16} aria-hidden="true" />
              <span>任务记录</span>
              {taskCount ? <small className="dt-rail-badge" aria-hidden="true">{taskCount > 99 ? '99+' : taskCount}</small> : null}
            </button>
            <button
              type="button"
              aria-label={assetsOpen ? '收起资产库' : '打开资产库'}
              aria-pressed={assetsOpen}
              data-indicator-active={assetsOpen ? 'true' : undefined}
              className="dt-rail-item asset-header-button"
              title="资产库 (Ctrl+B)"
              data-shortcut="Ctrl B"
              onClick={onToggleAssets}
            >
              <Images size={16} aria-hidden="true" />
              <span>资产库</span>
            </button>
            <button
              type="button"
              aria-label="找灵感"
              aria-pressed={inspirationOpen}
              data-indicator-active={inspirationOpen ? 'true' : undefined}
              className="dt-rail-item inspiration-header-button"
              title="找灵感 (Ctrl+I)"
              data-shortcut="Ctrl I"
              onClick={onToggleInspiration}
              onFocus={onPreloadInspiration}
              onPointerEnter={onPreloadInspiration}
            >
              <Lightbulb size={16} aria-hidden="true" />
              <span>找灵感</span>
            </button>
          </div>
        </div>

        {!collapsed && hasFolders ? (
          <section className={`dt-rail-section dt-rail-folders${foldersCollapsed ? ' is-collapsed' : ''}`} aria-labelledby="dt-folder-title">
            <h2 id="dt-folder-title">
              <button
                type="button"
                className="dt-rail-section-toggle"
                aria-expanded={!foldersCollapsed}
                aria-controls="dt-folder-list"
                onClick={() => toggleSection('folders')}
              >
                <span>项目文件夹</span>
                <ChevronDown className="dt-rail-section-chevron" size={14} aria-hidden="true" />
              </button>
            </h2>
            {folderList.rendered ? (
              <ul id="dt-folder-list" ref={folderListRef} data-state={folderList.state} inert={folderList.closing || undefined}>
                {folders.map((folder) => {
                  const FolderIcon = folder.system ? Inbox : Folder;
                  return (
                    <li key={folder.key}>
                      <button type="button" className="dt-rail-item" title={folder.name} onClick={() => onOpenFolder(folder.key)}>
                        <FolderIcon size={16} aria-hidden="true" />
                        <span>{folder.name}</span>
                        <small className="dt-rail-count">{folder.runCount ?? 0}</small>
                      </button>
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </section>
        ) : null}

        {!collapsed && directorMode ? (
          <section className={`dt-rail-section dt-rail-conversations${conversationsCollapsed ? ' is-collapsed' : ''}`} aria-labelledby="dt-conversation-title">
            <div className="dt-rail-section-head">
              <h2 id="dt-conversation-title">
                <button
                  type="button"
                  className="dt-rail-section-toggle"
                  aria-expanded={!conversationsCollapsed}
                  aria-controls="dt-conversation-list"
                  onClick={() => toggleSection('conversations')}
                >
                  <span>会话</span>
                  <ChevronDown className="dt-rail-section-chevron" size={14} aria-hidden="true" />
                </button>
              </h2>
              {onCreateFolder ? (
                <button type="button" className="dt-rail-filter-toggle dt-rail-new-folder" aria-label="新建文件夹" title="新建文件夹"
                  onClick={() => startNewFolder()}>
                  <FolderPlus size={15} aria-hidden="true" />
                </button>
              ) : null}
            </div>
            {conversationList.rendered ? (
              <ul id="dt-conversation-list" ref={conversationListRef} data-state={conversationList.state} inert={conversationList.closing || undefined} tabIndex={0} aria-label="会话文件夹">
                {newFolderFor !== null ? (
                  <li>
                    <form className="dt-rail-rename-form" onSubmit={createFolder}>
                      <input type="text" name="name" className="dt-rail-rename-input" aria-label="文件夹名称" placeholder="文件夹名称"
                        maxLength={60} autoFocus onKeyDown={(event) => { if (event.key === 'Escape') setNewFolderFor(null); }} />
                      <button type="submit" className="dt-rail-rename-btn" aria-label="创建文件夹" title="创建"><Check size={13} aria-hidden="true" /></button>
                      <button type="button" className="dt-rail-rename-btn" aria-label="取消新建文件夹" title="取消" onClick={() => setNewFolderFor(null)}><X size={13} aria-hidden="true" /></button>
                    </form>
                    {folderError ? <p className="dt-rail-empty-note" role="alert">{folderError}</p> : null}
                  </li>
                ) : null}
                {historyError ? <li className="dt-rail-empty-note"><span role="status">{formatUserError(historyError)}</span></li> : null}
                {!historyError && conversations.length === 0 ? (
                  <li className="dt-rail-empty-note"><span role="status">{historyLoading ? '正在读取对话…' : '还没有历史对话'}</span></li>
                ) : null}
                {groupConversations(conversations, folders).map((folder) => {
                  const closed = Boolean(sectionCollapsed.chatFolders[folder.key]);
                  const expanded = expandedFolders.has(folder.key);
                  const items = folder.conversations;
                  // The open conversation stays in sight even when it is an older one.
                  const shown = expanded ? items : items.filter(({ id }, index) => index < FOLDER_PREVIEW || id === activeConversationId);
                  const FolderIcon = folder.key === UNFILED_FOLDER.key ? Inbox : Folder;
                  return (
                    <li key={folder.key} className="dt-rail-chat-folder">
                      <button type="button" className="dt-rail-item" aria-expanded={!closed} title={folder.name}
                        aria-label={`${folder.name}，${items.length} 个会话`} onClick={() => toggleChatFolder(folder.key)}>
                        <FolderIcon size={16} aria-hidden="true" />
                        <span>{folder.name}</span>
                        <small className="dt-rail-count">{items.length}</small>
                      </button>
                      {!closed && items.length ? (
                        <ul aria-label={`${folder.name}的会话`}>
                          {shown.map((conversation) => renderManagedRow({
                            item: conversationItem(conversation),
                            current: conversation.id === activeConversationId,
                            onOpen: () => onOpenConversation(conversation.id),
                          }))}
                          {items.length > shown.length || expanded ? (
                            <li><button type="button" className="dt-rail-item dt-rail-more" onClick={() => setExpandedFolders((current) => {
                              const next = new Set(current);
                              if (!next.delete(folder.key)) next.add(folder.key);
                              return next;
                            })}>{expanded ? '收起' : `显示全部 ${items.length} 个`}</button></li>
                          ) : null}
                        </ul>
                      ) : null}
                    </li>
                  );
                })}
              </ul>
            ) : null}
          </section>
        ) : null}

        {!collapsed && hasRecentSection ? (
          <section className={`dt-rail-section dt-rail-recent${recentCollapsed ? ' is-collapsed' : ''}`} aria-labelledby="dt-recent-title">
            <div className="dt-rail-section-head">
              <h2 id="dt-recent-title">
                <button
                  type="button"
                  className="dt-rail-section-toggle"
                  aria-expanded={!recentCollapsed}
                  aria-controls="dt-recent-list"
                  onClick={() => toggleSection('recent')}
                >
                  <span>最近任务</span>
                  <ChevronDown className="dt-rail-section-chevron" size={14} aria-hidden="true" />
                </button>
              </h2>
              {hiddenFailedCount > 0 || showFailedRuns ? (
                <button
                  type="button"
                  className={`dt-rail-filter-toggle${showFailedRuns ? ' is-active' : ''}`}
                  aria-pressed={showFailedRuns}
                  aria-label={showFailedRuns ? '隐藏失败任务' : '显示失败任务'}
                  title={showFailedRuns ? '当前含失败任务，点击恢复仅显示成功与进行中' : `隐藏了 ${hiddenFailedCount} 条失败或已取消任务，点击显示`}
                  onClick={onToggleShowFailedRuns}
                >
                  {showFailedRuns ? '含失败' : `+${hiddenFailedCount} 失败`}
                </button>
              ) : null}
            </div>
            {recentList.rendered ? (
              <ul id="dt-recent-list" ref={recentListRef} data-state={recentList.state} inert={recentList.closing || undefined} tabIndex={0} aria-labelledby="dt-recent-title">
                {projects.length === 0 ? (
                  <li className="dt-rail-empty-note">
                    <span>暂无成功或进行中的任务</span>
                    {hiddenFailedCount > 0 ? (
                      <button type="button" onClick={onToggleShowFailedRuns}>查看 {hiddenFailedCount} 条失败任务</button>
                    ) : null}
                  </li>
                ) : projects.map((project) => {
                  const type = railProjectType(project);
                  return renderManagedRow({
                    item: projectItem(project, type),
                    current: view === 'create' && activeRunId === project.id,
                    detail: `${type.label} · ${runStatusLabels[project.status] || project.status}`,
                    status: project.status,
                    placeholder: project.idea?.trim() || type.label,
                    onOpen: () => onOpenProject(project),
                  });
                })}
              </ul>
            ) : null}
          </section>
        ) : null}
      </div>
      <div className="dt-rail-foot">
        <span className="dt-rail-avatar" title={name}>
          {user.avatarUrl ? <img src={user.avatarUrl} alt={name} /> : <span aria-label={name}>{initial}</span>}
        </span>
        <button type="button" className="dt-rail-credits" onClick={onShowCredits}
          title={`积分中心 · ${formatNumber(creditBalance, '0')} 积分`}
          aria-label={`积分中心，${formatNumber(creditBalance, '0')} 积分`}>
          <span className="dt-rail-name">{name}</span>
          <span className="dt-rail-balance"><CountUpNumber value={creditBalance} /> <span className="dt-rail-credit-unit">积分</span></span>
        </button>
        {settings}
      </div>
      {!collapsed ? (
        <div
          className="dt-rail-resize-handle"
          role="separator"
          aria-orientation="vertical"
          aria-label="调整左侧导航栏宽度"
          aria-valuemin={railMinWidth}
          aria-valuemax={railMaxWidth}
          aria-valuenow={railWidth ?? undefined}
          tabIndex={0}
          title="拖动调整侧栏宽度，双击恢复默认"
          onPointerDown={handleResizePointerDown}
          onDoubleClick={() => onResetWidth?.()}
          onKeyDown={handleResizeKeyDown}
        />
      ) : null}
      {menuItem && typeof document !== 'undefined' ? createPortal(
        <div
          ref={menuRef}
          className="dt-rail-menu"
          role="menu"
          aria-label={menuLabel}
          style={{ left: openMenu.x, top: openMenu.y }}
        >
          {choosingFolder && menuItem.conversation ? (
            <>
              <button type="button" role="menuitem" className="dt-rail-menu-item" onClick={() => setChoosingFolder(false)}>
                <ChevronLeft size={14} aria-hidden="true" /><span>返回</span>
              </button>
              <div className="dt-rail-menu-folders">
                {[...folders.filter(({ key }) => key !== UNFILED_FOLDER.key), folders.find(({ key }) => key === UNFILED_FOLDER.key) || UNFILED_FOLDER].map((folder) => (
                  <button key={folder.key} type="button" role="menuitemradio" aria-checked={folder.key === menuItem.folderKey}
                    className="dt-rail-menu-item" title={folder.name} onClick={() => moveConversation(menuItem.id, folder.key)}>
                    {folder.key === menuItem.folderKey ? <Check size={14} aria-hidden="true" /> : <Folder size={14} aria-hidden="true" />}
                    <span>{folder.name}</span>
                  </button>
                ))}
              </div>
              {onCreateFolder ? (
                <button type="button" role="menuitem" className="dt-rail-menu-item" onClick={() => startNewFolder(menuItem.id)}>
                  <FolderPlus size={14} aria-hidden="true" /><span>新建文件夹</span>
                </button>
              ) : null}
            </>
          ) : (<>
          <button
            type="button"
            role="menuitem"
            className="dt-rail-menu-item"
            onClick={() => {
              if (menuItem.conversation) onUpdateConversation(menuItem.id, { pinned: !menuItem.pinned });
              else onTogglePinProject?.(menuItem.id);
              setOpenMenu(null);
            }}
          >
            {menuItem.pinned ? <PinOff size={14} aria-hidden="true" /> : <Pin size={14} aria-hidden="true" />}
            <span>{menuItem.pinned ? '取消置顶' : '置顶'}</span>
          </button>
          <button type="button" role="menuitem" className="dt-rail-menu-item" onClick={() => startRename(menuItem)}>
            <Pencil size={14} aria-hidden="true" />
            <span>重命名</span>
          </button>
          {menuItem.conversation ? (
            <button type="button" role="menuitem" className="dt-rail-menu-item" aria-haspopup="menu" onClick={() => setChoosingFolder(true)}>
              <FolderInput size={14} aria-hidden="true" />
              <span>移动到文件夹</span>
            </button>
          ) : null}
          <button
            type="button"
            role="menuitem"
            className={`dt-rail-menu-item is-danger${confirmDelete ? ' is-confirm' : ''}`}
            disabled={menuItem.active || menuItem.deleting}
            title={menuItem.active ? '进行中的任务不能删除' : confirmDelete ? '再次点击确认删除' : `删除${menuItem.conversation ? '会话' : '任务记录'}`}
            onClick={() => {
              if (confirmDelete) {
                setOpenMenu(null);
                setConfirmDelete(false);
                if (menuItem.conversation) onDeleteConversation(menuItem.id);
                else onDeleteProject?.(menuItem.project);
              } else {
                setConfirmDelete(true);
              }
            }}
          >
            {menuItem.deleting ? <Loader2 className="spin" size={14} aria-hidden="true" /> : <Trash2 size={14} aria-hidden="true" />}
            <span>{menuItem.deleting ? '删除中…' : confirmDelete ? '确认删除' : '删除'}</span>
          </button>
          </>)}
        </div>, document.body) : null}
    </nav>
  );
}
