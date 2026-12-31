import { useCallback, useEffect, useLayoutEffect, useState } from 'react';
import Workspace from './WorkspacePage';
import DesktopTitlebar from '../components/desktop/DesktopTitlebar';
import DesktopRail from '../components/desktop/DesktopRail';
import DesktopCanvas from '../components/desktop/DesktopCanvas';
import DesktopSettings from '../components/desktop/DesktopSettings';
import ServerConfigSheet from '../components/ServerConfigSheet';
import SiteNotificationBanner from '../components/SiteNotificationBanner';
import { getTaskTypeOption } from '../config/creation';
import { resolveDesktopRunTitle } from '../utils/desktopTaskPrefs';
import '../styles/desktop-studio.css';

const SIDEBAR_STORAGE_KEY = 'dreamina_desktop_sidebar_collapsed';
const RAIL_WIDTH_STORAGE_KEY = 'dreamina_desktop_rail_width';
const RAIL_MIN_WIDTH = 176;
const RAIL_MAX_WIDTH = 420;
const MIN_CANVAS_WIDTH = 460;
const VIEW_TITLES = {
  create: '创作',
  history: '任务记录',
  agent: 'AI 导演',
  assets: '资产库',
  inspiration: '找灵感',
};

/** The title bar names the open task or conversation, and the view otherwise. */
function chromeTitle({ view, activeRunId, projects = [], customTitles, agentHistory }) {
  if (view === 'agent') {
    const { conversations = [], activeId } = agentHistory || {};
    return conversations.find(({ id }) => id === activeId)?.title || VIEW_TITLES.agent;
  }
  if (view === 'create' && activeRunId) {
    const run = projects.find(({ id }) => id === activeRunId);
    if (run) {
      const taskType = run.taskType || (run.imageIds?.length ? 'multimodal2video' : 'text2video');
      return resolveDesktopRunTitle(run, customTitles, getTaskTypeOption(taskType).label);
    }
  }
  return VIEW_TITLES[view];
}

function readSidebarCollapsed() {
  try {
    return window.localStorage.getItem(SIDEBAR_STORAGE_KEY) === '1';
  } catch {
    return false;
  }
}

function clampRailWidth(width) {
  const viewportWidth = typeof window === 'undefined' ? 1280 : window.innerWidth;
  const maxAllowed = Math.max(RAIL_MIN_WIDTH, Math.min(RAIL_MAX_WIDTH, viewportWidth - MIN_CANVAS_WIDTH));
  return Math.round(Math.min(Math.max(width, RAIL_MIN_WIDTH), maxAllowed));
}

function readRailWidth() {
  try {
    const raw = window.localStorage.getItem(RAIL_WIDTH_STORAGE_KEY);
    if (!raw) return null;
    const parsed = Number(raw);
    return Number.isFinite(parsed) && parsed > 0 ? clampRailWidth(parsed) : null;
  } catch {
    return null;
  }
}

export default function DesktopWorkspacePage({
  auth,
  onShowAdmin,
  onShowCredits,
  onShowProfile,
  onLogout,
  showWelcomeGuide = false,
  onDismissWelcomeGuide,
}) {
  const [serverSheetOpen, setServerSheetOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(readSidebarCollapsed);
  const [railWidth, setRailWidth] = useState(readRailWidth);
  const openServerConfig = useCallback(() => setServerSheetOpen(true), []);

  useLayoutEffect(() => {
    const root = document.documentElement;
    const syncWidth = () => {
      if (railWidth === null) {
        root.style.removeProperty('--dt-rail-expanded-w');
      } else {
        root.style.setProperty('--dt-rail-expanded-w', `${clampRailWidth(railWidth)}px`);
      }
    };
    syncWidth();
    window.addEventListener('resize', syncWidth);
    return () => {
      window.removeEventListener('resize', syncWidth);
    };
  }, [railWidth]);

  useEffect(() => () => {
    document.documentElement.style.removeProperty('--dt-rail-expanded-w');
  }, []);

  const handleRailResize = useCallback((nextWidth) => {
    setRailWidth(clampRailWidth(nextWidth));
  }, []);

  const handleRailResizeEnd = useCallback((finalWidth) => {
    const clamped = clampRailWidth(finalWidth);
    setRailWidth(clamped);
    try {
      window.localStorage.setItem(RAIL_WIDTH_STORAGE_KEY, String(clamped));
    } catch {
      // The resized width still works when storage is unavailable.
    }
  }, []);

  const handleRailResetWidth = useCallback(() => {
    setRailWidth(null);
    try {
      window.localStorage.removeItem(RAIL_WIDTH_STORAGE_KEY);
    } catch {
      // Ignore storage errors in restricted environments.
    }
  }, []);

  const toggleSidebar = useCallback(() => {
    const next = !sidebarCollapsed;
    setSidebarCollapsed(next);
    try {
      window.localStorage.setItem(SIDEBAR_STORAGE_KEY, next ? '1' : '0');
    } catch {
      // The toggle still works when storage is unavailable.
    }
  }, [sidebarCollapsed]);

  const renderChrome = useCallback((chrome) => (
    <>
      <DesktopTitlebar
        crumb={chromeTitle(chrome)}
        sidebarOpen={!sidebarCollapsed}
        onToggleSidebar={toggleSidebar}
        modeSwitch={{
          activeMode: chrome.primaryMode || (chrome.view === 'agent' ? 'agent' : 'create'),
          subview: chrome.view !== 'create' && chrome.view !== 'agent',
          onSelectCreate: chrome.onCreate,
          onSelectAgent: chrome.onOpenAgent,
          onPreloadAgent: chrome.onPreloadAgent,
        }}
        // Empty when there is no earlier view to return to, which hides the button.
        onBackToWorkspace={chrome.backLabel ? chrome.onBack : undefined}
        backLabel={chrome.backLabel}
        auth={chrome.auth}
        onNotification={chrome.onNotification}
      />
      <DesktopRail
        {...chrome}
        collapsed={sidebarCollapsed}
        railWidth={railWidth}
        railMinWidth={RAIL_MIN_WIDTH}
        railMaxWidth={RAIL_MAX_WIDTH}
        onResize={handleRailResize}
        onResizeEnd={handleRailResizeEnd}
        onResetWidth={handleRailResetWidth}
        settings={<DesktopSettings
          placement="bottom"
          auth={chrome.auth}
          serviceState={chrome.serviceState}
          serviceStateLabel={chrome.serviceStateLabel}
          onShowProfile={chrome.onShowProfile}
          onShowAdmin={chrome.onShowAdmin}
          onOpenServerConfig={openServerConfig}
          onOpenSupport={chrome.onOpenSupport}
          onLogout={chrome.onLogout}
        />}
      />
    </>
  ), [
    handleRailResetWidth,
    handleRailResize,
    handleRailResizeEnd,
    openServerConfig,
    railWidth,
    sidebarCollapsed,
    toggleSidebar,
  ]);

  return (
    <>
      <Workspace
        auth={auth}
        desktopChrome={renderChrome}
        desktopCanvas={DesktopCanvas}
        desktopNotices={<SiteNotificationBanner key={auth.user.id} token={auth.token} />}
        showWelcomeGuide={showWelcomeGuide}
        onDismissWelcomeGuide={onDismissWelcomeGuide}
        onShowAdmin={onShowAdmin}
        onShowCredits={onShowCredits}
        onShowProfile={onShowProfile}
        onLogout={onLogout}
      />
      <ServerConfigSheet
        open={serverSheetOpen}
        onClose={() => setServerSheetOpen(false)}
        // Runs, uploads and the session belong to the server they came from,
        // so the app starts over against the new one.
        onSaved={() => window.location.reload()}
      />
    </>
  );
}
