import { useEffect, useState } from 'react';
import wallpaper from '../assets/auth-wallpaper.mp4';
import poster from '../assets/auth-wallpaper-poster.webp';

export default function AuthBackground() {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const desktop = window.matchMedia('(min-width: 768px)');
    const network = navigator.connection;
    const update = () => setEnabled(!document.hidden && desktop.matches && !motion.matches && !network?.saveData && !['slow-2g','2g','3g'].includes(network?.effectiveType));
    const timer = window.setTimeout(update, 1200);
    motion.addEventListener('change', update); desktop.addEventListener('change', update);
    network?.addEventListener?.('change', update); document.addEventListener('visibilitychange', update);
    return () => { clearTimeout(timer); motion.removeEventListener('change', update); desktop.removeEventListener('change', update);
      network?.removeEventListener?.('change', update); document.removeEventListener('visibilitychange', update); };
  }, []);
  return enabled ? <video className="auth-wallpaper-video" autoPlay muted loop playsInline preload="none" poster={poster} aria-hidden="true" tabIndex={-1}>
    <source src={wallpaper} type="video/mp4" /></video> : null;
}
