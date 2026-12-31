import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { ChevronDown } from 'lucide-react';
import usePresence from '../../hooks/usePresence';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';
import { ComposerImageIcon, ComposerVideoIcon } from '../StudioIcons';
import TaskTypeSwitch from '../workspace/TaskTypeSwitch';

/** The task type as one quiet control under the composer; its menu holds 视频 / 图片 and their task types. */
export default function DesktopTaskTypePicker({ disabled, onChange, options, value, ...switchProps }) {
  const [isOpen, setIsOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  const menuId = useId();
  const menu = usePresence(isOpen, menuRef);
  const selected = options.find((option) => option.value === value) || options[0];
  const Icon = selected?.kind === 'image' ? ComposerImageIcon : ComposerVideoIcon;

  useLayoutEffect(() => {
    if (!isOpen || !menuRef.current || !triggerRef.current) return undefined;
    const place = () => placePopoverWithinViewport(menuRef.current, triggerRef.current, { align: 'start', scrollSelector: '.single-task-tabs' });
    place();
    window.addEventListener('resize', place);
    return () => window.removeEventListener('resize', place);
  }, [isOpen, selected?.kind]);

  useEffect(() => {
    if (!isOpen) return undefined;
    menuRef.current?.querySelector('[role="tab"][aria-selected="true"]')?.focus({ preventScroll: true });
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

  return (
    <div className={`dt-task-type single-toolbar-control${isOpen ? ' is-open' : ''}`} ref={rootRef}>
      <button
        type="button"
        className="single-dropdown-trigger"
        aria-controls={menuId}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={`任务类型：${selected?.label || ''}`}
        disabled={disabled}
        onClick={() => setIsOpen((open) => !open)}
        ref={triggerRef}
      >
        <Icon className="single-dropdown-trigger-icon" size={16} />
        <strong>{selected?.label}</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>
      {menu.rendered ? (
        <div
          className="single-dropdown-menu dt-task-type-menu"
          data-state={menu.state}
          id={menuId}
          inert={menu.closing || undefined}
          ref={menuRef}
          role="dialog"
          aria-label="选择任务类型"
          onClick={(event) => {
            // A task type is the choice itself; 视频 / 图片 only changes the list.
            if (!event.target.closest('[role="tab"]')) return;
            setIsOpen(false);
            triggerRef.current?.focus();
          }}
        >
          <TaskTypeSwitch vertical disabled={disabled} onChange={onChange} options={options} value={value} {...switchProps} />
        </div>
      ) : null}
    </div>
  );
}
