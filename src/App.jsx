import { Suspense, useCallback, useEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import {
  ADMIN_ROUTE,
  CREDITS_ROUTE,
  CREATE_ROUTE,
  ROOT_ROUTE,
  LOGIN_ROUTE,
  PROFILE_ROUTE,
  REGISTER_ROUTE,
  getPageFromHash,
  goTo,
} from './config/routes';
import useSessionRefresh from './hooks/useSessionRefresh';
import RouteErrorBoundary from './components/RouteErrorBoundary';
import AppUpdateDialog from './components/AppUpdateDialog';
import InstallAppHint from './components/InstallAppHint';
import SiteNotificationBanner from './components/SiteNotificationBanner';
import { clearMediaCache } from './utils/assetBlobs';
import { clearUserDrafts } from './utils/draftStorage';
import { isAdminRole } from './utils/roles';
import { clearStoredAuth, readStoredAuth, writeStoredAuth } from './utils/session';
import { runViewTransition } from './utils/motion';
import { confirmNativeOtaBundle, hideNativeSplash, initNativeAndroidRuntime } from './utils/nativeBridge';
import lazyPreload from './utils/lazyPreload';
import './styles/legacy-app.css';
import './styles/application.css';

// Pages load their code ahead of navigation, so a page change inside a View
// Transition shows the new page rather than the loading fallback.
const AuthPage = lazyPreload(() => import('./pages/AuthPage'));
const AdminPage = lazyPreload(() => import('./pages/AdminPage'));
const CreditsPage = lazyPreload(() => import('./components/CreditsPage'));
const Workspace = lazyPreload(() => import('./pages/WorkspacePage'));
const ProfilePage = lazyPreload(() => import('./pages/ProfilePage'));
const PAGE_CODE = { login: AuthPage, register: AuthPage, admin: AdminPage, credits: CreditsPage, create: Workspace, profile: ProfilePage };
const GUIDE_USER_KEY = 'dreamina_studio_pending_guide_user';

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

function getInitialPage() {
  const currentHash = typeof window === 'undefined' ? '' : window.location.hash;
  const storedAuth = readStoredAuth();
  if (!currentHash || currentHash === ROOT_ROUTE) {
    return storedAuth?.user ? 'create' : 'login';
  }
  return getPageFromHash();
}

export default function App() {
  const [page, setPage] = useState(getInitialPage);
  const [auth, setAuth] = useState(() => readStoredAuth());
  const [guideUserId, setGuideUserId] = useState(readGuideUser);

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
      const code = PAGE_CODE[next];
      if (!code || code.isLoaded()) show();
      else code.preload().then(show, show);
    };

    window.addEventListener('hashchange', handleHashChange);
    if (!window.location.hash || window.location.hash === ROOT_ROUTE) {
      const storedAuth = readStoredAuth();
      window.history.replaceState(
        null,
        '',
        storedAuth?.user ? CREATE_ROUTE : LOGIN_ROUTE,
      );
    }

    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const handleSessionRefresh = useCallback((nextAuth) => {
    setAuth(nextAuth);
    if (!nextAuth) { clearMediaCache(); goTo(LOGIN_ROUTE); }
  }, []);
  const sessionRefresh = useSessionRefresh(auth?.token, auth?.user?.id, handleSessionRefresh);
  useEffect(() => { clearMediaCache(); }, [auth?.user?.id]);

  useEffect(() => {
    void hideNativeSplash();
    void confirmNativeOtaBundle();
    return initNativeAndroidRuntime({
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
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
    if (page === 'credits') return;
    goTo(isAdminRole(nextAuth.user.role) ? ADMIN_ROUTE : CREATE_ROUTE);
  }

  function handleAuthUpdated(nextAuth) {
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
  }

  function handleLogout() {
    clearMediaCache();
    void clearUserDrafts();
    updateGuideUser(null);
    setAuth(null);
    clearStoredAuth();
    goTo(LOGIN_ROUTE);
  }

  function renderPage() {
    if (page === 'register') {
      return (
        <AuthPage
          key="register"
          mode="register"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(LOGIN_ROUTE)}
        />
      );
    }

    if (page === 'credits') {
      if (!auth?.user) {
        return (
          <AuthPage
            key="credits-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }

      return (
        <CreditsPage
          auth={auth}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCreate={() => goTo(CREATE_ROUTE)}
          onLogout={handleLogout}
        />
      );
    }

    if (page === 'profile') {
      if (!auth?.user) {
        return (
          <AuthPage
            key="profile-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }
      return (
        <ProfilePage
          auth={auth}
          onAuthUpdated={handleAuthUpdated}
          onLogout={handleLogout}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCreate={() => goTo(CREATE_ROUTE)}
          onShowCredits={() => goTo(CREDITS_ROUTE)}
        />
      );
    }

    if (page === 'admin') {
      return (
        <AdminPage
          auth={auth}
          onShowCreate={() => goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE)}
          onLogout={handleLogout}
        />
      );
    }

    if (page === 'create') {
      if (!auth?.user) {
        return (
          <AuthPage
            key="create-login"
            mode="login"
            onAuthSuccess={handleAuthSuccess}
            onSwitchMode={() => goTo(REGISTER_ROUTE)}
          />
        );
      }

      return (
        <Workspace
          key={auth.user.id}
          auth={auth}
          onAuthUpdated={handleAuthUpdated}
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
      <AuthPage
        key="login"
        mode="login"
        onAuthSuccess={handleAuthSuccess}
        onSwitchMode={() => goTo(REGISTER_ROUTE)}
      />
    );
  }

  const showBanner = auth?.user && ['create', 'credits', 'profile'].includes(page);

  return <>{auth?.user && sessionRefresh.warning ? <div className="session-warning" role="status">{sessionRefresh.warning} <button type="button" onClick={sessionRefresh.retry}>重试连接</button></div> : null}
    {showBanner ? <SiteNotificationBanner key={auth.user.id} token={auth.token} /> : null}
    <RouteErrorBoundary key={page + ':' + (auth?.user?.id || '')}><Suspense fallback={<PageLoader />}>{renderPage()}</Suspense></RouteErrorBoundary>
    {page === 'create' && auth?.user && guideUserId !== auth.user.id ? <InstallAppHint /> : null}
    <AppUpdateDialog /></>;
}
