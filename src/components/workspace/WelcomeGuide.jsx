import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Bot, Crown, Lightbulb, RotateCcw, TrendingUp, X, Zap } from 'lucide-react';
import { findVisibleTarget, placeBubble } from '../../utils/coachMark';
import { motionReduced } from '../../utils/motionPreference';
import '../../styles/welcome-guide.css';

const SPOTLIGHT_PADDING = 6;

// Each step points at a real control. `target` lists selectors in order of
// preference; when none is on screen the bubble is shown centred instead.
const steps = [
  {
    icon: Crown,
    target: ['.single-composer .single-dropdown-control.is-model', '.single-composer'],
    title: '注册即享即梦高级会员特权',
    highlight: '生成视频大幅减少排队等待时间',
    highlightIcon: Zap,
    description: '在这里选择即梦模型，写下提示词，就能开始创作。',
  },
  {
    icon: RotateCcw,
    target: ['.single-submit-button', '.single-composer'],
    title: '审核失败，一键自动重试',
    highlight: '全自动重新提交，大幅增加被卡审核时的成功率',
    highlightIcon: TrendingUp,
    description: '点「生成」提交任务。遇到卡审核导致的失败时，在任务结果里点「自动重试」即可。',
  },
  {
    icon: Bot,
    target: ['.agent-header-button', '.mobile-tabbar .mobile-tab:nth-child(3)'],
    title: '免费使用 AI 导演',
    description: '点这里打开 AI 导演，用对话写脚本、规划分镜。提交图片或视频生成任务时，按页面显示的积分扣费。',
  },
  {
    icon: Lightbulb,
    target: ['.header-panel-toggles .header-toggle[aria-label="找灵感"]'],
    title: '隆重推出「找灵感」',
    description: '在 B 站看到你喜欢的视频，直接把链接粘贴到这里，让 Agent 帮你全自动拆解，仿照原视频做出新点子视频。',
  },
];

function prefersReducedMotion() {
  return motionReduced();
}

// Follows the target and the bubble every frame, so scrolling, panels sliding
// in and window resizes never leave the arrow pointing at empty space.
function useCoachMarkLayout(step, bubbleRef) {
  const [layout, setLayout] = useState(null);

  useEffect(() => {
    const first = findVisibleTarget(step.target);
    if (first) {
      const rect = first.getBoundingClientRect();
      const bottomSafe = window.innerWidth <= 720 ? 104 : 48;
      if (rect.top < 72 || rect.bottom > window.innerHeight - bottomSafe) {
        first.scrollIntoView({ block: 'center', behavior: prefersReducedMotion() ? 'auto' : 'smooth' });
      }
    }
    let frame = 0;
    let previous = '';
    function measure() {
      const element = first?.isConnected ? first : findVisibleTarget(step.target);
      const viewport = { width: window.innerWidth, height: window.innerHeight };
      const rect = element?.getBoundingClientRect();
      const onScreen = rect && rect.width > 0 && rect.bottom > 0 && rect.top < viewport.height;
      const target = onScreen ? { top: rect.top, bottom: rect.bottom, left: rect.left, right: rect.right } : null;
      const bubble = bubbleRef.current;
      const size = { width: bubble?.offsetWidth || 0, height: bubble?.offsetHeight || 0 };
      const next = { ...placeBubble(target, size, viewport), target };
      const key = JSON.stringify(next);
      if (key !== previous) {
        previous = key;
        setLayout(next);
      }
    }
    function tick() {
      measure();
      frame = requestAnimationFrame(tick);
    }
    // Frames are throttled while the tab is in the background, so also place
    // the bubble right away and re-check a few times a second.
    const initial = window.setTimeout(measure, 0);
    const fallback = window.setInterval(measure, 250);
    frame = requestAnimationFrame(tick);
    return () => {
      window.clearTimeout(initial);
      window.clearInterval(fallback);
      cancelAnimationFrame(frame);
    };
  }, [step, bubbleRef]);

  return layout;
}

export default function WelcomeGuide({ onDismiss, onOpenInspiration }) {
  const dialogRef = useRef(null);
  const bubbleRef = useRef(null);
  const descriptionId = useId();
  const [stepIndex, setStepIndex] = useState(0);
  const step = steps[stepIndex];
  const { icon: Icon, title, highlight, highlightIcon: HighlightIcon, description } = step;
  const isLast = stepIndex === steps.length - 1;
  const layout = useCoachMarkLayout(step, bubbleRef);
  const target = layout?.target;

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog.open) dialog.showModal();
  }, []);

  function dismiss() {
    dialogRef.current.close();
    onDismiss();
  }

  function advance() {
    if (isLast) {
      dismiss();
      onOpenInspiration();
    } else {
      setStepIndex(stepIndex + 1);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      className="welcome-guide"
      aria-describedby={descriptionId}
      aria-label="新手引导"
      onCancel={(event) => {
        event.preventDefault();
        dismiss();
      }}
    >
      {target ? (
        <div
          aria-hidden="true"
          className="welcome-guide-spotlight"
          style={{
            top: target.top - SPOTLIGHT_PADDING,
            left: target.left - SPOTLIGHT_PADDING,
            width: target.right - target.left + SPOTLIGHT_PADDING * 2,
            height: target.bottom - target.top + SPOTLIGHT_PADDING * 2,
          }}
        />
      ) : <div aria-hidden="true" className="welcome-guide-dim" />}

      <section
        ref={bubbleRef}
        className="welcome-guide-bubble"
        data-placement={layout?.placement || 'center'}
        style={{
          top: layout?.top ?? 0,
          left: layout?.left ?? 0,
          '--arrow-x': `${layout?.arrowX ?? 0}px`,
          visibility: layout ? 'visible' : 'hidden',
        }}
      >
        {layout?.arrowX != null ? <span aria-hidden="true" className="welcome-guide-arrow" /> : null}
        <div className="welcome-guide-meta">
          <span>第 {stepIndex + 1} 步 / 共 {steps.length} 步</span>
          <div className="welcome-guide-progress" aria-hidden="true">
            {steps.map((item, index) => <i data-reached={index <= stepIndex} key={item.title} />)}
          </div>
          <button aria-label="跳过引导" className="welcome-guide-close" onClick={dismiss} title="跳过引导" type="button">
            <X size={16} aria-hidden="true" />
          </button>
        </div>
        <div className="welcome-guide-step" key={stepIndex} aria-live="polite" aria-atomic="true">
          <h2>
            <span className="welcome-guide-icon"><Icon size={17} aria-hidden="true" /></span>
            {title}
          </h2>
          {highlight ? (
            <p className="welcome-guide-highlight">
              <HighlightIcon size={15} aria-hidden="true" />
              {highlight}
            </p>
          ) : null}
          <p id={descriptionId}>{description}</p>
        </div>
        <footer className="welcome-guide-actions">
          {stepIndex > 0 ? (
            <button type="button" onClick={() => setStepIndex(stepIndex - 1)}>
              <ArrowLeft size={15} aria-hidden="true" />上一步
            </button>
          ) : (
            <button type="button" onClick={dismiss}>跳过</button>
          )}
          {isLast ? <button className="welcome-guide-secondary" type="button" onClick={dismiss}>开始创作</button> : null}
          <button autoFocus className="welcome-guide-primary" type="button" onClick={advance}>
            {isLast ? '打开找灵感' : '下一步'}<ArrowRight size={15} aria-hidden="true" />
          </button>
        </footer>
      </section>
    </dialog>
  );
}
