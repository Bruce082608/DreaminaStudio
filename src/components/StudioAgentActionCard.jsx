import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  Ban,
  Check,
  CirclePause,
  Clapperboard,
  ExternalLink,
  ImageIcon,
  BotMessageSquare,
  ListChecks,
  Loader2,
  PencilLine,
  RotateCcw,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { formatGenerationError } from '../utils/generationErrors';
import { ReferenceTile } from './StudioAgentMedia';

const POLL_INTERVAL_MS = 4000;
const ACTIVE_RUN_STATUSES = new Set(['queued', 'generating', 'reconciling']);

const PLAN_STATUS = {
  pending: { label: '待确认', tone: 'pending' },
  running: { label: '生成中', tone: 'running' },
  partial: { label: '已暂停', tone: 'paused' },
  completed: { label: '已完成', tone: 'done' },
  failed: { label: '失败', tone: 'failed' },
  dismissed: { label: '已取消', tone: 'muted' },
  superseded: { label: '已被新方案替换', tone: 'muted' },
};

const CHANGE_STATUS = {
  pending: { label: '待确认', tone: 'pending' },
  running: { label: '处理中', tone: 'running' },
  completed: { label: '已完成', tone: 'done' },
  partial: { label: '部分完成', tone: 'paused' },
  failed: { label: '失败', tone: 'failed' },
  dismissed: { label: '已取消', tone: 'muted' },
};

const RUN_STATUS_LABELS = {
  queued: '排队中',
  generating: '生成中',
  reconciling: '同步结果中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

function needsPolling(view) {
  if (!view) return false;
  if (view.status === 'running') return true;
  return (view.shots || []).some((shot) => shot.run && ACTIVE_RUN_STATUSES.has(shot.run.status));
}

const OUTCOME_LABELS = { succeeded: '成功', failed: '失败', cancelled: '已取消' };

function shotStatusText(shot) {
  if (shot.run) {
    const label = RUN_STATUS_LABELS[shot.run.status] || shot.run.status;
    if (shot.run.status === 'generating' && typeof shot.run.progress === 'number') return `${label} ${shot.run.progress}%`;
    if (shot.run.status === 'failed') return formatGenerationError(shot.run.error);
    return label;
  }
  if (shot.status === 'failed') return shot.error ? formatGenerationError(shot.error) : '未提交';
  return shot.attempt > 1 ? '等待重新生成' : '待生成';
}

function ShotHistory({ history }) {
  if (!history?.length) return null;
  return (
    <details className="agent-plan-history">
      <summary>之前的 {history.length} 次尝试</summary>
      <ol>
        {history.map((item) => (
          <li key={item.attempt}>
            <strong>第 {item.attempt} 次 · {OUTCOME_LABELS[item.outcome] || '未完成'}</strong>
            {item.error ? <small>{formatGenerationError(item.error)}</small> : null}
            {item.reason ? <small>调整原因：{item.reason}</small> : null}
            <p>{item.prompt}</p>
          </li>
        ))}
      </ol>
    </details>
  );
}

function shotMeta(shot) {
  return [
    shot.taskLabel,
    shot.model,
    shot.duration ? `${shot.duration} 秒` : '',
    shot.mediaType === 'image' && shot.generateNum > 1 ? `${shot.generateNum} 张` : '',
    shot.ratio,
    shot.resolution,
  ].filter(Boolean).join(' · ');
}

function PlanShot({ shot, number, token, canOpenShot, onOpenShot, onOpenRun, editable }) {
  const [expanded, setExpanded] = useState(false);
  const runState = shot.run?.status || (shot.status === 'failed' ? 'failed' : 'waiting');
  const ShotIcon = shot.mediaType === 'image' ? ImageIcon : Clapperboard;

  return (
    <li className={`agent-plan-shot ${runState}`}>
      <div className="agent-plan-shot-head">
        <span className="agent-plan-shot-index">{String(number).padStart(2, '0')}</span>
        <span className="agent-plan-shot-title">
          <strong>
            {shot.title}
            {shot.attempt > 1 ? <span className="agent-plan-attempt"><RotateCcw size={10} />第 {shot.attempt} 次</span> : null}
          </strong>
          <small><ShotIcon size={11} />{shotMeta(shot)}</small>
        </span>
        <em>{shot.credits} 积分</em>
      </div>
      {shot.attempt > 1 && shot.retryReason ? <p className="agent-plan-retry-reason">{shot.retryReason}</p> : null}
      <button
        type="button"
        className={`agent-plan-prompt ${expanded ? 'expanded' : ''}`}
        onClick={() => setExpanded((value) => !value)}
        aria-expanded={expanded}
        title={expanded ? '收起提示词' : '展开完整提示词'}
      >
        {shot.prompt}
      </button>
      {shot.references?.length ? (
        <div className="agent-plan-references">
          {shot.references.map((reference) => (
            <ReferenceTile
              key={`${reference.mediaType}-${reference.id}`}
              reference={reference}
              token={token}
              label={reference.role ? `@${reference.role}` : reference.name}
              compact
            />
          ))}
        </div>
      ) : null}
      <ShotHistory history={shot.history} />
      <div className="agent-plan-shot-foot">
        <span className={`agent-plan-shot-status ${runState}`}>
          {shot.run && ACTIVE_RUN_STATUSES.has(shot.run.status) ? <Loader2 className="spin" size={11} /> : null}
          {shotStatusText(shot)}
        </span>
        <span className="agent-plan-shot-actions">
          {shot.run ? (
            <button type="button" onClick={() => onOpenRun(shot.run.id)}>
              <ExternalLink size={12} />打开结果
            </button>
          ) : null}
          {editable ? (
            <button
              type="button"
              disabled={!canOpenShot}
              title={canOpenShot ? '把这个镜头的参数和素材填进左侧创作台，手动调整后再生成' : '当前任务生成中，暂时不能修改创作台'}
              onClick={() => onOpenShot(shot)}
            >
              <PencilLine size={12} />在创作台打开
            </button>
          ) : null}
        </span>
      </div>
    </li>
  );
}

function FollowUpNote({ view, busy, onToggleFollow }) {
  const maxRetries = view.maxAutoRetries ?? 50;
  const item = view.phase === 'references' ? '参考图' : '镜头';
  const nextStep = view.phase === 'references' ? '出图后将素材挂到分镜' : '持续跟进至交付';
  if (view.status === 'pending') {
    return (
      <label className="agent-follow-toggle">
        <input
          type="checkbox"
          checked={Boolean(view.autoFollow)}
          disabled={busy}
          onChange={(event) => onToggleFollow(event.target.checked)}
        />
        <span>
          失败的{item}按原提示词重试，每项最多 {maxRetries} 次。失败任务退回积分。{nextStep}。
        </span>
      </label>
    );
  }
  if (view.status !== 'running' && view.status !== 'partial') return null;
  return (
    <div className={`agent-follow-state ${view.autoFollow ? 'on' : ''}`}>
      <BotMessageSquare size={13} />
      <span>
        {!view.autoFollow ? '自动重试已关闭。已提交的任务会继续处理。'
          : view.status === 'partial' ? `自动跟进已暂停：${view.pauseReason || '请查看失败原因后继续生成。'}`
            : view.directorBusy ? 'AI 导演正在根据生成结果处理…'
            : `本轮${item}全部返回后会统一按原提示词重试失败任务，${nextStep}。`}
      </span>
      <button type="button" disabled={busy} onClick={() => onToggleFollow(!view.autoFollow)}>
        {view.autoFollow ? '停止自动重试' : '开启自动重试'}
      </button>
    </div>
  );
}

function PlanCard({ view, token, busy, error, onApprove, onDismiss, onToggleFollow, canOpenShot, onOpenShot, onOpenRun }) {
  const status = PLAN_STATUS[view.status] || PLAN_STATUS.pending;
  const shots = view.shots || [];
  const referencePhase = view.phase === 'references';
  const videoPhase = view.phase === 'video';
  const item = referencePhase ? '张参考图' : '个镜头';
  const submitted = shots.filter((shot) => shot.run).length;
  const remainingCredits = typeof view.remainingCredits === 'number'
    ? view.remainingCredits
    : shots.filter((shot) => !shot.run).reduce((sum, shot) => sum + shot.credits, 0);
  const balanceKnown = typeof view.creditBalance === 'number';
  const shortOfCredits = balanceKnown && view.creditBalance < remainingCredits;
  const decidable = view.status === 'pending' || view.status === 'partial';
  const continueLabel = referencePhase && shots.every((shot) => shot.state === 'succeeded') ? '重试导入' : '继续生成';
  const approveLabel = referencePhase ? '确认生图' : videoPhase ? '确认生成视频' : '确认并生成';
  const shotList = (items, editable) => (
    <ol className="agent-plan-shots">
      {items.map((shot, index) => (
        <PlanShot
          key={shot.index}
          shot={shot}
          number={index + 1}
          token={token}
          canOpenShot={canOpenShot}
          onOpenShot={onOpenShot}
          onOpenRun={onOpenRun}
          editable={editable}
        />
      ))}
    </ol>
  );

  return (
    <div className={`agent-action-card plan ${status.tone}`}>
      <header>
        <span className="agent-action-icon">{referencePhase ? <ImageIcon size={14} /> : <ListChecks size={14} />}</span>
        <span className="agent-action-title">
          <small>{referencePhase ? '生成参考图' : '制作方案'} · {shots.length} {item}</small>
          <strong>{view.title}</strong>
        </span>
        <em className={`agent-action-badge ${status.tone}`}>{status.label}</em>
      </header>
      {view.summary ? <p className="agent-plan-summary">{view.summary}</p> : null}
      {referencePhase && decidable ? (
        <p className="agent-action-note">出图后会自动挂到对应分镜。{view.videoShotCount} 个视频镜头将单独确认。</p>
      ) : null}
      {view.referenceShots?.length ? (
        <details className="agent-plan-assets">
          <summary>已生成并挂载 {view.referenceShots.length} 张参考图</summary>
          {shotList(view.referenceShots, false)}
        </details>
      ) : null}
      {shotList(shots, view.status !== 'superseded')}
      {view.status === 'partial' && view.pauseReason ? (
        <p className="agent-action-note warn"><CirclePause size={13} />已暂停：{formatUserError(view.pauseReason)}</p>
      ) : null}
      {view.status === 'running' && submitted < shots.length ? (
        <p className="agent-action-note"><Loader2 className="spin" size={13} />已提交 {submitted} / {shots.length} {item}，其余将自动排队提交。结果会出现在左侧历史记录里。</p>
      ) : null}
      {view.status === 'completed' ? (
        <p className="agent-action-note done">
          <Check size={13} />
          {view.delivered ? '全部镜头已生成成功，AI 导演已在对话里交付。' : '全部镜头已处理完毕，可在左侧历史记录中查看结果。'}
        </p>
      ) : null}
      <FollowUpNote view={view} busy={busy} onToggleFollow={onToggleFollow} />
      {error ? <p className="agent-action-note error" role="alert"><AlertTriangle size={13} />{formatUserError(error)}</p> : null}
      {decidable ? (
        <footer>
          <span className="agent-action-total">
            {view.status === 'partial' ? '还需' : '合计'} <strong>{remainingCredits}</strong> 积分
            {balanceKnown ? <small>余额 {view.creditBalance}</small> : null}
          </span>
          <button type="button" className="agent-action-secondary" disabled={busy} onClick={onDismiss}>
            不用了
          </button>
          <button
            type="button"
            className="agent-action-primary"
            disabled={busy || shortOfCredits}
            title={shortOfCredits ? '积分不足，请先充值' : ''}
            onClick={onApprove}
          >
            {busy ? <Loader2 className="spin" size={13} /> : <Sparkles size={13} />}
            {view.status === 'partial' ? continueLabel : `${approveLabel}（${remainingCredits} 积分）`}
          </button>
        </footer>
      ) : null}
      {decidable && shortOfCredits ? <p className="agent-action-note warn">积分不足，请先充值或让 AI 导演精简方案。</p> : null}
    </div>
  );
}

function RunChangeCard({ view, busy, error, onApprove, onDismiss, onOpenRun }) {
  const deleting = view.kind === 'delete_runs';
  const status = CHANGE_STATUS[view.status] || CHANGE_STATUS.pending;
  const Icon = deleting ? Trash2 : Ban;
  const resultLabels = { cancelled: '已取消', deleted: '已删除', failed: '未完成' };

  return (
    <div className={`agent-action-card change ${deleting ? 'danger' : ''} ${status.tone}`}>
      <header>
        <span className="agent-action-icon"><Icon size={14} /></span>
        <span className="agent-action-title">
          <small>{deleting ? '删除历史记录' : '取消排队任务'}</small>
          <strong>{view.runs.length} 个任务</strong>
        </span>
        <em className={`agent-action-badge ${status.tone}`}>{status.label}</em>
      </header>
      <ul className="agent-change-runs">
        {view.runs.map((run) => (
          <li key={run.runId}>
            <span>
              <strong>{run.idea || run.runId}</strong>
              <small>
                {[run.taskLabel, run.result ? resultLabels[run.result] : RUN_STATUS_LABELS[run.status]].filter(Boolean).join(' · ')}
                {run.error ? `：${formatGenerationError(run.error)}` : ''}
              </small>
            </span>
            {run.result !== 'deleted' && run.status ? (
              <button type="button" onClick={() => onOpenRun(run.runId)} aria-label="打开任务"><ExternalLink size={12} /></button>
            ) : null}
          </li>
        ))}
      </ul>
      {deleting && view.status === 'pending' ? (
        <p className="agent-action-note warn"><AlertTriangle size={13} />删除后记录和生成结果都无法恢复。</p>
      ) : null}
      {error ? <p className="agent-action-note error" role="alert"><AlertTriangle size={13} />{formatUserError(error)}</p> : null}
      {view.status === 'pending' ? (
        <footer>
          <span className="agent-action-total" />
          <button type="button" className="agent-action-secondary" disabled={busy} onClick={onDismiss}>不用了</button>
          <button
            type="button"
            className={`agent-action-primary ${deleting ? 'danger' : ''}`}
            disabled={busy}
            onClick={onApprove}
          >
            {busy ? <Loader2 className="spin" size={13} /> : <Icon size={13} />}
            {deleting ? '确认删除' : '确认取消'}
          </button>
        </footer>
      ) : null}
    </div>
  );
}

/**
 * Card for something the assistant proposed. It always shows the live state
 * from the server, so a reloaded conversation shows what happened since.
 */
export default function StudioAgentActionCard({
  initial,
  token,
  canOpenShot,
  onOpenShot,
  onOpenRun,
  onCreditsChanged,
  onPlanChanged,
}) {
  const [view, setView] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const actionId = initial.actionId;
  const mountedRef = useRef(true);
  const applyView = useCallback((latest) => {
    if (mountedRef.current) {
      setView((current) => latest.updatedAt < current.updatedAt ? current : latest);
    }
  }, []);

  const refresh = useCallback(() => (
    apiRequest(`/studio-agent/actions/${encodeURIComponent(actionId)}`, { authToken: token })
      .then(applyView)
      // Keep showing the last known state; the next poll or click tries again.
      .catch(() => {})
  ), [actionId, token, applyView]);

  useEffect(() => {
    mountedRef.current = true;
    // Tool output is a snapshot from when it was proposed; load what happened since.
    const timer = window.setTimeout(refresh, 0);
    return () => {
      window.clearTimeout(timer);
      mountedRef.current = false;
    };
  }, [refresh]);

  // Shots are charged when the background dispatcher submits them (retries
  // included) and refunded when they fail, so refresh the workspace balance
  // whenever either count changes.
  const shots = [...(view.referenceShots || []), ...(view.shots || [])];
  const chargeSignature = [
    shots.reduce((sum, shot) => sum + (shot.attempt || 1) - 1 + (shot.run ? 1 : 0), 0),
    shots.filter((shot) => shot.state === 'failed').length,
  ].join('|');
  const lastSignatureRef = useRef(chargeSignature);
  useEffect(() => {
    if (chargeSignature !== lastSignatureRef.current) onCreditsChanged?.();
    lastSignatureRef.current = chargeSignature;
  }, [chargeSignature, onCreditsChanged]);

  const polling = needsPolling(view);
  useEffect(() => {
    if (!polling) return undefined;
    const timer = window.setInterval(refresh, POLL_INTERVAL_MS);
    return () => window.clearInterval(timer);
  }, [polling, refresh]);

  async function decide(verb, body) {
    setBusy(true);
    setError('');
    try {
      const updated = await apiRequest(`/studio-agent/actions/${encodeURIComponent(actionId)}/${verb}`, {
        method: 'POST',
        authToken: token,
        ...(body ? { body: JSON.stringify(body) } : {}),
      });
      applyView(updated);
      // Plans refresh the balance through the charge effect; cancelling refunds credits.
      if (verb === 'approve' && updated.kind !== 'generation_plan') onCreditsChanged?.();
      // Lets the chat start watching for the AI 导演's follow-up messages.
      if (updated.kind === 'generation_plan') onPlanChanged?.();
    } catch (requestError) {
      if (mountedRef.current) setError(requestError.message);
      refresh();
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  const shared = {
    view,
    busy,
    error,
    onApprove: () => decide('approve', view.phase ? { phase: view.phase } : undefined),
    onDismiss: () => decide('dismiss'),
    onOpenRun,
  };
  if (view.kind === 'generation_plan') {
    return (
      <PlanCard
        {...shared}
        token={token}
        canOpenShot={canOpenShot}
        onOpenShot={onOpenShot}
        onToggleFollow={(enabled) => decide('autopilot', { enabled })}
      />
    );
  }
  if (view.runs) return <RunChangeCard {...shared} />;
  return null;
}
