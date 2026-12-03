import { useEffect, useState } from 'react';
import { MotionConfig, motion as Motion } from 'motion/react';
import {
  ArrowRight,
  Download,
  LogIn,
  Monitor,
  Smartphone,
  Sparkles,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { motionReduced, subscribeMotion } from '../utils/motionPreference';
import useAndroidAppRelease from '../hooks/useAndroidAppRelease';
import useDesktopAppRelease, { detectPreferredDesktopPlatform } from '../hooks/useDesktopAppRelease';
import BrandLogo from '../components/BrandLogo';
import { AppleBrandIcon } from '../components/StudioIcons';
import AuthBackground from '../components/AuthBackground';
import ThemeToggle from '../components/ThemeToggle';
import StudioWindowShowcase from '../components/landing/StudioWindowShowcase';
import CodexShowcaseSections, { EngineMarqueeStrip } from '../components/landing/CodexShowcaseSections';
import AppDownloadModal from '../components/landing/AppDownloadModal';
import '../styles/studio-surfaces.css';
import '../styles/auth.css';
import '../styles/auth-landing.css';

const EASE_OUT = [0.16, 1, 0.3, 1];

function riseIn(reducedMotion, delay = 0, distance = 14) {
  return {
    initial: reducedMotion ? false : { opacity: 0, y: distance },
    animate: { opacity: 1, y: 0 },
    transition: { duration: reducedMotion ? 0.05 : 0.56, delay: reducedMotion ? 0 : delay, ease: EASE_OUT },
  };
}

function revealIn(reducedMotion, distance = 18) {
  return {
    initial: reducedMotion ? false : { opacity: 0, y: distance },
    whileInView: { opacity: 1, y: 0 },
    viewport: { once: true, amount: 0.2 },
    transition: { duration: reducedMotion ? 0.05 : 0.5, ease: EASE_OUT },
  };
}

export default function LandingPage({ onGoToLogin, onGoToRegister }) {
  const [siteControl, setSiteControl] = useState(null);
  const [preferredDesktop] = useState(detectPreferredDesktopPlatform);
  const [downloadModalOpen, setDownloadModalOpen] = useState(false);
  const [downloadModalTab, setDownloadModalTab] = useState(preferredDesktop);
  const [navScrolled, setNavScrolled] = useState(false);
  const [reducedMotion, setReducedMotion] = useState(motionReduced);

  const appRelease = useAndroidAppRelease({ enabled: true });
  const desktopRelease = useDesktopAppRelease({ enabled: true, platform: 'windows' });
  const macosRelease = useDesktopAppRelease({ enabled: true, platform: 'macos' });
  const registrationEnabled = siteControl?.registrationEnabled !== false;
  const isMacPreferred = preferredDesktop === 'macos';
  const primaryDesktopRelease = isMacPreferred ? macosRelease : desktopRelease;

  useEffect(() => {
    const syncMotion = () => setReducedMotion(motionReduced());
    return subscribeMotion(syncMotion);
  }, []);

  useEffect(() => {
    const onScroll = () => setNavScrolled(window.scrollY > 24);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    let isMounted = true;
    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSiteControl(control);
      })
      .catch(() => {
        // Non-fatal on landing page when backend is offline.
      });
    return () => {
      isMounted = false;
    };
  }, []);

  function scrollToSection(sectionId) {
    const el = document.getElementById(sectionId);
    if (!el) return;
    el.scrollIntoView({ behavior: reducedMotion ? 'auto' : 'smooth', block: 'start' });
  }

  function openDownloadHub(tab = preferredDesktop) {
    setDownloadModalTab(tab);
    setDownloadModalOpen(true);
  }

  function handleDesktopDownloadClick() {
    if (desktopRelease.available) {
      desktopRelease.triggerDownload();
    }
    openDownloadHub('windows');
  }

  function handleMacosDownloadClick() {
    if (macosRelease.available) {
      macosRelease.triggerDownload();
    }
    openDownloadHub('macos');
  }

  function handlePrimaryDesktopDownloadClick() {
    if (isMacPreferred) {
      handleMacosDownloadClick();
    } else {
      handleDesktopDownloadClick();
    }
  }

  function handleAndroidDownloadClick() {
    if (appRelease.available) {
      appRelease.triggerApkDownload();
    }
    openDownloadHub('android');
  }

  return (
    <MotionConfig reducedMotion={reducedMotion ? 'always' : 'never'}>
      <main className="auth-shell is-codex-landing">
        <AuthBackground />

        <header className={`codex-topbar${navScrolled ? ' is-scrolled' : ''}`}>
          <div className="codex-topbar-inner">
            <a
              className="codex-brand-link"
              href="#/home"
              onClick={(event) => {
                event.preventDefault();
                window.scrollTo({ top: 0, behavior: reducedMotion ? 'auto' : 'smooth' });
              }}
            >
              <BrandLogo />
              <span className="codex-brand-wordmark">Dreamina Studio</span>
            </a>

            <nav className="codex-nav-links" aria-label="首页导航">
              <button type="button" onClick={() => scrollToSection('studio-demo')}>创作演示</button>
              <button type="button" onClick={() => scrollToSection('codex-features')}>核心能力</button>
              <button type="button" onClick={() => scrollToSection('codex-download')}>客户端下载</button>
            </nav>

            <div className="codex-nav-actions">
              <ThemeToggle />
              <button type="button" className="codex-nav-pill-soft" onClick={onGoToLogin}>
                <span>登录</span>
              </button>
              <button type="button" className="codex-nav-pill-solid" onClick={handlePrimaryDesktopDownloadClick}>
                <Download size={15} aria-hidden="true" />
                <span>下载客户端</span>
              </button>
            </div>
          </div>
        </header>

        <section className="codex-hero">
          <div className="codex-hero-inner">
            <div className="codex-hero-header">
              <Motion.h1
                className="codex-hero-title"
                initial={reducedMotion ? false : { opacity: 0, y: 18, filter: 'blur(6px)' }}
                animate={{ opacity: 1, y: 0, filter: 'blur(0px)' }}
                transition={{ duration: reducedMotion ? 0.05 : 0.62, delay: reducedMotion ? 0 : 0.04, ease: EASE_OUT }}
              >
                借助{' '}
                <span className="codex-hero-brandword">
                  Dreamina Studio
                  <svg className="codex-hero-star" viewBox="0 0 32 32" aria-hidden="true" focusable="false">
                    <defs>
                      <linearGradient id="codex-hero-star-fill" x1="0" y1="0" x2="1" y2="1">
                        <stop offset="0%" stopColor="#ff4fa3" />
                        <stop offset="100%" stopColor="#7c4dff" />
                      </linearGradient>
                    </defs>
                    <path
                      className="codex-hero-star-main"
                      d="M14 2c.9 6.9 4.5 10.6 11.4 11.5C18.5 14.4 14.9 18 14 25c-.9-7-4.5-10.6-11.4-11.5C9.5 12.6 13.1 8.9 14 2Z"
                    />
                    <path
                      className="codex-hero-star-mini"
                      d="M26 20c.35 2.6 1.7 4 4.3 4.3-2.6.35-3.95 1.7-4.3 4.3-.35-2.6-1.7-3.95-4.3-4.3 2.6-.3 3.95-1.7 4.3-4.3Z"
                    />
                  </svg>
                </span>
                ，
                <br />
                把每个灵感拍成作品
              </Motion.h1>
            </div>

            <div className="codex-hero-split">
              <Motion.p className="codex-hero-subtitle" {...riseIn(reducedMotion, 0.14)}>
                一站调度即梦 Seedance 2.5、MiniMax 与火山方舟旗舰视听模型，搭配 AI 导演全流程编排，PC 桌面端、网页与手机端实时同步创作。
              </Motion.p>

              <Motion.div className="codex-hero-actions-col" {...riseIn(reducedMotion, 0.2)}>
                <div className="codex-hero-ctas">
                  <button
                    type="button"
                    className="codex-pill-primary codex-pill-shimmer is-hero"
                    onClick={handlePrimaryDesktopDownloadClick}
                  >
                    {isMacPreferred ? (
                      <AppleBrandIcon size={18} className="codex-dl-arrow" />
                    ) : (
                      <Monitor size={18} className="codex-dl-arrow" aria-hidden="true" />
                    )}
                    <span>{isMacPreferred ? '下载 macOS 桌面版' : '下载 Windows 桌面版'}</span>
                    <small className="codex-pill-meta">
                      {primaryDesktopRelease.versionLabel
                        ? `${primaryDesktopRelease.versionLabel} · ${primaryDesktopRelease.formatExt}`
                        : primaryDesktopRelease.formatExt}
                    </small>
                  </button>

                  <button type="button" className="codex-pill-secondary is-hero" onClick={onGoToLogin}>
                    <span>登录网页版</span>
                    <ArrowRight size={15} aria-hidden="true" />
                  </button>
                </div>

                <div className="codex-hero-alt-links">
                  {isMacPreferred ? (
                    <button type="button" className="codex-hero-qr-link" onClick={handleDesktopDownloadClick}>
                      <Monitor size={14} aria-hidden="true" />
                      <span>
                        Windows 桌面版 (.exe)
                        {desktopRelease.versionLabel ? ` · ${desktopRelease.versionLabel}` : ''}
                      </span>
                    </button>
                  ) : (
                    <button type="button" className="codex-hero-qr-link" onClick={handleMacosDownloadClick}>
                      <AppleBrandIcon size={14} />
                      <span>
                        macOS 桌面版 (.dmg)
                        {macosRelease.versionLabel ? ` · ${macosRelease.versionLabel}` : ''}
                      </span>
                    </button>
                  )}

                  <button type="button" className="codex-hero-qr-link" onClick={handleAndroidDownloadClick}>
                    <Smartphone size={14} aria-hidden="true" />
                    <span>Android App / 扫码安装手机端</span>
                  </button>
                </div>
              </Motion.div>
            </div>
          </div>
        </section>

        <section className="codex-section codex-demo-section" id="studio-demo">
          <Motion.div className="codex-section-head" {...revealIn(reducedMotion, 16)}>
            <span className="codex-section-kicker">创作演示</span>
            <h2>一个工作台，从灵感一路做到成片</h2>
            <p>文生视频、图生视频、文生图与 AI 导演集中在同一个工作台，最近任务与项目文件夹随手可查。</p>
          </Motion.div>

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
          onOpenDownloadModal={openDownloadHub}
          onScrollToLogin={onGoToLogin}
          reducedMotion={reducedMotion}
        />

        <section className="codex-closing" id="auth-signin">
          <Motion.div className="codex-closing-card" {...revealIn(reducedMotion, 24)}>
            <span className="codex-closing-badge">
              <Sparkles size={14} aria-hidden="true" />
              现在开始使用 Dreamina Studio
            </span>
            <h2>开启你的下一部 AI 视听作品</h2>
            <p>下载 Windows / macOS 桌面客户端或登录网页版，PC、Mac、Web 与 Android 同一账号实时同步。</p>

            <div className="codex-closing-actions">
              <button
                type="button"
                className="codex-pill-primary codex-pill-shimmer is-large"
                onClick={handlePrimaryDesktopDownloadClick}
              >
                {isMacPreferred ? (
                  <AppleBrandIcon size={17} />
                ) : (
                  <Monitor size={17} aria-hidden="true" />
                )}
                <span>
                  {isMacPreferred ? '下载 macOS 桌面版' : '下载 Windows 桌面版'}
                  {primaryDesktopRelease.versionLabel ? ` ${primaryDesktopRelease.versionLabel}` : ''}
                </span>
              </button>
              <button type="button" className="codex-pill-secondary is-large" onClick={onGoToLogin}>
                <LogIn size={16} aria-hidden="true" />
                <span>登录网页版</span>
              </button>
            </div>

            <div className="codex-closing-links">
              {isMacPreferred ? (
                <button type="button" onClick={() => openDownloadHub('windows')}>
                  <Monitor size={14} aria-hidden="true" />
                  <span>Windows 桌面版 (.exe)</span>
                </button>
              ) : (
                <button type="button" onClick={() => openDownloadHub('macos')}>
                  <AppleBrandIcon size={14} />
                  <span>macOS 桌面版 (.dmg)</span>
                </button>
              )}
              <button type="button" onClick={() => openDownloadHub('android')}>
                <Smartphone size={14} aria-hidden="true" />
                <span>Android App / 扫码安装</span>
              </button>
              {registrationEnabled ? (
                <button type="button" onClick={onGoToRegister}>
                  <span>还没有账号？创建创作账号</span>
                  <ArrowRight size={14} aria-hidden="true" />
                </button>
              ) : null}
            </div>
          </Motion.div>
        </section>

        <footer className="codex-footer">
          <div className="codex-footer-inner">
            <div className="codex-footer-brand">
              <div className="brand-mark">
                <BrandLogo />
                <span className="codex-brand-wordmark">Dreamina Studio</span>
              </div>
              <p>面向创作者的 AI 视听与导演工作台</p>
            </div>
            <div className="codex-footer-links">
              <button type="button" onClick={() => scrollToSection('studio-demo')}>创作演示</button>
              <button type="button" onClick={() => scrollToSection('codex-features')}>核心能力</button>
              <button type="button" onClick={() => openDownloadHub('windows')}>Windows 桌面版</button>
              <button type="button" onClick={() => openDownloadHub('macos')}>macOS 桌面版</button>
              <button type="button" onClick={() => openDownloadHub('android')}>Android 客户端</button>
              <button type="button" onClick={onGoToLogin}>立即登录</button>
              {registrationEnabled ? (
                <button type="button" onClick={onGoToRegister}>注册账号</button>
              ) : null}
            </div>
          </div>
          <div className="codex-footer-bottom">
            <span>Dreamina Studio · AI Video &amp; Image Workspace</span>
            <span>支持 Windows (.exe) · macOS (.dmg) · Web · Android 原生 App · PWA</span>
          </div>
        </footer>

        <AppDownloadModal
          open={downloadModalOpen}
          initialTab={downloadModalTab}
          onClose={() => setDownloadModalOpen(false)}
          appRelease={appRelease}
          desktopRelease={desktopRelease}
          macosRelease={macosRelease}
          reducedMotion={reducedMotion}
        />
      </main>
    </MotionConfig>
  );
}
