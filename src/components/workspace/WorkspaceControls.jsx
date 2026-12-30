import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { AlertTriangle, BookOpen, Check, ChevronDown, ChevronLeft, ChevronRight, Globe, Lock, LogOut, Shield, UserRound, Zap } from 'lucide-react';
import { formatQueueEta, formatQueueNumber, isOfficialQueueInfo, providerQueueLabels } from '../../utils/queueFormat';
import { placePopoverWithinViewport } from '../../utils/popoverPlacement';
import { isAdminRole } from '../../utils/roles';
import ThemeToggle from '../ThemeToggle';
import usePresence from '../../hooks/usePresence';
import { providerLogos, zexiSeries } from './providerLogos';

export function WorkspaceAccountMenu({ auth, onShowAdmin, onShowHome, onShowProfile, onReplayGuide, onLogout, showThemeToggle }) {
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
        aria-label={`${displayName}，账户菜单`}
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
          {onReplayGuide ? (
            <button type="button" role="menuitem" onClick={() => {
              setIsOpen(false);
              triggerRef.current?.focus();
              onReplayGuide();
            }}>
              <BookOpen size={16} />
              新手引导
            </button>
          ) : null}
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
  manual_refunded: '已核实退款',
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

  const logo = type === 'model' ? option.series?.logo || providerLogos[option.group] : null;
  if (logo) {
    return (
      <span className={`single-dropdown-option-visual ${type} has-logo logo-${option.series?.key || option.group}`} aria-hidden="true">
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

function optionsForGroup(options, key) {
  const rows = options.filter((option) => option.group === key);
  if (key !== 'zexi') return rows;
  return rows.sort((a, b) => Number(a.disabled) - Number(b.disabled)
    || zexiSeries.indexOf(a.series) - zexiSeries.indexOf(b.series));
}

export function SingleDropdownControl({
  align = 'start',
  compact = false,
  describedBy,
  direction = 'auto',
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
  const [hint, setHint] = useState(null);
  const [series, setSeries] = useState(null);
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  const optionRefs = useRef([]);
  const listRef = useRef(null);
  const menuId = useId();
  const menu = usePresence(isOpen, menuRef);
  const selectedIndex = Math.max(options.findIndex((option) => option.value === value), 0);
  const selectedOption = options[selectedIndex] || options[0];
  const triggerDescription = selectedOption?.triggerLabel ? selectedOption.description : undefined;
  const triggerLogo = type === 'model' ? providerLogos[selectedOption?.group] : null;
  // Compact triggers have no label, so the choice's own icon says what it is.
  const TriggerIcon = (compact && selectedOption?.icon) || Icon;
  // Only groups that hold options are shown; a single group renders as a flat list.
  const visibleGroups = (groups || []).filter((group) => options.some((option) => option.group === group.key));
  const grouped = visibleGroups.length > 1;
  const activeGroup = grouped && view ? visibleGroups.find((group) => group.key === view) || null : null;
  const groupRows = activeGroup ? optionsForGroup(options, activeGroup.key) : options;
  const isZexi = activeGroup?.key === 'zexi';
  const seriesFilters = isZexi ? zexiSeries.filter((entry) => groupRows.some((row) => row.series === entry)) : [];
  const rows = isZexi && series ? groupRows.filter((row) => row.series === series) : groupRows;
  const items = grouped && !activeGroup
    ? visibleGroups.map((group) => ({ kind: 'group', key: `group-${group.key}`, group }))
    : rows.map((option) => ({ kind: 'option', key: option.value, option }));

  useLayoutEffect(() => {
    if (!isOpen) return undefined;
    const menuEl = menuRef.current;
    const trigger = triggerRef.current;
    if (!menuEl || !trigger) return undefined;
    const placeMenu = (event) => {
      placePopoverWithinViewport(menuEl, trigger, {
        align,
        direction,
        reveal: event?.type !== 'scroll',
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
  }, [isOpen, align, direction]);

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
    const item = optionRefs.current[index];
    const list = listRef.current;
    if (!item || !list) return;
    // Only scroll the list. Native focus scrolling can move the trigger or
    // the page behind a phone sheet while it slides in.
    item.focus({ preventScroll: true });
    const top = item.offsetTop - list.offsetTop;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (top + item.offsetHeight > list.scrollTop + list.clientHeight) {
      list.scrollTop = top + item.offsetHeight - list.clientHeight;
    }
  }

  function focusAfterViewChange(index) {
    setActiveIndex(index);
    requestAnimationFrame(() => focusItem(index));
  }

  function openMenu(index = selectedIndex) {
    if (disabled) return;
    setHint(null);
    setIsOpen(true);
    if (grouped) {
      setView(null);
      focusAfterViewChange(Math.max(visibleGroups.findIndex((group) => group.key === selectedOption?.group), 0));
      return;
    }
    focusAfterViewChange(index);
  }

  function enterGroup(group) {
    const groupOptions = optionsForGroup(options, group.key);
    setSeries(null);
    setView(group.key);
    focusAfterViewChange(Math.max(groupOptions.findIndex((option) => option.value === value), 0));
  }

  function leaveGroup() {
    setHint(null);
    const index = Math.max(visibleGroups.findIndex((group) => group.key === view), 0);
    setView(null);
    focusAfterViewChange(index);
  }

  // Keep risk notices available on the selected trigger as well as inside the menu.
  function showHint(option, element) {
    const text = option?.lockedReason || option?.riskHint;
    if (!text || !element) {
      setHint(null);
      return;
    }
    const rect = element.getBoundingClientRect();
    const below = rect.top < (option.riskHint ? 130 : 72);
    const inset = Math.min(option.riskHint ? 172 : 140, window.innerWidth / 2);
    setHint({
      option,
      element,
      trigger: element === triggerRef.current,
      text,
      left: Math.min(Math.max(rect.left + rect.width / 2, inset), window.innerWidth - inset),
      top: below ? rect.bottom + 6 : rect.top - 6,
      below,
    });
  }

  // Keep the hint on its option while the list scrolls; drop it once hidden.
  function moveHint() {
    if (!hint) return;
    const list = listRef.current?.getBoundingClientRect();
    const rect = hint.element.getBoundingClientRect();
    const visible = list && rect.bottom > list.top && rect.top < list.bottom;
    showHint(visible ? hint.option : null, hint.element);
  }

  function selectOption(option, element) {
    if (option?.lockedReason) showHint(option, element);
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
    if (activeGroup && (event.key === 'ArrowLeft' || event.key === 'Backspace')) {
      event.preventDefault();
      leaveGroup();
      return;
    }
    if (event.target.closest('.single-dropdown-series, .single-dropdown-group-back')) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        focusItem(activeIndex);
      }
      return;
    }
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
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      if (event.key === 'Tab' && !(event.shiftKey && isZexi)) setIsOpen(false);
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
    focusItem(nextIndex);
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
        aria-description={triggerDescription}
        aria-describedby={[describedBy, selectedOption?.riskHint && menuId + '-risk'].filter(Boolean).join(' ') || undefined}
        aria-expanded={isOpen}
        aria-haspopup={grouped ? 'menu' : 'listbox'}
        aria-label={`${label}：${selectedOption?.label || ''}`}
        className="single-dropdown-trigger"
        disabled={disabled}
        onClick={() => (isOpen ? setIsOpen(false) : openMenu())}
        onMouseEnter={!isOpen && selectedOption?.riskHint ? (event) => showHint(selectedOption, event.currentTarget) : undefined}
        onMouseLeave={!isOpen && selectedOption?.riskHint ? () => setHint(null) : undefined}
        onFocus={!isOpen && selectedOption?.riskHint ? (event) => {
          if (event.currentTarget.matches(':focus-visible')) showHint(selectedOption, event.currentTarget);
        } : undefined}
        onBlur={!isOpen && selectedOption?.riskHint ? () => setHint(null) : undefined}
        onKeyDown={handleTriggerKeyDown}
        ref={triggerRef}
        title={selectedOption?.riskHint ? undefined : [`${label}：${selectedOption?.label || ''}`, triggerDescription].filter(Boolean).join('\n')}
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
        <strong>{selectedOption?.triggerLabel ?? (selectedOption?.series ? selectedOption.menuLabel : selectedOption?.label)}</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>

      {selectedOption?.riskHint && <span className="sr-only" id={menuId + '-risk'}>{selectedOption.riskHint}</span>}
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
          role={grouped && !activeGroup ? 'menu' : isZexi ? 'group' : 'listbox'}
          data-group={activeGroup?.key}
        >
          <div className="single-dropdown-sheet-title" aria-hidden="true">{menuTitle}</div>
          {activeGroup ? (
            <button className="single-dropdown-group-back" onClick={leaveGroup} type="button">
              <ChevronLeft size={15} />
              <strong>
                {isZexi ? <img alt="" src={providerLogos.zexi} /> : null}
                {activeGroup.label}
              </strong>
              <small>{isZexi
                ? `${groupRows.filter((row) => !row.disabled).length} 款可选 · 共 ${groupRows.length} 款`
                : activeGroup.description}</small>
            </button>
          ) : null}
          {seriesFilters.length > 1 ? (
            <div className="single-dropdown-series" role="group" aria-label="模型系列">
              {[null, ...seriesFilters].map((entry) => (
                <button
                  key={entry?.key || 'all'}
                  aria-pressed={series === entry}
                  onClick={() => {
                    setSeries(entry);
                    setActiveIndex(0);
                    listRef.current.scrollTop = 0;
                  }}
                  type="button"
                >
                  {entry?.label || '全部'}
                </button>
              ))}
            </div>
          ) : null}
          <div
            aria-label={isZexi ? menuTitle : undefined}
            className="single-dropdown-option-list"
            key={activeGroup?.key}
            onScroll={moveHint}
            ref={listRef}
            role={isZexi ? 'listbox' : undefined}
          >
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
                    <em>{available > 0 ? `${available} 款可选` : groupOptions.some((option) => option.lockedReason) ? '维护中' : '已下架'}</em>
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
                  data-status={option.status}
                  className={`single-dropdown-option ${isSelected ? 'selected' : ''} ${option.lockedReason ? 'is-locked' : ''}`}
                  key={item.key}
                  onBlur={option.lockedReason || option.riskHint ? () => setHint(null) : undefined}
                  onClick={(event) => selectOption(option, event.currentTarget)}
                  onFocus={(event) => { setActiveIndex(index); showHint(option, event.currentTarget); }}
                  onMouseEnter={(event) => showHint(option, event.currentTarget)}
                  onMouseLeave={option.lockedReason || option.riskHint ? () => setHint(null) : undefined}
                  ref={(node) => { optionRefs.current[index] = node; }}
                  role="option"
                  tabIndex={activeIndex === index ? 0 : -1}
                  type="button"
                >
                  <SingleDropdownVisual option={option} type={type} />
                  {option.description ? (
                    <span className="single-dropdown-option-copy">
                      {optionLabel}
                      <small id={descriptionId}>{option.description}
                        {option.riskHint && <span className="sr-only">{option.riskHint}</span>}
                      </small>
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
      {hint && (hint.trigger ? !isOpen && selectedOption?.value === hint.option.value : isOpen) ? createPortal(
        <div
          className={`single-dropdown-lock-hint${hint.below ? ' is-below' : ''}${hint.option.riskHint ? ' is-risk' : ''}`}
          role="tooltip"
          style={{ left: hint.left, top: hint.top }}
        >
          {hint.option.riskHint ? <AlertTriangle size={14} aria-hidden="true" /> : <Lock size={12} aria-hidden="true" />}
          {hint.text}
        </div>, document.body) : null}
    </div>
  );
}
