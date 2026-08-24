import { useId, useMemo, useRef, useState } from 'react';

const MENTION_TERMINATOR = /[\s@，,。；;：:"'“”‘’、（）()]/;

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
  className = '',
  disabled = false,
  images = [],
  mentionEnabled = true,
  onChange,
  placeholder = '',
  value = '',
}) {
  const listboxId = useId();
  const textareaRef = useRef(null);
  const [mention, setMention] = useState(null);
  const [activeIndex, setActiveIndex] = useState(0);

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

  const menuOpen = Boolean(mention);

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
        onBlur={() => window.setTimeout(() => setMention(null), 120)}
        onChange={handleChange}
        onClick={handleCaretChange}
        onKeyDown={handleKeyDown}
        onKeyUp={(event) => {
          if (!['ArrowDown', 'ArrowUp', 'Enter', 'Tab', 'Escape'].includes(event.key)) handleCaretChange(event);
        }}
        placeholder={placeholder}
      />
      {!disabled && mentionEnabled ? <span className="reference-mention-hint">@ 调用参考图</span> : null}
      {menuOpen ? (
        <div className="reference-mention-menu" id={listboxId} role="listbox" aria-label="选择参考图">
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
              onMouseDown={(event) => {
                event.preventDefault();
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
