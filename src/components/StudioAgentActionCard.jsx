import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  Ban,
  Check,
  ChevronDown,
  CirclePause,
  Clapperboard,
  Copy,
  ExternalLink,
  Maximize2,
  Minimize2,
  ImageIcon,
  BotMessageSquare,
  Loader2,
  PencilLine,
  Play,
  Pin,
  RotateCcw,
  Sparkles,
  Trash2,
  X,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { getTaskDurationRange, modelDisplayName } from '../config/creation';
import { formatUserError } from '../utils/userErrors';
import { formatGenerationError } from '../utils/generationErrors';
import { ReferenceTile } from './StudioAgentMedia';
import RunMedia from './RunMedia';
import StudioPlanOverview from './StudioPlanOverview';
import { createSubmissionIdempotencyKey } from '../utils/queueFormat';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import { planHeading, planReferences, shotRanges } from '../utils/studioPlan';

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

function planStatus(view) {
  if (view.awaitingRetryFollowup) return { label: '导演跟进中', tone: 'running' };
  if (view.managedQuality && view.status === 'running') {
    if (view.filmReview?.status === 'unavailable' || view.shots?.some(s => s.quality?.status === 'unavailable')) {
      return { label: '等待复核', tone: 'paused' };
    }
    if (view.filmReview?.status === 'reviewing') return { label: '整片联审中', tone: 'running' };
    if (view.shots?.some(s => s.state === 'reviewing')) return { label: '逐镜验收中', tone: 'running' };
    if (view.shots?.some(s => s.qualityRetakes && s.state === 'generating')) return { label: '质量重拍中', tone: 'running' };
  }
  if (view.status === 'running' && view.awaitingDelivery) return { label: '已生成，待交付', tone: 'done' };
  return PLAN_STATUS[view.status] || PLAN_STATUS.pending;
}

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

function settlementPending(shot) {
  return shot.refundPending || shot.manualSettlement === 'manual_reconciliation';
}

function needsPolling(view) {
  if (!view) return false;
  if (view.status === 'running' || view.awaitingRetryFollowup) return true;
  return [...(view.shots || []), ...(view.videoShots || [])].some((shot) => (
    (shot.run && ACTIVE_RUN_STATUSES.has(shot.run.status))
    || (view.status === 'partial' && settlementPending(shot))
    || shot.takes?.some((take) => ACTIVE_RUN_STATUSES.has(take.status))
  ));
}

const OUTCOME_LABELS = { succeeded: '成功', failed: '失败', cancelled: '已取消', review_rejected: '画面未通过审阅' };

function shotStatusText(shot) {
  if (shot.quality?.status === 'unavailable' && shot.quality.retryAt) return '等待复核';
  if (shot.quality?.status === 'passed' && shot.quality.score != null) return `${shot.quality.score} 分 · 通过`;
  if (shot.qualityRetakes && shot.state === 'generating') return '质量重拍中';
  if (shot.state === 'reviewing') return '正在审阅画面';
  if (shot.state === 'review_rejected') return '画面未通过审阅';
  if (shot.run) {
    const label = RUN_STATUS_LABELS[shot.run.status] || shot.run.status;
    if (shot.run.status === 'generating' && typeof shot.run.progress === 'number') return `${label} ${shot.run.progress}%`;
    return label;
  }
  if (shot.status === 'failed') return '未提交';
  return shot.attempt > 1 ? '等待重新生成' : '待生成';
}

const SCORE_LABELS = { identity: '角色', integrity: '画面', story: '剧情', motion: '动作', continuity: '衔接', camera: '运镜' };
const BOOK_LABELS = { cast: '人物与表演', look: '视觉风格', setting: '场景与道具', story: '叙事节拍', continuity: '镜间衔接' };

function DirectorReview({ view, shots }) {
  const film = view.filmReview;
  const passed = shots.filter(s => s.quality?.status === 'passed').length;
  const retakes = shots.reduce((sum, shot) => sum + (shot.qualityRetakes || 0), 0);
  const pending = shots.find(s => s.quality?.retryAt);
  const reason = pending?.quality.reason || (film?.status === 'unavailable' && film.reason);
  const stage = { passed: '整片联审通过', reviewing: '整片联审中', unavailable: '联审待复核', rejected: '联审未通过' };
  return (
    <details className="director-review">
      <summary>
        <Clapperboard size={15} /><strong>导演验收 {passed}/{shots.length}</strong>
        {retakes > 0 && <span>重拍 {retakes} 次</span>}
        <span>{stage[film?.status] || (pending ? '等待复核' : '导演档案')}</span><ChevronDown size={14} />
      </summary>
      {reason && <p role="status">{reason}</p>}
      {film?.reason && !reason && <p>{film.reason}</p>}
      <p>画面交付线 {view.managedQuality.threshold} 分 · 仅评估可见画面，声音未核验。</p>
      <dl>
        {Object.entries(BOOK_LABELS).map(([key, label]) => view.directorBook?.[key] && (
          <div key={key}><dt>{label}</dt><dd>{view.directorBook[key]}</dd></div>
        ))}
      </dl>
    </details>
  );
}

function QualityEvidence({ quality, takes, runId }) {
  const [open, setOpen] = useState(false);
  if (!quality?.scores) return null;
  const take = quality.verified && takes?.find(t => t.id === runId && t.url);
  return (
    <div className="director-evidence">
      <p>{quality.scope === 'film' ? '整片联审' : '画面验收'} · {quality.score} 分
        {quality.verified && ` · ${quality.second.toFixed(2)} 秒复核未通过`}</p>
      <span>{Object.entries(SCORE_LABELS).map(([key, label]) => `${label} ${quality.scores[key]}`).join(' · ')}</span>
      {take && <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? '收起片段' : '查看问题片段'}</button>}
      {take && open && <video controls playsInline preload="metadata" src={`${take.url}#t=${Math.max(0, quality.second - .6)}`} />}
    </div>
  );
}

function ShotHistory({ history, attempt, takes }) {
  if (!history?.length) return null;
  const failures = history.filter(item => item.outcome === 'failed').length;
  const trimmed = attempt > history.length + 1;
  return (
    <details className="agent-plan-history">
      <summary>
        {failures === history.length
          ? `查看${trimmed ? '最近' : ''} ${failures} 次失败原因`
          : `${trimmed ? '最近' : '之前的'} ${history.length} 次尝试${failures ? ` · ${failures} 次失败` : ''}`}
      </summary>
      {trimmed && <p>更早的尝试可在任务记录中查看。</p>}
      <ol>
        {[...history].reverse().map((item) => (
          <li key={item.attempt}>
            <strong>第 {item.attempt} 次 · {OUTCOME_LABELS[item.outcome] || '未完成'}</strong>
            {item.error || item.outcome === 'failed' ? <small>{formatGenerationError(item.error)}</small> : null}
            <QualityEvidence quality={item.quality} takes={takes} runId={item.runId} />
            {item.prompt || item.reason ? (
              <details>
                <summary>查看本次提示词与重试说明</summary>
                {item.reason && <p>{item.reason}</p>}
                {item.prompt && <p>{item.prompt}</p>}
              </details>
            ) : null}
          </li>
        ))}
      </ol>
    </details>
  );
}

function shotSpecs(shot) {
  return [
    shot.taskLabel,
    shot.model && modelDisplayName(shot.taskType || (shot.mediaType === 'image' ? 'text2image' : 'text2video'), shot.model),
    shot.duration ? `${shot.duration} 秒` : '',
    shot.mediaType === 'image' && shot.generateNum > 1 ? `${shot.generateNum} 张` : '',
    shot.ratio,
    shot.resolution,
  ].filter(Boolean);
}

// Tags in the details: the output size (画幅 · 分辨率) reads as one value.
function detailSpecs(shot) {
  const output = [shot.ratio, shot.resolution].filter(Boolean).join(' · ');
  return [...shotSpecs(shot).filter((item) => item !== shot.ratio && item !== shot.resolution), output].filter(Boolean);
}

// The full prompt in a reading box: card-sized type, eight lines until 展开全文,
// and a copy button so it can be reused elsewhere.
function ShotPrompt({ prompt }) {
  const [full, setFull] = useState(false);
  const [copied, setCopied] = useState(false);
  const text = prompt || '';
  const long = text.length > 160 || text.split('\n').length > 6;
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1600);
    } catch {
      // Without clipboard access the text can still be selected by hand.
    }
  }
  return (
    <section className="agent-shot-prompt" aria-label="完整提示词">
      <header>
        <span>完整提示词</span>
        <button type="button" onClick={copy}>
          {copied ? <Check size={12} aria-hidden="true" /> : <Copy size={12} aria-hidden="true" />}
          {copied ? '已复制' : '复制'}
        </button>
      </header>
      <p className={`agent-full-prompt ${long && !full ? 'is-clamped' : ''}`}>{text}</p>
      {long ? (
        <button type="button" className="agent-prompt-toggle" aria-expanded={full} onClick={() => setFull((value) => !value)}>
          {full ? '收起' : '展开全文'}<ChevronDown size={13} aria-hidden="true" />
        </button>
      ) : null}
    </section>
  );
}

function PlanParameters({ view, videoShots }) {
  const videos = videoShots.filter((shot) => shot.mediaType === 'video');
  if (!videos.length) return null;
  function values(read) {
    return [...new Set(videos.map(read).filter(Boolean))].join(' / ');
  }
  const frameIds = new Set(videos.filter((shot) => shot.taskType === 'frames2video')
    .flatMap((shot) => (shot.references || []).map((ref) => ref.id)));
  const images = view.phase === 'references' ? view.shots : view.referenceShots || [];
  const frames = images.filter((shot) => frameIds.has(shot.generatedReferenceId) || shot.preferredFrameImageModel);
  const frameModels = [...new Set(frames.filter((shot) => shot.model).map((shot) => {
    const actual = modelDisplayName('text2image', shot.model);
    return shot.preferredFrameImageModel && shot.preferredFrameImageModel !== shot.model
      ? actual + '（首选 ' + modelDisplayName('text2image', shot.preferredFrameImageModel) + '）' : actual;
  }))];
  const shotStyles = videos.map((shot) => shot.draft?.directorStyle && shot.prompt?.includes(shot.draft.directorStyle)
    ? shot.draft.directorStyle : '');
  const styles = [...new Set(shotStyles.filter(Boolean))];
  const fields = [
    ['生成方式', values((shot) => shot.taskLabel)], ['单镜时长', values((shot) => shot.duration && shot.duration + ' 秒')],
    ['视频模型', values((shot) => shot.model && modelDisplayName('text2video', shot.model))],
    ['输出规格', values((shot) => [shot.ratio, shot.resolution].filter(Boolean).join(' · '))],
    ['补帧模型', frameModels.join(' / ')],
  ];
  return <section className="agent-plan-parameters" aria-label="本方案生成参数">
    <dl>{fields.filter(([, value]) => value).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
    {styles.length > 0 && <details><summary>查看画风原文</summary>{styles.map((style) => (
      <div key={style}>
        {!shotStyles.every((value) => value === style) && <small>分镜 {shotStyles.flatMap((value, i) => value === style ? [i + 1] : []).join('、')}</small>}
        <p>{style}</p>
      </div>
    ))}</details>}
  </section>;
}


function ShotEditor({ shot, busy, stale, onClose, onSave }) {
  const canEditDuration = shot.mediaType === 'video' && shot.taskType !== 'multiframe2video';
  const videos = shot.references?.filter(item => item.mediaType === 'video').length || 0;
  const [minDuration, maxDuration] = getTaskDurationRange(shot.taskType, shot.model, videos) || [1, 60];
  const [draft, setDraft] = useState(() => ({
    title: shot.title, prompt: shot.prompt, duration: canEditDuration ? shot.duration : null,
    composition: shot.composition || '', cut: shot.cut || '',
  }));
  function setField(field, value) {
    setDraft((current) => ({ ...current, [field]: value }));
  }
  const invalidDuration = canEditDuration && (!Number.isInteger(draft.duration)
    || draft.duration < minDuration || draft.duration > maxDuration);
  return (
    <fieldset className="agent-shot-editor" disabled={busy} aria-label="编辑分镜">
      <label>镜头标题<input value={draft.title} maxLength={40} onChange={(event) => setField('title', event.target.value)} /></label>
      <label>生成提示词<textarea rows={4} value={draft.prompt} maxLength={5000}
        onChange={(event) => setField('prompt', event.target.value)} /></label>
      {shot.mediaType === 'video' ? (
        <>
          {canEditDuration ? <label>时长（秒）<input type="number" min={minDuration} max={maxDuration} value={draft.duration ?? ''}
            aria-invalid={invalidDuration}
            onChange={(event) => setField('duration', event.target.value === '' ? null : Number(event.target.value))} /></label> : null}
          {invalidDuration ? <span role="alert" className="agent-action-note warn">请输入 {minDuration}–{maxDuration} 秒的整数时长。</span> : null}
          <label>构图与运镜<textarea rows={2} value={draft.composition} maxLength={300}
            onChange={(event) => setField('composition', event.target.value)} /></label>
          <label>下一镜如何衔接<textarea rows={2} value={draft.cut} maxLength={200}
            onChange={(event) => setField('cut', event.target.value)} /></label>
        </>
      ) : null}
      {stale ? <span className="agent-action-note warn" role="alert">方案已更新。请先复制需要保留的修改，再取消编辑并重新打开最新分镜。</span> : null}
      <div className="agent-shot-tools">
        <button type="button" disabled={busy} onClick={onClose}>取消编辑</button>
        <button type="button" disabled={busy || stale || !draft.title.trim() || !draft.prompt.trim() || invalidDuration}
          onClick={async () => { if (await onSave(draft)) onClose(); }}>保存分镜</button>
      </div>
    </fieldset>
  );
}

function ShotTakes({ shot, updatedAt, token, busy, editable, onQuote, onGenerate, onSelect }) {
  const [opened, setOpened] = useState(false);
  const [quote, setQuote] = useState(null);
  const takes = shot.takes || [];
  const waiting = takes.some((take) => ACTIVE_RUN_STATUSES.has(take.status));
  const canTrial = !shot.references?.some((reference) => reference.pending);
  const latestFrame = takes.findLast((take) => take.kind === 'frame' && take.url);
  async function requestQuote(kind) {
    setQuote(null);
    const result = await onQuote(kind);
    if (result) setQuote({ ...result, kind, nonce: createSubmissionIdempotencyKey(), prompt: shot.prompt, updatedAt });
  }
  const visibleQuote = editable && quote?.prompt === shot.prompt && quote?.updatedAt === updatedAt ? quote : null;
  return (
    <div className="agent-shot-takes">
      {latestFrame && !opened ? <RunMedia runId={latestFrame.id} token={token} src={latestFrame.url}
        kind="image" alt={shot.title + '构图预览'} /> : null}
      <div className="agent-shot-tools">
        {editable ? <>
          <button type="button" disabled={busy || waiting} onClick={() => requestQuote('frame')}>出构图</button>
          <button type="button" disabled={busy || waiting || !canTrial} onClick={() => requestQuote('video')}>试生成视频</button>
        </> : null}
        {takes.length > 0 ? <button type="button" aria-expanded={opened} onClick={() => setOpened(!opened)}>
          {opened ? '收起版本' : '比较版本'}（{takes.length}）
        </button> : null}
      </div>
      {visibleQuote ? (
        <div className="agent-shot-tools agent-shot-quote" role="group" aria-label="试生成报价">
          <span>{visibleQuote.kind === 'frame' ? '构图预览' : '视频试拍'} {visibleQuote.credits} 积分</span>
          <button type="button" disabled={busy} onClick={() => setQuote(null)}>取消</button>
          <button type="button" disabled={busy || waiting} onClick={async () => {
            const { kind, credits, nonce } = visibleQuote;
            if (await onGenerate({ kind, expectedCredits: credits, nonce, expectedUpdatedAt: visibleQuote.updatedAt })) {
              setQuote(null);
              setOpened(true);
            }
          }}>确认试生成</button>
        </div>
      ) : null}
      {opened ? <ul className="agent-take-grid">{takes.map((take, index) => (
        <li key={take.id}>
          <small>{take.kind === 'frame' ? '构图预览' : '视频'} {index + 1} · {take.id === shot.preferredRunId ? '已采用' : RUN_STATUS_LABELS[take.status] || take.status}</small>
          {take.url ? <RunMedia runId={take.id} token={token} src={take.url}
            kind={take.kind === 'frame' ? 'image' : 'video'} alt={shot.title + '版本 ' + (index + 1)} controls /> : null}
          {take.status === 'failed' && take.error ? <small>{formatGenerationError(take.error)}</small> : null}
          {take.kind === 'video' && take.status === 'completed' && take.id !== shot.preferredRunId && editable && canTrial
            ? <button type="button" disabled={busy || shot.state === 'generating' || shot.state === 'reviewing'}
              onClick={() => onSelect(take.id)}>采用此版本</button> : null}
        </li>
      ))}</ul> : null}
    </div>
  );
}

function PlanShot({
  shot, number, range, showState, previewId, expanded, onToggle, token, canOpenShot, onOpenShot, onOpenRun, editable, busy, onEdit,
  onQuoteTake, onGenerateTake, onSelectTake, editor, setEditor, updatedAt,
}) {
  const editing = editor && editor.index === shot.index;
  const canEdit = editable && !editor && !settlementPending(shot) && !['generating', 'reviewing'].includes(shot.state);
  const canOpenDraft = !editor && canOpenShot && !shot.references?.some((reference) => reference.pending);
  const detailsId = useId();
  const runState = shot.state === 'review_rejected' ? 'failed'
    : shot.run?.status || (shot.status === 'failed' ? 'failed' : 'waiting');
  const ShotIcon = shot.mediaType === 'image' ? ImageIcon : Clapperboard;
  const images = shot.references?.filter(ref => ref.mediaType === 'image');
  const pending = images?.filter(ref => ref.pending).length;
  const referenceCount = images?.length ? `参考图 ${images.length} 张${pending ? `（${pending} 张待生成）` : ''}` : '';
  const runLabel = shot.reselectTake ? '待选版本' : shot.refundPending ? '等待退款' : settlementPending(shot) ? '等待核对'
    : runState === 'failed' ? (shot.retryPrepared ? '重试中' : '未完成') : shotStatusText(shot);
  const ready = shot.run?.status === 'completed' || Boolean(shot.preferredRunId);
  const previous = shot.history?.at(-1);
  const lastFailure = !ready && previous?.outcome === 'failed' ? previous : null;
  const failed = runState === 'failed' && shot.state !== 'review_rejected';
  const title = shot.title || `镜头 ${number}`;

  function toggle(event) {
    const row = event.currentTarget.closest('li');
    onToggle();
    if (expanded) return;
    // Closing a tall shot above the new one can move the new header off screen.
    requestAnimationFrame(() => {
      if (!row?.isConnected || !row.getClientRects().length) return;
      const sheet = row.closest('.agent-plan-sheet');
      const pane = row.closest('.agent-pinned-body, .agent-message-list');
      const top = sheet?.querySelector('.agent-pinned-heading')?.getBoundingClientRect().bottom
        ?? pane?.getBoundingClientRect().top ?? 0;
      const bottom = sheet ? window.innerHeight : pane?.getBoundingClientRect().bottom ?? window.innerHeight;
      const rect = row.getBoundingClientRect();
      if (rect.top < top || rect.top > bottom - 160) row.scrollIntoView({ block: 'start' });
    });
  }

  return (
    <li className={`agent-plan-shot ${runState}${expanded ? ' is-expanded' : ''}`}>
      <div className="plan-shot-row">
        <button type="button" className="plan-shot-toggle" aria-expanded={expanded} aria-controls={detailsId}
          aria-label={[expanded ? '收起详情' : '镜头详情', number, title, showState && runLabel, range].filter(Boolean).join(' · ')}
          disabled={Boolean(editor)} onClick={toggle}>
          {previewId
            ? <ReferenceTile inline reference={{ id: previewId, name: title, mediaType: 'image' }} token={token} />
            : <span className="plan-shot-number">{String(number).padStart(2, '0')}</span>}
          <strong>{title}</strong>
          {showState && <span className={`plan-row-state ${runState}`}>{runLabel}</span>}
          {range && <span className="plan-shot-time">{range}</span>}
          <ChevronDown size={16} aria-hidden="true" />
        </button>
        {ready && !expanded ? <button type="button" aria-label={`打开结果 · ${title}`} title="打开结果" className="plan-shot-play"
          onClick={() => onOpenRun(shot.preferredRunId || shot.run.id)}>
          {shot.mediaType === 'image' ? <ImageIcon size={15} /> : <Play size={13} fill="currentColor" />}
        </button> : null}
      </div>
      <div id={detailsId} hidden={!expanded}>
        {expanded && <div className="agent-shot-detail-body">
          <div className="plan-shot-tools">
            <span className={`agent-plan-shot-status ${runState}`}>
              {shot.run && ACTIVE_RUN_STATUSES.has(shot.run.status) ? <Loader2 className="spin" size={12} /> : <ShotIcon size={14} />}
              {shotStatusText(shot)}
            </span>
            {shot.attempt > 1 ? <span className="agent-plan-attempt"><RotateCcw size={10} />第 {shot.attempt} 次</span> : null}
            <span className="agent-plan-shot-actions">
              {shot.run || shot.preferredRunId ? (
                <button type="button" onClick={() => onOpenRun(shot.preferredRunId || shot.run.id)}>
                  <ExternalLink size={13} />{ready ? '打开结果' : '查看任务'}
                </button>
              ) : null}
              {editable && !editing ? <button type="button" disabled={busy || !canEdit}
                onClick={() => setEditor({ index: shot.index, updatedAt })}><PencilLine size={13} />编辑</button> : null}
              {editable && <button type="button" disabled={!canOpenDraft}
                title={editor ? '请先保存或取消编辑' : canOpenDraft ? '把这个镜头的参数和素材填进创作台，手动调整后再生成' : '请等创作台和参考素材就绪'}
                onClick={() => onOpenShot(shot)}><ExternalLink size={13} />在创作台打开</button>}
            </span>
          </div>
          {failed || lastFailure ? (
            <div className="plan-shot-failure">
              <strong>{failed ? '失败原因' : `第 ${lastFailure.attempt} 次失败原因`}</strong>
              <span>{formatGenerationError(failed ? shot.run?.error || shot.error : lastFailure.error)}</span>
            </div>
          ) : null}
          <ShotHistory history={shot.history} attempt={shot.attempt} takes={shot.takes} />
          {shot.acceptance && <p className="agent-shot-note">必拍内容 · {shot.acceptance}</p>}
          {editing ? <ShotEditor shot={shot} busy={busy} stale={!editable || editor.updatedAt !== updatedAt}
            onClose={() => setEditor(null)} onSave={onEdit} /> : null}
          {shot.quality ? <p className="agent-shot-note" role="status">
            {shot.quality.status === 'passed' ? '抽帧审阅通过' : shot.quality.status === 'rejected' ? '抽帧审阅未通过' : shot.quality.retryAt ? '等待自动复核' : '待人工复核'}
            {shot.quality.reason ? ' · ' + shot.quality.reason : ''}
          </p> : null}
          <QualityEvidence quality={shot.quality} takes={shot.takes} runId={shot.run?.id} />
          {shot.attempt > 1 && shot.retryReason ? <p className="agent-plan-retry-reason">{shot.retryReason}</p> : null}
          {shot.tuningNote ? <p className="agent-shot-note">{shot.retryRound > 1 && <span>第 {shot.retryRound} 轮 · </span>}微调内容 · {shot.tuningNote}</p> : null}
          <div className="plan-shot-spec-line">
            <ul className="agent-shot-specs" aria-label="生成参数">
              {detailSpecs(shot).map((item, index) => <li key={index + item}>{item}</li>)}
            </ul>
            <span>{shot.credits} 积分</span>
          </div>
          {shot.composition && <p className="agent-shot-cut"><span>构图与运镜</span>{shot.composition}</p>}
          {shot.cut ? <p className="agent-shot-cut"><span>镜头衔接</span>{shot.cut}</p> : null}
          {shot.references?.length ? (
            <div className="plan-shot-materials">
              <small>{referenceCount || '参考素材'}</small>
              <div className={'agent-plan-references' + (shot.taskType === 'frames2video' ? ' agent-frame-pair' : '')}>
                {shot.references.map((reference, index) => {
                  const frame = shot.taskType === 'frames2video' && reference.mediaType === 'image'
                    ? ['首帧', '尾帧'][index] : null;
                  const key = frame || `${reference.mediaType}-${reference.id}-${index}`;
                  if (reference.pending) {
                    return <span className="agent-pending-reference" key={key}>
                      {frame && <ImageIcon size={18} aria-hidden="true" />}
                      {frame ? `${frame}待生成` : '待生成'} · {reference.name}
                    </span>;
                  }
                  return <ReferenceTile key={key} reference={reference} token={token} compact
                    label={frame || (reference.role ? `@${reference.role}` : reference.name)} />;
                })}
              </div>
            </div>
          ) : null}
          {shot.prompt && !editing && <ShotPrompt key={shot.prompt} prompt={shot.prompt} />}
          {shot.mediaType === 'video' && (editable || shot.takes?.length) ? (
            <ShotTakes shot={shot} updatedAt={updatedAt} token={token} busy={busy || Boolean(editor)} editable={editable}
              onQuote={onQuoteTake} onGenerate={onGenerateTake} onSelect={onSelectTake} />
          ) : null}
        </div>}
      </div>
    </li>
  );
}

function FollowUpNote({ view, busy, onToggleFollow }) {
  const maxRetries = view.maxAutoRetries ?? 30;
  const enableNotice = view.autoExecute
    ? '开启后重试总次数不限，可能额外扣积分。'
    : '开启后会自动重新提交，可能再次扣费。';
  const item = view.phase === 'references' ? '参考图' : '镜头';
  const nextStep = view.phase === 'references'
    ? (view.autoExecute ? '出图后将自动挂到分镜并衔接视频生成' : '出图后将素材挂到分镜')
    : '持续跟进至交付';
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
          {!view.autoFollow && view.retryNotice ? view.retryNotice + ' ' : null}
          失败的{item}立即按原提示词重提，{view.autoExecute ? '每轮' : '每项'}最多 {maxRetries} 次。生成失败退回积分。{nextStep}。
          {view.autoExecute ? '每轮到限后保留原图，只微调提示词。重试不限次，可能额外扣积分。' : null}
        </span>
      </label>
    );
  }
  if (view.status !== 'running' && view.status !== 'partial') return null;
  return (
    <div className={`agent-follow-state ${view.autoFollow ? 'on' : ''}`}>
      <BotMessageSquare size={13} />
      <span>
        {view.awaitingDelivery ? '作品已生成，可直接打开结果。AI 导演的交付消息稍后送达。'
          : !view.autoFollow ? (view.retryNotice || '自动重试已关闭。已提交的任务会继续处理。') + enableNotice
          : view.awaitingRetryFollowup ? `本轮原样重试已达 ${maxRetries} 次上限，AI 导演正在跟进。`
          : view.status === 'partial' ? '自动跟进已暂停。'
            : view.directorBusy ? 'AI 导演正在根据生成结果处理…'
            : view.managedQuality ? '导演在后台跟进。失败重试和质量重拍不限次，成功出片后重拍另扣积分。'
            : view.autoExecute ? `失败的${item}会单独重试。每轮 ${maxRetries} 次后保留原图，只微调提示词。重试总次数不限。`
            : `失败的${item}会单独按原提示词重提，${nextStep}。`}
      </span>
      <button type="button" disabled={busy} onClick={() => onToggleFollow(!view.autoFollow)}>
        {view.autoFollow ? '停止自动重试' : '开启自动重试'}
      </button>
    </div>
  );
}

function PlanTabs({ sections, id, active, onSelect, disabled }) {
  function navigate(event, index) {
    const next = {
      ArrowRight: (index + 1) % sections.length,
      ArrowLeft: (index + sections.length - 1) % sections.length,
      Home: 0, End: sections.length - 1,
    }[event.key];
    if (next == null) return;
    event.preventDefault();
    onSelect(sections[next].key);
    event.currentTarget.parentElement.children[next].focus();
  }
  return (
    <div className="plan-tabs" role="tablist" aria-label="方案导航">
      {sections.map(({ key, label, count }, index) => (
        <button type="button" role="tab" key={key} id={id + '-tab-' + key} disabled={disabled}
          aria-selected={active === key} tabIndex={active === key ? 0 : -1}
          aria-controls={id + '-' + key} onKeyDown={event => navigate(event, index)} onClick={() => onSelect(key)}>
          {label}{count > 0 && <span>{count}</span>}
        </button>
      ))}
    </div>
  );
}

function PlanInformation({ view, videoShots, generated, name, hasVideo }) {
  return <>
    {(name !== view.title || view.summary) && <>
      <h4>方案原文</h4>
      {name !== view.title && <strong>{view.title}</strong>}
      {view.summary && <p className="agent-plan-summary">{view.summary}</p>}
    </>}
    <h4>生成参数</h4>
    <PlanParameters view={view} videoShots={videoShots} />
    {!hasVideo && <ul className="plan-image-specs">{view.shots.map(shot => (
      <li key={shot.index}>{shot.title} · {shotSpecs(shot).join(' · ')}</li>
    ))}</ul>}
    <h4>积分明细</h4>
    {typeof view.creditBalance === 'number' && <p>余额 {view.creditBalance} 积分</p>}
    <dl className="plan-costs">{[...generated, ...videoShots].map(shot => (
      <div key={shot.index}><dt>{shot.title}</dt><dd>{shot.credits} 积分</dd></div>
    ))}</dl>
  </>;
}

function PlanCard({
  view, pinned, token, busy, error, onApprove, onDismiss, onToggleFollow, canOpenShot, onOpenShot, onOpenRun, decide, quoteTake,
}) {
  const [reviewChoice, setReviewChoice] = useState(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [editor, setEditor] = useState(null);
  // Only the latest plan starts with its outline. Older cards stay compact.
  const [section, setSection] = useState(pinned ? 'story' : null);
  const [expandedShot, setExpandedShot] = useState(null);
  const [selectedShot, setSelectedShot] = useState(null);
  const id = useId();
  const status = planStatus(view);
  const shots = view.shots || [];
  const referencePhase = view.phase === 'references';
  const videoPhase = view.phase === 'video';
  const videoShots = referencePhase ? view.videoShots || [] : shots;
  const generated = referencePhase ? shots : view.referenceShots || [];
  const assets = planReferences(videoShots, generated);
  const hasVideo = videoShots.some(shot => shot.mediaType === 'video');
  const duration = Number(view.videoDuration) || videoShots.reduce((sum, shot) => sum + (Number(shot.duration) || 0), 0);
  const ranges = shotRanges(videoShots);
  const { name, category, pitch } = planHeading(view);
  const sections = [
    ...(videoShots.length ? [{ key: 'story', label: hasVideo ? '分镜大纲' : '画面大纲' }] : []),
    ...(assets.length || generated.length ? [{
      key: 'assets', label: '参考素材', count: assets.length + generated.length,
      imagesOnly: assets.every(asset => asset.mediaType === 'image'),
    }] : []),
    { key: 'info', label: '制作详情' },
  ];
  const active = sections.some(item => item.key === section) ? section : null;
  function reveal(key, index, force = false) {
    if (editor) return;
    const closing = !force && active === key && index == null;
    setSettingsOpen(false);
    setSection(closing ? null : key);
    setExpandedShot(index ?? null);
    if (key === 'story' && index != null) setSelectedShot(index);
    if (closing) return;
    requestAnimationFrame(() => {
      const pane = document.getElementById(id + '-' + key);
      const target = index == null ? document.getElementById(id + '-tab-' + key)
        : pane?.querySelector('.plan-shot-toggle[aria-expanded="true"]');
      target?.focus({ preventScroll: true });
      const bottom = pane?.closest('.agent-plan-sheet') ? window.innerHeight
        : pane?.closest('.agent-pinned-body, .agent-message-list')?.getBoundingClientRect().bottom ?? window.innerHeight;
      if (target && target.getBoundingClientRect().top > bottom - 150) {
        target.closest('li, .plan-navigation')?.scrollIntoView({ block: 'start' });
      }
    });
  }
  const panelProps = key => ({
    role: 'tabpanel', id: id + '-' + key, 'aria-labelledby': id + '-tab-' + key, hidden: active !== key,
  });
  const reviewDisabled = Boolean(view.reviewDisabled);
  const reviewRetries = reviewDisabled || view.managedQuality ? 0 : (reviewChoice ?? view.reviewRetries ?? 1);
  const reviewBudget = reviewDisabled
    ? 0
    : videoShots
        .filter((shot) => shot.mediaType === 'video' && shot.needsSubmission !== false)
        .reduce((total, shot) => total + shot.credits * reviewRetries, 0);
  const completed = shots.filter(shot => shot.state === 'succeeded' || (!shot.state && shot.run?.status === 'completed')).length;
  const remainingCredits = typeof view.remainingCredits === 'number'
    ? view.remainingCredits
    : shots.filter((shot) => !shot.run).reduce((sum, shot) => sum + shot.credits, 0);
  const balanceKnown = typeof view.creditBalance === 'number';
  const shortOfCredits = balanceKnown && view.creditBalance < remainingCredits;
  const awaitingSettlement = shots.some(settlementPending);
  const reselectTake = shots.some(shot => shot.reselectTake);
  const decidable = view.status === 'pending' || (view.status === 'partial' && !view.awaitingRetryFollowup);
  const hasSettings = decidable && (view.status === 'pending' || (!referencePhase && hasVideo));
  const continueLabel = referencePhase && shots.every((shot) => shot.state === 'succeeded') ? '重试导入' : '继续生成';
  const approveLabel = referencePhase ? '确认生图' : videoPhase ? '确认生成视频' : '确认并生成';
  const openPlan = !['dismissed', 'superseded', 'failed'].includes(view.status);
  const showActivity = ['running', 'partial', 'failed'].includes(view.status);
  const shotList = (items, editable) => (
    <ol className="agent-plan-shots">
      {items.map((shot, index) => (
        <PlanShot
          key={shot.index}
          shot={shot}
          number={index + 1}
          range={items === videoShots ? ranges[index] : null}
          previewId={active === 'assets' && items === generated && !referencePhase ? shot.generatedReferenceId : null}
          showState={showActivity && items === shots}
          expanded={expandedShot === shot.index}
          onToggle={() => {
            if (items === videoShots) setSelectedShot(shot.index);
            setExpandedShot(current => current === shot.index ? null : shot.index);
          }}
          token={token}
          canOpenShot={canOpenShot}
          onOpenShot={onOpenShot}
          onOpenRun={onOpenRun}
          editable={editable}
          busy={busy}
          editor={editor}
          setEditor={setEditor}
          updatedAt={view.updatedAt}
          onEdit={(payload) => decide('shots/' + shot.index + '/edit', { ...payload, expectedUpdatedAt: editor?.updatedAt })}
          onQuoteTake={(kind) => quoteTake(shot.index, kind)}
          onGenerateTake={(payload) => decide('shots/' + shot.index + '/takes', payload)}
          onSelectTake={(runId) => decide('shots/' + shot.index + '/takes/select', { runId, expectedUpdatedAt: view.updatedAt })}
        />
      ))}
    </ol>
  );

  return (
    <div className={`agent-action-card plan studio-plan ${status.tone}`}>
      <StudioPlanOverview name={name} pitch={pitch || category} view={view} token={token} status={status}
        sections={sections} shots={videoShots} hasVideo={hasVideo} duration={duration} section={active}
        selected={selectedShot} onTurn={index => {
          setSelectedShot(index);
          if (active === 'story' && expandedShot != null) setExpandedShot(index);
        }}
        settingsOpen={settingsOpen} onSettings={hasSettings ? () => { setSection(null); setSettingsOpen(!settingsOpen); } : null}
        onSelect={reveal} disabled={Boolean(editor)} onOpenRun={onOpenRun} />
      {view.managedQuality && <DirectorReview view={view} shots={videoShots} />}
      {active && <>
      <div className="plan-navigation">
        <PlanTabs sections={sections} active={active} id={id} disabled={Boolean(editor)} onSelect={setSection} />
        <button type="button" disabled={Boolean(editor)} aria-label="收起方案详情" onClick={() => reveal(active)}><X size={16} /></button>
      </div>
      {videoShots.length > 0 && <div {...panelProps('story')}>
        {referencePhase ? (
          <section className="agent-video-estimate" aria-label="后续视频分镜与整案估价">
            <p>视频预计 {view.videoCredits} 积分 · 整案预计 {view.projectCredits} 积分</p>
            {balanceKnown && view.creditBalance < view.projectCredits ? <p>当前余额低于整案估价</p> : null}
            {shotList(videoShots, openPlan)}
          </section>
        ) : shotList(videoShots, openPlan)}
      </div>}
      {assets.length + generated.length > 0 && <div {...panelProps('assets')}>
        {generated.length > 0 && <>
          <h4>{referencePhase ? '本次生成的参考图' : '已生成并挂载的参考图'}</h4>
          {shotList(generated, referencePhase && openPlan)}
        </>}
        {assets.length > 0 && active === 'assets' && <>
          <h4>引用的素材</h4>
          <div className="plan-material-gallery">
            {assets.map(ref => <ReferenceTile key={ref.id} reference={ref} token={token}
              label={ref.roles.length ? ref.roles.join(' / ') : ref.name} />)}
          </div>
        </>}
      </div>}
      <div {...panelProps('info')} className="plan-information" tabIndex={0}>
        {active === 'info' && <PlanInformation view={view} videoShots={videoShots}
          generated={generated} name={name} hasVideo={hasVideo} />}
      </div>
      </>}
      {referencePhase && (decidable || view.status === 'running') && (
        <p className="agent-action-note"><ImageIcon size={14} />{shots.length} 张参考图 · {view.autoExecute
          ? '出图后自动进入视频生成' : '出图后单独确认视频生成'}</p>
      )}
      {hasSettings && settingsOpen && (
        <div className="plan-options">
          {view.status === 'pending' && <FollowUpNote view={view} busy={busy || Boolean(editor)} onToggleFollow={onToggleFollow} />}
          {!referencePhase && hasVideo && <div className="agent-review-settings">
            {view.managedQuality ? <small>{view.autoFollow ? '全托管会自动复核并重拍不合格镜头，每次重拍单独计费。' : '仅进行画面验收，不额外提交重拍。'}</small>
              : reviewDisabled ? <small>无审查模式下不启用自动画面审阅。</small> : <>
              <label>抽帧审阅未通过时的自动重拍
                <select aria-label="画面审阅自动重拍次数" value={reviewRetries} disabled={busy || Boolean(editor) || !view.autoFollow}
                  onChange={(event) => setReviewChoice(Number(event.target.value))}>
                  <option value={0}>只审阅</option>
                  <option value={1}>每镜最多 1 次</option>
                  <option value={2}>每镜最多 2 次</option>
                </select>
              </label>
              <small>{view.autoFollow && reviewBudget ? '审阅重拍最多另需 ' + reviewBudget + ' 积分，按实际重拍扣费' : '只检查明确可见的问题，无额外生成费用'}</small>
            </>}
          </div>}
        </div>
      )}
      {view.status === 'partial' && !view.awaitingRetryFollowup && view.pauseReason ? (
        <p className="agent-action-note warn"><CirclePause size={13} />已暂停：{formatUserError(view.pauseReason)}</p>
      ) : null}
      {view.status === 'running' && !view.awaitingDelivery && !view.awaitingRetryFollowup && (
        <div className="plan-progress">
          <progress max={Math.max(1, shots.length)} value={completed} aria-label="生成进度" />
          <span>已完成 {completed} / {shots.length}</span>
        </div>
      )}
      {view.status !== 'pending' && <FollowUpNote view={view} busy={busy || Boolean(editor)} onToggleFollow={onToggleFollow} />}
      {error ? <p className="agent-action-note error" role="alert"><AlertTriangle size={13} />{formatUserError(error)}</p> : null}
      {decidable ? (
        <footer>
          <span className="agent-action-total">
            {editor ? <small role="status">请先保存或取消编辑</small> : null}
            <button type="button" className="plan-quote" onClick={() => reveal('info')} disabled={Boolean(editor)}
              title="查看积分明细" aria-expanded={active === 'info'}>
              本次{view.status === 'partial' ? '还需' : ''} <strong>{remainingCredits}</strong> 积分<ChevronDown size={13} />
            </button>
            {referencePhase && view.projectCredits != null ? <small>整案预计 {view.projectCredits} 积分</small>
              : shortOfCredits ? <small>余额 {view.creditBalance} 积分</small> : null}
            {view.autoExecute && view.autoFollow && <small>全托管重试不限次数，可能额外扣积分</small>}
            {!referencePhase && view.autoFollow && reviewBudget > 0 && <small>审阅重拍最多另需 {reviewBudget} 积分</small>}
          </span>
          <button type="button" className="agent-action-secondary" disabled={busy || Boolean(editor)} onClick={onDismiss}>
            不用了
          </button>
          <button
            type="button"
            className="agent-action-primary"
            aria-label={view.status === 'partial' ? continueLabel : `${approveLabel}（${remainingCredits} 积分）`}
            disabled={busy || Boolean(editor) || shortOfCredits || awaitingSettlement || reselectTake}
            title={editor ? '请先保存或取消编辑' : reselectTake ? '请重新选择视频版本'
              : awaitingSettlement ? '请先等待原任务结算' : shortOfCredits ? '积分不足，请先充值' : ''}
            onClick={() => onApprove({ phase: view.phase, expectedCredits: remainingCredits, expectedUpdatedAt: view.updatedAt,
              ...(referencePhase || view.managedQuality ? {} : { reviewRetries: !reviewDisabled && view.autoFollow ? reviewRetries : 0 }) })}
          >
            {busy ? <Loader2 className="spin" size={13} /> : <Sparkles size={13} />}
            {view.status === 'partial' ? continueLabel : approveLabel}
          </button>
        </footer>
      ) : null}
      {decidable && shortOfCredits && !awaitingSettlement ? <p className="agent-action-note warn">积分不足，请先充值或让 AI 导演精简方案。</p> : null}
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
              <strong>{run.idea || (view.status === 'pending' ? '未命名任务' : run.runId)}</strong>
              {view.status === 'pending' ? <small className="agent-change-id" dir="ltr">{run.runId}</small> : null}
              <small>
                {[run.taskLabel, run.result ? resultLabels[run.result] : RUN_STATUS_LABELS[run.status]].filter(Boolean).join(' · ')}
                {run.error ? `：${formatGenerationError(run.error)}` : ''}
              </small>
            </span>
            {run.result !== 'deleted' && run.status ? (
              <button type="button" onClick={() => onOpenRun(run.runId)} aria-label={`打开任务 ${run.runId}`}><ExternalLink size={12} /></button>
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
  pinned = false,
  floating = false,
  sidePane = false,
  inlineDefaultOpen = false,
  reviewing = false,
  onReview,
  announce = false,
  reviewHost = null,
}) {
  const panelBodyId = useId();
  const [expandedChoice, setExpanded] = useState(null);
  const expanded = pinned && !floating && !sidePane && !reviewing && (expandedChoice ?? inlineDefaultOpen);
  // Back folds the opened plan before it leaves AI 导演.
  useEffect(() => (expanded ? registerNativeBackHandler(() => {
    if (!document.getElementById(panelBodyId)?.closest('.studio-agent-panel.open')) return false;
    setExpanded(false);
    return true;
  }, { layer: 'drawer-view' }) : undefined), [expanded, panelBodyId]);
  const [view, setView] = useState(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [loadError, setLoadError] = useState(false);
  const actionId = initial.actionId;
  const mountedRef = useRef(true);
  const applyView = useCallback((latest) => {
    if (mountedRef.current) {
      setView((current) => latest.updatedAt < current.updatedAt ? current : latest);
    }
  }, []);

  const refresh = useCallback(() => (
    apiRequest(`/studio-agent/actions/${encodeURIComponent(actionId)}`, { authToken: token })
      .then((latest) => {
        applyView(latest);
        if (mountedRef.current) setLoadError(false);
      })
      // Keep showing the last known state; the next poll or click tries again.
      .catch(() => { if (mountedRef.current) setLoadError(true); })
  ), [actionId, token, applyView]);

  useEffect(() => {
    mountedRef.current = true;
    // Tool output is a snapshot from when it was proposed; load what happened since.
    const timer = window.setTimeout(refresh, 0);
    return () => {
      window.clearTimeout(timer);
      mountedRef.current = false;
    };
  }, [refresh, initial.updatedAt]);

  // Shots are charged when the background dispatcher submits them (retries
  // included) and refunded when they fail, so refresh the workspace balance
  // whenever either count changes.
  const shots = [...(view.referenceShots || []), ...(view.shots || []), ...(view.videoShots || [])];
  const chargeSignature = [
    shots.reduce((sum, shot) => sum + (shot.attempt || 1) - 1 + (shot.run ? 1 : 0), 0),
    shots.filter((shot) => shot.state === 'failed').length,
    shots.filter(settlementPending).length,
    shots.flatMap((shot) => shot.takes || []).map((take) => take.id + ':' + take.status).join(','),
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

  // A pinned plan that the AI 导演 revises (its shots, wording or status, not a
  // shot's progress) or that has just replaced the previous one flashes and is
  // marked 已更新 until it is opened. The first load is the baseline.
  const planSignature = view.kind === 'generation_plan' && view.shots ? JSON.stringify([
    view.status, view.phase, view.title, view.summary,
    shots.map((shot) => [shot.title, shot.prompt, shot.duration, shot.model, shot.ratio, shot.mediaType, shot.references]),
  ]) : null;
  const [planWatch, setPlanWatch] = useState(() => ({ last: planSignature, unseen: announce, flashes: announce ? 1 : 0 }));
  if (planSignature && planSignature !== planWatch.last) {
    setPlanWatch((watch) => (watch.last === null
      ? { ...watch, last: planSignature }
      : { last: planSignature, unseen: true, flashes: watch.flashes + 1 }));
  }
  const looking = reviewing || sidePane || expanded;
  if (looking && planWatch.unseen) setPlanWatch((watch) => ({ ...watch, unseen: false }));
  const planUpdated = planWatch.unseen && !looking;
  const planFlash = planWatch.flashes > 0 && !looking
    ? <span className="agent-plan-flash" key={planWatch.flashes} aria-hidden="true" /> : null;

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
      return true;
    } catch (requestError) {
      if (mountedRef.current) setError(requestError.message);
      refresh();
      return false;
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  async function quoteTake(index, kind) {
    setBusy(true);
    setError('');
    try {
      const quote = await apiRequest('/studio-agent/actions/' + encodeURIComponent(actionId)
        + '/shots/' + index + '/takes/quote?kind=' + kind, { authToken: token });
      if (quote.updatedAt != null && quote.updatedAt !== view.updatedAt) {
        if (mountedRef.current) setError('方案已更新，请核对最新分镜后重新获取试拍报价。');
        await refresh();
        return null;
      }
      return quote;
    } catch (requestError) {
      if (mountedRef.current) setError(requestError.message);
      return null;
    } finally {
      if (mountedRef.current) setBusy(false);
    }
  }

  const shared = {
    view,
    busy,
    error,
    onApprove: (body) => decide('approve', view.kind === 'generation_plan' ? body : undefined),
    onDismiss: () => decide('dismiss'),
    onOpenRun,
  };
  if (view.kind === 'generation_plan') {
    const card = view.shots ? (
      <PlanCard
        key={actionId}
        pinned={pinned}
        {...shared}
        token={token}
        canOpenShot={canOpenShot}
        onOpenShot={onOpenShot}
        onToggleFollow={(enabled) => decide('autopilot', enabled ? { enabled, expectedUpdatedAt: view.updatedAt } : { enabled })}
        decide={decide}
        quoteTake={quoteTake}
      />
    ) : null;
    if (!pinned) return card;

    const status = planStatus(view);
    const body = card || (loadError
      ? <button className="agent-pinned-retry" type="button" onClick={refresh}>重新加载方案</button>
      : <p className="agent-pinned-loading" role="status">正在加载方案…</p>);

    if (floating) {
      // Opened, the plan sits in the creation column above the title and
      // composer (reviewHost, at the top of WorkspacePage's main column), so
      // the page under it still scrolls; it stays mounted while folded to keep
      // unsaved shot edits.
      const sheet = (
        <section className="agent-plan-portal" hidden={!reviewing} aria-label="方案详情">
          <div className="agent-plan-sheet" id={panelBodyId}>
            <h2 className="agent-pinned-heading"><Clapperboard size={16} />最新方案</h2>
            <div className="agent-pinned-body">{body}</div>
          </div>
        </section>
      );
      return (
        <>
          <section className={'agent-floating-plan' + (reviewing ? ' is-reviewing' : '')} aria-label="最新方案">
            <button type="button" className={'agent-floating-toggle' + (planUpdated ? ' has-update' : '')}
              aria-expanded={reviewing} aria-controls={panelBodyId}
              title={reviewing ? '收起方案' : planUpdated ? '方案已更新，点击查看' : '展开方案'}
              onClick={() => { if (!reviewing && loadError) refresh(); onReview(); }}>
              {reviewing ? <><Minimize2 size={15} />收起方案</> : <>
                <span className="agent-floating-icon"><Clapperboard size={17} /></span>
                <span className="agent-pinned-title"><small>最新方案 · {planUpdated ? '已更新' : status.label}</small><strong>{view.title || '制作方案'}</strong></span>
                <Maximize2 size={14} aria-hidden="true" />
              </>}
              {planFlash}
            </button>
            <span className="sr-only" aria-live="polite">{planUpdated ? '方案已更新' : ''}</span>
          </section>
          {reviewHost ? createPortal(sheet, reviewHost) : null}
        </>
      );
    }
    return (
      <section className={'agent-pinned-plan' + (sidePane || reviewing ? ' is-side-pane' : '') + (reviewing ? ' is-reviewing' : '')} aria-label="最新方案">
        <div className="agent-pinned-bar">
        {sidePane || reviewing ? (
          <h2 className="agent-pinned-heading"><Pin size={14} aria-hidden="true" />最新方案</h2>
        ) : (
          <button type="button" className={'agent-pinned-toggle' + (planUpdated ? ' has-update' : '')} aria-expanded={expanded} aria-controls={panelBodyId}
            onClick={() => {
              if (!expanded && loadError) refresh();
              setExpanded(!expanded);
            }}>
            <Pin size={14} aria-hidden="true" />
            <span className="agent-pinned-title">
              {expanded ? <strong>最新方案</strong> : <>
                <small>最新方案</small>
                <strong>{view.title || '制作方案'}</strong>
              </>}
            </span>
            <span className="agent-pinned-status">{expanded ? '收起方案' : planUpdated ? '已更新' : status.label}</span>
            <ChevronDown className="agent-pinned-chevron" size={15} aria-hidden="true" />
            {planFlash}
          </button>
        )}
        {onReview && <button type="button" className="agent-review-toggle" aria-pressed={reviewing}
          onClick={() => { if (loadError) refresh(); onReview(); }}>
          {reviewing ? <Minimize2 size={14} /> : <Maximize2 size={14} />}{reviewing ? '返回创作台' : '审阅方案'}
        </button>}
        </div>
        <div className="agent-pinned-body" id={panelBodyId} hidden={!sidePane && !reviewing && !expanded}>
          {body}
        </div>
      </section>
    );
  }
  if (view.runs) return <RunChangeCard {...shared} />;
  return null;
}
