import { useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion as Motion, useScroll, useSpring, useTransform } from 'motion/react';
import {
  CheckCircle2,
  Clapperboard,
  Film,
  Image as ImageIcon,
  Layers,
  Plus,
  Sparkles,
  WandSparkles,
} from 'lucide-react';
import AuthStudioPreview from '../AuthStudioPreview';
import { StudioFolderIcon } from '../StudioIcons';
import { SAMPLE_VIDEOS } from '../../config/sampleVideos';
import atmosphereShot from '../../assets/shot-templates/atmosphere.webp';
import portraitShot from '../../assets/shot-templates/portrait.webp';
import turntableShot from '../../assets/shot-templates/turntable.webp';

const RECENTS = [
  {
    id: 'text2video',
    index: 0,
    title: '江南水乡 · 晨雾推镜',
    meta: 'Seedance 2.5 · 1080p',
    tag: '文生视频',
    activeDot: true,
  },
  {
    id: 'image2video',
    index: 1,
    title: '冰美式 · 微距广告',
    meta: '首帧驱动 · 5s',
    tag: '图生视频',
    activeDot: true,
  },
  {
    id: 'text2image',
    index: 2,
    title: '雨后老街与人像大片',
    meta: 'Seedream 5.5 · 2K',
    tag: '文生图',
    activeDot: false,
  },
  {
    id: 'director',
    index: 3,
    title: '三镜头短片分镜方案',
    meta: 'AI 导演 · 自动跟进',
    tag: 'AI 导演',
    activeDot: true,
  },
];

const FOLDERS = [
  { name: '官方精选样片', count: '12 镜' },
  { name: 'AI 导演分镜集', count: '8 案' },
  { name: '角色与场景素材', count: '24 图' },
];

const DIRECTOR_SHOTS = [
  { shot: '镜头 01', desc: '远景 · 晨雾石拱桥缓慢推镜', spec: '5s · 1080p', status: '已交付' },
  { shot: '镜头 02', desc: '中景 · 乌篷船划过涟漪水面', spec: '5s · 1080p', status: '画面审阅通过' },
  { shot: '镜头 03', desc: '特写 · 暖金逆光落叶飘动', spec: '5s · 1080p', status: '超分 4K 就绪' },
];

export default function StudioWindowShowcase({ reducedMotion = false }) {
  const [activeIndex, setActiveIndex] = useState(0);
  const [playVideo, setPlayVideo] = useState(false);
  const wrapperRef = useRef(null);

  useEffect(() => {
    const wide = window.matchMedia('(min-width: 768px)');
    const network = navigator.connection;
    const update = () => {
      setPlayVideo(
        !reducedMotion
        && !document.hidden
        && wide.matches
        && !network?.saveData
        && !['slow-2g', '2g', '3g'].includes(network?.effectiveType),
      );
    };
    const timer = window.setTimeout(update, 350);
    wide.addEventListener('change', update);
    document.addEventListener('visibilitychange', update);
    return () => {
      window.clearTimeout(timer);
      wide.removeEventListener('change', update);
      document.removeEventListener('visibilitychange', update);
    };
  }, [reducedMotion]);

  const { scrollYProgress } = useScroll({
    target: wrapperRef,
    offset: ['start end', 'center center'],
  });
  const smoothProgress = useSpring(scrollYProgress, { stiffness: 140, damping: 26, mass: 0.35 });
  const rotateX = useTransform(smoothProgress, [0, 1], [reducedMotion ? 0 : 7, 0]);
  const scale = useTransform(smoothProgress, [0, 1], [reducedMotion ? 1 : 0.97, 1]);
  const translateY = useTransform(smoothProgress, [0, 1], [reducedMotion ? 0 : 22, 0]);

  const waterTown = SAMPLE_VIDEOS[0];
  const icedCoffee = SAMPLE_VIDEOS[1];

  return (
    <div ref={wrapperRef} className="codex-window-perspective">
      <Motion.div
        className="codex-studio-window"
        style={reducedMotion ? undefined : { rotateX, scale, y: translateY }}
      >
        <div className="codex-window-chrome">
          <div className="codex-window-dots" aria-hidden="true">
            <span className="is-red" />
            <span className="is-yellow" />
            <span className="is-green" />
          </div>
          <div className="codex-window-title">
            <img src="/dreamina-logo-192.png" alt="" width="16" height="16" />
            <span>Dreamina Studio</span>
            <span className="codex-window-sep">/</span>
            <span className="codex-window-crumb">创作工作台</span>
          </div>
          <div className="codex-window-status">
            <span className="codex-live-dot" aria-hidden="true" />
            <span>多通道引擎就绪</span>
          </div>
        </div>

        <div className="codex-window-body">
          <aside className="codex-window-sidebar" aria-label="工作台项目列表">
            <div className="codex-sidebar-brand">
              <strong>工作空间</strong>
              <span className="codex-sidebar-plus" aria-hidden="true"><Plus size={14} /></span>
            </div>

            <div className="codex-sidebar-section">
              <span className="codex-sidebar-label">最近任务</span>
              <ul className="codex-sidebar-list">
                {RECENTS.map((item) => (
                  <li key={item.id}>
                    <button
                      type="button"
                      className={`codex-sidebar-item${activeIndex === item.index ? ' is-active' : ''}`}
                      onClick={() => setActiveIndex(item.index)}
                    >
                      <span className="codex-sidebar-item-copy">
                        <strong>{item.title}</strong>
                        <small>{item.meta}</small>
                      </span>
                      {item.activeDot ? <i className="codex-unread-dot" aria-hidden="true" /> : null}
                    </button>
                  </li>
                ))}
              </ul>
            </div>

            <div className="codex-sidebar-section">
              <span className="codex-sidebar-label">项目文件夹</span>
              <ul className="codex-sidebar-folders">
                {FOLDERS.map((folder) => (
                  <li key={folder.name}>
                    <StudioFolderIcon size={15} />
                    <span>{folder.name}</span>
                    <small>{folder.count}</small>
                  </li>
                ))}
              </ul>
            </div>
          </aside>

          <div className="codex-window-stage">
            <div className="codex-stage-media-shell">
              <AnimatePresence mode="wait">
                {activeIndex === 0 ? (
                  <Motion.div
                    key="stage-t2v"
                    className="codex-stage-video-card"
                    initial={reducedMotion ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={reducedMotion ? { opacity: 0 } : { opacity: 0, y: -6 }}
                    transition={{ duration: reducedMotion ? 0.05 : 0.28, ease: [0.16, 1, 0.3, 1] }}
                  >
                    {playVideo ? (
                      <video
                        className="codex-stage-video"
                        autoPlay
                        muted
                        loop
                        playsInline
                        preload="metadata"
                        poster={waterTown.poster}
                      >
                        <source src={waterTown.src} type="video/mp4" />
                      </video>
                    ) : (
                      <img className="codex-stage-video" src={waterTown.poster} alt={waterTown.title} />
                    )}
                    <div className="codex-stage-overlay-top">
                      <span className="codex-stage-chip is-dark">
                        <Film size={13} aria-hidden="true" />
                        {waterTown.model} · {waterTown.resolution}
                      </span>
                      <span className="codex-stage-chip is-glass">真实站内样片</span>
                    </div>
                    <div className="codex-stage-overlay-bottom">
                      <strong>{waterTown.title}</strong>
                      <span>16:9 · 5 秒 · 电影级晨雾运镜</span>
                    </div>
                  </Motion.div>
                ) : null}

                {activeIndex === 1 ? (
                  <Motion.div
                    key="stage-i2v"
                    className="codex-stage-video-card"
                    initial={reducedMotion ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={reducedMotion ? { opacity: 0 } : { opacity: 0, y: -6 }}
                    transition={{ duration: reducedMotion ? 0.05 : 0.28, ease: [0.16, 1, 0.3, 1] }}
                  >
                    {playVideo ? (
                      <video
                        className="codex-stage-video"
                        autoPlay
                        muted
                        loop
                        playsInline
                        preload="metadata"
                        poster={icedCoffee.poster}
                      >
                        <source src={icedCoffee.src} type="video/mp4" />
                      </video>
                    ) : (
                      <img className="codex-stage-video" src={icedCoffee.poster} alt={icedCoffee.title} />
                    )}
                    <div className="codex-stage-overlay-top">
                      <span className="codex-stage-chip is-dark">
                        <Clapperboard size={13} aria-hidden="true" />
                        首帧图生视频 · 商业微距
                      </span>
                      <span className="codex-stage-chip is-glass">Seedance 2.5</span>
                    </div>
                    <div className="codex-stage-overlay-bottom">
                      <strong>{icedCoffee.title}</strong>
                      <span>侧逆光微距环绕 · 气泡慢动作</span>
                    </div>
                  </Motion.div>
                ) : null}

                {activeIndex === 2 ? (
                  <Motion.div
                    key="stage-t2i"
                    className="codex-stage-gallery"
                    initial={reducedMotion ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={reducedMotion ? { opacity: 0 } : { opacity: 0, y: -6 }}
                    transition={{ duration: reducedMotion ? 0.05 : 0.28, ease: [0.16, 1, 0.3, 1] }}
                  >
                    <figure className="codex-gallery-tile is-featured">
                      <img src={atmosphereShot} alt="雨后老街氛围海报" />
                      <figcaption>
                        <ImageIcon size={12} aria-hidden="true" />
                        Seedream 5.5 · 2K
                      </figcaption>
                    </figure>
                    <figure className="codex-gallery-tile">
                      <img src={portraitShot} alt="柔和自然光人像特写" />
                      <figcaption>人像精修 · 4K 放大</figcaption>
                    </figure>
                    <figure className="codex-gallery-tile">
                      <img src={turntableShot} alt="商业产品摄影棚景" />
                      <figcaption>棚拍质感 · 多图连出</figcaption>
                    </figure>
                  </Motion.div>
                ) : null}

                {activeIndex === 3 ? (
                  <Motion.div
                    key="stage-director"
                    className="codex-stage-director"
                    initial={reducedMotion ? false : { opacity: 0, y: 8 }}
                    animate={{ opacity: 1, y: 0 }}
                    exit={reducedMotion ? { opacity: 0 } : { opacity: 0, y: -6 }}
                    transition={{ duration: reducedMotion ? 0.05 : 0.28, ease: [0.16, 1, 0.3, 1] }}
                  >
                    <div className="codex-director-head">
                      <span className="codex-director-badge">
                        <WandSparkles size={14} aria-hidden="true" />
                        AI 导演 · 1M 长上下文编排
                      </span>
                      <span className="codex-director-meta">
                        <Layers size={13} aria-hidden="true" />
                        3 镜头 · 自动审阅重拍
                      </span>
                    </div>
                    <div className="codex-director-shots">
                      {DIRECTOR_SHOTS.map((item) => (
                        <div key={item.shot} className="codex-director-shot-row">
                          <span className="codex-director-shot-num">{item.shot}</span>
                          <div className="codex-director-shot-copy">
                            <strong>{item.desc}</strong>
                            <small>{item.spec}</small>
                          </div>
                          <span className="codex-director-shot-ok">
                            <CheckCircle2 size={13} aria-hidden="true" />
                            {item.status}
                          </span>
                        </div>
                      ))}
                    </div>
                    <div className="codex-director-foot">
                      <Sparkles size={13} aria-hidden="true" />
                      <span>关闭浏览器后后台仍自动跟进全部镜头并汇总交付</span>
                    </div>
                  </Motion.div>
                ) : null}
              </AnimatePresence>
            </div>

            <div className="codex-stage-composer-dock">
              <AuthStudioPreview
                activeIndex={activeIndex}
                onActiveIndexChange={setActiveIndex}
                variant="codex"
              />
            </div>
          </div>
        </div>
      </Motion.div>
    </div>
  );
}
