import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { Check, ChevronDown, ChevronLeft, ChevronRight, Clock3, LogOut, Shield, UserRound, Workflow, Zap } from 'lucide-react';
import { formatQueueNumber, isOfficialQueueInfo, providerQueueLabels } from '../../utils/queueFormat';
import { isAdminRole } from '../../utils/roles';
import { providerLogos } from './providerLogos';

export function WorkspaceAccountMenu({ auth, onShowAdmin, onShowProfile, onLogout }) {
  const [isOpen, setIsOpen] = useState(false);
  const menuRef = useRef(null);
  const triggerRef = useRef(null);
  const menuId = useId();
  const displayName = auth?.user?.name || '账户';
  const initial = Array.from(displayName)[0] || 'D';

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
      {isOpen ? (
        <div className="workspace-account-menu" id={menuId} role="menu">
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

function ProviderQueueStatus({ queue, labels }) {
  const upstream = String(queue.phase || '').endsWith('_upstream');
  const hasPosition = !upstream && Number.isInteger(queue.position) && queue.position > 0;
  const processing = queue.status === 'processing' || (upstream && ['running', 'claimed'].includes(queue.status));
  const statusLabel = processing
    ? labels.processing
    : queue.status === 'retrying' ? '等待重试' : upstream ? labels.upstream : labels.queued;
  const waitSeconds = Number(queue.estimatedWaitSeconds);
  return (
    <div className={`live-queue-status ${queue.status} studio`} aria-live="polite" aria-label={`${labels.name}实时状态`}>
      <div className="live-queue-head">
        <span><Workflow size={15} />{labels.name}</span>
        <small>{statusLabel}</small>
      </div>
      <div className="live-queue-primary">
        {hasPosition ? (
          <strong>
            <span>{formatQueueNumber(queue.position)}</span>
            <i>/</i>
            <span>{formatQueueNumber(queue.total)}</span>
          </strong>
        ) : (
          <strong className="queue-processing-label">{statusLabel}</strong>
        )}
        <em>
          <Clock3 size={14} />
          {hasPosition && Number.isFinite(waitSeconds) && waitSeconds > 0
            ? `预计约 ${Math.max(1, Math.round(waitSeconds / 60))} 分钟后开始`
            : '按条计价，不占即梦队列'}
        </em>
      </div>
      <div className="live-queue-meta">
        {hasPosition ? <span>通道位次 {formatQueueNumber(queue.position)}/{formatQueueNumber(queue.total)}</span> : null}
        {Number.isInteger(queue.concurrency) ? <span>{formatQueueNumber(queue.concurrency)} 路并发</span> : null}
        {queue.runActive > 0 ? <span>任务生成中</span> : null}
      </div>
    </div>
  );
}

export function LiveQueueStatus({ queue }) {
  if (!queue) return null;
  const provider = providerQueueLabels(queue);
  if (provider) return <ProviderQueueStatus queue={queue} labels={provider} />;

  const isUpstreamOfficialQueue = queue.source === 'jimeng_cli_upstream'
    || queue.phase === 'jimeng_official_upstream';
  const isOfficialQueue = isOfficialQueueInfo(queue);
  const isDirectSubmission = queue.phase === 'direct_submission';
  const hasPosition = Number.isInteger(queue.position) && queue.position > 0;
  const hasStudioUserCount = !isOfficialQueue && !isDirectSubmission
    && Number.isInteger(queue.usersAhead) && queue.usersAhead >= 0;
  const phaseLabel = isUpstreamOfficialQueue
    ? '前序任务 · 即梦官方排队'
    : isOfficialQueue
    ? '即梦官方排队'
    : isDirectSubmission ? '模型并发提交' : '站内任务调度';
  const statusLabel = isUpstreamOfficialQueue
    ? '等待前序任务'
    : isOfficialQueue
    ? queue.status === 'processing' ? '官方生成中' : '官方排队中'
    : queue.status === 'processing'
      ? '正在处理'
      : queue.status === 'retrying'
        ? '等待重试'
        : isDirectSubmission ? '正在提交' : '等待调度';
  const runPending = Number(queue.runQueued || 0) + Number(queue.runRetrying || 0);

  return (
    <div
      className={`live-queue-status ${queue.status} ${isUpstreamOfficialQueue ? 'upstream' : ''} ${isOfficialQueue ? 'official' : 'studio'}`}
      aria-live="polite"
      aria-label={`${phaseLabel}实时状态`}
    >
      <div className="live-queue-head">
        <span><Workflow size={15} />{phaseLabel}</span>
        <small>{statusLabel}</small>
      </div>
      <div className="live-queue-primary">
        {hasStudioUserCount ? (
          <strong className="queue-people-ahead">
            <span>{formatQueueNumber(queue.usersAhead)}</span>
            <i>人排在前面</i>
          </strong>
        ) : hasPosition ? (
          <strong>
            <span>{formatQueueNumber(queue.position)}</span>
            <i>/</i>
            <span>{formatQueueNumber(queue.total)}</span>
          </strong>
        ) : (
          <strong className="queue-processing-label">
            {isOfficialQueue
              ? '即梦官方处理中'
              : queue.status === 'processing' ? '正在处理'
                : queue.status === 'retrying' ? '等待重试'
                  : isDirectSubmission ? '正在提交即梦' : '等待调度'}
          </strong>
        )}
        <em>
          <Clock3 size={14} />
          {isOfficialQueue
            ? isUpstreamOfficialQueue ? '等待前序任务释放账号' : '官方任务已受理'
            : isDirectSubmission
              ? '独立提交，不占普通模型队列'
            : queue.status === 'processing'
              ? '已进入执行阶段'
              : '等待再次调度'}
        </em>
      </div>
      <div className="live-queue-meta">
        {isOfficialQueue && hasPosition ? (
          <span>
            {isUpstreamOfficialQueue ? '当前占用账号的任务前方' : '即梦官方前方'}
            {' '}{formatQueueNumber(queue.tasksAhead)} 个任务
          </span>
        ) : null}
        {!isOfficialQueue && hasPosition ? (
          <span>站内任务位次 {formatQueueNumber(queue.position)}/{formatQueueNumber(queue.total)}</span>
        ) : null}
        {!isOfficialQueue && Number.isInteger(queue.concurrency) ? (
          <span>{formatQueueNumber(queue.concurrency)} 路并发</span>
        ) : null}
        {runPending > 0 && !isDirectSubmission ? <span>本任务等待调度</span> : null}
        {queue.runActive > 0 ? <span>任务生成中</span> : null}
      </div>
    </div>
  );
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

  return (
    <span className={`single-dropdown-option-visual ${type}`} aria-hidden="true">
      <Zap size={15} />
    </span>
  );
}

export function SingleDropdownControl({
  align = 'start',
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
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const menuRef = useRef(null);
  const optionRefs = useRef([]);
  const listRef = useRef(null);
  const menuId = useId();
  const selectedIndex = Math.max(options.findIndex((option) => option.value === value), 0);
  const selectedOption = options[selectedIndex] || options[0];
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
    const menu = menuRef.current;
    const trigger = triggerRef.current;
    const placeMenu = () => {
      const { top, bottom } = trigger.getBoundingClientRect();
      const below = window.innerHeight - bottom;
      const list = listRef.current;
      const desiredHeight = menu.offsetHeight + list.scrollHeight - list.clientHeight;
      const above = below < desiredHeight + 16 && top > below;
      menu.dataset.placement = above ? 'above' : 'below';
      menu.style.setProperty('--dropdown-available-height', `${Math.max(0, (above ? top : below) - 16)}px`);
    };
    placeMenu();
    window.addEventListener('resize', placeMenu);
    window.addEventListener('scroll', placeMenu, { passive: true });
    return () => {
      window.removeEventListener('resize', placeMenu);
      window.removeEventListener('scroll', placeMenu);
    };
  }, [isOpen, view]);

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
    const index = Math.max(visibleGroups.findIndex((group) => group.key === view), 0);
    setView(null);
    focusItem(index);
  }

  function selectOption(option) {
    if (!option || option.disabled) return;
    onChange(option.value);
    setIsOpen(false);
    requestAnimationFrame(() => triggerRef.current?.focus());
  }

  function activateItem(item) {
    if (!item) return;
    if (item.kind === 'group') enterGroup(item.group);
    else selectOption(item.option);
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
      className={`single-toolbar-control single-dropdown-control is-${type} ${isOpen ? 'is-open' : ''}`}
      ref={controlRef}
    >
      <button
        aria-controls={menuId}
        aria-expanded={isOpen}
        aria-haspopup={grouped ? 'menu' : 'listbox'}
        aria-label={`${label}：${selectedOption?.label || ''}`}
        className="single-dropdown-trigger"
        disabled={disabled}
        onClick={() => (isOpen ? setIsOpen(false) : openMenu())}
        onKeyDown={handleTriggerKeyDown}
        ref={triggerRef}
        type="button"
      >
        <Icon className="single-dropdown-trigger-icon" size={15} />
        <span>{label}</span>
        <strong>{selectedOption?.label}</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>

      {isOpen ? (
        // Shown only when the menu is a bottom sheet on phones. It lives inside
        // the control, so a tap on it closes the menu without reaching the page.
        <div aria-hidden="true" className="single-dropdown-sheet-backdrop" onClick={() => setIsOpen(false)} />
      ) : null}
      {isOpen ? (
        <div
          aria-label={menuTitle}
          className={`single-dropdown-menu single-choice-menu ${type} align-${align} ${grouped ? 'is-grouped' : ''}`}
          id={menuId}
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
          <div className="single-dropdown-option-list" ref={listRef}>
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
                    <em>{available > 0 ? `${groupOptions.length} 款` : '已下架'}</em>
                    <ChevronRight className="single-dropdown-group-chevron" size={15} />
                  </button>
                );
              }
              const { option } = item;
              const isSelected = option.value === value;
              return (
                <button
                  aria-selected={isSelected}
                  aria-disabled={option.disabled || undefined}
                  className={`single-dropdown-option ${isSelected ? 'selected' : ''}`}
                  key={item.key}
                  onClick={() => selectOption(option)}
                  onFocus={() => setActiveIndex(index)}
                  ref={(node) => { optionRefs.current[index] = node; }}
                  role="option"
                  tabIndex={activeIndex === index ? 0 : -1}
                  type="button"
                >
                  <SingleDropdownVisual option={option} type={type} />
                  <strong className="single-dropdown-option-label">{activeGroup ? option.menuLabel || option.label : option.label}</strong>
                  {option.meta ? <em>{option.meta}</em> : null}
                  {isSelected ? <Check className="single-dropdown-check" size={15} /> : null}
                </button>
              );
            })}
          </div>
        </div>
      ) : null}
    </div>
  );
}
