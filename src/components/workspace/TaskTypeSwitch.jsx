import { useEffect, useRef } from 'react';
import useSlidingIndicator from '../../hooks/useSlidingIndicator';
import { motionReduced } from '../../utils/motionPreference';
import { ComposerImageIcon, ComposerVideoIcon } from '../StudioIcons';

const KINDS = [
  { key: 'video', label: '视频', icon: ComposerVideoIcon },
  { key: 'image', label: '图片', icon: ComposerImageIcon },
];

/**
 * Task type in two steps: 视频 / 图片 first, then the task types of that kind.
 * Arrow keys move through the task tabs, as the tablist role promises. The
 * desktop client lists the tabs in a menu (vertical), where up and down work too.
 */
export default function TaskTypeSwitch({ vertical = false, disabled, isAvailable, lockMessage = () => '', onChange, options, value }) {
  const activeKind = options.find((option) => option.value === value)?.kind || 'video';
  // Returning to a kind restores the task type last used there.
  const lastByKind = useRef({});
  const tabRefs = useRef({});
  const kindRef = useRef(null);
  const tabsRef = useRef(null);
  const visible = options.filter((option) => option.kind === activeKind);
  useSlidingIndicator(kindRef, activeKind);
  useSlidingIndicator(tabsRef, value);

  // On horizontally scrollable phone tab bars, keep the active task pill visible.
  useEffect(() => {
    const activeTab = tabRefs.current[value];
    const container = tabsRef.current;
    if (!activeTab || !container || container.scrollWidth <= container.clientWidth) return;
    activeTab.scrollIntoView({
      inline: 'nearest',
      block: 'nearest',
      behavior: motionReduced() ? 'auto' : 'smooth',
    });
  }, [value, activeKind]);

  function selectKind(kind) {
    if (disabled || kind === activeKind) return;
    lastByKind.current[activeKind] = value;
    const candidates = options.filter((option) => option.kind === kind && isAvailable(option.value));
    const remembered = candidates.find((option) => option.value === lastByKind.current[kind]);
    const next = remembered || candidates[0];
    if (next) onChange(next.value);
  }

  function handleKeyDown(event) {
    const forward = event.key === 'ArrowRight' || (vertical && event.key === 'ArrowDown');
    const back = event.key === 'ArrowLeft' || (vertical && event.key === 'ArrowUp');
    if (!forward && !back && !['Home', 'End'].includes(event.key)) return;
    const enabled = visible.filter((option) => isAvailable(option.value));
    if (disabled || !enabled.length) return;
    event.preventDefault();
    const index = enabled.findIndex((option) => option.value === value);
    const nextIndex = event.key === 'Home' ? 0
      : event.key === 'End' ? enabled.length - 1
        : (index + (forward ? 1 : -1) + enabled.length) % enabled.length;
    const next = enabled[nextIndex];
    onChange(next.value);
    requestAnimationFrame(() => tabRefs.current[next.value]?.focus());
  }

  return (
    <div className="task-switch">
      <div className="task-kind-toggle" role="radiogroup" aria-label="生成类型" ref={kindRef}>
        {KINDS.map(({ key, label, icon: Icon }) => {
          const kindAvailable = options.some((option) => option.kind === key && isAvailable(option.value));
          return (
            <button
              aria-checked={activeKind === key}
              className={activeKind === key ? 'active' : ''}
              data-indicator-active={activeKind === key}
              disabled={disabled || !kindAvailable}
              key={key}
              onClick={() => selectKind(key)}
              role="radio"
              type="button"
            >
              <Icon size={16} />
              {label}
            </button>
          );
        })}
      </div>
      <div className="single-task-tabs" role="tablist" aria-label="选择任务类型" aria-orientation={vertical ? 'vertical' : undefined} onKeyDown={handleKeyDown} ref={tabsRef} key={activeKind}>
        {visible.map((option) => {
          const available = isAvailable(option.value);
          const selected = value === option.value;
          return (
            <button
              aria-selected={selected}
              className={`single-task-tab ${selected ? 'active' : ''}`}
              data-indicator-active={selected}
              disabled={disabled || !available}
              key={option.value}
              onClick={() => onChange(option.value)}
              ref={(node) => { tabRefs.current[option.value] = node; }}
              role="tab"
              tabIndex={selected ? 0 : -1}
              title={lockMessage(option.value) || undefined}
              type="button"
            >
              {option.label}
              {!available ? <small>{lockMessage(option.value) ? '维护中' : '已下架'}</small> : null}
            </button>
          );
        })}
      </div>
    </div>
  );
}
