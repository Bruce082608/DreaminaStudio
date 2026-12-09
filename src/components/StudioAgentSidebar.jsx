import { createContext, memo, useCallback, useContext, useEffect, useId, useImperativeHandle, useMemo, useRef, useState } from 'react';
import { createPortal, flushSync } from 'react-dom';
import { runViewTransition } from '../utils/motion';
import { useChat } from '@ai-sdk/react';
import { formatUserError } from '../utils/userErrors';
import { formatGenerationError } from '../utils/generationErrors';
import { DefaultChatTransport } from 'ai';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import {
  AlertTriangle,
  ArrowRight,
  ArrowUp,
  BellRing,
  Brain,
  BrainCircuit,
  Check,
  ChevronLeft,
  Clapperboard,
  Copy,
  Film,
  History,
  ImageIcon,
  Loader2,
  LockKeyhole,
  MessageCircleQuestionMark,
  MessageSquarePlus,
  PanelRightClose,
  Paperclip,
  Plus,
  RotateCcw,
  ShieldCheck,
  ShieldOff,
  Square,
  Trash2,
  WandSparkles,
  Zap,
} from 'lucide-react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import useUploads from '../hooks/useUploads';
import { createUploadKey } from '../utils/uploads';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import StudioAgentActionCard from './StudioAgentActionCard';
import { SingleDropdownControl } from './workspace/WorkspaceControls';
import { StudioDirectorIcon } from './StudioIcons';
import { ReferenceTile } from './StudioAgentMedia';
import { assetCategory, isAssetDrag, readDraggedAsset } from '../utils/assetLibrary';
import { clampWidth, dockedSidebarWidth, DOCKED_QUERY } from '../utils/panelWidth';
import useMediaQuery from '../hooks/useMediaQuery';
import { ATTACHMENT_ACCEPT, MAX_DIRECTOR_ATTACHMENTS as MAX_ATTACHMENTS, mediaKindOfFile, parseNotice, splitAttachments } from '../utils/studioAgentAttachments';
import { REASONING_LEVELS, normalizeReasoning, composerContext, contextTitle, formatContextTokens } from '../utils/studioContext';
import '../styles/studio-agent.css';
import '../styles/studio-agent-actions.css';

const MAX_MESSAGE_CHARS = 4000;
const CHOICE_FEEDBACK_MS = 240;
const PAID_MODEL_REQUIREMENT = '由于成本原因，无审查模型的使用仅开放给plus充值档位及以上用户。';
// The stored values stay low / high / max; people pick by what each costs them.
const REASONING_LABELS = { low: '快速', high: '标准', max: '深入' };
const REASONING_ICONS = { low: Zap, high: Brain, max: BrainCircuit };
const REASONING_DESCRIPTIONS = { low: '尽快回复，思考较少', high: '速度与质量均衡', max: '思考更充分，等待更久' };
const REASONING_OPTIONS = REASONING_LEVELS.map((value) => ({
  value, label: REASONING_LABELS[value], description: REASONING_DESCRIPTIONS[value], icon: REASONING_ICONS[value],
}));
const VIDEO_MODE_OPTIONS = [
  { value: 'preset', label: '跟随预设', description: '按创作预设生成分镜', icon: Clapperboard },
  { value: 'frames2video', label: '首尾帧', description: '用首帧和尾帧控制镜头', icon: Film },
];
// Below this share of the context window the usage numbers are not shown.
const CONTEXT_QUIET_BELOW = 70;
const ACTION_TOOLS = new Set(['propose_production_plan', 'revise_plan_shot', 'propose_cancel_runs', 'propose_delete_runs']);
const CONVERSATION_STORAGE_KEY = 'dreamina_studio_agent_conversation';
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
  propose_cancel_runs: '准备取消任务',
  propose_delete_runs: '准备删除记录',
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
  { title: '从想法拆分镜', image: '/samples/water-town.jpg', text: '我想拍一支关于江南水乡的短片，请按我的预设设计分镜。' },
  { title: '用参考图做首尾帧', image: '/samples/iced-coffee.jpg', text: '我想用产品参考图拍一支广告，请为每个镜头设计首帧和尾帧。', mode: 'frames2video' },
];

function readStored(key) {
  try {
    return window.localStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStored(key, value) {
  try {
    if (value == null) window.localStorage.removeItem(key);
    else window.localStorage.setItem(key, value);
  } catch {
    // Storage can be unavailable (private mode); the sidebar still works without it.
  }
}


function directorDraftKey(userId, conversationId) {
  return ['dreamina_director_draft', userId, conversationId].join(':');
}

function readDirectorDraft(key) {
  try {
    const saved = JSON.parse(readStored(key) || 'null');
    return saved && typeof saved.input === 'string' && Array.isArray(saved.attachments) ? saved : null;
  } catch {
    return null;
  }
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

function textOf(node) {
  if (node == null || typeof node === 'boolean') return '';
  if (typeof node === 'string' || typeof node === 'number') return String(node);
  if (Array.isArray(node)) return node.map(textOf).join('');
  return textOf(node.props?.children);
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
  if (part.state !== 'output-available' || !ACTION_TOOLS.has(toolNameOf(part))) return null;
  const result = part.output;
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

// Passed through context so the markdown components below keep a stable identity;
// rebuilding them on every workspace render would remount each prompt block.
const PromptFillContext = createContext({ canFill: false, onFill: () => false });
// What action cards need from the workspace, also passed by context for the same reason.
const ActionCardContext = createContext({
  token: '',
  canOpenShot: false,
  onOpenShot: () => {},
  onCreditsChanged: () => {},
  onPlanChanged: () => {},
});

function PromptBlock({ children }) {
  const { canFill, onFill } = useContext(PromptFillContext);
  const text = textOf(children).replace(/\n$/, '');
  const [copied, setCopied] = useState(false);
  const [filled, setFilled] = useState(false);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  function fill() {
    if (onFill(text)) {
      setFilled(true);
      setTimeout(() => setFilled(false), 1500);
    }
  }

  return (
    <div className="agent-prompt-block">
      <pre>{children}</pre>
      <div className="agent-prompt-actions">
        <button type="button" onClick={copy}>
          {copied ? <Check size={13} /> : <Copy size={13} />}
          {copied ? '已复制' : '复制'}
        </button>
        <button
          type="button"
          className="primary"
          disabled={!canFill}
          aria-label={filled ? '已填入' : '填入创作台'}
          title={canFill ? '把这段提示词填入左侧创作台' : '当前任务生成中，暂时不能修改提示词'}
          onClick={fill}
        >
          {filled ? <Check size={13} /> : <WandSparkles size={13} />}
          {filled ? '已填入' : '填入创作台'}
        </button>
      </div>
    </div>
  );
}

function sanitizeMarkdownHref(rawHref) {
  if (!rawHref || typeof rawHref !== 'string') return '';
  const trimmed = rawHref.trim();
  if (!trimmed) return '';
  if (trimmed.startsWith('#') || (trimmed.startsWith('/') && !trimmed.startsWith('//'))) {
    return trimmed;
  }
  try {
    const parsed = new URL(trimmed, 'https://dreamina.invalid');
    if (parsed.protocol === 'http:' || parsed.protocol === 'https:' || parsed.protocol === 'mailto:') {
      return trimmed;
    }
  } catch {
    return '';
  }
  return '';
}

const MARKDOWN_COMPONENTS = {
  pre: ({ children }) => <PromptBlock>{children}</PromptBlock>,
  a: ({ children, href }) => {
    const safeHref = sanitizeMarkdownHref(href);
    if (!safeHref) {
      return <span>{children}</span>;
    }
    return <a href={safeHref} target="_blank" rel="noopener noreferrer ugc">{children}</a>;
  },
};
const REMARK_PLUGINS = [remarkGfm];
const DISALLOWED_ELEMENTS = ['img'];

const AssistantMarkdown = memo(function AssistantMarkdown({ text }) {
  return (
    <div className="agent-markdown">
      <ReactMarkdown
        remarkPlugins={REMARK_PLUGINS}
        components={MARKDOWN_COMPONENTS}
        disallowedElements={DISALLOWED_ELEMENTS}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
});

function RunCards({ runs, onOpenRun }) {
  if (!runs?.length) return null;
  return (
    <div className="agent-run-cards">
      {runs.slice(0, 5).map((run) => {
        const details = [
          run.taskLabel,
          RUN_STATUS_LABELS[run.status] || run.status,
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
    if (name === 'get_run_status') runs = [output];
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

const MessageItem = memo(function MessageItem({ message, onOpenRun, composerQuestionId, pinnedActionId }) {
  if (message.role === 'user') return <UserMessage message={message} />;
  if (message.role !== 'assistant') return null;
  const parts = message.parts.filter((part) => (
    !(pinnedActionId && planOutput(part)?.actionId === pinnedActionId)
    && !(composerQuestionId && part.toolCallId === composerQuestionId && clarificationOutput(part))
  ));
  if (!parts.length) return null;

  return (
    <div className="agent-message assistant">
      {parts.map((part, index) => {
        const key = `${message.id}-${index}`;
        if (part.type === 'text') {
          return part.text ? <AssistantMarkdown key={key} text={part.text} /> : null;
        }
        if (part.type === 'reasoning') return <ReasoningBlock key={key} part={part} />;
        if (toolNameOf(part)) return <ToolStep key={key} part={part} onOpenRun={onOpenRun} />;
        return null;
      })}
    </div>
  );
});

let attachmentSequence = 0;

/** Ready attachments for library images not already attached, within the per-message cap. */
function libraryAttachments(assets, current) {
  const knownIds = new Set(current.map(({ id }) => id));
  const fresh = [];
  for (const asset of assets || []) {
    if (!asset?.id || knownIds.has(asset.id)) continue;
    knownIds.add(asset.id);
    fresh.push(asset);
  }
  const room = Math.max(MAX_ATTACHMENTS - current.length, 0);
  const accepted = fresh.slice(0, room).map((asset) => ({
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
  return { accepted, overflow: fresh.length > room };
}

function ChatPane({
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
  onConversationChanged,
  pendingAssets,
  onPendingAssetsTaken,
  initialInspiration,
}) {
  const draftKey = directorDraftKey(userId, conversationId);
  const [restoredDraft] = useState(() => readDirectorDraft(draftKey));
  const [input, setInput] = useState(restoredDraft?.input || '');
  const canFloatPlan = useMediaQuery('(min-width: 900px) and (hover: hover) and (pointer: fine)');
  const wideViewport = useMediaQuery('(min-width: 900px)');
  const floatingPlan = !workspaceMode && canFloatPlan;
  const desktopReview = !workspaceMode && wideViewport;
  const coarsePointer = useMediaQuery('(hover: none) and (pointer: coarse)');
  const [reviewId, setReviewId] = useState(null);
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
  const attachmentSelection = useRef(0);
  useEffect(() => () => { attachmentSelection.current += 1; }, []);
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
  let uncensoredStatus;
  if (modelAccess === null) uncensoredStatus = '检查中';
  else if (modelAccess.uncensoredSetupRequired) uncensoredStatus = '待配置';
  else if (!modelAccess.uncensoredEnabled) uncensoredStatus = '未开放';
  else if (!modelAccess.uncensoredEligible) uncensoredStatus = '需充值';
  const [savedVideoMode, setSavedVideoMode] = useState(initialVideoMode);
  const [draftVideoMode, setDraftVideoMode] = useState(() =>
    restoredDraft?.videoMode === initialVideoMode ? null : restoredDraft?.videoMode ?? null
  );
  const videoMode = draftVideoMode ?? savedVideoMode;
  const [attachments, setAttachments] = useState(() => (
    restoredDraft?.attachments || libraryAttachments(initialInspiration?.assets, []).accepted
  ));
  const pendingSend = useRef(null);
  const [choiceFeedback, setChoiceFeedback] = useState(null);
  const [retryQuestion, setRetryQuestion] = useState(null);
  const choiceTimer = useRef(null);
  useEffect(() => () => window.clearTimeout(choiceTimer.current), []);
  useEffect(() => {
    const ready = attachments.filter((item) => item.status === 'ready' && item.id).map((item) => ({
      localId: item.localId, id: item.id, name: item.name, mediaType: item.mediaType, status: 'ready',
    }));
    writeStored(draftKey, input || inspiration || ready.length || draftVideoMode || draftModelChoice
      ? JSON.stringify({
        input, inspiration, attachments: ready, reasoningEffort, videoMode: draftVideoMode, modelChoice: draftModelChoice,
      }) : null);
  }, [draftKey, input, inspiration, attachments, reasoningEffort, draftVideoMode, draftModelChoice]);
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
  const listRef = useRef(null);
  const stickToBottomRef = useRef(true);
  const transport = useMemo(() => new DefaultChatTransport({
    api: `${API_BASE_URL}/studio-agent/chat`,
    headers: { Authorization: `Bearer ${token}` },
    // The server keeps the history; sending only the newest message keeps requests small.
    prepareSendMessagesRequest: ({ id, messages, trigger, messageId, body }) => ({
      body: {
        id, trigger, messageId, messages: messages.slice(-1),
        reasoningEffort: normalizeReasoning(body?.reasoningEffort), videoMode: body?.videoMode,
        modelChoice: body?.modelChoice,
      },
    }),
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
      const question = pendingSend.current?.question;
      if (question) setRetryQuestion(question);
      pendingSend.current = null;
      if (modelChoice === 'uncensored') refreshModelAccess();
    },
    onFinish: ({ isError, isAbort, isDisconnect, messages: finishedMessages }) => {
      const latestPlan = latestPlanInMessages(finishedMessages);
      setLastPlan((current) => newerPlan(current, latestPlan));
      const sent = pendingSend.current;
      pendingSend.current = null;
      if ((isError || isAbort || isDisconnect) && sent?.question) setRetryQuestion(sent.question);
      if (sent && !isError && !isAbort && !isDisconnect) {
        setInput((current) => current === sent.input ? '' : current);
        setInspiration((current) => current === sent.inspiration ? null : current);
        setAttachments((current) => current.filter((item) => {
          if (!sent.attachmentKeys.has(item.localId)) return true;
          if (item.previewUrl) URL.revokeObjectURL(item.previewUrl);
          return false;
        }));
      }
      // Our own reply is already on screen; only adopt the server's new stamp.
      checkActivityRef.current({ adopt: true });
      if (!isError) onConversationChanged?.();
    },
  });

  const visiblePlan = useMemo(() => olderView ? null : latestPlanInMessages(messages), [messages, olderView]);
  const pinnedPlan = newerPlan(lastPlan, visiblePlan);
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
      if (latest.videoMode) {
        setSavedVideoMode(latest.videoMode);
        setDraftVideoMode((current) => current === latest.videoMode ? null : current);
      }
      if (latest.modelChoice) {
        setDraftModelChoice((current) => current === latest.modelChoice ? null : current);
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
    () => ({ canFill: canFillPrompt, onFill: (text) => { setReviewId(null); return onFillPrompt(text); } }),
    [canFillPrompt, onFillPrompt],
  );
  const onPlanChanged = useCallback(() => {
    setRetryStopResult(null);
    checkActivity({ adopt: true });
  }, [checkActivity]);
  const actionCards = useMemo(
    () => ({ token, canOpenShot: canFillPrompt, onOpenShot: (shot) => { setReviewId(null); onOpenShot(shot); }, onCreditsChanged, onPlanChanged }),
    [token, canFillPrompt, onOpenShot, onCreditsChanged, onPlanChanged],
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
        onStatus: (status) => updateAttachment(item.localId, { status, error: '' }),
      });
      updateAttachment(item.localId, { status: 'ready', id: uploaded.id, mediaType: uploaded.mediaType || item.mediaType });
    } catch (uploadError) {
      updateAttachment(item.localId, { status: 'error', error: uploadError.message });
    }
  }

  async function addFiles(fileList) {
    const files = Array.from(fileList || []);
    if (!files.length) return;
    setAttachError('');
    const room = MAX_ATTACHMENTS - attachmentsRef.current.length;
    if (room <= 0) {
      setAttachError(`每条消息最多附带 ${MAX_ATTACHMENTS} 个素材`);
      return;
    }
    const validated = [];
    const selection = attachmentSelection.current;
    for (const file of files.slice(0, room)) {
      const mediaType = mediaKindOfFile(file);
      if (!mediaType) {
        setAttachError(`「${file.name}」不是支持的图片、视频或音频格式`);
        continue;
      }
      try {
        const error = await uploads.validate(file, mediaType);
        if (error) { setAttachError(error); continue; }
      } catch (error) { setAttachError(error.message); continue; }
      if (selection !== attachmentSelection.current) return;
      validated.push({ file, mediaType });
    }
    if (selection !== attachmentSelection.current) return;
    const remaining = Math.max(0, MAX_ATTACHMENTS - attachmentsRef.current.length);
    const accepted = validated.slice(0, remaining).map(({ file, mediaType }) => {
      attachmentSequence += 1;
      return {
        localId: `att-${attachmentSequence}`,
        file,
        name: file.name,
        mediaType,
        previewUrl: mediaType === 'image' ? URL.createObjectURL(file) : '',
        status: 'queued',
        uploadKey: createUploadKey(),
        id: '',
        error: '',
      };
    });
    if (files.length > room) setAttachError(`每条消息最多附带 ${MAX_ATTACHMENTS} 个素材，多出的已忽略`);
    if (!accepted.length) return;
    attachmentsRef.current = [...attachmentsRef.current, ...accepted];
    setAttachments((current) => [...current, ...accepted]);
    accepted.forEach(uploadAttachment);
  }

  // Library images arrive from the workspace already uploaded. Adopt each
  // queued batch while rendering, then tell the workspace it was taken.
  const [adoptedAssets, setAdoptedAssets] = useState(null);
  if (pendingAssets?.length && pendingAssets !== adoptedAssets) {
    setAdoptedAssets(pendingAssets);
    const { accepted, overflow } = libraryAttachments(pendingAssets, attachments);
    setAttachError(overflow ? `每条消息最多附带 ${MAX_ATTACHMENTS} 个素材，多出的已忽略` : '');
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
    const { accepted, overflow } = libraryAttachments([asset], current);
    setAttachError(overflow ? `每条消息最多附带 ${MAX_ATTACHMENTS} 个素材` : '');
    if (!accepted.length) return;
    attachmentsRef.current = [...current, ...accepted];
    setAttachments((items) => [...items, ...accepted]);
  }

  const uploading = attachments.some((item) => ['queued', 'uploading'].includes(item.status));
  const readyAttachments = attachments.filter((item) => item.status === 'ready');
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

  function submit(text, question = null) {
    const trimmed = [inspirationText, text.trim()].filter(Boolean).join('\n\n');
    if (olderView || pageLoading) { setPageError('请先返回最新消息后继续对话'); return; }
    if (busy || uploading || waitingForModelAccess || pendingSend.current || trimmed.length > MAX_MESSAGE_CHARS) return;
    if (attachments.some((item) => item.status === 'error')) {
      setAttachError('请先重试或移除上传失败的素材，再发送消息。');
      return;
    }
    if (!trimmed && !readyAttachments.length) return;
    clearError();
    stickToBottomRef.current = true;
    setRetryQuestion(null);
    pendingSend.current = { input, inspiration, question, attachmentKeys: new Set(readyAttachments.map((item) => item.localId)) };
    const body = { reasoningEffort, videoMode, modelChoice };
    if (readyAttachments.length) {
      sendMessage({
        text: trimmed,
        metadata: {
          referenceIds: readyAttachments.map((item) => item.id),
          // Only for showing thumbnails until the conversation is reloaded from the server.
          references: readyAttachments.map((item) => ({ id: item.id, name: item.name, mediaType: item.mediaType })),
        },
      }, { body });
    } else {
      sendMessage({ text: trimmed }, { body });
    }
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
  const overLimit = draftText.length > MAX_MESSAGE_CHARS;
  const composerStatus = draftText.length > MAX_MESSAGE_CHARS * 0.8
    ? `${draftText.length} / ${MAX_MESSAGE_CHARS}`
    : uploading ? '素材上传中…' : directorWorking ? '跟进中，可发送「停止重试」' : '';
  const context = modelChoice === savedModelChoice ? composerContext(contextUsage, draftText) : null;

  function fillStarter(starter) {
    setInput((current) => current.trim() ? current.trimEnd() + '\n' + starter.text : starter.text);
    if (starter.mode) setDraftVideoMode(starter.mode);
    textareaRef.current?.focus();
  }

  const openResult = useCallback((runId) => {
    setReviewId(null);
    onOpenRun(runId);
  }, [onOpenRun]);

  // A plan that replaces the pinned one while the chat is open is announced
  // (it flashes and reads 已更新); the plan a conversation opens with is not.
  const pinnedId = pinnedPlan?.actionId ?? null;
  const [planArrival, setPlanArrival] = useState({ seen: pinnedId, arrived: null });
  if (pinnedId !== planArrival.seen) {
    setPlanArrival({ seen: pinnedId, arrived: planArrival.seen && pinnedId ? pinnedId : planArrival.arrived });
  }

  // Opening the plan unfolds it in the creation column above the title and
  // composer; the column glides down and keeps scrolling (motion.css, unfold).
  function toggleReview(actionId) {
    const opening = reviewId !== actionId;
    runViewTransition(() => {
      flushSync(() => setReviewId((current) => (current === actionId ? null : actionId)));
      if (opening && floatingPlan) window.scrollTo({ top: 0, left: 0 });
    }, { kind: 'unfold' });
  }

  const pinnedCard = pinnedPlan && (
    <StudioAgentActionCard key={pinnedPlan.actionId} initial={pinnedPlan} pinned
      floating={floatingPlan} sidePane={!floatingPlan && splitPlan}
      reviewing={desktopReview && planVisible && reviewId === pinnedPlan.actionId}
      onReview={desktopReview ? () => toggleReview(pinnedPlan.actionId) : undefined}
      announce={planArrival.arrived === pinnedPlan.actionId}
      reviewHost={reviewHost}
      {...actionCards} onOpenRun={openResult} />
  );

  const composerAttachments = attachments.length ? (
    <div className="agent-composer-attachments">
      {attachments.map((item) => (
        <ReferenceTile
          key={item.localId}
          reference={item}
          token={token}
          onRemove={() => removeAttachment(item.localId)}
          onRetry={item.status === 'error' ? () => uploadAttachment(item) : undefined}
        />
      ))}
    </div>
  ) : null;

  const composerInspiration = inspiration ? (
    <div className="agent-inspiration-brief">
      <details><summary>已带入灵感简报</summary><p>{inspirationText}</p></details>
      <button type="button" className="agent-icon-button" aria-label="移除灵感简报" onClick={() => setInspiration(null)}>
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
        : coarsePointer ? '描述你想做的视频，可附上参考图、视频、音频'
          : workspaceMode ? '描述你想做的视频，或拖入参考素材…' : '描述你想做的视频，可拖入或粘贴参考图、视频、音频，也可从资产库拖入图片'}
      rows={workspaceMode && !composerQuestion ? 1 : (composerQuestion ? 2 : 3)}
      value={input}
      onChange={(event) => setInput(event.target.value)}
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

  const composerTools = (
    <div className="agent-composer-tools">
      <SingleDropdownControl compact type="director" label="导演模型" icon={ShieldCheck}
        value={waitingForModelAccess ? 'uncensored' : modelChoice}
        disabled={busy || directorWorking}
        describedBy={showModelNotice ? modelNoticeId : undefined}
        options={[
          { value: 'normal', label: '正常', description: '默认模型，适合日常创作', icon: ShieldCheck },
          {
            value: 'uncensored', label: '无审查', description: '对话限制更少', icon: ShieldOff,
            meta: uncensoredStatus, metaIcon: modelAccess ? LockKeyhole : undefined,
          },
        ]}
        onChange={(choice) => {
          const blocked = choice === 'uncensored' && !modelAccess?.uncensoredEligible;
          setShowModelRequirement(blocked);
          if (!blocked) setDraftModelChoice(choice === savedModelChoice ? null : choice);
        }} />
      <SingleDropdownControl compact type="director" label="分镜生成方式" icon={Clapperboard}
        value={videoMode} options={VIDEO_MODE_OPTIONS} disabled={busy || directorWorking}
        onChange={(choice) => setDraftVideoMode(choice === savedVideoMode ? null : choice)} />
      <SingleDropdownControl compact align="end" type="director" label="思考强度" icon={Brain}
        value={reasoningEffort} options={REASONING_OPTIONS} disabled={busy || directorWorking}
        onChange={setReasoningEffort} />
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
      disabled={(!input.trim() && !inspiration && !readyAttachments.length) || overLimit || uploading || waitingForModelAccess || Boolean(choiceFeedback)}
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
        {desktopReview && reviewId && reviewId === pinnedPlan?.actionId && <h2 className="agent-discussion-title">方案讨论</h2>}
        {(before !== null || olderView) ? <div className="agent-history-paging">
          {before !== null ? <button type="button" disabled={pageLoading || busy || directorWorking} onClick={() => changeMessagePage(true)}>查看更早消息</button> : null}
          {olderView ? <button type="button" disabled={pageLoading} onClick={() => changeMessagePage(false)}>返回最新消息</button> : null}
          <small>{pageLoading ? '正在加载…' : olderView ? '正在查看历史，返回最新消息后可继续对话' : '完整历史保存在服务端'}</small>
        </div> : null}
        {pageError ? <p role="alert" className="agent-error">{pageError} <button type="button" onClick={() => changeMessagePage(false)}>读取最新消息</button></p> : null}
        {messages.length === 0 ? (
          workspaceMode ? (
            <div className="agent-welcome is-desktop-claude">
              <div className="dt-agent-empty-stack">
                <div className="dt-agent-empty-card has-mascot">
                  <span className="dt-agent-mascot" aria-hidden="true">
                    <StudioDirectorIcon size={24} />
                  </span>
                  {DIRECTOR_STARTERS.map((starter, index) => {
                    const Icon = index === 0 ? Clapperboard : WandSparkles;
                    return (
                      <button key={starter.title} type="button" className="dt-agent-empty-row" onClick={() => fillStarter(starter)}>
                        <Icon size={15} aria-hidden="true" />
                        <span>{starter.title}</span>
                        <ArrowRight size={14} className="dt-agent-empty-arrow" aria-hidden="true" />
                      </button>
                    );
                  })}
                </div>
                <div className="dt-agent-empty-card">
                  <button type="button" className="dt-agent-empty-row" onClick={() => fillStarter({ text: '我还有多少积分？最近都花在哪了？' })}>
                    <Zap size={15} aria-hidden="true" />
                    <span>查积分</span>
                    <ArrowRight size={14} className="dt-agent-empty-arrow" aria-hidden="true" />
                  </button>
                  <button type="button" className="dt-agent-empty-row" onClick={() => fillStarter({ text: '我最近的生成任务进度怎么样？' })}>
                    <History size={15} aria-hidden="true" />
                    <span>查任务进度</span>
                    <ArrowRight size={14} className="dt-agent-empty-arrow" aria-hidden="true" />
                  </button>
                </div>
              </div>
            </div>
          ) : (
            <div className="agent-welcome">
              <h2>你想拍什么？</h2>
              <p>写下想法或放入参考图，先看分镜和预算。</p>
              <div className="agent-starters">
                {DIRECTOR_STARTERS.map((starter) => (
                  <button key={starter.title} type="button" onClick={() => fillStarter(starter)}>
                    <img src={starter.image} alt="" />
                    <span>{starter.title}<ArrowRight size={16} /></span>
                  </button>
                ))}
              </div>
              <div className="agent-quick-queries">
                <button type="button" onClick={() => fillStarter({ text: '我还有多少积分？最近都花在哪了？' })}>查积分</button>
                <button type="button" onClick={() => fillStarter({ text: '我最近的生成任务进度怎么样？' })}>查任务进度</button>
              </div>
            </div>
          )
        ) : null}
        <PromptFillContext.Provider value={promptFill}>
          <ActionCardContext.Provider value={actionCards}>
            {messages.slice(-60).map((message) => (
              <MessageItem key={message.id} message={message} onOpenRun={openResult}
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
                  disabled={busy || uploading || pageLoading || overLimit} onAnswer={answerClarification} />
              ) : null}
              <div className="dt-agent-input-row">
                {composerFileInput}
                <button
                  type="button"
                  className="agent-attach-button"
                  title="上传参考图、视频或音频"
                  aria-label="上传参考素材"
                  disabled={attachments.length >= MAX_ATTACHMENTS}
                  onClick={() => fileInputRef.current?.click()}
                >
                  <Plus size={17} />
                </button>
                {composerTextarea}
                {composerSendButton}
              </div>
            </div>
            {composerStatus ? <p className={overLimit ? 'agent-composer-status over' : 'agent-composer-status'} role="status">{composerStatus}</p> : null}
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
                disabled={busy || uploading || pageLoading || overLimit} onAnswer={answerClarification} />
            ) : null}
            {composerTextarea}
            {composerStatus ? <p className={overLimit ? 'agent-composer-status over' : 'agent-composer-status'} role="status">{composerStatus}</p> : null}
            {composerModelNotice}
            <div className="agent-composer-footer">
              {composerFileInput}
              <button
                type="button"
                className="agent-attach-button"
                title="上传参考图、视频或音频"
                aria-label="上传参考素材"
                disabled={attachments.length >= MAX_ATTACHMENTS}
                onClick={() => fileInputRef.current?.click()}
              >
                <Paperclip size={15} />
              </button>
              {composerTools}
              {composerContextUsage}
              {composerSendButton}
            </div>
          </>
        )}
      </form>
    </>
  );
}

function ConversationHistory({ conversations, loading, error, activeId, onSelect, onDelete }) {
  if (loading) return <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在读取对话...</p>;
  if (error) return <p className="agent-history-state error">{formatUserError(error)}</p>;
  if (!conversations.length) return <p className="agent-history-state">还没有历史对话</p>;
  return (
    <ul className="agent-history-list">
      {conversations.map((conversation) => (
        <li key={conversation.id} className={conversation.id === activeId ? 'active' : ''}>
          <button type="button" className="agent-history-item" onClick={() => onSelect(conversation.id)}>
            <strong>{conversation.title}</strong>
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
  );
}

const StudioAgentSidebar = memo(function StudioAgentSidebar({
  ref,
  auth,
  open,
  workspaceMode = false,
  assetsOpen,
  onClose,
  canFillPrompt,
  onFillPrompt,
  onOpenRun,
  onOpenShot,
  onCreditsChanged,
  requestedConversation,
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
      reasoningEffort: data.reasoningEffort, videoMode: data.videoMode, modelChoice: data.modelChoice, contextUsage: data.contextUsage,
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
      .then(async () => {
        // An explicit history selection or a handoff supersedes first-open restoration.
        if (selectionVersion.current) return;
        const storedId = readStored(storageKey) || readStored(CONVERSATION_STORAGE_KEY);
        if (!storedId) {
          startNewConversation();
          return;
        }
        try {
          await loadConversation(storedId);
        } catch {
          if (selectionVersion.current > 1) return;
          if (readDirectorDraft(directorDraftKey(auth.user.id, storedId))) {
            setConversation({ id: storedId, messages: [] });
            setView('chat');
          } else {
            startNewConversation();
          }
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

  useImperativeHandle(ref, () => ({ startNewConversation, selectConversation, manageConversation }), [startNewConversation, selectConversation, manageConversation]);

  useEffect(() => (open && view === 'history' ? registerNativeBackHandler(() => {
    setView('chat');
    return true;
  }, { layer: 'drawer-view' }) : undefined), [open, view]);

  const Panel = workspaceMode ? 'main' : 'aside';
  const activeConversationTitle = conversations.find((item) => item.id === conversation?.id)?.title || '';
  return (
    <Panel ref={panelRef} className={`studio-agent-panel ${open ? 'open' : ''}`} aria-label="AI 导演" aria-hidden={!open}>
      <div className="agent-plan-host" ref={setPlanHost} hidden={!open || view !== 'chat'} />
      {!workspaceMode ? <PanelResizeHandle panelRef={panelRef} {...panelWidth} /> : null}
      <header className="agent-panel-header">
        {view === 'history' ? (
          <button type="button" className="agent-icon-button" title="返回对话" aria-label="返回对话" onClick={() => setView('chat')}>
            <ChevronLeft size={16} />
          </button>
        ) : !workspaceMode ? (
          <span className="agent-panel-mark"><StudioDirectorIcon size={22} /></span>
        ) : null}
        <span className="agent-panel-title">
          <strong>{view === 'history' ? '历史对话' : (workspaceMode ? (activeConversationTitle || '新会话') : 'AI 导演')}</strong>
          {view === 'history' ? <small>选择一个对话继续，已置顶的会话会保留</small> : null}
        </span>
        <div className="agent-panel-actions">
          {view === 'chat' ? (
            <button
              type="button"
              className="agent-icon-button"
              title="历史对话"
              aria-label="历史对话"
              onClick={openHistory}
              disabled={Boolean(unavailable)}
            >
              <History size={15} />
            </button>
          ) : null}
          <button
            type="button"
            className="agent-icon-button"
            title="新对话"
            aria-label="新对话"
            onClick={() => startNewConversation()}
            disabled={Boolean(unavailable)}
          >
            <MessageSquarePlus size={15} />
          </button>
          {!workspaceMode ? (
            <button type="button" className="agent-icon-button" title="收起" aria-label="收起 AI 导演" onClick={onClose}>
              <PanelRightClose size={15} />
            </button>
          ) : null}
        </div>
      </header>

      {unavailable ? (
        <div className="agent-unavailable">
          <AlertTriangle size={18} />
          <strong>AI 导演暂不可用</strong>
          <p>{unavailable}</p>
        </div>
      ) : null}

      {!unavailable && view === 'history' ? (
        <div className="agent-history">
          <ConversationHistory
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
        <div className="agent-chat" hidden={view !== 'chat'}>
          <ChatPane
            key={conversation.id}
            conversationId={conversation.id}
            userId={auth?.user?.id}
            initialMessages={conversation.messages}
            initialLatestPlan={conversation.latestPlan}
            planHost={planHost}
            planVisible={open && view === 'chat'}
            reviewHost={reviewHost}
            workspaceMode={workspaceMode}
            splitPlan={!workspaceMode && panelWidth.splitPlan}
            initialUpdatedAt={conversation.updatedAt}
            initialReasoningEffort={conversation.reasoningEffort}
            initialVideoMode={conversation.videoMode}
            initialModelChoice={conversation.modelChoice}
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
            onConversationChanged={onHistoryChange ? updateConversationHistory : undefined}
            pendingAssets={pendingAssets}
            onPendingAssetsTaken={onPendingAssetsTaken}
            initialInspiration={conversation.initialInspiration}
          />
        </div>
      ) : null}

      {!unavailable && view === 'chat' && !conversation ? (
        <p className="agent-history-state"><Loader2 className="spin" size={14} /> 正在准备...</p>
      ) : null}
    </Panel>
  );
});

export default StudioAgentSidebar;
