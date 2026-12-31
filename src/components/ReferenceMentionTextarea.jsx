import {
  useCallback, useEffect, useId, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState,
} from 'react';

const MENTION_TERMINATOR = /[\s@，,。；;：:"'“”‘’、（）()]/;

function cssPixels(value, fallback) {
  const number = Number.parseFloat(value);
  return Number.isFinite(number) ? number : fallback;
}

function heightBounds(element) {
  const style = getComputedStyle(element);
  return {
    min: cssPixels(style.minHeight, 0),
    max: cssPixels(style.maxHeight, Number.POSITIVE_INFINITY),
    border: cssPixels(style.borderTopWidth, 0) + cssPixels(style.borderBottomWidth, 0),
  };
}

// Collapses the box to read how tall its text is, then lets `apply` set the
// final height. Keeps the box's own scroll position and the page's.
function remeasure(element, border, apply) {
  const { scrollTop } = element;
  const pageX = window.scrollX;
  const pageY = window.scrollY;
  element.style.height = '0px';
  apply(element.scrollHeight + border);
  element.scrollTop = scrollTop;
  if (window.scrollY !== pageY) window.scrollTo(pageX, pageY);
}

// Sizes the prompt box between its CSS min-height and max-height.
// - Without a manual size it follows the text, then scrolls at the cap.
// - PromptResizeHandle sets a manual size. Dragged taller than the text, that
//   size is a floor the text can still grow past. Dragged shorter than the
//   text, the box keeps that size and scrolls until the text fits again.
// Returns the controller PromptResizeHandle drives.
function useAutoHeight(textareaRef, value, enabled) {
  const sizing = useRef({ manual: null, compact: false, width: 0 });

  const fit = useCallback(() => {
    const element = textareaRef.current;
    if (!enabled || !element || !element.clientWidth) return;
    const state = sizing.current;
    const { min, max, border } = heightBounds(element);
    remeasure(element, border, (content) => {
      let target = content;
      if (state.manual !== null) {
        if (state.compact && content > state.manual + 1) {
          target = state.manual;
        } else {
          state.compact = false;
          target = Math.max(state.manual, content);
        }
      }
      element.style.height = `${Math.ceil(Math.min(Math.max(target, min), max))}px`;
    });
  }, [enabled, textareaRef]);

  const resize = useCallback((height) => {
    const element = textareaRef.current;
    if (!enabled || !element) return;
    const state = sizing.current;
    const { min, max, border } = heightBounds(element);
    const next = Math.round(Math.min(Math.max(height, min), max));
    remeasure(element, border, (content) => {
      state.manual = next;
      state.compact = content > next + 1;
      element.style.height = `${next}px`;
    });
  }, [enabled, textareaRef]);

  const reset = useCallback(() => {
    sizing.current.manual = null;
    sizing.current.compact = false;
    fit();
  }, [fit]);

  useLayoutEffect(() => {
    fit();
  }, [fit, value]);

  useEffect(() => {
    const element = textareaRef.current;
    if (!enabled || !element) return undefined;
    // A new width wraps the text differently, and a new window height can move
    // the cap (it depends on svh). Height changes are our own writes; skip them.
    const observer = new ResizeObserver(() => {
      const state = sizing.current;
      if (element.clientWidth && element.clientWidth !== state.width) {
        state.width = element.clientWidth;
        fit();
      }
    });
    observer.observe(element);
    window.addEventListener('resize', fit);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', fit);
    };
  }, [enabled, fit, textareaRef]);

  return useMemo(() => ({
    bounds() {
      const element = textareaRef.current;
      if (!enabled || !element) return null;
      const { min, max } = heightBounds(element);
      return { min: Math.round(min), max: Math.round(Number.isFinite(max) ? max : min * 4) };
    },
    height: () => textareaRef.current?.offsetHeight ?? 0,
    reset,
    resize,
  }), [enabled, reset, resize, textareaRef]);
}

// Drag bar for a ReferenceMentionTextarea with `autoHeight`, connected through
// the textarea's `sizeRef`. Drag it (or use the arrow keys) to set the height;
// double-click it to go back to following the text.
export function PromptResizeHandle({ className = '', label = '调整提示词输入框高度', sizeRef, growUp = false }) {
  const drag = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [aria, setAria] = useState(null);

  function sync() {
    const sizer = sizeRef.current;
    const bounds = sizer?.bounds();
    if (bounds) setAria({ ...bounds, now: sizer.height() });
  }

  useEffect(() => {
    if (!dragging) return undefined;
    document.body.classList.add('is-resizing-prompt');
    return () => document.body.classList.remove('is-resizing-prompt');
  }, [dragging]);

  function handlePointerDown(event) {
    const sizer = sizeRef.current;
    if (!sizer?.bounds() || (event.pointerType === 'mouse' && event.button !== 0)) return;
    event.preventDefault();
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { pointerId: event.pointerId, startY: event.clientY, startHeight: sizer.height() };
    setDragging(true);
  }

  function handlePointerMove(event) {
    const current = drag.current;
    if (!current || current.pointerId !== event.pointerId) return;
    const delta = event.clientY - current.startY;
    sizeRef.current?.resize(current.startHeight + (growUp ? -delta : delta));
    sync();
  }

  function handlePointerEnd(event) {
    if (!drag.current || drag.current.pointerId !== event.pointerId) return;
    drag.current = null;
    setDragging(false);
  }

  function handleKeyDown(event) {
    const sizer = sizeRef.current;
    const bounds = sizer?.bounds();
    if (!bounds) return;
    const step = (event.shiftKey ? 96 : 24) * (growUp ? -1 : 1);
    const next = {
      ArrowUp: sizer.height() - step,
      ArrowDown: sizer.height() + step,
      Home: bounds.min,
      End: bounds.max,
    }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    sizer.resize(next);
    sync();
  }

  return (
    <div
      aria-label={label}
      aria-orientation="horizontal"
      aria-valuemax={aria?.max}
      aria-valuemin={aria?.min}
      aria-valuenow={aria?.now}
      className={`prompt-resize-handle${dragging ? ' is-dragging' : ''}${className ? ` ${className}` : ''}`}
      onDoubleClick={() => {
        sizeRef.current?.reset();
        sync();
      }}
      onFocus={sync}
      onKeyDown={handleKeyDown}
      onLostPointerCapture={handlePointerEnd}
      onPointerCancel={handlePointerEnd}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerEnd}
      role="separator"
      tabIndex={0}
      title="上下拖动调整输入框高度，双击恢复自动高度"
    >
      <span aria-hidden="true" />
    </div>
  );
}

function findActiveMention(value, caret) {
  const beforeCaret = value.slice(0, caret);
  const mentionStart = beforeCaret.lastIndexOf('@');
  if (mentionStart < 0) return null;

  const query = beforeCaret.slice(mentionStart + 1);
  if (query.length > 24 || MENTION_TERMINATOR.test(query)) return null;
  return { start: mentionStart, end: caret, query };
}

export default function ReferenceMentionTextarea({
  ariaLabel,
  autoHeight = false,
  className = '',
  disabled = false,
  images = [],
  mentionEnabled = true,
  showMentionHint = true,
  onChange,
  placeholder = '',
  sizeRef,
  value = '',
}) {
  const listboxId = useId();
  const textareaRef = useRef(null);
  const [mention, setMention] = useState(null);
  const [activeIndex, setActiveIndex] = useState(0);
  const sizer = useAutoHeight(textareaRef, value, autoHeight);
  useImperativeHandle(sizeRef, () => sizer, [sizer]);

  const namedImages = useMemo(() => images
    .map((image, index) => ({
      id: image.id,
      index: index + 1,
      name: image.roleName?.trim() || '',
      url: image.url,
    }))
    .filter((image) => image.name), [images]);

  const suggestions = useMemo(() => {
    if (!mention) return [];
    const normalizedQuery = mention.query.trim().toLocaleLowerCase();
    if (!normalizedQuery) return namedImages;
    return namedImages.filter((image) => image.name.toLocaleLowerCase().includes(normalizedQuery));
  }, [mention, namedImages]);

  function syncMention(nextValue, caret) {
    if (!mentionEnabled) return;
    setActiveIndex(0);
    setMention(findActiveMention(nextValue, caret));
  }

  function handleChange(event) {
    const nextValue = event.target.value;
    onChange(nextValue);
    syncMention(nextValue, event.target.selectionStart ?? nextValue.length);
  }

  function handleCaretChange(event) {
    const currentValue = event.currentTarget.value;
    syncMention(currentValue, event.currentTarget.selectionStart ?? currentValue.length);
  }

  function chooseReference(image) {
    if (!mention) return;
    const replacement = `@${image.name} `;
    const nextValue = `${value.slice(0, mention.start)}${replacement}${value.slice(mention.end)}`;
    const nextCaret = mention.start + replacement.length;
    onChange(nextValue);
    setMention(null);
    requestAnimationFrame(() => {
      textareaRef.current?.focus();
      textareaRef.current?.setSelectionRange(nextCaret, nextCaret);
    });
  }

  function handleKeyDown(event) {
    if (!mention || !suggestions.length) {
      if (event.key === 'Escape') setMention(null);
      return;
    }
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      setActiveIndex((current) => (current + 1) % suggestions.length);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      setActiveIndex((current) => (current - 1 + suggestions.length) % suggestions.length);
    } else if (event.key === 'Enter' || event.key === 'Tab') {
      event.preventDefault();
      chooseReference(suggestions[activeIndex] || suggestions[0]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setMention(null);
    }
  }

  const blurTimerRef = useRef(null);
  const menuOpen = Boolean(mention);

  const [openAbove, setOpenAbove] = useState(false);

  useEffect(() => {
    if (!menuOpen || !textareaRef.current) return;
    const rect = textareaRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    setOpenAbove(spaceBelow < 220 && rect.top > 180);
  }, [menuOpen, value]);

  useEffect(() => () => {
    if (blurTimerRef.current) window.clearTimeout(blurTimerRef.current);
  }, []);

  return (
    <div className="reference-mention-field">
      <textarea
        ref={textareaRef}
        aria-label={ariaLabel}
        aria-autocomplete="list"
        aria-controls={menuOpen ? listboxId : undefined}
        aria-expanded={menuOpen}
        className={className}
        disabled={disabled}
        value={value}
        onBlur={() => {
          blurTimerRef.current = window.setTimeout(() => setMention(null), 180);
        }}
        onChange={handleChange}
        onClick={handleCaretChange}
        onKeyDown={handleKeyDown}
        onKeyUp={(event) => {
          if (!['ArrowDown', 'ArrowUp', 'Enter', 'Tab', 'Escape'].includes(event.key)) handleCaretChange(event);
        }}
        placeholder={placeholder}
      />
      {!disabled && mentionEnabled && showMentionHint ? <span className="reference-mention-hint">@ 调用参考图</span> : null}
      {menuOpen ? (
        <div
          className={`reference-mention-menu ${openAbove ? 'is-above' : ''}`}
          id={listboxId}
          role="listbox"
          aria-label="选择参考图"
        >
          {images.length === 0 ? (
            <div className="reference-mention-empty">请先添加参考图</div>
          ) : namedImages.length === 0 ? (
            <div className="reference-mention-empty">请先填写参考图名称</div>
          ) : suggestions.length === 0 ? (
            <div className="reference-mention-empty">没有匹配的参考图</div>
          ) : suggestions.map((image, index) => (
            <button
              aria-selected={index === activeIndex}
              className={index === activeIndex ? 'active' : ''}
              key={image.id}
              onPointerDown={(event) => {
                event.preventDefault();
                if (blurTimerRef.current) window.clearTimeout(blurTimerRef.current);
                chooseReference(image);
              }}
              onClick={(event) => {
                event.preventDefault();
                if (blurTimerRef.current) window.clearTimeout(blurTimerRef.current);
                chooseReference(image);
              }}
              onMouseEnter={() => setActiveIndex(index)}
              role="option"
              type="button"
            >
              <img src={image.url} alt="" />
              <span>
                <strong>@{image.name}</strong>
                <small>参考图 {image.index}</small>
              </span>
            </button>
          ))}
        </div>
      ) : null}
    </div>
  );
}
