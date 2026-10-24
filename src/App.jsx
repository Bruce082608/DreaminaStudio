import { Suspense, lazy, useEffect, useState } from 'react';
import {
  ADMIN_ROUTE,
  CREDITS_ROUTE,
  CREATE_ROUTE,
  HOME_ROUTE,
  LOGIN_ROUTE,
  PROFILE_ROUTE,
  REGISTER_ROUTE,
  getPageFromHash,
  goTo,
} from './config/routes';
import { apiRequest } from './utils/api';
import { clearStoredAuth, readStoredAuth, writeStoredAuth } from './utils/session';
import './styles/legacy-app.css';
import './styles/application.css';
import './styles/workspace.css';
import './styles/reference-mentions.css';

// Route-level code splitting: the landing page stays eager, the heavier
// authenticated pages load as separate chunks on demand.
const AuthPage = lazy(() => import('./pages/AuthPage'));
const AdminPage = lazy(() => import('./pages/AdminPage'));
const CreditsPage = lazy(() => import('./components/CreditsPage'));
const Workspace = lazy(() => import('./pages/WorkspacePage'));
const ProfilePage = lazy(() => import('./pages/ProfilePage'));

function PageLoader() {
  return (
    <div
      style={{
        minHeight: '100vh',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        color: '#8a8f98',
        fontSize: '14px',
      }}
    >
      页面加载中…
    </div>
  );
}

function getInitialPage() {
  const currentHash = typeof window === 'undefined' ? '' : window.location.hash;
  const storedAuth = readStoredAuth();
  if (!currentHash || currentHash === HOME_ROUTE) {
    return storedAuth?.user ? 'create' : 'login';
  }
  return getPageFromHash();
}

export default function App() {
  const [page, setPage] = useState(getInitialPage);
  const [auth, setAuth] = useState(() => readStoredAuth());

  useEffect(() => {
    const handleHashChange = () => {
      setPage(getPageFromHash());
      if (window.location.hash.startsWith('#/')) {
        window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
      }
    };

    window.addEventListener('hashchange', handleHashChange);
    if (!window.location.hash || window.location.hash === HOME_ROUTE) {
      const storedAuth = readStoredAuth();
      window.history.replaceState(
        null,
        '',
        storedAuth?.user ? CREATE_ROUTE : LOGIN_ROUTE,
      );
    }

    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  useEffect(() => {
    let isMounted = true;
    const storedAuth = readStoredAuth();
    const authToken = storedAuth?.token;
    if (!authToken) {
      clearStoredAuth();
      return undefined;
    }

    apiRequest('/auth/refresh', { method: 'POST', authToken })
      .then((nextAuth) => {
        if (!isMounted) return;
        setAuth(nextAuth);
        writeStoredAuth(nextAuth);
      })
      .catch(() => {
        if (!isMounted) return;
        setAuth(null);
        clearStoredAuth();
        if (getPageFromHash() !== 'home') goTo(LOGIN_ROUTE);
      });

    return () => {
      isMounted = false;
    };
  }, []);

  function showIntroAgain() {
    goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE);
  }

  function handleAuthSuccess(nextAuth) {
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
    goTo(nextAuth.user.role === 'admin' ? ADMIN_ROUTE : CREATE_ROUTE);
  }

  function handleAuthUpdated(nextAuth) {
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
  }

  function handleLogout() {
    setAuth(null);
    clearStoredAuth();
    goTo(LOGIN_ROUTE);
  }

  function renderPage() {
    if (page === 'login') {
      return (
        <AuthPage
          key="login"
          mode="login"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(REGISTER_ROUTE)}
          onShowHome={showIntroAgain}
        />
      );
    }

    if (page === 'register') {
      return (
        <AuthPage
          key="register"
          mode="register"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(LOGIN_ROUTE)}
          onShowHome={showIntroAgain}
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
            onShowHome={showIntroAgain}
          />
        );
      }

      return (
        <CreditsPage
          auth={auth}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCreate={() => goTo(CREATE_ROUTE)}
          onShowIntro={showIntroAgain}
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
            onShowHome={showIntroAgain}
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
          onShowIntro={showIntroAgain}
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
            onShowHome={showIntroAgain}
          />
        );
      }

      return (
        <Workspace
          auth={auth}
          onAuthUpdated={handleAuthUpdated}
          onShowIntro={showIntroAgain}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCredits={() => goTo(CREDITS_ROUTE)}
          onShowProfile={() => goTo(PROFILE_ROUTE)}
          onLogout={handleLogout}
        />
      );
    }

    return (
      <AuthPage
        key="fallback-login"
        mode="login"
        onAuthSuccess={handleAuthSuccess}
        onSwitchMode={() => goTo(REGISTER_ROUTE)}
        onShowHome={showIntroAgain}
      />
    );
  }

  return <Suspense fallback={<PageLoader />}>{renderPage()}</Suspense>;
}
