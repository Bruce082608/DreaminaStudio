import { Suspense, lazy, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUp,
  BadgeCheck,
  Bot,
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleHelp,
  Clock3,
  Coins,
  Copy,
  Download,
  Film,
  GalleryVerticalEnd,
  ImagePlus,
  Images,
  Layers,
  Loader2,
  LogOut,
  Music,
  Plus,
  Ruler,
  Shield,
  Sparkles,
  Trash2,
  UserRound,
  Workflow,
  X,
  Zap,
} from 'lucide-react';
import {
  calculateTaskCreditCost,
  customSizeLimits,
  getDefaultTaskModel,
  getSelectedTaskModel,
  generateNumRange,
  getReferenceLimits,
  getTaskDurationRange,
  getTaskModels,
  isModelAvailable,
  isTaskAvailable,
  getTaskRatios,
  getTaskResolutions,
  getTaskTypeOption,
  imageCreditPricesPerImage,
  imageUpscaleCreditPrices,
  modelDisplayName,
  multiframeDefaultSegmentDuration,
  multiframeSegmentDurationRange,
  taskMediaKind,
  taskTypeOptions,
  validateGenerationDraft,
  videoModelCreditPrices,
  videoResolutionCreditMultipliers,
} from '../config/creation';
import { formatNumber } from '../utils/formatters';
import { formatGenerationError } from '../utils/generationErrors';
import { formatUserError } from '../utils/userErrors';
import { API_BASE_URL, apiBlobRequest, apiRequest, apiRequestPolicies } from '../utils/api';
import { AGENT_POLL_FALLBACK_INTERVAL, AGENT_POLL_INTERVAL, SUBMISSION_PAUSED_MESSAGE, activeRunStatuses, agentStageLabels, runStatusLabels } from '../utils/appConstants';
import { createSubmissionIdempotencyKey, formatProjectDuration, formatQueueNumber, isOfficialQueueInfo } from '../utils/queueFormat';
import NotificationCenter from '../components/NotificationCenter';
import WorkspaceHistory from '../components/WorkspaceHistory';
import ReferenceMentionTextarea from '../components/ReferenceMentionTextarea';
import BrandLogo from '../components/BrandLogo';
import AssetLibraryPanel from '../components/AssetLibraryPanel';
import { loadAssetBlob } from '../utils/assetBlobs';
import { isAssetDrag, readDraggedAsset, uniqueAssetRoleName } from '../utils/assetLibrary';
import '../styles/asset-library.css';
// The header toggle and drawer shell are styled here; load it with the page so
// the button is styled before the lazy sidebar chunk arrives (no hover on touch).
import '../styles/studio-agent.css';
import useModelAvailability from '../hooks/useModelAvailability';

// Loaded on first open: the chat SDK and markdown renderer are large and many visits never use them.
const loadStudioAgentSidebar = () => import('../components/StudioAgentSidebar');
const StudioAgentSidebar = lazy(loadStudioAgentSidebar);
const AGENT_OPEN_STORAGE_KEY = 'dreamina_studio_agent_open';
// Keep in sync with the docking breakpoint in styles/studio-agent.css.
const AGENT_DOCKED_QUERY = '(min-width: 1180px)';

const ASSETS_OPEN_STORAGE_KEY = 'dreamina_asset_library_open';

function isDockedLayout() {
  return window.matchMedia(AGENT_DOCKED_QUERY).matches;
}

function readInitialAssetsOpen() {
  // Below the docked breakpoint the library is a full-height drawer; never
  // open the page already covered by it.
  if (!isDockedLayout()) return false;
  try {
    const stored = window.localStorage.getItem(ASSETS_OPEN_STORAGE_KEY);
    if (stored !== null) return stored === '1';
  } catch {
    // Fall through to the screen-size default.
  }
  return true;
}

function readInitialAgentOpen() {
  if (!isDockedLayout()) return false;
  try {
    const stored = window.localStorage.getItem(AGENT_OPEN_STORAGE_KEY);
    if (stored !== null) return stored === '1';
  } catch {
    // Fall through to the screen-size default.
  }
  return true;
}

const REFERENCE_IMAGE_MIME_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/pjpeg', 'image/png', 'image/x-png', 'image/webp']);

const REFERENCE_MEDIA_ACCEPT = {
  image: 'image/jpeg,image/png,image/webp,.jpg,.jpeg,.jpe,.jfif,.png,.webp',
  video: 'video/mp4,video/quicktime,video/webm,.mp4,.mov,.webm,.mkv',
  audio: 'audio/mpeg,audio/mp4,audio/x-m4a,audio/wav,audio/x-wav,audio/ogg,audio/flac,.mp3,.m4a,.wav,.ogg,.flac',
};

const REFERENCE_MEDIA_PATTERNS = {
  image: /\.(?:jpe?g|jpe|jfif|png|webp)$/i,
  video: /\.(?:mp4|mov|webm|mkv)$/i,
  audio: /\.(?:mp3|m4a|wav|ogg|flac)$/i,
};

const REFERENCE_KIND_LABELS = { image: '图片', video: '视频', audio: '音频' };

const HISTORY_PAGE_SIZE = 12;

const PROMPT_PLACEHOLDERS = {
  text2video: '描述你想生成的画面、人物动作、镜头运动和声音...',
  image2video: '描述首帧图片如何运动、镜头如何推进...',
  multimodal2video: '结合参考素材描述你想生成的视频，可用 @ 引用参考图...',
  frames2video: '描述首帧到尾帧之间的过渡与运动...',
  multiframe2video: '两张图片时在此描述转场；三张及以上请使用下方逐段转场提示词。',
  text2image: '描述你想生成的图像内容、风格、光影与构图...',
  image2image: '描述希望如何修改或重绘上传的图片...',
  image_upscale: '',
};

function isSupportedReferenceFile(file, kind) {
  const declaredType = String(file?.type || '').toLowerCase();
  if (kind === 'image') {
    return REFERENCE_IMAGE_MIME_TYPES.has(declaredType)
      || REFERENCE_MEDIA_PATTERNS.image.test(String(file?.name || ''));
  }
  if (declaredType.startsWith(`${kind}/`)) return true;
  return REFERENCE_MEDIA_PATTERNS[kind].test(String(file?.name || ''));
}

function inferProjectTaskType(project) {
  if (project?.taskType) return project.taskType;
  return (project?.imageIds || []).length > 0 ? 'multimodal2video' : 'text2video';
}

function clampToRange(value, range) {
  if (!range) return value;
  return Math.min(Math.max(value, range[0]), range[1]);
}

function pickResolution(options, preferred, kind) {
  if (options.includes(preferred)) return preferred;
  const fallback = kind === 'image' ? '2k' : '720p';
  if (options.includes(fallback)) return fallback;
  return options[0] || '';
}

const PROMPT_TEMPLATES = [
  {
    id: 'product',
    title: '产品展示镜头',
    hint: '干净台面 · 慢推',
    summary: '柔光静物，镜头缓慢推进到杯口特写。',
    ratio: '16:9',
    duration: 8,
    prompt: '一只哑光金属水杯置于浅灰色台面上，柔和侧光勾勒轮廓。镜头从正面缓慢推进到杯口特写，背景虚化，无人物，无字幕。环境安静，只有极轻的室内空气声。',
  },
  {
    id: 'portrait',
    title: '人物特写运镜',
    hint: '侧脸光影 · 竖屏',
    summary: '窗边自然光，镜头沿脸颊横移到眼睛。',
    ratio: '9:16',
    duration: 6,
    prompt: '年轻女性侧脸特写，窗边自然光从左侧打来，发丝轻微晃动。镜头沿脸颊缓慢横移到眼睛，景深浅，神情平静。环境声只有远处城市的低噪。',
  },
  {
    id: 'atmosphere',
    title: '氛围空镜',
    hint: '清晨街道 · 横移',
    summary: '湿润石板路、浅雾与远处骑楼轮廓。',
    ratio: '16:9',
    duration: 10,
    prompt: '清晨无人的湿润石板街道，暖黄路灯还没完全熄灭。镜头平稳横移，浅雾、远处骑楼轮廓。没有人物特写，只有远处偶尔的自行车铃声。',
  },
  {
    id: 'turntable',
    title: '商品旋转特写',
    hint: '静物转台 · 方形',
    summary: '白底柔光，鞋子缓慢旋转一周。',
    ratio: '1:1',
    duration: 5,
    prompt: '一双白色运动鞋置于旋转展示台上，纯白背景，顶部柔光。镜头固定，鞋子缓慢旋转一周，突出鞋面纹理与侧面线条。无字幕，无背景音乐。',
  },
];

function WorkspaceAccountMenu({ auth, onShowIntro, onShowAdmin, onShowProfile, onLogout }) {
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
          <button
            onClick={() => {
              setIsOpen(false);
              onShowIntro();
            }}
            role="menuitem"
            type="button"
          >
            <Sparkles size={16} />
            团队官网
          </button>
          {auth?.user?.role === 'admin' ? (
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

function LiveQueueStatus({ queue }) {
  if (!queue) return null;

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

  return (
    <span className={`single-dropdown-option-visual ${type}`} aria-hidden="true">
      <Zap size={15} />
    </span>
  );
}

function SingleDropdownControl({
  align = 'start',
  disabled,
  icon: Icon,
  label,
  onChange,
  options,
  type,
  value,
}) {
  const [isOpen, setIsOpen] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const optionRefs = useRef([]);
  const menuId = useId();
  const selectedIndex = Math.max(options.findIndex((option) => option.value === value), 0);
  const selectedOption = options[selectedIndex] || options[0];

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

  function openMenu(index = selectedIndex) {
    if (disabled) return;
    setActiveIndex(index);
    setIsOpen(true);
    // preventScroll: on phones the menu is a sheet still sliding in from below
    // the viewport, and a plain focus() would scroll the page behind it.
    requestAnimationFrame(() => optionRefs.current[index]?.focus({ preventScroll: true }));
  }

  function selectOption(option) {
    if (!option || option.disabled) return;
    onChange(option.value);
    setIsOpen(false);
    requestAnimationFrame(() => triggerRef.current?.focus());
  }

  function handleTriggerKeyDown(event) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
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
      selectOption(options[activeIndex]);
      return;
    }

    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) {
      if (event.key === 'Tab') setIsOpen(false);
      return;
    }

    event.preventDefault();
    let nextIndex;
    if (event.key === 'Home') nextIndex = 0;
    else if (event.key === 'End') nextIndex = options.length - 1;
    else {
      const direction = event.key === 'ArrowDown' ? 1 : -1;
      nextIndex = (activeIndex + direction + options.length) % options.length;
    }
    setActiveIndex(nextIndex);
    optionRefs.current[nextIndex]?.focus();
  }

  return (
    <div
      className={`single-toolbar-control single-dropdown-control is-${type} ${isOpen ? 'is-open' : ''}`}
      ref={controlRef}
    >
      <button
        aria-controls={menuId}
        aria-expanded={isOpen}
        aria-haspopup="listbox"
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
          aria-label={`选择${label}`}
          className={`single-dropdown-menu ${type} align-${align}`}
          id={menuId}
          onKeyDown={handleMenuKeyDown}
          role="listbox"
        >
          <div className="single-dropdown-sheet-title" aria-hidden="true">选择{label}</div>
          <div className="single-dropdown-option-list">
            {options.map((option, index) => {
              const isSelected = option.value === value;
              return (
                <button
                  aria-selected={isSelected}
                  aria-disabled={option.disabled || undefined}
                  className={`single-dropdown-option ${isSelected ? 'selected' : ''}`}
                  key={option.value}
                  onClick={() => selectOption(option)}
                  onFocus={() => setActiveIndex(index)}
                  ref={(node) => { optionRefs.current[index] = node; }}
                  role="option"
                  tabIndex={activeIndex === index ? 0 : -1}
                  type="button"
                >
                  <SingleDropdownVisual option={option} type={type} />
                  <strong className="single-dropdown-option-label">{option.label}</strong>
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

function SingleDurationSliderControl({ creditCost, disabled, max = 15, min = 5, onChange, value }) {
  const [isOpen, setIsOpen] = useState(false);
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const sliderRef = useRef(null);
  const panelId = useId();
  const progress = max > min ? ((value - min) / (max - min)) * 100 : 100;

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

  function openSlider() {
    if (disabled) return;
    setIsOpen(true);
    requestAnimationFrame(() => sliderRef.current?.focus({ preventScroll: true }));
  }

  function handleTriggerKeyDown(event) {
    if (!['Enter', ' ', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    if (isOpen && event.key !== 'ArrowDown') setIsOpen(false);
    else openSlider();
  }

  function handleSliderKeyDown(event) {
    const keyValues = {
      ArrowDown: Math.max(value - 1, min),
      ArrowLeft: Math.max(value - 1, min),
      ArrowRight: Math.min(value + 1, max),
      ArrowUp: Math.min(value + 1, max),
      End: max,
      Home: min,
    };
    if (!(event.key in keyValues)) return;
    event.preventDefault();
    onChange(keyValues[event.key]);
  }

  return (
    <div
      className={`single-toolbar-control single-duration-control ${isOpen ? 'is-open' : ''}`}
      ref={controlRef}
    >
      <button
        aria-controls={panelId}
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={`时长：${value} 秒`}
        className="single-dropdown-trigger"
        disabled={disabled}
        onClick={() => (isOpen ? setIsOpen(false) : openSlider())}
        onKeyDown={handleTriggerKeyDown}
        ref={triggerRef}
        type="button"
      >
        <Clock3 className="single-dropdown-trigger-icon" size={15} />
        <span>时长</span>
        <strong>{value} 秒</strong>
        <ChevronDown className="single-dropdown-chevron" size={14} />
      </button>

      {isOpen ? (
        <div aria-hidden="true" className="single-dropdown-sheet-backdrop" onClick={() => setIsOpen(false)} />
      ) : null}
      {isOpen ? (
        <div
          aria-label="调整时长"
          className="single-dropdown-menu single-duration-slider-popover align-end"
          id={panelId}
          role="dialog"
        >
          <div className="single-duration-slider-summary">
            <strong>{value}<small> 秒</small></strong>
            <em>{creditCost} 积分</em>
          </div>
          <input
            aria-label="视频时长"
            max={max}
            min={min}
            onChange={(event) => onChange(Number(event.target.value))}
            onKeyDown={handleSliderKeyDown}
            ref={sliderRef}
            step="1"
            style={{ '--duration-progress': `${progress}%` }}
            type="range"
            value={value}
          />
          <div className="single-duration-slider-bounds" aria-hidden="true">
            <span>{min} 秒</span>
            <span>{max} 秒</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}


// How often in-flight cards are re-read when the event stream may have missed
// an update: often while the stream is down, rarely as a safety net otherwise.
const IN_FLIGHT_RECONCILE_INTERVAL = 15000;
const IN_FLIGHT_RECONCILE_HEALTHY_INTERVAL = 45000;

// Merge one run snapshot into the history list, ignoring older snapshots.
function mergeRunSnapshot(current, run) {
  const existing = current.find((project) => project.id === run.id);
  if (existing && Number(existing.updatedAt) > Number(run.updatedAt)) return current;
  return [
    run,
    ...current.filter((project) => project.id !== run.id),
  ].sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0));
}

function Workspace({ auth, onShowIntro, onShowAdmin, onShowCredits, onShowProfile, onLogout }) {
  const timers = useRef([]);
  const projectsRef = useRef([]);
  const pollFailureRef = useRef({ runId: '', attempts: 0 });
  const activeRunIdRef = useRef('');
  const sseHealthyRef = useRef(false);
  const pollAgentRunRef = useRef(null);
  const removeProjectRef = useRef(null);
  const imageUrls = useRef(new Set());
  const restoreDraftRequestRef = useRef(0);
  const submissionAttemptRef = useRef({ signature: '', key: '' });
  const submissionInFlightRef = useRef(false);
  const [taskType, setTaskType] = useState('text2video');
  const [idea, setIdea] = useState('');
  const [draftDuration, setDuration] = useState(5);
  const [ratio, setRatio] = useState('16:9');
  const [selectedModel, setJimengModel] = useState(null);
  const [draftResolution, setResolution] = useState('720p');
  const [generateNum, setGenerateNum] = useState(1);
  const [useCustomSize, setUseCustomSize] = useState(false);
  const [customWidth, setCustomWidth] = useState('');
  const [customHeight, setCustomHeight] = useState('');
  const [references, setReferences] = useState([]);
  const [transitions, setTransitions] = useState([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [projects, setProjects] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [activeRunId, setActiveRunId] = useState('');
  const [apiStatus, setApiStatus] = useState('正在连接创作服务...');
  const [apiError, setApiError] = useState('');
  const [finalVideoUrl, setFinalVideoUrl] = useState('');
  const [runStatus, setRunStatus] = useState('idle');
  const [queueInfo, setQueueInfo] = useState(null);
  const [officialQueueInfo, setOfficialQueueInfo] = useState(null);
  const [upstreamOfficialQueueInfo, setUpstreamOfficialQueueInfo] = useState(null);
  const [billing, setBilling] = useState(null);
  const [billingError, setBillingError] = useState('');
  const modelSettings = useModelAvailability(auth?.token);
  const jimengModel = useMemo(
    () => getSelectedTaskModel(taskType, selectedModel, modelSettings.availability),
    [taskType, selectedModel, modelSettings.availability],
  );
  const [submissionControl, setSubmissionControl] = useState(null);
  const [restoringProjectId, setRestoringProjectId] = useState('');
  const [deletingProjectId, setDeletingProjectId] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState('');
  const confirmDeleteTimerRef = useRef(null);
  const [supportDialogOpen, setSupportDialogOpen] = useState(false);
  const [supportCopyStatus, setSupportCopyStatus] = useState('');

  const taskOption = getTaskTypeOption(taskType);
  const mediaKind = taskMediaKind(taskType);
  const isImageGen = taskType === 'text2image' || taskType === 'image2image';
  const isMultimodal = taskType === 'multimodal2video';
  const isMultiframe = taskType === 'multiframe2video';
  const isUpscale = taskType === 'image_upscale';
  const taskModelValues = getTaskModels(taskType);
  const modelAvailable = isTaskAvailable(taskType, modelSettings.availability)
    && isModelAvailable(taskType, jimengModel, modelSettings.availability);
  const availabilityError = !modelSettings.availability
    ? (modelSettings.error ? '模型状态读取失败，请刷新页面后重试' : '正在读取模型状态…')
    : !modelAvailable ? '当前模型已下架，请选择其他已上架模型' : '';
  const allowedRatios = getTaskRatios(taskType);
  const allowedResolutions = getTaskResolutions(taskType, jimengModel);
  const durationRange = getTaskDurationRange(taskType, jimengModel);
  const duration = useMemo(
    () => durationRange ? clampToRange(draftDuration, durationRange) : draftDuration,
    [draftDuration, durationRange],
  );
  const resolution = useMemo(
    () => pickResolution(allowedResolutions, draftResolution, mediaKind),
    [allowedResolutions, draftResolution, mediaKind],
  );
  const referenceLimits = getReferenceLimits(taskType, jimengModel);
  const imageRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'image'),
    [references],
  );
  const videoRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'video'),
    [references],
  );
  const audioRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'audio'),
    [references],
  );
  const customSizeActive = isImageGen && useCustomSize;
  const showRatioControl = allowedRatios.length > 0 && !customSizeActive;
  const usePerSegmentPrompts = isMultiframe && imageRefs.length >= 3;
  const showPromptField = !isUpscale && !usePerSegmentPrompts;
  const activeSizeLimits = customSizeLimits[resolution] || null;

  // 转场数组按 “图片数 - 1” 在渲染期派生，用户编辑写回 transitions 状态。
  const segmentCount = isMultiframe ? Math.max(imageRefs.length - 1, 0) : 0;
  const effectiveTransitions = useMemo(() => (
    Array.from({ length: segmentCount }, (_, index) => (
      transitions[index] || { prompt: '', duration: String(multiframeDefaultSegmentDuration) }
    ))
  ), [segmentCount, transitions]);

  const draft = useMemo(() => ({
    taskType,
    prompt: idea,
    model: jimengModel,
    ratio: showRatioControl ? ratio : '',
    resolution,
    duration,
    generateNum: isImageGen ? generateNum : 1,
    width: customSizeActive && customWidth !== '' ? Number(customWidth) : null,
    height: customSizeActive && customHeight !== '' ? Number(customHeight) : null,
    imageCount: imageRefs.length,
    videoCount: videoRefs.length,
    audioCount: audioRefs.length,
    transitionPrompts: usePerSegmentPrompts ? effectiveTransitions.map((item) => item.prompt) : [],
    transitionDurations: isMultiframe ? effectiveTransitions.map((item) => Number(item.duration)) : [],
  }), [
    taskType,
    idea,
    jimengModel,
    showRatioControl,
    ratio,
    resolution,
    duration,
    isImageGen,
    generateNum,
    customSizeActive,
    customWidth,
    customHeight,
    imageRefs.length,
    videoRefs.length,
    audioRefs.length,
    usePerSegmentPrompts,
    isMultiframe,
    effectiveTransitions,
  ]);

  const draftError = useMemo(() => {
    if (customSizeActive && (draft.width === null || draft.height === null)) {
      return '自定义宽高需要同时填写宽度与高度';
    }
    return validateGenerationDraft(draft);
  }, [draft, customSizeActive]);

  const estimatedCreditCost = useMemo(
    () => calculateTaskCreditCost(draft, billing?.pricing),
    [billing?.pricing, draft],
  );

  const runLocked = isSubmitting;
  const [agentOpen, setAgentOpen] = useState(readInitialAgentOpen);
  // Set when the history asks the sidebar to show one conversation.
  const [agentConversationRequest, setAgentConversationRequest] = useState(null);
  // Bumped per request so reopening the same conversation still notifies the sidebar.
  const conversationRequestCountRef = useRef(0);
  const [agentMounted, setAgentMounted] = useState(agentOpen);
  const agentOpenRef = useRef(agentOpen);
  useEffect(() => {
    agentOpenRef.current = agentOpen;
  }, [agentOpen]);

  function updateAgentOpen(nextOpen) {
    setAgentOpen(nextOpen);
    if (nextOpen) setAgentMounted(true);
    const docked = isDockedLayout();
    // Drawers overlap below the docked breakpoint, so only one may be open.
    if (nextOpen && !docked) setAssetsOpen(false);
    // The remembered choice is for the docked layout only.
    if (!docked) return;
    try {
      window.localStorage.setItem(AGENT_OPEN_STORAGE_KEY, nextOpen ? '1' : '0');
    } catch {
      // Storage may be unavailable; the toggle still works for this visit.
    }
  }

  function closeAgentIfDrawer() {
    if (!isDockedLayout()) updateAgentOpen(false);
  }

  // ---------- asset library ----------
  const [assetsOpen, setAssetsOpen] = useState(readInitialAssetsOpen);

  // Leaving the docked layout (window resize, tablet rotation) turns both
  // panels into overlapping drawers; keep the AI director and close the library.
  useEffect(() => {
    const query = window.matchMedia(AGENT_DOCKED_QUERY);
    const handleChange = (event) => {
      if (!event.matches) setAssetsOpen((open) => (open && agentOpenRef.current ? false : open));
    };
    query.addEventListener('change', handleChange);
    return () => query.removeEventListener('change', handleChange);
  }, []);
  // Library images waiting to be attached to the AI director's next message.
  const [agentAssetQueue, setAgentAssetQueue] = useState([]);
  const [assetDropActive, setAssetDropActive] = useState(false);
  const imageReferenceLimit = referenceLimits.image[1];
  const composerAssetHint = runLocked
    ? '任务提交中，请稍候'
    : imageReferenceLimit > 0
      ? ''
      : `「${taskOption.label}」不使用参考图，请切换到图生视频、全能参考等任务`;

  function updateAssetsOpen(nextOpen) {
    setAssetsOpen(nextOpen);
    const docked = isDockedLayout();
    if (nextOpen && !docked) setAgentOpen(false);
    if (!docked) return;
    try {
      window.localStorage.setItem(ASSETS_OPEN_STORAGE_KEY, nextOpen ? '1' : '0');
    } catch {
      // Storage may be unavailable; the toggle still works for this visit.
    }
  }

  async function addAssetToComposer(asset) {
    if (runLocked || !asset?.id) return;
    if (imageReferenceLimit <= 0) {
      setApiError(`${composerAssetHint}后再使用资产库图片。`);
      return;
    }
    if (references.some((item) => item.uploadId === asset.id)) {
      setApiError(`「${asset.name}」已在参考素材中。`);
      return;
    }
    if (imageRefs.length >= imageReferenceLimit) {
      setApiError(`该任务最多上传 ${imageReferenceLimit} 个参考图片。`);
      return;
    }
    let blob;
    try {
      blob = await loadAssetBlob(asset.id, auth?.token);
    } catch (error) {
      setApiError(`读取资产失败：${error.message}`);
      return;
    }
    const url = URL.createObjectURL(blob);
    imageUrls.current.add(url);
    setReferences((current) => {
      const currentImages = current.filter((item) => item.mediaKind === 'image');
      // Re-check against the latest list: the blob load above is async.
      if (current.some((item) => item.uploadId === asset.id) || currentImages.length >= imageReferenceLimit) {
        URL.revokeObjectURL(url);
        imageUrls.current.delete(url);
        return current;
      }
      return [...current, {
        id: `asset-${asset.id}-${Math.random().toString(36).slice(2, 8)}`,
        name: asset.name,
        roleName: isMultimodal ? uniqueAssetRoleName(asset.name, currentImages.map((item) => item.roleName)) : '',
        url,
        file: null,
        uploadId: asset.id,
        mediaKind: 'image',
      }];
    });
    setApiError('');
    setApiStatus(`已将「${asset.name}」加入参考素材`);
  }

  function sendAssetToAgent(asset) {
    if (!asset?.id) return;
    setAgentAssetQueue((current) => (
      current.some((item) => item.id === asset.id) ? current : [...current, { id: asset.id, name: asset.name }]
    ));
    updateAgentOpen(true);
  }

  function handleAssetDeleted(asset) {
    // A deleted asset may no longer exist on the server, so drop it from the draft too.
    const affected = references.filter((item) => item.uploadId === asset.id && item.file === null);
    if (affected.length === 0) return;
    affected.forEach(releaseReference);
    setReferences((current) => current.filter((item) => !affected.includes(item)));
  }

  function handleComposerDragOver(event) {
    if (!isAssetDrag(event.dataTransfer)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = runLocked || imageReferenceLimit <= 0 ? 'none' : 'copy';
    setAssetDropActive(true);
  }

  function handleComposerDrop(event) {
    if (!isAssetDrag(event.dataTransfer)) return;
    event.preventDefault();
    setAssetDropActive(false);
    const asset = readDraggedAsset(event.dataTransfer);
    if (asset) addAssetToComposer(asset);
  }

  function fillPromptFromAgent(text) {
    if (runLocked || !text.trim()) return false;
    setIdea(text.trim());
    closeAgentIfDrawer();
    return true;
  }

  function openShotFromAgent(shot) {
    if (runLocked || !shot?.draft) return;
    // A plan shot carries the same fields as a run, so it restores like a history draft.
    restoreProjectForEditing(
      { ...shot.draft, id: `agent-shot-${shot.index}` },
      `已把 AI 导演方案的「${shot.title}」填入创作台，可调整后再生成`,
    );
    closeAgentIfDrawer();
  }

  function openConversationFromHistory(conversationId) {
    conversationRequestCountRef.current += 1;
    setAgentConversationRequest({ id: conversationId, nonce: conversationRequestCountRef.current });
    updateAgentOpen(true);
  }

  async function openRunFromAgent(runId) {
    try {
      const project = projects.find((item) => item.id === runId)
        || await apiRequest(`/agent/runs/${encodeURIComponent(runId)}`, { authToken: auth?.token });
      openProject(project);
      closeAgentIfDrawer();
    } catch (requestError) {
      setApiError(requestError.message);
    }
  }

  const activeVideoPrices = billing?.pricing?.videoModels || videoModelCreditPrices;
  const activeImagePrices = billing?.pricing?.imageModels || imageCreditPricesPerImage;
  const activeUpscalePrices = billing?.pricing?.imageUpscale || imageUpscaleCreditPrices;
  const activeResolutionMultipliers = billing?.pricing?.videoResolutionMultipliers || videoResolutionCreditMultipliers;
  const creditBalance = billing?.balance ?? auth?.user?.creditBalance ?? 0;
  const hasEnoughCredits = creditBalance >= estimatedCreditCost;
  const submissionPaused = Boolean(submissionControl?.paused && auth?.user?.role !== 'admin');
  const activeProject = useMemo(
    () => projects.find((project) => project.id === activeRunId) || null,
    [activeRunId, projects],
  );
  const activeFailureReason = activeProject?.scenes?.find(
    (scene) => scene.status === 'failed' && scene.error,
  )?.error;
  const activeTaskType = activeProject ? inferProjectTaskType(activeProject) : taskType;
  const activeTaskOption = getTaskTypeOption(activeTaskType);
  const activeMediaKind = activeProject?.mediaType || taskMediaKind(activeTaskType);
  const activeScene = activeProject?.scenes?.[0] || null;
  const activeMediaUrls = activeScene?.mediaUrls?.length
    ? activeScene.mediaUrls
    : finalVideoUrl
      ? [finalVideoUrl]
      : [];
  const singleProjects = useMemo(
    () => projects.filter((project) => project.creationMode === 'single'),
    [projects],
  );
  const serviceState = apiStatus === '创作服务离线'
    ? 'offline'
    : apiStatus.startsWith('正在连接')
      ? 'pending'
      : 'online';
  const serviceStateLabel = serviceState === 'offline'
    ? '创作服务离线'
    : serviceState === 'pending'
      ? '正在连接创作服务'
      : '创作服务在线';
  const submitLabel = isSubmitting
    ? '提交中'
    : submissionPaused
      ? '已暂停'
      : !modelAvailable
        ? '模型已下架'
      : hasEnoughCredits
        ? '生成'
        : '积分不足';
  const showInspiration = taskType === 'text2video'
    && !historyLoading
    && singleProjects.length === 0
    && (!activeRunId || runStatus === 'idle');

  useEffect(() => {
    if (!supportDialogOpen) return undefined;
    function handleSupportDialogKeyDown(event) {
      if (event.key === 'Escape') setSupportDialogOpen(false);
    }
    window.addEventListener('keydown', handleSupportDialogKeyDown);
    return () => window.removeEventListener('keydown', handleSupportDialogKeyDown);
  }, [supportDialogOpen]);

  useEffect(() => {
    const activeImageUrls = imageUrls.current;
    let isMounted = true;

    apiRequest('/health')
      .then((health) => {
        if (isMounted) setApiStatus(`创作服务：${health.status}`);
      })
      .catch((error) => {
        if (isMounted) {
          setApiStatus('创作服务离线');
          setApiError(error.message);
        }
      });

    return () => {
      isMounted = false;
      timers.current.forEach((timer) => clearTimeout(timer));
      activeImageUrls.forEach((url) => URL.revokeObjectURL(url));
      activeImageUrls.clear();
    };
  }, []);

  useEffect(() => {
    let isMounted = true;

    apiRequest('/billing/me', { authToken: auth?.token })
      .then((nextBilling) => {
        if (isMounted) {
          setBilling(nextBilling);
          setBillingError('');
        }
      })
      .catch((error) => {
        if (isMounted) setBillingError(error.message);
      });

    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSubmissionControl(control);
      })
      .catch(() => {
        // The backend remains authoritative; a failed status check must not hide the workspace.
      });

    return () => {
      isMounted = false;
    };
  }, [auth?.token]);

  useEffect(() => {
    let isMounted = true;

    apiRequest('/agent/runs?limit=500', {
      authToken: auth?.token,
      requestPolicy: apiRequestPolicies.agentRunStatus,
    })
      .then((runs) => {
        if (!isMounted) return;
        const nextProjects = Array.isArray(runs)
          ? runs
            .filter((run) => run.creationMode === 'single')
            .sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0))
          : [];
        setProjects(nextProjects);
      })
      .catch((error) => {
        if (isMounted) setHistoryError(error.message);
      })
      .finally(() => {
        if (isMounted) setHistoryLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [auth?.token]);

  function clearTaskTimers() {
    timers.current.forEach((timer) => clearTimeout(timer));
    timers.current = [];
    pollFailureRef.current = { runId: '', attempts: 0 };
  }

  const refreshBilling = useCallback(async () => {
    const nextBilling = await apiRequest('/billing/me', { authToken: auth?.token });
    setBilling(nextBilling);
    setBillingError('');
    return nextBilling;
  }, [auth?.token]);

  function syncAgentRun(latestRun) {
    setProgress(latestRun.progress ?? 0);
    setRunStatus(latestRun.status);
    setApiStatus(`任务状态：${agentStageLabels[latestRun.stage] || latestRun.stage}`);
    const reportedQueue = latestRun.queue || null;
    const reportedQueueIsOfficial = reportedQueue?.source === 'jimeng_cli'
      || reportedQueue?.phase === 'jimeng_official';
    setQueueInfo(reportedQueueIsOfficial ? null : reportedQueue);
    setOfficialQueueInfo(
      latestRun.officialQueue || (reportedQueueIsOfficial ? reportedQueue : null),
    );
    setUpstreamOfficialQueueInfo(latestRun.upstreamOfficialQueue || null);
    setFinalVideoUrl(latestRun.finalVideoUrl || '');
    setProjects((current) => [
      latestRun,
      ...current.filter((project) => project.id !== latestRun.id),
    ].sort((left, right) => Number(right.updatedAt || 0) - Number(left.updatedAt || 0)));

    if (latestRun.status === 'failed') {
      const refundNotice = latestRun.creditRefundedAt && Number(latestRun.creditRefund) > 0
        ? ` 已自动退回 ${formatNumber(latestRun.creditRefund)} 积分。`
        : '';
      setApiError(`${formatGenerationError(latestRun.error || '任务未能完成，请稍后重试。', Boolean(latestRun.creditRefundedAt))}${refundNotice}`);
    } else if (latestRun.status === 'cancelled') {
      const refundNotice = latestRun.creditRefundedAt && Number(latestRun.creditRefund) > 0
        ? ` 已退回 ${formatNumber(latestRun.creditRefund)} 积分。`
        : '';
      setApiError(`已取消排队生成。${refundNotice}`);
    } else {
      setApiError('');
    }

    return ['completed', 'failed', 'cancelled'].includes(latestRun.status);
  }

  async function pollAgentRun(runId) {
    if (activeRunIdRef.current !== runId || submissionInFlightRef.current) return;
    try {
      const latestRun = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}`, {
        authToken: auth?.token,
        requestPolicy: apiRequestPolicies.agentRunStatus,
      });
      if (activeRunIdRef.current !== runId || submissionInFlightRef.current) return;
      pollFailureRef.current = { runId, attempts: 0 };
      const isFinished = syncAgentRun(latestRun);

      if (isFinished) {
        clearTaskTimers();
        setIsGenerating(false);
        if (['completed', 'failed', 'cancelled'].includes(latestRun.status)) {
          try {
            await refreshBilling();
          } catch (billingRefreshError) {
            setBillingError(billingRefreshError.message);
          }
        }
        return;
      }

      const nextDelay = sseHealthyRef.current ? AGENT_POLL_FALLBACK_INTERVAL : AGENT_POLL_INTERVAL;
      timers.current = [setTimeout(() => pollAgentRun(runId), nextDelay)];
    } catch (error) {
      if (activeRunIdRef.current !== runId || submissionInFlightRef.current) return;
      const status = Number(error?.status || 0);
      const retryable = status === 0 || status === 408 || status === 429 || status >= 500;
      if (retryable) {
        const previous = pollFailureRef.current.runId === runId
          ? pollFailureRef.current.attempts
          : 0;
        const attempts = previous + 1;
        pollFailureRef.current = { runId, attempts };
        const retryDelay = Math.min(AGENT_POLL_INTERVAL * (2 ** Math.min(attempts - 1, 4)), 15000);
        setApiError(`连接临时中断，正在自动重试（第 ${attempts} 次）：${error.message}`);
        setIsGenerating(true);
        timers.current = [setTimeout(() => pollAgentRun(runId), retryDelay)];
        return;
      }

      clearTaskTimers();
      setApiError(error.message);
      setIsGenerating(false);
    }
  }

  useEffect(() => {
    pollAgentRunRef.current = pollAgentRun;
  });

  useEffect(() => {
    if (!auth?.token) return undefined;
    let cancelled = false;
    let activeController = null;
    let reconnectTimer = null;

    function handleRunEvent(payload) {
      if (!payload?.id) return;
      if (payload.deleted) {
        removeProjectRef.current?.(payload.id);
        return;
      }
      if (payload.id === activeRunIdRef.current) {
        timers.current.forEach((timer) => clearTimeout(timer));
        timers.current = [];
        pollAgentRunRef.current?.(payload.id);
        return;
      }
      setProjects((current) => mergeRunSnapshot(current, payload));
      if (['completed', 'failed', 'cancelled'].includes(payload.status)) {
        refreshBilling().catch((error) => setBillingError(error.message));
      }
    }

    // Events published while the stream was reconnecting (or while the tab
    // was asleep) are lost, and the reconnect snapshot only lists runs that
    // are still running. Re-read every card that still looks in flight so a
    // finished task shows up without a page refresh.
    let reconciling = false;
    let lastReconcileAt = 0;
    async function reconcileInFlightRuns() {
      if (cancelled || reconciling) return;
      const inFlight = projectsRef.current.filter((project) => (
        activeRunStatuses.has(project.status) && project.id !== activeRunIdRef.current
      ));
      lastReconcileAt = Date.now();
      if (inFlight.length === 0) return;
      reconciling = true;
      try {
        await Promise.all(inFlight.slice(0, 20).map(async (project) => {
          try {
            const latest = await apiRequest(`/agent/runs/${encodeURIComponent(project.id)}`, {
              authToken: auth.token,
              requestPolicy: apiRequestPolicies.agentRunStatus,
            });
            if (!cancelled && latest?.id) handleRunEvent(latest);
          } catch {
            // Keep the card as is; the next pass or event will retry.
          }
        }));
      } finally {
        reconciling = false;
      }
    }

    const reconcileTimer = window.setInterval(() => {
      if (document.hidden) return;
      const interval = sseHealthyRef.current
        ? IN_FLIGHT_RECONCILE_HEALTHY_INTERVAL
        : IN_FLIGHT_RECONCILE_INTERVAL;
      if (Date.now() - lastReconcileAt >= interval) reconcileInFlightRuns();
    }, IN_FLIGHT_RECONCILE_INTERVAL);

    function handleVisibilityChange() {
      if (!document.hidden) reconcileInFlightRuns();
    }
    document.addEventListener('visibilitychange', handleVisibilityChange);

    async function connect() {
      while (!cancelled) {
        activeController = new AbortController();
        try {
          const response = await fetch(`${API_BASE_URL}/agent/events`, {
            headers: { Authorization: `Bearer ${auth.token}` },
            signal: activeController.signal,
            cache: 'no-store',
          });
          if (!response.ok || !response.body) {
            throw new Error(`事件流连接失败：${response.status}`);
          }
          sseHealthyRef.current = true;
          reconcileInFlightRuns();
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = '';
          while (!cancelled) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
            let boundary = buffer.indexOf('\n\n');
            while (boundary >= 0) {
              const block = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              const data = block
                .split('\n')
                .filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trim())
                .join('\n');
              if (data) {
                try {
                  handleRunEvent(JSON.parse(data));
                } catch {
                  // Ignore malformed events and keep the stream alive.
                }
              }
              boundary = buffer.indexOf('\n\n');
            }
          }
        } catch (streamError) {
          if (!cancelled && streamError.name !== 'AbortError') {
            // Fall back to frequent polling until the stream reconnects.
          }
        }
        sseHealthyRef.current = false;
        if (!cancelled) {
          await new Promise((resolve) => {
            reconnectTimer = window.setTimeout(resolve, 2000);
          });
        }
      }
    }

    connect();

    return () => {
      cancelled = true;
      sseHealthyRef.current = false;
      window.clearInterval(reconcileTimer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (activeController) activeController.abort();
    };
  }, [auth?.token, refreshBilling]);

  useEffect(() => {
    // Keep the ref in sync so long-lived callbacks (SSE stream) can read the
    // active record without capturing stale state.
    activeRunIdRef.current = activeRunId;
  }, [activeRunId]);

  useEffect(() => {
    projectsRef.current = projects;
  }, [projects]);

  function releaseReference(item) {
    URL.revokeObjectURL(item.url);
    imageUrls.current.delete(item.url);
  }

  function referenceKindLimit(limits, kind) {
    if (kind === 'image') return limits.image[1];
    if (kind === 'video') return limits.video || 0;
    return limits.audio || 0;
  }

  function trimReferencesForTask(nextTaskType, nextModel) {
    const limits = getReferenceLimits(nextTaskType, nextModel);
    const capacity = {
      image: referenceKindLimit(limits, 'image'),
      video: referenceKindLimit(limits, 'video'),
      audio: referenceKindLimit(limits, 'audio'),
    };
    const kept = [];
    const dropped = [];
    references.forEach((item) => {
      if (capacity[item.mediaKind] > 0) {
        capacity[item.mediaKind] -= 1;
        kept.push(item);
      } else {
        dropped.push(item);
      }
    });
    if (dropped.length > 0) {
      dropped.forEach(releaseReference);
      setReferences(kept);
    }
  }

  function applyTaskType(nextTaskType) {
    if (runLocked || nextTaskType === taskType) return;
    const models = getTaskModels(nextTaskType);
    const nextSelection = models.includes(selectedModel)
      && isModelAvailable(nextTaskType, selectedModel, modelSettings.availability)
      ? selectedModel : null;
    const nextModel = getSelectedTaskModel(nextTaskType, nextSelection, modelSettings.availability);
    const nextRatios = getTaskRatios(nextTaskType);
    const nextKind = taskMediaKind(nextTaskType);
    setTaskType(nextTaskType);
    setJimengModel(nextSelection);
    setRatio(nextRatios.length > 0 ? (nextRatios.includes(ratio) ? ratio : '16:9') : '');
    setResolution(pickResolution(getTaskResolutions(nextTaskType, nextModel), resolution, nextKind));
    const nextRange = getTaskDurationRange(nextTaskType, nextModel);
    if (nextRange) setDuration(clampToRange(duration, nextRange));
    if (!(nextTaskType === 'text2image' || nextTaskType === 'image2image')) {
      setGenerateNum(1);
      setUseCustomSize(false);
      setCustomWidth('');
      setCustomHeight('');
    }
    trimReferencesForTask(nextTaskType, nextModel);
    setApiError('');
  }

  function applyModel(nextModel) {
    if (!isModelAvailable(taskType, nextModel, modelSettings.availability)) return;
    setJimengModel(nextModel);
    setResolution(pickResolution(getTaskResolutions(taskType, nextModel), resolution, mediaKind));
    const nextRange = getTaskDurationRange(taskType, nextModel);
    if (nextRange) setDuration((current) => clampToRange(current, nextRange));
    if (isMultimodal) trimReferencesForTask(taskType, nextModel);
  }

  async function loadProjectReferences(project) {
    const slots = [
      ...(project.imageIds || []).map((uploadId, index) => ({
        uploadId,
        kind: 'image',
        name: project.imageNames?.[index] || `参考图 ${index + 1}`,
        roleName: project.imageRoles?.[index] || '',
      })),
      ...(project.videoIds || []).map((uploadId, index) => ({
        uploadId,
        kind: 'video',
        name: project.videoNames?.[index] || `参考视频 ${index + 1}`,
        roleName: '',
      })),
      ...(project.audioIds || []).map((uploadId, index) => ({
        uploadId,
        kind: 'audio',
        name: project.audioNames?.[index] || `参考音频 ${index + 1}`,
        roleName: '',
      })),
    ].filter((slot) => Boolean(slot.uploadId));
    const results = await Promise.allSettled(
      slots.map(async (slot, index) => {
        const blob = await apiBlobRequest(`/agent/uploads/${encodeURIComponent(slot.uploadId)}`, {
          authToken: auth?.token,
        });
        const url = URL.createObjectURL(blob);
        return {
          id: `history-${project.id}-${slot.uploadId}-${index}`,
          name: slot.name,
          roleName: slot.roleName,
          url,
          file: null,
          uploadId: slot.uploadId,
          mediaKind: slot.kind,
        };
      }),
    );
    const failedResult = results.find((result) => result.status === 'rejected');
    if (failedResult) {
      results.forEach((result) => {
        if (result.status === 'fulfilled') URL.revokeObjectURL(result.value.url);
      });
      throw failedResult.reason;
    }
    return results.map((result) => result.value);
  }

  function applyProjectDraftFields(project) {
    const nextTaskType = inferProjectTaskType(project);
    const models = getTaskModels(nextTaskType);
    const nextModel = models.includes(project.jimengModel)
      ? project.jimengModel
      : getDefaultTaskModel(nextTaskType, modelSettings.availability);
    const nextRatios = getTaskRatios(nextTaskType);
    const nextResolutions = getTaskResolutions(nextTaskType, nextModel);
    const nextRange = getTaskDurationRange(nextTaskType, nextModel);
    setTaskType(nextTaskType);
    setIdea(project.idea || '');
    setJimengModel(models.includes(project.jimengModel) ? project.jimengModel : null);
    setRatio(
      nextRatios.length > 0
        ? (nextRatios.includes(project.ratio) ? project.ratio : '16:9')
        : '',
    );
    setResolution(pickResolution(
      nextResolutions,
      project.resolution || '',
      taskMediaKind(nextTaskType),
    ));
    setDuration(nextRange ? clampToRange(project.duration || 5, nextRange) : 5);
    setGenerateNum(clampToRange(Number(project.generateNum) || 1, generateNumRange));
    const hasCustomSize = Boolean(project.width && project.height);
    setUseCustomSize(hasCustomSize);
    setCustomWidth(project.width ? String(project.width) : '');
    setCustomHeight(project.height ? String(project.height) : '');
    setTransitions((project.transitionDurations || []).map((value, index) => ({
      prompt: project.transitionPrompts?.[index] || '',
      duration: String(value),
    })));
  }

  async function restoreProjectForEditing(project, statusMessage = '已从历史任务恢复为可编辑草稿') {
    if (submissionInFlightRef.current) return;
    const requestId = restoreDraftRequestRef.current + 1;
    restoreDraftRequestRef.current = requestId;
    setRestoringProjectId(project.id);
    setApiError('');

    try {
      const restoredReferences = await loadProjectReferences(project);
      if (restoreDraftRequestRef.current !== requestId) {
        restoredReferences.forEach((item) => URL.revokeObjectURL(item.url));
        return;
      }

      clearTaskTimers();
      references.forEach(releaseReference);
      restoredReferences.forEach((item) => imageUrls.current.add(item.url));
      submissionAttemptRef.current = { signature: '', key: '' };

      applyProjectDraftFields(project);
      setReferences(restoredReferences);
      setActiveRunId('');
      activeRunIdRef.current = '';
      setIsGenerating(false);
      setProgress(0);
      setFinalVideoUrl('');
      setRunStatus('idle');
      setQueueInfo(null);
      setOfficialQueueInfo(null);
      setUpstreamOfficialQueueInfo(null);
      setApiStatus(statusMessage);
      requestAnimationFrame(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
    } catch (error) {
      if (restoreDraftRequestRef.current === requestId) {
        setApiError(`无法恢复历史任务的参考素材：${error.message}`);
      }
    } finally {
      if (restoreDraftRequestRef.current === requestId) setRestoringProjectId('');
    }
  }

  // History cards sit below the result panel; on a phone the opened run would
  // render off-screen above the tap, so bring it into view once it mounts.
  const resultPanelRef = useRef(null);
  const revealResultRef = useRef(false);
  useEffect(() => {
    if (!revealResultRef.current) return;
    const panel = resultPanelRef.current;
    if (!panel) return;
    revealResultRef.current = false;
    const { top } = panel.getBoundingClientRect();
    const headerHeight = document.querySelector('.workspace-shell .app-header')?.offsetHeight || 0;
    if (top >= headerHeight && top < window.innerHeight * 0.6) return;
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    panel.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
  }, [activeRunId, runStatus]);

  function openProject(project) {
    if (submissionInFlightRef.current) return;
    revealResultRef.current = true;
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    references.forEach(releaseReference);
    setReferences([]);
    applyProjectDraftFields(project);
    setActiveRunId(project.id);
    activeRunIdRef.current = project.id;
    setApiError('');
    setFinalVideoUrl('');

    const finished = syncAgentRun(project);
    const shouldPoll = activeRunStatuses.has(project.status);
    setIsGenerating(shouldPoll);
    if (shouldPoll && !finished) {
      timers.current = [setTimeout(() => pollAgentRun(project.id), 400)];
    }
  }

  function removeProjectFromHistory(runId) {
    setProjects((current) => current.filter((project) => project.id !== runId));
    setConfirmDeleteId((current) => (current === runId ? '' : current));
    if (activeRunIdRef.current !== runId) return;
    clearTaskTimers();
    setActiveRunId('');
    setRunStatus('idle');
    setIsGenerating(false);
    setFinalVideoUrl('');
    setProgress(0);
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiStatus('');
  }

  useEffect(() => {
    removeProjectRef.current = removeProjectFromHistory;
  });

  useEffect(() => () => {
    if (confirmDeleteTimerRef.current) clearTimeout(confirmDeleteTimerRef.current);
  }, []);

  function requestDeleteConfirmation(projectId) {
    if (confirmDeleteTimerRef.current) clearTimeout(confirmDeleteTimerRef.current);
    setConfirmDeleteId(projectId);
    confirmDeleteTimerRef.current = setTimeout(() => setConfirmDeleteId(''), 3200);
  }

  async function deleteProject(project) {
    if (deletingProjectId) return;
    if (confirmDeleteTimerRef.current) {
      clearTimeout(confirmDeleteTimerRef.current);
      confirmDeleteTimerRef.current = null;
    }
    setConfirmDeleteId('');
    setDeletingProjectId(project.id);
    try {
      await apiRequest(`/agent/runs/${encodeURIComponent(project.id)}`, {
        method: 'DELETE',
        authToken: auth?.token,
      });
      removeProjectFromHistory(project.id);
    } catch (error) {
      setApiError(`删除记录失败：${error.message}`);
    } finally {
      setDeletingProjectId('');
    }
  }

  function resultPreviewStyle(sourceRatio) {
    const [rawWidth, rawHeight] = String(sourceRatio || '16:9').split(':');
    const widthPart = Number(rawWidth) || 16;
    const heightPart = Number(rawHeight) || 9;
    const style = { aspectRatio: `${widthPart} / ${heightPart}` };
    if (heightPart > widthPart) {
      // Portrait preview: cap the width so the CSS max-height (28rem) keeps
      // the native ratio instead of letterboxing a wide wall of black.
      style.maxWidth = `${((28 * widthPart) / heightPart).toFixed(2)}rem`;
      style.width = '100%';
      style.justifySelf = 'center';
    }
    return style;
  }

  function handleReferenceUpload(event, kind) {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (files.length === 0) return;
    const kindLabel = REFERENCE_KIND_LABELS[kind];
    const supportedFiles = files.filter((file) => isSupportedReferenceFile(file, kind));
    const unsupportedCount = files.length - supportedFiles.length;
    const maxForKind = referenceKindLimit(referenceLimits, kind);
    const currentOfKind = references.filter((item) => item.mediaKind === kind).length;
    const room = Math.max(maxForKind - currentOfKind, 0);

    if (unsupportedCount > 0) {
      setApiError(`已忽略 ${unsupportedCount} 个不支持的文件，请上传有效的参考${kindLabel}。`);
    } else if (supportedFiles.length > room) {
      setApiError(`该任务最多上传 ${maxForKind} 个参考${kindLabel}。`);
    } else {
      setApiError('');
    }

    const accepted = supportedFiles.slice(0, room).map((file) => {
      const url = URL.createObjectURL(file);
      imageUrls.current.add(url);
      return {
        id: `${file.name}-${file.lastModified}-${Math.random().toString(36).slice(2, 8)}`,
        name: file.name,
        roleName: '',
        url,
        file,
        uploadId: '',
        mediaKind: kind,
      };
    });
    if (accepted.length > 0) setReferences((current) => [...current, ...accepted]);
  }

  function updateReferenceRole(referenceId, roleName) {
    setReferences((current) => current.map((item) => (
      item.id === referenceId ? { ...item, roleName } : item
    )));
  }

  function removeReference(referenceId) {
    setReferences((current) => {
      const itemToRemove = current.find((item) => item.id === referenceId);
      if (itemToRemove) releaseReference(itemToRemove);
      return current.filter((item) => item.id !== referenceId);
    });
  }

  function moveReference(referenceId, direction) {
    setReferences((current) => {
      const index = current.findIndex((item) => item.id === referenceId);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= current.length) return current;
      const next = [...current];
      [next[index], next[target]] = [next[target], next[index]];
      return next;
    });
  }

  function updateTransition(index, patch) {
    setTransitions(effectiveTransitions.map((item, itemIndex) => (
      itemIndex === index ? { ...item, ...patch } : item
    )));
  }

  async function handleSubmit() {
    if (runLocked || submissionInFlightRef.current) return;
    if (availabilityError) {
      setApiError(availabilityError);
      return;
    }
    if (submissionPaused) {
      setApiError(submissionControl?.message || SUBMISSION_PAUSED_MESSAGE);
      return;
    }
    if (draftError) {
      setApiError(draftError);
      return;
    }
    if (!hasEnoughCredits) {
      setApiError(`积分不足，本次预计需要 ${estimatedCreditCost} 积分，当前余额 ${creditBalance} 积分。`);
      return;
    }
    if (isMultimodal && imageRefs.length > 0) {
      const missingRoleImage = imageRefs.find((item) => !item.roleName.trim());
      if (missingRoleImage) {
        setApiError('请为每张参考图片填写名称。');
        return;
      }
      const normalizedReferenceNames = imageRefs.map((item) => item.roleName.trim().toLocaleLowerCase());
      if (new Set(normalizedReferenceNames).size !== normalizedReferenceNames.length) {
        setApiError('参考图名称不可重复。');
        return;
      }
    }

    clearTaskTimers();
    activeRunIdRef.current = '';
    setActiveRunId('');
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    submissionInFlightRef.current = true;
    setIsSubmitting(true);

    setIsGenerating(true);
    setProgress(6);
    setRunStatus('queued');
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiError('');
    setFinalVideoUrl('');

    try {
      const currentAvailability = await modelSettings.refresh();
      if (!isModelAvailable(taskType, jimengModel, currentAvailability)) {
        throw new Error('该模型已下架，请选择其他已上架模型后再提交');
      }
      const uploadedReferences = await Promise.all(references.map(async (item) => {
        if (item.uploadId) return item;
        const formData = new FormData();
        formData.append('image', item.file, item.name);
        const uploaded = await apiRequest('/agent/uploads', {
          method: 'POST',
          authToken: auth?.token,
          body: formData,
          requestPolicy: {
            ...apiRequestPolicies.uploadAgentReference,
            requestLabel: `上传参考素材「${item.name}」`,
          },
        });
        return { ...item, uploadId: uploaded.id };
      }));
      setReferences(uploadedReferences);
      const uploadedImages = uploadedReferences.filter((item) => item.mediaKind === 'image');
      const uploadedVideos = uploadedReferences.filter((item) => item.mediaKind === 'video');
      const uploadedAudios = uploadedReferences.filter((item) => item.mediaKind === 'audio');

      const payload = {
        creationMode: 'single',
        taskType,
        idea,
        duration: durationRange ? duration : 5,
        ratio: showRatioControl ? ratio : '',
        jimengModel,
        resolution,
        generateNum: isImageGen ? generateNum : 1,
        imageNames: uploadedImages.map((item) => item.name),
        imageRoles: isMultimodal ? uploadedImages.map((item) => item.roleName.trim()) : [],
        imageIds: uploadedImages.map((item) => item.uploadId),
        videoNames: uploadedVideos.map((item) => item.name),
        videoIds: uploadedVideos.map((item) => item.uploadId),
        audioNames: uploadedAudios.map((item) => item.name),
        audioIds: uploadedAudios.map((item) => item.uploadId),
        transitionPrompts: usePerSegmentPrompts
          ? effectiveTransitions.map((item) => item.prompt.trim())
          : [],
        transitionDurations: isMultiframe
          ? effectiveTransitions.map((item) => Number(item.duration))
          : [],
      };
      if (customSizeActive) {
        payload.width = Number(customWidth);
        payload.height = Number(customHeight);
      }

      const submissionSignature = JSON.stringify(payload);
      if (submissionAttemptRef.current.signature !== submissionSignature) {
        submissionAttemptRef.current = {
          signature: submissionSignature,
          key: createSubmissionIdempotencyKey(),
        };
      }

      const agentRun = await apiRequest('/agent/runs', {
        method: 'POST',
        authToken: auth?.token,
        headers: { 'Idempotency-Key': submissionAttemptRef.current.key },
        requestPolicy: apiRequestPolicies.createAgentRun,
        body: JSON.stringify(payload),
      });

      setActiveRunId(agentRun.id);
      activeRunIdRef.current = agentRun.id;
      // A successful deliberate click starts a fresh generation, even when
      // its inputs match the preceding task. Failed requests retain the key.
      submissionAttemptRef.current = { signature: '', key: '' };
      setApiStatus(`任务已创建：${agentRun.id}`);
      syncAgentRun(agentRun);
      try {
        await refreshBilling();
      } catch (billingRefreshError) {
        setBillingError(billingRefreshError.message);
      }
      timers.current = [setTimeout(() => pollAgentRun(agentRun.id), 400)];
    } catch (error) {
      clearTaskTimers();
      setApiError(error.message);
      if (error.message === SUBMISSION_PAUSED_MESSAGE) {
        setSubmissionControl({ paused: true, message: error.message });
      }
      setRunStatus('failed');
      setIsGenerating(false);
    } finally {
      submissionInFlightRef.current = false;
      setIsSubmitting(false);
    }
  }

  async function cancelQueuedRun() {
    if (!activeRunId || runStatus !== 'queued') return;
    const runId = activeRunId;
    clearTaskTimers();
    try {
      const cancelledRun = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}/cancel`, {
        method: 'POST',
        authToken: auth?.token,
      });
      if (activeRunIdRef.current === runId) {
        syncAgentRun(cancelledRun);
        setIsGenerating(false);
      }
      await refreshBilling();
    } catch (error) {
      if (activeRunIdRef.current !== runId) return;
      setApiError(error.message);
      timers.current = [setTimeout(() => pollAgentRun(runId), 400)];
    }
  }

  async function copySupportGroupNumber() {
    try {
      await navigator.clipboard.writeText('466685111');
      setSupportCopyStatus('copied');
    } catch {
      setSupportCopyStatus('failed');
    }
  }

  function resetWorkspace() {
    if (submissionInFlightRef.current) return;
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    submissionAttemptRef.current = { signature: '', key: '' };
    references.forEach(releaseReference);
    setTaskType('text2video');
    setIdea('');
    setDuration(5);
    setRatio('16:9');
    setJimengModel(null);
    setResolution('720p');
    setGenerateNum(1);
    setUseCustomSize(false);
    setCustomWidth('');
    setCustomHeight('');
    setReferences([]);
    setTransitions([]);
    setActiveRunId('');
    activeRunIdRef.current = '';
    setIsGenerating(false);
    setProgress(0);
    setApiError('');
    setFinalVideoUrl('');
    setRunStatus('idle');
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiStatus('创作服务已连接');
  }

  function applyInspiration(template) {
    if (runLocked) return;
    setIdea(template.prompt);
    setRatio(template.ratio);
    setDuration(durationRange ? clampToRange(template.duration, durationRange) : template.duration);
  }

  function handlePrimaryAction() {
    if (runLocked || submissionPaused) return;
    if (!hasEnoughCredits) {
      onShowCredits();
      return;
    }
    handleSubmit();
  }

  return (
    <div className="workspace-shell">
      <header className="app-header">
        <div className="brand-mark workspace-brand">
          <BrandLogo />
          <span className="workspace-brand-copy">
            <strong>Dreamina Studio</strong>
            <small>AI VIDEO WORKSPACE</small>
          </span>
          {serviceState !== 'online' ? (
            <span
              aria-label={serviceStateLabel}
              className={`workspace-service-dot ${serviceState}`}
              title={serviceStateLabel}
            />
          ) : null}
        </div>
        <div className="header-actions">
          <button
            className={`asset-header-button ${assetsOpen ? 'active' : ''}`}
            title={assetsOpen ? '收起资产库' : '打开资产库'}
            aria-label={assetsOpen ? '收起资产库' : '打开资产库'}
            aria-pressed={assetsOpen}
            type="button"
            onClick={() => updateAssetsOpen(!assetsOpen)}
          >
            <Images size={16} />
            <span>资产库</span>
          </button>
          <button
            className={`agent-header-button ${agentOpen ? 'active' : ''}`}
            title={agentOpen ? '收起 AI 导演' : '打开 AI 导演'}
            aria-label={agentOpen ? '收起 AI 导演' : '打开 AI 导演'}
            aria-pressed={agentOpen}
            type="button"
            // Start fetching the sidebar on hover so the first open slides in without a hitch.
            onPointerEnter={loadStudioAgentSidebar}
            onFocus={loadStudioAgentSidebar}
            onClick={() => updateAgentOpen(!agentOpen)}
          >
            <Bot size={16} />
            <span>AI 导演</span>
          </button>
          <NotificationCenter
            auth={auth}
            onNotification={(notification) => {
              if (['recharge_approved', 'recharge_rejected'].includes(notification.type)) {
                refreshBilling().catch((requestError) => setBillingError(requestError.message));
              }
              if (notification.type === 'submission_paused') {
                setSubmissionControl((current) => ({
                  ...current,
                  paused: true,
                  message: notification.message || SUBMISSION_PAUSED_MESSAGE,
                  updatedAt: notification.createdAt,
                }));
                setApiError(notification.message || SUBMISSION_PAUSED_MESSAGE);
              }
            }}
          />
          <button className="credit-header-button" title="积分中心" type="button" onClick={onShowCredits}>
            <Coins size={16} />
            <span>积分</span>
            <strong>{formatNumber(creditBalance, '0')}</strong>
          </button>
          <WorkspaceAccountMenu
            auth={auth}
            onLogout={onLogout}
            onShowAdmin={onShowAdmin}
            onShowProfile={onShowProfile}
            onShowIntro={onShowIntro}
          />
        </div>
      </header>

      {submissionPaused ? (
        <div className="workspace-submission-pause" role="alert">
          <AlertTriangle size={18} />
          <div>
            <strong>任务提交功能暂时关闭</strong>
            <span>{submissionControl?.message || SUBMISSION_PAUSED_MESSAGE}</span>
          </div>
        </div>
      ) : null}

      <div className={`workspace-body ${agentOpen ? 'agent-open' : ''} ${assetsOpen ? 'assets-open' : ''}`}>
      <AssetLibraryPanel
        auth={auth}
        open={assetsOpen}
        onClose={() => updateAssetsOpen(false)}
        canUseInComposer={!composerAssetHint}
        composerHint={composerAssetHint}
        onUseInComposer={addAssetToComposer}
        onSendToAgent={sendAssetToAgent}
        onAssetDeleted={handleAssetDeleted}
      />
      <button
        className={`asset-library-backdrop ${assetsOpen ? 'open' : ''}`}
        type="button"
        aria-label="收起资产库"
        aria-hidden={!assetsOpen}
        tabIndex={assetsOpen ? 0 : -1}
        onClick={() => updateAssetsOpen(false)}
      />
      <div className="workspace-main-area">
        <main className="single-workspace">
          <p className="sr-only" aria-live="polite">{apiStatus}</p>
          <section className="single-clip-stage">
            <div className="single-clip-title">
              <div className="single-clip-title-row">
                <h1>你好，想创作什么？</h1>
                <button className="single-new-project-button" onClick={resetWorkspace} title="新建项目" type="button">
                  <Plus size={17} />
                  <span>新建项目</span>
                </button>
              </div>
              <p>选择任务类型并描述你的创意，提交后即可跟踪排队、预览与下载。</p>
            </div>

            <div className="single-task-tabs" role="tablist" aria-label="选择任务类型">
              {taskTypeOptions.map((option) => (
                <button
                  aria-selected={taskType === option.value}
                  className={`single-task-tab ${taskType === option.value ? 'active' : ''}`}
                  disabled={runLocked || !isTaskAvailable(option.value, modelSettings.availability)}
                  key={option.value}
                  onClick={() => applyTaskType(option.value)}
                  role="tab"
                  type="button"
                >
                  {option.label}{!isTaskAvailable(option.value, modelSettings.availability) ? ' · 已下架' : ''}
                </button>
              ))}
            </div>

            <div
              className={`single-composer ${assetDropActive ? 'asset-drop-active' : ''}`}
              onDragOver={handleComposerDragOver}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) setAssetDropActive(false);
              }}
              onDrop={handleComposerDrop}
            >
              <div className="single-composer-main">
                {showPromptField ? (
                  <ReferenceMentionTextarea
                    ariaLabel={`${taskOption.label}提示词`}
                    value={idea}
                    onChange={setIdea}
                    images={isMultimodal ? imageRefs : []}
                    mentionEnabled={isMultimodal}
                    placeholder={PROMPT_PLACEHOLDERS[taskType] || ''}
                    disabled={runLocked}
                  />
                ) : (
                  <p className="single-composer-note">
                    {isUpscale
                      ? '上传一张图片并选择目标分辨率即可放大，无需填写提示词（4k / 8k 需要官方 VIP 账号）。'
                      : '已启用逐段转场模式：请在下方为每段转场填写提示词与时长。'}
                  </p>
                )}
              </div>

              {references.length > 0 ? (
                <div className="single-reference-list" aria-label="已添加的参考素材">
                  {references.map((item) => {
                    const imageOrder = item.mediaKind === 'image'
                      ? imageRefs.findIndex((image) => image.id === item.id)
                      : -1;
                    const orderBadge = item.mediaKind === 'image' && taskType === 'frames2video'
                      ? (imageOrder === 0 ? '首帧' : '尾帧')
                      : item.mediaKind === 'image' && isMultiframe
                        ? `图 ${imageOrder + 1}`
                        : '';
                    const canReorder = item.mediaKind === 'image'
                      && (taskType === 'frames2video' || isMultiframe)
                      && imageRefs.length > 1;
                    return (
                      <div className={`single-reference-item media-${item.mediaKind}`} key={item.id}>
                        {orderBadge ? (
                          <span className="single-reference-order">{orderBadge}</span>
                        ) : null}
                        {item.mediaKind === 'image' ? (
                          <img src={item.url} alt={item.name} />
                        ) : item.mediaKind === 'video' ? (
                          <video muted playsInline preload="metadata" src={item.url} />
                        ) : (
                          <span className="single-reference-icon"><Music size={18} /></span>
                        )}
                        {isMultimodal && item.mediaKind === 'image' ? (
                          <input
                            aria-label={`${item.name}的名称`}
                            type="text"
                            value={item.roleName}
                            onChange={(event) => updateReferenceRole(item.id, event.target.value)}
                            placeholder="名称"
                            disabled={runLocked}
                            maxLength={24}
                          />
                        ) : (
                          <em className="single-reference-name" title={item.name}>{item.name}</em>
                        )}
                        {canReorder ? (
                          <span className="single-reference-move">
                            <button
                              aria-label={`将${item.name}前移`}
                              disabled={runLocked}
                              onClick={() => moveReference(item.id, -1)}
                              type="button"
                            >
                              <ChevronLeft size={13} />
                            </button>
                            <button
                              aria-label={`将${item.name}后移`}
                              disabled={runLocked}
                              onClick={() => moveReference(item.id, 1)}
                              type="button"
                            >
                              <ChevronRight size={13} />
                            </button>
                          </span>
                        ) : null}
                        <button
                          aria-label={`移除${item.name}`}
                          className="single-reference-remove"
                          onClick={() => removeReference(item.id)}
                          disabled={runLocked}
                          title="移除参考素材"
                          type="button"
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                    );
                  })}
                </div>
              ) : null}

              {customSizeActive ? (
                <div className="single-custom-size-row">
                  <label>
                    <span>宽</span>
                    <input
                      aria-label="自定义宽度（像素）"
                      disabled={runLocked}
                      max={activeSizeLimits?.maxSide}
                      min={activeSizeLimits?.minSide}
                      onChange={(event) => setCustomWidth(event.target.value)}
                      placeholder="宽度"
                      type="number"
                      value={customWidth}
                    />
                  </label>
                  <i aria-hidden="true">×</i>
                  <label>
                    <span>高</span>
                    <input
                      aria-label="自定义高度（像素）"
                      disabled={runLocked}
                      max={activeSizeLimits?.maxSide}
                      min={activeSizeLimits?.minSide}
                      onChange={(event) => setCustomHeight(event.target.value)}
                      placeholder="高度"
                      type="number"
                      value={customHeight}
                    />
                  </label>
                  {activeSizeLimits ? (
                    <small>
                      {resolution} 分辨率宽高需在 {activeSizeLimits.minSide}-{activeSizeLimits.maxSide} 像素之间，
                      总像素不超过 {formatNumber(activeSizeLimits.maxPixels)}；自定义宽高与画幅互斥。
                    </small>
                  ) : null}
                </div>
              ) : null}

              {isMultiframe && imageRefs.length >= 2 ? (
                <div className="single-transition-editor" aria-label="逐段转场设置">
                  {effectiveTransitions.map((transition, index) => (
                    <div className="single-transition-row" key={`transition-${index}`}>
                      <span className="single-transition-label">转场 {index + 1}</span>
                      {usePerSegmentPrompts ? (
                        <input
                          aria-label={`转场 ${index + 1} 提示词`}
                          disabled={runLocked}
                          maxLength={2000}
                          onChange={(event) => updateTransition(index, { prompt: event.target.value })}
                          placeholder={`描述图 ${index + 1} 到图 ${index + 2} 的变化`}
                          type="text"
                          value={transition.prompt}
                        />
                      ) : (
                        <em className="single-transition-note">两张图片时请在上方提示词中描述转场内容</em>
                      )}
                      <label className="single-transition-duration">
                        <input
                          aria-label={`转场 ${index + 1} 时长（秒）`}
                          disabled={runLocked}
                          max={multiframeSegmentDurationRange[1]}
                          min={multiframeSegmentDurationRange[0]}
                          onChange={(event) => updateTransition(index, { duration: event.target.value })}
                          step={0.5}
                          type="number"
                          value={transition.duration}
                        />
                        <span>秒</span>
                      </label>
                    </div>
                  ))}
                  <small className="single-transition-hint">
                    共 {imageRefs.length} 张图片 · {effectiveTransitions.length} 段转场 ·
                    每段 {multiframeSegmentDurationRange[0]}-{multiframeSegmentDurationRange[1]} 秒，总时长不少于 2 秒
                  </small>
                </div>
              ) : null}

              <div className="single-composer-toolbar">
                <div className="single-toolbar-options">
                  {referenceLimits.image[1] > 0 ? (
                    <label
                      className={`single-toolbar-control single-reference-trigger ${runLocked ? 'is-disabled' : ''}`}
                      title="添加参考图片"
                    >
                      <input
                        accept={REFERENCE_MEDIA_ACCEPT.image}
                        disabled={runLocked}
                        multiple={referenceLimits.image[1] > 1}
                        onChange={(event) => handleReferenceUpload(event, 'image')}
                        type="file"
                      />
                      <ImagePlus className="single-dropdown-trigger-icon" size={15} />
                      <span>图片</span>
                      <strong>
                        {imageRefs.length > 0
                          ? `${imageRefs.length}/${referenceLimits.image[1]}`
                          : '添加'}
                      </strong>
                    </label>
                  ) : null}
                  {referenceLimits.video > 0 ? (
                    <label
                      className={`single-toolbar-control single-reference-trigger ${runLocked ? 'is-disabled' : ''}`}
                      title="添加参考视频"
                    >
                      <input
                        accept={REFERENCE_MEDIA_ACCEPT.video}
                        disabled={runLocked}
                        multiple={referenceLimits.video > 1}
                        onChange={(event) => handleReferenceUpload(event, 'video')}
                        type="file"
                      />
                      <Film className="single-dropdown-trigger-icon" size={15} />
                      <span>视频</span>
                      <strong>
                        {videoRefs.length > 0
                          ? `${videoRefs.length}/${referenceLimits.video}`
                          : '添加'}
                      </strong>
                    </label>
                  ) : null}
                  {referenceLimits.audio > 0 ? (
                    <label
                      className={`single-toolbar-control single-reference-trigger ${runLocked ? 'is-disabled' : ''}`}
                      title="添加参考音频"
                    >
                      <input
                        accept={REFERENCE_MEDIA_ACCEPT.audio}
                        disabled={runLocked}
                        multiple={referenceLimits.audio > 1}
                        onChange={(event) => handleReferenceUpload(event, 'audio')}
                        type="file"
                      />
                      <Music className="single-dropdown-trigger-icon" size={15} />
                      <span>音频</span>
                      <strong>
                        {audioRefs.length > 0
                          ? `${audioRefs.length}/${referenceLimits.audio}`
                          : '添加'}
                      </strong>
                    </label>
                  ) : null}
                  {taskModelValues.length > 0 ? (
                    <SingleDropdownControl
                      icon={Zap}
                      label="模型"
                      value={jimengModel}
                      onChange={applyModel}
                      disabled={runLocked}
                      type="model"
                      options={taskModelValues.map((value) => ({
                        value,
                        label: modelDisplayName(taskType, value),
                        disabled: !isModelAvailable(taskType, value, modelSettings.availability),
                        meta: !isModelAvailable(taskType, value, modelSettings.availability) ? '已下架' : mediaKind === 'image'
                          ? getTaskResolutions(taskType, value).join(' / ')
                          : `${activeVideoPrices[value] ?? '—'}积分 / 5秒`,
                      }))}
                    />
                  ) : null}
                  {showRatioControl ? (
                    <SingleDropdownControl
                      icon={GalleryVerticalEnd}
                      label="画幅"
                      value={ratio}
                      onChange={setRatio}
                      disabled={runLocked}
                      type="ratio"
                      options={allowedRatios.map((option) => ({
                        value: option,
                        label: option,
                      }))}
                    />
                  ) : null}
                  {allowedResolutions.length > 0 ? (
                    <SingleDropdownControl
                      icon={Sparkles}
                      label="分辨率"
                      value={resolution}
                      onChange={setResolution}
                      disabled={runLocked}
                      type="resolution"
                      options={allowedResolutions.map((value) => ({
                        value,
                        label: value,
                        meta: isImageGen
                          ? `${(activeImagePrices[jimengModel] || {})[value] ?? '—'}积分 / 张`
                          : isUpscale
                            ? `${activeUpscalePrices[value] ?? '—'}积分 / 次`
                            : (activeResolutionMultipliers[value] || 1) > 1
                              ? `积分 ×${activeResolutionMultipliers[value]}`
                              : '标准计费',
                      }))}
                    />
                  ) : null}
                  {durationRange ? (
                    <SingleDurationSliderControl
                      value={duration}
                      onChange={setDuration}
                      disabled={runLocked}
                      min={durationRange[0]}
                      max={durationRange[1]}
                      creditCost={estimatedCreditCost}
                    />
                  ) : null}
                  {isImageGen ? (
                    <SingleDropdownControl
                      icon={Layers}
                      label="张数"
                      value={generateNum}
                      onChange={(value) => setGenerateNum(Number(value))}
                      disabled={runLocked}
                      type="count"
                      options={Array.from({ length: generateNumRange[1] }, (_, index) => ({
                        value: index + 1,
                        label: `${index + 1} 张`,
                      }))}
                    />
                  ) : null}
                  {isImageGen ? (
                    <button
                      className={`single-toolbar-control single-size-toggle ${useCustomSize ? 'is-active' : ''}`}
                      disabled={runLocked}
                      onClick={() => setUseCustomSize((current) => !current)}
                      title="自定义宽高（与画幅互斥）"
                      type="button"
                    >
                      <Ruler className="single-dropdown-trigger-icon" size={15} />
                      <span>尺寸</span>
                      <strong>{useCustomSize ? '自定义' : '按画幅'}</strong>
                    </button>
                  ) : null}
                </div>

                <button
                  aria-label={submitLabel}
                  className={`single-submit-button ${!hasEnoughCredits && !isSubmitting ? 'is-warning' : ''}`}
                  disabled={runLocked || submissionPaused || Boolean(draftError) || Boolean(availabilityError)}
                  onClick={handlePrimaryAction}
                  title={
                    submissionPaused
                      ? '任务提交功能暂时关闭'
                      : availabilityError
                        ? availabilityError
                      : draftError
                        ? draftError
                        : hasEnoughCredits
                          ? `提交${taskOption.label}任务`
                          : '积分不足，前往积分中心'
                  }
                  type="button"
                >
                  <span className="single-submit-cost">{estimatedCreditCost} 积分</span>
                  <strong>{submitLabel}</strong>
                  <span className="single-submit-icon" aria-hidden="true">
                    {isSubmitting ? <Loader2 className="spin" size={16} /> : <ArrowUp size={16} />}
                  </span>
                </button>
              </div>
            </div>

            {apiError ? (
              <div className="api-error single-api-message" role="alert">
                <AlertTriangle size={15} />
                <span>{formatUserError(apiError)}</span>
              </div>
            ) : null}
            {availabilityError ? (
              <div className="api-error single-api-message" role="status"><AlertTriangle size={15} /><span>{availabilityError}</span></div>
            ) : null}
            {billingError ? (
              <div className="api-error single-api-message" role="alert">
                <AlertTriangle size={15} />
                <span>{formatUserError(billingError)}</span>
              </div>
            ) : null}
          </section>

          {showInspiration ? (
            <section className="single-inspiration">
              <div className="single-section-heading">
                <div>
                  <span>灵感</span>
                  <strong>试试这些镜头</strong>
                </div>
              </div>
              <div className="single-inspiration-grid">
                {PROMPT_TEMPLATES.map((template) => (
                  <button
                    className="single-inspiration-card"
                    disabled={runLocked}
                    key={template.id}
                    onClick={() => applyInspiration(template)}
                    type="button"
                  >
                    <small>{template.hint}</small>
                    <strong>{template.title}</strong>
                    <p>{template.summary}</p>
                  </button>
                ))}
              </div>
            </section>
          ) : null}

          {activeRunId && runStatus !== 'idle' ? (
            <section className="single-result-panel" aria-live="polite" ref={resultPanelRef}>
              <div className="single-section-heading">
                <div>
                  <span>当前任务 · {activeTaskOption.label}</span>
                  <strong>{activeProject?.idea || idea || activeTaskOption.label}</strong>
                </div>
                <em className={`single-run-status ${runStatus}`}>{runStatusLabels[runStatus] || runStatus}</em>
              </div>
              <div className="single-result-grid">
                {activeMediaKind === 'image' ? (
                  <div className="single-image-results">
                    {activeMediaUrls.length > 0 ? (
                      activeMediaUrls.map((url, index) => (
                        <figure className="single-image-result" key={`${url}-${index}`}>
                          <img src={url} alt={`生成结果 ${index + 1}`} loading="lazy" />
                          <button
                            onClick={() => window.open(url, '_blank')}
                            title="在新窗口打开并下载"
                            type="button"
                          >
                            <Download size={14} />
                            下载
                          </button>
                        </figure>
                      ))
                    ) : (
                      <div className="single-result-placeholder">
                        {isGenerating ? <Loader2 className="spin" size={28} /> : <ImagePlus size={28} />}
                        <span>{runStatus === 'failed' ? '生成未完成' : '正在生成图片'}</span>
                      </div>
                    )}
                  </div>
                ) : (
                  <div
                    className="single-result-preview"
                    style={resultPreviewStyle(activeProject?.ratio || ratio)}
                  >
                    {finalVideoUrl ? (
                      <>
                        <video src={finalVideoUrl} controls playsInline />
                        <button className="single-download-button" onClick={() => window.open(finalVideoUrl, '_blank')} type="button">
                          <Download size={16} />
                          下载 MP4
                        </button>
                      </>
                    ) : (
                      <div className="single-result-placeholder">
                        {isGenerating ? <Loader2 className="spin" size={28} /> : <Film size={28} />}
                        <span>{runStatus === 'failed' ? '生成未完成' : '正在生成片段'}</span>
                      </div>
                    )}
                  </div>
                )}
                <div className="single-result-status">
                  <div className="single-result-meta">
                    <span>{activeTaskOption.label}</span>
                    <span>{modelDisplayName(activeTaskType, activeProject ? activeProject.jimengModel : jimengModel)}</span>
                    {(activeProject?.resolution || resolution) ? (
                      <span>{activeProject?.resolution || resolution}</span>
                    ) : null}
                    {(activeProject ? activeProject.ratio : (showRatioControl ? ratio : '')) ? (
                      <span>{activeProject ? activeProject.ratio : ratio}</span>
                    ) : null}
                    {activeMediaKind === 'video' ? (
                      <span>{formatProjectDuration(activeProject?.duration || duration)}</span>
                    ) : (
                      <span>{Number(activeProject?.generateNum || (isImageGen ? generateNum : 1))} 张</span>
                    )}
                    <span>{progress}%</span>
                  </div>
                  <div className={`progress-track ${isGenerating ? 'is-active' : ''}`}>
                    <span style={{ width: `${progress}%` }} />
                  </div>
                  <p className="single-stage-copy">{apiStatus}</p>
                  {runStatus === 'queued' && activeRunId ? (
                    <button className="single-cancel-button" onClick={cancelQueuedRun} type="button">
                      <X size={15} />
                      取消生成
                    </button>
                  ) : null}
                  <div className="result-queue-stack">
                    <LiveQueueStatus queue={queueInfo} />
                    <LiveQueueStatus queue={officialQueueInfo} />
                    <LiveQueueStatus queue={upstreamOfficialQueueInfo} />
                  </div>
                  {runStatus === 'failed' && activeFailureReason ? (
                    <div className="scene-failure-notice" role="alert">
                      <AlertTriangle size={15} />
                      <div>
                        <strong>失败原因</strong>
                        <span>{formatGenerationError(activeFailureReason, Boolean(activeProject?.creditRefundedAt))}</span>
                      </div>
                    </div>
                  ) : null}
                  {activeProject?.creditRefundedAt && Number(activeProject.creditRefund) > 0 ? (
                    <div className="scene-refund-notice" role="status">
                      <BadgeCheck size={15} />
                      <span>已自动退回 <strong>{formatNumber(activeProject.creditRefund)} 积分</strong></span>
                    </div>
                  ) : null}
                </div>
              </div>
            </section>
          ) : null}

          <WorkspaceHistory
            projects={singleProjects}
            loading={historyLoading}
            error={historyError}
            token={auth?.token}
            activeRunId={activeRunId}
            openProject={openProject}
            restoreProjectForEditing={restoreProjectForEditing}
            restoringProjectId={restoringProjectId}
            deleteProject={deleteProject}
            deletingProjectId={deletingProjectId}
            confirmDeleteId={confirmDeleteId}
            requestDeleteConfirmation={requestDeleteConfirmation}
            onOpenConversation={openConversationFromHistory}
            pageSize={HISTORY_PAGE_SIZE}
          />
        </main>
      </div>
      <button
        className={`studio-agent-backdrop ${agentOpen ? 'open' : ''}`}
        type="button"
        aria-label="收起 AI 导演"
        aria-hidden={!agentOpen}
        tabIndex={agentOpen ? 0 : -1}
        onClick={() => updateAgentOpen(false)}
      />
      {agentMounted ? (
        <Suspense fallback={<aside className={`studio-agent-panel ${agentOpen ? 'open' : ''}`} aria-busy="true" />}>
          <StudioAgentSidebar
            auth={auth}
            open={agentOpen}
            onClose={() => updateAgentOpen(false)}
            canFillPrompt={!runLocked}
            onFillPrompt={fillPromptFromAgent}
            onOpenRun={openRunFromAgent}
            requestedConversation={agentConversationRequest}
            pendingAssets={agentAssetQueue}
            onPendingAssetsTaken={() => setAgentAssetQueue([])}
            onOpenShot={openShotFromAgent}
            onCreditsChanged={() => refreshBilling().catch(() => {})}
          />
        </Suspense>
      ) : null}
      </div>

      <button
        aria-label="遇到问题？联系开发者"
        className="workspace-support-fab"
        onClick={() => {
          setSupportCopyStatus('');
          setSupportDialogOpen(true);
        }}
        type="button"
      >
        <CircleHelp size={20} />
      </button>

      {supportDialogOpen ? (
        <div
          className="workspace-support-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) setSupportDialogOpen(false);
          }}
        >
          <section
            aria-labelledby="workspace-support-title"
            aria-modal="true"
            className="workspace-support-dialog"
            role="dialog"
          >
            <header>
              <span><CircleHelp size={21} /></span>
              <div>
                <small>技术支持</small>
                <h2 id="workspace-support-title">遇到问题？联系开发者</h2>
              </div>
              <button aria-label="关闭技术支持窗口" onClick={() => setSupportDialogOpen(false)} type="button">
                <X size={18} />
              </button>
            </header>
            <p>添加 Dreamina Studio 技术服务群，反馈创作、任务或账号问题。</p>
            <div className="workspace-support-group">
              <span>技术服务群</span>
              <strong>466685111</strong>
              <button onClick={copySupportGroupNumber} type="button">
                {supportCopyStatus === 'copied' ? <Check size={16} /> : <Copy size={16} />}
                {supportCopyStatus === 'copied' ? '已复制' : '复制群号'}
              </button>
            </div>
            {supportCopyStatus === 'failed' ? (
              <p className="workspace-support-copy-error" role="alert">自动复制失败，请手动选择群号复制。</p>
            ) : null}
          </section>
        </div>
      ) : null}
    </div>
  );
}


export default Workspace;
