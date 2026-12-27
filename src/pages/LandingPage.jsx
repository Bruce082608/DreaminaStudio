import { useEffect, useState } from 'react';
import { MotionConfig } from 'motion/react';
import { ArrowUp, ArrowUpRight, Download, Menu, X } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { motionReduced, subscribeMotion } from '../utils/motionPreference';
import useAndroidAppRelease from '../hooks/useAndroidAppRelease';
import useDesktopAppRelease, { detectPreferredDesktopPlatform } from '../hooks/useDesktopAppRelease';
import ThemeToggle from '../components/ThemeToggle';
import CinemaHero from '../components/landing/CinemaHero';
import StudioWindowShowcase from '../components/landing/StudioWindowShowcase';
import CodexShowcaseSections, { EngineMarqueeStrip } from '../components/landing/CodexShowcaseSections';
import AppDownloadModal from '../components/landing/AppDownloadModal';
import '../styles/studio-surfaces.css';
import '../styles/auth.css';
import '../styles/auth-landing.css';
import '../styles/cinema.css';

const sections = [
  ['studio-home', '首页'],
  ['studio-demo', '创作演示'],
  ['codex-features', '核心能力'],
  ['codex-download', '多端下载'],
];

function Wordmark() {
  return (
    <span className="cinema-wordmark">
      <svg width="38" height="38" viewBox="0 0 40 40" fill="currentColor" aria-hidden="true">
        <path d="M3 4h16C29.5 4 37 10.5 37 20S29.5 36 19 36H3l5.3-7H19c6.7 0 10.5-3.6 10.5-9S25.7 11 19 11H8.3Z" />
        <path d="M2 13.5h16.6c4.8 0 7.5 2.5 7.5 6.5s-2.7 6.5-7.5 6.5H2L12 20Z" />
      </svg>
      梦之镜
    </span>
  );
}

function Navigation({ onNavigate, onStart, signedIn, onDownload }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [scrolled, setScrolled] = useState(false);
  const [current, setCurrent] = useState(sections[0][0]);

  useEffect(() => {
    const panels = sections.map(([id]) => document.getElementById(id));
    const update = () => {
      setScrolled(window.scrollY > 24);
      const active = panels.findLast(panel => panel.getBoundingClientRect().top <= window.innerHeight * 0.32);
      setCurrent(active?.id ?? sections[0][0]);
    };
    update();
    window.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    return () => {
      window.removeEventListener('scroll', update);
      window.removeEventListener('resize', update);
    };
  }, []);

  function navigate(id) {
    setMenuOpen(false);
    onNavigate(id);
  }

  return (
    <header className={`cinema-header${scrolled ? ' is-scrolled' : ''}${menuOpen ? ' is-open' : ''}`}
      onKeyDown={event => { if (event.key === 'Escape') setMenuOpen(false); }}
      onBlur={event => { if (!event.currentTarget.contains(event.relatedTarget)) setMenuOpen(false); }}>
      <div className="cinema-bar">
        <a href="#/home" onClick={event => { event.preventDefault(); navigate('studio-home'); }}><Wordmark /></a>
        <nav aria-label="首页导航" id="cinema-links">
          {sections.map(([id, text]) => (
            <button key={id} type="button" aria-current={current === id ? 'location' : undefined}
              onClick={() => navigate(id)}>{text}</button>
          ))}
        </nav>
        <div className="cinema-tools">
          <ThemeToggle className="cinema-theme" />
          <button type="button" className="cinema-login" onClick={onStart}>{signedIn ? '创作台' : '登录'}</button>
          <button type="button" className="cinema-download" onClick={() => { setMenuOpen(false); onDownload(); }}>
            <Download size={16} aria-hidden="true" />下载客户端
          </button>
          <button type="button" className="cinema-menu" aria-expanded={menuOpen} aria-controls="cinema-links"
            aria-label={menuOpen ? '收起导航' : '展开导航'} onClick={() => setMenuOpen(!menuOpen)}>
            {menuOpen ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
      </div>
    </header>
  );
}

export default function LandingPage({ onStart, signedIn, onGoToRegister }) {
  const [siteControl, setSiteControl] = useState(null);
  const [preferredDesktop] = useState(detectPreferredDesktopPlatform);
  const [downloadTab, setDownloadTab] = useState(null);
  const [reducedMotion, setReducedMotion] = useState(motionReduced);
  const appRelease = useAndroidAppRelease({ enabled: true });
  const desktopRelease = useDesktopAppRelease({ enabled: true, platform: 'windows' });
  const macosRelease = useDesktopAppRelease({ enabled: true, platform: 'macos' });
  const registrationEnabled = siteControl?.registrationEnabled !== false;

  useEffect(() => subscribeMotion(() => setReducedMotion(motionReduced())), []);

  useEffect(() => {
    if (signedIn) return undefined;
    let isMounted = true;
    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSiteControl(control);
      })
      .catch(() => {
        // Non-fatal on landing page when backend is offline.
      });
    return () => { isMounted = false; };
  }, [signedIn]);

  function scrollToSection(id) {
    document.getElementById(id)?.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' });
  }

  return (
    <MotionConfig reducedMotion={reducedMotion ? 'always' : 'never'}>
      <main className="auth-shell is-codex-landing">
        <Navigation onNavigate={scrollToSection} onStart={onStart} signedIn={signedIn} onDownload={() => setDownloadTab(preferredDesktop)} />
        <CinemaHero onStart={onStart} onExplore={() => scrollToSection('studio-demo')}
          reducedMotion={reducedMotion} downloadOpen={downloadTab !== null} />

        <section className="codex-section codex-demo-section" id="studio-demo">
          <div className="codex-section-head">
            <span className="codex-section-kicker">创作演示</span>
            <h2>从一句话，到第一帧</h2>
            <p>切换下方的创作模式，看一段文字、一张照片如何变成镜头。</p>
          </div>
          <StudioWindowShowcase reducedMotion={reducedMotion} />
          <div className="codex-engine-strip">
            <span className="codex-engine-label">已接入的模型与能力</span>
            <EngineMarqueeStrip />
          </div>
        </section>

        <CodexShowcaseSections
          appRelease={appRelease}
          desktopRelease={desktopRelease}
          macosRelease={macosRelease}
          defaultPlatform={preferredDesktop}
          onOpenDownloadModal={setDownloadTab}
          onStart={onStart}
          signedIn={signedIn}
          reducedMotion={reducedMotion}
        />

        <section className="cinema-finale" id="auth-signin">
          <h2>下一幕，由你执导。</h2>
          <button className="cinema-start" type="button" onClick={onStart}>开始创作 <ArrowUpRight size={19} /></button>
          {!signedIn && registrationEnabled && <button type="button" onClick={onGoToRegister}>还没有账号？立即注册</button>}
        </section>
        <footer className="cinema-footer">
          <Wordmark />
          <div>
            <button type="button" onClick={() => setDownloadTab('windows')}>Windows</button>
            <button type="button" onClick={() => setDownloadTab('macos')}>macOS</button>
            <button type="button" onClick={() => setDownloadTab('android')}>Android</button>
            <button type="button" onClick={onStart}>{signedIn ? '返回创作台' : '登录网页版'}</button>
          </div>
          <button type="button" onClick={() => scrollToSection('studio-home')}>返回顶部 <ArrowUp size={16} /></button>
        </footer>
        {downloadTab && (
          <AppDownloadModal
            initialTab={downloadTab}
            onClose={() => setDownloadTab(null)}
            appRelease={appRelease}
            desktopRelease={desktopRelease}
            macosRelease={macosRelease}
          />
        )}
      </main>
    </MotionConfig>
  );
}
