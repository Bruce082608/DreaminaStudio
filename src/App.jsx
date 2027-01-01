import { Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import {
  ADMIN_ROUTE,
  CREDITS_ROUTE,
  CREATE_ROUTE,
  HOME_ROUTE,
  ROOT_ROUTE,
  LOGIN_ROUTE,
  PROFILE_ROUTE,
  REGISTER_ROUTE,
  getPageFromHash,
  goTo,
} from './config/routes';
import useSessionRefresh from './hooks/useSessionRefresh';
import { TaskNotificationContext } from './utils/taskNotification';
import RouteErrorBoundary from './components/RouteErrorBoundary';
import AppUpdateDialog from './components/AppUpdateDialog';
import InstallAppHint from './components/InstallAppHint';
import ServerConfigSheet from './components/ServerConfigSheet';
import SiteNotificationBanner from './components/SiteNotificationBanner';
import { clearMediaCache } from './utils/assetBlobs';
import { cancelDraftWrites, clearUserDrafts } from './utils/draftStorage';
import {
  clearDesktopReturn,
  desktopReturnLabel,
  pushDesktopPageReturn,
  takeDesktopPageReturn,
} from './utils/desktopNavigation';
import { isAdminRole } from './utils/roles';
import { clearStoredAuth, readStoredAuth, subscribeStoredAuth, writeStoredAuth } from './utils/session';
import { runViewTransition } from './utils/motion';
import {
  confirmNativeOtaBundle,
  hideNativeSplash,
  initNativeAndroidRuntime,
  initNativeDesktopRuntime,
  isNativeAndroid,
  isNativeDesktop,
} from './utils/nativeBridge';
import lazyPreload from './utils/lazyPreload';
import './styles/legacy-app.css';
import './styles/application.css';

// Pages load their code ahead of navigation, so a page change inside a View
// Transition shows the new page rather than the loading fallback.
const LandingPage = lazyPreload(() => import('./pages/LandingPage'));
const AuthPage = lazyPreload(() => import('./pages/AuthPage'));
const DesktopAuthPage = lazyPreload(() => import('./pages/DesktopAuthPage'));
const DesktopWorkspacePage = lazyPreload(() => import('./pages/DesktopWorkspacePage'));
const DesktopTitlebar = lazyPreload(() => import('./components/desktop/DesktopTitlebar'));
const DesktopSettings = lazyPreload(() => import('./components/desktop/DesktopSettings'));
const AdminPage = lazyPreload(() => import('./pages/AdminPage'));
const CreditsPage = lazyPreload(() => import('./components/CreditsPage'));
const Workspace = lazyPreload(() => import('./pages/WorkspacePage'));
const ProfilePage = lazyPreload(() => import('./pages/ProfilePage'));
const PAGE_CODE = {
  home: LandingPage,
  login: AuthPage,
  register: AuthPage,
  admin: AdminPage,
  credits: CreditsPage,
  create: Workspace,
  profile: ProfilePage,
};
const GUIDE_USER_KEY = 'dreamina_studio_pending_guide_user';
const DESKTOP_PAGE_ROUTES = { profile: PROFILE_ROUTE, credits: CREDITS_ROUTE, admin: ADMIN_ROUTE };

function readGuideUser() {
  try {
    return window.sessionStorage.getItem(GUIDE_USER_KEY);
  } catch {
    return null;
  }
}

// Fades in only after 300 ms (application.css), so quick loads never flash it.
function PageLoader() {
  return (
    <div className="page-loader" role="status">
      <span className="page-loader-bar" aria-hidden="true" />
      <span className="page-loader-block is-title" aria-hidden="true" />
      <span className="page-loader-block is-card" aria-hidden="true" />
      <span className="page-loader-label">页面加载中…</span>
    </div>
  );
}

function DesktopSubpageShell({ crumb, auth, backLabel, onBack, onShowProfile, onShowAdmin, onLogout, children }) {
  const [serverSheetOpen, setServerSheetOpen] = useState(false);

  return (
    <div className="dt-shell dt-subpage">
      <DesktopTitlebar
        crumb={crumb}
        auth={auth}
        backLabel={backLabel}
        onBackToWorkspace={onBack}
        settings={<DesktopSettings
          auth={auth}
          onOpenServerConfig={() => setServerSheetOpen(true)}
          onShowProfile={onShowProfile}
          onShowAdmin={onShowAdmin}
          onLogout={onLogout}
        />}
      />
      <div className="dt-subpage-scroll">{children}</div>
      <ServerConfigSheet
        open={serverSheetOpen}
        onClose={() => setServerSheetOpen(false)}
        onSaved={() => window.location.reload()}
      />
    </div>
  );
}

function getInitialPage() {
  const currentHash = typeof window === 'undefined' ? '' : window.location.hash;
  const storedAuth = readStoredAuth();
  const isNativeClient = isNativeAndroid() || isNativeDesktop();
  if (!currentHash || currentHash === ROOT_ROUTE) {
    if (storedAuth?.user) return 'create';
    return isNativeClient ? 'login' : 'home';
  }
  const resolved = getPageFromHash();
  if (resolved === 'home' && isNativeClient) return 'login';
  return resolved;
}

export default function App() {
  const [page, setPage] = useState(getInitialPage);
  const [auth, setAuthState] = useState(() => readStoredAuth());
  const currentAuth = useRef({ auth, persisted: Boolean(auth) });
  const credentialChange = useRef(null);
  const setAuth = useCallback((next) => {
    if (next?.token !== credentialChange.current?.token) credentialChange.current = null;
    // Login also works in private contexts that block localStorage.
    currentAuth.current = { auth: next, persisted: Boolean(next && readStoredAuth()?.token === next.token) };
    setAuthState(next);
  }, []);
  const [guideUserId, setGuideUserId] = useState(readGuideUser);
  const taskNotification = useState(null);
  const [, selectNotificationTask] = taskNotification;

  useEffect(() => {
    let navigation = 0;
    // The next page's code loads first, then the page changes in a soft cut
    // (motion.css, ::view-transition-*(root)); the header stays in place.
    const handleHashChange = () => {
      const next = getPageFromHash();
      const id = ++navigation;
      const show = () => {
        if (id !== navigation) return;
        runViewTransition(() => {
          flushSync(() => setPage(next));
          if (window.location.hash.startsWith('#/')) window.scrollTo({ top: 0, left: 0 });
        });
      };
      // Pages whose code is already here switch at once; others switch as soon as it arrives.
      const code = isNativeDesktop() && next === 'create'
        ? DesktopWorkspacePage
        : isNativeDesktop() && (next === 'login' || next === 'register')
          ? DesktopAuthPage
          : PAGE_CODE[next];
      if (!code || code.isLoaded()) show();
      else code.preload().then(show, show);
    };

    window.addEventListener('hashchange', handleHashChange);
    if (!window.location.hash || window.location.hash === ROOT_ROUTE) {
      const storedAuth = readStoredAuth();
      const isNativeClient = isNativeAndroid() || isNativeDesktop();
      window.history.replaceState(
        null,
        '',
        storedAuth?.user ? CREATE_ROUTE : (isNativeClient ? LOGIN_ROUTE : HOME_ROUTE),
      );
    }

    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const handleSessionRefresh = useCallback((nextAuth, requestToken) => {
    // A response can race a logout, token rotation or another tab's account switch.
    const { auth: current, persisted } = currentAuth.current;
    if (!current || current.token !== requestToken) return;
    if (nextAuth && nextAuth.user?.id !== current.user.id) return;
    // A security change can revoke this token before its replacement arrives.
    if (credentialChange.current?.token === requestToken) {
      credentialChange.current.deferred = true;
      return;
    }
    const stored = readStoredAuth();
    if ((stored || persisted) && stored?.token !== requestToken) return;
    if (!nextAuth) {
      clearStoredAuth();
      selectNotificationTask(null);
      clearMediaCache();
      goTo(LOGIN_ROUTE);
    } else {
      writeStoredAuth(nextAuth);
      if (getPageFromHash() === 'admin' && !isAdminRole(nextAuth.user.role)) goTo(CREATE_ROUTE);
    }
    setAuth(nextAuth);
  }, [selectNotificationTask, setAuth]);
  const sessionRefresh = useSessionRefresh(auth?.token, auth?.user?.id, handleSessionRefresh);
  useEffect(() => { clearMediaCache(); }, [auth?.user?.id]);

  useEffect(() => subscribeStoredAuth((next) => {
    const { auth: current, persisted } = currentAuth.current;
    if (!current || (!persisted && !next)) return;
    if (current.user.id !== next?.user?.id) {
      // Another tab signed out or changed accounts. Stop the old workspace
      // before it can write back the previous session's data.
      cancelDraftWrites();
      selectNotificationTask(null);
      updateGuideUser(null);
      clearDesktopReturn();
      goTo(next ? CREATE_ROUTE : LOGIN_ROUTE);
    }
    setAuth(next);
  }), [selectNotificationTask, setAuth]);

  useEffect(() => {
    void hideNativeSplash();
    void confirmNativeOtaBundle();
    const cleanupDesktop = initNativeDesktopRuntime();
    const cleanupAndroid = initNativeAndroidRuntime({
      onFallbackBack: () => {
        const current = getPageFromHash();
        if (current === 'register') {
          goTo(LOGIN_ROUTE);
          return true;
        }
        if (current === 'credits' || current === 'profile' || current === 'admin') {
          goTo(readStoredAuth()?.user ? CREATE_ROUTE : LOGIN_ROUTE);
          return true;
        }
        return false;
      },
    });
    return () => {
      cleanupDesktop();
      cleanupAndroid();
    };
  }, []);

  function updateGuideUser(userId) {
    setGuideUserId(userId);
    try {
      if (userId) window.sessionStorage.setItem(GUIDE_USER_KEY, userId);
      else window.sessionStorage.removeItem(GUIDE_USER_KEY);
    } catch {
      // The current visit can still show the guide without storage.
    }
  }

  function handleAuthSuccess(nextAuth, isNewUser) {
    if (isNewUser) updateGuideUser(nextAuth.user.id);
    writeStoredAuth(nextAuth);
    setAuth(nextAuth);
    if (page === 'credits') return;
    goTo(isAdminRole(nextAuth.user.role) ? ADMIN_ROUTE : CREATE_ROUTE);
  }

  function handleAuthUpdated(nextAuth) {
    handleSessionRefresh(nextAuth, auth?.token);
  }

  async function changeCredentials(request) {
    if (credentialChange.current) throw new Error('请等待当前安全设置保存完成');
    if (!auth || currentAuth.current.auth?.token !== auth.token) throw new Error('登录状态已变更，请重试');
    const change = { token: auth.token, deferred: false };
    credentialChange.current = change;
    try {
      const next = await request();
      if (credentialChange.current === change) {
        credentialChange.current = null;
        handleSessionRefresh(next, change.token);
      }
      return next;
    } finally {
      if (credentialChange.current === change) {
        credentialChange.current = null;
        if (change.deferred) sessionRefresh.retry();
      }
    }
  }

  function handleLogout() {
    selectNotificationTask(null);
    clearMediaCache();
    clearDesktopReturn();
    if (auth?.user?.id) void clearUserDrafts(auth.user.id);
    updateGuideUser(null);
    setAuth(null);
    clearStoredAuth();
    goTo(LOGIN_ROUTE);
  }

  // Subpages are routes of their own. On desktop, a subpage opened from another one keeps the
  // page it leaves, so its 返回 goes back there (see desktopNavigation.js).
  function openDesktopPage(target) {
    if (isNativeDesktop() && page !== target) pushDesktopPageReturn(auth?.user?.id, page);
    goTo(DESKTOP_PAGE_ROUTES[target]);
  }

  // 返回 from a subpage: the subpage it was opened from, or the workspace, which restores the
  // view it was left on.
  function returnFromDesktopPage() {
    const previous = takeDesktopPageReturn(auth?.user?.id);
    if (previous) goTo(DESKTOP_PAGE_ROUTES[previous]);
    else goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE);
  }

  function renderPage() {
    const desktopMode = isNativeDesktop();

    if (page === 'home' && !isNativeAndroid() && !desktopMode) {
      return (
        <LandingPage
          key="home"
          signedIn={Boolean(auth?.user)}
          onStart={() => goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE)}
          onGoToRegister={() => goTo(REGISTER_ROUTE)}
        />
      );
    }

    if (page === 'register') {
      if (desktopMode) {
        return (
          <DesktopAuthPage
            key="desktop-register"
            mode="register"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(LOGIN_ROUTE)}
          />
        );
      }
      return (
        <AuthPage
          key="register"
          mode="register"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(LOGIN_ROUTE)}
          onShowHome={!isNativeAndroid() ? () => goTo(HOME_ROUTE) : undefined}
        />
      );
    }

    if (page === 'credits') {
      if (!auth?.user) {
        return desktopMode ? (
          <DesktopAuthPage
            key="desktop-credits-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        ) : (
          <AuthPage
            key="credits-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }

      const content = (
        <CreditsPage
          auth={auth}
          onShowAdmin={() => openDesktopPage('admin')}
          onShowCreate={() => goTo(CREATE_ROUTE)}
          onLogout={handleLogout}
        />
      );
      return desktopMode ? (
        <DesktopSubpageShell
          crumb="积分中心"
          auth={auth}
          backLabel={desktopReturnLabel(auth?.user?.id)}
          onBack={returnFromDesktopPage}
          onShowProfile={() => openDesktopPage('profile')}
          onShowAdmin={() => openDesktopPage('admin')}
          onLogout={handleLogout}
        >
          {content}
        </DesktopSubpageShell>
      ) : content;
    }

    if (page === 'profile') {
      if (!auth?.user) {
        return desktopMode ? (
          <DesktopAuthPage
            key="desktop-profile-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        ) : (
          <AuthPage
            key="profile-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }
      const content = (
        <ProfilePage
          auth={auth}
          onAuthUpdated={handleAuthUpdated}
          onChangeCredentials={changeCredentials}
          onLogout={handleLogout}
          onShowAdmin={() => openDesktopPage('admin')}
          onShowCreate={() => goTo(CREATE_ROUTE)}
          onShowCredits={() => openDesktopPage('credits')}
        />
      );
      return desktopMode ? (
        <DesktopSubpageShell
          crumb="个人中心"
          auth={auth}
          backLabel={desktopReturnLabel(auth?.user?.id)}
          onBack={returnFromDesktopPage}
          onShowProfile={() => openDesktopPage('profile')}
          onShowAdmin={() => openDesktopPage('admin')}
          onLogout={handleLogout}
        >
          {content}
        </DesktopSubpageShell>
      ) : content;
    }

    if (page === 'admin') {
      const content = (
        <AdminPage
          auth={auth}
          onShowCreate={() => goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE)}
          onLogout={handleLogout}
        />
      );
      return desktopMode ? (
        <DesktopSubpageShell
          crumb="管理后台"
          auth={auth}
          backLabel={desktopReturnLabel(auth?.user?.id)}
          onBack={returnFromDesktopPage}
          onShowProfile={() => openDesktopPage('profile')}
          onShowAdmin={() => openDesktopPage('admin')}
          onLogout={handleLogout}
        >
          {content}
        </DesktopSubpageShell>
      ) : content;
    }

    if (page === 'create') {
      if (!auth?.user) {
        return desktopMode ? (
          <DesktopAuthPage
            key="desktop-create-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        ) : (
          <AuthPage
            key="create-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }

      if (desktopMode) {
        return (
          <DesktopWorkspacePage
            key={`desktop-${auth.user.id}`}
            auth={auth}
            showWelcomeGuide={guideUserId === auth.user.id}
            onDismissWelcomeGuide={() => updateGuideUser(null)}
            onShowAdmin={() => goTo(ADMIN_ROUTE)}
            onShowCredits={() => goTo(CREDITS_ROUTE)}
            onShowProfile={() => goTo(PROFILE_ROUTE)}
            onLogout={handleLogout}
          />
        );
      }

      return (
        <Workspace
          key={auth.user.id}
          auth={auth}
          onAuthUpdated={handleAuthUpdated}
          showWelcomeGuide={guideUserId === auth.user.id}
          onReplayGuide={() => updateGuideUser(auth.user.id)}
          onDismissWelcomeGuide={() => updateGuideUser(null)}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCredits={() => goTo(CREDITS_ROUTE)}
          onShowHome={!isNativeAndroid() ? () => goTo(HOME_ROUTE) : undefined}
          onShowProfile={() => goTo(PROFILE_ROUTE)}
          onLogout={handleLogout}
        />
      );
    }

    if (desktopMode) {
      return (
        <DesktopAuthPage
          key="desktop-login"
          mode="login"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(REGISTER_ROUTE)}
        />
      );
    }

    return (
      <AuthPage
        key="login"
        mode="login"
        onAuthSuccess={handleAuthSuccess}
        onSwitchMode={() => goTo(REGISTER_ROUTE)}
        onShowHome={!isNativeAndroid() ? () => goTo(HOME_ROUTE) : undefined}
      />
    );
  }

  const showBanner = !isNativeDesktop() && auth?.user && ['create', 'credits', 'profile'].includes(page);

  return <>{auth?.user && sessionRefresh.warning ? <div className="session-warning" role="status">{sessionRefresh.warning} <button type="button" onClick={sessionRefresh.retry}>重试连接</button></div> : null}
    {showBanner ? <SiteNotificationBanner key={auth.user.id} token={auth.token} /> : null}
    <TaskNotificationContext.Provider value={taskNotification}>
      <RouteErrorBoundary key={page + ':' + (auth?.user?.id || '')}><Suspense fallback={<PageLoader />}>{renderPage()}</Suspense></RouteErrorBoundary>
    </TaskNotificationContext.Provider>
    {page === 'create' && auth?.user && guideUserId !== auth.user.id ? <InstallAppHint /> : null}
    <AppUpdateDialog /></>;
}
