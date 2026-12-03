import { useEffect, useRef, useState } from 'react';
import { ArrowLeft, PanelLeftClose, PanelLeftOpen } from 'lucide-react';
import useSlidingIndicator from '../../hooks/useSlidingIndicator';
import {
  desktopWindowClose,
  desktopWindowMinimize,
  desktopWindowStartDrag,
  desktopWindowStartResize,
  desktopWindowToggleMaximize,
  getDesktopWindowState,
  isMacDesktop,
  isRealDesktopHost,
  onDesktopWindowStateChange,
} from '../../utils/desktopBridge';
import NotificationCenter from '../NotificationCenter';
import { StudioCreateIcon, StudioDirectorIcon } from '../StudioIcons';
import '../../styles/desktop-studio.css';

// A press only becomes a window drag once the pointer moves this far, so a
// double-click on the bar still reaches the page (maximize / restore).
const DRAG_THRESHOLD_PX = 4;
const INTERACTIVE = 'button, a, input, textarea, select, [role="menu"], [data-no-drag]';
const RESIZE_EDGES = ['top', 'right', 'bottom', 'left', 'top-left', 'top-right', 'bottom-left', 'bottom-right'];

/* Windows 11 caption glyphs, drawn at 10px like the system ones. */
function CaptionGlyph({ kind }) {
  const common = { width: 10, height: 10, viewBox: '0 0 10 10', fill: 'none', stroke: 'currentColor', strokeWidth: 1, 'aria-hidden': true };
  if (kind === 'minimize') return <svg {...common}><path d="M0 5.5h10" /></svg>;
  if (kind === 'restore') {
    return (
      <svg {...common}>
        <rect x="0.5" y="2.5" width="7" height="7" rx="1" />
        <path d="M2.5 2.5V1.5a1 1 0 0 1 1-1h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-1" />
      </svg>
    );
  }
  if (kind === 'maximize') return <svg {...common}><rect x="0.5" y="0.5" width="9" height="9" rx="1" /></svg>;
  return <svg {...common}><path d="M0.5 0.5l9 9M9.5 0.5l-9 9" /></svg>;
}

/** Invisible strips on the window edges that hand a press to Windows to resize. */
function WindowResizeEdges({ maximized }) {
  if (maximized || !isRealDesktopHost()) return null;
  return (
    <div className="dt-resize-edges" aria-hidden="true">
      {RESIZE_EDGES.map((edge) => (
        <span
          key={edge}
          className={`dt-resize-edge is-${edge}`}
          onMouseDown={(event) => {
            if (event.button !== 0) return;
            event.preventDefault();
            desktopWindowStartResize(edge);
          }}
        />
      ))}
    </div>
  );
}

/** Top-left segmented pill switching between Creation and AI Director modes. */
function DesktopModeSwitch({
  activeMode,
  subview = false,
  onSelectCreate,
  onSelectAgent,
  onPreloadAgent,
}) {
  const switchRef = useRef(null);
  useSlidingIndicator(switchRef, activeMode);

  function handleKeyDown(event) {
    if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
    event.preventDefault();
    const nextIsAgent = activeMode !== 'agent';
    if (nextIsAgent) onSelectAgent?.();
    else onSelectCreate?.();
    const buttons = switchRef.current?.querySelectorAll('[role="radio"]');
    buttons?.[nextIsAgent ? 1 : 0]?.focus();
  }

  return (
    <div
      ref={switchRef}
      className={`dt-mode-switch${subview ? ' is-subview' : ''}`}
      role="radiogroup"
      aria-label="工作模式"
      data-no-drag
      onKeyDown={handleKeyDown}
    >
      <button
        type="button"
        role="radio"
        className="dt-mode-switch-btn"
        aria-checked={activeMode === 'create'}
        data-indicator-active={activeMode === 'create' ? 'true' : undefined}
        title="创作模式"
        onClick={onSelectCreate}
      >
        <StudioCreateIcon size={15} />
        <span>创作</span>
      </button>
      <button
        type="button"
        role="radio"
        className="dt-mode-switch-btn"
        aria-checked={activeMode === 'agent'}
        data-indicator-active={activeMode === 'agent' ? 'true' : undefined}
        title="导演模式 (Ctrl+J)"
        onClick={onSelectAgent}
        onFocus={onPreloadAgent}
        onPointerEnter={onPreloadAgent}
      >
        <StudioDirectorIcon size={15} />
        <span>导演</span>
      </button>
    </div>
  );
}

/**
 * Frameless window chrome for the Windows client: brand and location on the
 * left, account tools on the right and the system caption buttons at the edge.
 * Empty space drags the window; a double-click maximizes or restores it.
 */
export default function DesktopTitlebar({
  crumb = '',
  sidebarOpen = true,
  onToggleSidebar,
  modeSwitch = null,
  onBackToWorkspace,
  backLabel = '返回创作台',
  auth = null,
  onNotification,
  settings = null,
}) {
  const [maximized, setMaximized] = useState(false);
  const dragRef = useRef(null);
  const macDesktop = isMacDesktop();

  useEffect(() => {
    let active = true;
    getDesktopWindowState()
      .then((state) => {
        if (active && typeof state?.maximized === 'boolean') setMaximized(state.maximized);
      })
      .catch(() => {});
    const unsubscribe = onDesktopWindowStateChange((state) => {
      if (typeof state?.maximized === 'boolean') setMaximized(state.maximized);
    });
    return () => {
      active = false;
      unsubscribe();
    };
  }, []);

  function handleBarMouseDown(event) {
    if (event.button !== 0 || event.target.closest(INTERACTIVE)) return;
    dragRef.current = { x: event.clientX, y: event.clientY };
    const onMove = (moveEvent) => {
      const start = dragRef.current;
      if (!start) return;
      if (Math.abs(moveEvent.clientX - start.x) + Math.abs(moveEvent.clientY - start.y) < DRAG_THRESHOLD_PX) return;
      dragRef.current = null;
      cleanup();
      desktopWindowStartDrag();
    };
    const cleanup = () => {
      window.removeEventListener('mousemove', onMove);
      window.removeEventListener('mouseup', cleanup);
    };
    window.addEventListener('mousemove', onMove);
    window.addEventListener('mouseup', cleanup);
  }

  function handleBarDoubleClick(event) {
    if (event.target.closest(INTERACTIVE)) return;
    void desktopWindowToggleMaximize();
  }

  return (
    <>
      <header
        className={`dt-titlebar${maximized ? ' is-maximized' : ''}${macDesktop ? ' is-macos' : ''}`}
        onMouseDown={handleBarMouseDown}
        onDoubleClick={handleBarDoubleClick}
      >
        <div className="dt-titlebar-left">
          <span className="dt-titlebar-brand">
            <img src="/dreamina-logo-192.png" alt="" width="18" height="18" draggable="false" />
            <strong>Dreamina Studio</strong>
          </span>

          {onToggleSidebar ? (
            <button
              type="button"
              className="dt-titlebar-icon"
              title={`${sidebarOpen ? '收起' : '展开'}工作空间侧栏`}
              aria-label={sidebarOpen ? '收起侧栏' : '展开侧栏'}
              aria-controls="desktop-workspace-nav"
              aria-expanded={sidebarOpen}
              onClick={onToggleSidebar}
            >
              <span key={sidebarOpen ? 'open' : 'closed'} className="dt-titlebar-icon-glyph" aria-hidden="true">
                {sidebarOpen ? <PanelLeftClose size={16} /> : <PanelLeftOpen size={16} />}
              </span>
            </button>
          ) : null}

          {modeSwitch ? <DesktopModeSwitch {...modeSwitch} /> : null}

          {onBackToWorkspace ? (
            <button type="button" className="dt-titlebar-back" onClick={onBackToWorkspace}>
              <ArrowLeft size={14} />
              <span>{backLabel}</span>
            </button>
          ) : null}

          {crumb ? (
            <span className="dt-titlebar-crumb">
              <span className="dt-titlebar-sep" aria-hidden="true">/</span>
              <span key={crumb} className="dt-titlebar-crumb-text">{crumb}</span>
            </span>
          ) : null}
        </div>

        <div className="dt-titlebar-center" />

        <div className="dt-titlebar-right">
          {auth?.user ? <NotificationCenter auth={auth} onNotification={onNotification} /> : null}
          {settings}
          {!macDesktop ? (
            <div className="dt-caption" role="group" aria-label="窗口">
              <button type="button" className="dt-caption-btn" title="最小化" aria-label="最小化" onClick={() => void desktopWindowMinimize()}>
                <CaptionGlyph kind="minimize" />
              </button>
              <button
                type="button"
                className="dt-caption-btn"
                title={maximized ? '向下还原' : '最大化'}
                aria-label={maximized ? '向下还原' : '最大化'}
                onClick={() => void desktopWindowToggleMaximize()}
              >
                <CaptionGlyph kind={maximized ? 'restore' : 'maximize'} />
              </button>
              <button type="button" className="dt-caption-btn is-close" title="关闭" aria-label="关闭" onClick={() => void desktopWindowClose()}>
                <CaptionGlyph kind="close" />
              </button>
            </div>
          ) : null}
        </div>
      </header>
      {!macDesktop ? <WindowResizeEdges maximized={maximized} /> : null}
    </>
  );
}
