import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ArrowDown, Eye, History, Loader2, RotateCcw } from 'lucide-react';
import { getTaskTypeOption, modelDisplayName, taskMediaKind } from '../../config/creation';
import usePresence from '../../hooks/usePresence';
import { activeRunStatuses, runStatusLabels } from '../../utils/appConstants';
import { formatNumber } from '../../utils/formatters';
import { formatGenerationError } from '../../utils/generationErrors';
import { motionReduced } from '../../utils/motionPreference';
import { formatProjectDuration, formatProjectTime } from '../../utils/queueFormat';
import RunMedia from '../RunMedia';
import { ComposerImageIcon, ComposerVideoIcon } from '../StudioIcons';

const SCROLL_UP_THRESHOLD_PX = 64;

function inferTaskType(run) {
  if (run?.taskType) return run.taskType;
  return (run?.imageIds || []).length > 0 ? 'multimodal2video' : 'text2video';
}

function getTimeGreeting() {
  const hour = new Date().getHours();
  if (hour < 6) return '凌晨好';
  if (hour < 12) return '上午好';
  if (hour < 18) return '下午好';
  return '晚上好';
}

function TimelineThumb({ run, token }) {
  const [coverFailed, setCoverFailed] = useState(false);
  const scene = run.scenes?.[0];
  const taskType = inferTaskType(run);
  const mediaKind = run.mediaType || taskMediaKind(taskType);
  const fallbackSrc = mediaKind === 'image'
    ? (scene?.mediaUrls?.[0] || run.finalVideoUrl || scene?.videoUrl || '')
    : (run.finalVideoUrl || scene?.videoUrl || scene?.mediaUrls?.[0] || '');

  if (run.previewUrl && !coverFailed) {
    return (
      <img
        alt=""
        decoding="async"
        loading="lazy"
        onError={() => setCoverFailed(true)}
        src={run.previewUrl}
      />
    );
  }
  if (fallbackSrc) {
    return (
      <RunMedia
        iconSize={22}
        kind={mediaKind}
        preview
        runId={run.id}
        src={fallbackSrc}
        token={token}
      />
    );
  }
  const Icon = mediaKind === 'image' ? ComposerImageIcon : ComposerVideoIcon;
  return (
    <span className="dt-timeline-placeholder" aria-hidden="true">
      {activeRunStatuses.has(run.status) ? <Loader2 className="spin" size={20} /> : <Icon size={22} />}
    </span>
  );
}

function TimelineRunCard({
  run,
  customTitle = '',
  token,
  disabled,
  restoring,
  onOpenProject,
  onRestoreProject,
}) {
  const taskType = inferTaskType(run);
  const taskOption = getTaskTypeOption(taskType);
  const mediaKind = run.mediaType || taskMediaKind(taskType);
  const title = customTitle?.trim() || run.idea?.trim() || taskOption.label;
  const modelLabel = run.jimengModel ? modelDisplayName(taskType, run.jimengModel) : '';
  const failureReason = run.status === 'failed'
    ? run.scenes?.find((scene) => scene.status === 'failed' && scene.error)?.error || ''
    : '';
  const metaParts = [
    taskOption.label,
    modelLabel,
    run.ratio || (run.width && run.height ? `${run.width}×${run.height}` : ''),
    run.resolution || '',
    mediaKind === 'video'
      ? (run.duration ? formatProjectDuration(run.duration) : '')
      : (Number(run.generateNum) > 1 ? `${run.generateNum} 张` : ''),
  ].filter(Boolean);
  const timeLabel = formatProjectTime(run.createdAt || run.updatedAt);

  return (
    <article className="dt-timeline-item" data-run-id={run.id}>
      <button
        type="button"
        className="dt-timeline-thumb"
        aria-label={`查看「${title}」`}
        onClick={() => onOpenProject(run)}
      >
        <TimelineThumb key={`${run.id}:${run.previewUrl || ''}`} run={run} token={token} />
      </button>
      <div className="dt-timeline-body">
        <div className="dt-timeline-meta">
          <span className="dt-timeline-tags">{metaParts.join(' · ')}</span>
          <span className="dt-timeline-right">
            {run.status !== 'completed' ? (
              <em className={`single-run-status ${run.status}`}>
                {run.autoRetry?.enabled && run.status === 'failed'
                  ? '等待重试'
                  : (runStatusLabels[run.status] || run.status)}
              </em>
            ) : null}
            {timeLabel ? <time>{timeLabel}</time> : null}
          </span>
        </div>
        <button
          type="button"
          className="dt-timeline-title"
          title={title}
          onClick={() => onOpenProject(run)}
        >
          {title}
        </button>
        {failureReason ? (
          <p className="dt-timeline-error">
            {formatGenerationError(failureReason)}
            {run.creditRefundedAt && Number(run.creditRefund) > 0
              ? `（已退 ${formatNumber(run.creditRefund)} 积分）`
              : ''}
          </p>
        ) : null}
        <div className="dt-timeline-actions">
          <button type="button" className="dt-timeline-btn" onClick={() => onOpenProject(run)}>
            <Eye size={13} aria-hidden="true" />
            <span>查看</span>
          </button>
          <button
            type="button"
            className="dt-timeline-btn"
            disabled={disabled || restoring}
            onClick={() => onRestoreProject(run)}
          >
            {restoring ? <Loader2 className="spin" size={13} aria-hidden="true" /> : <RotateCcw size={13} aria-hidden="true" />}
            <span>{restoring ? '恢复中…' : '编辑重做'}</span>
          </button>
        </div>
      </div>
    </article>
  );
}

export default function DesktopCanvas({
  userName = '',
  token = '',
  activeRunId = '',
  activeResult = null,
  historyRuns = [],
  customTitles = {},
  historyTotal = null,
  scrollSignal = null,
  restoringProjectId = '',
  disabled = false,
  onOpenProject,
  onRestoreProject,
  onShowAllHistory,
}) {
  const scrollRef = useRef(null);
  const contentRef = useRef(null);
  const activeStageRef = useRef(null);
  const jumpRef = useRef(null);
  const userScrolledUpRef = useRef(false);
  const programmaticScrollRef = useRef(null);
  const [showJumpBottom, setShowJumpBottom] = useState(false);

  const hasActiveResult = Boolean(activeResult);
  const jumpPresence = usePresence(hasActiveResult && showJumpBottom, jumpRef);
  const feedRuns = useMemo(() => {
    const filtered = hasActiveResult && activeRunId
      ? historyRuns.filter((run) => run.id !== activeRunId)
      : historyRuns;
    return [...filtered].sort((left, right) => (
      Number(left.createdAt || left.updatedAt || 0) - Number(right.createdAt || right.updatedAt || 0)
    ));
  }, [activeRunId, hasActiveResult, historyRuns]);

  const hasMoreHistory = (Number(historyTotal) > historyRuns.length) || historyRuns.length >= 20;
  const greeting = getTimeGreeting();
  const displayName = userName?.trim() || '创作者';

  const computeAnchorTop = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return 0;
    const maxScroll = Math.max(0, el.scrollHeight - el.clientHeight);
    if (!hasActiveResult || !activeStageRef.current) return maxScroll;
    return Math.max(0, Math.min(maxScroll, activeStageRef.current.offsetTop - 16));
  }, [hasActiveResult]);

  const cancelProgrammaticScroll = useCallback(() => {
    if (!programmaticScrollRef.current) return;
    window.clearTimeout(programmaticScrollRef.current.timer);
    programmaticScrollRef.current = null;
  }, []);

  const scrollToAnchor = useCallback((behavior = 'auto') => {
    const el = scrollRef.current;
    if (!el) return;
    const target = computeAnchorTop();
    userScrolledUpRef.current = false;
    setShowJumpBottom(false);
    cancelProgrammaticScroll();
    if (behavior === 'smooth' && !motionReduced()) {
      const timer = window.setTimeout(() => {
        programmaticScrollRef.current = null;
      }, 650);
      programmaticScrollRef.current = { target, timer };
      el.scrollTo({ top: target, behavior: 'smooth' });
    } else {
      el.scrollTop = target;
    }
  }, [cancelProgrammaticScroll, computeAnchorTop]);

  const handleScroll = useCallback(() => {
    const el = scrollRef.current;
    if (!el) return;
    if (!hasActiveResult) {
      userScrolledUpRef.current = false;
      setShowJumpBottom(false);
      return;
    }
    const pending = programmaticScrollRef.current;
    if (pending) {
      if (Math.abs(el.scrollTop - pending.target) <= 4) {
        cancelProgrammaticScroll();
      } else {
        return;
      }
    }
    const anchor = computeAnchorTop();
    const scrolledUp = el.scrollTop < anchor - SCROLL_UP_THRESHOLD_PX;
    userScrolledUpRef.current = scrolledUp;
    setShowJumpBottom(scrolledUp);
  }, [cancelProgrammaticScroll, computeAnchorTop, hasActiveResult]);

  useLayoutEffect(() => {
    if (!userScrolledUpRef.current) {
      const el = scrollRef.current;
      if (el) el.scrollTop = computeAnchorTop();
    }
  }, [feedRuns.length, hasActiveResult, activeRunId, computeAnchorTop]);

  useEffect(() => {
    const scrollEl = scrollRef.current;
    const contentEl = contentRef.current;
    if (!scrollEl || !contentEl || typeof ResizeObserver !== 'function') return undefined;
    const observer = new ResizeObserver(() => {
      if (!userScrolledUpRef.current && !programmaticScrollRef.current) {
        scrollEl.scrollTop = computeAnchorTop();
      }
    });
    observer.observe(scrollEl);
    observer.observe(contentEl);
    return () => observer.disconnect();
  }, [computeAnchorTop]);

  const scrollSignalId = scrollSignal?.id || 0;
  const scrollSignalSmooth = Boolean(scrollSignal?.smooth);
  useEffect(() => {
    if (!scrollSignalId) return;
    scrollToAnchor(scrollSignalSmooth ? 'smooth' : 'auto');
  }, [scrollSignalId, scrollSignalSmooth, scrollToAnchor]);

  useEffect(() => cancelProgrammaticScroll, [cancelProgrammaticScroll]);

  return (
    <div className="dt-stage-wrap">
      <div
        className="dt-stage-scroll"
        ref={scrollRef}
        onScroll={handleScroll}
        onWheel={cancelProgrammaticScroll}
        onTouchStart={cancelProgrammaticScroll}
      >
        <div className="dt-stage-content" ref={contentRef}>
          {hasActiveResult && feedRuns.length > 0 ? (
            <section className="dt-timeline" aria-label="历史任务流">
              {hasMoreHistory && onShowAllHistory ? (
                <div className="dt-timeline-more">
                  <button type="button" onClick={() => onShowAllHistory()}>
                    <History size={13} aria-hidden="true" />
                    <span>在「任务记录」中查看全部历史</span>
                  </button>
                </div>
              ) : null}
              {feedRuns.map((run) => (
                <TimelineRunCard
                  key={run.id}
                  run={run}
                  customTitle={customTitles?.[run.id] || ''}
                  token={token}
                  disabled={disabled}
                  restoring={restoringProjectId === run.id}
                  onOpenProject={onOpenProject}
                  onRestoreProject={onRestoreProject}
                />
              ))}
            </section>
          ) : null}

          {feedRuns.length > 0 && hasActiveResult ? (
            <div className="dt-timeline-divider" role="separator" aria-label="当前任务分隔">
              <span>以上为历史记录 · 当前任务</span>
            </div>
          ) : null}

          {hasActiveResult ? (
            <div className="dt-active-stage" ref={activeStageRef}>
              {activeResult}
            </div>
          ) : (
            <section className="dt-welcome" aria-labelledby="dt-canvas-title">
              <div className="dt-welcome-heading">
                <img className="dt-welcome-mark" src="/dreamina-logo-192.png" alt="" width="30" height="30" draggable="false" />
                <h1 id="dt-canvas-title">{greeting}，{displayName}</h1>
              </div>
            </section>
          )}
        </div>
      </div>

      {jumpPresence.rendered ? (
        <button
          ref={jumpRef}
          type="button"
          className="dt-jump-bottom"
          data-state={jumpPresence.state}
          inert={jumpPresence.closing || undefined}
          onClick={() => scrollToAnchor('smooth')}
        >
          <ArrowDown size={14} aria-hidden="true" />
          <span>回到当前任务</span>
        </button>
      ) : null}
    </div>
  );
}
