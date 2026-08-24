import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowUp,
  BadgeCheck,
  Check,
  ChevronDown,
  CircleHelp,
  Clock3,
  Coins,
  Copy,
  Download,
  Film,
  GalleryVerticalEnd,
  ImagePlus,
  Loader2,
  LogOut,
  PencilLine,
  Plus,
  Shield,
  Sparkles,
  Trash2,
  Workflow,
  X,
  Zap,
} from 'lucide-react';
import { calculateCreditCost, getJimengModelOption, jimengModelOptions, ratioOptions } from '../config/creation';
import { formatNumber } from '../utils/formatters';
import { API_BASE_URL, apiBlobRequest, apiRequest, apiRequestPolicies } from '../utils/api';
import { AGENT_POLL_FALLBACK_INTERVAL, AGENT_POLL_INTERVAL, SUBMISSION_PAUSED_MESSAGE, activeRunStatuses, agentStageLabels, runStatusLabels } from '../utils/appConstants';
import { createSubmissionIdempotencyKey, formatProjectDuration, formatProjectTime, formatQueueEta, formatQueueNumber, isOfficialQueueInfo } from '../utils/queueFormat';
import NotificationCenter from '../components/NotificationCenter';
import ReferenceMentionTextarea from '../components/ReferenceMentionTextarea';
import BrandLogo from '../components/BrandLogo';

const REFERENCE_IMAGE_ACCEPT = 'image/jpeg,image/png,image/webp,.jpg,.jpeg,.jpe,.jfif,.png,.webp';
const REFERENCE_IMAGE_MIME_TYPES = new Set(['image/jpeg', 'image/jpg', 'image/pjpeg', 'image/png', 'image/x-png', 'image/webp']);
const REFERENCE_IMAGE_EXTENSION_PATTERN = /\.(?:jpe?g|jpe|jfif|png|webp)$/i;

function isSupportedReferenceImage(file) {
  const declaredType = String(file?.type || '').toLowerCase();
  return REFERENCE_IMAGE_MIME_TYPES.has(declaredType)
    || REFERENCE_IMAGE_EXTENSION_PATTERN.test(String(file?.name || ''));
}

function formatGenerationError(error, refunded = false) {
  const message = String(error || '').trim();
  const normalized = message.toLowerCase();
  if (normalized.includes('post-tns check did not pass') || message.includes('内容安全后检未通过')) {
    return refunded
      ? '即梦内容安全后检未通过，本次未交付内容的积分已自动退回。'
      : '即梦内容安全后检未通过，系统正在自动安全重试。';
  }
  if (message.includes('即梦 CLI 命令失败：未知错误')) {
    return '即梦官方状态查询异常，CLI 未返回详细错误。';
  }
  const reason = message.match(/"fail_reason"\s*:\s*"([^"]+)"/i)?.[1];
  return reason ? `即梦生成失败：${reason}` : message;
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

function WorkspaceAccountMenu({ auth, onShowIntro, onShowAdmin, onLogout }) {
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
        <span className="workspace-account-avatar">{initial}</span>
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

function HistoryPreviewVideo({ src }) {
  // 记录加载失败的地址；src 更新（如重新签名）后自动重试。
  const [failedSrc, setFailedSrc] = useState('');

  if (failedSrc === src) {
    return <span className="single-history-placeholder"><Film size={26} /></span>;
  }

  return (
    <video
      muted
      playsInline
      preload="metadata"
      src={src}
      onError={() => setFailedSrc(src)}
      onLoadedMetadata={(event) => {
        // preload=metadata 时部分浏览器不解码首帧，缩略图会是纯黑；
        // 主动 seek 一小段，强制浏览器绘制第一帧。
        const media = event.currentTarget;
        if (media.currentTime === 0) media.currentTime = 0.1;
      }}
    />
  );
}

function LiveQueueStatus({ queue }) {
  if (!queue) return null;

  const isUpstreamOfficialQueue = queue.source === 'jimeng_cli_upstream'
    || queue.phase === 'jimeng_official_upstream';
  const isOfficialQueue = isOfficialQueueInfo(queue);
  const hasPosition = Number.isInteger(queue.position) && queue.position > 0;
  const hasStudioUserCount = !isOfficialQueue && Number.isInteger(queue.usersAhead) && queue.usersAhead >= 0;
  const hasEta = Number.isFinite(queue.estimatedWaitSeconds) && queue.estimatedWaitSeconds >= 0;
  const phaseLabel = isUpstreamOfficialQueue
    ? '前序任务 · 即梦官方排队'
    : isOfficialQueue
    ? '即梦官方排队'
    : '站内视频调度';
  const statusLabel = isUpstreamOfficialQueue
    ? '等待前序任务'
    : isOfficialQueue
    ? queue.status === 'processing' ? '官方生成中' : '官方排队中'
    : queue.status === 'processing'
      ? '正在处理'
      : queue.status === 'retrying'
        ? '等待重试'
        : '等待调度';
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
              : queue.status === 'processing' ? '正在处理' : '等待重试'}
          </strong>
        )}
        <em>
          <Clock3 size={14} />
          {hasEta
            ? isUpstreamOfficialQueue
              ? `当前账号预计 ${formatQueueEta(queue.estimatedWaitSeconds)}`
              : `预计 ${formatQueueEta(queue.estimatedWaitSeconds)}`
            : isOfficialQueue
              ? isUpstreamOfficialQueue ? '等待前序任务释放账号' : '官方任务已受理'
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
        {runPending > 0 ? <span>本任务等待调度</span> : null}
        {queue.runActive > 0 ? <span>视频生成中</span> : null}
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
    requestAnimationFrame(() => optionRefs.current[index]?.focus());
  }

  function selectOption(option) {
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
      className={`single-toolbar-control single-dropdown-control ${isOpen ? 'is-open' : ''}`}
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
        <div
          aria-label={`选择${label}`}
          className={`single-dropdown-menu ${type} align-${align}`}
          id={menuId}
          onKeyDown={handleMenuKeyDown}
          role="listbox"
        >
          <div className="single-dropdown-option-list">
            {options.map((option, index) => {
              const isSelected = option.value === value;
              return (
                <button
                  aria-selected={isSelected}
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

function SingleDurationSliderControl({ creditCost, disabled, onChange, value }) {
  const [isOpen, setIsOpen] = useState(false);
  const controlRef = useRef(null);
  const triggerRef = useRef(null);
  const sliderRef = useRef(null);
  const panelId = useId();
  const progress = ((value - 5) / 10) * 100;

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
    requestAnimationFrame(() => sliderRef.current?.focus());
  }

  function handleTriggerKeyDown(event) {
    if (!['Enter', ' ', 'ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    if (isOpen && event.key !== 'ArrowDown') setIsOpen(false);
    else openSlider();
  }

  function handleSliderKeyDown(event) {
    const keyValues = {
      ArrowDown: Math.max(value - 1, 5),
      ArrowLeft: Math.max(value - 1, 5),
      ArrowRight: Math.min(value + 1, 15),
      ArrowUp: Math.min(value + 1, 15),
      End: 15,
      Home: 5,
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
            max="15"
            min="5"
            onChange={(event) => onChange(Number(event.target.value))}
            onKeyDown={handleSliderKeyDown}
            ref={sliderRef}
            step="1"
            style={{ '--duration-progress': `${progress}%` }}
            type="range"
            value={value}
          />
          <div className="single-duration-slider-bounds" aria-hidden="true">
            <span>5 秒</span>
            <span>15 秒</span>
          </div>
        </div>
      ) : null}
    </div>
  );
}


function Workspace({ auth, onShowIntro, onShowAdmin, onShowCredits, onLogout }) {
  const timers = useRef([]);
  const pollFailureRef = useRef({ runId: '', attempts: 0 });
  const activeRunIdRef = useRef('');
  const sseHealthyRef = useRef(false);
  const pollAgentRunRef = useRef(null);
  const imageUrls = useRef(new Set());
  const restoreDraftRequestRef = useRef(0);
  const submissionAttemptRef = useRef({ signature: '', key: '' });
  const [idea, setIdea] = useState('');
  const [duration, setDuration] = useState(5);
  const [ratio, setRatio] = useState('16:9');
  const [jimengModel, setJimengModel] = useState('seedance2.0fast');
  const [images, setImages] = useState([]);
  const [isGenerating, setIsGenerating] = useState(false);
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
  const [submissionControl, setSubmissionControl] = useState(null);
  const [restoringProjectId, setRestoringProjectId] = useState('');
  const [supportDialogOpen, setSupportDialogOpen] = useState(false);
  const [supportCopyStatus, setSupportCopyStatus] = useState('');

  const estimatedCreditCost = useMemo(
    () => calculateCreditCost(jimengModel, [duration]),
    [jimengModel, duration],
  );

  const runLocked = isGenerating;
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
  const submitLabel = isGenerating
    ? '生成中'
    : submissionPaused
      ? '已暂停'
      : hasEnoughCredits
        ? '生成'
        : '积分不足';
  const showInspiration = !historyLoading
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

    apiRequest('/agent/runs?limit=100', {
      authToken: auth?.token,
      requestPolicy: apiRequestPolicies.agentRunStatus,
    })
      .then((runs) => {
        if (!isMounted) return;
        const nextProjects = Array.isArray(runs)
          ? runs.filter((run) => run.creationMode === 'single')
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

  async function refreshBilling() {
    const nextBilling = await apiRequest('/billing/me', { authToken: auth?.token });
    setBilling(nextBilling);
    setBillingError('');
    return nextBilling;
  }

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
      setApiError(`${latestRun.error || '任务未能完成，请稍后重试。'}${refundNotice}`);
    } else {
      setApiError('');
    }

    return ['completed', 'failed'].includes(latestRun.status);
  }

  async function pollAgentRun(runId) {
    activeRunIdRef.current = runId;
    try {
      const latestRun = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}`, {
        authToken: auth?.token,
        requestPolicy: apiRequestPolicies.agentRunStatus,
      });
      pollFailureRef.current = { runId, attempts: 0 };
      const isFinished = syncAgentRun(latestRun);

      if (isFinished) {
        clearTaskTimers();
        setIsGenerating(false);
        if (['completed', 'failed'].includes(latestRun.status)) {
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
      if (payload.id === activeRunIdRef.current) {
        timers.current.forEach((timer) => clearTimeout(timer));
        timers.current = [];
        pollAgentRunRef.current?.(payload.id);
        return;
      }
      if (['completed', 'failed'].includes(payload.status)) {
        setProjects((current) => [
          payload,
          ...current.filter((project) => project.id !== payload.id),
        ].sort((left, right) => Number(right.updatedAt || 0) - Number(left.updatedAt || 0)));
      }
    }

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
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (activeController) activeController.abort();
    };
  }, [auth?.token]);

  async function loadProjectReferences(project) {
    const references = (project.imageIds || [])
      .map((uploadId, index) => ({ uploadId, index }))
      .filter(({ uploadId }) => Boolean(uploadId));
    const results = await Promise.allSettled(
      references.map(async ({ uploadId, index }) => {
        const blob = await apiBlobRequest(`/agent/uploads/${encodeURIComponent(uploadId)}`, {
          authToken: auth?.token,
        });
        const url = URL.createObjectURL(blob);
        return {
          id: `history-${project.id}-${uploadId}-${index}`,
          name: project.imageNames?.[index] || `参考图 ${index + 1}`,
          roleName: project.imageRoles?.[index] || '',
          url,
          file: null,
          uploadId,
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

  async function restoreProjectForEditing(project) {
    const requestId = restoreDraftRequestRef.current + 1;
    restoreDraftRequestRef.current = requestId;
    setRestoringProjectId(project.id);
    setApiError('');

    try {
      const restoredImages = await loadProjectReferences(project);
      if (restoreDraftRequestRef.current !== requestId) {
        restoredImages.forEach((image) => URL.revokeObjectURL(image.url));
        return;
      }

      clearTaskTimers();
      images.forEach((image) => {
        URL.revokeObjectURL(image.url);
        imageUrls.current.delete(image.url);
      });
      restoredImages.forEach((image) => imageUrls.current.add(image.url));
      submissionAttemptRef.current = { signature: '', key: '' };

      setIdea(project.idea || '');
      setDuration(project.duration || 5);
      setRatio(project.ratio || '16:9');
      setJimengModel(project.jimengModel || 'seedance2.0fast');
      setImages(restoredImages);
      setActiveRunId('');
      setIsGenerating(false);
      setProgress(0);
      setFinalVideoUrl('');
      setRunStatus('idle');
      setQueueInfo(null);
      setOfficialQueueInfo(null);
      setUpstreamOfficialQueueInfo(null);
      setApiStatus('已从历史任务恢复为可编辑草稿');
      requestAnimationFrame(() => window.scrollTo({ top: 0, behavior: 'smooth' }));
    } catch (error) {
      if (restoreDraftRequestRef.current === requestId) {
        setApiError(`无法恢复历史任务的参考图：${error.message}`);
      }
    } finally {
      if (restoreDraftRequestRef.current === requestId) setRestoringProjectId('');
    }
  }

  function openProject(project) {
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    images.forEach((image) => {
      URL.revokeObjectURL(image.url);
      imageUrls.current.delete(image.url);
    });
    setImages([]);
    setIdea(project.idea || '');
    setDuration(project.duration || 5);
    setRatio(project.ratio || '16:9');
    setJimengModel(project.jimengModel || 'seedance2.0fast');
    setActiveRunId(project.id);
    setApiError('');
    setFinalVideoUrl('');

    const finished = syncAgentRun(project);
    const shouldPoll = activeRunStatuses.has(project.status);
    setIsGenerating(shouldPoll);
    if (shouldPoll && !finished) {
      timers.current = [setTimeout(() => pollAgentRun(project.id), 400)];
    }
  }

  function handleImageUpload(event) {
    const files = Array.from(event.target.files || []);
    const supportedFiles = files.filter(isSupportedReferenceImage);
    const unsupportedCount = files.length - supportedFiles.length;
    if (unsupportedCount > 0) {
      setApiError(`已忽略 ${unsupportedCount} 个不支持的文件，仅支持 JPG、PNG 或 WebP 图片。`);
    } else if (files.length > 0) {
      setApiError('');
    }
    const nextImages = supportedFiles.slice(0, 6).map((file) => ({
      id: `${file.name}-${file.lastModified}`,
      name: file.name,
      roleName: '',
      url: URL.createObjectURL(file),
      file,
      uploadId: '',
    }));

    nextImages.forEach((image) => imageUrls.current.add(image.url));

    setImages((current) => {
      const allImages = [...current, ...nextImages];
      const visibleImages = allImages.slice(0, 6);
      allImages.slice(6).forEach((image) => {
        URL.revokeObjectURL(image.url);
        imageUrls.current.delete(image.url);
      });
      return visibleImages;
    });

    event.target.value = '';
  }

  function updateImageRole(imageId, roleName) {
    setImages((current) => current.map((image) => (
      image.id === imageId ? { ...image, roleName } : image
    )));
  }

  function removeReferenceImage(imageId) {
    setImages((current) => {
      const imageToRemove = current.find((image) => image.id === imageId);
      if (imageToRemove) {
        URL.revokeObjectURL(imageToRemove.url);
        imageUrls.current.delete(imageToRemove.url);
      }
      return current.filter((image) => image.id !== imageId);
    });
  }

  async function handleSubmit() {
    if (runLocked || !idea.trim()) return;
    if (submissionPaused) {
      setApiError(submissionControl?.message || SUBMISSION_PAUSED_MESSAGE);
      return;
    }
    if (!hasEnoughCredits) {
      setApiError(`积分不足，本次预计需要 ${estimatedCreditCost} 积分，当前余额 ${creditBalance} 积分。`);
      return;
    }
    const missingRoleImage = images.find((image) => !image.roleName.trim());
    if (missingRoleImage) {
      setApiError('请为每张参考图片填写名称。');
      return;
    }
    const normalizedReferenceNames = images.map((image) => image.roleName.trim().toLocaleLowerCase());
    if (new Set(normalizedReferenceNames).size !== normalizedReferenceNames.length) {
      setApiError('参考图名称不可重复。');
      return;
    }

    clearTaskTimers();

    setIsGenerating(true);
    setProgress(6);
    setRunStatus('queued');
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiError('');
    setFinalVideoUrl('');

    try {
      const uploadedImages = await Promise.all(images.map(async (image) => {
        if (image.uploadId) return image;
        const formData = new FormData();
        formData.append('image', image.file, image.name);
        const uploaded = await apiRequest('/agent/uploads', {
          method: 'POST',
          authToken: auth?.token,
          body: formData,
          requestPolicy: {
            ...apiRequestPolicies.uploadAgentReference,
            requestLabel: `上传参考图「${image.name}」`,
          },
        });
        return { ...image, uploadId: uploaded.id };
      }));
      setImages(uploadedImages);

      const submissionSignature = JSON.stringify({
        idea: idea.trim(),
        duration,
        ratio,
        jimengModel,
        imageIds: uploadedImages.map((image) => image.uploadId),
        imageRoles: uploadedImages.map((image) => image.roleName.trim()),
      });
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
        body: JSON.stringify({
          creationMode: 'single',
          idea,
          duration,
          ratio,
          jimengModel,
          imageNames: uploadedImages.map((image) => image.name),
          imageRoles: uploadedImages.map((image) => image.roleName.trim()),
          imageIds: uploadedImages.map((image) => image.uploadId),
        }),
      });

      setActiveRunId(agentRun.id);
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
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    submissionAttemptRef.current = { signature: '', key: '' };
    images.forEach((image) => {
      URL.revokeObjectURL(image.url);
      imageUrls.current.delete(image.url);
    });
    setIdea('');
    setDuration(5);
    setRatio('16:9');
    setJimengModel('seedance2.0fast');
    setImages([]);
    setActiveRunId('');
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
    setDuration(template.duration);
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
            onShowIntro={onShowIntro}
          />
          <button className="icon-button" title="新建项目" onClick={resetWorkspace} type="button">
            <Plus size={18} />
          </button>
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

        <main className="single-workspace">
          <p className="sr-only" aria-live="polite">{apiStatus}</p>
          <section className="single-clip-stage">
            <div className="single-clip-title">
              <h1>你好，想创作什么？</h1>
              <p>描述一个镜头，提交后即可跟踪排队、预览与下载。</p>
            </div>

            <div className="single-composer">
              <div className="single-composer-main">
                <ReferenceMentionTextarea
                  aria-label="单片视频提示词"
                  value={idea}
                  onChange={setIdea}
                  images={images}
                  placeholder="描述你想生成的画面、人物动作、镜头运动和声音..."
                  disabled={runLocked}
                />
              </div>

              {images.length > 0 ? (
                <div className="single-reference-list" aria-label="已添加的参考图">
                  {images.map((image) => (
                    <div className="single-reference-item" key={image.id}>
                      <img src={image.url} alt={image.name} />
                      <input
                        aria-label={`${image.name}的名称`}
                        type="text"
                        value={image.roleName}
                        onChange={(event) => updateImageRole(image.id, event.target.value)}
                        placeholder="名称"
                        disabled={runLocked}
                        maxLength={24}
                      />
                      <button
                        aria-label={`移除${image.name}`}
                        onClick={() => removeReferenceImage(image.id)}
                        disabled={runLocked}
                        title="移除参考图"
                        type="button"
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                  ))}
                </div>
              ) : null}

              <div className="single-composer-toolbar">
                <div className="single-toolbar-options">
                  <label
                    className={`single-toolbar-control single-reference-trigger ${runLocked ? 'is-disabled' : ''}`}
                    title="添加参考图"
                  >
                    <input
                      accept={REFERENCE_IMAGE_ACCEPT}
                      disabled={runLocked}
                      multiple
                      onChange={handleImageUpload}
                      type="file"
                    />
                    <ImagePlus className="single-dropdown-trigger-icon" size={15} />
                    <span>参考图</span>
                    <strong>{images.length > 0 ? `${images.length}/6` : '添加'}</strong>
                  </label>
                  <SingleDropdownControl
                    icon={Zap}
                    label="模型"
                    value={jimengModel}
                    onChange={setJimengModel}
                    disabled={runLocked}
                    type="model"
                    options={jimengModelOptions.map((option) => ({
                      value: option.value,
                      label: option.shortLabel,
                      meta: option.priceLabel,
                    }))}
                  />
                  <SingleDropdownControl
                    icon={GalleryVerticalEnd}
                    label="画幅"
                    value={ratio}
                    onChange={setRatio}
                    disabled={runLocked}
                    type="ratio"
                    options={ratioOptions.map((option) => ({
                      value: option,
                      label: option,
                    }))}
                  />
                  <SingleDurationSliderControl
                    value={duration}
                    onChange={setDuration}
                    disabled={runLocked}
                    creditCost={calculateCreditCost(jimengModel, [duration])}
                  />
                </div>

                <button
                  aria-label={submitLabel}
                  className={`single-submit-button ${!hasEnoughCredits && !isGenerating ? 'is-warning' : ''}`}
                  disabled={!idea.trim() || runLocked || submissionPaused}
                  onClick={handlePrimaryAction}
                  title={
                    submissionPaused
                      ? '任务提交功能暂时关闭'
                      : hasEnoughCredits
                        ? '生成单片视频'
                        : '积分不足，前往积分中心'
                  }
                  type="button"
                >
                  <span className="single-submit-cost">{estimatedCreditCost} 积分</span>
                  <strong>{submitLabel}</strong>
                  {isGenerating ? <Loader2 className="spin" size={16} /> : <ArrowUp size={16} />}
                </button>
              </div>
            </div>

            {apiError ? (
              <div className="api-error single-api-message" role="alert">
                <AlertTriangle size={15} />
                <span>{apiError}</span>
              </div>
            ) : null}
            {billingError ? (
              <div className="api-error single-api-message" role="alert">
                <AlertTriangle size={15} />
                <span>{billingError}</span>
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
            <section className="single-result-panel" aria-live="polite">
              <div className="single-section-heading">
                <div>
                  <span>当前任务</span>
                  <strong>{activeProject?.idea || idea || '单片视频'}</strong>
                </div>
                <em className={`single-run-status ${runStatus}`}>{runStatusLabels[runStatus] || runStatus}</em>
              </div>
              <div className="single-result-grid">
                <div
                  className="single-result-preview"
                  style={{ aspectRatio: String(activeProject?.ratio || ratio).replace(':', ' / ') }}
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
                <div className="single-result-status">
                  <div className="single-result-meta">
                    <span>{getJimengModelOption(activeProject?.jimengModel || jimengModel).shortLabel}</span>
                    <span>{activeProject?.ratio || ratio}</span>
                    <span>{formatProjectDuration(activeProject?.duration || duration)}</span>
                    <span>{progress}%</span>
                  </div>
                  <div className={`progress-track ${isGenerating ? 'is-active' : ''}`}>
                    <span style={{ width: `${progress}%` }} />
                  </div>
                  <p className="single-stage-copy">{apiStatus}</p>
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

          {historyLoading ? (
            <section className="single-history-panel">
              <div className="single-section-heading">
                <div>
                  <span>历史</span>
                  <strong>最近的单片任务</strong>
                </div>
              </div>
              <div className="single-history-grid">
                {Array.from({ length: 4 }, (_, index) => (
                  <div className="single-history-skeleton" key={`history-skeleton-${index}`} />
                ))}
              </div>
            </section>
          ) : null}

          {!historyLoading && singleProjects.length > 0 ? (
            <section className="single-history-panel">
              <div className="single-section-heading">
                <div>
                  <span>历史</span>
                  <strong>最近的单片任务</strong>
                </div>
              </div>
              <div className="single-history-grid">
                {singleProjects.slice(0, 12).map((project) => (
                  <article
                    className={`single-history-card ${activeRunId === project.id ? 'active' : ''}`}
                    key={project.id}
                  >
                    <button
                      className="single-history-preview"
                      onClick={() => openProject(project)}
                      type="button"
                    >
                      {project.finalVideoUrl ? (
                        <HistoryPreviewVideo src={project.finalVideoUrl} />
                      ) : (
                        <span className="single-history-placeholder"><Film size={26} /></span>
                      )}
                      <em className={`single-run-status ${project.status}`}>
                        {runStatusLabels[project.status] || project.status}
                      </em>
                    </button>
                    <div className="single-history-body">
                      <strong>{project.idea || '未命名单片'}</strong>
                      <small>
                        {formatProjectTime(project.createdAt)}
                        {' · '}
                        {formatProjectDuration(project.duration)}
                        {project.ratio ? ` · ${project.ratio}` : ''}
                      </small>
                      <button
                        aria-label={`重新编辑${project.idea || '未命名单片'}`}
                        className="history-edit-button"
                        disabled={Boolean(restoringProjectId)}
                        onClick={() => restoreProjectForEditing(project)}
                        type="button"
                      >
                        {restoringProjectId === project.id
                          ? <Loader2 className="spin" size={14} />
                          : <PencilLine size={14} />}
                        <span>{restoringProjectId === project.id ? '恢复中' : '重新编辑'}</span>
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            </section>
          ) : null}
          {!historyLoading && historyError ? (
            <p className="project-list-state error">{historyError}</p>
          ) : null}
        </main>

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
