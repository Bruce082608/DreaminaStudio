import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Check, ChevronDown, ChevronLeft, ChevronRight, Globe, Lock, LogOut, Shield, UserRound, Zap } from 'lucide-react';
import { formatQueueEta, formatQueueNumber, isOfficialQueueInfo, providerQueueLabels } from '../../utils/queueFormat';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';
import { isAdminRole } from '../../utils/roles';
import ThemeToggle from '../ThemeToggle';
import usePresence from '../../hooks/usePresence';
import { providerLogos } from './providerLogos';

export function WorkspaceAccountMenu({ auth, onShowAdmin, onShowHome, onShowProfile, onLogout, showThemeToggle }) {
  const [isOpen, setIsOpen] = useState(false);
  const menuRef = useRef(null);
  const triggerRef = useRef(null);
  const menuId = useId();
  const displayName = auth?.user?.name || '账户';
  const initial = Array.from(displayName)[0] || 'D';
  const accountMenuRef = useRef(null);
  const menu = usePresence(isOpen, accountMenuRef);

  useEffect(() => {
    if (!isOpen) return undefined;

    const handlePointerDown = (event) => {
      if (!menuRef.current?.contains(event.target)) setIsOpen(false);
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
    <div className={`workspace-account ${isOpen ? 'is-open' : ''}`} ref={menuRef}>
      <button
        aria-controls={menuId}
        aria-expanded={isOpen}
        aria-haspopup="menu"
        className="workspace-account-trigger"
        onClick={() => setIsOpen((open) => !open)}
        ref={triggerRef}
        type="button"
      >
        <span className="workspace-account-avatar">
          {auth?.user?.avatarUrl ? <img alt="" src={auth.user.avatarUrl} /> : initial}
        </span>
        <span className="workspace-account-name">{displayName}</span>
        <ChevronDown size={14} />
      </button>
      {menu.rendered ? (
        <div className="workspace-account-menu" data-state={menu.state} id={menuId} inert={menu.closing} ref={accountMenuRef} role="menu">
          {isAdminRole(auth?.user?.role) ? (
            <button
              onClick={() => {
                setIsOpen(false);
                onShowAdmin();
              }}
              role="menuitem"
              type="button"
            >
              <Shield size={16} />
              管理后台
            </button>
          ) : null}
          <button
            onClick={() => {
              setIsOpen(false);
              onShowProfile();
            }}
            role="menuitem"
            type="button"
          >
            <UserRound size={16} />
            个人中心
          </button>
          {onShowHome ? (
            <button
              onClick={() => {
                setIsOpen(false);
                onShowHome();
              }}
              role="menuitem"
              type="button"
            >
              <Globe size={16} />
              访问官网
            </button>
          ) : null}
          {showThemeToggle ? <ThemeToggle menuItem /> : null}
          <button
            onClick={() => {
              setIsOpen(false);
              onLogout();
            }}
            role="menuitem"
            type="button"
          >
            <LogOut size={16} />
            退出登录
          </button>
        </div>
      ) : null}
    </div>
  );
}

const TASK_STAGE_NOTES = {
  jimeng_retrying: '等待重试',
  provider_retrying: '等待重试',
  late_reconciliation: '已退款，正在找回结果',
  manual_reconciliation: '待人工核对',
  local_waiting_worker: '等待领取',
  result_ready: '整理结果中',
};

export function TaskStatusNote({ queue, stage }) {
  const stageNote = TASK_STAGE_NOTES[stage];
  if (stageNote) return <p className="single-stage-copy">{stageNote}</p>;
  if (queue?.status === 'retrying') return <p className="single-stage-copy">等待重试</p>;
  if (queue?.status === 'submitting' || stage === 'jimeng_dispatch') {
    return <p className="single-stage-copy">提交中</p>;
  }
  if (queue?.status !== 'queued') return null;

  const provider = providerQueueLabels(queue);
  const label = provider ? `${provider.name} ${provider.queued}`
    : isOfficialQueueInfo(queue) ? '即梦排队' : '站内排队';
  const details = [label];
  if (Number.isInteger(queue.position) && queue.position > 0) {
    details.push(`第 ${formatQueueNumber(queue.position)} 位`);
  } else if (Number.isInteger(queue.tasksAhead) && queue.tasksAhead > 0) {
    details.push(`前方 ${formatQueueNumber(queue.tasksAhead)} 个任务`);
  }
  if (Number.isFinite(queue.estimatedWaitSeconds) && queue.estimatedWaitSeconds > 0) {
    const eta = formatQueueEta(queue.estimatedWaitSeconds);
    details.push(eta.startsWith('少于') ? eta : `预计 ${eta}`);
  }
  return <p className="single-stage-copy">{details.join(' · ')}</p>;
}

function SingleDropdownVisual({ type, option }) {
  if (type === 'ratio') {
    return (
      <span className="single-dropdown-ratio-visual" aria-hidden="true">
        <i style={{ aspectRatio: option.value.replace(':', ' / ') }} />
      </span>
    );
  }

  // Model options carry the mark of the channel they run on.
  const logo = type === 'model' ? providerLogos[option.group] : null;
  if (logo) {
    return (
      <span className={`single-dropdown-option-visual ${type} has-logo logo-${option.group}`} aria-hidden="true">
        <img alt="" src={logo} />
      </span>
    );
  }

  const Icon = option.icon || Zap;
  return (
    <span className={`single-dropdown-option-visual ${type}`} aria-hidden="true">
      <Icon size={15} />
    </span>
  );
}

export function SingleDropdownControl({
  align = 'start',
  compact = false,
  describedBy,
  disabled,
  groups = null,
  icon: Icon,
  label,
  onChange,
  options,
  type,
  value,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  // Grouped menus open on the group list (null); a group key shows its options.
  const [view, setView] = useState(null);
  const [lockHint, setLockHint] = useState(null);
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  const optionRefs = useRef([]);
  const listRef = useRef(null);
  const menuId = useId();
  const menu = usePresence(isOpen, menuRef);
  const selectedIndex = Math.max(options.findIndex((option) => option.value === value), 0);
  const selectedOption = options[selectedIndex] || options[0];
  const triggerLogo = type === 'model' ? providerLogos[selectedOption?.group] : null;
  // Compact triggers have no label, so the choice's own icon says what it is.
  const TriggerIcon = (compact && selectedOption?.icon) || Icon;
  // Only groups that hold options are shown; a single group renders as a flat list.
  const visibleGroups = (groups || []).filter((group) => options.some((option) => option.group === group.key));
  const grouped = visibleGroups.length > 1;
  const activeGroup = grouped && view ? visibleGroups.find((group) => group.key === view) || null : null;
  const items = grouped && !activeGroup
    ? visibleGroups.map((group) => ({ kind: 'group', key: `group-${group.key}`, group }))
    : (activeGroup ? options.filter((option) => option.group === activeGroup.key) : options)
      .map((option) => ({ kind: 'option', key: option.value, option }));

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
  }, [isOpen, view, align]);

  useEffect(() => {
    if (!isOpen) return undefined;

    const handlePointerDown = (event) => {
      if (!controlRef.current?.contains(event.target)) setIsOpen(false);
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

  function focusItem(index) {
    setActiveIndex(index);
    // preventScroll: on phones the menu is a sheet still sliding in from below
    // the viewport, and a plain focus() would scroll the page behind it.
    requestAnimationFrame(() => optionRefs.current[index]?.focus({ preventScroll: true }));
  }

  function openMenu(index = selectedIndex) {
    if (disabled) return;
    setLockHint(null);
    setIsOpen(true);
    if (grouped) {
      setView(null);
      focusItem(Math.max(visibleGroups.findIndex((group) => group.key === selectedOption?.group), 0));
      return;
    }
    focusItem(index);
  }

  function enterGroup(group) {
    const groupOptions = options.filter((option) => option.group === group.key);
    setView(group.key);
    focusItem(Math.max(groupOptions.findIndex((option) => option.value === value), 0));
  }

  function leaveGroup() {
    setLockHint(null);
    const index = Math.max(visibleGroups.findIndex((group) => group.key === view), 0);
    setView(null);
    focusItem(index);
  }

  // Why a locked option cannot be chosen: on hover, keyboard focus and tap.
  function showLockHint(option, element) {
    if (!option?.lockedReason || !element) {
      setLockHint(null);
      return;
    }
    const rect = element.getBoundingClientRect();
    const below = rect.top < 72;
    setLockHint({
      option,
      element,
      text: option.lockedReason,
      left: Math.min(Math.max(rect.left + rect.width / 2, 140), window.innerWidth - 140),
      top: below ? rect.bottom + 6 : rect.top - 6,
      below,
    });
  }

  // Keep the hint on its option while the list scrolls; drop it once hidden.
  function moveLockHint() {
    if (!lockHint) return;
    const list = listRef.current?.getBoundingClientRect();
    const rect = lockHint.element.getBoundingClientRect();
    const visible = list && rect.bottom > list.top && rect.top < list.bottom;
    showLockHint(visible ? lockHint.option : null, lockHint.element);
  }

  function selectOption(option, element) {
    if (option?.lockedReason) showLockHint(option, element);
    if (!option || option.disabled) return;
    onChange(option.value);
    setIsOpen(false);
    requestAnimationFrame(() => triggerRef.current?.focus());
  }

  function activateItem(item) {
    if (!item) return;
    if (item.kind === 'group') enterGroup(item.group);
    else selectOption(item.option, optionRefs.current[activeIndex]);
  }

  function handleTriggerKeyDown(event) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      if (grouped) {
        openMenu();
        return;
      }
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      openMenu((selectedIndex + direction + options.length) % options.length);
      return;
    }
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      if (isOpen) setIsOpen(false);
      else openMenu();
    }
  }

  function handleMenuKeyDown(event) {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      activateItem(items[activeIndex]);
      return;
    }
    if (grouped && event.key === 'ArrowRight' && items[activeIndex]?.kind === 'group') {
      event.preventDefault();
      enterGroup(items[activeIndex].group);
      return;
    }
    if (activeGroup && (event.key === 'ArrowLeft' || event.key === 'Backspace')) {
      event.preventDefault();
      leaveGroup();
      return;
    }

    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      if (event.key === 'Tab') setIsOpen(false);
      return;
    }

    event.preventDefault();
    let nextIndex;
    if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = items.length - 1;
    else {
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      nextIndex = (activeIndex + direction + items.length) % items.length;
    }
    setActiveIndex(nextIndex);
    optionRefs.current[nextIndex]?.focus();
  }

  const menuTitle = activeGroup ? `${activeGroup.label} · 选择${label}` : `选择${label}`;

  return (
    <div
      className={`single-toolbar-control single-dropdown-control is-${type}${compact ? ' is-compact' : ''}${isOpen ? ' is-open' : ''}`}
      data-value={compact ? selectedOption?.value : undefined}
      ref={controlRef}
    >
      <button
        aria-controls={menuId}
        aria-describedby={describedBy}
        aria-expanded={isOpen}
        aria-haspopup={grouped ? 'menu' : 'listbox'}
        aria-label={`${label}：${selectedOption?.label || ''}`}
        className="single-dropdown-trigger"
        disabled={disabled}
        onClick={() => (isOpen ? setIsOpen(false) : openMenu())}
        onKeyDown={handleTriggerKeyDown}
        ref={triggerRef}
        title={`${label}：${selectedOption?.label || ''}`}
        type="button"
      >
        {triggerLogo ? (
          <span className={`single-dropdown-trigger-logo logo-${selectedOption.group}`} aria-hidden="true">
            <img alt="" src={triggerLogo} />
          </span>
        ) : (
          <TriggerIcon className="single-dropdown-trigger-icon" size={18} aria-hidden="true" />
        )}
        {!compact ? <span>{label}</span> : null}
        <strong>{selectedOption?.label}</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>

      {menu.rendered ? (
        // Shown only when the menu is a bottom sheet on phones. It lives inside
        // the control, so a tap on it closes the menu without reaching the page.
        <div aria-hidden="true" className="single-dropdown-sheet-backdrop" data-state={menu.state} onClick={() => setIsOpen(false)} />
      ) : null}
      {menu.rendered ? (
        <div
          aria-label={menuTitle}
          className={`single-dropdown-menu single-choice-menu ${type} align-${align} ${grouped ? 'is-grouped' : ''}`}
          data-state={menu.state}
          id={menuId}
          inert={menu.closing}
          onKeyDown={handleMenuKeyDown}
          ref={menuRef}
          role={grouped && !activeGroup ? 'menu' : 'listbox'}
        >
          <div className="single-dropdown-sheet-title" aria-hidden="true">{menuTitle}</div>
          {activeGroup ? (
            <button className="single-dropdown-group-back" onClick={leaveGroup} type="button">
              <ChevronLeft size={15} />
              <strong>{activeGroup.label}</strong>
              <small>{activeGroup.description}</small>
            </button>
          ) : null}
          <div className="single-dropdown-option-list" onScroll={moveLockHint} ref={listRef}>
            {items.map((item, index) => {
              if (item.kind === 'group') {
                const { group } = item;
                const groupOptions = options.filter((option) => option.group === group.key);
                const holdsSelection = selectedOption?.group === group.key;
                const available = groupOptions.filter((option) => !option.disabled).length;
                return (
                  <button
                    aria-haspopup="listbox"
                    className={`single-dropdown-option single-dropdown-group ${holdsSelection ? 'selected' : ''}`}
                    key={item.key}
                    onClick={() => enterGroup(group)}
                    onFocus={() => setActiveIndex(index)}
                    ref={(node) => { optionRefs.current[index] = node; }}
                    role="menuitem"
                    tabIndex={activeIndex === index ? 0 : -1}
                    type="button"
                  >
                    {providerLogos[group.key] ? (
                      <span className={`single-dropdown-option-visual group has-logo logo-${group.key}`} aria-hidden="true">
                        <img alt="" src={providerLogos[group.key]} />
                      </span>
                    ) : (
                      <span className="single-dropdown-option-visual group" aria-hidden="true">{group.label.slice(0, 1)}</span>
                    )}
                    <span className="single-dropdown-group-copy">
                      <strong className="single-dropdown-option-label">{group.label}</strong>
                      <small>{holdsSelection ? `当前：${selectedOption.menuLabel || selectedOption.label}` : group.description}</small>
                    </span>
                    <em>{available > 0 ? `${groupOptions.length} 款` : groupOptions.some((option) => option.lockedReason) ? '维护中' : '已下架'}</em>
                    <ChevronRight className="single-dropdown-group-chevron" size={15} />
                  </button>
                );
              }
              const { option } = item;
              const isSelected = option.value === value;
              const MetaIcon = option.metaIcon;
              const optionLabel = (
                <strong className="single-dropdown-option-label">{activeGroup ? option.menuLabel || option.label : option.label}</strong>
              );
              const descriptionId = option.description ? `${menuId}-description-${index}` : undefined;
              const lockId = option.lockedReason ? `${menuId}-lock-${index}` : undefined;
              return (
                <button
                  aria-describedby={descriptionId || lockId}
                  aria-label={option.description ? [option.label, option.meta].filter(Boolean).join(' ') : undefined}
                  aria-selected={isSelected}
                  aria-disabled={option.disabled || undefined}
                  className={`single-dropdown-option ${isSelected ? 'selected' : ''} ${option.lockedReason ? 'is-locked' : ''}`}
                  key={item.key}
                  onBlur={option.lockedReason ? () => setLockHint(null) : undefined}
                  onClick={(event) => selectOption(option, event.currentTarget)}
                  onFocus={(event) => { setActiveIndex(index); showLockHint(option, event.currentTarget); }}
                  onMouseEnter={option.lockedReason ? (event) => showLockHint(option, event.currentTarget) : undefined}
                  onMouseLeave={option.lockedReason ? () => setLockHint(null) : undefined}
                  ref={(node) => { optionRefs.current[index] = node; }}
                  role="option"
                  tabIndex={activeIndex === index ? 0 : -1}
                  type="button"
                >
                  <SingleDropdownVisual option={option} type={type} />
                  {option.description ? (
                    <span className="single-dropdown-option-copy">
                      {optionLabel}
                      <small id={descriptionId}>{option.description}</small>
                    </span>
                  ) : optionLabel}
                  {option.meta ? <em>{MetaIcon ? <MetaIcon size={11} aria-hidden="true" /> : null}{option.meta}</em> : null}
                  {lockId ? <span className="sr-only" id={lockId}>{option.lockedReason}</span> : null}
                  {isSelected ? <Check className="single-dropdown-check" size={15} /> : null}
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
      {isOpen && lockHint ? createPortal(
        <div
          className={`single-dropdown-lock-hint${lockHint.below ? ' is-below' : ''}`}
          role="tooltip"
          style={{ left: lockHint.left, top: lockHint.top }}
        >
          <Lock size={12} aria-hidden="true" />{lockHint.text}
        </div>, document.body) : null}
    </div>
  );
}
