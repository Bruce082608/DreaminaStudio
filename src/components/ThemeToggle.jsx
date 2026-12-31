import { createContext, useContext, useEffect, useLayoutEffect, useState } from 'react';
import { flushSync } from 'react-dom';
import { Moon, Sun } from 'lucide-react';
import { runViewTransition } from '../utils/motion';
import { syncNativeSystemBars } from '../utils/nativeBridge';

const STORAGE_KEY = 'dreamina_studio_theme';
const ThemeContext = createContext(null);

function readTheme() {
  try {
    return localStorage.getItem(STORAGE_KEY) === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState(readTheme);

  useLayoutEffect(() => {
    document.documentElement.dataset.theme = theme;
    const themeColor = document.querySelector('meta[name="theme-color"]');
    if (themeColor?.dataset[theme]) themeColor.content = themeColor.dataset[theme];
    void syncNativeSystemBars(theme);
  }, [theme]);

  useEffect(() => {
    function syncTheme(event) {
      if (event.key === STORAGE_KEY || event.key === null) setTheme(readTheme());
    }
    window.addEventListener('storage', syncTheme);
    return () => window.removeEventListener('storage', syncTheme);
  }, []);

  // The new theme spreads out as a circle from `origin` (the toggle), see
  // motion.css studio-theme-reveal; without View Transitions it switches at once.
  function toggleTheme(origin) {
    const next = theme === 'dark' ? 'light' : 'dark';
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Switching still works for this visit without storage.
    }
    const root = document.documentElement;
    runViewTransition(() => flushSync(() => setTheme(next)), {
      kind: 'theme',
      before: () => {
        const x = origin?.x ?? window.innerWidth;
        const y = origin?.y ?? 0;
        root.style.setProperty('--theme-x', `${x}px`);
        root.style.setProperty('--theme-y', `${y}px`);
        root.style.setProperty('--theme-r', `${Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y))}px`);
      },
    });
  }

  return <ThemeContext value={{ theme, toggleTheme }}>{children}</ThemeContext>;
}

export default function ThemeToggle({ menuItem = false, labeled = menuItem, className = menuItem ? undefined : 'theme-toggle' }) {
  const { theme, toggleTheme } = useContext(ThemeContext);
  const dark = theme === 'dark';
  const Icon = dark ? Sun : Moon;
  return (
    <button
      aria-checked={menuItem ? dark : undefined}
      aria-label="深色模式"
      aria-pressed={menuItem ? undefined : dark}
      className={className}
      onClick={(event) => {
        const box = event.currentTarget.getBoundingClientRect();
        toggleTheme({ x: box.left + box.width / 2, y: box.top + box.height / 2 });
      }}
      role={menuItem ? 'menuitemcheckbox' : undefined}
      title={dark ? '切换到浅色模式' : '切换到深色模式'}
      type="button"
    >
      <Icon size={17} aria-hidden="true" />
      {labeled ? '深色模式' : null}
    </button>
  );
}
