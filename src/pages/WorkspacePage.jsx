import '../styles/workspace.css';
import '../styles/reference-mentions.css';
import { Fragment, Suspense, lazy, useCallback, useContext, useEffect, useId, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { AlertTriangle, ArrowUp, BadgeCheck, Check, ChevronLeft, ChevronRight, CircleHelp, Copy, Download, Eraser, Film, FolderOpen, ImagePlus, Info, Loader2, Lock, Music, RotateCcw, Trash2, X } from 'lucide-react';
import { ComposerAudioIcon, ComposerImageIcon, ComposerModelIcon, ComposerVideoIcon } from '../components/workspace/ComposerIcons';
import { StudioInspirationIcon } from '../components/StudioIcons';
import { calculateTaskCreditCost, creditYuanHint, customSizeLimits, getDefaultTaskModel, getGenerateNumRange, getSelectedTaskModel, getReferenceLimits, getTaskDurationRange, getTaskModels, isFollowUpTaskType, isModelAvailable, isModelVisibleTo, isNovelModel, isPerVideoModel, isTaskAvailable, modelLockMessage, taskLockMessage, getTaskRatios, getTaskResolutions, getTaskTypeOption, modelDisplayName, modelMenuLabel, modelProvider, modelProviderGroups, multiframeDefaultSegmentDuration, multiframeSegmentDurationRange, novelVideoPricePer5Seconds, taskMediaKind, taskTypeOptions, validateGenerationDraft } from '../config/creation';
import { zexiModels, zexiPricing, zexiStatusLabels, zexiUnitLabels } from '../config/creation';
import { zexiModelSeries } from '../components/workspace/providerLogos';
import { formatNumber } from '../utils/formatters';
import { isAdminRole } from '../utils/roles';
import { formatGenerationError } from '../utils/generationErrors';
import { formatUserError } from '../utils/userErrors';
import { API_BASE_URL, apiBlobRequest, apiRequest, apiRequestPolicies } from '../utils/api';
import { AGENT_POLL_FALLBACK_INTERVAL, AGENT_POLL_INTERVAL, SUBMISSION_PAUSED_MESSAGE, activeRunStatuses, runStageLabel, runStatusLabels } from '../utils/appConstants';
import { formatProjectDuration } from '../utils/queueFormat';
import { pendingSubmission, retiredSubmissionMessage, submissionError } from '../utils/pendingSubmission';
import WorkspaceHistory from '../components/WorkspaceHistory';
import RunFollowUps from '../components/RunFollowUps';
import RunMedia from '../components/RunMedia';
import ImagePreviewDialog from '../components/ImagePreviewDialog';
import ModalLayer from '../components/ModalLayer';
import { TaskNotificationContext } from '../utils/taskNotification';
import { currentSiteControl, SITE_CONTROL_EVENT } from '../utils/notificationFormat';
import { canChooseDownloadDirectory } from '../utils/downloadDirectory';
import { canShareFile, downloadHistoryItem, downloadLocationMessage, shareFile } from '../utils/historyDownloads';
import {
  normalizeDesktopTaskPrefs,
  pruneDesktopTaskPrefs,
  readDesktopTaskPrefs,
  renameDesktopRun,
  resolveDesktopRunTitle,
  selectDesktopRuns,
  togglePinnedRun,
  writeDesktopTaskPrefs,
} from '../utils/desktopTaskPrefs';
import ReferenceMentionTextarea, { PromptResizeHandle } from '../components/ReferenceMentionTextarea';
import DesktopReferencePicker from '../components/desktop/DesktopReferencePicker';
import DesktopTaskTypePicker from '../components/desktop/DesktopTaskTypePicker';
import AssetLibraryPanel from '../components/AssetLibraryPanel';
import { loadAssetThumbUrl } from '../utils/assetBlobs';
import {
  changedReferenceMention,
  hasDuplicateExplicitRoleNames,
  isAssetDrag,
  readDraggedAsset,
  resolveReferenceRoleNames,
  uniqueAssetRoleName,
} from '../utils/assetLibrary';
import '../styles/asset-library.css';
// The header toggle and drawer shell are styled here; load it with the page so
// the button is styled before the lazy sidebar chunk arrives (no hover on touch).
import '../styles/studio-agent.css';
import useModelAvailability from '../hooks/useModelAvailability';
import useUploads from '../hooks/useUploads';
import useCreationDraft from '../hooks/useCreationDraft';
import { defaultDraft } from '../utils/draftStorage';
import useRunEvents from '../hooks/useRunEvents';
import useSubmission from '../hooks/useSubmission';
import useServiceHealth from '../hooks/useServiceHealth';
import useOutputFolders, { UNFILED_FOLDER_KEY } from '../hooks/useOutputFolders';
import LiveProgressBar from '../components/workspace/LiveProgressBar';
import ImageResultGrid from '../components/workspace/ImageResultGrid';
import { resultAspect } from '../utils/imageGrid';
import { SingleDropdownControl, TaskStatusNote } from '../components/workspace/WorkspaceControls';
import WorkspaceHeader from '../components/workspace/WorkspaceHeader';
import WorkspacePet from '../components/workspace/WorkspacePet';
import MobileTabBar from '../components/MobileTabBar';
import MobileTaskList from '../components/MobileTaskList';
import { DOCKED_QUERY } from '../utils/panelWidth';
import { motionReduced } from '../utils/motionPreference';
import { canViewTransition, imageReady, runViewTransition, transitionState } from '../utils/motion';
import lazyPreload from '../utils/lazyPreload';
import useMediaQuery from '../hooks/useMediaQuery';
import usePresence from '../hooks/usePresence';
import { PHONE_QUERY, takeMobileViewRequest } from '../utils/mobileNav';
import { registerNativeBackHandler, showNativeToast } from '../utils/nativeBridge';
import { desktopRevealFile, desktopShowNotification, takeDesktopAssetsRequest } from '../utils/desktopBridge';
import {
  backDesktopNav,
  clearDesktopReturn,
  closeDesktopNav,
  desktopBackLabel,
  desktopEntry,
  initialDesktopNav,
  openDesktopNav,
  peekDesktopReturn,
  setDesktopReturnEntries,
  stashDesktopReturn,
} from '../utils/desktopNavigation';
import '../styles/mobile.css';
import WelcomeGuide from '../components/workspace/WelcomeGuide';
import SampleVideos from '../components/workspace/SampleVideos';
import TaskTypeSwitch from '../components/workspace/TaskTypeSwitch';
import ParamsPopover from '../components/workspace/ParamsPopover';
import FolderPicker from '../components/workspace/FolderPicker';
import { createUploadKey, readMediaDuration } from '../utils/uploads';
import { clampToRange, creationDraftFromDefaults, pickResolution } from '../utils/creationDefaults';
import atmospherePoster from '../assets/shot-templates/atmosphere.webp';
import portraitPoster from '../assets/shot-templates/portrait.webp';
import productPoster from '../assets/shot-templates/product.webp';
import turntablePoster from '../assets/shot-templates/turntable.webp';

// Loaded on first open: the chat SDK and markdown renderer are large and many visits never use them.
const loadStudioAgentSidebar = () => import('../components/StudioAgentSidebar');
const StudioAgentSidebar = lazy(loadStudioAgentSidebar);
const InspirationPanel = lazyPreload(() => import('../components/workspace/InspirationPanel'));
const preloadInspiration = () => InspirationPanel.preload().catch(() => {});

// Stands in for 找灵感 while its code finishes loading, at the same size.
function InspirationLoading() {
  return (
    <section className="inspiration-inline is-loading" aria-busy="true" aria-label="找灵感">
      <header className="inspiration-header">
        <div><StudioInspirationIcon size={24} /><h2>找灵感</h2></div>
      </header>
      <span className="inspiration-skeleton" aria-hidden="true" />
      <span className="inspiration-skeleton" aria-hidden="true" />
    </section>
  );
}
const AGENT_OPEN_STORAGE_KEY = 'dreamina_studio_agent_open';


const ASSETS_OPEN_STORAGE_KEY = 'dreamina_asset_library_open';

function isDockedLayout() {
  return window.matchMedia(DOCKED_QUERY).matches;
}

function readInitialAssetsOpen() {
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

function scrollWorkspace(options) {
  const column = document.querySelector('.dt-workspace .workspace-main-area');
  if (column) column.scrollTo(options);
  else window.scrollTo(options);
}

function droppedFileKind(file) {
  const type = String(file?.type || '');
  if (type.startsWith('image/')) return 'image';
  if (type.startsWith('video/')) return 'video';
  if (type.startsWith('audio/')) return 'audio';
  return '';
}

function hasDraggedFiles(dataTransfer) {
  return Array.from(dataTransfer?.types || []).includes('Files');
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
const FOLLOW_UP_SUBMITTED = '后续任务已提交';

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

const PROMPT_TEMPLATES = [
  {
    id: 'product',
    poster: productPoster,
    title: '产品展示镜头',
    hint: '干净台面 · 慢推',
    summary: '柔光静物，镜头缓慢推进到杯口特写。',
    ratio: '16:9',
    duration: 8,
    prompt: '一只哑光金属水杯置于浅灰色台面上，柔和侧光勾勒轮廓。镜头从正面缓慢推进到杯口特写，背景虚化，无人物，无字幕。环境安静，只有极轻的室内空气声。',
  },
  {
    id: 'portrait',
    poster: portraitPoster,
    title: '人物特写运镜',
    hint: '侧脸光影 · 竖屏',
    summary: '窗边自然光，镜头沿脸颊横移到眼睛。',
    ratio: '9:16',
    duration: 6,
    prompt: '年轻女性侧脸特写，窗边自然光从左侧打来，发丝轻微晃动。镜头沿脸颊缓慢横移到眼睛，景深浅，神情平静。环境声只有远处城市的低噪。',
  },
  {
    id: 'atmosphere',
    poster: atmospherePoster,
    title: '氛围空镜',
    hint: '清晨街道 · 横移',
    summary: '湿润石板路、浅雾与远处骑楼轮廓。',
    ratio: '16:9',
    duration: 10,
    prompt: '清晨无人的湿润石板街道，暖黄路灯还没完全熄灭。镜头平稳横移，浅雾、远处骑楼轮廓。没有人物特写，只有远处偶尔的自行车铃声。',
  },
  {
    id: 'turntable',
    poster: turntablePoster,
    title: '商品旋转特写',
    hint: '静物转台 · 方形',
    summary: '白底柔光，鞋子缓慢旋转一周。',
    ratio: '1:1',
    duration: 5,
    prompt: '一双白色运动鞋置于旋转展示台上，纯白背景，顶部柔光。镜头固定，鞋子缓慢旋转一周，突出鞋面纹理与侧面线条。无字幕，无背景音乐。',
  },
];

function staleRunSnapshot(existing, run) {
  if (!existing || existing.id !== run.id) return false;
  const previous = Number(existing.updatedAt);
  const incoming = Number(run.updatedAt);
  if (incoming === previous && Number.isSafeInteger(existing.autoRetry?.revision)
    && Number.isSafeInteger(run.autoRetry?.revision) && run.autoRetry.revision < existing.autoRetry.revision) return true;
  return previous > incoming || (
    previous === incoming && ['completed', 'cancelled'].includes(existing.status)
    && activeRunStatuses.has(run.status)
  );
}

// Merge one run snapshot into the history list, ignoring older snapshots.
function mergeRunSnapshot(current, run) {
  const existing = current.find((project) => project.id === run.id);
  if (staleRunSnapshot(existing, run)) return current;
  return [
    run,
    ...current.filter((project) => project.id !== run.id),
  ].sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0));
}

function Workspace({
  auth, onShowAdmin, onShowCredits, onShowHome, onShowProfile, onLogout, showWelcomeGuide, onDismissWelcomeGuide, onReplayGuide,
  // Windows client: renders the title bar and rail in place of the web header.
  desktopChrome = null,
  desktopCanvas: DesktopCanvas = null,
  desktopNotices = null,
}) {
  const desktop = typeof desktopChrome === 'function';
  const [notificationTask, selectNotificationTask] = useContext(TaskNotificationContext);
  // The desktop views and what 返回 goes back to (desktopNavigation.js).
  const [desktopNav, setDesktopNav] = useState(() => {
    if (!desktop) return initialDesktopNav();
    const assetsRequested = takeDesktopAssetsRequest();
    // Back from a subpage: the workspace remounts on the view it was left on.
    const returned = peekDesktopReturn(auth?.user?.id);
    if (returned) return returned;
    return initialDesktopNav(assetsRequested ? 'assets' : 'create');
  });
  const desktopNavRef = useRef(desktopNav);
  const desktopView = desktopNav.current.view;
  const desktopPrimaryMode = desktopNav.current.primaryMode;
  const [desktopStageScrollSignal, setDesktopStageScrollSignal] = useState({ id: 0, smooth: false });
  const requestDesktopStageBottom = useCallback((smooth = false) => {
    setDesktopStageScrollSignal((current) => ({ id: current.id + 1, smooth }));
  }, []);
  const historyNavigationRef = useRef(null);
  // A folder is only known to the history list, so it is read when the view is left.
  const liveDesktopNav = useCallback(() => {
    const nav = desktopNavRef.current;
    if (nav.current.view !== 'history') return nav;
    return {
      ...nav,
      current: desktopEntry('history', {
        primaryMode: nav.current.primaryMode,
        folderId: historyNavigationRef.current?.currentFolderId?.() || '',
      }),
    };
  }, []);
  useEffect(() => {
    clearDesktopReturn();
    const { current } = desktopNavRef.current;
    if (current.view === 'history' && current.folderId) historyNavigationRef.current?.openFolder(current.folderId);
  }, []);
  const WorkspaceView = desktop ? 'div' : Fragment;
  const uploads = useUploads(auth?.token);
  const uploadSelectionVersion = useRef(0);
  const submission = useSubmission();
  const { inFlight: submissionInFlightRef, controller: submissionController, isSubmitting, setPhase: setSubmissionPhase } = submission;
  const submitAccepted = submission.phase === 'accepted';
  // Keep the success state non-actionable. Editing is still allowed, but
  // a quick second tap must not start a separately charged run.
  useEffect(() => {
    if (!submitAccepted) return undefined;
    const timer = setTimeout(() => setSubmissionPhase((phase) => (phase === 'accepted' ? 'idle' : phase)), 1400);
    return () => clearTimeout(timer);
  }, [submitAccepted, setSubmissionPhase]);
  useEffect(() => () => {
    uploadSelectionVersion.current += 1;
    submissionController.current?.abort();
  }, [submissionController]);
  const timers = useRef([]);
  const pollFailureRef = useRef({ runId: '', attempts: 0 });
  const pollVersionRef = useRef(0);
  const latestRunVersionRef = useRef(null);
  const activeRunIdRef = useRef('');
  const sseHealthyRef = useRef(false);
  const pollAgentRunRef = useRef(null);
  const removeProjectRef = useRef(null);
  const imageUrls = useRef(new Set());
  const restoreDraftRequestRef = useRef(0);
  const submissionAttemptRef = useRef(null);
  const { taskType, setTaskType, idea, setIdea, draftDuration, setDuration, ratio, setRatio,
    selectedModel, setJimengModel, draftResolution, setResolution, generateNum, setGenerateNum,
    useCustomSize, setUseCustomSize, customWidth, setCustomWidth, customHeight, setCustomHeight,
    references, setReferences, transitions, setTransitions, draftReady, draftRestored, draftSaveStatus,
    draftSnapshot, replaceDraft,
  } = useCreationDraft(auth?.user?.id, auth?.token, imageUrls);
  const [clearedDraft, setClearedDraft] = useState(null);
  const undoTimer = useRef(0);
  useEffect(() => () => window.clearTimeout(undoTimer.current), []);
  const [isGenerating, setIsGenerating] = useState(false);
  const [progress, setProgress] = useState(0);
  const [projects, setProjects] = useState([]);
  const [historyTotal, setHistoryTotal] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [activeRunId, setActiveRunId] = useState('');
  const retryChangeRef = useRef('');
  const [retryChangingRunId, setRetryChangingRunId] = useState('');
  const [retryRequestError, setRetryRequestError] = useState(null);
  const activeDownloads = useRef(new Map());
  useEffect(() => {
    const downloads = activeDownloads.current;
    return () => {
      for (const download of downloads.values()) download.abort();
      downloads.clear();
    };
  }, [auth?.user?.id]);
  const [resultDownloads, setResultDownloads] = useState(() => new Set());
  const [resultDownloadStatus, setResultDownloadStatus] = useState(null);
  const [resultImagePreview, setResultImagePreview] = useState(null);
  const [previewMorphed, setPreviewMorphed] = useState(false);

  // The picked image grows from its tile into the preview and shrinks back
  // into it on close (motion.css, studio-preview).
  function openResultPreview(preview, image) {
    if (!canViewTransition() || !image) {
      setPreviewMorphed(false);
      setResultImagePreview(preview);
      return;
    }
    runViewTransition(async () => {
      image.style.viewTransitionName = '';
      flushSync(() => {
        setPreviewMorphed(true);
        setResultImagePreview(preview);
      });
      await imageReady('.image-preview-stage img');
    }, { kind: 'preview', before: () => { image.style.viewTransitionName = 'studio-preview'; } });
  }

  function closeResultPreview() {
    const tile = document.querySelector(`.single-image-result[data-result-index="${resultImagePreview?.index}"] img`);
    if (!canViewTransition() || !tile) {
      setResultImagePreview(null);
      return;
    }
    const transition = runViewTransition(() => {
      flushSync(() => setResultImagePreview(null));
      if (tile.isConnected) tile.style.viewTransitionName = 'studio-preview';
    }, { kind: 'preview' });
    transition?.finished.catch(() => {}).finally(() => { tile.style.viewTransitionName = ''; });
  }
  const [apiStatus, setApiStatus] = useState('');
  const [apiError, setApiError] = useState('');
  const [finalVideoUrl, setFinalVideoUrl] = useState('');
  const [runStatus, setRunStatus] = useState('idle');
  const [queueInfo, setQueueInfo] = useState(null);
  const [billing, setBilling] = useState(null);
  const [billingError, setBillingError] = useState('');
  const modelSettings = useModelAvailability(auth?.token);
  // Where the next generation is filed in the history.
  const outputFolders = useOutputFolders(auth?.token, auth?.user?.id);
  // The account's creation defaults (个人中心 → 创作偏好): a fresh draft on
  // this device starts from them, and so does 清空.
  const [creationDefaults, setCreationDefaults] = useState(null);
  const creationDefaultsAppliedRef = useRef(false);
  useEffect(() => {
    let cancelled = false;
    apiRequest('/auth/me/settings', { authToken: auth?.token })
      .then((settings) => { if (!cancelled) setCreationDefaults(settings?.creationDefaults || {}); })
      .catch(() => { if (!cancelled) setCreationDefaults({}); });
    return () => { cancelled = true; };
  }, [auth?.token]);
  const jimengModel = useMemo(
    () => getSelectedTaskModel(taskType, selectedModel, modelSettings.availability),
    [taskType, selectedModel, modelSettings.availability],
  );
  const [submissionControl, setSubmissionControl] = useState(null);
  const [restoringProjectId, setRestoringProjectId] = useState('');
  const [deletingProjectId, setDeletingProjectId] = useState('');
  const [confirmDeleteId, setConfirmDeleteId] = useState('');
  const confirmDeleteTimerRef = useRef(null);
  const desktopUserKey = auth?.user?.id || 'guest';
  const [desktopTaskPrefsState, setDesktopTaskPrefsState] = useState(() => ({
    userId: desktopUserKey,
    prefs: desktop ? readDesktopTaskPrefs(desktopUserKey) : normalizeDesktopTaskPrefs(null),
  }));
  const desktopTaskPrefs = desktop
    ? (desktopTaskPrefsState.userId === desktopUserKey
      ? desktopTaskPrefsState.prefs
      : readDesktopTaskPrefs(desktopUserKey))
    : desktopTaskPrefsState.prefs;
  const updateDesktopTaskPrefs = useCallback((updater) => {
    setDesktopTaskPrefsState((current) => {
      const base = current.userId === desktopUserKey ? current.prefs : readDesktopTaskPrefs(desktopUserKey);
      const next = writeDesktopTaskPrefs(desktopUserKey, updater(base));
      return { userId: desktopUserKey, prefs: next };
    });
  }, [desktopUserKey]);
  const [supportDialogOpen, setSupportDialogOpen] = useState(false);
  const supportDialogRef = useRef(null);
  const supportDialog = usePresence(supportDialogOpen, supportDialogRef);
  const [supportCopyStatus, setSupportCopyStatus] = useState('');

  const taskOption = getTaskTypeOption(taskType);
  const mediaKind = taskMediaKind(taskType);
  const isImageGen = taskType === 'text2image' || taskType === 'image2image';
  const isMultimodal = taskType === 'multimodal2video';
  const isMultiframe = taskType === 'multiframe2video';
  const isUpscale = taskType === 'image_upscale';
  const isAdmin = isAdminRole(auth?.user?.role);
  const taskModelValues = getTaskModels(taskType).filter((model) => isModelVisibleTo(model, isAdmin));
  const perVideoModel = isPerVideoModel(jimengModel);
  const modelAvailable = isTaskAvailable(taskType, modelSettings.availability)
    && isModelAvailable(taskType, jimengModel, modelSettings.availability);
  const modelLockReason = modelLockMessage(taskType, jimengModel, modelSettings.availability);
  const availabilityError = !modelSettings.availability
    ? (modelSettings.error ? '模型状态读取失败，请刷新页面后重试' : '正在读取模型状态…')
    : !modelAvailable ? modelLockReason || '当前模型已下架，请选择其他已上架模型' : '';
  const allowedRatios = getTaskRatios(taskType, jimengModel);
  const allowedResolutions = getTaskResolutions(taskType, jimengModel);
  const videoRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'video'),
    [references],
  );
  const durationRange = getTaskDurationRange(taskType, jimengModel, videoRefs.length);
  const duration = useMemo(
    () => durationRange ? clampToRange(draftDuration, durationRange) : draftDuration,
    [draftDuration, durationRange],
  );
  const resolution = useMemo(
    () => pickResolution(allowedResolutions, draftResolution, mediaKind),
    [allowedResolutions, draftResolution, mediaKind],
  );
  const referenceLimits = getReferenceLimits(taskType, jimengModel, videoRefs.length);
  const imageRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'image'),
    [references],
  );
  const [libraryAssetNames, setLibraryAssetNames] = useState(() => new Map());
  const libraryAssetNamesRef = useRef(libraryAssetNames);
  const resolvedImageRoles = useMemo(
    () => (isMultimodal ? resolveReferenceRoleNames(imageRefs, libraryAssetNames) : []),
    [isMultimodal, imageRefs, libraryAssetNames],
  );
  const mentionImages = useMemo(
    () => (isMultimodal
      ? imageRefs.map((item, index) => ({ ...item, roleName: resolvedImageRoles[index] || item.roleName }))
      : []),
    [isMultimodal, imageRefs, resolvedImageRoles],
  );
  const audioRefs = useMemo(
    () => references.filter((item) => item.mediaKind === 'audio'),
    [references],
  );
  // 即梦短剧 CLI 通道的图片模型只能按比例出图，不支持自定义宽高。
  const customSizeAllowed = isImageGen && !isNovelModel(jimengModel);
  const customSizeActive = customSizeAllowed && useCustomSize;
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
    referenceVideoDurations: videoRefs
      .map((item) => Number(item.durationSeconds) || 0)
      .filter((value) => value > 0),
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
    videoRefs,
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

  // A server quote can include measured reference durations the browser did
  // not know. A second click confirms it only for the unchanged draft.
  const [revisedQuote, setRevisedQuote] = useState(null);
  const calculatedCost = useMemo(() => calculateTaskCreditCost(draft, billing?.pricing), [billing?.pricing, draft]);
  const estimatedCreditCost = revisedQuote && revisedQuote.original === calculatedCost
    && revisedQuote.draft === JSON.stringify(draft) ? revisedQuote.credits : calculatedCost;

  const runLocked = isSubmitting || !draftReady;
  // Phones get bottom tabs: 创作 (composer + current result), 任务 (progress
  // and history), AI 导演 (the full-screen drawer) and 我的 (profile page).
  const phoneViewport = useMediaQuery(PHONE_QUERY);
  const isPhone = !desktop && phoneViewport;
  const isPhoneRef = useRef(isPhone);
  useEffect(() => { isPhoneRef.current = isPhone; }, [isPhone]);
  const [initialMobileRequest] = useState(takeMobileViewRequest);
  // Phones save results through the share sheet (保存视频 / 存储图像) when it takes files.
  const [shareSupported] = useState(() => {
    try {
      return canShareFile(new File([''], 'result.mp4', { type: 'video/mp4' }));
    } catch {
      return false;
    }
  });
  const [pendingShare, setPendingShare] = useState(null);
  const saveLabel = isPhone && shareSupported ? (canChooseDownloadDirectory() ? '保存' : '保存到相册') : '';
  const [mobileView, setMobileView] = useState(initialMobileRequest === 'tasks' ? 'tasks' : 'create');
  const [sidebarAgentOpen, setAgentOpen] = useState(() => !desktop && (initialMobileRequest === 'agent' || readInitialAgentOpen()));
  const agentOpen = desktop ? desktopView === 'agent' : sidebarAgentOpen;
  // Set when the workspace history asks the sidebar to show one conversation.
  const [agentConversationRequest, setAgentConversationRequest] = useState(null);
  const desktopAgentRef = useRef(null);
  const [desktopAgentHistory, setDesktopAgentHistory] = useState(null);
  const [inlineInspirationOpen, setInspirationOpen] = useState(false);
  const inspirationOpen = desktop ? desktopView === 'inspiration' : inlineInspirationOpen;
  const [inspirationMounted, setInspirationMounted] = useState(false);
  const [planReviewHost, setPlanReviewHost] = useState(null);
  const [agentInspiration, setAgentInspiration] = useState(null);
  const clearAgentInspiration = useCallback((brief) => setAgentInspiration((current) => current === brief ? null : current), []);
  const [assetLibraryRevision, setAssetLibraryRevision] = useState(0);
  const refreshAssetLibrary = useCallback(() => setAssetLibraryRevision((version) => version + 1), []);
  // Bumped per request so reopening the same conversation still notifies the sidebar.
  const conversationRequestCountRef = useRef(0);
  const [agentMounted, setAgentMounted] = useState(agentOpen);
  const agentOpenRef = useRef(agentOpen);
  useEffect(() => {
    agentOpenRef.current = agentOpen;
  }, [agentOpen]);

  // Every desktop view change goes through here. The ref moves at once, so a second
  // change in the same tick builds on the first; the view renders in the transition.
  const moveDesktopNav = useCallback((change, afterUpdate, { restoring = false } = {}) => {
    const next = change(liveDesktopNav());
    if (next.current.view === desktopNavRef.current.current.view) {
      afterUpdate?.();
      return;
    }
    // A subpage on the return stack is left by route; its 返回 restores the entries beneath it.
    if (next.current.page) {
      setDesktopReturnEntries(auth?.user?.id, next.stack);
      const open = { profile: onShowProfile, credits: onShowCredits, admin: onShowAdmin }[next.current.page];
      open?.();
      return;
    }
    desktopNavRef.current = next;
    runViewTransition(() => {
      flushSync(() => {
        if (next.current.view === 'agent') setAgentMounted(true);
        if (next.current.view === 'inspiration') setInspirationMounted(true);
        setDesktopNav(next);
      });
      // 返回 into 任务记录 shows the folder that was open when the view was left.
      if (restoring && next.current.view === 'history') {
        const history = historyNavigationRef.current;
        if (next.current.folderId) history?.openFolder(next.current.folderId);
        else history?.closeFolder();
      }
      afterUpdate?.();
    }, { kind: 'dt-view' });
  }, [auth?.user?.id, liveDesktopNav, onShowAdmin, onShowCredits, onShowProfile]);

  // `mode` makes a switch between 创作 and AI 导演 replace the current view; any other
  // view is stacked, so 返回 can come back to it.
  const openDesktopView = useCallback((view, afterUpdate, options) => {
    moveDesktopNav((nav) => openDesktopNav(nav, view, options), afterUpdate);
  }, [moveDesktopNav]);

  // Closing a view that is showing returns to the view it was opened from.
  const closeDesktopView = useCallback((view, afterUpdate) => {
    moveDesktopNav((nav) => closeDesktopNav(nav, view), afterUpdate, { restoring: true });
  }, [moveDesktopNav]);

  // 返回 in the title bar and the back layer below.
  const goBackDesktopView = useCallback(() => {
    moveDesktopNav((nav) => backDesktopNav(nav), undefined, { restoring: true });
  }, [moveDesktopNav]);

  // Subpages (个人中心, 积分中心, 管理后台) leave the workspace, so the view they are
  // opened from is kept for their 返回.
  function goToSubpage(open) {
    if (desktop) stashDesktopReturn(auth?.user?.id, liveDesktopNav());
    open?.();
  }

  // 找灵感 is fetched in the background soon after the workspace loads (at once
  // for new users, whose welcome guide ends by opening it), so the first open
  // does not wait on the network.
  useEffect(() => {
    if (showWelcomeGuide) {
      preloadInspiration();
      return undefined;
    }
    const idle = window.requestIdleCallback
      ? window.requestIdleCallback(preloadInspiration, { timeout: 4000 })
      : window.setTimeout(preloadInspiration, 2500);
    return () => (window.cancelIdleCallback ? window.cancelIdleCallback(idle) : window.clearTimeout(idle));
  }, [showWelcomeGuide]);

  // 找灵感 unfolds inline above the title and composer, which glide down to
  // make room (motion.css, studio-inspiration); closing reverses it.
  function setInspiration(next) {
    if (next === inspirationOpen) return;
    if (desktop) {
      if (next) openDesktopView('inspiration');
      else closeDesktopView('inspiration');
      return;
    }
    const focusInside = !next && document.activeElement?.closest?.('.inspiration-inline');
    const apply = () => {
      flushSync(() => {
        if (next) {
          setInspirationMounted(true);
          if (isPhoneRef.current) setMobileView('create');
        }
        setInspirationOpen(next);
      });
      if (next) scrollWorkspace({ top: 0, left: 0 });
      else if (focusInside) document.querySelector('.header-toggle[aria-label="找灵感"], .inspiration-header-button')?.focus({ preventScroll: true });
    };
    const run = () => runViewTransition(apply, { kind: 'unfold' });
    if (!next) {
      run();
      return;
    }
    // Drawers overlap the column below the docked layout.
    if (!isDockedLayout()) {
      if (agentOpenRef.current) updateAgentOpen(false);
      setAssetsOpen(false);
    }
    // Wait briefly for the code so the panel itself unfolds; a slow network
    // shows the loading card instead of nothing.
    if (InspirationPanel.isLoaded()) run();
    else Promise.race([preloadInspiration(), new Promise((resolve) => setTimeout(resolve, 250))]).then(run);
  }

  function openInspiration() {
    setInspiration(true);
  }

  function updateAgentOpen(nextOpen) {
    if (desktop) {
      if (nextOpen) openDesktopView('agent', undefined, { mode: true });
      else closeDesktopView('agent');
      return;
    }
    if (nextOpen) setAgentMounted(true);
    setAgentOpen(nextOpen);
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
    if (!desktop && !isDockedLayout()) updateAgentOpen(false);
  }

  function selectMobileTab(tab) {
    if (tab === 'me') {
      onShowProfile();
      return;
    }
    if (tab === 'agent') {
      if (!agentOpenRef.current) updateAgentOpen(true);
      return;
    }
    if (agentOpenRef.current) updateAgentOpen(false);
    setAssetsOpen(false);
    const sameTab = tab === mobileView;
    if (sameTab) {
      // Tapping the current tab again scrolls back to its top.
      window.scrollTo({ top: 0, behavior: 'smooth' });
      return;
    }
    // 创作 and 任务 swap in a soft cut; the header and tab bar stay put.
    transitionState(() => {
      setMobileView(tab);
      window.scrollTo({ top: 0, behavior: 'auto' });
    }, { kind: 'tab' });
  }

  // ---------- asset library ----------
  const [sidebarAssetsOpen, setAssetsOpen] = useState(() => !desktop && (initialMobileRequest === 'assets' || readInitialAssetsOpen()));
  const assetsOpen = desktop ? desktopView === 'assets' : sidebarAssetsOpen;

  useEffect(() => {
    const updateHeaderBottom = () => {
      const header = document.querySelector('.workspace-shell .app-header');
      if (!header) return;
      const bottom = Math.max(0, Math.round(header.getBoundingClientRect().bottom));
      document.documentElement.style.setProperty('--studio-header-bottom', `${bottom}px`);
    };
    updateHeaderBottom();
    const header = document.querySelector('.workspace-shell .app-header');
    const observer = typeof ResizeObserver !== 'undefined' && header ? new ResizeObserver(updateHeaderBottom) : null;
    if (observer && header) observer.observe(header);
    const bodyObserver = typeof MutationObserver !== 'undefined' ? new MutationObserver(updateHeaderBottom) : null;
    if (bodyObserver) bodyObserver.observe(document.body, { childList: true, subtree: false });
    window.addEventListener('resize', updateHeaderBottom, { passive: true });
    window.addEventListener('scroll', updateHeaderBottom, { passive: true });
    return () => {
      observer?.disconnect();
      bodyObserver?.disconnect();
      window.removeEventListener('resize', updateHeaderBottom);
      window.removeEventListener('scroll', updateHeaderBottom);
    };
  }, []);

  useEffect(() => registerNativeBackHandler(() => {
    if (desktop) {
      if (!inspirationOpen && !assetsOpen && !agentOpen) return false;
      goBackDesktopView();
      return true;
    }
    if (inspirationOpen) {
      setInspirationOpen(false);
      return true;
    }
    if (assetsOpen) {
      setAssetsOpen(false);
      return true;
    }
    if (agentOpen) {
      setAgentOpen(false);
      return true;
    }
    return false;
  }, { layer: 'drawer' }), [desktop, agentOpen, assetsOpen, inspirationOpen, goBackDesktopView]);

  useEffect(() => registerNativeBackHandler(() => {
    if (!isPhone || mobileView === 'create') return false;
    setMobileView('create');
    window.scrollTo({ top: 0, behavior: 'auto' });
    return true;
  }, { layer: 'page' }), [isPhone, mobileView]);

  // Leaving the docked layout (window resize, tablet rotation) turns both
  // panels into overlapping drawers; keep the AI director and close the library.
  useEffect(() => {
    if (desktop) return undefined;
    const query = window.matchMedia(DOCKED_QUERY);
    const handleChange = (event) => {
      if (!event.matches) setAssetsOpen((open) => open && !agentOpenRef.current);
    };
    query.addEventListener('change', handleChange);
    return () => query.removeEventListener('change', handleChange);
  }, [desktop]);
  // Keep the two destinations separate even while the side panel is loading.
  const [agentAssetQueue, setAgentAssetQueue] = useState([]);
  const [localAgentSelected, setLocalAgentSelected] = useState(false);
  const [localAssetQueue, setLocalAssetQueue] = useState([]);
  const [libraryCatalog, setLibraryCatalog] = useState({ items: [], loading: true, error: '' });
  const clearLocalAssets = useCallback((taken) => setLocalAssetQueue((current) => (
    current.filter((item) => !taken.includes(item))
  )), []);
  const localLibrary = useMemo(() => ({
    ...libraryCatalog, refresh: refreshAssetLibrary, pending: localAssetQueue, clearPending: clearLocalAssets,
  }), [libraryCatalog, refreshAssetLibrary, localAssetQueue, clearLocalAssets]);
  const [assetDropActive, setAssetDropActive] = useState(false);
  const imageReferenceLimit = referenceLimits.image[1];
  const suggestedReferenceType = taskType === 'text2video' ? 'image2video' : taskType === 'text2image' ? 'image2image' : '';
  const canSwitchReferenceType = suggestedReferenceType && !runLocked && modelSettings.availability
    && isTaskAvailable(suggestedReferenceType, modelSettings.availability);
  const composerAssetHint = runLocked
    ? '任务提交中，请稍候'
    : imageReferenceLimit <= 0
      ? `「${taskOption.label}」不使用参考图，请先切换到支持图片的任务。`
      : references.length >= (referenceLimits.total ?? Infinity)
        ? `参考素材已达 ${referenceLimits.total} 个，请先移除部分素材。`
        : imageRefs.length >= imageReferenceLimit
          ? `已添加 ${imageReferenceLimit} 张参考图。如需更换，请先移除原图。` : '';

  function updateAssetsOpen(nextOpen) {
    if (desktop) {
      if (nextOpen) openDesktopView('assets');
      else closeDesktopView('assets');
      return;
    }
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
    if (composerAssetHint) {
      setApiError(composerAssetHint);
      return;
    }
    if (references.some((item) => item.uploadId === asset.id)) {
      setApiError(`「${asset.name}」已在参考素材中。`);
      return;
    }
    const version = uploadSelectionVersion.current;
    let url = asset.thumbUrl || '';
    let ownsBlobUrl = false;
    if (!url) {
      try {
        url = await loadAssetThumbUrl(asset.id, auth?.token, { sessionKey: auth?.user?.id });
        ownsBlobUrl = true;
        if (version !== uploadSelectionVersion.current || submissionInFlightRef.current) {
          URL.revokeObjectURL(url);
          return;
        }
      } catch (error) {
        setApiError(`读取资产失败：${error.message}`);
        return;
      }
      imageUrls.current.add(url);
    }
    setReferences((current) => {
      const currentImages = current.filter((item) => item.mediaKind === 'image');
      // Re-check against the latest list: the thumbnail load above may be async.
      if (current.some((item) => item.uploadId === asset.id) || currentImages.length >= imageReferenceLimit
        || current.length >= (referenceLimits.total ?? Infinity)) {
        if (ownsBlobUrl) {
          URL.revokeObjectURL(url);
          imageUrls.current.delete(url);
        }
        return current;
      }
      const takenRoles = resolveReferenceRoleNames(currentImages, libraryAssetNamesRef.current);
      return [...current, {
        id: `asset-${asset.id}-${Math.random().toString(36).slice(2, 8)}`,
        name: asset.name,
        libraryName: asset.name,
        roleName: isMultimodal ? uniqueAssetRoleName(asset.name, takenRoles) : '',
        url,
        file: null,
        uploadId: asset.id,
        mediaKind: 'image',
      }];
    });
    setApiError('');
    setApiStatus(`已将「${asset.name}」加入参考素材`);
    if (desktop) focusComposer();
    if (isPhone) {
      setAssetsOpen(false);
      setMobileView('create');
      void showNativeToast(`已将「${asset.name}」加入参考素材`);
    }
  }

  function sendAssetToAgent(asset) {
    if (!asset?.id) return;
    const enqueue = localAgentSelected ? setLocalAssetQueue : setAgentAssetQueue;
    enqueue((current) => (
      current.some((item) => item.id === asset.id)
        ? current
        : [...current, { id: asset.id, name: asset.name, ...(asset.thumbUrl ? { thumbUrl: asset.thumbUrl } : {}) }]
    ));
    updateAgentOpen(true);
  }

  function sendInspirationToAgent(brief, assets) {
    setAgentInspiration({ brief, assets });
    setInspiration(false);
    updateAgentOpen(true);
  }

  const handleLibraryAssetsChange = useCallback((readyAssets, state) => {
    setLibraryCatalog({ ...state, items: readyAssets.filter((asset) => !asset.mediaType || asset.mediaType === 'image')
      .map(({ id, name, category, thumbUrl }) => ({ id, name, category, thumbUrl })) });
    const previous = libraryAssetNamesRef.current;
    const next = new Map();
    for (const asset of readyAssets || []) {
      if (asset?.id && asset?.name) next.set(asset.id, asset.name);
    }
    let changed = next.size !== previous.size;
    if (!changed) {
      for (const [id, name] of next) {
        if (previous.get(id) !== name) {
          changed = true;
          break;
        }
      }
    }
    if (!changed) return;
    libraryAssetNamesRef.current = next;
    setLibraryAssetNames(next);
  }, []);

  function handleAssetDeleted(asset) {
    // A deleted asset may no longer exist on the server, so drop it from the draft too.
    const affected = references.filter((item) => item.uploadId === asset.id && item.file === null);
    if (affected.length === 0) return;
    const ids = new Set(affected.map(item => item.id));
    if (editReferences(items => items.filter(item => !ids.has(item.id)))) affected.forEach(releaseReference);
  }

  function handleComposerDragOver(event) {
    if (desktop && !isAssetDrag(event.dataTransfer) && hasDraggedFiles(event.dataTransfer)) {
      event.preventDefault();
      event.dataTransfer.dropEffect = runLocked || referenceKinds.length === 0 ? 'none' : 'copy';
      setAssetDropActive(true);
      return;
    }
    if (!isAssetDrag(event.dataTransfer)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = composerAssetHint ? 'none' : 'copy';
    setAssetDropActive(true);
  }

  function handleComposerDrop(event) {
    if (desktop && !isAssetDrag(event.dataTransfer) && hasDraggedFiles(event.dataTransfer)) {
      event.preventDefault();
      setAssetDropActive(false);
      addDroppedFiles(Array.from(event.dataTransfer.files || []));
      return;
    }
    if (!isAssetDrag(event.dataTransfer)) return;
    event.preventDefault();
    setAssetDropActive(false);
    const asset = readDraggedAsset(event.dataTransfer);
    if (asset) addAssetToComposer(asset);
  }

  // Files dragged in from Explorer join the references of their kind, through
  // the same checks as the upload buttons.
  function addDroppedFiles(files) {
    if (runLocked || files.length === 0) return;
    const usable = new Set(referenceKinds.map((item) => item.kind));
    const byKind = new Map();
    let ignored = 0;
    files.forEach((file) => {
      const kind = droppedFileKind(file);
      if (!kind || !usable.has(kind)) {
        ignored += 1;
        return;
      }
      byKind.set(kind, [...(byKind.get(kind) || []), file]);
    });
    const pending = Array.from(byKind, ([kind, kindFiles]) => (
      handleReferenceUpload({ target: { files: kindFiles, value: '' } }, kind)
    ));
    Promise.all(pending).then(() => {
      if (!ignored) return;
      setApiError(referenceKinds.length === 0
        ? `「${taskOption.label}」不使用参考素材，请切换到图生视频、全能参考等任务后再拖入`
        : `已忽略 ${ignored} 个当前任务不支持的文件`);
    });
  }

  function fillPromptFromAgent(text) {
    if (runLocked || !text.trim()) return false;
    setIdea(text.trim());
    closeAgentIfDrawer();
    if (desktop) focusComposer();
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

  const livePricing = billing?.pricing || null;
  const activeVideoPrices = livePricing?.videoModels || {};
  const activeImagePrices = livePricing?.imageModels || {};
  const activeUpscalePrices = livePricing?.imageUpscale || {};
  const activeResolutionMultipliers = livePricing?.videoResolutionMultipliers || {};
  const creditBalance = billing?.balance ?? auth?.user?.creditBalance ?? 0;
  const petAwake = billing?.workspacePetAwake ?? (auth?.user?.lifetimeRechargeCny > 0);
  const yuanHint = creditYuanHint(livePricing);
  const estimatedYuan = estimatedCreditCost !== null && yuanHint !== null
    ? estimatedCreditCost * yuanHint
    : null;
  const perVideoPriceLabel = perVideoModel && estimatedCreditCost !== null
    ? (estimatedYuan !== null
      ? `本条 ${estimatedCreditCost} 积分（约 ¥${estimatedYuan.toFixed(estimatedYuan < 10 ? 2 : 1)}）`
      : `本条 ${estimatedCreditCost} 积分`)
    : '';
  const zexiStatus = zexiModels[jimengModel]?.status;
  const providerNotice = zexiStatus === 'unavailable'
    ? '泽西官网维护中，该模型的调用可能受限，请优先选择其他模型。'
    : modelProvider(jimengModel) === 'ark' && mediaKind === 'video' && taskType !== 'text2video'
    ? '方舟通道不支持含真人人脸的参考图或视频，含真人素材请改用即梦模型。'
    : '';
  const hasEnoughCredits = estimatedCreditCost === null || creditBalance >= estimatedCreditCost;
  const submissionPaused = Boolean(submissionControl?.paused && !isAdmin);

  useEffect(() => {
    if (creationDefaultsAppliedRef.current || !draftReady || !creationDefaults || !modelSettings.availability) return;
    creationDefaultsAppliedRef.current = true;
    // A draft restored on this device, or one the user already started, wins.
    if (draftRestored || idea || references.length) return;
    const fresh = creationDraftFromDefaults(creationDefaults, modelSettings.availability, isAdmin);
    setTaskType(fresh.taskType);
    setJimengModel(fresh.selectedModel);
    setRatio(fresh.ratio);
    setResolution(fresh.draftResolution);
    setDuration(fresh.draftDuration);
    if (creationDefaults.folderKey) outputFolders.select(creationDefaults.folderKey);
  }, [creationDefaults, draftReady, draftRestored, idea, isAdmin, modelSettings.availability, outputFolders,
    references.length, setDuration, setJimengModel, setRatio, setResolution, setTaskType]);
  const activeProject = useMemo(
    () => projects.find((project) => project.id === activeRunId) || null,
    [activeRunId, projects],
  );
  const autoRetry = activeProject?.autoRetry;
  const autoRetryError = retryRequestError?.runId === activeRunId ? retryRequestError.message : autoRetry?.error;
  const activeFailureReason = activeProject?.scenes?.find(
    (scene) => scene.status === 'failed' && scene.error,
  )?.error || activeProject?.error;
  const activeTaskType = activeProject ? inferProjectTaskType(activeProject) : taskType;
  const activeTaskOption = getTaskTypeOption(activeTaskType);
  const activeMediaKind = activeProject?.mediaType || taskMediaKind(activeTaskType);
  const activeScene = activeProject?.scenes?.[0] || null;
  const activeMediaUrls = activeScene?.mediaUrls?.length
    ? activeScene.mediaUrls
    : finalVideoUrl
      ? [finalVideoUrl]
      : [];
  // Image results are tiles of the run's ratio; while generating, one empty
  // tile per requested image holds the final layout.
  const activeImageAspect = resultAspect(activeProject?.ratio, activeProject?.width, activeProject?.height);
  const activeImageRatio = `${activeImageAspect} / 1`;
  const activeImageTileCount = activeMediaUrls.length
    || Math.min(Math.max(Number(activeProject?.generateNum) || 1, 1), 10);
  const singleProjects = useMemo(
    () => projects.filter((project) => project.creationMode === 'single'),
    [projects],
  );
  const recentProjects = useMemo(() => desktop
    ? [...singleProjects].sort((left, right) => Number(right.createdAt || 0) - Number(left.createdAt || 0)).slice(0, 20)
    : [], [desktop, singleProjects]);
  const desktopSelectedRuns = useMemo(
    () => (desktop ? selectDesktopRuns(recentProjects, desktopTaskPrefs) : {
      sidebarRuns: [], feedRuns: [], pinnedSet: new Set(), hiddenFailedCount: 0,
    }),
    [desktop, desktopTaskPrefs, recentProjects],
  );
  const handleRenameDesktopProject = useCallback((runId, nextTitle) => {
    updateDesktopTaskPrefs((current) => renameDesktopRun(current, runId, nextTitle));
  }, [updateDesktopTaskPrefs]);
  const handleTogglePinDesktopProject = useCallback((runId) => {
    updateDesktopTaskPrefs((current) => togglePinnedRun(current, runId));
  }, [updateDesktopTaskPrefs]);
  const handleToggleShowFailedRuns = useCallback(() => {
    updateDesktopTaskPrefs((current) => ({ ...current, showFailed: !current.showFailed }));
  }, [updateDesktopTaskPrefs]);
  const inFlightCount = useMemo(
    () => projects.filter((project) => activeRunStatuses.has(project.status)).length,
    [projects],
  );
  const serviceState = useServiceHealth();
  const networkOffline = serviceState === 'offline' && navigator.onLine === false;
  const agentWorkspace = useMemo(() => ({
    draft, availability: modelSettings.availability, isAdmin,
    folder: outputFolders.selected.name, folders: outputFolders.folders,
    inFlightCount, serviceState, submissionPaused: submissionControl ? submissionPaused : null,
  }), [draft, modelSettings.availability, isAdmin, outputFolders.selected.name, outputFolders.folders, inFlightCount, serviceState, submissionControl, submissionPaused]);
  const serviceStateLabel = serviceState === 'offline'
    ? '创作服务离线'
    : serviceState === 'pending'
      ? '正在连接创作服务'
      : '创作服务在线';
  const submitLabel = isSubmitting
    ? '提交中'
    : submitAccepted
      ? '已提交'
    : submissionPaused
      ? '已暂停'
      : !modelAvailable
        ? (modelLockReason ? '维护中' : '模型已下架')
      : hasEnoughCredits || draftError || availabilityError
        ? '生成'
        : '积分不足';
  // The toolbar adapts to the composer's own width: with both side panels open
  // the column is far narrower than the window. (A CSS container query would
  // contain the fixed-position bottom sheets, so the width is measured instead.)
  const composerRef = useRef(null);
  const promptSizeRef = useRef(null);
  const submitWrapRef = useRef(null);
  const blockedHintTimerRef = useRef(0);
  const [composerWidth, setComposerWidth] = useState(760);
  const [rootFontSize, setRootFontSize] = useState(() => {
    if (typeof document === 'undefined') return 16;
    return parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
  });
  const [blockedHintKey, setBlockedHintKey] = useState(null);
  useEffect(() => {
    const node = composerRef.current;
    if (!node || typeof ResizeObserver === 'undefined') return undefined;
    const observer = new ResizeObserver(([entry]) => {
      setComposerWidth(entry.contentRect.width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);
  useEffect(() => {
    if (typeof document === 'undefined' || typeof MutationObserver === 'undefined') return undefined;
    const observer = new MutationObserver(() => {
      setRootFontSize(parseFloat(getComputedStyle(document.documentElement).fontSize) || 16);
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-desktop-text-size', 'style', 'class'],
    });
    return () => observer.disconnect();
  }, []);
  const hasActiveResult = Boolean(activeRunId) && runStatus !== 'idle';
  const downloadingVideo = resultDownloads.has(resultDownloadKey());
  // Once there is work on the page the greeting steps back so results stay in view.
  const heroCompact = hasActiveResult || Number(historyTotal) > 0;
  const insufficientCreditsHint = `积分不足：本次需要 ${formatNumber(estimatedCreditCost, '0')} 积分，当前余额 ${formatNumber(creditBalance, '0')} 积分`;
  // Why 生成 is unavailable, shown as an on-demand popover when clicking submit.
  const submitBlocked = networkOffline || submissionPaused || Boolean(draftError) || Boolean(availabilityError);
  const submitBlocker = networkOffline ? '当前离线，恢复网络后再提交' : submissionPaused
    ? '任务提交功能暂时关闭'
    : availabilityError || draftError || (hasEnoughCredits ? '' : `${insufficientCreditsHint}，点击按钮前往充值`);
  const activeBlockedKey = submitBlocked && submitBlocker ? `${taskType}:${submitBlocker}` : '';
  const blockedHintOpen = Boolean(activeBlockedKey) && blockedHintKey === activeBlockedKey;
  const submitHintId = useId();
  useEffect(() => {
    if (!blockedHintOpen) return undefined;
    const handlePointerDown = (event) => {
      if (!submitWrapRef.current?.contains(event.target)) {
        setBlockedHintKey(null);
      }
    };
    const handleEscape = (event) => {
      if (event.key === 'Escape') {
        setBlockedHintKey(null);
      }
    };
    document.addEventListener('pointerdown', handlePointerDown);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('pointerdown', handlePointerDown);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [blockedHintOpen]);
  useEffect(() => () => window.clearTimeout(blockedHintTimerRef.current), []);
  const referenceKinds = [
    { kind: 'image', label: '图片', icon: ComposerImageIcon, count: imageRefs.length, max: referenceLimits.image[1] },
    { kind: 'video', label: '视频', icon: ComposerVideoIcon, count: videoRefs.length, max: referenceLimits.video || 0 },
    { kind: 'audio', label: '音频', icon: ComposerAudioIcon, count: audioRefs.length, max: referenceLimits.audio || 0 },
  ].filter((item) => item.max > 0);
  const composerSize = composerWidth < 560 ? 'narrow' : composerWidth < 700 ? 'medium' : 'wide';
  const widthRem = composerWidth / (rootFontSize || 16);
  const refCostRem = referenceKinds.length === 0
    ? 0
    : referenceKinds.length === 1
      ? 5.5
      : referenceKinds.length * 3.8;
  const availableRem = widthRem - refCostRem;
  const toolbarDensity = availableRem >= 40
    ? 'full'
    : availableRem >= 34
      ? 'medium'
      : availableRem >= 24
        ? 'compact-params'
        : 'compact-icons';
  // One message under the composer at a time, most urgent first.
  const composerNotice = apiError
    ? { tone: 'danger', text: formatUserError(apiError), onDismiss: () => setApiError('') }
    : serviceState === 'offline'
      ? { tone: 'danger', text: '暂时无法连接创作服务，可以继续编辑草稿。联网后再提交即可。' }
      : billingError
        ? { tone: 'danger', text: formatUserError(billingError), onDismiss: () => setBillingError('') }
        : providerNotice ? { tone: 'info', text: providerNotice } : null;
  const showInspiration = taskType === 'text2video'
    && !historyLoading
    && historyTotal === 0
    && (!activeRunId || runStatus === 'idle');
  // New accounts see two official samples where their history will appear.
  const showSampleVideos = !historyLoading
    && historyTotal === 0
    && (!activeRunId || runStatus === 'idle');

  useEffect(() => {
    const activeImageUrls = imageUrls.current;
    return () => {
      activeRunIdRef.current = '';
      pollVersionRef.current += 1;
      timers.current.forEach((timer) => clearTimeout(timer));
      activeImageUrls.forEach((url) => URL.revokeObjectURL(url));
      activeImageUrls.clear();
    };
  }, []);

  // Focus, account changes, refunds and task updates can all request a new
  // balance. Never let a slower, older reply replace newer prices or funds.
  const activeBillingRead = useRef(null);
  const refreshBilling = useCallback(() => {
    activeBillingRead.current?.abort();
    const controller = new AbortController();
    activeBillingRead.current = controller;
    return apiRequest('/billing/me', {
      authToken: auth?.token, signal: controller.signal,
      requestPolicy: { requestLabel: '读取积分', timeoutMs: 12000 },
    }).then(latest => {
      if (controller.signal.aborted) return;
      setBilling(latest);
      setBillingError('');
    }).catch(error => {
      if (!controller.signal.aborted) throw error;
    }).finally(() => {
      if (activeBillingRead.current === controller) activeBillingRead.current = null;
    });
  }, [auth?.token]);

  useEffect(() => {
    let isMounted = true;
    refreshBilling().catch(error => setBillingError(error.message));

    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSubmissionControl(current => currentSiteControl(current, control));
      })
      .catch(() => {
        // The backend remains authoritative; a failed status check must not hide the workspace.
      });

    return () => {
      isMounted = false;
      activeBillingRead.current?.abort();
    };
  }, [refreshBilling, auth?.user?.creditBalance]);

  useEffect(() => {
    function onControl({ detail }) {
      setSubmissionControl(current => currentSiteControl(current, detail));
      if (!detail.paused) setApiError(current => current === SUBMISSION_PAUSED_MESSAGE ? '' : current);
    }
    window.addEventListener(SITE_CONTROL_EVENT, onControl);
    return () => window.removeEventListener(SITE_CONTROL_EVENT, onControl);
  }, []);

  useEffect(() => {
    let isMounted = true;

    apiRequest('/agent/runs?active=true', {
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
        // The refresh only lists in-flight tasks. Keep the selected result so
        // renewing the session cannot erase its download, images or retry data.
        const selected = activeRunIdRef.current;
        setProjects((current) => nextProjects.reduce(mergeRunSnapshot, desktop
          ? current : current.filter((project) => project.id === selected)));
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
  }, [auth?.token, desktop]);

  useEffect(() => {
    if (!desktop) return undefined;
    const controller = new AbortController();
    apiRequest('/agent/runs?limit=20', {
      authToken: auth?.token,
      requestPolicy: apiRequestPolicies.agentRunStatus,
      signal: controller.signal,
    }).then((runs) => {
      if (!Array.isArray(runs) || controller.signal.aborted) return;
      const recent = runs.filter((run) => run.creationMode === 'single');
      setProjects((current) => recent.reduce(mergeRunSnapshot, current));
    }).catch(() => {
      // Active tasks and the full history have their own loading and error states.
    });
    return () => controller.abort();
  }, [auth?.token, desktop]);

  function clearTaskTimers() {
    timers.current.forEach((timer) => clearTimeout(timer));
    timers.current = [];
    pollFailureRef.current = { runId: '', attempts: 0 };
    pollVersionRef.current += 1;
  }

  useEffect(() => {
    const onFocus = () => { refreshBilling().catch(() => {}); };
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, [refreshBilling]);

  function syncAgentRun(latestRun) {
    // Multiple SSE records can arrive in one network chunk before React renders.
    latestRunVersionRef.current = {
      id: latestRun.id, updatedAt: latestRun.updatedAt, status: latestRun.status, autoRetry: latestRun.autoRetry,
    };
    if (activeRunIdRef.current !== latestRun.id) {
      activeRunIdRef.current = latestRun.id;
      setActiveRunId(latestRun.id);
    }
    const monitoring = activeRunStatuses.has(latestRun.status) || Boolean(latestRun.autoRetry?.enabled);
    setIsGenerating(monitoring);
    setProgress(latestRun.progress ?? 0);
    setRunStatus(latestRun.status);
    setApiStatus(`任务状态：${runStageLabel(latestRun.stage, latestRun.mediaType)}`);
    setQueueInfo(latestRun.officialQueue || latestRun.queue || null);
    setFinalVideoUrl(latestRun.finalVideoUrl || '');
    setProjects((current) => [
      latestRun,
      ...current.filter((project) => project.id !== latestRun.id),
    ].sort((left, right) => Number(right.updatedAt || 0) - Number(left.updatedAt || 0)));

    if (latestRun.status === 'failed' && !latestRun.autoRetry?.enabled) {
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

    return !monitoring;
  }

  async function pollAgentRun(runId) {
    if (activeRunIdRef.current !== runId || submissionInFlightRef.current || retryChangeRef.current === runId) return;
    const version = ++pollVersionRef.current;
    const isCurrent = () => version === pollVersionRef.current && activeRunIdRef.current === runId && !submissionInFlightRef.current;
    try {
      const latestRun = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}?follow_retry=true`, {
        authToken: auth?.token,
        requestPolicy: apiRequestPolicies.agentRunStatus,
      });
      if (!isCurrent()) return;
      pollFailureRef.current = { runId: latestRun.id, attempts: 0 };
      const isFinished = syncAgentRun(latestRun);

      if (isFinished) {
        clearTaskTimers();
      } else {
        const nextDelay = sseHealthyRef.current ? AGENT_POLL_FALLBACK_INTERVAL : AGENT_POLL_INTERVAL;
        timers.current = [setTimeout(() => pollAgentRunRef.current?.(latestRun.id), nextDelay)];
      }

      if (isFinished || latestRun.id !== runId || (
        latestRun.creditRefundedAt && latestRun.creditRefundedAt !== activeProject?.creditRefundedAt
      )) {
        refreshBilling().catch((error) => setBillingError(error.message));
      }
    } catch (error) {
      if (!isCurrent()) return;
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
        timers.current = [setTimeout(() => pollAgentRunRef.current?.(runId), retryDelay)];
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

  useRunEvents({ authToken: auth?.token, projects, activeRunIdRef, sseHealthyRef,
    remove: (id) => removeProjectRef.current?.(id),
    merge: (run) => setProjects((current) => mergeRunSnapshot(current, run)),
    syncActive: (run) => {
      if (submissionInFlightRef.current || retryChangeRef.current === run.id) return;
      if (staleRunSnapshot(activeProject, run) || staleRunSnapshot(latestRunVersionRef.current, run)) return;
      // Ignoring stale progress must leave the current fallback poll intact.
      clearTaskTimers();
      if (!Array.isArray(run.scenes) || !['generating', 'reconciling', 'completed', 'cancelled'].includes(run.status)) {
        // Queue details and retry successors are only available via the status endpoint.
        pollAgentRunRef.current?.(run.id);
        return;
      }
      const previous = latestRunVersionRef.current?.id === run.id ? latestRunVersionRef.current : activeProject;
      const progressOnly = activeRunStatuses.has(run.status) && !run.autoRetry && run.autoRetryRootId;
      if (progressOnly && (!previous?.autoRetry || previous.id !== run.id || previous.updatedAt === run.updatedAt)) {
        // A reconnect or an older server can signal a switch with a tied timestamp.
        pollAgentRunRef.current?.(run.id);
        return;
      }
      // A normal progress event omits the switch. Keep the stop control and
      // use the scheduled detail refresh instead of a GET per progress tick.
      if (!syncAgentRun(progressOnly ? { ...run, autoRetry: previous.autoRetry } : run)) {
        const nextDelay = sseHealthyRef.current ? AGENT_POLL_FALLBACK_INTERVAL : AGENT_POLL_INTERVAL;
        timers.current = [setTimeout(() => pollAgentRunRef.current?.(run.id), nextDelay)];
      }
      if (['completed', 'cancelled'].includes(run.status)) {
        refreshBilling().catch((error) => setBillingError(error.message));
      }
    },
    refreshBilling, billingError: setBillingError });

  useEffect(() => {
    // Keep the ref in sync so long-lived callbacks (SSE stream) can read the
    // active record without capturing stale state.
    activeRunIdRef.current = activeRunId;
  }, [activeRunId]);

  function releaseReference(item) {
    uploads.cancel(item.uploadKey);
    if (item.url?.startsWith('blob:')) {
      URL.revokeObjectURL(item.url);
      imageUrls.current.delete(item.url);
    }
  }

  function referenceKindLimit(limits, kind) {
    if (kind === 'image') return limits.image[1];
    if (kind === 'video') return limits.video || 0;
    return limits.audio || 0;
  }

  function trimReferencesForTask(nextTaskType, nextModel) {
    const limits = getReferenceLimits(nextTaskType, nextModel, videoRefs.length);
    const capacity = {
      image: referenceKindLimit(limits, 'image'),
      video: referenceKindLimit(limits, 'video'),
      audio: referenceKindLimit(limits, 'audio'),
    };
    const kept = [];
    const dropped = [];
    references.forEach((item) => {
      if (capacity[item.mediaKind] > 0 && (limits.total == null || kept.length < limits.total)) {
        capacity[item.mediaKind] -= 1;
        kept.push(item);
      } else {
        dropped.push(item);
      }
    });
    if (dropped.length > 0 || (isMultimodal && idea.includes('@'))) {
      dropped.forEach(releaseReference);
      setReferences(keepMentionNames(kept));
    }
  }

  function applyTaskType(nextTaskType) {
    uploadSelectionVersion.current += 1;
    if (runLocked || nextTaskType === taskType) return;
    const models = getTaskModels(nextTaskType);
    const nextSelection = models.includes(selectedModel)
      && isModelAvailable(nextTaskType, selectedModel, modelSettings.availability)
      ? selectedModel : null;
    const nextModel = getSelectedTaskModel(nextTaskType, nextSelection, modelSettings.availability);
    const nextRatios = getTaskRatios(nextTaskType, nextModel);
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
    uploadSelectionVersion.current += 1;
    if (!isModelAvailable(taskType, nextModel, modelSettings.availability)) return;
    setJimengModel(nextModel);
    const nextRatios = getTaskRatios(taskType, nextModel);
    if (nextRatios.length > 0 && !nextRatios.includes(ratio)) setRatio(nextRatios.includes('16:9') ? '16:9' : nextRatios[0]);
    setResolution(pickResolution(getTaskResolutions(taskType, nextModel), resolution, mediaKind));
    const nextRange = getTaskDurationRange(taskType, nextModel);
    if (nextRange) setDuration((current) => clampToRange(current, nextRange));
    setGenerateNum((current) => clampToRange(current, getGenerateNumRange(nextModel)));
    if (isMultimodal) trimReferencesForTask(taskType, nextModel);
  }

  async function loadProjectReferences(project) {
    const slots = [
      ...(project.imageIds || []).map((uploadId, index) => ({
        uploadId,
        kind: 'image',
        name: project.imageNames?.[index] || `参考图 ${index + 1}`,
        roleName: project.imageRoles?.[index] || '',
        libraryName: libraryAssetNamesRef.current.get(uploadId) || '',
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
        const url = slot.kind === 'image'
          ? await loadAssetThumbUrl(slot.uploadId, auth?.token, { sessionKey: auth?.user?.id })
          : URL.createObjectURL(await apiBlobRequest(`/agent/uploads/${encodeURIComponent(slot.uploadId)}`, {
            authToken: auth?.token,
          }));
        return {
          id: `history-${project.id}-${slot.uploadId}-${index}`,
          name: slot.name,
          ...(slot.libraryName ? { libraryName: slot.libraryName } : {}),
          roleName: slot.roleName,
          url,
          file: null,
          uploadId: slot.uploadId,
          mediaKind: slot.kind,
          ...(slot.kind === 'video' ? { durationSeconds: await readMediaDuration(url) } : {}),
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
    uploadSelectionVersion.current += 1;
    // 样片转正片 / 视频超分不是创作台任务：打开这类记录时草稿退回文生视频。
    const projectTaskType = inferProjectTaskType(project);
    const nextTaskType = isFollowUpTaskType(projectTaskType) ? 'text2video' : projectTaskType;
    const models = getTaskModels(nextTaskType);
    const nextModel = models.includes(project.jimengModel)
      ? project.jimengModel
      : getDefaultTaskModel(nextTaskType, modelSettings.availability);
    const nextRatios = getTaskRatios(nextTaskType, nextModel);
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
    setGenerateNum(clampToRange(Number(project.generateNum) || 1, getGenerateNumRange(nextModel)));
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
      if (project.summaryOnly) project = await apiRequest('/agent/runs/' + encodeURIComponent(project.id), { authToken: auth?.token });
      const restoredReferences = await loadProjectReferences(project);
      if (restoreDraftRequestRef.current !== requestId) {
        restoredReferences.forEach((item) => URL.revokeObjectURL(item.url));
        return;
      }

      clearTaskTimers();
      references.forEach(releaseReference);
      restoredReferences.forEach((item) => imageUrls.current.add(item.url));
      submissionAttemptRef.current = null;

      applyProjectDraftFields(project);
      setReferences(restoredReferences);
      setActiveRunId('');
      activeRunIdRef.current = '';
      setIsGenerating(false);
      setProgress(0);
      setFinalVideoUrl('');
      setRunStatus('idle');
      setQueueInfo(null);
      setApiStatus(statusMessage);
      if (desktop) {
        openDesktopView('create', () => {
          requestDesktopStageBottom(false);
        });
      } else {
        if (isPhoneRef.current) setMobileView('create');
        requestAnimationFrame(() => scrollWorkspace({ top: 0, behavior: 'smooth' }));
      }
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
  // Bumped on every open, so reopening the run that is already shown (e.g.
  // from the phone 任务 tab) still scrolls to it.
  const [revealRequest, setRevealRequest] = useState(0);
  useEffect(() => {
    if (!revealResultRef.current) return;
    const panel = resultPanelRef.current;
    if (!panel) return;
    revealResultRef.current = false;
    const { top } = panel.getBoundingClientRect();
    const headerHeight = document.querySelector('.workspace-shell :is(.app-header, .dt-titlebar)')?.offsetHeight || 0;
    if (top >= headerHeight && top < window.innerHeight * 0.6) return;
    const reduceMotion = motionReduced();
    panel.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' });
  }, [activeRunId, runStatus, revealRequest, mobileView]);

  async function openProject(project) {
    if (submissionInFlightRef.current) return;
    const requestId = ++restoreDraftRequestRef.current;
    try {
      if (project.summaryOnly || (project.mediaType !== 'image' && project.status !== 'completed')) {
        const followRetry = project.status === 'completed' ? '' : '?follow_retry=true';
        project = await apiRequest(`/agent/runs/${encodeURIComponent(project.id)}${followRetry}`, {
          authToken: auth?.token, requestPolicy: apiRequestPolicies.agentRunStatus,
        });
      }
      if (requestId !== restoreDraftRequestRef.current || submissionInFlightRef.current) return;
    } catch (error) {
      if (requestId === restoreDraftRequestRef.current) {
        setRestoringProjectId('');
        setApiError(error.status === 404 ? '这条任务已被删除或无法查看，请在历史记录中选择其他作品。' : error.message);
        if (desktop) focusComposer();
      }
      return;
    }
    // The result panel lives on the 创作 tab.
    if (desktop) {
      openDesktopView('create', () => {
        requestDesktopStageBottom(true);
      });
    } else {
      revealResultRef.current = true;
      setRevealRequest((count) => count + 1);
      if (isPhoneRef.current) setMobileView('create');
    }
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    // Viewing a result must not change the user's unsent draft. Only the
    // explicit 重新编辑 action restores the prompt, settings and references.
    setRetryRequestError(null);

    if (!syncAgentRun(project)) {
      timers.current = [setTimeout(() => pollAgentRunRef.current?.(project.id), 400)];
    }
  }

  // 将预览区提交的后续处理任务并入历史，并刷新余额。
  function handleFollowUpCreated(run) {
    setProjects((current) => mergeRunSnapshot(current, run));
    setApiStatus(FOLLOW_UP_SUBMITTED);
    refreshBilling().catch(() => {});
  }

  function removeProjectFromHistory(runId) {
    removeProjectsFromHistory([runId]);
  }

  function removeProjectsFromHistory(runIds) {
    const deleted = new Set(runIds);
    setProjects((current) => current.filter((project) => !deleted.has(project.id)));
    setConfirmDeleteId((current) => (deleted.has(current) ? '' : current));
    if (desktop) updateDesktopTaskPrefs((current) => pruneDesktopTaskPrefs(current, runIds));
    if (!deleted.has(activeRunIdRef.current)) return;
    clearTaskTimers();
    setActiveRunId('');
    setRunStatus('idle');
    setIsGenerating(false);
    setFinalVideoUrl('');
    setProgress(0);
    setQueueInfo(null);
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
    confirmDeleteTimerRef.current = projectId ? setTimeout(() => setConfirmDeleteId(''), 3200) : null;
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

  function resultDownloadKey(fileIndex) {
    return `${activeRunId}:${fileIndex ?? 'video'}`;
  }

  async function sharePendingFile() {
    const pending = pendingShare;
    if (!pending) return;
    setPendingShare(null);
    try {
      await shareFile(pending.file);
    } catch (error) {
      setResultDownloadStatus({ runId: pending.runId, error: true, message: error.message || '无法打开分享面板，请重试。' });
    }
  }

  async function downloadActiveResult(fileIndex) {
    if (!activeProject) {
      setResultDownloadStatus({ runId: activeRunId, error: true, message: '任务信息已更新，请从历史记录重新打开作品。' });
      return;
    }
    const key = resultDownloadKey(fileIndex);
    const downloads = activeDownloads.current;
    if (downloads.has(key)) return;
    const controller = new AbortController();
    downloads.set(key, controller);
    setResultDownloads((current) => new Set(current).add(key));
    setResultDownloadStatus(null);
    try {
      const result = await downloadHistoryItem(
        { kind: 'run', run: activeProject },
        { authToken: auth?.token, userId: auth?.user?.id, signal: controller.signal,
          fileIndex, preferShare: isPhoneRef.current && shareSupported },
      );
      if (controller.signal.aborted) return;
      if (result?.outcome === 'needs-tap') setPendingShare({ runId: activeProject.id, file: result.file });
      const message = downloadLocationMessage(result);
      if (message) setResultDownloadStatus({ runId: activeProject.id, message, filePath: result?.filePath || '' });
    } catch (error) {
      if (controller.signal.aborted) return;
      setResultDownloadStatus({
        runId: activeProject.id,
        error: true,
        message: error instanceof TypeError ? '下载失败，请检查网络后重试。' : error.message,
      });
    } finally {
      downloads.delete(key);
      setResultDownloads((current) => {
        const next = new Set(current);
        next.delete(key);
        return next;
      });
    }
  }

  // The player box takes the run's own ratio; the stylesheet caps its height.
  function resultPreviewStyle(sourceRatio) {
    const [rawWidth, rawHeight] = String(sourceRatio || '16:9').split(':');
    return { '--result-ratio': `${Number(rawWidth) || 16} / ${Number(rawHeight) || 9}` };
  }

  async function handleReferenceUpload(event, kind) {
    const files = Array.from(event.target.files || []);
    event.target.value = '';
    if (files.length === 0) return;
    const selectionVersion = uploadSelectionVersion.current;
    const invalid = [];
    const allowed = [];
    try {
      for (const file of files) {
        const error = await uploads.validate(file, kind);
        if (error) invalid.push(error); else allowed.push(file);
      }
    } catch (error) { setApiError(error.message); return; }
    if (selectionVersion !== uploadSelectionVersion.current || submissionInFlightRef.current) return;
    const kindLabel = REFERENCE_KIND_LABELS[kind];
    const supportedFiles = allowed.filter((file) => isSupportedReferenceFile(file, kind));
    const unsupportedCount = allowed.length - supportedFiles.length;
    const maxForKind = referenceKindLimit(referenceLimits, kind);
    const currentOfKind = references.filter((item) => item.mediaKind === kind).length;
    const withVideo = kind === 'video' ? referenceLimits.withVideo : null;
    if (withVideo && (imageRefs.length > withVideo.image || audioRefs.length > withVideo.audio)) {
      setApiError(`添加视频后最多保留 ${withVideo.image} 张图片和 ${withVideo.audio} 段音频，请先移除超出部分。`);
      return;
    }
    const totalLimit = referenceLimits.total ?? Infinity;
    const room = Math.max(0, Math.min(maxForKind - currentOfKind, totalLimit - references.length));

    if (invalid.length) {
      setApiError(invalid.join('；'));
    } else if (unsupportedCount > 0) {
      setApiError(`已忽略 ${unsupportedCount} 个不支持的文件，请上传有效的参考${kindLabel}。`);
    } else if (supportedFiles.length > room) {
      setApiError(room < maxForKind - currentOfKind
        ? `全能参考素材总数不能超过 ${totalLimit} 个，已忽略超出部分。`
        : `该任务最多上传 ${maxForKind} 个参考${kindLabel}。`);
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
        uploadKey: createUploadKey(),
        uploadStatus: 'queued',
        mediaKind: kind,
      };
    });
    if (accepted.length > 0) setReferences((current) => {
      const remaining = Math.max(0, Math.min(totalLimit - current.length,
        maxForKind - current.filter((item) => item.mediaKind === kind).length));
      accepted.slice(remaining).forEach(releaseReference);
      return [...current, ...accepted.slice(0, remaining)];
    });
    if (kind === 'video') {
      accepted.forEach((item) => {
        readMediaDuration(item.url).then((durationSeconds) => {
          if (!durationSeconds) return;
          setReferences((current) => current.map((reference) => (
            reference.id === item.id && !reference.durationSeconds ? { ...reference, durationSeconds } : reference
          )));
        });
      });
    }
  }

  function updateReferenceRole(referenceId, roleName) {
    setReferences((current) => current.map((item) => (
      item.id === referenceId ? { ...item, roleName } : item
    )));
  }

  // Only materialise implicit labels when changing a selection with mentions.
  // Otherwise deleting an earlier failed upload can silently redirect @图2.
  function keepMentionNames(items) {
    if (!isMultimodal || !idea.includes('@')) return items;
    const roles = new Map(imageRefs.map((item, index) => [item.id, resolvedImageRoles[index]]));
    return items.map(item => roles.has(item.id) && !item.roleName.trim()
      ? { ...item, roleName: roles.get(item.id) } : item);
  }

  function editReferences(change) {
    if (isMultimodal || imageRefs.some(item => item.roleName)) {
      const before = keepMentionNames(references);
      const conflict = changedReferenceMention(idea, before, change(before));
      if (conflict) {
        setApiError('请先修改提示词中的 ' + conflict + '，避免引用到其他素材。');
        return false;
      }
      setApiError(current => current.startsWith('请先修改提示词中的 @') ? '' : current);
    }
    setReferences(current => change(keepMentionNames(current)));
    return true;
  }

  function removeReference(referenceId) {
    const removed = references.find(item => item.id === referenceId);
    if (!removed || !editReferences(items => items.filter(item => item.id !== referenceId))) return;
    releaseReference(removed);
    if (removed.uploadError) setApiError(current => current === removed.uploadError ? '' : current);
  }

  function moveReference(referenceId, direction) {
    editReferences((current) => {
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

  async function uploadReference(item) {
    if (item.uploadId) {
      try {
        await apiRequest('/agent/uploads/' + encodeURIComponent(item.uploadId), {
          method: 'HEAD', authToken: auth?.token, signal: submissionController.current?.signal,
          requestPolicy: { timeoutMs: 12000 },
        });
        return item;
      } catch (error) {
        if (error.status !== 404) throw error;
        if (!item.file) throw new Error('草稿引用的素材已失效，请移除后重新选择：' + item.name, { cause: error });
      }
    }
    if (!item.file) throw new Error('本地素材未能恢复，请移除后重新选择');
    const patch = (changes) => setReferences((current) => current.map((reference) => (
      reference.id === item.id ? { ...reference, ...changes } : reference
    )));
    try {
      const uploaded = await uploads.upload({
        file: item.file, kind: item.mediaKind, key: item.uploadKey,
        onStatus: (uploadStatus) => patch({ uploadStatus, uploadError: '' }),
      });
      const update = {
        uploadId: uploaded.id, uploadStatus: 'ready', uploadError: '',
        ...(uploaded.durationSeconds ? { durationSeconds: uploaded.durationSeconds } : {}),
        ...(item.uploadId ? { submissionUploadId: item.submissionUploadId || item.uploadId } : {}),
      };
      patch(update);
      if (item.uploadError) setApiError(current => current === item.uploadError ? '' : current);
      return { ...item, ...update };
    } catch (error) {
      patch({ uploadStatus: 'error', uploadError: error.message });
      throw error;
    }
  }

  function cancelSubmissionUploads() {
    submissionController.current?.abort();
    uploads.cancelAll();
  }

  async function handleSubmit() {
    if (runLocked || submitAccepted || submissionInFlightRef.current) return;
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
      setApiError(`${insufficientCreditsHint}。`);
      return;
    }
    if (isMultimodal && imageRefs.length > 0) {
      if (hasDuplicateExplicitRoleNames(imageRefs)) {
        setApiError('参考图名称不可重复。');
        return;
      }
    }

    clearTaskTimers();
    activeRunIdRef.current = '';
    setActiveRunId('');
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    const controller = submission.begin();
    if (!controller) return;
    let outcome = 'failed';
    let attempt;

    setIsGenerating(true);
    setProgress(2);
    setRunStatus('queued');
    setQueueInfo(null);
    setApiError('');
    setFinalVideoUrl('');

    try {
      const currentAvailability = await modelSettings.refresh();
      controller.signal.throwIfAborted();
      if (!isModelAvailable(taskType, jimengModel, currentAvailability)) {
        throw new Error(modelLockMessage(taskType, jimengModel, currentAvailability) || '该模型已下架，请选择其他已上架模型后再提交');
      }
      submission.setPhase('uploading');
      const outcomes = await Promise.allSettled(references.map(uploadReference));
      controller.signal.throwIfAborted();
      const failed = outcomes.find((result) => result.status === 'rejected');
      if (failed) throw failed.reason;
      const uploadedReferences = outcomes.map((result) => result.value);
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
        imageRoles: isMultimodal ? resolveReferenceRoleNames(uploadedImages, libraryAssetNamesRef.current) : [],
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
      // Restoring a local file after a 404 can issue a new server ID. Keep its
      // original identity for retries, but always send the current IDs below.
      const identity = item => item.submissionUploadId || item.uploadId;
      const intent = {
        ...payload,
        imageIds: uploadedImages.map(identity),
        videoIds: uploadedVideos.map(identity),
        audioIds: uploadedAudios.map(identity),
      };
      attempt = await pendingSubmission(API_BASE_URL, auth.user.id, ['create', intent], submissionAttemptRef.current);
      controller.signal.throwIfAborted();
      submissionAttemptRef.current = attempt;
      // A folder is a filing preference and may be unavailable after reload.
      if (outputFolders.selectedKey !== UNFILED_FOLDER_KEY) payload.folderKey = outputFolders.selectedKey;
      submission.setPhase('submitting');
      const agentRun = await apiRequest('/agent/runs', {
        signal: controller.signal,
        method: 'POST',
        authToken: auth?.token,
        headers: { 'Idempotency-Key': attempt.key },
        requestPolicy: apiRequestPolicies.createAgentRun,
        // Keep the cost out of the idempotency signature. A lost response
        // followed by a price change must still recover the original run.
        body: JSON.stringify({ ...payload, maxCreditCost: estimatedCreditCost ?? 0 }),
      });

      await attempt.acknowledge(agentRun);
      outcome = 'accepted';
      setRevisedQuote(null);
      setActiveRunId(agentRun.id);
      activeRunIdRef.current = agentRun.id;
      // A successful deliberate click starts a fresh generation, even when
      // its inputs match the preceding task. Failed requests retain the key.
      submissionAttemptRef.current = null;
      setApiStatus(`任务已创建：${agentRun.id}`);
      if (desktop) requestDesktopStageBottom(true);
      syncAgentRun(agentRun);
      refreshBilling().catch(cause => setBillingError(cause.message));
      timers.current = [setTimeout(() => pollAgentRun(agentRun.id), 400)];
      outputFolders.refresh();
    } catch (error) {
      clearTaskTimers();
      const message = controller.signal.aborted ? '上传或提交已取消，已成功上传的素材可继续使用。' : error.message;
      if (attempt?.retire(error)) {
        if (submissionAttemptRef.current === attempt) submissionAttemptRef.current = null;
        setApiError(retiredSubmissionMessage);
      } else {
        setApiError(error.status ? message : submissionError(message, attempt));
      }
      // The chosen folder may have been deleted in another tab; reload the list.
      outputFolders.refresh();
      if (error.message === SUBMISSION_PAUSED_MESSAGE) {
        setSubmissionControl({ paused: true, message: error.message });
      }
      if (error.requiredCredits) {
        setRevisedQuote({ draft: JSON.stringify(draft), credits: error.requiredCredits, original: calculatedCost });
      }
      if (error.requiredCredits || error.status === 402) {
        refreshBilling().catch((cause) => setBillingError(cause.message));
      }
      setRunStatus(error.requiredCredits ? 'idle' : 'failed');
      setIsGenerating(false);
    } finally {
      submission.finish(controller.signal.aborted ? 'cancelled' : outcome);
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
      refreshBilling().catch(cause => setBillingError(cause.message));
    } catch (error) {
      if (activeRunIdRef.current !== runId) return;
      setApiError(error.message);
      timers.current = [setTimeout(() => pollAgentRun(runId), 400)];
    }
  }

  async function setRunAutoRetry(runId, enabled, revision) {
    if (!runId || retryChangeRef.current) return false;
    if (activeRunIdRef.current === runId) clearTaskTimers();
    retryChangeRef.current = runId;
    setRetryChangingRunId(runId);
    setRetryRequestError(null);
    try {
      const updated = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}/auto-retry`, {
        method: 'PATCH',
        authToken: auth?.token,
        body: JSON.stringify(enabled && Number.isSafeInteger(revision) ? { enabled, expectedRevision: revision } : { enabled }),
        requestPolicy: { requestLabel: '更新自动重试', timeoutMs: 12000 },
      });
      if (activeRunIdRef.current === runId && !submissionInFlightRef.current) {
        if (!syncAgentRun(updated)) timers.current = [setTimeout(() => pollAgentRunRef.current?.(updated.id), 400)];
      } else {
        setProjects((current) => mergeRunSnapshot(current, updated));
      }
      if (updated.id !== runId) refreshBilling().catch((error) => setBillingError(error.message));
      return true;
    } catch (error) {
      setRetryRequestError({ runId, message: error.message });
      if (activeRunIdRef.current === runId && !submissionInFlightRef.current) {
        timers.current = [setTimeout(() => pollAgentRunRef.current?.(runId), 400)];
      }
      return false;
    } finally {
      retryChangeRef.current = '';
      setRetryChangingRunId('');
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
    uploadSelectionVersion.current += 1;
    if (submissionInFlightRef.current || !draftReady) return;
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    submissionAttemptRef.current = null;
    const fresh = { ...defaultDraft(), ...creationDraftFromDefaults(creationDefaults, modelSettings.availability, isAdmin) };
    window.clearTimeout(undoTimer.current);
    clearedDraft?.previous.references.forEach(releaseReference);
    if (!desktop && (idea || references.length || transitions.length)) {
      // Keep original file handles and object URLs in memory only. As soon
      // as a new edit replaces this exact empty draft, undo is no longer offered.
      setClearedDraft({ previous: draftSnapshot, fresh, folderKey: outputFolders.selectedKey });
      undoTimer.current = window.setTimeout(() => {
        references.forEach(releaseReference);
        setClearedDraft(null);
      }, 12000);
    } else {
      setClearedDraft(null);
      references.forEach(releaseReference);
    }
    replaceDraft(fresh);
    // A deliberately chosen default folder comes back too; 未归档 leaves the current choice.
    if (creationDefaults?.folderKey && creationDefaults.folderKey !== UNFILED_FOLDER_KEY) {
      outputFolders.select(creationDefaults.folderKey);
    }
    setActiveRunId('');
    activeRunIdRef.current = '';
    setIsGenerating(false);
    setProgress(0);
    setApiError('');
    setFinalVideoUrl('');
    setRunStatus('idle');
    setQueueInfo(null);
    setApiStatus('已清空创作内容');
  }

  const canUndoClear = clearedDraft?.fresh === draftSnapshot;
  function undoClear() {
    if (runLocked || !canUndoClear) return;
    window.clearTimeout(undoTimer.current);
    uploadSelectionVersion.current += 1;
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    replaceDraft(clearedDraft.previous);
    outputFolders.select(clearedDraft.folderKey);
    setClearedDraft(null);
    setApiStatus('已恢复清空前的草稿');
  }

  // Copies a sample's prompt, ratio and length; the model stays the user's own choice.
  function applySampleVideo(sample) {
    if (runLocked) return;
    if (taskType !== 'text2video') applyTaskType('text2video');
    setIdea(sample.prompt);
    setRatio(sample.ratio);
    setDuration(sample.duration);
    if (desktop) focusComposer();
    else scrollWorkspace({ top: 0, behavior: 'smooth' });
  }

  function applyInspiration(template) {
    if (runLocked) return;
    setIdea(template.prompt);
    setRatio(template.ratio);
    setDuration(durationRange ? clampToRange(template.duration, durationRange) : template.duration);
  }

  function handlePrimaryAction() {
    if (runLocked || submitAccepted) return;
    if (submitBlocked) {
      if (activeBlockedKey) {
        setBlockedHintKey(activeBlockedKey);
        window.clearTimeout(blockedHintTimerRef.current);
        blockedHintTimerRef.current = window.setTimeout(() => {
          setBlockedHintKey(null);
        }, 3500);
      }
      return;
    }
    if (!hasEnoughCredits) {
      goToSubpage(onShowCredits);
      return;
    }
    setBlockedHintKey(null);
    window.clearTimeout(blockedHintTimerRef.current);
    handleSubmit();
  }

  // ---------- Windows client ----------
  function showCreation() {
    openDesktopView('create', () => {
      requestDesktopStageBottom(false);
    }, { mode: true });
  }

  function focusComposer() {
    openDesktopView('create', () => {
      window.requestAnimationFrame(() => {
        const composer = composerRef.current;
        composer?.scrollIntoView({ block: 'nearest', behavior: motionReduced() ? 'auto' : 'smooth' });
        (composer?.querySelector('textarea') || composer?.querySelector('button:not(:disabled)'))?.focus({ preventScroll: true });
      });
    });
  }

  function startNewCreation() {
    if (runLocked) return;
    resetWorkspace();
    requestDesktopStageBottom(false);
    focusComposer();
  }

  function startNewDesktopSession() {
    if (desktopPrimaryMode === 'agent') {
      if (desktopAgentHistory?.unavailable || !desktopAgentRef.current) return;
      openDesktopView('agent', () => desktopAgentRef.current?.startNewConversation());
    } else {
      startNewCreation();
    }
  }

  function showTaskHistory(folderKey) {
    if (folderKey) historyNavigationRef.current?.openFolder(folderKey);
    else historyNavigationRef.current?.closeFolder();
    openDesktopView('history', () => {
      requestAnimationFrame(() => scrollWorkspace({ top: 0, behavior: 'auto' }));
    });
  }

  function openSupportDialog() {
    setSupportCopyStatus('');
    setSupportDialogOpen(true);
  }

  function handleHeaderNotification(notification) {
    if (notification.type === 'submission_paused') {
      setSubmissionControl((current) => Number(current?.updatedAt || 0) >= notification.createdAt ? current : ({
        ...current, paused: true, message: notification.message || SUBMISSION_PAUSED_MESSAGE,
        updatedAt: notification.createdAt,
      }));
    }
  }

  // A system toast when a task ends while the window is in the background.
  const notifiedStatusRef = useRef(new Map());
  useEffect(() => {
    if (!desktop) return;
    const seen = notifiedStatusRef.current;
    projects.forEach((project) => {
      const previous = seen.get(project.id);
      seen.set(project.id, project.status);
      if (!previous || !activeRunStatuses.has(previous) || activeRunStatuses.has(project.status)) return;
      if (document.visibilityState === 'visible' && document.hasFocus()) return;
      const subject = String(project.idea || getTaskTypeOption(inferProjectTaskType(project))?.label || '创作任务').slice(0, 60);
      if (project.status === 'completed') {
        void desktopShowNotification({ title: '作品已生成', body: subject });
      } else if (project.status === 'failed' && !project.autoRetry?.enabled) {
        void desktopShowNotification({ title: '任务未完成', body: subject });
      }
    });
  }, [desktop, projects]);

  // Keyboard shortcuts; the handlers are read from panelHandlersRef so they stay current.
  useEffect(() => {
    if (!desktop) return undefined;
    const onKeyDown = (event) => {
      if (event.defaultPrevented || event.isComposing || event.altKey || !(event.ctrlKey || event.metaKey)) return;
      if (document.querySelector('dialog[open], [aria-modal="true"]')) return;
      const actions = panelHandlersRef.current;
      const key = event.key.toLowerCase();
      if (key === 'enter') {
        const target = event.target instanceof Element ? event.target : null;
        if (!document.querySelector('.dt-studio-view:not([hidden])') || (target && target !== document.body && !target.closest('.single-composer'))) return;
        if (!event.repeat) actions.submitFromShortcut?.();
      } else if (key === 'n' && !event.shiftKey) {
        actions.startNewDesktopSession?.();
      } else if (key === 'b') {
        actions.toggleAssets?.();
      } else if (key === 'j') {
        actions.toggleAgent?.();
      } else if (key === 'i' && !event.shiftKey) {
        actions.toggleInspiration?.();
      } else {
        return;
      }
      event.preventDefault();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [desktop]);

  // A file dropped anywhere but a drop target would make WebView2 open it in
  // place of the app, so stray file drops are swallowed.
  useEffect(() => {
    if (!desktop) return undefined;
    const guard = (event) => {
      if (event.defaultPrevented || !hasDraggedFiles(event.dataTransfer)) return;
      event.preventDefault();
      if (event.type === 'dragover') event.dataTransfer.dropEffect = 'none';
    };
    window.addEventListener('dragover', guard);
    window.addEventListener('drop', guard);
    return () => {
      window.removeEventListener('dragover', guard);
      window.removeEventListener('drop', guard);
    };
  }, [desktop]);

  const panelHandlersRef = useRef({});
  useEffect(() => {
    panelHandlersRef.current = {
      submitFromShortcut: handlePrimaryAction,
      startNewDesktopSession,
      toggleAssets: () => updateAssetsOpen(!assetsOpen),
      toggleAgent: () => updateAgentOpen(!agentOpen),
      toggleInspiration: () => setInspiration(!inspirationOpen),
      updateAssetsOpen,
      switchReferenceMode: () => {
        if (canSwitchReferenceType) applyTaskType(suggestedReferenceType);
      },
      addAssetToComposer,
      sendAssetToAgent,
      handleAssetDeleted,
      openProject,
      openNotificationTask(task) {
        if (!desktop && !isDockedLayout()) {
          closeAgentIfDrawer();
          setAssetsOpen(false);
        }
        if (isPhoneRef.current) setMobileView('create');
        openProject({ ...task, summaryOnly: true });
      },
      restoreProjectForEditing,
      deleteProject,
      removeProjectsFromHistory,
      setRunAutoRetry,
      requestDeleteConfirmation,
      openConversationFromHistory,
      selectFolder: outputFolders.select,
      updateAgentOpen,
      fillPromptFromAgent,
      openRunFromAgent,
      openShotFromAgent,
      refreshBilling,
      refreshWorkspaceFromAgent: () => {
        outputFolders.refresh();
        setAssetLibraryRevision((current) => current + 1);
      },
    };
  });

  useEffect(() => {
    if (!notificationTask || !draftReady || isSubmitting) return;
    selectNotificationTask(null);
    if (notificationTask.userId === auth?.user?.id) {
      panelHandlersRef.current.openNotificationTask(notificationTask);
    }
  }, [auth?.user?.id, draftReady, isSubmitting, notificationTask, selectNotificationTask]);

  const handleCloseAssets = useCallback(() => panelHandlersRef.current.updateAssetsOpen(false), []);
  const handleReferenceMode = useCallback(() => panelHandlersRef.current.switchReferenceMode(), []);
  const handleUseAssetInComposer = useCallback((asset) => panelHandlersRef.current.addAssetToComposer(asset), []);
  const handleSendAssetToAgent = useCallback((asset) => panelHandlersRef.current.sendAssetToAgent(asset), []);
  const handlePanelAssetDeleted = useCallback((asset) => panelHandlersRef.current.handleAssetDeleted(asset), []);

  const handleOpenProject = useCallback((project) => panelHandlersRef.current.openProject(project), []);
  const handleRestoreProjectForEditing = useCallback(
    (project, statusMessage) => panelHandlersRef.current.restoreProjectForEditing(project, statusMessage),
    [],
  );
  const handleDeleteProject = useCallback((project) => panelHandlersRef.current.deleteProject(project), []);
  const handleRunsDeleted = useCallback((runIds) => panelHandlersRef.current.removeProjectsFromHistory(runIds), []);
  const handleStopAutoRetry = useCallback((runId) => panelHandlersRef.current.setRunAutoRetry(runId, false), []);
  const handleRequestDeleteConfirmation = useCallback(
    (projectId) => panelHandlersRef.current.requestDeleteConfirmation(projectId),
    [],
  );
  const handleOpenConversationFromHistory = useCallback(
    (conversationId) => panelHandlersRef.current.openConversationFromHistory(conversationId),
    [],
  );
  const handleOpenDesktopConversation = useCallback((conversationId) => {
    openDesktopView('agent', () => desktopAgentRef.current?.selectConversation(conversationId));
  }, [openDesktopView]);
  const handleUpdateDesktopConversation = useCallback((id, changes) => desktopAgentRef.current?.manageConversation(id, changes), []);
  const handleDeleteDesktopConversation = useCallback((id) => desktopAgentRef.current?.manageConversation(id), []);
  const handleUseFolderFromHistory = useCallback((key) => {
    panelHandlersRef.current.selectFolder(key);
    if (desktop) {
      openDesktopView('create', () => {
        requestDesktopStageBottom(false);
      });
      return;
    }
    if (isPhoneRef.current) setMobileView('create');
    scrollWorkspace({ top: 0, behavior: 'smooth' });
  }, [desktop, openDesktopView, requestDesktopStageBottom]);

  const handleCloseAgent = useCallback(() => panelHandlersRef.current.updateAgentOpen(false), []);
  const handleFillPromptFromAgent = useCallback((text) => panelHandlersRef.current.fillPromptFromAgent(text), []);
  const handleOpenRunFromAgent = useCallback((runId) => panelHandlersRef.current.openRunFromAgent(runId), []);
  const handleClearPendingAssets = useCallback(() => setAgentAssetQueue([]), []);
  const handleOpenShotFromAgent = useCallback((shot) => panelHandlersRef.current.openShotFromAgent(shot), []);
  const handleAgentCreditsChanged = useCallback(
    () => panelHandlersRef.current.refreshBilling().catch(() => {}),
    [],
  );
  const handleAgentWorkspaceChanged = useCallback(
    () => panelHandlersRef.current.refreshWorkspaceFromAgent(),
    [],
  );

  const activeResult = hasActiveResult ? (
    <section className="single-result-panel" key={desktop ? (activeRunId || 'active-run') : undefined} aria-live="polite" ref={resultPanelRef}>
      <div className="single-section-heading">
        <div>
          <span>当前任务 · {activeTaskOption.label}</span>
          <strong>{desktop ? resolveDesktopRunTitle(activeProject, desktopTaskPrefs.titles, idea || activeTaskOption.label) : (activeProject?.idea || idea || activeTaskOption.label)}</strong>
        </div>
        <em className={`single-run-status ${runStatus}`}>{runStatusLabels[runStatus] || runStatus}</em>
      </div>
      <div className={`single-result-grid is-${composerSize}`}>
        {activeMediaKind === 'image' ? (
          <ImageResultGrid
            aspect={activeImageAspect}
            count={activeImageTileCount}
            ratio={activeImageRatio}
            overlay={activeMediaUrls.length > 0 ? null : (
              <div className={`single-result-placeholder ${isGenerating ? 'is-generating' : ''}`}>
                {isGenerating ? <Loader2 className="spin" size={28} /> : <ImagePlus size={28} />}
                <span>
                  {runStatus === 'cancelled' ? '已取消生成' : runStatus === 'failed'
                    ? '生成未完成'
                    : activeImageTileCount > 1 ? `正在生成 ${activeImageTileCount} 张图片` : '正在生成图片'}
                </span>
              </div>
            )}
          >
            {activeMediaUrls.length > 0 ? (
              activeMediaUrls.map((url, index) => {
                const downloading = resultDownloads.has(resultDownloadKey(index));
                return (
                  <figure className="single-image-result" data-result-index={index} key={`${url}-${index}`} style={{ '--i': index }}>
                    <RunMedia
                      runId={activeRunId}
                      token={auth?.token}
                      kind="image"
                      index={index}
                      src={url}
                      alt={`生成结果 ${index + 1}`}
                      onOpenImage={(src, image) => openResultPreview({ runId: activeRunId, index, src }, image)}
                    />
                    <button
                      className="single-image-download"
                      aria-busy={downloading}
                      disabled={downloading}
                      onClick={() => downloadActiveResult(index)}
                      type="button"
                    >
                      {downloading ? <Loader2 className="spin" size={14} /> : <Download size={14} />}
                      {downloading ? '下载中…' : saveLabel ? '保存' : '下载'}
                    </button>
                  </figure>
                );
              })
            ) : runStatus === 'failed' || runStatus === 'cancelled' ? null : (
              Array.from({ length: activeImageTileCount }, (_, index) => (
                <div className="single-image-result is-pending" key={`pending-${index}`} aria-hidden="true" style={{ '--i': index }} />
              ))
            )}
          </ImageResultGrid>
        ) : (
          <div
            className="single-result-preview"
            style={resultPreviewStyle(activeProject?.ratio || ratio)}
          >
            {finalVideoUrl ? (
              <RunMedia runId={activeRunId} token={auth?.token} src={finalVideoUrl} controls />
            ) : (
              <div className={`single-result-placeholder ${isGenerating ? 'is-generating' : ''}`}>
                {isGenerating ? <Loader2 className="spin" size={28} /> : <Film size={28} />}
                <span>
                  {runStatus === 'cancelled' ? '已取消生成' : runStatus === 'failed'
                    ? (autoRetry?.enabled ? '等待重新提交' : '生成未完成')
                    : '正在生成片段'}
                </span>
              </div>
            )}
          </div>
        )}
        <aside className="single-result-status" aria-label="任务信息">
          <div className="single-result-state">
            {activeRunStatuses.has(runStatus) ? (
              <LiveProgressBar
                run={activeProject}
                runStatus={runStatus}
                progress={progress}
                isGenerating={isGenerating}
              />
            ) : null}
            <TaskStatusNote queue={queueInfo} stage={activeProject?.stage} />
            {apiStatus === FOLLOW_UP_SUBMITTED ? <p className="single-stage-copy">{apiStatus}</p> : null}
            {runStatus === 'queued' && activeRunId ? (
              <button className="single-cancel-button" onClick={cancelQueuedRun} type="button">
                <X size={15} />
                取消生成
              </button>
            ) : null}
            {runStatus === 'failed' && activeProject ? (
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
            {autoRetry?.canStart && !autoRetry.enabled ? (
              <>
                <p id="workspace-retry-price" className="single-stage-copy">
                  沿用原任务的参数和素材。
                  {Number.isSafeInteger(autoRetry.revision) && Number.isSafeInteger(activeProject.creditCost)
                    ? (activeProject.creditCost > 0 ? `每次最多扣 ${activeProject.creditCost} 积分。` : '需要积分时会暂停。')
                    : '每次提交可能扣除积分。'}
                  失败后继续尝试，可随时停止。
                </p>
                <button
                  aria-busy={retryChangingRunId === activeRunId}
                  aria-describedby="workspace-retry-price"
                  className="single-result-action"
                  disabled={Boolean(retryChangingRunId)}
                  onClick={() => setRunAutoRetry(activeRunId, true, autoRetry.revision)}
                  type="button"
                >
                  {retryChangingRunId === activeRunId ? <Loader2 className="spin" size={16} /> : <RotateCcw size={16} />}
                  自动重试
                </button>
              </>
            ) : null}
            {autoRetry?.attempts > 0 ? (
              <p className="single-stage-copy">已重试 {autoRetry.attempts} 次</p>
            ) : null}
            {autoRetryError ? (
              <p className="single-result-retry-error" role="alert">{formatUserError(autoRetryError)}</p>
            ) : null}
          </div>
          <dl className="single-result-params">
            <div>
              <dt>类型</dt>
              <dd>{activeTaskOption.label}</dd>
            </div>
            <div>
              <dt>模型</dt>
              <dd>{modelDisplayName(activeTaskType, activeProject ? activeProject.jimengModel : jimengModel)}</dd>
            </div>
            {(activeProject ? activeProject.ratio : (showRatioControl ? ratio : '')) ? (
              <div>
                <dt>画幅</dt>
                <dd>{activeProject ? activeProject.ratio : ratio}</dd>
              </div>
            ) : null}
            {(activeProject?.resolution || resolution) ? (
              <div>
                <dt>分辨率</dt>
                <dd>{activeProject?.resolution || resolution}</dd>
              </div>
            ) : null}
            {activeMediaKind === 'video' ? (
              <div>
                <dt>时长</dt>
                <dd>{formatProjectDuration(activeProject?.duration || duration)}</dd>
              </div>
            ) : (
              <div>
                <dt>数量</dt>
                <dd>{Number(activeProject?.generateNum || (isImageGen ? generateNum : 1))} 张</dd>
              </div>
            )}
          </dl>
          {autoRetry?.enabled ? (
            <button className="run-stop-retry" type="button" disabled={Boolean(retryChangingRunId)}
              aria-busy={retryChangingRunId === activeRunId} onClick={() => setRunAutoRetry(activeRunId, false)}>
              {retryChangingRunId === activeRunId ? <Loader2 className="spin" size={15} /> : <X size={15} />}
              取消自动提交
            </button>
          ) : autoRetry?.stopped ? <p className="single-stage-copy" role="status">已取消自动提交</p> : null}
          {activeMediaKind === 'video' && finalVideoUrl ? (
            <div className="single-result-actions">
              <button
                aria-busy={downloadingVideo}
                className="single-result-action"
                disabled={downloadingVideo}
                onClick={() => downloadActiveResult()}
                type="button"
              >
                {downloadingVideo ? <Loader2 className="spin" size={16} /> : <Download size={16} />}
                {downloadingVideo ? '下载中…' : saveLabel || '下载 MP4'}
              </button>
              <RunFollowUps
                key={activeRunId}
                availability={modelSettings.availability}
                onCreated={handleFollowUpCreated}
                onPriceChanged={() => refreshBilling().catch((cause) => setBillingError(cause.message))}
                pricing={billing?.pricing}
                run={activeProject}
                token={auth?.token}
                userId={auth?.user?.id}
              />
            </div>
          ) : null}
          {pendingShare?.runId === activeRunId ? (
            <div className="single-share-ready" role="status">
              <span>文件已下载好</span>
              <button type="button" onClick={sharePendingFile}>
                <Download size={15} />
                点此保存
              </button>
            </div>
          ) : null}
          {resultDownloadStatus?.runId === activeRunId ? (
            <p
              className={resultDownloadStatus.error ? 'single-result-download-error' : 'single-stage-copy'}
              role={resultDownloadStatus.error ? 'alert' : 'status'}
            >
              {resultDownloadStatus.message}
              {desktop && resultDownloadStatus.filePath ? (
                <button
                  className="single-reveal-file"
                  onClick={() => void desktopRevealFile(resultDownloadStatus.filePath)}
                  type="button"
                >
                  <FolderOpen size={13} />
                  在文件夹中显示
                </button>
              ) : null}
            </p>
          ) : null}
        </aside>
      </div>
    </section>
  ) : null;

  const composerMetaControls = (
    <>
      <FolderPicker
        disabled={runLocked}
        folders={outputFolders.folders}
        menuTitle="输出到文件夹"
        onCreate={outputFolders.create}
        onSelect={outputFolders.select}
        selectedKey={outputFolders.selectedKey}
      />
      {draftSaveStatus ? <span className="draft-save-status" role="status" title={draftSaveStatus}>{draftSaveStatus}</span> : null}
      <button
        className={`single-composer-clear${canUndoClear ? ' is-undo' : ''}`}
        disabled={runLocked}
        onClick={canUndoClear ? undoClear : resetWorkspace}
        title={canUndoClear ? '恢复清空前的提示词、素材和参数' : '清空提示词、素材和参数，开始新的创作'}
        type="button"
      >
        {canUndoClear ? <RotateCcw size={14} /> : <Eraser size={14} />}
        <span>{canUndoClear ? '撤销清空' : '清空'}</span>
      </button>
    </>
  );

  const composerModelAndParams = (
    <>
      {taskModelValues.length > 0 ? (
        <SingleDropdownControl
          direction={desktop ? 'above' : 'below'}
          icon={ComposerModelIcon}
          label="模型"
          value={jimengModel}
          onChange={applyModel}
          disabled={runLocked}
          type="model"
          groups={isImageGen ? modelProviderGroups.map((group) => ({
            ...group, description: `${group.label}图片生成 · 按张计价`,
          })) : modelProviderGroups}
          options={taskModelValues.map((value) => {
            const previewRes = getTaskResolutions(taskType, value).includes(resolution)
              ? resolution
              : getTaskResolutions(taskType, value)[0];
            const previewRange = getTaskDurationRange(taskType, value, videoRefs.length);
            const previewDuration = previewRange ? clampToRange(duration, previewRange) : duration;
            const perVideoCost = isPerVideoModel(value)
              ? calculateTaskCreditCost(
                { ...draft, model: value, resolution: previewRes, duration: previewDuration },
                livePricing,
              )
              : null;
            const novelPrice = isNovelModel(value)
              ? novelVideoPricePer5Seconds(value, previewRes, livePricing)
              : null;
            const zexi = zexiModels[value];
            const available = isModelAvailable(taskType, value, modelSettings.availability);
            const lockedReason = modelLockMessage(taskType, value, modelSettings.availability);
            return {
              value,
              group: modelProvider(value),
              label: modelDisplayName(taskType, value),
              menuLabel: modelMenuLabel(taskType, value),
              disabled: !available,
              lockedReason,
              metaIcon: lockedReason ? Lock : undefined,
              series: zexi && zexiModelSeries(zexi.id),
              status: zexi?.status,
              description: zexi ? [zexiStatusLabels[zexi.status], zexiUnitLabels[zexiPricing[value]?.unit]].filter(Boolean).join(' · ') : '',
              meta: lockedReason ? '维护中' : !available ? '已下架' : zexi ? (perVideoCost == null ? '待报价' : `约 ${perVideoCost} 积分`) : mediaKind === 'image'
                ? getTaskResolutions(taskType, value).join(' / ')
                : isPerVideoModel(value)
                  ? (perVideoCost == null ? '按条计价' : `按条计价 · 约 ${perVideoCost} 积分`)
                  : isNovelModel(value)
                    ? (novelPrice == null ? '—' : `${novelPrice}积分 / 5秒`)
                    : (activeVideoPrices[value] == null ? '—' : `${activeVideoPrices[value]}积分 / 5秒`),
            };
          })}
        />
      ) : null}
      <ParamsPopover
        direction={desktop ? 'above' : 'below'}
        disabled={runLocked}
        ratio={allowedRatios.length > 0 ? { value: ratio, options: allowedRatios, onChange: setRatio } : null}
        resolution={allowedResolutions.length > 0 ? {
          value: resolution,
          onChange: setResolution,
          options: allowedResolutions.map((value) => {
            const optionCost = perVideoModel || isNovelModel(jimengModel)
              ? calculateTaskCreditCost({ ...draft, resolution: value }, livePricing)
              : null;
            return {
              value,
              label: value,
              meta: isImageGen
                ? `${(activeImagePrices[jimengModel] || {})[value] ?? '—'} 积分 / 张`
                : isUpscale
                  ? `${activeUpscalePrices[value] ?? '—'} 积分 / 次`
                  : perVideoModel || isNovelModel(jimengModel)
                    ? (optionCost == null ? '—' : `本条 ${optionCost} 积分`)
                    : !livePricing
                      ? '—'
                      : (activeResolutionMultipliers[value] || 1) > 1
                        ? `积分 ×${activeResolutionMultipliers[value]}`
                        : '标准计费',
            };
          }),
        } : null}
        duration={durationRange ? {
          value: duration, min: durationRange[0], max: durationRange[1], onChange: setDuration,
        } : null}
        count={isImageGen ? {
          value: generateNum, max: getGenerateNumRange(jimengModel)[1], onChange: (value) => setGenerateNum(Number(value)),
        } : null}
        customSize={customSizeAllowed ? {
          enabled: useCustomSize,
          onToggle: (enabled) => setUseCustomSize(enabled),
          width: customWidth,
          height: customHeight,
          onWidth: setCustomWidth,
          onHeight: setCustomHeight,
          limits: activeSizeLimits,
        } : null}
      />
    </>
  );

  const taskTypeProps = {
    disabled: runLocked,
    isAvailable: (value) => isTaskAvailable(value, modelSettings.availability),
    lockMessage: (value) => taskLockMessage(value, modelSettings.availability),
    onChange: applyTaskType,
    options: taskTypeOptions,
    value: taskType,
  };

  return (
    <div className={`workspace-shell ${desktop ? 'dt-shell dt-workspace' : ''} ${isPhone ? 'has-mobile-tabbar' : ''}`}>
      {desktop ? desktopChrome({
        auth,
        creditBalance,
        onLogout,
        onNotification: handleHeaderNotification,
        onShowAdmin: () => goToSubpage(onShowAdmin),
        onShowCredits: () => goToSubpage(onShowCredits),
        onShowProfile: () => goToSubpage(onShowProfile),
        onOpenSupport: openSupportDialog,
        agentOpen,
        assetsOpen,
        inspirationOpen,
        view: desktopView,
        primaryMode: desktopPrimaryMode,
        backLabel: desktopBackLabel(desktopNav),
        onBack: goBackDesktopView,
        agentHistory: desktopAgentHistory,
        onOpenConversation: handleOpenDesktopConversation,
        onUpdateConversation: handleUpdateDesktopConversation,
        onDeleteConversation: handleDeleteDesktopConversation,
        projects: desktopSelectedRuns.sidebarRuns,
        customTitles: desktopTaskPrefs.titles,
        pinnedIds: desktopSelectedRuns.pinnedSet,
        hiddenFailedCount: desktopSelectedRuns.hiddenFailedCount,
        showFailedRuns: desktopTaskPrefs.showFailed,
        deletingProjectId,
        activeRunId,
        folders: outputFolders.folders,
        onCreateFolder: outputFolders.create,
        newSessionDisabled: desktopPrimaryMode === 'agent' ? !desktopAgentHistory || desktopAgentHistory.unavailable : runLocked,
        taskCount: inFlightCount,
        serviceState,
        serviceStateLabel,
        onCreate: showCreation,
        onOpenAgent: () => updateAgentOpen(true),
        onNewSession: startNewDesktopSession,
        onShowTasks: () => showTaskHistory(),
        onOpenProject: handleOpenProject,
        onRenameProject: handleRenameDesktopProject,
        onTogglePinProject: handleTogglePinDesktopProject,
        onDeleteProject: handleDeleteProject,
        onToggleShowFailedRuns: handleToggleShowFailedRuns,
        onOpenFolder: showTaskHistory,
        onToggleAgent: () => updateAgentOpen(!agentOpen),
        onToggleAssets: () => updateAssetsOpen(!assetsOpen),
        onToggleInspiration: () => setInspiration(!inspirationOpen),
        onPreloadAgent: loadStudioAgentSidebar,
        onPreloadInspiration: preloadInspiration,
      }) : (
      <WorkspaceHeader
        agentOpen={agentOpen}
        assetsOpen={assetsOpen}
        auth={auth}
        creditBalance={creditBalance}
        onLogout={onLogout}
        onNotification={handleHeaderNotification}
        onPreloadAgent={loadStudioAgentSidebar}
        onShowAdmin={onShowAdmin}
        onShowCredits={onShowCredits}
        onShowHome={onShowHome}
        onReplayGuide={onReplayGuide && (() => {
          if (!isDockedLayout()) {
            if (agentOpenRef.current) updateAgentOpen(false);
            setAssetsOpen(false);
          }
          if (isPhoneRef.current) setMobileView('create');
          setInspirationOpen(false);
          onReplayGuide();
        })}
        onShowProfile={onShowProfile}
        onToggleAgent={() => updateAgentOpen(!agentOpen)}
        onToggleAssets={() => updateAssetsOpen(!assetsOpen)}
        inspirationOpen={inspirationOpen}
        onPreloadInspiration={preloadInspiration}
        onToggleInspiration={() => setInspiration(!inspirationOpen)}
        serviceState={serviceState}
        serviceStateLabel={serviceStateLabel}
      />
      )}
      {desktop && desktopNotices ? <div className="dt-notices">{desktopNotices}</div> : null}
      {showWelcomeGuide ? (
        <WelcomeGuide creditBalance={creditBalance} estimatedCreditCost={estimatedCreditCost}
          onDismiss={onDismissWelcomeGuide} onOpenInspiration={openInspiration} />
      ) : null}

      {submissionPaused ? (
        <div className="workspace-submission-pause" role="alert">
          <AlertTriangle size={18} />
          <div>
            <strong>任务提交功能暂时关闭</strong>
            <span>{submissionControl?.message || SUBMISSION_PAUSED_MESSAGE}</span>
          </div>
        </div>
      ) : null}

      <div className={`workspace-body ${!desktop && agentOpen ? 'agent-open' : ''} ${!desktop && assetsOpen ? 'assets-open' : ''}`}
        data-desktop-view={desktop ? desktopView : undefined}>
      <AssetLibraryPanel
        auth={auth}
        open={assetsOpen}
        workspaceMode={desktop}
        revision={assetLibraryRevision}
        onClose={handleCloseAssets}
        canUseInComposer={!composerAssetHint}
        composerHint={composerAssetHint}
        referenceMode={canSwitchReferenceType ? getTaskTypeOption(suggestedReferenceType).label : ''}
        onSwitchReferenceMode={handleReferenceMode}
        onUseInComposer={handleUseAssetInComposer}
        onSendToAgent={handleSendAssetToAgent}
        agentTarget="AI 导演"
        onAssetDeleted={handlePanelAssetDeleted}
        onAssetsChange={handleLibraryAssetsChange}
      />
      {!desktop ? <button
        className={`asset-library-backdrop ${assetsOpen ? 'open' : ''}`}
        type="button"
        aria-label="收起资产库"
        aria-hidden={!assetsOpen}
        tabIndex={assetsOpen ? 0 : -1}
        onClick={() => updateAssetsOpen(false)}
      /> : null}
      <div className="workspace-main-area" hidden={desktop && (agentOpen || assetsOpen)}>
        <main className={`single-workspace ${isPhone ? `mobile-view-${mobileView}` : ''}`}>
          <p className="sr-only" aria-live="polite">{apiStatus || serviceStateLabel}</p>
          <WorkspaceView {...(desktop ? { className: `dt-studio-view ${hasActiveResult ? 'is-active' : 'is-idle'}`, hidden: desktopView !== 'create' } : {})}>
          {!desktop && inspirationMounted ? (
            <Suspense fallback={inspirationOpen ? <InspirationLoading /> : null}>
              <InspirationPanel auth={auth} open={inspirationOpen} onClose={() => setInspiration(false)} onHandoff={sendInspirationToAgent} onLibraryChange={refreshAssetLibrary} />
            </Suspense>
          ) : null}
          {/* The AI 导演's opened plan is placed here (StudioAgentActionCard). */}
          {!desktop ? <div className="agent-review-host" ref={setPlanReviewHost} /> : (
            DesktopCanvas ? (
              <DesktopCanvas
                userName={auth?.user?.name || ''}
                token={auth?.token}
                activeRunId={activeRunId}
                activeResult={activeResult}
                historyRuns={desktopSelectedRuns.feedRuns}
                customTitles={desktopTaskPrefs.titles}
                historyTotal={historyTotal}
                scrollSignal={desktopStageScrollSignal}
                restoringProjectId={restoringProjectId}
                disabled={runLocked}
                onOpenProject={handleOpenProject}
                onRestoreProject={handleRestoreProjectForEditing}
                onShowAllHistory={showTaskHistory}
              />
            ) : null
          )}
          <section className={`single-clip-stage ${heroCompact ? 'is-compact' : ''}`}>
            {!desktop ? <div className="single-clip-title">
              <h1>你好，想创作什么？</h1>
            </div> : null}

            {!desktop ? <TaskTypeSwitch {...taskTypeProps} /> : null}

            <div
              className={`single-composer is-${composerSize} ${assetDropActive ? 'asset-drop-active' : ''}`}
              data-toolbar-density={toolbarDensity}
              ref={composerRef}
              onDragOver={handleComposerDragOver}
              onDragLeave={(event) => {
                if (!event.currentTarget.contains(event.relatedTarget)) setAssetDropActive(false);
              }}
              onDrop={handleComposerDrop}
            >
              {!desktop ? (
                <div className="single-composer-head">
                  {composerMetaControls}
                </div>
              ) : null}
              {(!isPhone || mobileView === 'create') ? (
                <WorkspacePet key={petAwake ? 'awake' : 'asleep'} awake={petAwake} userId={auth.user.id} />
              ) : null}
              <div className="single-composer-main">
                {showPromptField ? (
                  <ReferenceMentionTextarea
                    autoHeight
                    ariaLabel={`${taskOption.label}提示词`}
                    value={idea}
                    onChange={setIdea}
                    images={mentionImages}
                    mentionEnabled={isMultimodal}
                    showMentionHint={!desktop}
                    placeholder={PROMPT_PLACEHOLDERS[taskType] || ''}
                    disabled={runLocked}
                    sizeRef={promptSizeRef}
                  />
                ) : (
                  <p className="single-composer-note">
                    {isUpscale
                      ? '上传一张图片并选择目标分辨率即可放大，无需填写提示词（4k / 8k 需要官方 VIP 账号）。'
                      : '已启用逐段转场模式：请在下方为每段转场填写提示词与时长。'}
                  </p>
                )}
              </div>

              {!desktop && references.length > 0 ? (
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
                        {!item.url && item.mediaKind !== 'audio' ? (
                          <span className="single-reference-icon" title={item.uploadId ? '暂时没有预览' : '请重新选择素材'}>
                            {item.mediaKind === 'image' ? <ImagePlus size={18} /> : <Film size={18} />}
                          </span>
                        ) : item.mediaKind === 'image' ? (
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
                            placeholder={resolvedImageRoles[imageOrder] || '名称'}
                            title={`名称（选填），留空默认使用「${resolvedImageRoles[imageOrder] || `图${imageOrder + 1}`}」`}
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
                              disabled={runLocked || imageOrder === 0}
                              onClick={() => moveReference(item.id, -1)}
                              type="button"
                            >
                              <ChevronLeft size={13} />
                            </button>
                            <button
                              aria-label={`将${item.name}后移`}
                              disabled={runLocked || imageOrder === imageRefs.length - 1}
                              onClick={() => moveReference(item.id, 1)}
                              type="button"
                            >
                              <ChevronRight size={13} />
                            </button>
                          </span>
                        ) : null}
                        {item.uploadStatus && !item.uploadId ? (
                          <span className="reference-upload-state" role="status" title={item.uploadError || ''}>
                            {{ queued: '等待上传', uploading: '上传中', error: item.uploadError || '上传失败' }[item.uploadStatus]}
                            {item.uploadStatus === 'error' ? (
                              <button type="button" disabled={runLocked} onClick={() => uploadReference(item).catch((error) => setApiError(error.message))}>重试</button>
                            ) : null}
                          </span>
                        ) : item.uploadId ? <span className="reference-upload-state">已上传</span> : null}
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

              {isSubmitting && references.some((item) => !item.uploadId) ? (
                <button className="single-upload-cancel" type="button" onClick={cancelSubmissionUploads}>
                  <X size={14} />
                  取消素材上传
                </button>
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
                  {referenceKinds.length > 0 ? (
                    desktop ? (
                      <DesktopReferencePicker
                        referenceKinds={referenceKinds}
                        references={references}
                        imageRefs={imageRefs}
                        resolvedImageRoles={resolvedImageRoles}
                        taskType={taskType}
                        isMultimodal={isMultimodal}
                        isMultiframe={isMultiframe}
                        runLocked={runLocked}
                        acceptMap={REFERENCE_MEDIA_ACCEPT}
                        onUpload={handleReferenceUpload}
                        onRemove={removeReference}
                        onMove={moveReference}
                        onUpdateRole={updateReferenceRole}
                        onRetryUpload={(item) => uploadReference(item).catch((error) => setApiError(error.message))}
                      />
                    ) : (
                      <div
                        aria-label="参考素材"
                        className={`single-toolbar-control single-reference-group ${runLocked ? 'is-disabled' : ''}`}
                        role="group"
                      >
                        {referenceKinds.map(({ kind, label, icon: Icon, count, max }) => (
                          <label
                            className={`single-reference-trigger ${count > 0 ? 'has-items' : ''}`}
                            key={kind}
                            title={`添加参考${label}（最多 ${max} 个）`}
                          >
                            <input
                              accept={REFERENCE_MEDIA_ACCEPT[kind]}
                              aria-label={`添加参考${label}，已添加 ${count} 个，最多 ${max} 个`}
                              disabled={runLocked}
                              multiple={max > 1}
                              onChange={(event) => handleReferenceUpload(event, kind)}
                              type="file"
                            />
                            <Icon className="single-dropdown-trigger-icon" size={18} />
                            <span>{label}</span>
                            <strong>{count}/{max}</strong>
                          </label>
                        ))}
                      </div>
                    )
                  ) : null}
                  {!desktop ? composerModelAndParams : null}
                </div>

                <div className="single-submit-wrap" ref={submitWrapRef}>
                  {blockedHintOpen && submitBlocked && submitBlocker ? (
                    <div
                      className="single-submit-blocker-popover"
                      id={submitHintId}
                      role="alert"
                    >
                      {submitBlocker}
                    </div>
                  ) : null}
                  <button
                    aria-label={submitLabel}
                    aria-disabled={submitBlocked || undefined}
                    aria-describedby={blockedHintOpen && submitBlocked && submitBlocker ? submitHintId : undefined}
                    className={`single-submit-button ${submitBlocked ? 'is-blocked' : ''} ${!hasEnoughCredits && !isSubmitting && !submitBlocked ? 'is-warning' : ''} ${submitAccepted ? 'is-submitted' : ''}`}
                    disabled={runLocked || submitAccepted}
                    onClick={handlePrimaryAction}
                    title={submitAccepted ? '任务已提交，请勿重复点击' : submitBlocker || `提交${taskOption.label}任务`}
                    type="button"
                  >
                    <span className="single-submit-cost" title={perVideoPriceLabel || undefined}>
                      {estimatedCreditCost === null ? '获取报价' : `${estimatedCreditCost} 积分`}
                    </span>
                    <strong key={submitLabel}>{submitLabel}</strong>
                    <span className="single-submit-icon" aria-hidden="true">
                      {isSubmitting ? <Loader2 className="spin" size={16} />
                        : submitAccepted ? <Check key="done" size={16} /> : <ArrowUp key="ready" size={16} />}
                    </span>
                  </button>
                </div>
              </div>
              {showPromptField ? <PromptResizeHandle sizeRef={promptSizeRef} growUp={desktop} /> : null}
            </div>

            {desktop ? (
              <div className="dt-composer-foot">
                <DesktopTaskTypePicker {...taskTypeProps} />
                <FolderPicker
                  disabled={runLocked}
                  folders={outputFolders.folders}
                  menuTitle="输出到文件夹"
                  onCreate={outputFolders.create}
                  onSelect={outputFolders.select}
                  selectedKey={outputFolders.selectedKey}
                />
                <div className="dt-composer-foot-right">
                  {composerModelAndParams}
                  <button
                    className="single-composer-clear"
                    disabled={runLocked}
                    onClick={resetWorkspace}
                    title="清空提示词、素材和参数，开始新的创作"
                    type="button"
                  >
                    <Eraser size={14} />
                    <span>清空</span>
                  </button>
                </div>
              </div>
            ) : null}

            {composerNotice ? (
              <div
                className={`single-api-message is-${composerNotice.tone}`}
                role={composerNotice.tone === 'danger' ? 'alert' : 'status'}
              >
                {composerNotice.tone === 'danger' ? <AlertTriangle size={15} /> : <Info size={15} />}
                <span>{composerNotice.text}</span>
                {composerNotice.onDismiss ? (
                  <button aria-label="关闭提示" onClick={composerNotice.onDismiss} type="button">
                    <X size={14} />
                  </button>
                ) : null}
              </div>
            ) : null}
          </section>

          {!desktop && showInspiration ? (
            <section className="single-inspiration">
              <div className="single-section-heading">
                <div>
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
                    <img
                      alt=""
                      className="single-inspiration-poster"
                      decoding="async"
                      height={288}
                      loading="lazy"
                      src={template.poster}
                      width={288}
                    />
                    <span className="single-inspiration-copy">
                      <strong>{template.title}</strong>
                      <p>{template.summary}</p>
                      <small>{template.ratio} · {template.duration} 秒 · {template.hint}</small>
                    </span>
                  </button>
                ))}
              </div>
            </section>
          ) : null}

          {desktop ? null : activeResult}

          {resultImagePreview ? (
            <ImagePreviewDialog
              title={`生成结果 ${resultImagePreview.index + 1}`}
              onClose={closeResultPreview}
              morphed={previewMorphed}
            >
              <RunMedia
                {...resultImagePreview}
                token={auth?.token}
                kind="image"
                alt={`生成结果 ${resultImagePreview.index + 1}`}
              />
            </ImagePreviewDialog>
          ) : null}
          </WorkspaceView>

          <WorkspaceView {...(desktop ? { className: 'dt-history-view', hidden: desktopView !== 'history' } : {})}>
          {!desktop && showSampleVideos ? <SampleVideos disabled={runLocked} onUse={applySampleVideo} /> : null}

          {isPhone && mobileView === 'tasks' ? (
            <MobileTaskList
              loading={historyLoading}
              onCreate={() => selectMobileTab('create')}
              onOpen={openProject}
              projects={projects}
            />
          ) : null}

          <WorkspaceHistory
            onTotalChanged={setHistoryTotal}
            projects={singleProjects}
            loading={historyLoading}
            error={historyError}
            token={auth?.token}
            userId={auth?.user?.id}
            activeRunId={activeRunId}
            openProject={handleOpenProject}
            restoreProjectForEditing={handleRestoreProjectForEditing}
            restoringProjectId={restoringProjectId}
            deleteProject={handleDeleteProject}
            deletingProjectId={deletingProjectId}
            onRunsDeleted={handleRunsDeleted}
            onStopAutoRetry={handleStopAutoRetry}
            retryChangingRunId={retryChangingRunId}
            retryRequestError={retryRequestError}
            confirmDeleteId={confirmDeleteId}
            requestDeleteConfirmation={handleRequestDeleteConfirmation}
            onOpenConversation={handleOpenConversationFromHistory}
            pageSize={HISTORY_PAGE_SIZE}
            folders={outputFolders}
            onUseFolder={handleUseFolderFromHistory}
            navigationRef={desktop ? historyNavigationRef : undefined}
          />
          {desktop && showSampleVideos ? <SampleVideos disabled={runLocked} onUse={applySampleVideo} /> : null}
          </WorkspaceView>
          {desktop && inspirationMounted ? (
            <div className="dt-inspiration-view" hidden={!inspirationOpen}>
              <Suspense fallback={inspirationOpen ? <InspirationLoading /> : null}>
                <InspirationPanel auth={auth} open={inspirationOpen} onClose={() => setInspiration(false)} onHandoff={sendInspirationToAgent} onLibraryChange={refreshAssetLibrary} />
              </Suspense>
            </div>
          ) : null}
        </main>
      </div>
      {!desktop ? <button
        className={`studio-agent-backdrop ${agentOpen ? 'open' : ''}`}
        type="button"
        aria-label="收起 AI 导演"
        aria-hidden={!agentOpen}
        tabIndex={agentOpen ? 0 : -1}
        onClick={() => updateAgentOpen(false)}
      /> : null}
      {agentMounted ? (
        <Suspense
          fallback={(
            <aside className={`studio-agent-panel is-loading ${agentOpen ? 'open' : ''}`} aria-busy="true" aria-label="AI 导演加载中">
              <div className="agent-panel-skeleton" aria-hidden="true">
                <span /><span /><span /><span />
              </div>
            </aside>
          )}
        >
          <StudioAgentSidebar
            agentWorkspace={agentWorkspace}
            ref={desktop ? desktopAgentRef : undefined}
            auth={auth}
            open={agentOpen}
            workspaceMode={desktop}
            assetsOpen={assetsOpen}
            onClose={handleCloseAgent}
            canFillPrompt={!runLocked}
            onFillPrompt={handleFillPromptFromAgent}
            onOpenRun={handleOpenRunFromAgent}
            requestedConversation={agentConversationRequest}
            folders={outputFolders.folders}
            onHistoryChange={desktop ? setDesktopAgentHistory : undefined}
            pendingAssets={agentAssetQueue}
            localLibrary={localLibrary}
            onLocalModeChange={setLocalAgentSelected}
            onPendingAssetsTaken={handleClearPendingAssets}
            pendingInspiration={agentInspiration}
            onPendingInspirationTaken={clearAgentInspiration}
            onOpenShot={handleOpenShotFromAgent}
            onCreditsChanged={handleAgentCreditsChanged}
            onWorkspaceChanged={handleAgentWorkspaceChanged}
            reviewHost={planReviewHost}
          />
        </Suspense>
      ) : null}
      </div>

      {desktop ? null : (
        <button
          aria-label="遇到问题？联系开发者"
          className="workspace-support-fab"
          onClick={openSupportDialog}
          type="button"
        >
          <CircleHelp size={20} />
        </button>
      )}

      {isPhone ? (
        <MobileTabBar
          active={agentOpen ? 'agent' : mobileView}
          onPreloadAgent={loadStudioAgentSidebar}
          onSelect={selectMobileTab}
          taskCount={inFlightCount}
        />
      ) : null}

      {supportDialog.rendered ? (
        <ModalLayer
          className="workspace-support-backdrop"
          aria-labelledby="workspace-support-title"
          data-state={supportDialog.state}
          closing={supportDialog.closing}
          onDismiss={() => setSupportDialogOpen(false)}
        >
          <section
            inert={supportDialog.closing}
            className="workspace-support-dialog"
            data-state={supportDialog.state}
            ref={supportDialogRef}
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
            <p>添加梦之镜技术服务群，反馈创作、任务或账号问题。</p>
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
        </ModalLayer>
      ) : null}
    </div>
  );
}


export default Workspace;
