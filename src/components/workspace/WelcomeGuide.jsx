import { useEffect, useId, useRef, useState } from 'react';
import { ArrowLeft, ArrowRight, Bot, Clapperboard, Coins, Lightbulb, Send, Wallet, X } from 'lucide-react';
import { findVisibleTarget, placeBubble } from '../../utils/coachMark';
import { formatNumber } from '../../utils/formatters';
import { motionReduced } from '../../utils/motionPreference';
import '../../styles/welcome-guide.css';

const SPOTLIGHT_PADDING = 6;

// Each step points at a real control. `target` lists selectors in order of
// preference; when none is on screen the bubble is shown centred instead.
const steps = [
  {
    icon: Clapperboard,
    target: ['.single-composer .single-dropdown-control.is-model', '.single-composer'],
    title: '选模型，写下第一幕',
    highlight: (balance) => `当前余额 ${formatNumber(balance, '0')} 积分`,
    highlightIcon: Wallet,
    description: '先试试文生视频。选好模型，在输入框描述主体、动作和镜头，例如「小船穿过晨雾，镜头缓缓推进」。',
  },
  {
    icon: Send,
    target: ['.single-submit-button', '.single-composer'],
    title: '确认积分，再点生成',
    highlight: (balance, cost) => cost == null ? '生成前请先查看积分报价'
      : `当前设置预计消耗 ${formatNumber(cost)} 积分${cost > balance ? '，余额不足' : ''}`,
    highlightIcon: Coins,
    description: '调整时长或分辨率会影响积分。提交后可查看任务进度，完成后可预览和下载作品。',
  },
  {
    icon: Bot,
    target: ['.agent-header-button', '.mobile-tabbar .mobile-tab:nth-child(3)'],
    title: '让 AI 导演帮你分镜',
    description: '告诉导演想拍什么，或附上参考图。对话可以帮你写脚本、规划镜头，生成图片或视频会消耗积分。',
  },
  {
    icon: Lightbulb,
    target: ['.header-panel-toggles .header-toggle[aria-label="找灵感"]'],
    title: '从参考作品找灵感',
    description: '用视频链接、文件或字幕拆解镜头，选中喜欢的点子后可交给 AI 导演。随时能从头像菜单重看引导。',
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

export default function WelcomeGuide({ creditBalance, estimatedCreditCost, onDismiss, onOpenInspiration }) {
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
              {highlight(creditBalance, estimatedCreditCost)}
            </p>
          ) : null}
          <p id={descriptionId}>{description}</p>
        </div>
        <footer className={`welcome-guide-actions${isLast ? ' is-last' : ''}`}>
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
