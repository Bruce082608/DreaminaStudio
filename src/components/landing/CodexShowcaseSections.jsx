import { useCallback, useState } from 'react';
import { motion as Motion } from 'motion/react';
import {
  ArrowRight,
  Check,
  CheckCircle2,
  Clapperboard,
  Cloud,
  Download,
  Film,
  FolderDown,
  Globe,
  Layers,
  Monitor,
  QrCode,
  RefreshCw,
  ShieldCheck,
  Smartphone,
  Sparkles,
  WandSparkles,
  Zap,
} from 'lucide-react';
import { providerLogos } from '../workspace/providerLogos';
import { AppleBrandIcon } from '../StudioIcons';
import atmosphereShot from '../../assets/shot-templates/atmosphere.webp';
import portraitShot from '../../assets/shot-templates/portrait.webp';
import productShot from '../../assets/shot-templates/product.webp';
import turntableShot from '../../assets/shot-templates/turntable.webp';

const ENGINE_MARQUEE_ITEMS = [
  { name: '即梦 Seedance 2.5', sub: '4K · 30s 旗舰视频', logo: providerLogos.jimeng },
  { name: 'Seedream 5.5', sub: '高审美图像生成', logo: providerLogos.jimeng },
  { name: 'MiniMax H3', sub: '极速按条视频通道', logo: providerLogos.minimax },
  { name: '火山方舟 Seedance', sub: '企业级高并发算力', logo: providerLogos.ark },
  { name: 'ComfyUI Wan 2.2', sub: '私有节点无缝扩展', logo: providerLogos.comfyui },
  { name: 'AI 导演 Agent', sub: '1M 上下文全案编排', icon: WandSparkles },
  { name: '全能多模态参考', sub: '30 图 · 10 视频 · 10 音频', icon: Layers },
  { name: '4K 影院级超分', sub: '样片直转 1080p 正片', icon: Sparkles },
];

const FEATURE_ROWS = [
  {
    id: 'director',
    eyebrow: '找灵感 + AI 导演',
    title: '从参考拆解到成片交付，交由 AI 导演全程跟进',
    description:
      '贴入 B 站或抖音参考视频即可拆解剧情时间轴与新剧场点子；一键转交 AI 导演，自动规划多镜头分镜、补齐角色参考图并在画面审阅后自动重拍，关掉网页也在后台持续完成。',
    bullets: ['1M 超长上下文记忆完整世界观与画风', '单镜画面自动审阅，发现瑕疵自动重拍', '方案卡随时编辑分镜与报价，确认后再执行'],
    reverse: false,
  },
  {
    id: 'multimodal',
    eyebrow: '8 大官方创作能力',
    title: '一站调度全系视听模型，支持全能多模态参考',
    description:
      '全面覆盖文生视频、图生视频、首尾帧、全能参考、智能多帧、文生图、图生图与 4K/8K 超分。即梦新版通道、MiniMax H3 与火山方舟各自独立排队，互不阻塞。',
    bullets: ['Seedance 2.5 支持最多 30 图 + 10 视频 + 10 音频参考', '样片先看构图，7 天内一键升级 1080p 正片', '任意成品视频支持 720p / 1080p / 2K / 4K 超分'],
    reverse: true,
  },
  {
    id: 'reliability',
    eyebrow: '高可用调度与透明计费',
    title: '多账号智能并发与实测进度，失败 100% 自动退积分',
    description:
      'VIP 与图片任务独立并发直通，无需等待普通队列；按实测耗时曲线实时推进生成进度，提交前明码估价，只要结果未成功交付即自动全额原路退回积分。',
    bullets: ['提交前精确预览每条任务所需积分', '自动容错重试与多账号健康调度', '历史作品按文件夹归档，一键打包下载'],
    reverse: false,
  },
];

function SpotlightSurface({ className = '', children }) {
  const handleMove = useCallback((event) => {
    if (document.documentElement.dataset.motion === 'reduce') return;
    const rect = event.currentTarget.getBoundingClientRect();
    event.currentTarget.style.setProperty('--mx', `${event.clientX - rect.left}px`);
    event.currentTarget.style.setProperty('--my', `${event.clientY - rect.top}px`);
  }, []);

  return (
    <div className={`codex-spotlight-card ${className}`} onPointerMove={handleMove}>
      {children}
    </div>
  );
}

export function EngineMarqueeStrip() {
  return (
    <div className="codex-marquee-wrap" aria-label="集成模型与创作能力">
      <div className="codex-marquee-viewport">
        <div className="codex-marquee-track">
          {[0, 1].map((loopIdx) => (
            <div className="codex-marquee-group" key={loopIdx} aria-hidden={loopIdx === 1}>
              {ENGINE_MARQUEE_ITEMS.map((item) => {
                const Icon = item.icon;
                return (
                  <div className="codex-marquee-pill" key={`${loopIdx}-${item.name}`}>
                    {item.logo ? (
                      <img src={item.logo} alt="" width="20" height="20" className="codex-marquee-logo" />
                    ) : Icon ? (
                      <Icon size={18} className="codex-marquee-icon" aria-hidden="true" />
                    ) : null}
                    <span className="codex-marquee-copy">
                      <strong>{item.name}</strong>
                      <small>{item.sub}</small>
                    </span>
                  </div>
                );
              })}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function FeatureMockup({ id, reducedMotion }) {
  const floatAnim = reducedMotion
    ? undefined
    : {
      y: [0, -6, 0],
      transition: { duration: 5.4, repeat: Infinity, ease: 'easeInOut' },
    };

  if (id === 'director') {
    return (
      <div className="codex-feature-canvas is-lavender">
        <div className="codex-mock-sheet">
          <div className="codex-mock-sheet-head">
            <span className="codex-mock-chip"><WandSparkles size={13} aria-hidden="true" />AI 导演方案卡</span>
            <span className="codex-mock-muted">已执行 1 分 42 秒</span>
          </div>
          <div className="codex-mock-prompt-bubble">
            拆解参考短片节奏，保留原场景氛围，改为三段式电影推镜并输出 1080p 成片
          </div>
          <div className="codex-mock-log">
            <p>已提取 6 个关键时间轴与角色参考图，分镜 01—03 已分配至 Seedance 2.5 并发通道。</p>
            <p>镜头 02 画面审阅通过：人物一致性与光影过渡自然，正在自动合成交付列表。</p>
          </div>
        </div>

        <Motion.div className="codex-mock-floating-popover" animate={floatAnim}>
          <div className="codex-mock-pop-head">
            <span className="codex-mock-pop-icon"><Clapperboard size={14} aria-hidden="true" /></span>
            <div>
              <strong>3 个分镜已交付</strong>
              <span className="codex-mock-diff">
                <em className="is-good">+3 镜头通过</em>
                <em className="is-accent">1080p HD</em>
              </span>
            </div>
            <span className="codex-mock-pill-btn">审阅</span>
          </div>
          <div className="codex-mock-pop-rows">
            <div><span>shot_01_morning_bridge.mp4</span><em>5.0s</em></div>
            <div><span>shot_02_boat_ripple.mp4</span><em>5.0s</em></div>
            <div><span>shot_03_golden_closeup.mp4</span><em>5.0s</em></div>
          </div>
        </Motion.div>
      </div>
    );
  }

  if (id === 'multimodal') {
    return (
      <div className="codex-feature-canvas is-cobalt">
        <div className="codex-mock-collage">
          <div className="codex-mock-collage-main">
            <img src="/samples/water-town.jpg" alt="江南水乡样片画面" />
            <span className="codex-mock-media-tag">Seedance 2.5 · 全能参考</span>
          </div>
          <div className="codex-mock-ref-strip">
            <img src={atmosphereShot} alt="氛围参考图" />
            <img src={portraitShot} alt="角色参考图" />
            <img src={productShot} alt="质感参考图" />
            <img src={turntableShot} alt="构图参考图" />
          </div>
        </div>

        <Motion.div className="codex-mock-floating-models" animate={floatAnim}>
          <div className="codex-mock-model-item is-selected">
            <img src={providerLogos.jimeng} alt="" width="16" height="16" />
            <span>Seedance 2.5 · 新版</span>
            <b>4K · 30s</b>
          </div>
          <div className="codex-mock-model-item">
            <img src={providerLogos.minimax} alt="" width="16" height="16" />
            <span>MiniMax H3 · 极速</span>
            <b>2K · 按条</b>
          </div>
          <div className="codex-mock-model-item">
            <img src={providerLogos.ark} alt="" width="16" height="16" />
            <span>火山方舟 · Seedance</span>
            <b>高并发</b>
          </div>
        </Motion.div>
      </div>
    );
  }

  return (
    <div className="codex-feature-canvas is-indigo">
      <div className="codex-mock-queue">
        <div className="codex-mock-queue-title">
          <strong>并行生成任务</strong>
          <span>VIP 通道 · 零阻塞</span>
        </div>
        <div className="codex-mock-progress-row">
          <div className="codex-mock-progress-meta">
            <span>江南水乡 · 1080p 推镜</span>
            <em>92%</em>
          </div>
          <div className="codex-mock-bar"><span style={{ width: '92%' }} /></div>
        </div>
        <div className="codex-mock-progress-row">
          <div className="codex-mock-progress-meta">
            <span>Seedream 5.5 · 电影海报 2K</span>
            <em className="is-done">已交付</em>
          </div>
          <div className="codex-mock-bar is-done"><span style={{ width: '100%' }} /></div>
        </div>
        <div className="codex-mock-progress-row">
          <div className="codex-mock-progress-meta">
            <span>4K 影院级视频超分</span>
            <em>68%</em>
          </div>
          <div className="codex-mock-bar"><span style={{ width: '68%' }} /></div>
        </div>
      </div>

      <Motion.div className="codex-mock-refund-badge" animate={floatAnim}>
        <ShieldCheck size={18} aria-hidden="true" />
        <div>
          <strong>自动退款保障已生效</strong>
          <span>未成功交付的任务 100% 原路退回积分</span>
        </div>
      </Motion.div>
    </div>
  );
}

function DesktopDeviceMockup({ reducedMotion, platform = 'windows' }) {
  const isMac = platform === 'macos';
  return (
    <div className="codex-app-spotlight-visual" aria-hidden="true">
      <div className="codex-phone-aura" />
      <Motion.div
        className="codex-desktop-device"
        animate={reducedMotion ? undefined : { y: [0, -7, 0] }}
        transition={reducedMotion ? undefined : { duration: 6.2, repeat: Infinity, ease: 'easeInOut' }}
      >
        <div className="codex-desktop-device-bar">
          <span className="codex-desktop-dots"><i /><i /><i /></span>
          <strong>{isMac ? 'Dreamina Studio for Mac' : 'Dreamina Studio / 创作工作台'}</strong>
          <span className="codex-desktop-ready"><i />就绪</span>
        </div>
        <div className="codex-desktop-device-body">
          <div className="codex-desktop-mini-side">
            <span className="is-title">工作空间</span>
            <div className="is-item is-active">雨后老街与人像</div>
            <div className="is-item">江南水乡 · 1080p</div>
            <div className="is-item">冰美式 · 微距广告</div>
            <span className="is-sub">项目文件夹</span>
            <div className="is-folder">官方精选样片</div>
            <div className="is-folder">AI 导演分镜集</div>
          </div>
          <div className="codex-desktop-mini-stage">
            <div className="codex-desktop-mini-gallery">
              <img src={atmosphereShot} alt="" />
              <img src={portraitShot} alt="" />
              <img src={turntableShot} alt="" />
            </div>
            <div className="codex-desktop-mini-pills">
              <span>文生视频</span>
              <span>图生视频</span>
              <span className="is-dark">文生图</span>
              <span>AI 导演</span>
            </div>
            <div className="codex-desktop-mini-composer">
              <small>设计一张雨后城市的电影海报…</small>
              <div className="codex-desktop-mini-foot">
                <span>Seedream 5.5 · 3:4 · 2K</span>
                <b>→</b>
              </div>
            </div>
          </div>
        </div>
      </Motion.div>
    </div>
  );
}

export default function CodexShowcaseSections({
  appRelease,
  desktopRelease,
  macosRelease,
  defaultPlatform = 'windows',
  onOpenDownloadModal,
  onScrollToLogin,
  reducedMotion = false,
}) {
  const [spotlightPlatform, setSpotlightPlatform] = useState(defaultPlatform);
  const { available, versionLabel, sizeLabel, canPwaInstall, triggerApkDownload, triggerPwaInstall } = appRelease;
  const winAvailable = Boolean(desktopRelease?.available);
  const winVersionLabel = desktopRelease?.versionLabel || '';
  const winSizeLabel = desktopRelease?.sizeLabel || '';
  const macAvailable = Boolean(macosRelease?.available);
  const macVersionLabel = macosRelease?.versionLabel || '';
  const macSizeLabel = macosRelease?.sizeLabel || '';

  function handleWindowsPrimaryAction() {
    if (winAvailable) {
      desktopRelease.triggerDownload();
    }
    onOpenDownloadModal('windows');
  }

  function handleMacosPrimaryAction() {
    if (macAvailable) {
      macosRelease.triggerDownload();
    }
    onOpenDownloadModal('macos');
  }

  function handleAppPrimaryAction() {
    if (available) {
      triggerApkDownload();
    }
    onOpenDownloadModal('android');
  }

  function handleWebOrPwaAction() {
    if (canPwaInstall) {
      void triggerPwaInstall();
    } else {
      onScrollToLogin?.();
    }
  }

  const surfaces = [
    {
      id: 'windows',
      icon: Monitor,
      title: 'Windows 桌面版',
      meta: winVersionLabel ? `${winVersionLabel} · EXE` : 'Win x64',
      text: '极简无边框 PC 工作台，单文件免安装秒启，硬件加速播放 4K 成片并直存本地。',
      action: '下载 Windows 版',
      onClick: handleWindowsPrimaryAction,
    },
    {
      id: 'macos',
      icon: AppleBrandIcon,
      title: 'macOS 桌面版',
      meta: macVersionLabel ? `${macVersionLabel} · DMG` : 'Apple Silicon & Intel',
      text: '原生 macOS 通用应用，适配 M 系列芯片与 Intel Mac，支持 Finder 直存与静默热更。',
      action: '下载 macOS 版',
      onClick: handleMacosPrimaryAction,
    },
    {
      id: 'android',
      icon: Smartphone,
      title: 'Android 客户端',
      meta: appRelease.release?.versionName ? `v${appRelease.release.versionName}` : 'APK',
      text: '原生外壳、震动反馈与静默热更新，随时提交任务、下载成片。',
      action: '下载 Android 版',
      onClick: handleAppPrimaryAction,
    },
    {
      id: 'web',
      icon: Globe,
      title: '网页版 & PWA',
      meta: '全平台 / iOS',
      text: '免安装打开浏览器即用，iPhone / iPad Safari 与桌面 Chrome 均可添加到主屏幕独立运行。',
      action: canPwaInstall ? '一键安装 PWA' : '登录网页版',
      onClick: handleWebOrPwaAction,
    },
  ];

  return (
    <>
      <section className="codex-section codex-features-section" id="codex-features">
        <Motion.div
          className="codex-section-head"
          initial={reducedMotion ? false : { opacity: 0, y: 16 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.1 }}
          transition={{ duration: reducedMotion ? 0.05 : 0.44, ease: [0.16, 1, 0.3, 1] }}
        >
          <span className="codex-section-kicker">核心能力</span>
          <h2>用智能体与多模型，重塑视听创作方式</h2>
          <p>把繁琐的切平台、等排队与反复试错，收拢进一座响应迅速、透明可控的创作工作台。</p>
        </Motion.div>

        <div className="codex-zigzag-stack">
          {FEATURE_ROWS.map((row, index) => (
            <Motion.article
              key={row.id}
              className={`codex-zigzag-row${row.reverse ? ' is-reverse' : ''}`}
              initial={reducedMotion ? false : { opacity: 0, y: 20 }}
              whileInView={{ opacity: 1, y: 0 }}
              viewport={{ once: true, amount: 0.08 }}
              transition={{ duration: reducedMotion ? 0.05 : 0.48, ease: [0.16, 1, 0.3, 1] }}
            >
              <div className="codex-zigzag-copy">
                <span className="codex-eyebrow-tag">
                  <em>{String(index + 1).padStart(2, '0')}</em>
                  {row.eyebrow}
                </span>
                <h3>{row.title}</h3>
                <p>{row.description}</p>
                <ul className="codex-bullet-list">
                  {row.bullets.map((bullet) => (
                    <li key={bullet}>
                      <Check size={15} aria-hidden="true" />
                      <span>{bullet}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <div className="codex-zigzag-visual">
                <FeatureMockup id={row.id} reducedMotion={reducedMotion} />
              </div>
            </Motion.article>
          ))}
        </div>
      </section>

      <section className="codex-section codex-app-section" id="codex-download">
        <Motion.div
          className="codex-section-head"
          initial={reducedMotion ? false : { opacity: 0, y: 16 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.1 }}
          transition={{ duration: reducedMotion ? 0.05 : 0.44, ease: [0.16, 1, 0.3, 1] }}
        >
          <span className="codex-section-kicker">多端同步</span>
          <h2>桌面端、手机端与网页，全平台无缝创作</h2>
          <p>下载 Dreamina Studio 官方客户端，跨设备同步草稿、AI 导演对话与全部成片作品。</p>
          <div className="codex-platform-switch" role="tablist" aria-label="客户端平台切换">
            <button
              type="button"
              role="tab"
              aria-selected={spotlightPlatform === 'windows'}
              className={`codex-platform-switch-btn${spotlightPlatform === 'windows' ? ' is-active' : ''}`}
              onClick={() => setSpotlightPlatform('windows')}
            >
              <Monitor size={14} aria-hidden="true" />
              <span>Windows 桌面版 (.exe)</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={spotlightPlatform === 'macos'}
              className={`codex-platform-switch-btn${spotlightPlatform === 'macos' ? ' is-active' : ''}`}
              onClick={() => setSpotlightPlatform('macos')}
            >
              <AppleBrandIcon size={14} />
              <span>macOS 桌面版 (.dmg)</span>
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={spotlightPlatform === 'android'}
              className={`codex-platform-switch-btn${spotlightPlatform === 'android' ? ' is-active' : ''}`}
              onClick={() => setSpotlightPlatform('android')}
            >
              <Smartphone size={14} aria-hidden="true" />
              <span>Android 客户端 (.apk)</span>
            </button>
          </div>
        </Motion.div>

        <Motion.div
          className="codex-app-spotlight"
          initial={reducedMotion ? false : { opacity: 0, y: 18 }}
          whileInView={{ opacity: 1, y: 0 }}
          viewport={{ once: true, amount: 0.08 }}
          transition={{ duration: reducedMotion ? 0.05 : 0.48, ease: [0.16, 1, 0.3, 1] }}
        >
          {spotlightPlatform === 'windows' ? (
            <>
              <div className="codex-app-spotlight-copy">
                <span className="codex-app-kicker">
                  <Monitor size={14} aria-hidden="true" />
                  Dreamina Studio for Windows
                  {winVersionLabel ? <em className="codex-app-ver-pill">{winVersionLabel}</em> : null}
                </span>
                <h3>极简优雅的桌面原生创作工作台</h3>
                <p>
                  基于首页工作台美学打造的无边框桌面应用：左侧任务与项目文件夹一目了然，右侧沉浸预览 4K / H.264 成片与底部创作栏；单文件绿色 .exe 秒启免安装，出片自动托盘提醒并支持一键保存定位到本地目录。
                </p>
                <div className="codex-app-highlights">
                  <span><Zap size={15} aria-hidden="true" />单文件 .exe 免安装秒启</span>
                  <span><FolderDown size={15} aria-hidden="true" />原画直存本地文件夹</span>
                  <span><Cloud size={15} aria-hidden="true" />全端云同步 · 托盘提醒</span>
                </div>
                <div className="codex-app-cta-row">
                  <button
                    type="button"
                    className="codex-pill-primary codex-pill-shimmer is-large"
                    onClick={handleWindowsPrimaryAction}
                  >
                    <Download size={18} aria-hidden="true" />
                    <span>
                      {winAvailable
                        ? `立即下载 Windows 版${winVersionLabel ? ` ${winVersionLabel}` : ''}`
                        : '获取 Windows 桌面版'}
                    </span>
                    {winSizeLabel ? <small className="codex-pill-meta">{winSizeLabel}</small> : null}
                  </button>
                  <button
                    type="button"
                    className="codex-pill-secondary is-large"
                    onClick={() => onOpenDownloadModal('macos')}
                  >
                    <AppleBrandIcon size={17} />
                    <span>查看 macOS 版</span>
                  </button>
                </div>
              </div>

              <DesktopDeviceMockup reducedMotion={reducedMotion} platform="windows" />
            </>
          ) : spotlightPlatform === 'macos' ? (
            <>
              <div className="codex-app-spotlight-copy">
                <span className="codex-app-kicker">
                  <AppleBrandIcon size={14} />
                  Dreamina Studio for macOS
                  {macVersionLabel ? <em className="codex-app-ver-pill">{macVersionLabel}</em> : null}
                </span>
                <h3>为 Mac 打造的原生通用创作工作台</h3>
                <p>
                  基于 macOS 原生 AppKit 与 WKWebView 引擎构建的 Universal 通用版：原生适配 Apple Silicon (M1–M4) 与 Intel 处理器，支持明暗系统外观联动、Finder 一键定位保存成片、应用内静默热更新以及全端作品云同步。
                </p>
                <div className="codex-app-highlights">
                  <span><Zap size={15} aria-hidden="true" />Apple Silicon &amp; Intel 通用版</span>
                  <span><FolderDown size={15} aria-hidden="true" />Finder 直存原画到本地</span>
                  <span><RefreshCw size={15} aria-hidden="true" />支持应用内静默热更新</span>
                </div>
                <div className="codex-app-cta-row">
                  <button
                    type="button"
                    className="codex-pill-primary codex-pill-shimmer is-large"
                    onClick={handleMacosPrimaryAction}
                  >
                    <Download size={18} aria-hidden="true" />
                    <span>
                      {macAvailable
                        ? `立即下载 macOS 版${macVersionLabel ? ` ${macVersionLabel}` : ''}`
                        : '获取 macOS 桌面版'}
                    </span>
                    {macSizeLabel ? <small className="codex-pill-meta">{macSizeLabel}</small> : null}
                  </button>
                  <button
                    type="button"
                    className="codex-pill-secondary is-large"
                    onClick={() => onOpenDownloadModal('windows')}
                  >
                    <Monitor size={17} aria-hidden="true" />
                    <span>查看 Windows 版</span>
                  </button>
                </div>
              </div>

              <DesktopDeviceMockup reducedMotion={reducedMotion} platform="macos" />
            </>
          ) : (
            <>
              <div className="codex-app-spotlight-copy">
                <span className="codex-app-kicker">
                  <Smartphone size={14} aria-hidden="true" />
                  Dreamina Studio for Android
                  {versionLabel ? <em className="codex-app-ver-pill">{versionLabel}</em> : null}
                </span>
                <h3>把完整 AI 导演工作台，装进口袋</h3>
                <p>
                  针对移动触控全面重塑的原生客户端：全屏沉浸预览、实时进度推送、一键保存到相册，并内置静默热更新能力——安装一次即可自动跟进最新功能。
                </p>
                <div className="codex-app-highlights">
                  <span><Zap size={15} aria-hidden="true" />原生流畅手感</span>
                  <span><RefreshCw size={15} aria-hidden="true" />应用内静默热更</span>
                  <span><Cloud size={15} aria-hidden="true" />全端作品云同步</span>
                </div>
                <div className="codex-app-cta-row">
                  <button
                    type="button"
                    className="codex-pill-primary codex-pill-shimmer is-large"
                    onClick={handleAppPrimaryAction}
                  >
                    <Download size={18} aria-hidden="true" />
                    <span>
                      {available
                        ? `立即下载 Android App${versionLabel ? ` ${versionLabel}` : ''}`
                        : '下载 Android App'}
                    </span>
                    {sizeLabel ? <small className="codex-pill-meta">{sizeLabel}</small> : null}
                  </button>
                  <button
                    type="button"
                    className="codex-pill-secondary is-large"
                    onClick={() => onOpenDownloadModal('android')}
                  >
                    <QrCode size={17} aria-hidden="true" />
                    <span>扫码下载 / iOS 指引</span>
                  </button>
                </div>
              </div>

              <div className="codex-app-spotlight-visual" aria-hidden="true">
                <div className="codex-phone-aura" />
                <Motion.div
                  className="codex-phone-device"
                  animate={reducedMotion ? undefined : { y: [0, -8, 0] }}
                  transition={reducedMotion ? undefined : { duration: 6, repeat: Infinity, ease: 'easeInOut' }}
                >
                  <div className="codex-phone-notch" />
                  <div className="codex-phone-screen">
                    <div className="codex-phone-topbar">
                      <img src="/dreamina-logo-192.png" alt="" width="20" height="20" />
                      <strong>Dreamina Studio</strong>
                      <span className="codex-phone-credit">1,280 积分</span>
                    </div>
                    <div className="codex-phone-preview">
                      <img src="/samples/water-town.jpg" alt="" />
                      <span className="codex-phone-preview-badge">
                        <Film size={11} /> Seedance 2.5 · 1080p
                      </span>
                    </div>
                    <div className="codex-phone-task-card">
                      <div className="codex-phone-task-head">
                        <strong>江南水乡 · 晨雾推镜</strong>
                        <span>94%</span>
                      </div>
                      <div className="codex-phone-progress"><span style={{ width: '94%' }} /></div>
                      <small>预计 12 秒后交付 · 自动同步云端</small>
                    </div>
                    <div className="codex-phone-ota-toast">
                      <CheckCircle2 size={14} />
                      <span>热更新已就绪 · 无需重新安装</span>
                    </div>
                  </div>
                </Motion.div>
              </div>
            </>
          )}
        </Motion.div>

        <div className="codex-surfaces-grid">
          {surfaces.map((surface) => {
            const Icon = surface.icon;
            return (
              <SpotlightSurface key={surface.id} className="codex-surface-card">
                <div className="codex-surface-head">
                  <span className="codex-surface-icon"><Icon size={19} aria-hidden="true" /></span>
                  <span className="codex-surface-meta">{surface.meta}</span>
                </div>
                <h3>{surface.title}</h3>
                <p>{surface.text}</p>
                <button type="button" className="codex-text-link" onClick={surface.onClick}>
                  <span>{surface.action}</span>
                  <ArrowRight size={15} aria-hidden="true" />
                </button>
              </SpotlightSurface>
            );
          })}
        </div>
      </section>
    </>
  );
}
