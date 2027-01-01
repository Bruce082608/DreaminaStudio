import { createContext, lazy, memo, Suspense, useCallback, useContext, useEffect, useId, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { runViewTransition } from '../utils/motion';
import { useChat } from '@ai-sdk/react';
import { groupConversations, shortTitle } from '../utils/conversationFolders';
import { formatUserError } from '../utils/userErrors';
import { formatGenerationError } from '../utils/generationErrors';
import { DefaultChatTransport, generateId } from 'ai';
import {
  AlertTriangle,
  ArrowRight,
  ArrowUp,
  ArrowUpRight,
  BellRing,
  Brain,
  Check,
  ChevronLeft,
  Clapperboard,
  Coins,
  Film,
  History,
  ImageIcon,
  ListChecks,
  Loader2,
  LockKeyhole,
  MessageCircleQuestionMark,
  MessageSquare,
  PanelRightClose,
  PanelsTopLeft,
  PenLine,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Square,
  Trash2,
} from 'lucide-react';
import {
  DirectorFramesVideoIcon,
  DirectorPresetVideoIcon,
  ModeFullAccessIcon,
  ModeManualIcon,
  ThoughtHighIcon,
  ThoughtLowIcon,
  ThoughtMediumIcon,
} from './LocalAgentIcons';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { backendKey } from '../utils/desktopSession';
import { hasPairedComputer, readChoice, selectedComputer, writeChoice } from '../utils/localAgent';
import useLocalAgent from '../hooks/useLocalAgent';
import DirectorModelPicker from './DirectorModelPicker';
import { directorFetch } from '../utils/directorStream';
import { pendingSubmission } from '../utils/pendingSubmission';
import useUploads from '../hooks/useUploads';
import { createUploadKey } from '../utils/uploads';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import AgentMarkdown from './AgentMarkdown';
import StudioAgentActionCard from './StudioAgentActionCard';
import { SingleDropdownControl } from './workspace/WorkspaceControls';
import { StudioDirectorIcon } from './StudioIcons';
import { ReferenceTile } from './StudioAgentMedia';
import { assetCategory, isAssetDrag, readDraggedAsset } from '../utils/assetLibrary';
import { clampWidth, dockedSidebarWidth, DOCKED_QUERY } from '../utils/panelWidth';
import useMediaQuery from '../hooks/useMediaQuery';
import { PromptFillContext } from '../utils/promptFill';
import { ATTACHMENT_ACCEPT, mediaKindOfFile, parseNotice, splitAttachments } from '../utils/studioAgentAttachments';
import { REASONING_LEVELS, normalizeReasoning, composerContext, contextTitle, formatContextTokens } from '../utils/studioContext';
import '../styles/local-agent.css';
import '../styles/studio-agent.css';
import '../styles/studio-agent-actions.css';
import '../styles/studio-plan.css';

const LocalAgentPane = lazy(() => import('./LocalAgentPane'));
const CHOICE_FEEDBACK_MS = 240;
const PAID_MODEL_REQUIREMENT = '由于成本原因，无审查模型的使用仅开放给plus充值档位及以上用户。';
// The stored values stay low / high / max; people pick by what each costs them.
const REASONING_LABELS = { low: '快速', high: '标准', max: '深入' };
const REASONING_ICONS = { low: ThoughtLowIcon, high: ThoughtMediumIcon, max: ThoughtHighIcon };
const REASONING_DESCRIPTIONS = { low: '尽快回复，思考较少', high: '速度与质量均衡', max: '思考更充分，等待更久' };
const REASONING_OPTIONS = REASONING_LEVELS.map((value) => ({
  value, label: REASONING_LABELS[value], description: REASONING_DESCRIPTIONS[value], icon: REASONING_ICONS[value],
}));
const VIDEO_MODE_OPTIONS = [
  { value: 'preset', label: '跟随预设', description: '按创作预设生成分镜', icon: DirectorPresetVideoIcon },
  { value: 'frames2video', label: '首尾帧', description: '用首帧和尾帧控制镜头', icon: DirectorFramesVideoIcon },
];
const AUTO_EXECUTION_RISK = '未设限时，重拍和重试不限次数，每次可能消耗积分，已出片仍计费。每轮失败 30 次后只在提示词末尾补一条拍摄说明，不改角色和剧本。缺参考图即暂停，绝不用文字或重绘图替代。';
const EXECUTION_MODE_OPTIONS = [
  { value: 'auto', label: '全托管', description: '自主拍摄、验收、重拍和联审', riskHint: AUTO_EXECUTION_RISK, icon: ModeFullAccessIcon },
  { value: 'confirm', label: '确认', description: '生成方案或删除前先在卡片确认', icon: ModeManualIcon },
];
function normalizeExecutionMode(value) {
  return value === 'confirm' ? 'confirm' : 'auto';
}
// Below this share of the context window the usage numbers are not shown.
const CONTEXT_QUIET_BELOW = 70;
const ACTION_TOOLS = new Set(['propose_production_plan', 'revise_plan_shot', 'propose_cancel_runs', 'propose_delete_runs']);
const WORKSPACE_MUTATING_TOOLS = new Set([
  'propose_production_plan', 'revise_plan_shot', 'propose_cancel_runs', 'propose_delete_runs',
  'create_single_run', 'create_run_follow_up', 'generate_shot_take', 'select_shot_take',
  'save_image_to_library', 'update_library_asset', 'delete_library_asset',
  'create_output_folder', 'rename_history_group', 'move_runs_to_folder', 'delete_output_folder',
  'update_my_preferences', 'update_current_conversation',
]);
const CONVERSATION_STORAGE_KEY = 'dreamina_studio_agent_conversation';
// Older versions stored the active tab globally. Restore only for a paired account.
const SOURCE_STORAGE_KEY = 'dreamina_studio_agent_source';
const WIDTH_STORAGE_KEY = 'dreamina_studio_agent_width';
const DEFAULT_PANEL_WIDTH = 376;
const MIN_PANEL_WIDTH = 320;
const MIN_SPLIT_PANEL_WIDTH = 620;
const KEYBOARD_RESIZE_STEP = 24;
// While a plan is being followed up, check for the director's new messages this often.
const ACTIVITY_POLL_MS = 4000;

function maxPanelWidth() {
  const viewport = window.innerWidth;
  // Phones: the drawer fills the screen and the handle is hidden (studio-agent-actions.css).
  if (viewport <= 720) return viewport;
  // Docked: leave the composer at least 560px. Drawer: leave a strip to tap outside.
  // A docked asset library on the left takes its share too.
  const limit = window.matchMedia(DOCKED_QUERY).matches
    ? Math.min(960, viewport - 560 - dockedSidebarWidth('.workspace-body.assets-open .asset-library-panel'))
    : viewport - 40;
  return Math.max(MIN_PANEL_WIDTH, limit);
}

function panelDimensions(preferred) {
  const maxWidth = Math.round(maxPanelWidth());
  return {
    width: clampWidth(preferred, MIN_PANEL_WIDTH, maxWidth),
    maxWidth,
    canSplit: window.innerWidth > 720 && maxWidth >= MIN_SPLIT_PANEL_WIDTH,
  };
}

/** Width the user dragged to, kept per browser; the layout reads it as --agent-width. */
function usePanelWidth(panelRef, assetsOpen, workspaceMode) {
  const [initialWidth] = useState(() => Number(readStored(WIDTH_STORAGE_KEY)) || DEFAULT_PANEL_WIDTH);
  const preferredRef = useRef(initialWidth);
  const [size, setSize] = useState(() => panelDimensions(initialWidth));

  const apply = useCallback((next) => {
    const updated = panelDimensions(next);
    // Set on the shell so the docked grid column and the support button follow it.
    panelRef.current?.closest('.workspace-shell')?.style.setProperty('--agent-width', updated.width + 'px');
    setSize((current) => current.width === updated.width && current.maxWidth === updated.maxWidth
      && current.canSplit === updated.canSplit ? current : updated);
    return updated.width;
  }, [panelRef]);

  const commit = useCallback((next) => {
    preferredRef.current = next;
    writeStored(WIDTH_STORAGE_KEY, next === DEFAULT_PANEL_WIDTH ? null : String(next));
  }, []);

  useEffect(() => {
    if (workspaceMode) return undefined;
    apply(preferredRef.current);
    // Re-fit the saved width when the window shrinks or grows.
    const handleResize = () => apply(preferredRef.current);
    window.addEventListener('resize', handleResize);
    const library = assetsOpen && panelRef.current?.closest('.workspace-body')?.querySelector('.asset-library-panel');
    const observer = library && typeof ResizeObserver !== 'undefined' ? new ResizeObserver(handleResize) : null;
    observer?.observe(library);
    return () => {
      window.removeEventListener('resize', handleResize);
      observer?.disconnect();
    };
  }, [apply, panelRef, assetsOpen, workspaceMode]);

  return { width: size.width, maxWidth: size.maxWidth, splitPlan: size.canSplit && size.width === size.maxWidth, apply, commit };
}

function PanelResizeHandle({ panelRef, width, maxWidth, apply, commit }) {
  const dragRef = useRef(null);

  function stopDrag(event) {
    if (!dragRef.current) return;
    const { width: finalWidth } = dragRef.current;
    dragRef.current = null;
    document.body.classList.remove('agent-panel-resizing');
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    commit(finalWidth);
  }

  return (
    <div
      className="agent-resize-handle"
      role="separator"
      aria-orientation="vertical"
      aria-label="拖动调整 AI 导演宽度"
      aria-valuemin={MIN_PANEL_WIDTH}
      aria-valuemax={maxWidth}
      aria-valuenow={width}
      title="拖动调整宽度，双击恢复默认"
      tabIndex={0}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        const right = panelRef.current?.getBoundingClientRect().right ?? window.innerWidth;
        dragRef.current = { right, width };
        event.currentTarget.setPointerCapture?.(event.pointerId);
        document.body.classList.add('agent-panel-resizing');
      }}
      onPointerMove={(event) => {
        if (dragRef.current) dragRef.current.width = apply(dragRef.current.right - event.clientX);
      }}
      onPointerUp={stopDrag}
      onPointerCancel={stopDrag}
      onDoubleClick={() => commit(apply(DEFAULT_PANEL_WIDTH))}
      onKeyDown={(event) => {
        // The panel sits on the right, so ArrowLeft makes it wider.
        const target = {
          ArrowLeft: width + KEYBOARD_RESIZE_STEP,
          ArrowRight: width - KEYBOARD_RESIZE_STEP,
          Home: MIN_PANEL_WIDTH,
          End: maxWidth,
        }[event.key];
        if (target !== undefined) {
          event.preventDefault();
          commit(apply(target));
        }
      }}
    />
  );
}

const COMPOSER_HEIGHT_STORAGE_KEY = 'dreamina_studio_agent_composer_height';
const MIN_COMPOSER_HEIGHT = 58;
const COMPOSER_KEYBOARD_STEP = 24;

function maxComposerHeight(textarea) {
  const panelHeight = textarea?.closest('.studio-agent-panel')?.clientHeight || window.innerHeight;
  return Math.max(MIN_COMPOSER_HEIGHT, Math.round(panelHeight * 0.55));
}

function clampComposerHeight(height, textarea) {
  return Math.round(Math.min(Math.max(height, MIN_COMPOSER_HEIGHT), maxComposerHeight(textarea)));
}

function readComposerHeight() {
  const stored = Number(readStored(COMPOSER_HEIGHT_STORAGE_KEY));
  return Number.isFinite(stored) && stored >= MIN_COMPOSER_HEIGHT ? stored : null;
}

/** Drag strip on the top edge of the message box: dragging up makes the box taller. */
function ComposerResizeHandle({ textareaRef, height, onChange }) {
  const dragRef = useRef(null);

  function stopDrag(event) {
    if (!dragRef.current) return;
    const { latest } = dragRef.current;
    dragRef.current = null;
    document.body.classList.remove('agent-composer-resizing');
    event.currentTarget.releasePointerCapture?.(event.pointerId);
    if (latest) writeStored(COMPOSER_HEIGHT_STORAGE_KEY, String(latest));
  }

  function commit(next) {
    onChange(next);
    writeStored(COMPOSER_HEIGHT_STORAGE_KEY, next == null ? null : String(next));
  }

  return (
    <div
      className="agent-composer-resize"
      role="separator"
      aria-orientation="horizontal"
      aria-label="拖动调整输入框高度"
      aria-valuemin={MIN_COMPOSER_HEIGHT}
      aria-valuenow={height ?? undefined}
      title="上下拖动调整输入框高度，双击恢复默认"
      tabIndex={0}
      onPointerDown={(event) => {
        if (event.button !== 0) return;
        event.preventDefault();
        dragRef.current = {
          startY: event.clientY,
          startHeight: textareaRef.current?.offsetHeight ?? MIN_COMPOSER_HEIGHT,
          latest: null,
        };
        event.currentTarget.setPointerCapture?.(event.pointerId);
        document.body.classList.add('agent-composer-resizing');
      }}
      onPointerMove={(event) => {
        const drag = dragRef.current;
        if (!drag) return;
        drag.latest = clampComposerHeight(drag.startHeight + drag.startY - event.clientY, textareaRef.current);
        onChange(drag.latest);
      }}
      onPointerUp={stopDrag}
      onPointerCancel={stopDrag}
      onDoubleClick={() => commit(null)}
      onKeyDown={(event) => {
        const delta = { ArrowUp: COMPOSER_KEYBOARD_STEP, ArrowDown: -COMPOSER_KEYBOARD_STEP }[event.key];
        if (delta) {
          event.preventDefault();
          const textarea = textareaRef.current;
          commit(clampComposerHeight((textarea?.offsetHeight ?? MIN_COMPOSER_HEIGHT) + delta, textarea));
        }
      }}
    />
  );
}

const TOOL_LABELS = {
  get_studio_options: '查询任务类型与定价',
  get_my_balance: '查询积分余额',
  estimate_cost: '估算积分',
  list_my_references: '读取参考素材',
  list_my_runs: '读取历史任务',
  get_run_status: '查询任务进度',
  get_billing_records: '查询积分流水',
  propose_production_plan: '制作方案',
  revise_plan_shot: '修改分镜',
  ask_clarification: '确认创作方向',
  get_action_status: '查询方案进度',
  list_conversation_plans: '查询本对话的方案',
  retry_shot: '重新提交镜头',
  propose_cancel_runs: '取消排队任务',
  propose_delete_runs: '删除历史记录',
  create_single_run: '提交生成任务',
  quote_run_follow_up: '查询转正片 / 超分报价',
  create_run_follow_up: '提交转正片 / 超分',
  generate_shot_take: '生成分镜试拍',
  select_shot_take: '采用分镜版本',
  set_plan_autopilot: '更新方案自动跟进',
  set_run_auto_retry: '更新任务自动重试',
  list_library_assets: '读取资产库',
  save_image_to_library: '保存到资产库',
  update_library_asset: '更新资产信息',
  delete_library_asset: '删除资产',
  list_output_folders: '读取输出文件夹',
  create_output_folder: '新建输出文件夹',
  rename_history_group: '重命名历史分组',
  move_runs_to_folder: '移动作品到文件夹',
  delete_output_folder: '删除输出文件夹',
  browse_history: '浏览历史作品',
  search_inspiration: '搜索创意灵感',
  create_inspiration_report: '发起视频灵感拆解',
  get_inspiration_reports: '读取灵感拆解报告',
  get_my_preferences: '读取个人创作偏好',
  update_my_preferences: '更新个人创作偏好',
  manage_my_notifications: '管理站内通知',
  update_current_conversation: '更新对话标题 / 置顶',
};

const RUN_STATUS_LABELS = {
  queued: '排队中',
  generating: '生成中',
  reconciling: '同步结果中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

const DIRECTOR_STARTERS = [
  { title: '从想法拆分镜', icon: Clapperboard, text: '我想拍一支关于江南水乡的短片，请按我的预设设计分镜。' },
  { title: '用参考图做首尾帧', icon: PanelsTopLeft, text: '我想用产品参考图拍一支广告，请为每个镜头设计首帧和尾帧。', mode: 'frames2video' },
];

const STARTER_SETS = [
  DIRECTOR_STARTERS,
  [
    { title: '设计电影运镜', icon: Film, text: '我想拍一场霓虹雨夜的追逐戏，请设计三个连贯的运镜，标出机位和转场。' },
    { title: '编写奇幻故事', icon: PenLine, text: '请围绕一头飞过云海的鲸鱼写一篇短片脚本，结尾揭开它远行的原因。' },
  ],
];

function DirectorWelcome({ onFill }) {
  const [page, setPage] = useState(0);
  return (
    <div className="agent-welcome director-welcome">
      <div className="director-intro">
        <h2><StudioDirectorIcon size={29} />今天想拍什么？</h2>
      </div>
      <div className="agent-starters">
        {STARTER_SETS[page].map((starter) => (
          <button key={starter.title} type="button" onClick={() => onFill(starter)}>
            <starter.icon size={17} />
            <span>{starter.title}</span>
            <ArrowUpRight size={15} />
          </button>
        ))}
      </div>
      <div className="agent-quick-queries">
        <button type="button" onClick={() => onFill({ text: '我还有多少积分？最近都花在哪了？' })}><Coins size={14} />查积分</button>
        <button type="button" onClick={() => onFill({ text: '我最近的生成任务进度怎么样？' })}><ListChecks size={15} />查任务进度</button>
        <button type="button" onClick={() => setPage((index) => (index + 1) % STARTER_SETS.length)}>
          <RefreshCw size={13} />换一组
        </button>
      </div>
    </div>
  );
}

function readStored(key) {
  try {
    return window.localStorage.getItem(backendKey(key));
  } catch {
    return null;
  }
}

function writeStored(key, value) {
  try {
    if (value == null) window.localStorage.removeItem(backendKey(key));
    else window.localStorage.setItem(backendKey(key), value);
  } catch {
    // Storage can be unavailable (private mode); the sidebar still works without it.
  }
}


function directorDraftKey(userId, conversationId) {
  return ['dreamina_director_draft', userId, conversationId].join(':');
}

function parseDirectorDraft(raw) {
  try {
    const saved = JSON.parse(raw || 'null');
    if (!saved || typeof saved.input !== 'string' || !Array.isArray(saved.attachments)) return null;
    return { ...saved, held: Array.isArray(saved.held?.attachments) && typeof saved.held.input === 'string' ? saved.held : null };
  } catch {
    return null;
  }
}

function hasContent(draft) {
  return Boolean(draft.input || draft.inspiration || draft.attachments.length);
}

function newConversationId() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `conv-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function describeError(error) {
  return error ? formatUserError(error, '智能导演暂时不可用，请稍后再试。') : '';
}

function formatConversationTime(seconds) {
  if (!seconds) return '';
  const date = new Date(seconds * 1000);
  const sameDay = date.toDateString() === new Date().toDateString();
  return sameDay
    ? date.toLocaleTimeString('zh-CN', { hour: '2-digit', minute: '2-digit' })
    : date.toLocaleDateString('zh-CN', { month: 'numeric', day: 'numeric' });
}

function toolNameOf(part) {
  if (part.type === 'dynamic-tool') return part.toolName;
  if (part.type.startsWith('tool-')) return part.type.slice(5);
  return null;
}

function clarificationOutput(part) {
  if (part.state !== 'output-available' || toolNameOf(part) !== 'ask_clarification') return null;
  const output = part.output;
  return output?.question && Array.isArray(output.options) && !output.error ? output : null;
}

function planOutput(part) {
  if (part.state !== 'output-available') return null;
  const name = toolNameOf(part);
  const result = name === 'create_single_run' ? part.output?.production : ACTION_TOOLS.has(name) ? part.output : null;
  return result?.kind === 'generation_plan' && result.actionId && !result.error ? result : null;
}

function newerPlan(previous, candidate) {
  if (!previous || !candidate) return candidate || previous;
  if (previous.actionId === candidate.actionId) {
    if (candidate.updatedAt !== previous.updatedAt) {
      return (candidate.updatedAt || 0) > (previous.updatedAt || 0) ? candidate : previous;
    }
    return !previous.shots && candidate.shots ? candidate : previous;
  }
  return previous.createdAt > candidate.createdAt ? previous : candidate;
}

function latestPlanInMessages(messages) {
  let latest = null;
  for (const message of messages) {
    if (message.role !== 'assistant') continue;
    for (const part of message.parts) latest = newerPlan(latest, planOutput(part));
  }
  return latest;
}

// What action cards need from the workspace, also passed by context for the same reason.
const ActionCardContext = createContext({
  token: '',
  canOpenShot: false,
  onOpenShot: () => {},
  onCreditsChanged: () => {},
  onPlanChanged: () => {},
});

function RunCards({ runs, onOpenRun }) {
  if (!runs?.length) return null;
  return (
    <div className="agent-run-cards">
      {runs.slice(0, 5).map((run) => {
        const details = [
          run.taskLabel,
          RUN_STATUS_LABELS[run.status] || run.status,
          Array.isArray(run.imageIds) && `参考图 ${run.imageIds.length} 张`,
          run.status === 'generating' && typeof run.progress === 'number' ? `${run.progress}%` : '',
        ].filter(Boolean).join(' · ');
        return (
          <button className="agent-run-card" key={run.id} type="button" onClick={() => onOpenRun(run.id)}>
            {run.mediaType === 'image' ? <ImageIcon size={14} /> : <Clapperboard size={14} />}
            <span>
              <strong>{run.idea || '未命名任务'}</strong>
              <small>{details}</small>
            </span>
            <em>打开</em>
          </button>
        );
      })}
    </div>
  );
}

function ComposerQuestion({ question, selectedAnswer, disabled, onAnswer }) {
  const headingId = useId();
  return (
    <section className="agent-clarification" aria-labelledby={headingId}>
      <div className="agent-clarification-heading">
        <MessageCircleQuestionMark size={17} aria-hidden="true" />
        <h3 id={headingId}>{question.question}</h3>
      </div>
      <div className="agent-clarification-options">
        {question.options.map((option) => {
          const selected = selectedAnswer === option.label;
          return (
            <button key={option.label} type="button" className="agent-clarification-option"
              aria-pressed={selected} aria-disabled={disabled || Boolean(selectedAnswer)}
              onClick={() => {
                if (!disabled && !selectedAnswer) onAnswer(question, option.label);
              }}>
              <span className="agent-clarification-option-text">
                <strong>{option.label}</strong>
                {option.detail ? <small>{option.detail}</small> : null}
              </span>
              <span className="agent-clarification-mark" aria-hidden="true">
                {selected ? <Check size={14} /> : <ArrowRight size={14} />}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

function ToolStep({ part, onOpenRun }) {
  const actions = useContext(ActionCardContext);
  const name = toolNameOf(part);
  const label = TOOL_LABELS[name] || '调用工具';
  const output = part.state === 'output-available' ? part.output : null;
  const failed = part.state === 'output-error' || Boolean(output?.error);
  const running = part.state === 'input-streaming' || part.state === 'input-available';

  let runs = null;
  if (output && !output.error) {
    if (name === 'list_my_runs') runs = output.runs;
    if (name === 'get_run_status' || name === 'create_single_run' || name === 'create_run_follow_up') {
      if (output.id) runs = [output];
    }
  }
  const showCard = ACTION_TOOLS.has(name) && output?.actionId;
  // A failed plan is usually fixed by the assistant in the same reply, so keep its note short.
  const errorText = formatUserError(output?.shotErrors?.[0]?.error || output?.error || part.errorText);

  const question = clarificationOutput(part);
  if (question) return <p className="agent-asked-question">{question.question}</p>;

  if (name === 'retry_shot') {
    const number = output?.shot || part.input?.shot_number;
    return (
      <div className={`agent-tool-step retry ${failed ? 'failed' : ''}`}>
        <span className="agent-tool-label">
          {running ? <Loader2 className="spin" size={12} /> : null}
          {!running && !failed ? <RotateCcw size={12} /> : null}
          {failed ? <AlertTriangle size={12} /> : null}
          {number ? `重新提交镜头 ${number}` : label}
          {!failed && output?.attempt ? `（第 ${output.attempt} 次）` : null}
          {failed ? <small>{errorText}</small> : null}
          {!failed && output?.message ? <small>{output.message}</small> : null}
        </span>
      </div>
    );
  }

  return (
    <div className={`agent-tool-step ${failed ? 'failed' : ''} ${showCard ? 'with-card' : ''}`}>
      {showCard ? null : (
        <span className="agent-tool-label">
          {running ? <Loader2 className="spin" size={12} /> : null}
          {!running && !failed ? <Check size={12} /> : null}
          {failed ? <AlertTriangle size={12} /> : null}
          {label}
          {failed ? <small>{errorText}</small> : null}
        </span>
      )}
      {runs ? <RunCards runs={runs} onOpenRun={onOpenRun} /> : null}
      {showCard ? (
        <StudioAgentActionCard
          initial={output}
          token={actions.token}
          canOpenShot={actions.canOpenShot}
          onOpenShot={actions.onOpenShot}
          onOpenRun={onOpenRun}
          onCreditsChanged={actions.onCreditsChanged}
          onPlanChanged={actions.onPlanChanged}
        />
      ) : null}
    </div>
  );
}

function NoticeMessage({ notice }) {
  return (
    <div className="agent-notice" role="status">
      <span className="agent-notice-icon"><BellRing size={12} /></span>
      <div>
        <strong>{notice.title}</strong>
        {notice.lines.map((line, index) => (
          <p key={`${index}-${line}`}>{line.replace(/^-\s*/, '').replace(/(生成失败[：:])(.+)$/, (_match, prefix, reason) => `${prefix}${formatGenerationError(reason)}`)}</p>
        ))}
      </div>
    </div>
  );
}

function ReasoningBlock({ part }) {
  const streaming = part.state === 'streaming';
  if (!part.text && !streaming) return null;
  return (
    <details className="agent-reasoning">
      <summary>
        {streaming ? <Loader2 className="spin" size={12} /> : <Brain size={12} />}
        {streaming ? '正在思考…' : '思考过程'}
      </summary>
      <p>{part.text}</p>
    </details>
  );
}

function UserMessage({ message }) {
  const { token } = useContext(ActionCardContext);
  const raw = message.parts.filter((part) => part.type === 'text').map((part) => part.text).join('\n');
  const notice = parseNotice(raw);
  if (notice) return <NoticeMessage notice={notice} />;
  const parsed = splitAttachments(raw);
  const references = parsed.references.length ? parsed.references : (message.metadata?.references || []);
  return (
    <div className="agent-message user">
      {references.length ? (
        <div className="agent-message-references">
          {references.map((reference) => (
            <ReferenceTile key={reference.id} reference={reference} token={token} />
          ))}
        </div>
      ) : null}
      {parsed.text ? <p>{parsed.text}</p> : null}
    </div>
  );
}

const MessageItem = memo(function MessageItem({ message, onOpenRun, composerQuestionId, pinnedActionId, sidebar }) {
  if (message.role === 'user') return <UserMessage message={message} />;
  if (message.role !== 'assistant') return null;
  const parts = message.parts.filter((part) => (
    !(pinnedActionId && planOutput(part)?.actionId === pinnedActionId)
    && !(composerQuestionId && part.toolCallId === composerQuestionId && clarificationOutput(part))
  ));
  if (!parts.length) return null;

  return (
    <div className="agent-message assistant">
      {sidebar ? <div className="agent-author"><StudioDirectorIcon size={17} />AI 导演</div> : null}
      {parts.map((part, index) => {
        const key = `${message.id}-${index}`;
        if (part.type === 'text') {
          return part.text ? <AgentMarkdown key={key} text={part.text} /> : null;
        }
        if (part.type === 'reasoning') return <ReasoningBlock key={key} part={part} />;
        if (toolNameOf(part)) return <ToolStep key={key} part={part} onOpenRun={onOpenRun} />;
        return null;
      })}
    </div>
  );
});

/** Ready attachments for library images not already attached, within the per-message cap. */
function libraryAttachments(assets, current) {
  const knownIds = new Set(current.map(({ id }) => id));
  const fresh = [];
  for (const asset of assets || []) {
    if (!asset?.id || knownIds.has(asset.id)) continue;
    knownIds.add(asset.id);
    fresh.push(asset);
  }
  const accepted = fresh.map((asset) => ({
    localId: `lib-${asset.id}`,
    file: null,
    name: asset.name || asset.id,
    mediaType: 'image',
    previewUrl: '',
    thumbUrl: asset.thumbUrl || '',
    status: 'ready',
    id: asset.id,
    error: '',
  }));
  return accepted;
}

function ChatPane({
  modelRef,
  modelPicker,
  conversationId,
  userId,
  initialMessages,
  initialLatestPlan,
  planHost,
  planVisible = true,
  reviewHost = null,
  workspaceMode = false,
  splitPlan,
  initialUpdatedAt,
  initialReasoningEffort,
  initialVideoMode = 'preset',
  initialModelChoice = 'normal',
  initialExecutionMode,
  modelAccess,
  refreshModelAccess,
  initialContextUsage,
  initialBefore,
  initialVersion,
  token,
  canFillPrompt,
  onFillPrompt,
  onOpenRun,
  onOpenShot,
  onCreditsChanged,
  onWorkspaceChanged,
  onConversationChanged,
  pendingAssets,
  onPendingAssetsTaken,
  initialInspiration,
}) {
  const draftKey = directorDraftKey(userId, conversationId);
  const [initialDraft] = useState(() => readStored(draftKey));
  const [restoredDraft] = useState(() => parseDirectorDraft(initialDraft));
  const lastStoredDraft = useRef(initialDraft);
  // A user edit may take over from another tab. Async upload progress,
  // activity refreshes and chat receipts must still match our last write.
  function beginDraftEdit() {
    lastStoredDraft.current = readStored(draftKey);
  }
  const [input, setInput] = useState(restoredDraft?.input || '');
  const canFloatPlan = useMediaQuery('(min-width: 900px) and (hover: hover) and (pointer: fine)');
  const wideViewport = useMediaQuery('(min-width: 900px)');
  const floatingPlan = !workspaceMode && canFloatPlan;
  const desktopReview = !workspaceMode && wideViewport;
  const coarsePointer = useMediaQuery('(hover: none) and (pointer: coarse)');
  const [reviewChoice, setReviewChoice] = useState(null);
  const [inspiration, setInspiration] = useState(initialInspiration || restoredDraft?.inspiration || null);
  const [before, setBefore] = useState(initialBefore ?? null);
  const [historyVersion, setHistoryVersion] = useState(initialVersion ?? initialUpdatedAt);
  const [olderView, setOlderView] = useState(false);
  const [lastPlan, setLastPlan] = useState(() => newerPlan(initialLatestPlan, latestPlanInMessages(initialMessages)));
  const [pageLoading, setPageLoading] = useState(false);
  // Messages that arrive after the chat has opened slide in (studio-agent.css);
  // the history it opens with, and pages of older messages, appear as they are.
  const [liveList, setLiveList] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setLiveList(true), 400);
    return () => clearTimeout(timer);
  }, []);
  const [pageError, setPageError] = useState('');
  const olderViewRef = useRef(false);
  const pageRequestRef = useRef(null);
  const pageLoadingRef = useRef(false);
  const activityRequest = useRef(null);
  useEffect(() => () => pageRequestRef.current?.abort(), []);
  useEffect(() => () => activityRequest.current?.abort(), []);
  const uploads = useUploads(token);
  const [reasoningEffort, setReasoningEffort] = useState(() => normalizeReasoning(restoredDraft?.reasoningEffort ?? initialReasoningEffort));
  const [activity, setActivity] = useState(null);
  const savedModelChoice = activity?.modelChoice || initialModelChoice;
  const [draftModelChoice, setDraftModelChoice] = useState(() => restoredDraft?.modelChoice ?? null);
  const [showModelRequirement, setShowModelRequirement] = useState(false);
  const modelNoticeId = useId();
  const requestedModelChoice = draftModelChoice ?? savedModelChoice;
  const waitingForModelAccess = requestedModelChoice === 'uncensored' && modelAccess === null;
  const modelChoice = requestedModelChoice === 'uncensored' && modelAccess?.uncensoredEligible ? 'uncensored' : 'normal';
  const showModelNotice = !modelAccess?.uncensoredEligible && (showModelRequirement || requestedModelChoice === 'uncensored');
  const modelNotice = modelAccess === null ? '正在检查无审查模型的使用权限。'
    : modelAccess.uncensoredSetupRequired ? '请先在管理后台保存无审查模型的连接配置。'
      : modelAccess.uncensoredEnabled ? PAID_MODEL_REQUIREMENT
      : `无审查模型暂未开放。${PAID_MODEL_REQUIREMENT}`;
  const savedVideoMode = activity?.videoMode || initialVideoMode;
  const [draftVideoMode, setDraftVideoMode] = useState(() => restoredDraft?.videoMode ?? null);
  const videoMode = draftVideoMode ?? savedVideoMode;
  // A brief asks for a proposal first. Normal new chats retain their usual default.
  const normalizedInitialExecutionMode = normalizeExecutionMode(initialExecutionMode
    ?? (initialInspiration || restoredDraft?.inspiration ? 'confirm' : undefined));
  const [savedExecutionMode, setSavedExecutionMode] = useState(normalizedInitialExecutionMode);
  const [draftExecutionMode, setDraftExecutionMode] = useState(() => (
    restoredDraft?.executionMode && restoredDraft.executionMode !== normalizedInitialExecutionMode
      ? restoredDraft.executionMode
      : null
  ));
  const executionMode = draftExecutionMode ?? savedExecutionMode;
  const [attachments, setAttachments] = useState(() => (
    restoredDraft?.attachments || libraryAttachments(initialInspiration?.assets, [])
  ));
  // The composer empties as soon as a message is sent. Until the reply arrives
  // the message is kept here, so a failure can put it back unchanged.
  const [inFlight, setInFlight] = useState(null);
  // A failed message that could not go back because a newer draft is in the way.
  const [held, setHeld] = useState(restoredDraft?.held || null);
  const composerRef = useRef({ input, inspiration });
  useEffect(() => {
    composerRef.current = { input, inspiration };
  }, [input, inspiration]);
  const pendingSend = useRef(null);
  const previousAttempt = useRef(null);
  const [unconfirmed, setUnconfirmed] = useState(Boolean(restoredDraft?.unconfirmed));
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  const [choiceFeedback, setChoiceFeedback] = useState(null);
  const [retryQuestion, setRetryQuestion] = useState(null);
  const choiceTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(choiceTimer.current), []);
  useEffect(() => {
    if (!pendingAssets?.length && readStored(draftKey) !== lastStoredDraft.current) return;
    // File objects cannot survive a reload. Keep a visible placeholder instead
    // of silently turning a partially uploaded draft into a sendable message.
    const storable = (items) => items.map(({ localId, id, name, mediaType, status }) => ({
      localId, name, mediaType,
      ...(status === 'ready' && id
        ? { status, id }
        : { status: 'error', id: '', error: '上传未完成，请移除后重新添加' }),
    }));
    // A reload while the reply is pending restores the message being sent.
    const empty = !input && !inspiration && !attachments.length;
    const draft = empty && inFlight ? inFlight : { input, inspiration, attachments };
    const waiting = (empty ? null : inFlight) || held;
    const saved = storable(draft.attachments);
    const value = unconfirmed || draft.input || draft.inspiration || saved.length || waiting || draftVideoMode || draftModelChoice || draftExecutionMode
      ? JSON.stringify({
        input: draft.input, inspiration: draft.inspiration, attachments: saved, unconfirmed, reasoningEffort,
        ...(waiting && { held: { ...waiting, attachments: storable(waiting.attachments) } }),
        videoMode: draftVideoMode,
        // Preserve confirmation on reload even when it matched the server at
        // the time of composing. Do not grant a new automatic-mode override.
        modelChoice: draftModelChoice, executionMode: executionMode === 'confirm' ? 'confirm' : draftExecutionMode,
      }) : null;
    writeStored(draftKey, value);
    lastStoredDraft.current = value;
  }, [draftKey, input, inspiration, attachments, inFlight, held, pendingAssets, unconfirmed, reasoningEffort, draftVideoMode, draftModelChoice, draftExecutionMode, executionMode]);
  const [attachError, setAttachError] = useState('');
  const [dragging, setDragging] = useState(false);
  const [composerHeight, setComposerHeight] = useState(readComposerHeight);
  const textareaRef = useRef(null);
  const fileInputRef = useRef(null);
  const attachmentsRef = useRef(attachments);
  useEffect(() => {
    attachmentsRef.current = attachments;
  }, [attachments]);
  useEffect(() => () => {
    attachmentsRef.current.forEach((item) => item.previewUrl && URL.revokeObjectURL(item.previewUrl));
  }, []);
  const restoreDraft = useCallback((draft) => {
    attachmentsRef.current = draft.attachments;
    composerRef.current = { input: draft.input, inspiration: draft.inspiration };
    setInput(draft.input);
    setInspiration(draft.inspiration);
    setAttachments(draft.attachments);
  }, []);
  const listRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const transport = useMemo(() => new DefaultChatTransport({
    api: `${API_BASE_URL}/studio-agent/chat`,
    fetch: directorFetch,
    headers: { Authorization: `Bearer ${token}` },
    prepareSendMessagesRequest: async ({ id, messages, trigger, body, requestMetadata }) => {
      // Keep the SDK's local echo unique even if a previous partial reply
      // remains visible. Only the newest user turn goes over the wire.
      const key = await requestMetadata.reserveTurn();
      return { body: { ...body, id, trigger, messageId: key, messages: [{ ...messages.at(-1), id: key }] } };
    },
  }), [token]);

  // What the server had when these messages were loaded; a newer stamp means the
  // AI 导演 wrote something on its own (following up on a plan) and we reload.
  const serverStampRef = useRef(initialUpdatedAt ?? null);
  const busyRef = useRef(false);
  const [stoppingRetries, setStoppingRetries] = useState(false);
  const [retryStopResult, setRetryStopResult] = useState(null);
  const contextUsage = activity?.contextUsage || initialContextUsage;
  const checkActivityRef = useRef(() => {});

  const { messages, sendMessage, setMessages, status, stop, error, clearError } = useChat({
    id: conversationId,
    messages: initialMessages,
    transport,
    experimental_throttle: 60,
    onError: () => {
      if (modelChoice === 'uncensored') refreshModelAccess();
    },
    onFinish: ({ isError, isAbort, isDisconnect, finishReason, messages: finishedMessages }) => {
      if (!mounted.current) return;
      const interrupted = isError || isAbort || isDisconnect || finishReason === 'error';
      const latestPlan = latestPlanInMessages(finishedMessages);
      setLastPlan((current) => newerPlan(current, latestPlan));
      const sent = pendingSend.current;
      pendingSend.current = null;
      // A failed request keeps its text and attachments in the composer.
      // Remove only its local echo, never an answer that already started streaming.
      if (interrupted && sent && finishedMessages.at(-1)?.id === sent.messageId) {
        setMessages((current) => current.at(-1)?.id === sent.messageId ? current.slice(0, -1) : current);
      }
      if (interrupted && sent?.question) setRetryQuestion(sent.question);
      if (sent) setInFlight(null);
      if (interrupted && sent && hasContent(sent.draft)) {
        if (hasContent({ ...composerRef.current, attachments: attachmentsRef.current })) setHeld(sent.draft);
        else restoreDraft(sent.draft);
      }
      if (sent && !interrupted) {
        void sent.attempt?.finishTurn();
        setUnconfirmed(false);
        setActivity((current) => ({ ...current, modelChoice: sent.body.modelChoice, videoMode: sent.body.videoMode }));
        setDraftModelChoice(null);
        setDraftVideoMode(null);
        setSavedExecutionMode(sent.body.executionMode);
        setDraftExecutionMode(null);
        sent.draft.attachments.forEach((item) => item.previewUrl && URL.revokeObjectURL(item.previewUrl));
      }
      // Reconcile an interrupted reply with any work already saved by the server.
      checkActivityRef.current({ adopt: !interrupted });
      const lastAssistant = finishedMessages.findLast((item) => item.role === 'assistant');
      if (lastAssistant?.parts?.some((part) => WORKSPACE_MUTATING_TOOLS.has(toolNameOf(part)))) {
        onCreditsChanged?.();
        onWorkspaceChanged?.();
      }
      if (!isError) onConversationChanged?.();
    },
  });

  const visiblePlan = useMemo(() => olderView ? null : latestPlanInMessages(messages), [messages, olderView]);
  const pinnedPlan = newerPlan(lastPlan, visiblePlan);
  const pinnedId = pinnedPlan?.actionId ?? null;
  // The web column can show the latest plan alongside the conversation.
  // Remember explicit choices only for this plan, including across polling.
  const reviewing = Boolean(pinnedId && desktopReview && planVisible
    && (reviewChoice?.id === pinnedId ? reviewChoice.open : floatingPlan));
  const closeReview = useCallback(() => {
    if (pinnedId) setReviewChoice({ id: pinnedId, open: false });
  }, [pinnedId]);
  const busy = status === 'submitted' || status === 'streaming';
  useEffect(() => {
    busyRef.current = busy;
  }, [busy]);

  const checkActivity = useCallback(async ({ adopt = false } = {}) => {
    if (activityRequest.current && !adopt) return;
    activityRequest.current?.abort();
    const controller = new AbortController();
    activityRequest.current = controller;
    const path = `/studio-agent/conversations/${encodeURIComponent(conversationId)}`;
    try {
      const latest = await apiRequest(`${path}/activity`, { authToken: token, signal: controller.signal });
      if (controller.signal.aborted) return;
      setActivity(latest);
      // Activity from another client may require confirmation, but must not
      // silently turn an open composer or a 409 retry into a paid request.
      if (latest.executionMode === 'confirm') {
        setSavedExecutionMode('confirm');
        setDraftExecutionMode((current) => current === 'confirm' ? null : current);
      }
      if (!latest.exists || latest.updatedAt === serverStampRef.current) return;
      if (adopt) {
        serverStampRef.current = latest.updatedAt;
        setHistoryVersion(latest.updatedAt);
        if (Number.isFinite(latest.uiMessageCount)) setBefore(Math.max(0, latest.uiMessageCount - 50) || null);
        setMessages((current) => current.length > 50 ? current.slice(-50) : current);
        return;
      }
      if (busyRef.current || latest.directorWorking || olderViewRef.current || pageLoadingRef.current) return;
      const data = await apiRequest(path + '?limit=50', { authToken: token, signal: controller.signal });
      if (busyRef.current || olderViewRef.current || pageLoadingRef.current || controller.signal.aborted) return;
      serverStampRef.current = data.updatedAt;
      setBefore(data.before ?? null);
      setHistoryVersion(data.version ?? data.updatedAt);
      setLastPlan((current) => newerPlan(current, data.latestPlan));
      setMessages(data.messages || []);
    } catch {
      // Keep what is on screen; the next check tries again.
    } finally {
      if (activityRequest.current === controller) activityRequest.current = null;
    }
  }, [conversationId, token, setMessages]);
  useEffect(() => {
    checkActivityRef.current = checkActivity;
  }, [checkActivity]);

  // Look once when the conversation opens (a plan may have moved on meanwhile),
  // then keep looking while a plan is being followed up.
  useEffect(() => {
    const timer = window.setTimeout(() => checkActivity(), 0);
    return () => window.clearTimeout(timer);
  }, [checkActivity]);
  const following = Boolean(activity?.following || activity?.directorWorking);
  useEffect(() => {
    if (!following) return undefined;
    const timer = window.setInterval(() => { if (!document.hidden) checkActivity(); }, ACTIVITY_POLL_MS);
    return () => window.clearInterval(timer);
  }, [following, checkActivity]);
  const directorWorking = Boolean(activity?.directorWorking) && !busy;

  async function stopConversationRetries() {
    setStoppingRetries(true);
    setRetryStopResult(null);
    try {
      const result = await apiRequest(`/studio-agent/conversations/${encodeURIComponent(conversationId)}/stop-retries`, {
        method: 'POST',
        authToken: token,
      });
      setRetryStopResult({ message: result.message });
      checkActivity();
    } catch (requestError) {
      setRetryStopResult({ message: formatUserError(requestError.message), error: true });
    } finally {
      setStoppingRetries(false);
    }
  }

  const promptFill = useMemo(
    () => ({ canFill: canFillPrompt, onFill: (text) => { closeReview(); return onFillPrompt(text); } }),
    [canFillPrompt, onFillPrompt, closeReview],
  );
  const onPlanChanged = useCallback(() => {
    setRetryStopResult(null);
    checkActivity({ adopt: true });
  }, [checkActivity]);
  const actionCards = useMemo(
    () => ({ token, canOpenShot: canFillPrompt, onOpenShot: (shot) => { closeReview(); onOpenShot(shot); }, onCreditsChanged, onPlanChanged }),
    [token, canFillPrompt, onOpenShot, onCreditsChanged, onPlanChanged, closeReview],
  );
  const lastMessage = messages.at(-1);
  const questionPart = lastMessage?.role === 'assistant'
    ? lastMessage.parts.findLast(clarificationOutput)
    : null;
  const latestQuestion = questionPart && { ...questionPart.output, id: questionPart.toolCallId };
  const composerQuestion = !olderView ? choiceFeedback?.question || latestQuestion || retryQuestion : null;
  const waitingForFirstToken = status === 'submitted' || (status === 'streaming' && lastMessage?.role !== 'assistant');

  async function changeMessagePage(older) {
    if (busy || directorWorking || pageLoading) return;
    pageRequestRef.current?.abort();
    const controller = new AbortController();
    pageRequestRef.current = controller;
    activityRequest.current?.abort();
    pageLoadingRef.current = true;
    setPageLoading(true); setPageError('');
    try {
      const params = new URLSearchParams({ limit: '50' });
      if (older) { params.set('before', String(before)); params.set('version', String(historyVersion)); }
      const data = await apiRequest('/studio-agent/conversations/' + encodeURIComponent(conversationId) + '?' + params, { authToken: token, signal: controller.signal });
      if (controller.signal.aborted) return;
      olderViewRef.current = older; setOlderView(older);
      setLastPlan((current) => newerPlan(newerPlan(current, pinnedPlan), data.latestPlan));
      stickToBottomRef.current = !older;
      setMessages(data.messages || []); setBefore(data.before ?? null); setHistoryVersion(data.version ?? data.updatedAt);
      if (!older) serverStampRef.current = data.updatedAt;
      requestAnimationFrame(() => { if (listRef.current) listRef.current.scrollTop = older ? 0 : listRef.current.scrollHeight; });
    } catch (error) { if (!controller.signal.aborted) setPageError(error.message); }
    finally { if (pageRequestRef.current === controller) { pageLoadingRef.current = false; if (!controller.signal.aborted) setPageLoading(false); } }
  }

  useEffect(() => {
    const list = listRef.current;
    // An empty chat shows the welcome page, which reads from its top.
    if (!messages.length) {
      if (list) list.scrollTop = 0;
      return undefined;
    }
    const frame = requestAnimationFrame(() => { if (list && stickToBottomRef.current) list.scrollTop = list.scrollHeight; });
    return () => cancelAnimationFrame(frame);
  }, [messages, status]);

  // Action cards grow after they load their live state; stay pinned to the newest content.
  useEffect(() => {
    const list = listRef.current;
    if (!list || typeof MutationObserver === 'undefined') return undefined;
    let frame = null;
    const observer = new MutationObserver(() => {
      if (frame !== null) return;
      frame = requestAnimationFrame(() => {
        frame = null;
        if (stickToBottomRef.current && !list.querySelector('.agent-welcome')) list.scrollTop = list.scrollHeight;
      });
    });
    observer.observe(list, { childList: true, subtree: true, characterData: true });
    return () => { observer.disconnect(); if (frame !== null) cancelAnimationFrame(frame); };
  }, []);

  function handleScroll() {
    const list = listRef.current;
    if (!list) return;
    stickToBottomRef.current = list.scrollHeight - list.scrollTop - list.clientHeight < 80;
  }

  function updateAttachment(localId, changes) {
    setAttachments((current) => current.map((item) => (item.localId === localId ? { ...item, ...changes } : item)));
  }

  function removeAttachment(localId) {
    beginDraftEdit();
    setAttachError('');
    uploads.cancel(attachmentsRef.current.find((item) => item.localId === localId)?.uploadKey);
    setAttachments((current) => {
      const removed = current.find((item) => item.localId === localId);
      if (removed?.previewUrl) URL.revokeObjectURL(removed.previewUrl);
      return current.filter((item) => item.localId !== localId);
    });
  }

  async function uploadAttachment(item) {
    try {
      const uploaded = await uploads.upload({
        file: item.file, kind: item.mediaType, key: item.uploadKey,
        onStatus: (status) => {
          if (status !== 'ready') updateAttachment(item.localId, { status, error: '' });
        },
      });
      const mediaType = uploaded?.mediaType || item.mediaType;
      if (typeof uploaded?.id !== 'string' || !uploaded.id.trim() || !['image', 'video', 'audio'].includes(mediaType)) {
        throw new Error('未收到有效的素材信息');
      }
      updateAttachment(item.localId, { status: 'ready', id: uploaded.id.trim(), mediaType, error: '' });
    } catch (uploadError) {
      updateAttachment(item.localId, { status: 'error', error: uploadError.message });
    }
  }

  function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setAttachError('');
    const accepted = files.map((file) => {
      const mediaType = mediaKindOfFile(file);
      const uploadKey = createUploadKey();
      return {
        localId: `att-${uploadKey}`,
        file: mediaType ? file : null,
        name: file.name,
        mediaType,
        previewUrl: mediaType === 'image' && !/\.(heic|heif|avif)$/i.test(file.name) ? URL.createObjectURL(file) : '',
        status: mediaType ? 'queued' : 'error',
        uploadKey,
        id: '',
        error: mediaType ? '' : '不支持此文件格式，请移除后重新添加',
      };
    });
    if (!accepted.length) return;
    beginDraftEdit();
    attachmentsRef.current = [...attachmentsRef.current, ...accepted];
    setAttachments((current) => [...current, ...accepted]);
    accepted.filter(item => item.file).forEach(uploadAttachment);
  }

  // Library images arrive from the workspace already uploaded. Adopt each
  // queued batch while rendering, then tell the workspace it was taken.
  const [adoptedAssets, setAdoptedAssets] = useState(null);
  if (pendingAssets?.length && pendingAssets !== adoptedAssets) {
    setAdoptedAssets(pendingAssets);
    const accepted = libraryAttachments(pendingAssets, attachments);
    setAttachError('');
    if (accepted.length) setAttachments([...attachments, ...accepted]);
  }
  useEffect(() => {
    if (!pendingAssets?.length) return;
    onPendingAssetsTaken?.();
    textareaRef.current?.focus();
  }, [pendingAssets, onPendingAssetsTaken]);
  useEffect(() => {
    if (initialInspiration) textareaRef.current?.focus();
  }, [initialInspiration]);

  function addLibraryAsset(asset) {
    const current = attachmentsRef.current;
    const accepted = libraryAttachments([asset], current);
    setAttachError('');
    if (!accepted.length) return;
    beginDraftEdit();
    attachmentsRef.current = [...current, ...accepted];
    setAttachments((items) => [...items, ...accepted]);
  }

  const uploading = attachments.some((item) => ['queued', 'uploading'].includes(item.status));
  const readyAttachments = attachments.filter((item) => item.status === 'ready' && item.id);
  const attachmentsBlocked = readyAttachments.length !== attachments.length;
  const uniqueAttachments = [...new Map(readyAttachments.map(item => [item.id, item])).values()];
  const failedAttachment = attachments.find(item => item.status === 'error');
  const briefImages = inspiration?.assets.filter((asset) => readyAttachments.some(({ id }) => id === asset.id)) || [];
  const characterImages = briefImages.filter((asset) => assetCategory(asset) === 'character');
  const sceneImages = briefImages.filter((asset) => assetCategory(asset) === 'scene');
  const roleAssignments = characterImages.filter((asset) => asset.role?.trim()).map((asset) => `- ${asset.role.trim()}：素材 ID ${asset.id}`);
  const inspirationText = [
    inspiration?.brief,
    characterImages.length > 0 && '请使用附带的角色参考图保持角色形象一致。',
    roleAssignments.length > 0 && `参考图对应角色\n${roleAssignments.join('\n')}`,
    sceneImages.length > 0 && `场景参考图\n${sceneImages.map((asset) => `- ${asset.name.slice(0, 40)}：素材 ID ${asset.id}`).join('\n')}\n请参考这些图的环境与布景。`,
  ].filter(Boolean).join('\n\n');

  function swapHeldDraft() {
    const current = { input, inspiration, attachments };
    beginDraftEdit();
    restoreDraft(held);
    setHeld(hasContent(current) ? current : null);
  }

  function submit(text, question = null) {
    const trimmed = [inspirationText, text.trim()].filter(Boolean).join('\n\n');
    if (olderView || pageLoading) { setPageError('请先返回最新消息后继续对话'); return; }
    if (busy || uploading || waitingForModelAccess || pendingSend.current) return;
    if (attachmentsBlocked || attachmentsRef.current.some(item => item.status !== 'ready' || !item.id)) return;
    if (!trimmed && !readyAttachments.length) return;
    clearError();
    stickToBottomRef.current = true;
    setRetryQuestion(null);
    const messageId = generateId();
    setUnconfirmed(true);
    // These choices are part of the pending turn's identity. Keep them even
    // when they match the current server defaults, until this send succeeds.
    setDraftVideoMode(videoMode);
    setDraftModelChoice(modelChoice);
    const body = { reasoningEffort: normalizeReasoning(reasoningEffort), videoMode, modelChoice, executionMode,
      ...(executionMode === 'auto' && { qualityPolicy: 'director-v1' }) };
    const sent = { messageId, question, body, draft: { input, inspiration, attachments } };
    pendingSend.current = sent;
    setInFlight(sent.draft);
    restoreDraft({ input: '', inspiration: null, attachments: [] });
    const referenceIds = uniqueAttachments.map((item) => item.id);
    const reserveTurn = async () => {
      const attempt = await pendingSubmission(API_BASE_URL, userId,
        ['director-chat', conversationId, trimmed, referenceIds, body], previousAttempt.current);
      if (!mounted.current || pendingSend.current !== sent) throw new Error('对话已切换，请确认后再发送。');
      previousAttempt.current = sent.attempt = attempt;
      return attempt.key;
    };
    sendMessage({
      id: messageId, role: 'user', parts: [{ type: 'text', text: trimmed }],
      metadata: readyAttachments.length ? {
        referenceIds,
        // Only for showing thumbnails until the conversation is reloaded from the server.
        references: uniqueAttachments.map((item) => ({ id: item.id, name: item.name, mediaType: item.mediaType })),
      } : undefined,
    }, { body, metadata: { reserveTurn } });
    setAttachError('');
    return true;
  }

  function submitDraft() {
    if (!choiceFeedback) submit(input, composerQuestion);
  }

  function answerClarification(question, answer) {
    const text = [`「${question.question}」我选择：${answer}`, input.trim()].filter(Boolean).join('\n\n');
    if (!submit(text, question)) return;
    setChoiceFeedback({ question, answer });
    window.clearTimeout(choiceTimer.current);
    choiceTimer.current = window.setTimeout(() => setChoiceFeedback(null), CHOICE_FEEDBACK_MS);
  }

  function handleDrop(event) {
    event.preventDefault();
    setDragging(false);
    if (isAssetDrag(event.dataTransfer)) {
      const asset = readDraggedAsset(event.dataTransfer);
      if (asset) addLibraryAsset(asset);
      return;
    }
    if (event.dataTransfer?.files?.length) addFiles(event.dataTransfer.files);
  }

  function handlePaste(event) {
    const files = Array.from(event.clipboardData?.files || []);
    if (files.length) {
      event.preventDefault();
      addFiles(files);
    }
  }

  function handleKeyDown(event) {
    // isComposing: Enter confirms an IME candidate (Chinese input) and must not send.
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submitDraft();
    }
  }

  const draftText = [inspirationText, input].filter(Boolean).join('\n\n');
  const composerStatus = uploading ? `正在上传素材，已完成 ${readyAttachments.length} / ${attachments.length}` : directorWorking ? '跟进中，可发送「停止重试」'
      : !busy && executionMode === 'auto' && (draftText.trim() || readyAttachments.length)
        ? '全托管可自动生成并扣积分。逐镜验收、整片联审，未设限时重试和质量重拍不限次，成功后重拍另扣积分。' : '';
  const context = modelChoice === savedModelChoice ? composerContext(contextUsage, draftText) : null;

  function fillStarter(starter) {
    beginDraftEdit();
    setInput((current) => current.trim() ? current.trimEnd() + '\n' + starter.text : starter.text);
    if (starter.mode) setDraftVideoMode(starter.mode);
    textareaRef.current?.focus();
  }

  const openResult = useCallback((runId) => {
    closeReview();
    onOpenRun(runId);
  }, [onOpenRun, closeReview]);

  // A plan that replaces the pinned one while the chat is open is announced
  // (it flashes and reads 已更新); the plan a conversation opens with is not.
  const [planArrival, setPlanArrival] = useState({ seen: pinnedId, arrived: null });
  if (pinnedId !== planArrival.seen) {
    setPlanArrival({ seen: pinnedId, arrived: planArrival.seen && pinnedId ? pinnedId : planArrival.arrived });
  }

  // Opening the plan unfolds it in the creation column above the title and
  // composer; the column glides down and keeps scrolling (motion.css, unfold).
  function toggleReview() {
    const opening = !reviewing;
    runViewTransition(() => {
      flushSync(() => setReviewChoice({ id: pinnedId, open: opening }));
      if (opening && floatingPlan) window.scrollTo({ top: 0, left: 0 });
    }, { kind: 'unfold' });
  }

  const pinnedCard = pinnedPlan && (
    <StudioAgentActionCard key={pinnedPlan.actionId} initial={pinnedPlan} pinned
      floating={floatingPlan} sidePane={!floatingPlan && splitPlan}
      reviewing={reviewing} inlineDefaultOpen={wideViewport}
      onReview={desktopReview ? toggleReview : undefined}
      announce={planArrival.arrived === pinnedPlan.actionId}
      reviewHost={reviewHost}
      {...actionCards} onOpenRun={openResult} />
  );

  const composerAttachments = attachments.length ? (
    <>
      <div className="agent-composer-attachments">
        {attachments.map((item) => (
          <ReferenceTile
            key={item.localId}
            reference={item}
            token={token}
            onRemove={() => removeAttachment(item.localId)}
            onRetry={item.status === 'error' && item.file ? () => uploadAttachment(item) : undefined}
          />
        ))}
      </div>
      {failedAttachment ? (
        <p role="alert" className="agent-attach-error">
          {formatUserError(failedAttachment.error).replace(/[。.!！]+$/, '')}。{failedAttachment.file ? '请重试或移除后再发送。' : ''}
        </p>
      ) : null}
      {readyAttachments.length > uniqueAttachments.length && <p className="agent-composer-status">重复素材只发送一次。</p>}
    </>
  ) : null;

  const composerInspiration = inspiration ? (
    <div className="agent-inspiration-brief">
      <details><summary>已带入灵感简报</summary><p>{inspirationText}</p></details>
      <button type="button" className="agent-icon-button" aria-label="移除灵感简报" onClick={() => { beginDraftEdit(); setInspiration(null); }}>
        <Trash2 size={14} />
      </button>
    </div>
  ) : null;

  const composerTextarea = (
    <textarea
      ref={textareaRef}
      style={composerHeight ? { height: composerHeight, maxHeight: 'none' } : undefined}
      aria-label="给 AI 导演发消息"
      placeholder={composerQuestion ? '也可以直接写下你的答案…' : videoMode === 'frames2video'
        ? '描述你想做的视频。可附上首尾帧，缺少的画面由导演准备。'
        : workspaceMode ? '描述你想做的视频，或拖入参考素材…'
          : coarsePointer ? '写下想法，或添加参考素材…' : '写下想法，或拖入参考素材…'}
      rows={workspaceMode && !composerQuestion ? 1 : (composerQuestion ? 2 : 3)}
      value={input}
      onChange={(event) => { beginDraftEdit(); setInput(event.target.value); }}
      onKeyDown={handleKeyDown}
      onPaste={handlePaste}
    />
  );

  const composerFileInput = (
    <input
      ref={fileInputRef}
      type="file"
      accept={ATTACHMENT_ACCEPT}
      multiple
      hidden
      onChange={(event) => {
        addFiles(event.target.files);
        event.target.value = '';
      }}
    />
  );

  function selectCloudModel(choice) {
    const blocked = choice === 'uncensored' && !modelAccess?.uncensoredEligible;
    setShowModelRequirement(blocked);
    if (!blocked) {
      beginDraftEdit();
      setDraftModelChoice(!unconfirmed && choice === savedModelChoice ? null : choice);
    }
  }
  useImperativeHandle(modelRef, () => ({
    selectCloudModel,
    // Offer a plain, unsent brief only. A pending confirmation, attachments
    // and prior messages belong to the conversation that collected them.
    draftText: !unconfirmed && !inspiration && !attachments.length && !input.trimStart().startsWith('/') ? input : '',
  }));

  const composerTools = (
    <div className="agent-composer-tools">
      <SingleDropdownControl compact type="director" label="执行模式" icon={ModeFullAccessIcon}
        value={executionMode} options={EXECUTION_MODE_OPTIONS} disabled={busy || directorWorking}
        onChange={(choice) => { beginDraftEdit(); setDraftExecutionMode(choice === savedExecutionMode ? null : choice); }} />
      <DirectorModelPicker {...modelPicker} onCloud={selectCloudModel}
        value={waitingForModelAccess ? 'uncensored' : modelChoice}
        disabled={busy || directorWorking}
        describedBy={showModelNotice ? modelNoticeId : undefined} />
      <SingleDropdownControl compact type="director" label="分镜生成方式" icon={DirectorPresetVideoIcon}
        value={videoMode} options={VIDEO_MODE_OPTIONS} disabled={busy || directorWorking}
        onChange={(choice) => { beginDraftEdit(); setDraftVideoMode(!unconfirmed && choice === savedVideoMode ? null : choice); }} />
      <SingleDropdownControl compact align="end" type="director" label="思考强度" icon={ThoughtMediumIcon}
        value={reasoningEffort} options={REASONING_OPTIONS} disabled={busy || directorWorking}
        onChange={(choice) => { beginDraftEdit(); setReasoningEffort(choice); }} />
    </div>
  );

  const composerContextUsage = (
    <div
      // Plenty of room left: only the thin bar shows, the numbers stay in the tooltip.
      className={context?.omittedTurns > 0
        ? 'agent-context-usage trimmed'
        : context?.percent >= 90 ? 'agent-context-usage near-limit'
          : context && context.percent < CONTEXT_QUIET_BELOW ? 'agent-context-usage is-quiet' : 'agent-context-usage'}
      title={contextTitle(context)}
      aria-label={context
        ? `对话历史占用约 ${Math.round(context.used).toLocaleString()} / ${context.max.toLocaleString()} tokens`
          + (context.omittedTurns > 0 ? `，已省略较早的 ${context.omittedTurns} 轮对话` : '')
        : '正在读取上下文占用'}
    >
      <span className="agent-context-summary">{context ? (
        <>
          <span className="agent-context-label">历史 ≈ </span>
          {context.omittedTurns > 0 ? (
            // The bar is full while turns are being left out; say so before the numbers.
            <>
              <span className="agent-context-trimmed">已省略较早 {context.omittedTurns} 轮</span>
              {' · ' + formatContextTokens(context.used) + ' / ' + formatContextTokens(context.max)}
            </>
          ) : formatContextTokens(context.used) + ' / ' + formatContextTokens(context.max) + ' · ' + context.percent.toFixed(1) + '%'}
        </>
      ) : '上下文读取中…'}</span>
      {context ? <span className="agent-context-track" role="progressbar" aria-label="上下文占用" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Number(context.percent.toFixed(1))}>
        <i style={{ width: context.percent + '%' }} />
      </span> : null}
    </div>
  );

  const composerSendButton = busy ? (
    <button className="agent-send stop" type="button" title="停止回复" aria-label="停止回复" onClick={stop}>
      <Square size={12} />
    </button>
  ) : (
    <button
      className="agent-send"
      type="submit"
      title="发送"
      aria-label="发送"
      disabled={(!input.trim() && !inspiration && !readyAttachments.length) || attachmentsBlocked || waitingForModelAccess || Boolean(choiceFeedback)}
    >
      <ArrowUp size={16} />
    </button>
  );

  const composerModelNotice = (
    <div id={modelNoticeId} role="status" aria-atomic="true">
      {showModelNotice ? (
        <p className={modelAccess === null ? 'agent-model-notice is-pending' : 'agent-model-notice'}>
          {modelAccess === null ? <Loader2 className="spin" size={13} /> : <LockKeyhole size={13} />}
          <span>{modelNotice}</span>
        </p>
      ) : null}
    </div>
  );

  return (
    <>
      {floatingPlan && planHost ? createPortal(pinnedCard, planHost) : pinnedCard}
      <div className={`agent-message-list ${liveList && !olderView && !pageLoading ? 'is-live' : ''}`} ref={listRef} onScroll={handleScroll}>
        {reviewing && <h2 className="agent-discussion-title">方案讨论</h2>}
        {(before !== null || olderView) ? <div className="agent-history-paging">
          {before !== null ? <button type="button" disabled={pageLoading || busy || directorWorking} onClick={() => changeMessagePage(true)}>查看更早消息</button> : null}
          {olderView ? <button type="button" disabled={pageLoading} onClick={() => changeMessagePage(false)}>返回最新消息</button> : null}
          <small>{pageLoading ? '正在加载…' : olderView ? '正在查看历史，返回最新消息后可继续对话' : '完整历史保存在服务端'}</small>
        </div> : null}
        {pageError ? <p role="alert" className="agent-error">{pageError} <button type="button" onClick={() => changeMessagePage(false)}>读取最新消息</button></p> : null}
        {messages.length === 0 ? (
          workspaceMode ? (
            <div className="agent-welcome is-desktop">
              <h2>今天想拍点什么？</h2>
            </div>
          ) : (
            <DirectorWelcome onFill={fillStarter} />
          )
        ) : null}
        <PromptFillContext.Provider value={promptFill}>
          <ActionCardContext.Provider value={actionCards}>
            {messages.slice(-60).map((message) => (
              <MessageItem key={message.id} sidebar={!workspaceMode} message={message} onOpenRun={openResult}
                pinnedActionId={pinnedPlan?.actionId}
                composerQuestionId={composerQuestion?.id} />
            ))}
          </ActionCardContext.Provider>
        </PromptFillContext.Provider>
        {waitingForFirstToken ? (
          <div className="agent-message assistant">
            <span className="agent-typing" aria-label="正在回复"><i /><i /><i /></span>
          </div>
        ) : null}
        {directorWorking ? (
          <div className="agent-message assistant agent-director-working" role="status">
            <span className="agent-typing" aria-hidden="true"><i /><i /><i /></span>
            <small>AI 导演正在根据生成结果处理…</small>
          </div>
        ) : null}
        {error ? (
          <div className="agent-error" role="alert">
            <AlertTriangle size={14} />
            <span>{describeError(error)}</span>
          </div>
        ) : null}
        {unconfirmed && !busy && !error ? (
          <p className="agent-attach-error" role="status">上次回复未确认，任务可能已执行。原样重新发送不会重复下单。</p>
        ) : null}
      </div>

      {(activity?.following || stoppingRetries || retryStopResult) ? (
        <div className="agent-follow-state agent-conversation-retries">
          {retryStopResult ? (
            <span role={retryStopResult.error ? 'alert' : 'status'}>{retryStopResult.message}</span>
          ) : null}
          {(activity?.following || stoppingRetries) ? (
            <button type="button" disabled={stoppingRetries} onClick={stopConversationRetries}>
              {stoppingRetries ? '正在停止重试…' : '停止本对话重试'}
            </button>
          ) : null}
        </div>
      ) : null}

      {held && !busy ? (
        <div className="agent-follow-state agent-conversation-retries">
          <span role="status">上一条消息没有收到完整回复，已为你保留。</span>
          <button type="button" onClick={swapHeldDraft}>{hasContent({ input, inspiration, attachments }) ? '与当前草稿互换' : '放回输入框'}</button>
          <button type="button" onClick={() => { beginDraftEdit(); setHeld(null); }}>不再保留</button>
        </div>
      ) : null}

      <form
        className={`agent-composer${workspaceMode ? ' is-desktop-composer' : ''}${dragging ? ' dragging' : ''}${composerQuestion ? ' has-question' : ''}`}
        onSubmit={(event) => {
          event.preventDefault();
          submitDraft();
        }}
        onDragOver={(event) => {
          if (event.dataTransfer?.types?.includes('Files') || isAssetDrag(event.dataTransfer)) {
            event.preventDefault();
            setDragging(true);
          }
        }}
        onDragLeave={(event) => {
          if (!event.currentTarget.contains(event.relatedTarget)) setDragging(false);
        }}
        onDrop={handleDrop}
      >
        {workspaceMode ? (
          <>
            <div className="dt-agent-card">
              <ComposerResizeHandle textareaRef={textareaRef} height={composerHeight} onChange={setComposerHeight} />
              {composerInspiration}
              {composerAttachments}
              {attachError ? <p className="agent-attach-error" role="alert">{formatUserError(attachError)}</p> : null}
              {composerQuestion ? (
                <ComposerQuestion key={composerQuestion.id} question={composerQuestion} selectedAnswer={choiceFeedback?.answer}
                  disabled={busy || attachmentsBlocked || pageLoading} onAnswer={answerClarification} />
              ) : null}
              <div className="dt-agent-input-row">
                {composerFileInput}
                <button
                  type="button"
                  className="agent-attach-button"
                  title="上传参考图、视频或音频"
                  aria-label="上传参考素材"
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Plus size={17} />
                </button>
                {composerTextarea}
                {composerSendButton}
              </div>
            </div>
            {composerStatus ? <p className="agent-composer-status" role="status">{composerStatus}</p> : null}
            {composerModelNotice}
            <div className="dt-agent-subbar">
              {composerTools}
              {composerContextUsage}
            </div>
          </>
        ) : (
          <>
            <ComposerResizeHandle textareaRef={textareaRef} height={composerHeight} onChange={setComposerHeight} />
            {composerInspiration}
            {composerAttachments}
            {attachError ? <p className="agent-attach-error" role="alert">{formatUserError(attachError)}</p> : null}
            {composerQuestion ? (
              <ComposerQuestion key={composerQuestion.id} question={composerQuestion} selectedAnswer={choiceFeedback?.answer}
                disabled={busy || attachmentsBlocked || pageLoading} onAnswer={answerClarification} />
            ) : null}
            {composerTextarea}
            {composerStatus ? <p className="agent-composer-status" role="status">{composerStatus}</p> : null}
            {composerModelNotice}
            <div className="agent-composer-footer">
              {composerFileInput}
              <button
                type="button"
                className="agent-attach-button"
                title="上传参考图、视频或音频"
                aria-label="上传参考素材"
                onClick={() => fileInputRef.current?.click()}
              >
                <Plus size={19} />
              </button>
              {composerTools}
              {composerContextUsage}
              {composerSendButton}
            </div>
          </>
        )}
      </form>
      {workspaceMode && messages.length === 0 && !pinnedPlan ? (
        <div className="dt-agent-starters">
          {DIRECTOR_STARTERS.map((starter) => (
            <button key={starter.title} type="button" onClick={() => fillStarter(starter)}>{starter.title}</button>
          ))}
          <button type="button" onClick={() => fillStarter({ text: '我还有多少积分？最近都花在哪了？' })}>查积分</button>
          <button type="button" onClick={() => fillStarter({ text: '我最近的生成任务进度怎么样？' })}>查任务进度</button>
        </div>
      ) : null}
    </>
  );
}

function ConversationHistory({ conversations, folders, loading, error, activeId, onSelect, onDelete }) {
  const [query, setQuery] = useState('');
  if (loading) return <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在读取对话...</p>;
  if (error) return <p className="agent-history-state error">{formatUserError(error)}</p>;
  if (!conversations.length) return <p className="agent-history-state">还没有历史对话</p>;
  const keyword = query.trim().toLocaleLowerCase();
  const filtered = conversations.filter((item) => (item.title || '新对话').toLocaleLowerCase().includes(keyword));
  return (
    <>
      <label className="agent-history-search">
        <Search size={15} aria-hidden="true" />
        <input type="search" aria-label="搜索对话标题" placeholder="搜索对话标题" value={query}
          onChange={(event) => setQuery(event.target.value)} />
      </label>
      {!filtered.length ? <p className="agent-history-state" role="status">没有匹配的对话</p> : null}
      {groupConversations(filtered, folders).filter((folder) => folder.conversations.length).map((folder) => (
        <section key={folder.key} aria-label={`${folder.name}的会话`}>
          <h3 className="agent-history-folder">{folder.name}<small>{folder.conversations.length}</small></h3>
          <ul className="agent-history-list">
            {folder.conversations.map((conversation) => (
              <li key={conversation.id} className={conversation.id === activeId ? 'active' : ''}>
                <button type="button" className="agent-history-item" onClick={() => onSelect(conversation.id)}>
                  <MessageSquare size={16} aria-hidden="true" />
                  <strong title={conversation.title}>{shortTitle(conversation.title || '新对话', 16)}</strong>
                  <small>{formatConversationTime(conversation.updatedAt)}</small>
                </button>
                <button
                  type="button"
                  className="agent-history-delete"
                  aria-label={`删除对话：${conversation.title}`}
                  title="删除对话"
                  onClick={() => onDelete(conversation.id)}
                >
                  <Trash2 size={13} />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ))}
    </>
  );
}

const StudioAgentSidebar = memo(function StudioAgentSidebar({
  ref,
  auth,
  agentWorkspace,
  localLibrary,
  onLocalModeChange,
  open,
  workspaceMode = false,
  assetsOpen,
  onClose,
  canFillPrompt,
  onFillPrompt,
  onOpenRun,
  onOpenShot,
  onCreditsChanged,
  onWorkspaceChanged,
  requestedConversation,
  folders,
  onHistoryChange,
  pendingAssets,
  onPendingAssetsTaken,
  pendingInspiration,
  onPendingInspirationTaken,
  reviewHost = null,
}) {
  const storageKey = auth?.user?.id ? CONVERSATION_STORAGE_KEY + ':' + auth.user.id : CONVERSATION_STORAGE_KEY;
  const authToken = auth?.token;
  const userId = auth?.user?.id;
  const tokenRef = useRef(authToken);
  useEffect(() => {
    tokenRef.current = authToken;
  }, [authToken]);
  const [conversation, setConversation] = useState(null);
  const activeId = conversation?.id;
  const [modelAccess, setModelAccess] = useState(null);
  const refreshModelAccess = useCallback((signal) => {
    apiRequest('/studio-agent/models', { authToken, signal })
      .then((access) => { if (!signal?.aborted) setModelAccess(access); })
      .catch(() => {
        if (!signal?.aborted) setModelAccess({ uncensoredEnabled: false, uncensoredEligible: false });
      });
  }, [authToken]);
  useEffect(() => {
    if (!open || !auth?.token) return undefined;
    const controller = new AbortController();
    refreshModelAccess(controller.signal);
    return () => controller.abort();
  }, [auth?.token, open, refreshModelAccess]);
  const [view, setView] = useState('chat');
  const sourceKey = SOURCE_STORAGE_KEY + ':' + userId;
  const [source, setSource] = useState(() => hasPairedComputer(userId)
    && (readStored(sourceKey) ?? readStored(SOURCE_STORAGE_KEY)) === 'local' ? 'local' : 'director');
  const [localMounted, setLocalMounted] = useState(source === 'local');
  const chooseSource = useCallback((next) => {
    setSource(next);
    if (next === 'local') setLocalMounted(true);
  }, []);
  // Work handed to the AI 导演 (a chosen conversation, a brief, library images) brings its side forward.
  const [handedOver, setHandedOver] = useState({ requestedConversation, pendingInspiration, pendingAssets });
  if (handedOver.requestedConversation !== requestedConversation || handedOver.pendingInspiration !== pendingInspiration
    || handedOver.pendingAssets !== pendingAssets) {
    setHandedOver({ requestedConversation, pendingInspiration, pendingAssets });
    if (requestedConversation?.id || pendingInspiration || pendingAssets?.length) setSource('director');
  }
  const showingLocal = source === 'local';
  useEffect(() => { onLocalModeChange?.(showingLocal); }, [onLocalModeChange, showingLocal]);
  const modelRef = useRef(null);
  const localRef = useRef(null);
  const [draftOffer, setDraftOffer] = useState('');
  const [localRunning, setLocalRunning] = useState(false);
  const [choice, setChoice] = useState(() => readChoice(userId));
  const connection = useLocalAgent({
    active: (showingLocal && open) || localRunning, discover: open, token: authToken, userId,
    role: auth?.user?.role, onChange: onCreditsChanged,
    onUpdate: (id, event) => localRef.current?.onUpdate(id, event),
    onReconnect: () => localRef.current?.reopen(),
  });
  const { bridges } = connection;
  const computer = selectedComputer(bridges, choice, userId);
  useEffect(() => { writeChoice(userId, choice); }, [choice, userId]);
  useEffect(() => {
    if (!showingLocal || computer.authorised) writeStored(sourceKey, source);
  }, [source, sourceKey, showingLocal, computer.authorised]);

  function selectLocalModel(pc, engine) {
    if (!showingLocal) setDraftOffer(modelRef.current?.draftText || '');
    if (pc) {
      if (pc.id !== computer.bridge?.id || engine.id !== computer.agent?.id) {
        if (localRunning) return;
        if (computer.bridge) connection.forgetAccess(computer.bridge.id);
        localRef.current?.resetView();
      }
      setChoice(current => ({ bridgeId: pc.id, devices: { ...current.devices, [pc.id]: {
        ...current.devices[pc.id], agent: engine.id, name: engine.name,
      } } }));
    }
    setView('chat');
    chooseSource('local');
  }

  const modelPicker = { access: modelAccess, userId, bridges, ...computer, localRunning, onLocal: selectLocalModel };
  const [unavailable, setUnavailable] = useState('');
  const [conversations, setConversations] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [historyError, setHistoryError] = useState('');
  const [pendingIds, setPendingIds] = useState(() => new Set());
  const pendingConversationChanges = useRef(new Set());
  const historyRequestVersion = useRef(0);
  const initializedRef = useRef(false);
  const selectionVersion = useRef(0);
  const lastInspiration = useRef(null);
  const panelRef = useRef(null);
  const panelWidth = usePanelWidth(panelRef, assetsOpen, workspaceMode);
  const [planHost, setPlanHost] = useState(null);

  const startNewConversation = useCallback((initialInspiration = null) => {
    selectionVersion.current += 1;
    const id = newConversationId();
    writeStored(storageKey, id);
    setConversation({ id, messages: [], initialInspiration });
    setView('chat');
  }, [storageKey]);

  const loadConversation = useCallback(async (id) => {
    const version = ++selectionVersion.current;
    let data;
    try {
      data = await apiRequest(`/studio-agent/conversations/${encodeURIComponent(id)}?limit=50`, {
        authToken: tokenRef.current,
      });
    } catch (error) {
      if (version === selectionVersion.current) throw error;
      return;
    }
    if (version !== selectionVersion.current) return;
    if (data.id !== id) throw new Error("找不到这个对话");
    writeStored(storageKey, id);
    setConversation({ id: data.id, messages: data.messages || [], latestPlan: data.latestPlan, updatedAt: data.updatedAt,
      reasoningEffort: data.reasoningEffort, videoMode: data.videoMode, modelChoice: data.modelChoice,
      executionMode: data.executionMode, contextUsage: data.contextUsage,
      before: data.before, version: data.version });
    setView('chat');
  }, [storageKey]);

  const refreshConversations = useCallback(async () => {
    const version = ++historyRequestVersion.current;
    setHistoryLoading(true);
    setHistoryError('');
    try {
      const list = await apiRequest('/studio-agent/conversations', { authToken: tokenRef.current });
      if (version === historyRequestVersion.current) {
        setConversations(list);
        setUnavailable('');
      }
      return list;
    } catch (requestError) {
      if (version === historyRequestVersion.current) {
        if (requestError.status === 503) setUnavailable(requestError.message);
        setHistoryError(requestError.message);
      }
      throw requestError;
    } finally {
      if (version === historyRequestVersion.current) setHistoryLoading(false);
    }
  }, []);

  useEffect(() => {
    onHistoryChange?.({
      conversations, loading: historyLoading, error: historyError, activeId, unavailable: Boolean(unavailable), pendingIds,
    });
  }, [activeId, conversations, historyError, historyLoading, onHistoryChange, pendingIds, unavailable]);

  const updateConversationHistory = useCallback(() => {
    void refreshConversations().catch(() => {});
  }, [refreshConversations]);

  // The workspace history asked to show one conversation. Declared before the
  // first-open effect below, so a first open reads this id from storage.
  useEffect(() => {
    if (!requestedConversation?.id) return;
    if (!initializedRef.current) {
      writeStored(storageKey, requestedConversation.id);
      return;
    }
    loadConversation(requestedConversation.id).catch((requestError) => {
      setView('history');
      setHistoryError(requestError.message);
    });
  }, [requestedConversation, loadConversation, storageKey]);

  useEffect(() => {
    if (!open || !auth?.token || !pendingInspiration || lastInspiration.current === pendingInspiration) return;
    lastInspiration.current = pendingInspiration;
    startNewConversation(pendingInspiration);
    onPendingInspirationTaken?.(pendingInspiration);
    if (initializedRef.current && unavailable) refreshConversations().catch(() => {});
  }, [auth?.token, onPendingInspirationTaken, open, pendingInspiration, refreshConversations, startNewConversation, unavailable]);

  useEffect(() => {
    if (!open || initializedRef.current || !auth?.token) return;
    initializedRef.current = true;
    refreshConversations()
      .then(async (list) => {
        // An explicit history selection or a handoff supersedes first-open restoration.
        if (selectionVersion.current) return;
        const storedId = readStored(storageKey) || readStored(CONVERSATION_STORAGE_KEY);
        if (!storedId) {
          startNewConversation();
          return;
        }
        // A new conversation only exists on the server after its first message.
        // Keep an unsent draft without requesting a detail page that cannot exist.
        if (!Array.isArray(list) || list.some((entry) => entry.id === storedId)) {
          try {
            await loadConversation(storedId);
            return;
          } catch {
            if (selectionVersion.current > 1) return;
          }
        }
        if (parseDirectorDraft(readStored(directorDraftKey(auth.user.id, storedId)))) {
          setConversation({ id: storedId, messages: [] });
          setView('chat');
        } else {
          startNewConversation();
        }
      })
      .catch(() => {
        if (!selectionVersion.current) startNewConversation();
      });
  }, [auth?.token, auth?.user?.id, loadConversation, open, refreshConversations, startNewConversation, storageKey]);

  async function openHistory() {
    setView('history');
    try {
      await refreshConversations();
    } catch {
      // The error is shown in the history view.
    }
  }

  const selectConversation = useCallback(async (id) => {
    if (pendingConversationChanges.current.has(id)) return;
    setHistoryError('');
    try {
      await loadConversation(id);
    } catch (requestError) {
      setHistoryError(requestError.message);
    }
  }, [loadConversation]);

  const manageConversation = useCallback(async (id, changes) => {
    const pending = pendingConversationChanges.current;
    if (pending.has(id)) return;
    pending.add(id);
    setPendingIds(new Set(pending));
    const version = selectionVersion.current;
    const deleting = !changes;
    setHistoryError('');
    try {
      const result = await apiRequest(`/studio-agent/conversations/${encodeURIComponent(id)}`, {
        method: deleting ? 'DELETE' : 'PATCH',
        body: deleting ? undefined : JSON.stringify(changes),
        authToken: tokenRef.current,
      });
      if (deleting) {
        writeStored(directorDraftKey(userId, id), null);
        setConversations((current) => current.filter((item) => item.id !== id));
        if (version === selectionVersion.current && activeId === id) startNewConversation();
      } else {
        setConversations((current) => current
          .map((item) => item.id === id ? { ...item, ...result } : item)
          .sort((a, b) => (b.pinnedAt ?? 0) - (a.pinnedAt ?? 0) || (b.updatedAt ?? 0) - (a.updatedAt ?? 0)));
      }
      updateConversationHistory();
    } catch (requestError) {
      setHistoryError(requestError.message);
    } finally {
      pending.delete(id);
      setPendingIds(new Set(pending));
    }
  }, [activeId, startNewConversation, updateConversationHistory, userId]);

  useImperativeHandle(ref, () => ({
    startNewConversation: (...args) => {
      if (showingLocal && !args.length) {
        localRef.current?.newChat();
        return;
      }
      chooseSource('director');
      startNewConversation(...args);
    },
    selectConversation: (id) => { chooseSource('director'); return selectConversation(id); },
    manageConversation,
  }), [chooseSource, showingLocal, startNewConversation, selectConversation, manageConversation]);

  useEffect(() => (open && view === 'history' ? registerNativeBackHandler(() => {
    setView('chat');
    return true;
  }, { layer: 'drawer-view' }) : undefined), [open, view]);

  const Panel = workspaceMode ? 'main' : 'aside';
  const activeConversationTitle = conversations.find((item) => item.id === conversation?.id)?.title || '';
  return (
    <Panel ref={panelRef} className={`studio-agent-panel ${open ? 'open' : ''}`} aria-label="AI 导演" aria-hidden={!open}>
      <div className="agent-plan-host" ref={setPlanHost} hidden={!open || view !== 'chat' || showingLocal} />
      {!workspaceMode ? <PanelResizeHandle panelRef={panelRef} {...panelWidth} /> : null}
      <header className="agent-panel-header">
        {view === 'history' && !showingLocal ? (
          <button type="button" className="agent-icon-button" title="返回对话" aria-label="返回对话" onClick={() => setView('chat')}>
            <ChevronLeft size={16} />
          </button>
        ) : null}
        <span className="agent-panel-title">
          {view === 'history' && !showingLocal ? (
            <>
              <strong>历史对话</strong>
              <small>选择一个对话继续，已置顶的会话会保留</small>
            </>
          ) : <strong>{workspaceMode && !showingLocal ? activeConversationTitle || '新会话' : 'AI 导演'}</strong>}
        </span>
        <div className="agent-panel-actions">
          {(showingLocal || unavailable) && (
            <div className="local-agent-picker director-header-model">
              <DirectorModelPicker {...modelPicker} value={showingLocal ? undefined : 'normal'}
                onCloud={(choice) => {
                  modelRef.current?.selectCloudModel(choice);
                  chooseSource('director');
                }} />
            </div>
          )}
          {view === 'chat' && !showingLocal ? (
            <button
              type="button"
              className="agent-icon-button"
              title="历史对话"
              aria-label="历史对话"
              onClick={openHistory}
              disabled={Boolean(unavailable)}
            >
              <History size={16} />
            </button>
          ) : null}
          {!showingLocal ? (
            <button
              type="button"
              className="agent-icon-button"
              title="新对话"
              aria-label="新对话"
              onClick={() => startNewConversation()}
              disabled={Boolean(unavailable)}
            >
              <PenLine size={16} />
            </button>
          ) : null}
          {!workspaceMode ? (
            <button type="button" className="agent-icon-button" title="收起" aria-label="收起 AI 导演" onClick={onClose}>
              <PanelRightClose size={16} />
            </button>
          ) : null}
        </div>
      </header>

      {localMounted ? (
        // Kept mounted while the AI 导演 is showing, so a running reply keeps streaming.
        <div className="local-agent" hidden={!showingLocal}>
          <Suspense fallback={<p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在加载本机模型…</p>}>
            <LocalAgentPane key={userId} active={open && showingLocal} token={authToken} userId={userId} workspace={agentWorkspace} library={localLibrary}
              ref={localRef} connection={connection} choice={choice} setChoice={setChoice} computer={computer}
              draftOffer={draftOffer} onDraftTaken={() => setDraftOffer('')}
              onRunning={setLocalRunning} onBack={() => chooseSource('director')}
              role={auth?.user?.role} onChange={onCreditsChanged} onOpenRun={onOpenRun} onOpenShot={onOpenShot}
              canFillPrompt={canFillPrompt} onFillPrompt={onFillPrompt} />
          </Suspense>
        </div>
      ) : null}

      {unavailable && !showingLocal ? (
        <div className="agent-unavailable">
          <AlertTriangle size={18} />
          <strong>AI 导演暂不可用</strong>
          <p>{unavailable}</p>
        </div>
      ) : null}

      {!unavailable && view === 'history' && !showingLocal ? (
        <div className="agent-history">
          <ConversationHistory
            folders={folders}
            conversations={conversations}
            loading={historyLoading}
            error={historyError}
            activeId={conversation?.id}
            onSelect={selectConversation}
            onDelete={manageConversation}
          />
        </div>
      ) : null}

      {!unavailable && conversation ? (
        // Kept mounted while the history view is open so a reply in progress keeps streaming.
        <div className="agent-chat" hidden={view !== 'chat' || showingLocal}>
          <ChatPane
            key={conversation.id}
            modelRef={modelRef}
            modelPicker={modelPicker}
            conversationId={conversation.id}
            userId={auth?.user?.id}
            initialMessages={conversation.messages}
            initialLatestPlan={conversation.latestPlan}
            planHost={planHost}
            planVisible={open && view === 'chat' && !showingLocal}
            reviewHost={reviewHost}
            workspaceMode={workspaceMode}
            splitPlan={!workspaceMode && panelWidth.splitPlan}
            initialUpdatedAt={conversation.updatedAt}
            initialReasoningEffort={conversation.reasoningEffort}
            initialVideoMode={conversation.videoMode}
            initialModelChoice={conversation.modelChoice}
            initialExecutionMode={conversation.executionMode}
            modelAccess={modelAccess}
            refreshModelAccess={refreshModelAccess}
            initialContextUsage={conversation.contextUsage}
            initialBefore={conversation.before}
            initialVersion={conversation.version}
            token={auth?.token}
            canFillPrompt={canFillPrompt}
            onFillPrompt={onFillPrompt}
            onOpenRun={onOpenRun}
            onOpenShot={onOpenShot}
            onCreditsChanged={onCreditsChanged}
            onWorkspaceChanged={onWorkspaceChanged}
            onConversationChanged={onHistoryChange ? updateConversationHistory : undefined}
            pendingAssets={pendingAssets}
            onPendingAssetsTaken={onPendingAssetsTaken}
            initialInspiration={conversation.initialInspiration}
          />
        </div>
      ) : null}

      {!unavailable && view === 'chat' && !conversation && !showingLocal ? (
        <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在准备...</p>
      ) : null}
    </Panel>
  );
});

export default StudioAgentSidebar;
