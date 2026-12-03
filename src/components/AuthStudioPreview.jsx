import { useEffect, useState } from 'react';
import { ArrowRight, Pause, Play, WandSparkles } from 'lucide-react';
import { motionReduced, subscribeMotion } from '../utils/motionPreference';

const examples = [
  {
    title: '文生视频',
    prompt: '一辆复古电车驶过雨后的街道，镜头贴着路面缓缓推进。',
    settings: ['Seedance 2.0', '16:9', '720p'],
  },
  {
    title: '图生视频',
    prompt: '让参考图里的海浪轻轻拍岸，镜头从近景拉远。',
    settings: ['Seedance 2.0', '9:16', '720p'],
  },
  {
    title: '文生图',
    prompt: '设计一张雨后城市的电影海报，冷蓝街景映着暖橙路灯。',
    settings: ['Seedream 5.5', '3:4', '2K'],
  },
  {
    title: 'AI 导演',
    prompt: '把这段故事拆成三个镜头，为每个镜头设计光线和运镜。',
    settings: ['分镜脚本', '镜头语言'],
  },
];

const ROTATION_MS = 7000;
const CHARACTER_MS = 55;
const WIDE_QUERY = '(min-width: 681px)';

function PreviewPrompt({ text, animate }) {
  const [length, setLength] = useState(0);
  const typing = animate && length < text.length;

  useEffect(() => {
    if (!typing) return undefined;
    const timer = window.setTimeout(() => setLength(length + 1), CHARACTER_MS);
    return () => window.clearTimeout(timer);
  }, [length, typing]);

  return (
    <p className="auth-preview-prompt">
      <span className="auth-preview-prompt-full">{text}</span>
      <span aria-hidden="true">
        {animate ? text.slice(0, length) : text}
        {animate && <i className={`auth-preview-caret${typing ? ' is-typing' : ''}`} />}
      </span>
    </p>
  );
}

export default function AuthStudioPreview({
  activeIndex,
  onActiveIndexChange,
  variant = 'default',
}) {
  const [internalIndex, setInternalIndex] = useState(0);
  const isControlled = typeof activeIndex === 'number';
  const index = isControlled ? activeIndex : internalIndex;
  const setIndex = (next) => {
    const resolved = typeof next === 'function' ? next(index) : next;
    const bounded = ((resolved % examples.length) + examples.length) % examples.length;
    if (!isControlled) setInternalIndex(bounded);
    onActiveIndexChange?.(bounded);
  };

  const [autoPlay, setAutoPlay] = useState(true);
  const [hovered, setHovered] = useState(false);
  const [focused, setFocused] = useState(false);
  const [animate, setAnimate] = useState(() => !document.hidden && !motionReduced() && window.matchMedia(WIDE_QUERY).matches);
  const example = examples[index] || examples[0];
  const rotating = animate && autoPlay && !hovered && !focused;

  useEffect(() => {
    const wide = window.matchMedia(WIDE_QUERY);
    const update = () => setAnimate(!document.hidden && !motionReduced() && wide.matches);
    wide.addEventListener('change', update);
    const unsubscribe = subscribeMotion(update);
    document.addEventListener('visibilitychange', update);
    return () => {
      wide.removeEventListener('change', update);
      unsubscribe();
      document.removeEventListener('visibilitychange', update);
    };
  }, []);

  useEffect(() => {
    if (!rotating) return undefined;
    const timer = window.setTimeout(() => {
      const next = (index + 1) % examples.length;
      if (!isControlled) setInternalIndex(next);
      onActiveIndexChange?.(next);
    }, ROTATION_MS);
    return () => window.clearTimeout(timer);
  }, [index, rotating, isControlled, onActiveIndexChange]);

  return (
    <section
      className={`auth-studio-preview${variant === 'codex' ? ' is-codex-dock' : ''}`}
      aria-label="创作演示"
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
      onFocus={() => setFocused(true)}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setFocused(false);
      }}
    >
      <div className="auth-preview-tabs">
        {examples.map(({ title }, exampleIndex) => (
          <button
            key={title}
            type="button"
            aria-pressed={exampleIndex === index}
            onClick={() => setIndex(exampleIndex)}
          >
            {title}
          </button>
        ))}
      </div>
      <div className="auth-preview-page">
        <div className="auth-preview-composer" key={example.title}>
          <WandSparkles size={19} aria-hidden="true" />
          <PreviewPrompt text={example.prompt} animate={animate} />
          <div className="auth-preview-settings">
            {example.settings.map((value) => <span key={value}>{value}</span>)}
          </div>
        </div>
        <button
          className="auth-preview-next"
          type="button"
          aria-label="下一页创作演示"
          onClick={() => setIndex((current) => (current + 1) % examples.length)}
        >
          <ArrowRight size={17} aria-hidden="true" />
        </button>
      </div>
      <div className="auth-preview-caption">
        <span className="auth-preview-dots" aria-hidden="true">
          {examples.map(({ title }, exampleIndex) => (
            <span key={title} className={exampleIndex === index ? 'is-current' : undefined} />
          ))}
        </span>
        <small>你的下一部作品，从这里开始</small>
        <button
          className="auth-preview-rotation"
          type="button"
          aria-label={autoPlay ? '暂停自动翻页' : '继续自动翻页'}
          onClick={() => setAutoPlay((current) => !current)}
        >
          {autoPlay ? <Pause size={13} aria-hidden="true" /> : <Play size={13} aria-hidden="true" />}
        </button>
      </div>
    </section>
  );
}
