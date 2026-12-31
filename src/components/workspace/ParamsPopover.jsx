import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import { formatNumber } from '../../utils/formatters';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';
import { ratioBox } from '../../utils/ratioBox';
import usePresence from '../../hooks/usePresence';
import { ComposerParamsIcon } from './ComposerIcons';

/**
 * One toolbar button for every output parameter (画幅 / 分辨率 / 时长 / 张数 /
 * 自定义尺寸). The button shows the current values; the panel edits them.
 * Each section is optional: pass null to leave it out for the current task.
 */
export default function ParamsPopover({ count, customSize, direction, disabled, duration, ratio, resolution }) {
  const [isOpen, setIsOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const panelId = useId();
  const panelRef = useRef(null);
  const panel = usePresence(isOpen, panelRef);

  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!rootRef.current?.contains(event.target)) setIsOpen(false);
    };
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return;
      setIsOpen(false);
      triggerRef.current?.focus();
    };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [isOpen]);

  const customActive = Boolean(customSize?.enabled);

  useLayoutEffect(() => {
    if (!isOpen) return undefined;
    const panelEl = panelRef.current;
    const trigger = triggerRef.current;
    if (!panelEl || !trigger) return undefined;
    const placePanel = (event) => {
      placePopoverWithinViewport(panelEl, trigger, {
        align: 'start',
        direction,
        reveal: event?.type !== 'scroll',
        scrollSelector: '.single-params-body',
      });
    };
    placePanel();
    window.addEventListener('resize', placePanel);
    window.addEventListener('scroll', placePanel, { passive: true });
    return () => {
      window.removeEventListener('resize', placePanel);
      window.removeEventListener('scroll', placePanel);
    };
  }, [isOpen, customActive, direction]);

  const summary = [
    customActive
      ? (customSize.width && customSize.height ? `${customSize.width}×${customSize.height}` : '自定义尺寸')
      : ratio?.value,
    resolution?.value,
    duration ? `${duration.value} 秒` : null,
    count && count.value > 1 ? `${count.value} 张` : null,
  ].filter(Boolean);
  if (!summary.length) return null;
  const durationProgress = duration && duration.max > duration.min
    ? ((duration.value - duration.min) / (duration.max - duration.min)) * 100
    : 100;

  return (
    <div className={`single-toolbar-control single-params-control ${isOpen ? 'is-open' : ''}`} ref={rootRef}>
      <button
        aria-controls={panelId}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={`生成参数：${summary.join('，')}`}
        className="single-dropdown-trigger"
        disabled={disabled}
        onClick={() => setIsOpen((open) => !open)}
        ref={triggerRef}
        title={`生成参数：${summary.join(' · ')}`}
        type="button"
      >
        <ComposerParamsIcon className="single-dropdown-trigger-icon" size={18} />
        <strong>{summary.join(' · ')}</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>

      {panel.rendered ? <div aria-hidden="true" className="single-dropdown-sheet-backdrop" data-state={panel.state} onClick={() => setIsOpen(false)} /> : null}
      {panel.rendered ? (
        <div aria-label="生成参数" className="single-dropdown-menu single-params-panel align-start" data-state={panel.state}
          id={panelId} inert={panel.closing} ref={panelRef} role="dialog">
          <div className="single-dropdown-sheet-title" aria-hidden="true">生成参数</div>
          <div className="single-params-body">
            {ratio ? (
              <section className="single-params-section">
                <header>
                  <h3>画幅</h3>
                  {customSize ? (
                    <button
                      aria-pressed={customActive}
                      className={`single-params-link ${customActive ? 'active' : ''}`}
                      onClick={() => customSize.onToggle(!customActive)}
                      type="button"
                    >
                      {customActive ? '改用预设画幅' : '自定义宽高'}
                    </button>
                  ) : null}
                </header>
                {customActive ? (
                  <div className="single-params-size">
                    <label>
                      <span>宽</span>
                      <input
                        aria-label="自定义宽度（像素）"
                        inputMode="numeric"
                        max={customSize.limits?.maxSide}
                        min={customSize.limits?.minSide}
                        onChange={(event) => customSize.onWidth(event.target.value)}
                        placeholder="宽度"
                        type="number"
                        value={customSize.width}
                      />
                    </label>
                    <i aria-hidden="true">×</i>
                    <label>
                      <span>高</span>
                      <input
                        aria-label="自定义高度（像素）"
                        inputMode="numeric"
                        max={customSize.limits?.maxSide}
                        min={customSize.limits?.minSide}
                        onChange={(event) => customSize.onHeight(event.target.value)}
                        placeholder="高度"
                        type="number"
                        value={customSize.height}
                      />
                    </label>
                    {customSize.limits ? (
                      <small>
                        {resolution?.value} 下每边 {customSize.limits.minSide}–{customSize.limits.maxSide} 像素，
                        总像素不超过 {formatNumber(customSize.limits.maxPixels)}
                      </small>
                    ) : null}
                  </div>
                ) : (
                  // Rows stay even: up to five tiles share one row, more split into two balanced rows (no lone tile).
                  <div
                    className="single-params-ratios"
                    role="radiogroup"
                    aria-label="画幅"
                    style={{ gridTemplateColumns: `repeat(${ratio.options.length <= 5 ? ratio.options.length : Math.ceil(ratio.options.length / 2)}, minmax(0, 1fr))` }}
                  >
                    {ratio.options.map((option) => (
                      <button
                        aria-checked={ratio.value === option}
                        className={ratio.value === option ? 'selected' : ''}
                        key={option}
                        onClick={() => ratio.onChange(option)}
                        role="radio"
                        type="button"
                      >
                        <span aria-hidden="true"><i style={ratioBox(option, 24, 20)} /></span>
                        {option}
                      </button>
                    ))}
                  </div>
                )}
              </section>
            ) : null}

            {resolution ? (
              <section className="single-params-section">
                <header><h3>分辨率</h3></header>
                <div className="single-params-choices" role="radiogroup" aria-label="分辨率">
                  {resolution.options.map((option) => (
                    <button
                      aria-checked={resolution.value === option.value}
                      className={resolution.value === option.value ? 'selected' : ''}
                      key={option.value}
                      onClick={() => resolution.onChange(option.value)}
                      role="radio"
                      type="button"
                    >
                      <strong>{option.label}</strong>
                      {option.meta ? <small>{option.meta}</small> : null}
                    </button>
                  ))}
                </div>
              </section>
            ) : null}

            {duration ? (
              <section className="single-params-section">
                <header>
                  <h3>时长</h3>
                  <output>{duration.value} 秒</output>
                </header>
                <input
                  aria-label="视频时长（秒）"
                  className="single-params-slider"
                  max={duration.max}
                  min={duration.min}
                  onChange={(event) => duration.onChange(Number(event.target.value))}
                  step="1"
                  style={{ '--duration-progress': `${durationProgress}%` }}
                  type="range"
                  value={duration.value}
                />
                <div className="single-params-bounds" aria-hidden="true">
                  <span>{duration.min} 秒</span>
                  <span>{duration.max} 秒</span>
                </div>
              </section>
            ) : null}

            {count ? (
              <section className="single-params-section">
                <header><h3>张数</h3></header>
                <div className="single-params-choices compact" role="radiogroup" aria-label="生成张数">
                  {Array.from({ length: count.max }, (_, index) => index + 1).map((value) => (
                    <button
                      aria-checked={count.value === value}
                      className={count.value === value ? 'selected' : ''}
                      key={value}
                      onClick={() => count.onChange(value)}
                      role="radio"
                      type="button"
                    >
                      <strong>{value}</strong>
                    </button>
                  ))}
                </div>
              </section>
            ) : null}
          </div>
        </div>
      ) : null}
    </div>
  );
}
