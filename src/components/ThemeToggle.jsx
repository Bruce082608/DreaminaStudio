import { createContext, useContext, useEffect, useLayoutEffect, useState } from 'react';
import { Moon, Sun } from 'lucide-react';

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
  }, [theme]);

  useEffect(() => {
    function syncTheme(event) {
      if (event.key === STORAGE_KEY || event.key === null) setTheme(readTheme());
    }
    window.addEventListener('storage', syncTheme);
    return () => window.removeEventListener('storage', syncTheme);
  }, []);

  function toggleTheme() {
    const next = theme === 'dark' ? 'light' : 'dark';
    setTheme(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      // Switching still works for this visit without storage.
    }
  }

  return <ThemeContext value={{ theme, toggleTheme }}>{children}</ThemeContext>;
}

export default function ThemeToggle({ menuItem = false }) {
  const { theme, toggleTheme } = useContext(ThemeContext);
  const dark = theme === 'dark';
  const Icon = dark ? Sun : Moon;
  return (
    <button
      aria-checked={menuItem ? dark : undefined}
      aria-label="深色模式"
      aria-pressed={menuItem ? undefined : dark}
      className={menuItem ? undefined : 'theme-toggle'}
      onClick={toggleTheme}
      role={menuItem ? 'menuitemcheckbox' : undefined}
      title={dark ? '切换到浅色模式' : '切换到深色模式'}
      type="button"
    >
      <Icon size={17} aria-hidden="true" />
      {menuItem ? '深色模式' : null}
    </button>
  );
}
