import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown, Loader2, MoreHorizontal, Pencil, Pin, PinOff, Plus, Trash2, X } from 'lucide-react';
import { getTaskTypeOption } from '../../config/creation';
import usePresence from '../../hooks/usePresence';
import { activeRunStatuses, runStatusLabels } from '../../utils/appConstants';
import { MAX_DESKTOP_TASK_TITLE, resolveDesktopRunTitle } from '../../utils/desktopTaskPrefs';
import { formatNumber } from '../../utils/formatters';
import CountUpNumber from '../CountUpNumber';
import {
  ComposerImageIcon,
  ComposerVideoIcon,
  StudioAssetsIcon,
  StudioFolderIcon,
  StudioInboxIcon,
  StudioInspirationIcon,
  StudioTasksIcon,
} from '../StudioIcons';

const RAIL_SECTIONS_KEY = 'dreamina_desktop_rail_sections';

function readRailSections() {
  try {
    const raw = JSON.parse(localStorage.getItem(RAIL_SECTIONS_KEY) || '{}');
    return {
      folders: Boolean(raw?.folders),
      recent: Boolean(raw?.recent),
    };
  } catch {
    return { folders: false, recent: false };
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
  railMaxWidth = 340,
  onResize,
  onResizeEnd,
  onResetWidth,
  view,
  projects,
  customTitles = {},
  pinnedIds = new Set(),
  hiddenFailedCount = 0,
  showFailedRuns = false,
  deletingProjectId = '',
  activeRunId,
  folders,
  creationLocked,
  assetsOpen,
  inspirationOpen,
  taskCount,
  onNewCreation,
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
  const [confirmDeleteRunId, setConfirmDeleteRunId] = useState('');
  const [editingId, setEditingId] = useState('');
  const [editingValue, setEditingValue] = useState('');
  const railRef = useRef(null);
  const navRef = useRef(null);
  const folderListRef = useRef(null);
  const recentListRef = useRef(null);
  const menuRef = useRef(null);
  const renameInputRef = useRef(null);

  function handleResizePointerDown(event) {
    if (collapsed || event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startWidth = railRef.current?.getBoundingClientRect().width || railWidth || 208;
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
    const current = railRef.current?.getBoundingClientRect().width || railWidth || 208;
    const nextWidth = current + (event.key === 'ArrowRight' ? step : -step);
    onResize?.(nextWidth);
    onResizeEnd?.(nextWidth);
  }

  function toggleSection(section) {
    setSectionCollapsed((current) => {
      const next = { ...current, [section]: !current[section] };
      try {
        localStorage.setItem(RAIL_SECTIONS_KEY, JSON.stringify(next));
      } catch {
        // Ignore storage errors in restricted environments.
      }
      return next;
    });
  }

  const foldersCollapsed = Boolean(sectionCollapsed.folders);
  const recentCollapsed = Boolean(sectionCollapsed.recent);
  const hasRecentSection = projects.length > 0 || hiddenFailedCount > 0 || showFailedRuns;
  const folderList = usePresence(!collapsed && folders.length > 0 && !foldersCollapsed, folderListRef, { timeout: 240 });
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
      setConfirmDeleteRunId('');
    };
    const handlePointerDown = (event) => {
      if (menuRef.current?.contains(event.target)) return;
      if (event.target instanceof Element && event.target.closest('.dt-rail-project-more')) return;
      closeMenu();
    };
    const handleKeyDown = (event) => {
      if (event.key === 'Escape') closeMenu();
    };
    const recentEl = recentListRef.current;
    document.addEventListener('pointerdown', handlePointerDown);
    window.addEventListener('keydown', handleKeyDown);
    window.addEventListener('resize', closeMenu);
    recentEl?.addEventListener('scroll', closeMenu, { passive: true });
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('keydown', handleKeyDown);
      window.removeEventListener('resize', closeMenu);
      recentEl?.removeEventListener('scroll', closeMenu);
    };
  }, [openMenu]);

  function openMenuAtRect(project, rect, clientPoint = null) {
    const menuWidth = 152;
    const menuHeight = 132;
    const rawX = clientPoint ? clientPoint.x : rect.right - menuWidth;
    const rawY = clientPoint ? clientPoint.y : rect.bottom + 4;
    const x = Math.round(Math.max(8, Math.min(rawX, window.innerWidth - menuWidth - 8)));
    const y = Math.round(Math.max(8, Math.min(rawY, window.innerHeight - menuHeight - 8)));
    setConfirmDeleteRunId('');
    setOpenMenu({ projectId: project.id, x, y });
  }

  function handleMenuTriggerClick(event, project) {
    event.stopPropagation();
    if (openMenu?.projectId === project.id) {
      setOpenMenu(null);
      setConfirmDeleteRunId('');
      return;
    }
    openMenuAtRect(project, event.currentTarget.getBoundingClientRect());
  }

  function handleProjectContextMenu(event, project) {
    if (editingId === project.id) return;
    event.preventDefault();
    openMenuAtRect(project, event.currentTarget.getBoundingClientRect(), { x: event.clientX, y: event.clientY });
  }

  function startRename(project, currentTitle) {
    setOpenMenu(null);
    setConfirmDeleteRunId('');
    setEditingId(project.id);
    setEditingValue(currentTitle);
  }

  function commitRename(projectId) {
    if (editingId !== projectId) return;
    onRenameProject?.(projectId, editingValue);
    setEditingId('');
    setEditingValue('');
  }

  function cancelRename() {
    setEditingId('');
    setEditingValue('');
  }

  const activeMenuProject = openMenu ? projects.find((item) => item.id === openMenu.projectId) || null : null;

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
        <strong>工作空间</strong>
        <button type="button" className="dt-rail-add" title="新建创作 (Ctrl+N)" aria-label="新建创作" disabled={creationLocked} onClick={onNewCreation}>
          <Plus size={16} aria-hidden="true" />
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
              <StudioTasksIcon size={18} />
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
              onClick={onToggleAssets}
            >
              <StudioAssetsIcon size={18} />
              <span>资产库</span>
            </button>
            <button
              type="button"
              aria-label="找灵感"
              aria-pressed={inspirationOpen}
              data-indicator-active={inspirationOpen ? 'true' : undefined}
              className="dt-rail-item inspiration-header-button"
              title="找灵感 (Ctrl+I)"
              onClick={onToggleInspiration}
              onFocus={onPreloadInspiration}
              onPointerEnter={onPreloadInspiration}
            >
              <StudioInspirationIcon size={18} />
              <span>找灵感</span>
            </button>
          </div>
        </div>

        {!collapsed && folders.length > 0 ? (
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
                  const FolderIcon = folder.system ? StudioInboxIcon : StudioFolderIcon;
                  return (
                    <li key={folder.key}>
                      <button type="button" className="dt-rail-item" title={folder.name} onClick={() => onOpenFolder(folder.key)}>
                        <FolderIcon size={17} />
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
                  const type = getTaskTypeOption(project.taskType || (project.imageIds?.length ? 'multimodal2video' : 'text2video'));
                  const Icon = project.mediaType === 'image' ? ComposerImageIcon : ComposerVideoIcon;
                  const title = resolveDesktopRunTitle(project, customTitles, type.label);
                  const isPinned = pinnedIds.has(project.id);
                  const isMenuOpen = openMenu?.projectId === project.id;
                  const isEditing = editingId === project.id;
                  return (
                    <li
                      key={project.id}
                      className={`dt-rail-project-row${isPinned ? ' is-pinned' : ''}${isMenuOpen ? ' is-menu-open' : ''}`}
                      data-pinned={isPinned ? 'true' : undefined}
                      onContextMenu={(event) => handleProjectContextMenu(event, project)}
                    >
                      {isEditing ? (
                        <form
                          className="dt-rail-rename-form"
                          onSubmit={(event) => {
                            event.preventDefault();
                            commitRename(project.id);
                          }}
                          onBlur={(event) => {
                            if (!event.currentTarget.contains(event.relatedTarget)) commitRename(project.id);
                          }}
                        >
                          <input
                            ref={renameInputRef}
                            type="text"
                            className="dt-rail-rename-input"
                            aria-label="重命名任务"
                            maxLength={MAX_DESKTOP_TASK_TITLE}
                            placeholder={project.idea?.trim() || type.label}
                            value={editingValue}
                            onChange={(event) => setEditingValue(event.target.value)}
                            onKeyDown={(event) => {
                              if (event.key === 'Escape') {
                                event.preventDefault();
                                cancelRename();
                              }
                            }}
                          />
                          <button
                            type="submit"
                            className="dt-rail-rename-btn"
                            aria-label="保存名称"
                            title="保存"
                            onMouseDown={(event) => event.preventDefault()}
                          >
                            <Check size={13} aria-hidden="true" />
                          </button>
                          <button
                            type="button"
                            className="dt-rail-rename-btn"
                            aria-label="取消重命名"
                            title="取消"
                            onMouseDown={(event) => event.preventDefault()}
                            onClick={cancelRename}
                          >
                            <X size={13} aria-hidden="true" />
                          </button>
                        </form>
                      ) : (
                        <>
                          <button
                            type="button"
                            className="dt-rail-item dt-rail-project"
                            aria-current={view === 'create' && activeRunId === project.id ? 'true' : undefined}
                            title={title}
                            onClick={() => onOpenProject(project)}
                          >
                            <Icon size={17} />
                            <span>
                              <strong>{title}</strong>
                              <small>{type.label} · {runStatusLabels[project.status] || project.status}</small>
                            </span>
                            {isPinned ? <Pin size={12} className="dt-rail-pin-mark" aria-hidden="true" /> : null}
                            {activeRunStatuses.has(project.status) ? <i className="dt-rail-live" aria-hidden="true" /> : null}
                          </button>
                          <button
                            type="button"
                            className="dt-rail-project-more"
                            aria-label="任务操作"
                            aria-haspopup="menu"
                            aria-expanded={isMenuOpen}
                            title="重命名、置顶或删除"
                            onClick={(event) => handleMenuTriggerClick(event, project)}
                          >
                            <MoreHorizontal size={14} aria-hidden="true" />
                          </button>
                        </>
                      )}
                    </li>
                  );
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
      {activeMenuProject && typeof document !== 'undefined' ? createPortal((() => {
        const type = getTaskTypeOption(activeMenuProject.taskType || (activeMenuProject.imageIds?.length ? 'multimodal2video' : 'text2video'));
        const displayTitle = resolveDesktopRunTitle(activeMenuProject, customTitles, type.label);
        const isPinned = pinnedIds.has(activeMenuProject.id);
        const isActive = activeRunStatuses.has(activeMenuProject.status);
        const isDeleting = deletingProjectId === activeMenuProject.id;
        const confirming = confirmDeleteRunId === activeMenuProject.id;
        return (
          <div
            ref={menuRef}
            className="dt-rail-menu"
            role="menu"
            aria-label="任务操作"
            style={{ left: openMenu.x, top: openMenu.y }}
          >
            <button
              type="button"
              role="menuitem"
              className="dt-rail-menu-item"
              onClick={() => {
                onTogglePinProject?.(activeMenuProject.id);
                setOpenMenu(null);
              }}
            >
              {isPinned ? <PinOff size={14} aria-hidden="true" /> : <Pin size={14} aria-hidden="true" />}
              <span>{isPinned ? '取消置顶' : '置顶'}</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className="dt-rail-menu-item"
              onClick={() => startRename(activeMenuProject, displayTitle)}
            >
              <Pencil size={14} aria-hidden="true" />
              <span>重命名</span>
            </button>
            <button
              type="button"
              role="menuitem"
              className={`dt-rail-menu-item is-danger${confirming ? ' is-confirm' : ''}`}
              disabled={isActive || isDeleting}
              title={isActive ? '进行中的任务不能删除' : confirming ? '再次点击确认删除' : '删除任务记录'}
              onClick={() => {
                if (confirming) {
                  setOpenMenu(null);
                  setConfirmDeleteRunId('');
                  onDeleteProject?.(activeMenuProject);
                } else {
                  setConfirmDeleteRunId(activeMenuProject.id);
                }
              }}
            >
              {isDeleting ? <Loader2 className="spin" size={14} aria-hidden="true" /> : <Trash2 size={14} aria-hidden="true" />}
              <span>{isDeleting ? '删除中…' : confirming ? '确认删除' : '删除'}</span>
            </button>
          </div>
        );
      })(), document.body) : null}
    </nav>
  );
}
