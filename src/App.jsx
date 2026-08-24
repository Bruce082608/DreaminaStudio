import { Suspense, lazy, useEffect, useState } from 'react';
import HomePage from './components/HomePage';
import {
  ADMIN_ROUTE,
  CREDITS_ROUTE,
  CREATE_ROUTE,
  HOME_ROUTE,
  LOGIN_ROUTE,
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

export default function App() {
  const [page, setPage] = useState(() => getPageFromHash());
  const [auth, setAuth] = useState(() => readStoredAuth());

  useEffect(() => {
    const handleHashChange = () => {
      setPage(getPageFromHash());
      if (window.location.hash.startsWith('#/')) {
        window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
      }
    };

    window.addEventListener('hashchange', handleHashChange);
    if (!window.location.hash) window.history.replaceState(null, '', HOME_ROUTE);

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

  function enterWorkspace() {
    goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE);
  }

  function showIntroAgain() {
    goTo(HOME_ROUTE);
  }

  function handleAuthSuccess(nextAuth) {
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
    goTo(nextAuth.user.role === 'admin' ? ADMIN_ROUTE : CREATE_ROUTE);
  }

  function handleLogout() {
    setAuth(null);
    clearStoredAuth();
    goTo(HOME_ROUTE);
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
          onShowIntro={showIntroAgain}
          onShowAdmin={() => goTo(ADMIN_ROUTE)}
          onShowCredits={() => goTo(CREDITS_ROUTE)}
          onLogout={handleLogout}
        />
      );
    }

    return <HomePage onStart={enterWorkspace} />;
  }

  return <Suspense fallback={<PageLoader />}>{renderPage()}</Suspense>;
}
