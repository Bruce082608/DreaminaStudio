import { useEffect, useState } from 'react';
import wallpaper from '../assets/sky-whale.mp4';
import poster from '../assets/sky-whale-poster.webp';
import { motionReduced, subscribeMotion } from '../utils/motionPreference';

export default function AuthBackground() {
  const [enabled, setEnabled] = useState(false);
  useEffect(() => {
    const desktop = window.matchMedia('(min-width: 768px)');
    const network = navigator.connection;
    const update = () => setEnabled(!document.hidden && desktop.matches && !motionReduced() && !network?.saveData && !['slow-2g','2g','3g'].includes(network?.effectiveType));
    const timer = window.setTimeout(update, 1200);
    const unsubscribe = subscribeMotion(update); desktop.addEventListener('change', update);
    network?.addEventListener?.('change', update); document.addEventListener('visibilitychange', update);
    return () => { clearTimeout(timer); unsubscribe(); desktop.removeEventListener('change', update);
      network?.removeEventListener?.('change', update); document.removeEventListener('visibilitychange', update); };
  }, []);
  return enabled ? (
    <video className="auth-wallpaper-video" autoPlay muted loop playsInline preload="none"
      poster={poster} aria-hidden="true" tabIndex={-1}
      onLoadedMetadata={event => { event.currentTarget.playbackRate = 5 / 6; }}>
      <source src={wallpaper} type="video/mp4" />
    </video>
  ) : null;
}
