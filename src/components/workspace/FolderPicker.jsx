import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Check, ChevronDown, FolderPlus, Loader2, Search } from 'lucide-react';
import { isInsideSheet } from '../../utils/phoneSheet';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';
import { formatUserError } from '../../utils/userErrors';
import PhoneSheetPortal from '../PhoneSheetPortal';
import { StudioFolderIcon, StudioInboxIcon } from '../StudioIcons';
import usePresence from '../../hooks/usePresence';

const SEARCH_THRESHOLD = 8;

/**
 * A button that opens the list of output folders. Used for choosing where the
 * composer files its results and for moving history records between folders.
 */
export default function FolderPicker({
  align = 'start',
  children = null,
  className = '',
  disabled = false,
  disabledKey = '',
  folders,
  menuTitle = '选择文件夹',
  onCreate,
  onSelect,
  selectedKey = '',
  triggerClassName = 'folder-picker-trigger',
  triggerLabel = '',
  triggerTitle = '',
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const nameRef = useRef(null);
  const menuId = useId();
  const menuRef = useRef(null);
  const menu = usePresence(isOpen, menuRef);

  useEffect(() => {
    if (!isOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!isInsideSheet(rootRef.current, event.target)) setIsOpen(false);
    };
    const handleEscape = (event) => {
      if (event.key !== 'Escape') return;
      event.stopPropagation();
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

  useEffect(() => {
    if (creating) nameRef.current?.focus({ preventScroll: true });
  }, [creating]);

  useLayoutEffect(() => {
    if (!isOpen) return undefined;
    const menuEl = menuRef.current;
    const trigger = triggerRef.current;
    if (!menuEl || !trigger) return undefined;
    const placeMenu = () => {
      placePopoverWithinViewport(menuEl, trigger, {
        align,
        scrollSelector: '.single-dropdown-option-list',
      });
    };
    placeMenu();
    window.addEventListener('resize', placeMenu);
    window.addEventListener('scroll', placeMenu, { passive: true });
    return () => {
      window.removeEventListener('resize', placeMenu);
      window.removeEventListener('scroll', placeMenu);
    };
  }, [isOpen, align, creating, folders.length]);

  function toggle() {
    if (disabled) return;
    setIsOpen((open) => !open);
    setQuery('');
    setCreating(false);
    setName('');
    setError('');
  }

  async function choose(key) {
    if (busy || key === disabledKey) return;
    setBusy(true);
    setError('');
    try {
      await onSelect(key);
      setIsOpen(false);
      triggerRef.current?.focus();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setBusy(false);
    }
  }

  async function submitNewFolder(event) {
    event.preventDefault();
    const trimmed = name.trim();
    if (!trimmed || busy) return;
    setBusy(true);
    setError('');
    try {
      const folder = await onCreate(trimmed);
      await onSelect(folder.key);
      setIsOpen(false);
      triggerRef.current?.focus();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setBusy(false);
    }
  }

  const needle = query.trim().toLowerCase();
  const visible = needle ? folders.filter((folder) => folder.name.toLowerCase().includes(needle)) : folders;
  const selectedFolder = folders.find((folder) => folder.key === selectedKey);
  const SelectedFolderIcon = selectedFolder?.system ? StudioInboxIcon : StudioFolderIcon;

  return (
    <div className={`folder-picker ${isOpen ? 'is-open' : ''} ${className}`} ref={rootRef}>
      <button
        aria-controls={menuId}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={triggerLabel || `输出文件夹：${selectedFolder?.name || '未归档'}`}
        className={triggerClassName}
        disabled={disabled}
        onClick={toggle}
        ref={triggerRef}
        title={triggerTitle || undefined}
        type="button"
      >
        {children || (
          <>
            <SelectedFolderIcon size={16} />
            <span>输出到</span>
            <strong>{selectedFolder?.name || '未归档'}</strong>
            <ChevronDown className="folder-picker-chevron" size={14} />
          </>
        )}
      </button>
      {menu.rendered ? (
        <PhoneSheetPortal>
        <div aria-hidden="true" className="single-dropdown-sheet-backdrop" data-state={menu.state} onClick={() => setIsOpen(false)} />
        <div aria-label={menuTitle} className={`single-dropdown-menu folder-picker-menu align-${align}`} data-state={menu.state}
          id={menuId} inert={menu.closing} ref={menuRef} role="dialog">
          <div className="single-dropdown-sheet-title" aria-hidden="true">{menuTitle}</div>
          {folders.length > SEARCH_THRESHOLD ? (
            <label className="folder-picker-search">
              <Search size={14} />
              <input
                aria-label="搜索文件夹"
                onChange={(event) => setQuery(event.target.value)}
                placeholder="搜索文件夹"
                type="search"
                value={query}
              />
            </label>
          ) : null}
          <div className="single-dropdown-option-list" role="listbox" aria-label={menuTitle}>
            {visible.map((folder) => {
              const isSelected = folder.key === selectedKey;
              const Icon = folder.system ? StudioInboxIcon : StudioFolderIcon;
              return (
                <button
                  aria-disabled={folder.key === disabledKey || undefined}
                  aria-selected={isSelected}
                  className={`single-dropdown-option folder-picker-option ${isSelected ? 'selected' : ''}`}
                  key={folder.key}
                  onClick={() => choose(folder.key)}
                  role="option"
                  type="button"
                >
                  <span className="single-dropdown-option-visual" aria-hidden="true"><Icon size={16} /></span>
                  <strong className="single-dropdown-option-label">{folder.name}</strong>
                  <em>{folder.runCount ? `${folder.runCount} 条` : '空'}</em>
                  {isSelected ? <Check className="single-dropdown-check" size={15} /> : null}
                </button>
              );
            })}
            {!visible.length ? <p className="folder-picker-empty">没有匹配的文件夹</p> : null}
          </div>
          {onCreate ? (
            <div className="folder-picker-create">
              {creating ? (
                <form onSubmit={submitNewFolder}>
                  <input
                    aria-label="新文件夹名称"
                    disabled={busy}
                    maxLength={60}
                    onChange={(event) => setName(event.target.value)}
                    placeholder="文件夹名称，如：咖啡广告"
                    ref={nameRef}
                    type="text"
                    value={name}
                  />
                  <button disabled={busy || !name.trim()} type="submit">
                    {busy ? <Loader2 className="spin" size={14} /> : '创建'}
                  </button>
                </form>
              ) : (
                <button className="folder-picker-new" onClick={() => setCreating(true)} type="button">
                  <FolderPlus size={15} />
                  新建文件夹
                </button>
              )}
            </div>
          ) : null}
          {error ? <p className="folder-picker-error" role="alert">{formatUserError(error)}</p> : null}
        </div>
        </PhoneSheetPortal>
      ) : null}
    </div>
  );
}
