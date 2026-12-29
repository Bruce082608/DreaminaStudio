import { useMemo } from 'react';
import {
  AlertTriangle, ChevronRight, CircleCheck, Loader2, RotateCcw,
} from 'lucide-react';
import useLiveProgress from '../hooks/useLiveProgress';
import { getTaskTypeOption, modelDisplayName } from '../config/creation';
import { activeRunStatuses, runStageLabel, runStatusLabels } from '../utils/appConstants';
import { formatProjectDuration } from '../utils/queueFormat';
import { formatGenerationError } from '../utils/generationErrors';
import { ComposerImageIcon, ComposerVideoIcon, StudioCreateIcon } from './StudioIcons';

const RECENT_LIMIT = 6;

function relativeTime(seconds) {
  const value = Number(seconds) || 0;
  if (!value) return '';
  const diff = Date.now() / 1000 - value;
  if (diff < 60) return '刚刚';
  if (diff < 3600) return `${Math.floor(diff / 60)} 分钟前`;
  const date = new Date(value * 1000);
  const time = date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit', hour12: false });
  if (new Date().toDateString() === date.toDateString()) return `今天 ${time}`;
  return `${date.getMonth() + 1}月${date.getDate()}日 ${time}`;
}

function isInFlight(run) {
  return activeRunStatuses.has(run.status) || Boolean(run.autoRetry?.enabled && run.status === 'failed');
}

function queueLine(run) {
  const queue = run.officialQueue || run.queue;
  if (run.status !== 'queued' && queue?.status !== 'queued') return '';
  const position = Number(queue?.position);
  return Number.isInteger(position) && position > 0 ? `排队第 ${position} 位` : '';
}

function TaskCard({ run, onOpen }) {
  const inFlight = isInFlight(run);
  const progress = useLiveProgress(run, run.progress);
  const option = getTaskTypeOption(run.taskType);
  const isImage = (run.mediaType || option.kind) === 'image';
  const MediaIcon = isImage ? ComposerImageIcon : ComposerVideoIcon;
  const failed = run.status === 'failed';
  const retrying = failed && run.autoRetry?.enabled;
  const meta = [
    modelDisplayName(run.taskType, run.jimengModel),
    run.ratio,
    isImage ? (run.generateNum > 1 ? `${run.generateNum} 张` : '') : (run.duration ? formatProjectDuration(run.duration) : ''),
  ].filter(Boolean).join(' · ');
  const stage = retrying
    ? `等待重新提交${run.autoRetry?.attempts ? ` · 已重试 ${run.autoRetry.attempts} 次` : ''}`
    : queueLine(run) || runStageLabel(run.stage, run.mediaType) || runStatusLabels[run.status] || '';

  return (
    <li>
      <button className={`mobile-task-card is-${run.status} ${inFlight ? 'is-live' : ''}`} type="button" onClick={() => onOpen(run)}>
        <span className="mobile-task-cover" aria-hidden="true">
          {run.previewUrl ? <img alt="" decoding="async" loading="lazy" src={run.previewUrl} /> : <MediaIcon size={22} />}
          {inFlight ? <Loader2 className="spin mobile-task-cover-spinner" size={16} /> : null}
        </span>
        <span className="mobile-task-body">
          <span className="mobile-task-title">{run.idea?.trim() || option.label}</span>
          <span className="mobile-task-meta">{option.label}{meta ? ` · ${meta}` : ''}</span>
          {inFlight && !retrying ? (
            <span className="mobile-task-progress">
              <span className="progress-track is-active"><span style={{ width: `${progress}%` }} /></span>
              <strong>{Math.floor(progress)}%</strong>
            </span>
          ) : null}
          <span className={`mobile-task-state ${failed && !retrying ? 'is-danger' : ''}`}>
            {retrying ? <RotateCcw size={13} aria-hidden="true" />
              : failed ? <AlertTriangle size={13} aria-hidden="true" />
                : run.status === 'completed' ? <CircleCheck size={13} aria-hidden="true" /> : null}
            <span>{inFlight || failed ? stage : runStatusLabels[run.status] || stage}</span>
            <em>{relativeTime(run.createdAt)}</em>
          </span>
          {failed && <span className="mobile-task-failure">{formatGenerationError(
            run.scenes?.find(scene => scene.error)?.error || run.error,
          )}</span>}
        </span>
        <ChevronRight className="mobile-task-chevron" size={18} aria-hidden="true" />
      </button>
    </li>
  );
}

/**
 * Phone 任务 tab: runs still in progress with live progress bars, then the
 * runs that finished during this visit. The full history follows below it.
 */
export default function MobileTaskList({ projects, loading, onOpen, onCreate }) {
  const { inFlight, recent } = useMemo(() => {
    const sorted = [...projects].sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0));
    return {
      inFlight: sorted.filter(isInFlight),
      recent: sorted.filter((run) => !isInFlight(run)).slice(0, RECENT_LIMIT),
    };
  }, [projects]);

  return (
    <section className="mobile-tasks" aria-labelledby="mobile-tasks-title">
      <div className="mobile-tasks-heading">
        <h2 id="mobile-tasks-title">进行中</h2>
        <span>{inFlight.length} 个任务</span>
      </div>
      {inFlight.length > 0 ? (
        <ul className="mobile-task-list">
          {inFlight.map((run) => <TaskCard key={run.id} run={run} onOpen={onOpen} />)}
        </ul>
      ) : (
        <div className="mobile-tasks-empty">
          {loading ? <Loader2 className="spin" size={20} /> : <StudioCreateIcon size={22} />}
          <p>{loading ? '正在读取任务…' : '没有正在生成的任务'}</p>
          {!loading ? <button type="button" onClick={onCreate}>去创作</button> : null}
        </div>
      )}
      {recent.length > 0 ? (
        <>
          <div className="mobile-tasks-heading">
            <h2>刚刚结束</h2>
          </div>
          <ul className="mobile-task-list">
            {recent.map((run) => <TaskCard key={run.id} run={run} onOpen={onOpen} />)}
          </ul>
        </>
      ) : null}
    </section>
  );
}
