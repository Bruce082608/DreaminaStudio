import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  ArrowUp,
  BadgeCheck,
  BarChart3,
  Bot,
  CalendarClock,
  Check,
  ChevronDown,
  ChevronRight,
  Clapperboard,
  Clock3,
  Coins,
  CreditCard,
  Download,
  Film,
  FileText,
  GalleryVerticalEnd,
  ImagePlus,
  Layers3,
  Link2,
  Loader2,
  Lock,
  LogIn,
  LogOut,
  Mail,
  Play,
  PencilLine,
  Plus,
  RefreshCw,
  Route,
  Scissors,
  Settings2,
  Shield,
  ShieldCheck,
  Sparkles,
  Trash2,
  UploadCloud,
  User,
  UserPlus,
  Users,
  WandSparkles,
  Workflow,
  X,
  Zap,
} from 'lucide-react';
import CreditConsole from './components/CreditConsole';
import AdminBillingPanel from './components/AdminBillingPanel';
import AdminUsersPanel from './components/AdminUsersPanel';
import JimengAccountsPanel from './components/JimengAccountsPanel';
import CreditsPage from './components/CreditsPage';
import HomePage from './components/HomePage';
import NotificationCenter from './components/NotificationCenter';
import ReferenceMentionTextarea from './components/ReferenceMentionTextarea';
import {
  calculateCreditCost,
  durationOptions,
  getJimengModelOption,
  jimengCliDocs,
  jimengModelOptions,
  ratioOptions,
  segmentDurationOptions,
  styleOptions,
} from './config/creation';
import {
  formatNumber,
} from './utils/formatters';
import {
  ADMIN_ROUTE,
  CREDITS_ROUTE,
  CREATE_ROUTE,
  HOME_ROUTE,
  LOGIN_ROUTE,
  REGISTER_ROUTE,
  getPageFromHash,
  goTo,
} from './config/routes';
import { API_BASE_URL, apiBlobRequest, apiRequest } from './utils/api';
import { clearStoredAuth, readStoredAuth, writeStoredAuth } from './utils/session';
import './App.css';
import './styles/application.css';
import './styles/workspace.css';
import './styles/reference-mentions.css';

function BrandLogo() {
  return <img className="brand-logo-image" src="/dreamina-logo-192.png" alt="" />;
}

const agentStages = [
  '提交创意与参考图',
  '生成分镜剧本',
  '查看并编辑分镜',
  '账号池排队与生成',
  '返回视频片段结果',
];

const agentStageLabels = {
  queued: '任务已进入队列',
  deepseek_planning: '正在规划分镜',
  storyboard_planning: '正在规划分镜',
  local_planning: '正在规划分镜',
  awaiting_confirmation: '分镜剧本等待确认',
  jimeng_dispatch: '正在提交视频生成任务',
  jimeng_queued: '视频任务正在站内排队',
  jimeng_waiting_external: '正在查询即梦官方排队',
  late_reconciliation: '已退款，正在后台回收即梦结果',
  jimeng_generating: '即梦 CLI 正在逐段生成',
  jimeng_retrying: '上游繁忙，正在自动重试',
  assembling: '正在合成长视频',
  completed: '视频片段已全部返回',
  failed: '任务处理失败',
};

const agentStageIndexes = {
  queued: 0,
  deepseek_planning: 1,
  storyboard_planning: 1,
  local_planning: 1,
  awaiting_confirmation: 2,
  jimeng_dispatch: 3,
  jimeng_queued: 3,
  jimeng_waiting_external: 3,
  late_reconciliation: 3,
  jimeng_generating: 3,
  jimeng_retrying: 3,
  assembling: 4,
  completed: 4,
};

const AGENT_POLL_INTERVAL = 1200;
const SUBMISSION_PAUSED_MESSAGE = '开发者正在进行网站测试，暂停任务提交功能，请耐心等待或联系客服。';
const LONG_MODE_CLOSED_MESSAGE = '长片创作台因稳定性问题暂时关闭，请使用单片创作台。';
const REGISTRATION_CLOSED_MESSAGE = '新用户注册暂时关闭，请稍后再试或联系客服。';
const RECHARGE_CLOSED_MESSAGE = '充值功能暂时关闭，请稍后再试或联系客服。';

const runStatusLabels = {
  queued: '排队中',
  planning: '规划中',
  awaiting_confirmation: '待确认',
  generating: '生成中',
  reconciling: '结果回收中',
  assembling: '合成中',
  completed: '已完成',
  failed: '失败',
};

const activeRunStatuses = new Set(['queued', 'planning', 'generating', 'reconciling', 'assembling']);
const activeRunActionLabels = {
  queued: '已提交，排队中',
  planning: '正在编写分镜',
  generating: '即梦生成中',
  reconciling: '正在回收生成结果',
  assembling: '正在合成长视频',
};
const AUTH_EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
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

function getVideoDownloadUrl(videoUrl) {
  if (!videoUrl) return '';

  try {
    const parsed = new URL(videoUrl, window.location.origin);
    if (/\/(?:api\/)?outputs\//.test(parsed.pathname)) {
      parsed.searchParams.set('download', 'true');
    }
    return parsed.origin === window.location.origin
      ? `${parsed.pathname}${parsed.search}${parsed.hash}`
      : parsed.toString();
  } catch {
    return videoUrl;
  }
}

function getSceneDownloadName(runId, scene) {
  const sceneNumber = String(scene?.number || 'clip').replace(/[^\w-]+/g, '-');
  return `${runId || 'video'}-scene-${sceneNumber}.mp4`;
}

function StatusPill({ status }) {
  const statusMap = {
    done: '已完成',
    active: '生成中',
    queued: '等待中',
    locked: '待提交',
    failed: '失败',
  };

  return <span className={`status-pill ${status}`}>{statusMap[status]}</span>;
}

function AuthPage({ mode, onAuthSuccess, onSwitchMode, onShowHome }) {
  const isRegister = mode === 'register';
  const [siteControl, setSiteControl] = useState(null);
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [verificationCode, setVerificationCode] = useState('');
  const [verificationChallengeId, setVerificationChallengeId] = useState('');
  const [verificationEmail, setVerificationEmail] = useState('');
  const [resendSeconds, setResendSeconds] = useState(0);
  const [isSendingCode, setIsSendingCode] = useState(false);
  const [codeMessage, setCodeMessage] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const registrationEnabled = siteControl?.registrationEnabled !== false;
  const registrationMessage = siteControl?.registrationMessage || REGISTRATION_CLOSED_MESSAGE;

  useEffect(() => {
    let isMounted = true;
    apiRequest('/submission-control')
      .then((control) => {
        if (isMounted) setSiteControl(control);
      })
      .catch(() => {
        // The backend remains authoritative if the public status request is unavailable.
      });
    return () => {
      isMounted = false;
    };
  }, []);

  useEffect(() => {
    if (resendSeconds <= 0) return undefined;
    const timer = window.setTimeout(() => {
      setResendSeconds((current) => Math.max(0, current - 1));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [resendSeconds]);

  function handleEmailChange(event) {
    const nextEmail = event.target.value;
    setEmail(nextEmail);
    if (verificationEmail && nextEmail.trim().toLowerCase() !== verificationEmail) {
      setVerificationCode('');
      setVerificationChallengeId('');
      setVerificationEmail('');
      setResendSeconds(0);
      setCodeMessage('');
      setError('邮箱已修改，请重新获取验证码。');
    }
  }

  async function handleSendVerificationCode() {
    const normalizedEmail = email.trim().toLowerCase();
    setError('');
    setCodeMessage('');
    if (!registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }

    setIsSendingCode(true);
    try {
      const result = await apiRequest('/auth/register/code', {
        method: 'POST',
        body: JSON.stringify({ email: normalizedEmail }),
      });
      setVerificationChallengeId(result.challengeId);
      setVerificationEmail(normalizedEmail);
      setVerificationCode('');
      setResendSeconds(Number(result.retryAfter) || 60);
      setCodeMessage('验证码已发送，请在 5 分钟内完成验证；若未收到，请检查垃圾邮件或邮箱拦截文件夹。');
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsSendingCode(false);
    }
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError('');

    const normalizedName = name.trim();
    const normalizedEmail = email.trim().toLowerCase();

    if (isRegister && !registrationEnabled) {
      setError(registrationMessage);
      return;
    }
    if (isRegister && normalizedName.length < 2) {
      setError('请输入至少 2 个字符的昵称。');
      return;
    }
    if (!AUTH_EMAIL_PATTERN.test(normalizedEmail)) {
      setError('请输入有效的邮箱地址。');
      return;
    }
    if (isRegister && password.length < 8) {
      setError('密码至少需要 8 个字符。');
      return;
    }
    if (isRegister && password !== confirmPassword) {
      setError('两次输入的密码不一致。');
      return;
    }
    if (
      isRegister
      && (!verificationChallengeId || verificationEmail !== normalizedEmail || !/^\d{6}$/.test(verificationCode))
    ) {
      setError('请先获取并输入 6 位邮箱验证码。');
      return;
    }

    setIsSubmitting(true);

    try {
      const payload = isRegister
        ? {
          name: normalizedName,
          email: normalizedEmail,
          password,
          challengeId: verificationChallengeId,
          verificationCode,
        }
        : { email: normalizedEmail, password };
      const result = await apiRequest(isRegister ? '/auth/register' : '/auth/login', {
        method: 'POST',
        body: JSON.stringify(payload),
      });
      onAuthSuccess(result);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <main className="auth-shell">
      <div className="flow-field" aria-hidden="true">
        <span className="flow-line flow-line-a" />
        <span className="scan-grid" />
      </div>

      <nav className="intro-nav auth-nav">
        <button className="brand-mark brand-button" onClick={onShowHome}>
          <BrandLogo />
          <span>Dreamina Studio</span>
        </button>
        <button
          className="ghost-button"
          disabled={!isRegister && !registrationEnabled}
          onClick={onSwitchMode}
        >
          {isRegister ? <LogIn size={16} /> : <UserPlus size={16} />}
          {isRegister ? '已有账号，去登录' : registrationEnabled ? '注册新账号' : '新用户注册已暂停'}
        </button>
      </nav>

      <section className="auth-layout">
        <div className="auth-copy">
          <div className="eyebrow">
            <ShieldCheck size={14} />
            创作身份系统
          </div>
          <h1>{isRegister ? '加入 Dreamina Studio 创作台' : '欢迎回到创作中枢'}</h1>
          <p>
            登录后即可进入 AI 长视频创作台。新用户注册赠送 15 积分，可用于提交真实视频生成任务。
          </p>
          <div className="auth-proof-grid">
            <div>
              <Coins size={18} />
              <span>注册赠送积分</span>
            </div>
            <div>
              <CreditCard size={18} />
              <span>按需充值创作</span>
            </div>
            <div>
              <Lock size={18} />
              <span>密码哈希存储</span>
            </div>
          </div>
        </div>

        <form className="auth-card" onSubmit={handleSubmit}>
          <div className="auth-card-head">
            <span>{isRegister ? <UserPlus size={20} /> : <LogIn size={20} />}</span>
            <div>
              <h2>{isRegister ? '创建账号' : '登录账号'}</h2>
              <p>{isRegister ? '用于保存后续创作记录与权益' : '进入创作台或管理员后台'}</p>
            </div>
          </div>

          {isRegister && !registrationEnabled ? (
            <div className="api-error" role="alert" aria-live="polite">
              <AlertTriangle size={15} />
              <span>{registrationMessage}</span>
            </div>
          ) : null}

          {isRegister ? (
            <label className="auth-field">
              <span>姓名 / 昵称</span>
              <div>
                <User size={17} />
                <input
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  placeholder="例如：Bruce"
                  autoComplete="name"
                  minLength={2}
                  maxLength={80}
                  required
                />
              </div>
            </label>
          ) : null}

          <label className="auth-field">
            <span>邮箱</span>
            <div>
              <Mail size={17} />
              <input
                type="email"
                value={email}
                onChange={handleEmailChange}
                placeholder="you@example.com"
                autoComplete="email"
                maxLength={254}
                required
              />
            </div>
          </label>

          {isRegister ? (
            <div className="auth-field auth-verification-field">
              <span>邮箱验证码</span>
              <div className="auth-verification-row">
                <ShieldCheck size={17} />
                <input
                  value={verificationCode}
                  onChange={(event) => setVerificationCode(event.target.value.replace(/\D/g, '').slice(0, 6))}
                  placeholder="输入 6 位验证码"
                  autoComplete="one-time-code"
                  inputMode="numeric"
                  pattern="[0-9]{6}"
                  maxLength={6}
                  required
                />
                <button
                  className="verification-code-button"
                  type="button"
                  onClick={handleSendVerificationCode}
                  disabled={
                    isSendingCode
                    || !registrationEnabled
                    || resendSeconds > 0
                    || !AUTH_EMAIL_PATTERN.test(email.trim().toLowerCase())
                  }
                >
                  {isSendingCode
                    ? <Loader2 className="spin" size={15} />
                    : resendSeconds > 0
                      ? `${resendSeconds}s`
                      : verificationChallengeId
                        ? '重新发送'
                        : '获取验证码'}
                </button>
              </div>
              <p className="auth-verification-hint">
                未收到验证码？请检查垃圾邮件、广告邮件或邮箱拦截文件夹。
              </p>
            </div>
          ) : null}

          <label className="auth-field">
            <span>密码</span>
            <div>
              <Lock size={17} />
              <input
                type="password"
                value={password}
                onChange={(event) => setPassword(event.target.value)}
                placeholder="至少 8 位"
                autoComplete={isRegister ? 'new-password' : 'current-password'}
                minLength={isRegister ? 8 : undefined}
                maxLength={128}
                required
              />
            </div>
          </label>

          {isRegister ? (
            <label className="auth-field">
              <span>确认密码</span>
              <div>
                <Lock size={17} />
                <input
                  type="password"
                  value={confirmPassword}
                  onChange={(event) => setConfirmPassword(event.target.value)}
                  placeholder="再次输入密码"
                  autoComplete="new-password"
                  minLength={8}
                  maxLength={128}
                  required
                />
              </div>
            </label>
          ) : null}

          {codeMessage ? (
            <div className="api-success auth-code-message" role="status" aria-live="polite">
              <Check size={15} />
              <span>{codeMessage}</span>
            </div>
          ) : null}

          {error ? (
            <div className="api-error" role="alert" aria-live="polite">
              <AlertTriangle size={15} />
              <span>{error}</span>
            </div>
          ) : null}

          <button
            className="submit-button"
            disabled={
              isSubmitting
              || (isRegister && !registrationEnabled)
              || !email.trim()
              || !password.trim()
              || (
                isRegister
                && (
                  name.trim().length < 2
                  || password.length < 8
                  || password !== confirmPassword
                  || verificationEmail !== email.trim().toLowerCase()
                  || !verificationChallengeId
                  || !/^\d{6}$/.test(verificationCode)
                )
              )
            }
          >
            {isSubmitting ? <Loader2 className="spin" size={18} /> : isRegister ? <UserPlus size={18} /> : <LogIn size={18} />}
            {isSubmitting ? '处理中...' : isRegister ? '注册并进入创作台' : '登录'}
          </button>

          <button
            className="auth-switch"
            disabled={!isRegister && !registrationEnabled}
            type="button"
            onClick={onSwitchMode}
          >
            {isRegister ? '已有账号？立即登录' : registrationEnabled ? '还没有账号？现在注册' : '新用户注册暂时关闭'}
          </button>
        </form>
      </section>
    </main>
  );
}

function AdminPage({ auth, onShowIntro, onShowCreate, onLogout }) {
  const [activeAdminView, setActiveAdminView] = useState('overview');
  const [users, setUsers] = useState([]);
  const [stats, setStats] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [agentConfig, setAgentConfig] = useState(null);
  const [agentStatus, setAgentStatus] = useState(null);
  const [jimengPool, setJimengPool] = useState(null);
  const [jimengPoolAction, setJimengPoolAction] = useState('');
  const [jimengPoolMessage, setJimengPoolMessage] = useState('');
  const [jimengPoolError, setJimengPoolError] = useState('');
  const [agentForm, setAgentForm] = useState({
    deepseekBaseUrl: 'https://api.deepseek.com',
    deepseekModel: 'deepseek-v4-flash',
    deepseekApiKey: '',
    jimengMode: 'cli',
    jimengApiUrl: '',
    jimengModel: 'seedance2.0fast',
    jimengRegion: 'cn',
  });
  const [agentMessage, setAgentMessage] = useState('');
  const [agentConfigError, setAgentConfigError] = useState('');
  const [isSavingAgentConfig, setIsSavingAgentConfig] = useState(false);
  const [adminBilling, setAdminBilling] = useState(null);
  const [rechargeRequests, setRechargeRequests] = useState([]);
  const [creditTransactions, setCreditTransactions] = useState([]);
  const [billingActionKey, setBillingActionKey] = useState('');
  const [billingMessage, setBillingMessage] = useState('');
  const [billingError, setBillingError] = useState('');
  const [userGrantMessage, setUserGrantMessage] = useState('');
  const [userGrantError, setUserGrantError] = useState('');
  const [notificationConfig, setNotificationConfig] = useState(null);
  const [notificationConfigMessage, setNotificationConfigMessage] = useState('');
  const [notificationConfigError, setNotificationConfigError] = useState('');
  const [notificationConfigAction, setNotificationConfigAction] = useState('');
  const [agentRuns, setAgentRuns] = useState([]);
  const [submissionControl, setSubmissionControl] = useState(null);
  const [taskUserFilter, setTaskUserFilter] = useState('all');
  const [taskStatusFilter, setTaskStatusFilter] = useState('all');
  const [taskSearch, setTaskSearch] = useState('');
  const [submissionControlAction, setSubmissionControlAction] = useState('');
  const [submissionControlMessage, setSubmissionControlMessage] = useState('');
  const [submissionControlError, setSubmissionControlError] = useState('');
  const [siteControlAction, setSiteControlAction] = useState('');
  const [siteControlMessage, setSiteControlMessage] = useState('');
  const [siteControlError, setSiteControlError] = useState('');
  const adminGrantAttemptRef = useRef({ signature: '', key: '' });
  const userGrantAttemptRef = useRef({ signature: '', key: '' });

  useEffect(() => {
    let isMounted = true;

    async function loadAdminData() {
      try {
        const [
          nextStats,
          nextUsers,
          nextConfig,
          nextNotificationConfig,
          nextAgentStatus,
          nextJimengPool,
          nextAdminBilling,
          nextRechargeRequests,
          nextCreditTransactions,
          nextAgentRuns,
          nextSubmissionControl,
        ] = await Promise.all([
          apiRequest('/admin/stats', { authToken: auth?.token }),
          apiRequest('/admin/users', { authToken: auth?.token }),
          apiRequest('/admin/agent/config', { authToken: auth?.token }),
          apiRequest('/admin/notification-config', { authToken: auth?.token }),
          apiRequest('/admin/agent/status', { authToken: auth?.token }),
          apiRequest('/admin/jimeng/accounts', { authToken: auth?.token }),
          apiRequest('/billing/me', { authToken: auth?.token }),
          apiRequest('/admin/recharge-requests', { authToken: auth?.token }),
          apiRequest('/admin/credit-transactions?limit=200', { authToken: auth?.token }),
          apiRequest('/admin/agent/runs?limit=500', { authToken: auth?.token }),
          apiRequest('/admin/submission-control', { authToken: auth?.token }),
        ]);

        if (isMounted) {
          setStats(nextStats);
          setUsers(nextUsers);
          setAgentConfig(nextConfig);
          setNotificationConfig(nextNotificationConfig);
          setAgentStatus(nextAgentStatus);
          setJimengPool(nextJimengPool);
          setAdminBilling(nextAdminBilling);
          setRechargeRequests(nextRechargeRequests);
          setCreditTransactions(nextCreditTransactions);
          setAgentRuns(nextAgentRuns);
          setSubmissionControl(nextSubmissionControl);
          setAgentForm({
            deepseekBaseUrl: nextConfig.deepseekBaseUrl,
            deepseekModel: nextConfig.deepseekModel,
            deepseekApiKey: '',
            jimengMode: nextConfig.jimengMode,
            jimengApiUrl: nextConfig.jimengApiUrl || '',
            jimengModel: nextConfig.jimengModel,
            jimengRegion: nextConfig.jimengRegion,
          });
          setError('');
        }
      } catch (requestError) {
        if (isMounted) setError(requestError.message);
      } finally {
        if (isMounted) setIsLoading(false);
      }
    }

    loadAdminData();
    return () => {
      isMounted = false;
    };
  }, [auth?.token]);

  useEffect(() => {
    if (activeAdminView !== 'jimeng' || !auth?.token) return undefined;
    let cancelled = false;
    let loading = false;

    async function refreshPoolSilently() {
      if (loading) return;
      loading = true;
      try {
        const nextPool = await apiRequest('/admin/jimeng/accounts', { authToken: auth.token });
        if (!cancelled) setJimengPool(nextPool);
      } catch (requestError) {
        if (!cancelled) setJimengPoolError((current) => current || requestError.message);
      } finally {
        loading = false;
      }
    }

    refreshPoolSilently();
    const timer = window.setInterval(refreshPoolSilently, 3000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeAdminView, auth?.token]);

  useEffect(() => {
    if (activeAdminView !== 'tasks' || !auth?.token) return undefined;
    let cancelled = false;
    let loading = false;

    async function refreshTaskQueueSilently() {
      if (loading) return;
      loading = true;
      try {
        const nextRuns = await apiRequest('/admin/agent/runs?limit=500', {
          authToken: auth.token,
        });
        if (!cancelled) setAgentRuns(nextRuns);
      } catch (requestError) {
        if (!cancelled) setError((current) => current || requestError.message);
      } finally {
        loading = false;
      }
    }

    refreshTaskQueueSilently();
    const timer = window.setInterval(refreshTaskQueueSilently, 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [activeAdminView, auth?.token]);

  async function runJimengPoolAction(key, request, successMessage) {
    if (jimengPoolAction) return false;
    setJimengPoolAction(key);
    setJimengPoolMessage('');
    setJimengPoolError('');
    try {
      const nextPool = await request();
      setJimengPool(nextPool);
      setJimengPoolMessage(successMessage);
      return true;
    } catch (requestError) {
      setJimengPoolError(requestError.message);
      return false;
    } finally {
      setJimengPoolAction('');
    }
  }

  function handleJimengPoolRefresh() {
    return runJimengPoolAction(
      'refresh',
      () => apiRequest('/admin/jimeng/accounts', { authToken: auth?.token }),
      '账号池状态已刷新。',
    );
  }

  function handleJimengAccountCreate(payload) {
    return runJimengPoolAction(
      'create',
      () => apiRequest('/admin/jimeng/accounts', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify(payload),
      }),
      '账号栏位已创建，请点击登录并扫码。',
    );
  }

  function handleJimengAccountLogin(accountId, restart = false) {
    return runJimengPoolAction(
      `${accountId}:login`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}/login${restart ? '/restart' : ''}`, {
        method: 'POST',
        authToken: auth?.token,
      }),
      restart
        ? '登录程序已重新启动，请扫描新二维码。'
        : '登录程序已启动，请扫描页面中的二维码。',
    );
  }

  function handleJimengAccountHealth(accountId) {
    return runJimengPoolAction(
      `${accountId}:health`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}/health`, {
        method: 'POST',
        authToken: auth?.token,
      }),
      '账号登录态检测完成。',
    );
  }

  function handleJimengAccountToggle(accountId, enabled) {
    return runJimengPoolAction(
      `${accountId}:toggle`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}/enabled`, {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({ enabled }),
      }),
      enabled ? '账号已启用，可重新参与任务调度。' : '账号已停用，不再接收新任务。',
    );
  }

  async function handleAgentConfigSubmit(event) {
    event.preventDefault();
    if (isSavingAgentConfig) return;
    setIsSavingAgentConfig(true);
    setAgentMessage('');
    setAgentConfigError('');
    setError('');

    try {
      const savedConfig = await apiRequest('/admin/agent/config', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify(agentForm),
      });
      const [nextAgentStatus, nextJimengPool] = await Promise.all([
        apiRequest('/admin/agent/status', { authToken: auth?.token }),
        apiRequest('/admin/jimeng/accounts', { authToken: auth?.token }),
      ]);
      setAgentConfig(savedConfig);
      setAgentStatus(nextAgentStatus);
      setJimengPool(nextJimengPool);
      setAgentForm((current) => ({ ...current, deepseekApiKey: '' }));
      setAgentMessage(
        savedConfig.deepseekApiKeySet
          ? 'DeepSeek API Key 验证成功，配置已保存'
          : '服务配置已保存',
      );
    } catch (requestError) {
      setAgentMessage('');
      setAgentConfigError(requestError.message);
    } finally {
      setIsSavingAgentConfig(false);
    }
  }

  function updateAgentForm(field, value) {
    setAgentForm((current) => ({ ...current, [field]: value }));
  }

  function switchAdminView(view) {
    setActiveAdminView(view);
    window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
  }

  async function refreshAdminData() {
    setIsLoading(true);
    setError('');

    try {
      const [
        nextStats,
        nextUsers,
        nextConfig,
        nextNotificationConfig,
        nextAgentStatus,
        nextJimengPool,
        nextAdminBilling,
        nextRechargeRequests,
        nextCreditTransactions,
        nextAgentRuns,
        nextSubmissionControl,
      ] = await Promise.all([
        apiRequest('/admin/stats', { authToken: auth?.token }),
        apiRequest('/admin/users', { authToken: auth?.token }),
        apiRequest('/admin/agent/config', { authToken: auth?.token }),
        apiRequest('/admin/notification-config', { authToken: auth?.token }),
        apiRequest('/admin/agent/status', { authToken: auth?.token }),
        apiRequest('/admin/jimeng/accounts', { authToken: auth?.token }),
        apiRequest('/billing/me', { authToken: auth?.token }),
        apiRequest('/admin/recharge-requests', { authToken: auth?.token }),
        apiRequest('/admin/credit-transactions?limit=200', { authToken: auth?.token }),
        apiRequest('/admin/agent/runs?limit=500', { authToken: auth?.token }),
        apiRequest('/admin/submission-control', { authToken: auth?.token }),
      ]);

      setStats(nextStats);
      setUsers(nextUsers);
      setAgentConfig(nextConfig);
      setNotificationConfig(nextNotificationConfig);
      setAgentStatus(nextAgentStatus);
      setJimengPool(nextJimengPool);
      setAdminBilling(nextAdminBilling);
      setRechargeRequests(nextRechargeRequests);
      setCreditTransactions(nextCreditTransactions);
      setAgentRuns(nextAgentRuns);
      setSubmissionControl(nextSubmissionControl);
      setAgentForm((current) => ({
        ...current,
        deepseekBaseUrl: nextConfig.deepseekBaseUrl,
        deepseekModel: nextConfig.deepseekModel,
        jimengMode: nextConfig.jimengMode,
        jimengApiUrl: nextConfig.jimengApiUrl || '',
        jimengModel: nextConfig.jimengModel,
        jimengRegion: nextConfig.jimengRegion,
      }));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }

  async function refreshAdminBillingData() {
    const [nextStats, nextUsers, nextAdminBilling, nextRechargeRequests, nextCreditTransactions] = await Promise.all([
      apiRequest('/admin/stats', { authToken: auth?.token }),
      apiRequest('/admin/users', { authToken: auth?.token }),
      apiRequest('/billing/me', { authToken: auth?.token }),
      apiRequest('/admin/recharge-requests', { authToken: auth?.token }),
      apiRequest('/admin/credit-transactions?limit=200', { authToken: auth?.token }),
    ]);
    setStats(nextStats);
    setUsers(nextUsers);
    setAdminBilling(nextAdminBilling);
    setRechargeRequests(nextRechargeRequests);
    setCreditTransactions(nextCreditTransactions);
  }

  async function handleAdminSelfGrant({ amount, reason }) {
    const signature = JSON.stringify({ amount, reason });
    if (adminGrantAttemptRef.current.signature !== signature) {
      adminGrantAttemptRef.current = {
        signature,
        key: globalThis.crypto?.randomUUID?.() || `admin-grant-${Date.now()}-${Math.random()}`,
      };
    }
    setBillingActionKey('self-grant');
    setBillingMessage('');
    setBillingError('');

    try {
      const result = await apiRequest('/admin/billing/self-grant', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({
          amount,
          reason,
          idempotencyKey: adminGrantAttemptRef.current.key,
        }),
      });
      setAdminBilling(result.billing);
      setCreditTransactions((current) => [
        result.transaction,
        ...current.filter((item) => item.id !== result.transaction.id),
      ]);
      const [nextStats, nextUsers] = await Promise.all([
        apiRequest('/admin/stats', { authToken: auth?.token }),
        apiRequest('/admin/users', { authToken: auth?.token }),
      ]);
      setStats(nextStats);
      setUsers(nextUsers);
      setBillingMessage(`已给当前管理员增加 ${formatNumber(amount)} 积分。`);
      adminGrantAttemptRef.current = { signature: '', key: '' };
      return result;
    } catch (requestError) {
      setBillingError(requestError.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleAdminUserGrant({ userId, amount, reason }) {
    const signature = JSON.stringify({ userId, amount, reason });
    if (userGrantAttemptRef.current.signature !== signature) {
      userGrantAttemptRef.current = {
        signature,
        key: globalThis.crypto?.randomUUID?.() || `user-grant-${Date.now()}-${Math.random()}`,
      };
    }
    setBillingActionKey(`user-grant:${userId}`);
    setUserGrantMessage('');
    setUserGrantError('');

    try {
      const result = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/credits`, {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({
          amount,
          reason,
          idempotencyKey: userGrantAttemptRef.current.key,
        }),
      });
      setUsers((current) => current.map((item) => (
        item.id === result.user.id ? result.user : item
      )));
      setCreditTransactions((current) => [
        result.transaction,
        ...current.filter((item) => item.id !== result.transaction.id),
      ]);
      if (result.user.id === auth?.user?.id) {
        setAdminBilling((current) => current ? { ...current, balance: result.user.creditBalance } : current);
      }
      const nextStats = await apiRequest('/admin/stats', { authToken: auth?.token });
      setStats(nextStats);
      setUserGrantMessage(`已给 ${result.user.email} 增加 ${formatNumber(amount)} 积分。`);
      userGrantAttemptRef.current = { signature: '', key: '' };
      return result;
    } catch (requestError) {
      setUserGrantError(requestError.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleRechargeDecision(requestId, approved) {
    setBillingActionKey(requestId);
    setBillingMessage('');
    setBillingError('');

    try {
      await apiRequest(`/admin/recharge-requests/${encodeURIComponent(requestId)}/decision`, {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({
          approved,
          adminNote: approved ? '管理员后台确认充值' : '管理员后台拒绝充值',
        }),
      });
      await refreshAdminBillingData();
      setBillingMessage(approved ? '充值申请已通过，积分已到账。' : '充值申请已拒绝。');
    } catch (requestError) {
      setBillingError(requestError.message);
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleNotificationConfigSave(payload) {
    setNotificationConfigAction('save');
    setNotificationConfigMessage('');
    setNotificationConfigError('');
    try {
      const saved = await apiRequest('/admin/notification-config', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify(payload),
      });
      setNotificationConfig(saved);
      setNotificationConfigMessage(
        saved.qqBotEnabled ? 'QQ 群机器人配置已验证并保存。' : 'QQ 群通知已关闭，站内通知继续生效。',
      );
      return saved;
    } catch (requestError) {
      setNotificationConfigError(requestError.message);
      return null;
    } finally {
      setNotificationConfigAction('');
    }
  }

  async function handleNotificationConfigTest() {
    setNotificationConfigAction('test');
    setNotificationConfigMessage('');
    setNotificationConfigError('');
    try {
      await apiRequest('/admin/notification-config/qq/test', {
        method: 'POST',
        authToken: auth?.token,
      });
      setNotificationConfigMessage('QQ 测试通知已发送，请检查目标群。');
    } catch (requestError) {
      setNotificationConfigError(requestError.message);
    } finally {
      setNotificationConfigAction('');
    }
  }

  async function handleSubmissionControlToggle() {
    if (!submissionControl || submissionControlAction) return;
    const nextPaused = !submissionControl.paused;
    setSubmissionControlAction(nextPaused ? 'pause' : 'resume');
    setSubmissionControlMessage('');
    setSubmissionControlError('');
    try {
      const saved = await apiRequest('/admin/submission-control', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({ paused: nextPaused }),
      });
      setSubmissionControl(saved);
      setSubmissionControlMessage(
        saved.paused
          ? `已暂停所有普通用户提交，并通知 ${saved.notifiedUsers ?? 0} 位用户。`
          : '已恢复普通用户的任务提交权限。',
      );
    } catch (requestError) {
      setSubmissionControlError(requestError.message);
    } finally {
      setSubmissionControlAction('');
    }
  }

  async function handleSiteControlToggle(field) {
    if (!submissionControl || siteControlAction) return;
    const isRegistration = field === 'registrationEnabled';
    const nextEnabled = !submissionControl[field];
    setSiteControlAction(field);
    setSiteControlMessage('');
    setSiteControlError('');
    try {
      const saved = await apiRequest('/admin/submission-control', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({ [field]: nextEnabled }),
      });
      setSubmissionControl(saved);
      if (isRegistration) {
        setSiteControlMessage(
          saved.registrationEnabled ? '已恢复新用户注册。' : '已停止新用户注册，现有用户登录不受影响。',
        );
      } else {
        setSiteControlMessage(
          saved.rechargeEnabled ? '已恢复用户充值。' : '已停止新的充值申请，已有申请仍可继续审核。',
        );
      }
    } catch (requestError) {
      setSiteControlError(requestError.message);
    } finally {
      setSiteControlAction('');
    }
  }

  if (!auth?.user || auth.user.role !== 'admin') {
    return (
      <main className="admin-shell">
        <div className="empty-admin-state">
          <Shield size={36} />
          <h1>需要管理员权限</h1>
          <p>请使用管理员账号登录后再进入后台管理页面。</p>
          <button className="primary-button" onClick={() => goTo(LOGIN_ROUTE)}>
            去登录
            <ArrowRight size={18} />
          </button>
        </div>
      </main>
    );
  }

  const jimengPoolSummary = jimengPool?.summary || {};
  const usersById = new Map(users.map((userItem) => [userItem.id, userItem]));
  const normalizedTaskSearch = taskSearch.trim().toLowerCase();
  const filteredAgentRuns = agentRuns.filter((run) => {
    const runUser = usersById.get(run.userId);
    const matchesUser = taskUserFilter === 'all' || run.userId === taskUserFilter;
    const matchesStatus = taskStatusFilter === 'all' || run.status === taskStatusFilter;
    const searchText = [
      run.id,
      run.idea,
      run.userEmail,
      runUser?.name,
      ...(run.imageNames || []),
      ...(run.imageRoles || []),
    ].filter(Boolean).join(' ').toLowerCase();
    return matchesUser && matchesStatus && (!normalizedTaskSearch || searchText.includes(normalizedTaskSearch));
  });

  const statCards = [
    { label: '注册用户', value: stats?.totalUsers ?? '-', icon: Users },
    { label: '活跃账号', value: stats?.activeUsers ?? '-', icon: BadgeCheck },
    { label: '7 日登录', value: stats?.recentLogins ?? '-', icon: CalendarClock },
    { label: '分镜任务', value: stats?.generatedShots ?? '-', icon: Clapperboard },
    { label: '创作任务', value: stats?.agentRuns ?? '-', icon: Bot },
    { label: '用户积分', value: formatNumber(stats?.userCreditBalance ?? 0), icon: Coins },
    { label: '充值收入', value: `${formatNumber(stats?.rechargeRevenueCny ?? 0)}元`, icon: CreditCard },
    { label: '运行中', value: stats?.activeAgentRuns ?? '-', icon: Loader2 },
    { label: '失败任务', value: stats?.failedAgentRuns ?? '-', icon: AlertTriangle },
    { label: '队列长度', value: stats?.queueSize ?? '-', icon: Workflow },
  ];

  const adminInsights = [
    {
      label: '分镜服务状态',
      value: agentConfig?.deepseekApiKeySet ? '已接入' : '待配置',
      text: agentConfig?.deepseekApiKeySet ? '分镜服务密钥已保存，可直接处理创作任务。' : '配置 API Key 后可开启真实创作流程。',
      icon: ShieldCheck,
    },
    {
      label: '当前队列',
      value: `${agentStatus?.queueSize ?? 0}`,
      text: `${agentStatus?.runningRuns ?? 0} 个任务运行中，${agentStatus?.failedRuns ?? 0} 个任务失败。`,
      icon: Workflow,
    },
    {
      label: '即梦账号',
      value: `${jimengPoolSummary.available ?? 0}/${jimengPoolSummary.total ?? 0}`,
      text: `当前可用并发 ${jimengPoolSummary.availableConcurrency ?? 0}，执行中 ${jimengPoolSummary.active ?? 0} 个任务。`,
      icon: Clapperboard,
    },
    {
      label: '用户规模',
      value: `${stats?.activeUsers ?? 0}/${stats?.totalUsers ?? 0}`,
      text: `站内积分余额 ${formatNumber(stats?.userCreditBalance ?? 0)}，累计充值 ${formatNumber(stats?.rechargeRevenueCny ?? 0)} 元。`,
      icon: Users,
    },
  ];

  const adminMenuItems = [
    { id: 'overview', label: '运营概览', icon: BarChart3, description: '用户、创作任务与服务状态' },
    { id: 'billing', label: '积分与充值', icon: CreditCard, description: '充值审核、流水与管理员加分' },
    { id: 'tasks', label: '任务管理', icon: Workflow, description: '提交记录、内容与全站提交权限' },
    { id: 'agent', label: '服务配置', icon: Bot, description: '分镜服务、即梦模式与最近运行' },
    { id: 'jimeng', label: '即梦账号', icon: Clapperboard, description: '会员、积分与调用明细' },
    { id: 'jimengDocs', label: 'CLI 文档', icon: FileText, description: '官方命令要点与注意事项' },
    { id: 'users', label: '用户管理', icon: Users, description: '账号、角色与登录状态' },
    { id: 'system', label: '系统配置', icon: Settings2, description: '注册、充值与服务状态' },
  ];
  const activeAdminMeta = adminMenuItems.find((item) => item.id === activeAdminView) || adminMenuItems[0];

  return (
    <main className="admin-shell admin-dashboard-shell">
      <aside className="admin-sidebar">
        <button className="brand-mark brand-button" onClick={onShowIntro}>
          <BrandLogo />
          <span>Dreamina Studio</span>
        </button>
        <nav className="admin-menu" aria-label="后台功能目录">
          {adminMenuItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                className={activeAdminView === item.id ? 'active' : ''}
                key={item.id}
                type="button"
                onClick={() => switchAdminView(item.id)}
              >
                <Icon size={17} />
                <span>
                  <strong>{item.label}</strong>
                  <small>{item.description}</small>
                </span>
              </button>
            );
          })}
        </nav>
        <div className="header-actions">
          <button className="icon-text-button" onClick={onShowCreate}>
            <WandSparkles size={16} />
            创作台
          </button>
          <button className="icon-text-button danger" onClick={onLogout}>
            <LogOut size={16} />
            退出
          </button>
        </div>
      </aside>

      <section className="admin-main">
        <div className="admin-topbar">
          <div>
            <strong>{activeAdminMeta.label}</strong>
            <span>{activeAdminMeta.description}</span>
          </div>
          <div className="admin-topbar-actions">
            <NotificationCenter
              auth={auth}
              onNotification={(notification) => {
                if (notification.type === 'recharge_pending') {
                  refreshAdminBillingData().catch((requestError) => setBillingError(requestError.message));
                }
              }}
              onOpenNotification={(notification) => {
                if (notification.type === 'recharge_pending') {
                  switchAdminView('billing');
                  refreshAdminBillingData().catch((requestError) => setBillingError(requestError.message));
                  return true;
                }
                return false;
              }}
            />
            <button className="ghost-button" onClick={refreshAdminData} disabled={isLoading}>
              {isLoading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
              同步数据
            </button>
            <button className="ghost-button" onClick={onShowIntro}>
              <Sparkles size={16} />
              团队官网
            </button>
          </div>
        </div>

        <div className="admin-content">
          {activeAdminView === 'overview' ? (
            <>
              <section className="admin-hero">
                <div>
                  <div className="eyebrow">
                    <ShieldCheck size={14} />
                    管理员后台
                  </div>
                  <h1>用户情况与运营概览</h1>
                  <p>查看注册用户、最近登录、账号角色和当前创作任务情况，后续可继续扩展权限、订单和项目管理。</p>
                  <div className="admin-hero-actions">
                    <button className="primary-button" onClick={onShowCreate}>
                      <WandSparkles size={18} />
                      进入创作台
                    </button>
                    <button className="secondary-link-button" type="button" onClick={() => switchAdminView('agent')}>
                      服务配置
                      <ChevronRight size={16} />
                    </button>
                  </div>
                </div>
                <div className="admin-user-chip">
                  <span>{auth.user.name.slice(0, 1).toUpperCase()}</span>
                  <div>
                    <strong>{auth.user.name}</strong>
                    <small>{auth.user.email}</small>
                  </div>
                </div>
              </section>

              <section className="admin-insight-grid">
                {adminInsights.map((item) => {
                  const Icon = item.icon;
                  return (
                    <article className="admin-insight-card" key={item.label}>
                      <span>
                        <Icon size={17} />
                        {item.label}
                      </span>
                      <strong>{item.value}</strong>
                      <p>{item.text}</p>
                    </article>
                  );
                })}
              </section>

              <section className="admin-stat-grid">
                {statCards.map((card, index) => {
                  const Icon = card.icon;
                  return (
                    <article className={`admin-stat-card admin-stat-card-${index + 1}`} key={card.label}>
                      <Icon size={20} />
                      <strong>{card.value}</strong>
                      <span>{card.label}</span>
                    </article>
                  );
                })}
              </section>
            </>
          ) : null}

          {activeAdminView === 'tasks' ? (
            <section className="admin-panel admin-task-panel">
              <div className={`submission-control-card ${submissionControl?.paused ? 'paused' : 'open'}`}>
                <div className="submission-control-copy">
                  <span className="submission-control-icon">
                    {submissionControl?.paused ? <Lock size={20} /> : <ShieldCheck size={20} />}
                  </span>
                  <div>
                    <small>全站任务提交权限</small>
                    <strong>{submissionControl?.paused ? '普通用户提交已暂停' : '普通用户可以正常提交'}</strong>
                    <p>
                      {submissionControl?.paused
                        ? submissionControl.message
                        : '关闭后，普通用户的新任务与首次分镜确认将暂停，管理员仍可继续测试。'}
                    </p>
                  </div>
                </div>
                <button
                  className={submissionControl?.paused ? 'primary-button' : 'submission-pause-button'}
                  disabled={!submissionControl || Boolean(submissionControlAction)}
                  onClick={handleSubmissionControlToggle}
                  type="button"
                >
                  {submissionControlAction ? <Loader2 className="spin" size={17} /> : submissionControl?.paused ? <Play size={17} /> : <Lock size={17} />}
                  {submissionControlAction
                    ? '正在更新...'
                    : submissionControl?.paused ? '恢复用户提交' : '暂停所有用户提交'}
                </button>
              </div>

              {submissionControlMessage ? <p className="agent-message" role="status">{submissionControlMessage}</p> : null}
              {submissionControlError ? <p className="agent-message error" role="alert">{submissionControlError}</p> : null}

              <div className="admin-task-heading">
                <div>
                  <span><Workflow size={18} /> 用户任务记录</span>
                  <small>显示最近 {agentRuns.length} 条持久化任务，按提交时间倒序排列</small>
                </div>
                <strong>{filteredAgentRuns.length} 条</strong>
              </div>

              <div className="admin-task-filters">
                <label>
                  <span>搜索提交内容</span>
                  <input
                    aria-label="搜索提交内容"
                    onChange={(event) => setTaskSearch(event.target.value)}
                    placeholder="创意、邮箱、任务 ID、参考图角色"
                    type="search"
                    value={taskSearch}
                  />
                </label>
                <label>
                  <span>提交用户</span>
                  <select
                    aria-label="筛选提交用户"
                    onChange={(event) => setTaskUserFilter(event.target.value)}
                    value={taskUserFilter}
                  >
                    <option value="all">全部用户</option>
                    {users.map((userItem) => (
                      <option key={userItem.id} value={userItem.id}>{userItem.name} · {userItem.email}</option>
                    ))}
                  </select>
                </label>
                <label>
                  <span>任务状态</span>
                  <select
                    aria-label="筛选任务状态"
                    onChange={(event) => setTaskStatusFilter(event.target.value)}
                    value={taskStatusFilter}
                  >
                    <option value="all">全部状态</option>
                    {Object.entries(runStatusLabels).map(([status, label]) => (
                      <option key={status} value={status}>{label}</option>
                    ))}
                  </select>
                </label>
              </div>

              {filteredAgentRuns.length === 0 ? (
                <div className="admin-task-empty">
                  <FileText size={22} />
                  <span>{agentRuns.length ? '没有符合当前筛选条件的任务。' : '还没有用户提交任务。'}</span>
                </div>
              ) : (
                <div className="admin-task-list">
                  {filteredAgentRuns.map((run) => {
                    const runUser = usersById.get(run.userId);
                    const statusTone = run.status === 'failed'
                      ? 'failed'
                      : run.status === 'completed' ? 'done' : run.status === 'awaiting_confirmation' ? 'queued' : 'active';
                    return (
                      <article className="admin-task-card" key={run.id}>
                        <div className="admin-task-card-head">
                          <div className="admin-task-user">
                            <span>{(runUser?.name || run.userEmail || '?').slice(0, 1).toUpperCase()}</span>
                            <div>
                              <strong>{runUser?.name || '未知用户'}</strong>
                              <small>{run.userEmail}</small>
                            </div>
                          </div>
                          <div className="admin-task-submit-time">
                            <small>提交时间</small>
                            <strong>{formatTaskSubmitTime(run.createdAt)}</strong>
                          </div>
                          <em className={`status-pill ${statusTone}`}>{runStatusLabels[run.status] || run.status}</em>
                        </div>

                        <div className="admin-task-meta">
                          <span>{run.creationMode === 'single' ? '单片创作' : '长片创作'}</span>
                          <span>{formatProjectDuration(run.duration)}</span>
                          <span>{getJimengModelOption(run.jimengModel).shortLabel}</span>
                          <span>{run.scenes?.length || 0} 个分镜</span>
                          <span title={run.id}>ID {run.id}</span>
                        </div>

                        <AdminTaskQueueSummary run={run} />

                        <div className="admin-task-idea">
                          <small>用户提交内容</small>
                          <p>{run.idea}</p>
                        </div>

                        <details className="admin-task-details">
                          <summary>查看完整提交内容</summary>
                          <div className="admin-task-detail-grid">
                            <div>
                              <strong>创作参数</strong>
                              <p>风格：{run.style} · 画幅：{run.ratio} · 单段时长：{run.segmentDuration} 秒</p>
                            </div>
                            <div>
                              <strong>参考图片与名称</strong>
                              {(run.imageNames || []).length ? (
                                <ul>
                                  {run.imageNames.map((name, index) => (
                                    <li key={`${run.id}-${name}-${index}`}>{name}：{run.imageRoles?.[index] || '未填写名称'}</li>
                                  ))}
                                </ul>
                              ) : <p>未提交参考图片。</p>}
                            </div>
                          </div>
                          {(run.scenes || []).length ? (
                            <div className="admin-task-scenes">
                              <strong>已确认 / 已执行分镜</strong>
                              {run.scenes.map((scene) => (
                                <div key={scene.id}>
                                  <span>{scene.number} · {scene.title} · {scene.duration} 秒</span>
                                  <p>{scene.prompt}</p>
                                </div>
                              ))}
                            </div>
                          ) : null}
                          {run.error ? <p className="admin-task-error">失败原因：{run.error}</p> : null}
                        </details>
                      </article>
                    );
                  })}
                </div>
              )}
            </section>
          ) : null}

          {activeAdminView === 'agent' ? (
            <section className="admin-panel agent-admin-panel">
              <div className="section-heading">
                <span>
                  <Bot size={18} />
                  服务配置
                </span>
                <small>
                  {agentConfig?.deepseekApiKeySet ? '分镜服务已配置' : '等待配置分镜服务 API Key'}
                </small>
              </div>

              <div className="agent-console-grid">
                <form className="agent-config-form" onSubmit={handleAgentConfigSubmit}>
                <label className="auth-field">
                  <span>分镜服务 Base URL</span>
                  <div>
                    <Link2 size={17} />
                    <input
                      type="password"
                      value={agentForm.deepseekBaseUrl}
                      onChange={(event) => updateAgentForm('deepseekBaseUrl', event.target.value)}
                      placeholder="留空则保持当前服务地址"
                    />
                  </div>
                </label>

                <label className="auth-field">
                  <span>分镜服务模型</span>
                  <div>
                    <Bot size={17} />
                    <input
                      type="password"
                      value={agentForm.deepseekModel}
                      onChange={(event) => updateAgentForm('deepseekModel', event.target.value)}
                      placeholder="留空则保持当前模型"
                    />
                  </div>
                </label>

                <label className="auth-field">
                  <span>分镜服务 API Key</span>
                  <div>
                    <Lock size={17} />
                    <input
                      type="password"
                      value={agentForm.deepseekApiKey}
                      onChange={(event) => updateAgentForm('deepseekApiKey', event.target.value)}
                      placeholder={agentConfig?.deepseekApiKeySet ? '留空则保持当前密钥' : '请输入管理员 API Key'}
                    />
                  </div>
                </label>

                <label className="auth-field">
                  <span>即梦接入模式</span>
                  <div>
                    <Clapperboard size={17} />
                    <select
                      value={agentForm.jimengMode}
                      onChange={(event) => updateAgentForm('jimengMode', event.target.value)}
                    >
                      <option value="cli">内置 CLI</option>
                      <option value="mock">本地测试</option>
                    </select>
                  </div>
                </label>

                <label className="auth-field">
                  <span>默认视频模型</span>
                  <div>
                    <Route size={17} />
                    <select
                      value={agentForm.jimengModel}
                      onChange={(event) => updateAgentForm('jimengModel', event.target.value)}
                    >
                      {jimengModelOptions.map((option) => (
                        <option value={option.value} key={option.value}>{option.label}</option>
                      ))}
                    </select>
                  </div>
                </label>

                <label className="auth-field">
                  <span>即梦区域</span>
                  <div>
                    <Route size={17} />
                    <select
                      value={agentForm.jimengRegion}
                      onChange={(event) => updateAgentForm('jimengRegion', event.target.value)}
                    >
                      <option value="cn">中国大陆</option>
                      <option value="sg">新加坡</option>
                      <option value="hk">中国香港</option>
                      <option value="us">美国</option>
                      <option value="jp">日本</option>
                    </select>
                  </div>
                </label>

                <button className="submit-button" disabled={isSavingAgentConfig} type="submit">
                  {isSavingAgentConfig ? <Loader2 className="spin" size={18} /> : <ShieldCheck size={18} />}
                  {isSavingAgentConfig ? '正在验证并保存...' : '保存服务配置'}
                </button>
                {agentMessage ? <p className="agent-message" role="status">{agentMessage}</p> : null}
                {agentConfigError ? <p className="agent-message error" role="alert">{agentConfigError}</p> : null}
              </form>

              <div className="agent-status-panel">
                <div className="agent-status-grid">
                  <div className="agent-status-card">
                    <span>分镜服务</span>
                    <strong>{agentStatus?.config?.deepseekApiKeySet ? '已配置' : '待配置'}</strong>
                    <small>{agentStatus?.config?.deepseekApiKeySet ? 'API Key 已保存' : '未配置 API Key'}</small>
                  </div>
                  <div className="agent-status-card">
                    <span>即梦 CLI</span>
                    <strong>{agentStatus?.config?.jimengCliAvailable ? '已内置' : '不可用'}</strong>
                    <small>默认模型：{getJimengModelOption(agentStatus?.config?.jimengModel).shortLabel}</small>
                  </div>
                  <div className="agent-status-card">
                    <span>运行中任务</span>
                    <strong>{agentStatus?.runningRuns ?? 0}</strong>
                    <small>{agentStatus?.failedRuns ?? 0} 个失败任务</small>
                  </div>
                </div>

                <div className="agent-run-list">
                  <div className="agent-run-list-head">
                    <strong>最近运行</strong>
                    <small>{(agentStatus?.recentRuns || []).length} 条记录</small>
                  </div>
                  {(agentStatus?.recentRuns || []).length === 0 ? (
                    <p>还没有创作运行记录。</p>
                  ) : (
                    agentStatus.recentRuns.map((run) => (
                      <article className="agent-run-item" key={run.id}>
                        <div>
                          <strong>{run.idea}</strong>
                          <small>{run.userEmail} / {getJimengModelOption(run.jimengModel).shortLabel}</small>
                        </div>
                        <span className={`status-pill ${run.status === 'failed' ? 'failed' : run.status === 'completed' ? 'done' : 'active'}`}>
                          {run.status}
                        </span>
                      </article>
                    ))
                  )}
                </div>
              </div>
              </div>
            </section>
          ) : null}

          {activeAdminView === 'billing' ? (
            <AdminBillingPanel
              key={`billing-${notificationConfig?.updatedAt || 'loading'}`}
              actionKey={billingActionKey}
              billing={adminBilling}
              error={billingError}
              message={billingMessage}
              notificationAction={notificationConfigAction}
              notificationConfig={notificationConfig}
              notificationError={notificationConfigError}
              notificationMessage={notificationConfigMessage}
              onDecision={handleRechargeDecision}
              onGrant={handleAdminSelfGrant}
              onSaveNotificationConfig={handleNotificationConfigSave}
              onTestNotificationConfig={handleNotificationConfigTest}
              rechargeRequests={rechargeRequests}
              transactions={creditTransactions}
            />
          ) : null}

          {activeAdminView === 'jimeng' ? (
            <JimengAccountsPanel
              actionKey={jimengPoolAction}
              authToken={auth?.token}
              error={jimengPoolError}
              message={jimengPoolMessage}
              onCreate={handleJimengAccountCreate}
              onHealth={handleJimengAccountHealth}
              onLogin={handleJimengAccountLogin}
              onRefresh={handleJimengPoolRefresh}
              onToggle={handleJimengAccountToggle}
              pool={jimengPool}
            />
          ) : null}

          {activeAdminView === 'jimengDocs' ? (
            <section className="admin-panel jimeng-docs-panel">
              <div className="section-heading">
                <span>
                  <FileText size={18} />
                  即梦 CLI 文档要点
                </span>
                <small>整理自官方 CLI 帮助、安装脚本与随 CLI 分发的 SKILL.md</small>
              </div>

              <div className="jimeng-docs-grid">
                {jimengCliDocs.map((section) => (
                  <article className="jimeng-doc-card" key={section.title}>
                    <span>
                      <FileText size={16} />
                      {section.title}
                    </span>
                    <ul>
                      {section.points.map((point) => (
                        <li key={point}>{point}</li>
                      ))}
                    </ul>
                  </article>
                ))}
              </div>

              <div className="jimeng-model-reference">
                <div className="agent-run-list-head">
                  <strong>模型选择参考</strong>
                  <small>速度、质量和成本为产品侧倾向说明，实际积分消耗以调用明细为准</small>
                </div>
                <div className="jimeng-model-table">
                  <div className="jimeng-model-row jimeng-model-head">
	                    <span>模型</span>
	                    <span>速度</span>
	                    <span>质量</span>
	                    <span>定价</span>
	                    <span>扣费规则</span>
	                  </div>
                  {jimengModelOptions.map((option) => (
                    <div className="jimeng-model-row" key={option.value}>
                      <span>
                        <strong>{option.label}</strong>
                        <small>{option.value}</small>
                      </span>
	                      <span>{option.speed}</span>
	                      <span>{option.quality}</span>
	                      <span>{option.cost}</span>
	                      <span>每 5 秒片段 {option.pricePer5} 积分</span>
	                    </div>
	                  ))}
                </div>
              </div>
            </section>
          ) : null}

          {activeAdminView === 'users' ? (
            <AdminUsersPanel
              actionKey={billingActionKey}
              error={error}
              grantError={userGrantError}
              grantMessage={userGrantMessage}
              isLoading={isLoading}
              onGrant={handleAdminUserGrant}
              users={users}
            />
          ) : null}

          {activeAdminView === 'system' ? (
            <section className="admin-panel admin-system-panel">
              <div className="section-heading">
                <span>
                  <Settings2 size={18} />
                  系统配置
                </span>
                <small>站点访问开关与运行参数</small>
              </div>
              <div className="admin-site-control-grid">
                <article className={`admin-site-control-card ${submissionControl?.registrationEnabled === false ? 'paused' : 'open'}`}>
                  <div>
                    <span className="admin-site-control-icon">
                      {submissionControl?.registrationEnabled === false ? <Lock size={20} /> : <UserPlus size={20} />}
                    </span>
                    <div>
                      <small>新用户注册</small>
                      <strong>{submissionControl?.registrationEnabled === false ? '注册已停止' : '允许新用户注册'}</strong>
                      <p>
                        {submissionControl?.registrationEnabled === false
                          ? submissionControl.registrationMessage || REGISTRATION_CLOSED_MESSAGE
                          : '关闭后无法获取注册验证码或创建新账号，现有用户仍可正常登录。'}
                      </p>
                    </div>
                  </div>
                  <button
                    className={submissionControl?.registrationEnabled === false ? 'primary-button' : 'submission-pause-button'}
                    disabled={!submissionControl || Boolean(siteControlAction)}
                    onClick={() => handleSiteControlToggle('registrationEnabled')}
                    type="button"
                  >
                    {siteControlAction === 'registrationEnabled'
                      ? <Loader2 className="spin" size={17} />
                      : submissionControl?.registrationEnabled === false ? <Play size={17} /> : <Lock size={17} />}
                    {siteControlAction === 'registrationEnabled'
                      ? '正在更新...'
                      : submissionControl?.registrationEnabled === false ? '恢复新用户注册' : '停止新用户注册'}
                  </button>
                </article>

                <article className={`admin-site-control-card ${submissionControl?.rechargeEnabled === false ? 'paused' : 'open'}`}>
                  <div>
                    <span className="admin-site-control-icon">
                      {submissionControl?.rechargeEnabled === false ? <Lock size={20} /> : <CreditCard size={20} />}
                    </span>
                    <div>
                      <small>用户充值</small>
                      <strong>{submissionControl?.rechargeEnabled === false ? '充值已停止' : '允许用户充值'}</strong>
                      <p>
                        {submissionControl?.rechargeEnabled === false
                          ? submissionControl.rechargeMessage || RECHARGE_CLOSED_MESSAGE
                          : '关闭后不能提交新的充值申请，已有申请仍可审核，管理员加积分不受影响。'}
                      </p>
                    </div>
                  </div>
                  <button
                    className={submissionControl?.rechargeEnabled === false ? 'primary-button' : 'submission-pause-button'}
                    disabled={!submissionControl || Boolean(siteControlAction)}
                    onClick={() => handleSiteControlToggle('rechargeEnabled')}
                    type="button"
                  >
                    {siteControlAction === 'rechargeEnabled'
                      ? <Loader2 className="spin" size={17} />
                      : submissionControl?.rechargeEnabled === false ? <Play size={17} /> : <Lock size={17} />}
                    {siteControlAction === 'rechargeEnabled'
                      ? '正在更新...'
                      : submissionControl?.rechargeEnabled === false ? '恢复充值' : '停止充值'}
                  </button>
                </article>
              </div>
              {siteControlMessage ? <p className="agent-message" role="status">{siteControlMessage}</p> : null}
              {siteControlError ? <p className="agent-message error" role="alert">{siteControlError}</p> : null}
              <div className="admin-system-grid">
                <article className="admin-system-card">
                  <span>
                    <ShieldCheck size={17} />
                    登录权限
                  </span>
                  <strong>管理员专用</strong>
                  <p>当前后台仅允许 admin 角色访问，未授权用户会被引导到登录页。</p>
                </article>
                <article className="admin-system-card">
                  <span>
                    <Route size={17} />
                    API 网关
                  </span>
                  <strong>{API_BASE_URL}</strong>
                  <p>前端请求统一通过该地址转发，便于部署时切换后端入口。</p>
                </article>
                <article className="admin-system-card">
                  <span>
                    <Bot size={17} />
                    服务模式
                  </span>
                  <strong>{agentConfig?.jimengMode || agentForm.jimengMode}</strong>
                  <p>可在服务配置里调整即梦接入模式、默认视频模型与分镜服务参数。</p>
                </article>
              </div>
              <div className="admin-system-actions">
                <button className="primary-button" type="button" onClick={() => switchAdminView('agent')}>
                  <Bot size={18} />
                  配置服务
                </button>
                <button className="secondary-link-button" type="button" onClick={refreshAdminData} disabled={isLoading}>
                  {isLoading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
                  同步系统状态
                </button>
              </div>
            </section>
          ) : null}
        </div>
      </section>
    </main>
  );
}

function getSceneDurations(duration, segmentDuration) {
  const count = Math.ceil(duration / segmentDuration);
  const durations = Array.from({ length: count }, () => segmentDuration);
  durations[durations.length - 1] = duration - segmentDuration * (count - 1);

  if (durations.length > 1 && durations[durations.length - 1] < 4) {
    const combined = durations[durations.length - 2] + durations[durations.length - 1];
    durations[durations.length - 2] = Math.floor(combined / 2);
    durations[durations.length - 1] = combined - durations[durations.length - 2];
  }
  return durations;
}

function createScenes(duration, idea, style, segmentDuration = 10, projectId = 'draft') {
  let start = 0;
  return getSceneDurations(duration, segmentDuration).map((sceneDuration, index) => {
    const end = start + sceneDuration;
    const status = 'locked';
    const scene = {
      id: `${projectId}-scene-${index + 1}`,
      number: String(index + 1).padStart(2, '0'),
      time: `${formatTime(start)} - ${formatTime(end)}`,
      title: `分镜 ${String(index + 1).padStart(2, '0')}`,
      status,
      progress: 0,
      prompt: `${style}，延续同一角色、场景光线和镜头语言：${idea}`,
      duration: sceneDuration,
    };
    start = end;
    return scene;
  });
}

function formatTime(seconds) {
  const mins = Math.floor(seconds / 60);
  const secs = seconds % 60;
  return `${mins}:${String(secs).padStart(2, '0')}`;
}

function formatQueueNumber(value) {
  return Number(value || 0).toLocaleString('zh-CN');
}

function formatQueueEta(seconds) {
  const value = Number(seconds || 0);
  if (value < 60) return '少于 1 分钟';
  return `${Math.ceil(value / 60).toLocaleString('zh-CN')} 分钟`;
}

function formatProjectTime(timestamp) {
  if (!timestamp) return '时间未知';
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(timestamp * 1000));
}

function formatTaskSubmitTime(timestamp) {
  if (!timestamp) return '时间未知';
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(timestamp * 1000));
}

function formatProjectDuration(seconds) {
  const value = Number(seconds || 0);
  if (value >= 60 && value % 60 === 0) return `${value / 60} 分钟`;
  return `${value} 秒`;
}

function isOfficialQueueInfo(queue) {
  return Boolean(
    queue
    && (
      queue.source === 'jimeng_cli'
      || queue.source === 'jimeng_cli_upstream'
      || queue.phase === 'jimeng_official'
      || queue.phase === 'jimeng_official_upstream'
    )
  );
}

function formatQueuePosition(queue) {
  if (Number.isInteger(queue?.position) && queue.position > 0 && Number.isInteger(queue?.total)) {
    return `${formatQueueNumber(queue.position)}/${formatQueueNumber(queue.total)}`;
  }
  if (Number.isInteger(queue?.tasksAhead) && queue.tasksAhead >= 0) {
    return `前方 ${formatQueueNumber(queue.tasksAhead)} 个任务`;
  }
  return queue?.status === 'processing' ? '官方生成中' : '等待实时位置';
}

function AdminTaskQueueSummary({ run }) {
  const reportedQueue = run?.queue || null;
  const studioQueue = reportedQueue && !isOfficialQueueInfo(reportedQueue)
    ? reportedQueue
    : null;
  const officialQueue = run?.officialQueue
    || (isOfficialQueueInfo(reportedQueue) && reportedQueue?.phase !== 'jimeng_official_upstream'
      ? reportedQueue
      : null);
  const upstreamOfficialQueue = run?.upstreamOfficialQueue || null;
  const entries = [
    studioQueue
      ? {
          key: 'studio',
          label: '站内调度',
          value: Number.isInteger(studioQueue.usersAhead)
            ? `${formatQueueNumber(studioQueue.usersAhead)} 人在前`
            : Number.isInteger(studioQueue.position)
              ? `${formatQueueNumber(studioQueue.position)}/${formatQueueNumber(studioQueue.total)}`
              : '正在处理',
          eta: Number.isFinite(studioQueue.estimatedWaitSeconds)
            ? `预计 ${formatQueueEta(studioQueue.estimatedWaitSeconds)}`
            : '等待账号调度',
          tone: 'studio',
        }
      : null,
    officialQueue
      ? {
          key: 'official',
          label: '本任务 · 即梦官方',
          value: formatQueuePosition(officialQueue),
          eta: Number.isFinite(officialQueue.estimatedWaitSeconds)
            ? `预计 ${formatQueueEta(officialQueue.estimatedWaitSeconds)}`
            : '官方任务已受理',
          tone: 'official',
        }
      : null,
    upstreamOfficialQueue
      ? {
          key: 'upstream',
          label: '前序任务 · 即梦官方',
          value: formatQueuePosition(upstreamOfficialQueue),
          eta: Number.isFinite(upstreamOfficialQueue.estimatedWaitSeconds)
            ? `当前账号预计 ${formatQueueEta(upstreamOfficialQueue.estimatedWaitSeconds)}`
            : '等待前序任务释放账号',
          tone: 'upstream',
        }
      : null,
  ].filter(Boolean);

  if (!entries.length) return null;
  return (
    <div className="admin-task-queue-grid" aria-label="任务实时排队情况">
      {entries.map((entry) => (
        <div className={`admin-task-queue-item ${entry.tone}`} key={entry.key}>
          <span><Workflow size={14} />{entry.label}</span>
          <strong>{entry.value}</strong>
          <small><Clock3 size={13} />{entry.eta}</small>
        </div>
      ))}
    </div>
  );
}

function LiveQueueStatus({ queue }) {
  if (!queue) return null;

  const isUpstreamOfficialQueue = queue.source === 'jimeng_cli_upstream'
    || queue.phase === 'jimeng_official_upstream';
  const isOfficialQueue = isOfficialQueueInfo(queue);
  const isStoryboardQueue = queue.phase === 'storyboard_planning';
  const hasPosition = Number.isInteger(queue.position) && queue.position > 0;
  const hasStudioUserCount = !isOfficialQueue && Number.isInteger(queue.usersAhead) && queue.usersAhead >= 0;
  const hasEta = Number.isFinite(queue.estimatedWaitSeconds) && queue.estimatedWaitSeconds >= 0;
  const phaseLabel = isUpstreamOfficialQueue
    ? '前序任务 · 即梦官方排队'
    : isOfficialQueue
    ? '即梦官方排队'
    : isStoryboardQueue ? '分镜规划队列' : '站内视频调度';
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
      className={`live-queue-status ${queue.status} ${isUpstreamOfficialQueue ? 'upstream' : ''}`}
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
        {isOfficialQueue && queue.furthestTasksAhead > queue.tasksAhead ? (
          <span>各分镜最多前方 {formatQueueNumber(queue.furthestTasksAhead)} 个任务</span>
        ) : null}
        {!isOfficialQueue && Number.isInteger(queue.concurrency) ? (
          <span>{formatQueueNumber(queue.concurrency)} 路并发</span>
        ) : null}
        {!isStoryboardQueue && runPending > 0 ? <span>本任务 {formatQueueNumber(runPending)} 段待调度</span> : null}
        {!isStoryboardQueue && queue.runActive > 0 ? <span>{formatQueueNumber(queue.runActive)} 段生成中</span> : null}
      </div>
    </div>
  );
}

function getProjectCreationMode(project) {
  return project?.creationMode === 'single' ? 'single' : 'long';
}

function WorkspaceModeSwitch({
  longModeEnabled,
  longModeMessage,
  mode,
  onChange,
}) {
  return (
    <div className="workspace-mode-switch" aria-label="创作台类型">
      <button
        className={mode === 'single' ? 'selected' : ''}
        onClick={() => onChange('single')}
        type="button"
      >
        <Play size={14} />
        单片创作台
      </button>
      <button
        className={mode === 'long' ? 'selected' : ''}
        disabled={!longModeEnabled}
        onClick={() => onChange('long')}
        title={!longModeEnabled ? longModeMessage : undefined}
        type="button"
      >
        {longModeEnabled ? <Clapperboard size={14} /> : <Lock size={14} />}
        {longModeEnabled ? '长片创作台' : '长片创作台（暂时关闭）'}
      </button>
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
      {type === 'model' ? <Zap size={15} /> : <Sparkles size={15} />}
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
  const imageUrls = useRef(new Set());
  const scenesRef = useRef([]);
  const restoreRunRef = useRef(null);
  const restoreDraftRequestRef = useRef(0);
  const submissionAttemptRef = useRef({ signature: '', key: '' });
  const [workspaceMode, setWorkspaceMode] = useState('single');
  const [idea, setIdea] = useState('');
  const [duration, setDuration] = useState(5);
  const [segmentDuration, setSegmentDuration] = useState(5);
  const [style, setStyle] = useState('电影感');
  const [ratio, setRatio] = useState('16:9');
  const [jimengModel, setJimengModel] = useState('seedance2.0fast');
  const [images, setImages] = useState([]);
  const [isGenerating, setIsGenerating] = useState(false);
  const [stageIndex, setStageIndex] = useState(0);
  const [progress, setProgress] = useState(0);
  const [scenes, setScenes] = useState([]);
  const [projects, setProjects] = useState([]);
  const [historyLoading, setHistoryLoading] = useState(true);
  const [historyError, setHistoryError] = useState('');
  const [candidates, setCandidates] = useState([]);
  const [selectedCandidateId, setSelectedCandidateId] = useState('');
  const [activeRunId, setActiveRunId] = useState('');
  const [isConfirming, setIsConfirming] = useState(false);
  const [apiStatus, setApiStatus] = useState('正在连接创作服务...');
  const [apiError, setApiError] = useState('');
  const [finalVideoUrl, setFinalVideoUrl] = useState('');
  const [previewScene, setPreviewScene] = useState(null);
  const [runStatus, setRunStatus] = useState('idle');
  const [queueInfo, setQueueInfo] = useState(null);
  const [officialQueueInfo, setOfficialQueueInfo] = useState(null);
  const [upstreamOfficialQueueInfo, setUpstreamOfficialQueueInfo] = useState(null);
  const [billing, setBilling] = useState(null);
  const [billingError, setBillingError] = useState('');
  const [submissionControl, setSubmissionControl] = useState(null);
  const [restoringProjectId, setRestoringProjectId] = useState('');

  scenesRef.current = scenes;

  const selectedDuration = useMemo(
    () => durationOptions.find((item) => item.value === duration),
    [duration],
  );
  const selectedDurationIndex = Math.max(
    durationOptions.findIndex((item) => item.value === duration),
    0,
  );
  const selectedJimengModel = getJimengModelOption(jimengModel);
  const isSingleMode = workspaceMode === 'single';
  const estimatedCreditCost = useMemo(
    () => calculateCreditCost(jimengModel, [duration]),
    [jimengModel, duration],
  );

  const completeCount = scenes.filter((scene) => scene.status === 'done').length;
  const runLocked = isGenerating || isConfirming || runStatus === 'awaiting_confirmation';
  const controlsLocked = isGenerating || isConfirming;
  const isStoryboardReview = runStatus === 'awaiting_confirmation' && candidates.length > 0;
  const storyboardTotalDuration = scenes.reduce((sum, scene) => sum + Number(scene.duration || 0), 0);
  const storyboardDurationValid = storyboardTotalDuration === duration;
  const storyboardPromptsValid = scenes.every(
    (scene) => scene.title.trim().length > 0 && scene.prompt.trim().length >= 10 && Number(scene.duration) >= 4,
  );
  const storyboardCreditCost = useMemo(
    () => calculateCreditCost(jimengModel, scenes.map((scene) => scene.duration)),
    [jimengModel, scenes],
  );
  const activeCreditCost = isStoryboardReview ? storyboardCreditCost : estimatedCreditCost;
  const creditBalance = billing?.balance ?? auth?.user?.creditBalance ?? 0;
  const hasEnoughCredits = creditBalance >= activeCreditCost;
  const submissionPaused = Boolean(submissionControl?.paused && auth?.user?.role !== 'admin');
  const longModeEnabled = submissionControl?.longModeEnabled !== false;
  const longModeMessage = submissionControl?.longModeMessage || LONG_MODE_CLOSED_MESSAGE;
  const activeProject = useMemo(
    () => projects.find((project) => project.id === activeRunId) || null,
    [activeRunId, projects],
  );
  const activeFailureReason = activeProject?.scenes?.find(
    (scene) => scene.status === 'failed' && scene.error,
  )?.error;
  const singleProjects = useMemo(
    () => projects.filter((project) => getProjectCreationMode(project) === 'single'),
    [projects],
  );
  const longProjects = useMemo(
    () => projects.filter((project) => getProjectCreationMode(project) === 'long'),
    [projects],
  );

  useEffect(() => {
    if (!previewScene) return undefined;

    const handleKeyDown = (event) => {
      if (event.key === 'Escape') setPreviewScene(null);
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [previewScene]);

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
    setHistoryLoading(true);
    setHistoryError('');

    apiRequest('/agent/runs?limit=100', { authToken: auth?.token })
      .then((runs) => {
        if (!isMounted) return;
        const nextProjects = Array.isArray(runs) ? runs : [];
        setProjects(nextProjects);
        const resumableRun = nextProjects.find((run) => activeRunStatuses.has(run.status));
        if (resumableRun) restoreRunRef.current?.(resumableRun);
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

  useEffect(() => {
    if (workspaceMode !== 'long') return;
    if (Math.ceil(duration / segmentDuration) > 40) {
      setSegmentDuration(15);
    }
  }, [duration, segmentDuration, workspaceMode]);

  useEffect(() => {
    if (longModeEnabled || workspaceMode !== 'long' || runStatus !== 'idle') return;
    setWorkspaceMode('single');
    setDuration(5);
    setSegmentDuration(5);
    scenesRef.current = [];
    setScenes([]);
    setApiError(longModeMessage);
  }, [longModeEnabled, longModeMessage, runStatus, workspaceMode]);

  useEffect(() => {
    if (runStatus !== 'idle') return;

    if (workspaceMode === 'single') {
      scenesRef.current = [];
      setScenes([]);
      return;
    }

    const draftScenes = idea.trim()
      ? createScenes(duration, idea, style, segmentDuration)
      : [];
    scenesRef.current = draftScenes;
    setScenes(draftScenes);
  }, [duration, idea, style, segmentDuration, runStatus, workspaceMode]);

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
    let syncedScenes = latestRun.scenes.length > 0
      ? latestRun.scenes.map((scene) => ({
          ...scene,
          status: scene.status === 'completed'
            ? 'done'
            : scene.status === 'generating'
              ? 'active'
              : scene.status === 'failed'
                ? 'failed'
                : 'queued',
        }))
      : [];

    if (latestRun.status === 'awaiting_confirmation' && latestRun.candidates?.length > 0) {
      const firstCandidate = latestRun.candidates[0];
      setCandidates(latestRun.candidates);
      setSelectedCandidateId(firstCandidate.id);
      syncedScenes = firstCandidate.scenes.map((scene) => ({ ...scene, status: 'locked', progress: 0 }));
    }

    scenesRef.current = syncedScenes;
    setScenes(syncedScenes);
    setProgress(latestRun.progress ?? 0);
    setRunStatus(latestRun.status);
    setStageIndex(agentStageIndexes[latestRun.stage] ?? 0);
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

    return ['awaiting_confirmation', 'completed', 'failed'].includes(latestRun.status);
  }

  async function pollAgentRun(runId) {
    try {
      const latestRun = await apiRequest(`/agent/runs/${encodeURIComponent(runId)}`, {
        authToken: auth?.token,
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

      timers.current = [setTimeout(() => pollAgentRun(runId), AGENT_POLL_INTERVAL)];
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

      const projectMode = getProjectCreationMode(project);
      clearTaskTimers();
      images.forEach((image) => {
        URL.revokeObjectURL(image.url);
        imageUrls.current.delete(image.url);
      });
      restoredImages.forEach((image) => imageUrls.current.add(image.url));
      submissionAttemptRef.current = { signature: '', key: '' };
      scenesRef.current = [];

      setWorkspaceMode(projectMode);
      setIdea(project.idea || '');
      setDuration(project.duration || (projectMode === 'single' ? 5 : 180));
      setSegmentDuration(project.segmentDuration || (projectMode === 'single' ? project.duration || 5 : 15));
      setStyle(project.style || '电影感');
      setRatio(project.ratio || '16:9');
      setJimengModel(project.jimengModel || 'seedance2.0fast');
      setImages(restoredImages);
      setScenes([]);
      setCandidates([]);
      setSelectedCandidateId('');
      setActiveRunId('');
      setIsGenerating(false);
      setIsConfirming(false);
      setStageIndex(0);
      setProgress(0);
      setFinalVideoUrl('');
      setPreviewScene(null);
      setRunStatus('idle');
      setQueueInfo(null);
      setOfficialQueueInfo(null);
      setUpstreamOfficialQueueInfo(null);
      setApiStatus(`已从历史任务恢复为${projectMode === 'single' ? '单片' : '长片'}可编辑草稿`);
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
    const projectMode = getProjectCreationMode(project);
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    images.forEach((image) => {
      URL.revokeObjectURL(image.url);
      imageUrls.current.delete(image.url);
    });
    setImages([]);
    setWorkspaceMode(projectMode);
    setIdea(project.idea || '');
    setDuration(project.duration || (projectMode === 'single' ? 5 : 180));
    setSegmentDuration(project.segmentDuration || (projectMode === 'single' ? project.duration || 5 : 15));
    setStyle(project.style || '电影感');
    setRatio(project.ratio || '16:9');
    setJimengModel(project.jimengModel || 'seedance2.0fast');
    setCandidates([]);
    setSelectedCandidateId('');
    setActiveRunId(project.id);
    setApiError('');
    setFinalVideoUrl('');
    setPreviewScene(null);

    const finished = syncAgentRun(project);
    const shouldPoll = activeRunStatuses.has(project.status);
    setIsGenerating(shouldPoll);
    if (shouldPoll && !finished) {
      timers.current = [setTimeout(() => pollAgentRun(project.id), 400)];
    }
  }

  restoreRunRef.current = openProject;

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

  async function handleSubmit({ regenerate = false } = {}) {
    if ((!regenerate && runLocked) || isGenerating || isConfirming || !idea.trim()) return;
    if (!isSingleMode && !longModeEnabled) {
      setApiError(longModeMessage);
      return;
    }
    if (submissionPaused) {
      setApiError(submissionControl?.message || SUBMISSION_PAUSED_MESSAGE);
      return;
    }
    if (isSingleMode && !hasEnoughCredits) {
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

    const placeholderScenes = isSingleMode
      ? [{
          id: `pending-${Date.now()}-scene-1`,
          number: '01',
          time: `0:00 - ${formatTime(duration)}`,
          title: '单片视频',
          prompt: idea.trim(),
          duration,
          status: 'queued',
          progress: 0,
        }]
      : createScenes(
          duration,
          idea,
          style,
          segmentDuration,
          `pending-${Date.now()}`,
        ).map((scene) => ({
          ...scene,
          status: 'queued',
          progress: 0,
        }));

    scenesRef.current = placeholderScenes;
    setScenes(placeholderScenes);
    setIsGenerating(true);
    setStageIndex(0);
    setProgress(6);
    setRunStatus('queued');
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiError('');
    setFinalVideoUrl('');
    setCandidates([]);
    setSelectedCandidateId('');

    try {
      const uploadedImages = await Promise.all(images.map(async (image) => {
        if (image.uploadId) return image;
        const formData = new FormData();
        formData.append('image', image.file, image.name);
        const uploaded = await apiRequest('/agent/uploads', {
          method: 'POST',
          authToken: auth?.token,
          body: formData,
        });
        return { ...image, uploadId: uploaded.id };
      }));
      setImages(uploadedImages);

      const submissionSignature = JSON.stringify({
        creationMode: workspaceMode,
        idea: idea.trim(),
        duration,
        segmentDuration,
        style,
        ratio,
        jimengModel,
        imageIds: uploadedImages.map((image) => image.uploadId),
        imageRoles: uploadedImages.map((image) => image.roleName.trim()),
      });
      if (regenerate || submissionAttemptRef.current.signature !== submissionSignature) {
        submissionAttemptRef.current = {
          signature: submissionSignature,
          key: globalThis.crypto?.randomUUID?.() || `agent-${Date.now()}-${Math.random()}`,
        };
      }

      const agentRun = await apiRequest('/agent/runs', {
        method: 'POST',
        authToken: auth?.token,
        headers: { 'Idempotency-Key': submissionAttemptRef.current.key },
        body: JSON.stringify({
          creationMode: workspaceMode,
          idea,
          duration,
          segmentDuration: isSingleMode ? duration : segmentDuration,
          style,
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
      if (isSingleMode) {
        try {
          await refreshBilling();
        } catch (billingRefreshError) {
          setBillingError(billingRefreshError.message);
        }
      }
      timers.current = [setTimeout(() => pollAgentRun(agentRun.id), 400)];
    } catch (error) {
      clearTaskTimers();
      setApiError(error.message);
      if (error.message === SUBMISSION_PAUSED_MESSAGE) {
        setSubmissionControl({ paused: true, message: error.message, updatedAt: Date.now() / 1000 });
      }
      setRunStatus('failed');
      setIsGenerating(false);
      setScenes(placeholderScenes.map((scene) => ({ ...scene, status: 'failed', error: error.message })));
    }
  }

  function handleRegenerateStoryboard() {
    handleSubmit({ regenerate: true });
  }

  function updateDraftScene(index, field, value) {
    const nextValue = field === 'duration' ? Number(value) : value;
    const nextScenes = scenesRef.current.map((scene, sceneIndex) => (
      sceneIndex === index ? { ...scene, [field]: nextValue } : scene
    ));

    scenesRef.current = nextScenes;
    setScenes(nextScenes);
    setCandidates((currentCandidates) => currentCandidates.map((candidate) => (
      candidate.id === selectedCandidateId
        ? { ...candidate, scenes: nextScenes }
        : candidate
    )));
  }

  async function handleConfirmStoryboard() {
    if (!activeRunId || !selectedCandidateId || isConfirming || !storyboardDurationValid) return;
    if (!longModeEnabled) {
      setApiError(longModeMessage);
      return;
    }
    if (submissionPaused) {
      setApiError(submissionControl?.message || SUBMISSION_PAUSED_MESSAGE);
      return;
    }
    if (!hasEnoughCredits) {
      setApiError(`积分不足，本次预计需要 ${storyboardCreditCost} 积分，当前余额 ${creditBalance} 积分。`);
      return;
    }
    setIsConfirming(true);
    setIsGenerating(true);
    setApiError('');

    try {
      const confirmedRun = await apiRequest(
        `/agent/runs/${encodeURIComponent(activeRunId)}/confirm`,
        {
          method: 'POST',
          authToken: auth?.token,
          body: JSON.stringify({
            candidateId: selectedCandidateId,
            scenes: scenes.map((scene) => ({
              title: scene.title,
              prompt: scene.prompt,
              duration: scene.duration,
            })),
          }),
        },
      );
      syncAgentRun(confirmedRun);
      timers.current = [setTimeout(() => pollAgentRun(confirmedRun.id), 400)];
      refreshBilling().catch((billingRefreshError) => {
        setBillingError(billingRefreshError.message);
      });
    } catch (error) {
      setApiError(error.message);
      if (error.message === SUBMISSION_PAUSED_MESSAGE) {
        setSubmissionControl({ paused: true, message: error.message, updatedAt: Date.now() / 1000 });
      }
      setRunStatus('awaiting_confirmation');
      setIsGenerating(false);
    } finally {
      setIsConfirming(false);
    }
  }

  function handleDownloadStoryboard() {
    if (scenes.length === 0) return;
    const content = scenes.map((scene) => (
      `${scene.number}  ${scene.time}\n${scene.title}\n${scene.prompt}`
    )).join('\n\n');
    const downloadUrl = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
    const link = document.createElement('a');
    link.href = downloadUrl;
    link.download = `storyboard-${activeRunId || 'draft'}.txt`;
    link.click();
    URL.revokeObjectURL(downloadUrl);
  }

  function resetWorkspace(modeOverride) {
    const nextMode = ['single', 'long'].includes(modeOverride) ? modeOverride : workspaceMode;
    restoreDraftRequestRef.current += 1;
    setRestoringProjectId('');
    clearTaskTimers();
    submissionAttemptRef.current = { signature: '', key: '' };
    images.forEach((image) => {
      URL.revokeObjectURL(image.url);
      imageUrls.current.delete(image.url);
    });
    scenesRef.current = [];
    setWorkspaceMode(nextMode);
    setIdea('');
    setDuration(nextMode === 'single' ? 5 : 180);
    setSegmentDuration(nextMode === 'single' ? 5 : 15);
    setStyle('电影感');
    setRatio('16:9');
    setJimengModel('seedance2.0fast');
    setImages([]);
    setScenes([]);
    setCandidates([]);
    setSelectedCandidateId('');
    setActiveRunId('');
    setIsGenerating(false);
    setIsConfirming(false);
    setStageIndex(0);
    setProgress(0);
    setApiError('');
    setFinalVideoUrl('');
    setPreviewScene(null);
    setRunStatus('idle');
    setQueueInfo(null);
    setOfficialQueueInfo(null);
    setUpstreamOfficialQueueInfo(null);
    setApiStatus('创作服务已连接');
  }

  function switchWorkspaceMode(nextMode) {
    if (nextMode === workspaceMode) return;
    if (nextMode === 'long' && !longModeEnabled) {
      setApiError(longModeMessage);
      return;
    }
    resetWorkspace(nextMode);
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
        </div>
        <WorkspaceModeSwitch
          longModeEnabled={longModeEnabled}
          longModeMessage={longModeMessage}
          mode={workspaceMode}
          onChange={switchWorkspaceMode}
        />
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
              if (notification.type === 'long_mode_closed') {
                setSubmissionControl((current) => ({
                  ...current,
                  longModeEnabled: false,
                  longModeMessage: notification.message || LONG_MODE_CLOSED_MESSAGE,
                  longModeUpdatedAt: notification.createdAt,
                }));
                if (workspaceMode === 'long') {
                  setApiError(notification.message || LONG_MODE_CLOSED_MESSAGE);
                }
              }
            }}
          />
          {auth?.user ? (
            <div className="session-chip">
              <User size={15} />
              <span>{auth.user.name}</span>
            </div>
          ) : null}
          <button className="credit-header-button" title="积分中心" type="button" onClick={onShowCredits}>
            <Coins size={16} />
            <span>积分</span>
            <strong>{formatNumber(creditBalance, '0')}</strong>
          </button>
          <button className="icon-text-button" title="团队官网" onClick={onShowIntro}>
            <Sparkles size={16} />
            团队官网
          </button>
          {auth?.user?.role === 'admin' ? (
            <button className="icon-text-button" title="管理后台" onClick={onShowAdmin}>
              <Shield size={16} />
              管理后台
            </button>
          ) : null}
          <button className="icon-button" title="新建项目" onClick={resetWorkspace}>
            <Plus size={18} />
          </button>
          <button className="icon-button" title="退出登录" onClick={onLogout}>
            <LogOut size={18} />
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

      {!longModeEnabled ? (
        <div className="workspace-submission-pause long-mode-closed" role="status">
          <Lock size={18} />
          <div>
            <strong>长片创作台暂时关闭</strong>
            <span>{longModeMessage}</span>
          </div>
        </div>
      ) : null}

      {isSingleMode ? (
        <main className="single-workspace">
          <section className="single-clip-stage">
            <div className="single-clip-title">
              <span><Sparkles size={14} /> 单片创作台</span>
              <h1>你好，想创作什么？</h1>
            </div>

            <div className="single-composer">
              <div className="single-composer-main">
                <label className="single-reference-button" title="添加参考图">
                  <input type="file" accept={REFERENCE_IMAGE_ACCEPT} multiple onChange={handleImageUpload} disabled={runLocked} />
                  <ImagePlus size={20} />
                  <span>参考图</span>
                </label>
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
                    onChange={(nextDuration) => {
                      setDuration(nextDuration);
                      setSegmentDuration(nextDuration);
                    }}
                    disabled={runLocked}
                    creditCost={calculateCreditCost(jimengModel, [duration])}
                  />
                </div>

                <div className="single-submit-zone">
                  <button className="single-credit-button" onClick={onShowCredits} title="打开积分中心" type="button">
                    <Coins size={14} />
                    <span>{estimatedCreditCost} / {formatNumber(creditBalance, '0')}</span>
                  </button>
                  <button
                    aria-label="生成单片视频"
                    className="single-submit-button"
                    onClick={handleSubmit}
                    disabled={!idea.trim() || runLocked || !hasEnoughCredits || submissionPaused}
                    title={submissionPaused ? '任务提交功能暂时关闭' : hasEnoughCredits ? '生成单片视频' : '积分不足'}
                    type="button"
                  >
                    {isGenerating ? <Loader2 className="spin" size={20} /> : <ArrowUp size={20} />}
                  </button>
                </div>
              </div>
            </div>

            {apiError ? (
              <div className="api-error single-api-message" role="alert">
                <AlertTriangle size={15} />
                <span>{apiError}</span>
              </div>
            ) : null}
          </section>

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
                <div className="single-result-preview">
                  {finalVideoUrl ? (
                    <video src={finalVideoUrl} controls playsInline />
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
                  <div className="progress-track">
                    <span style={{ width: `${progress}%` }} />
                  </div>
                  <LiveQueueStatus queue={queueInfo} />
                  <LiveQueueStatus queue={officialQueueInfo} />
                  <LiveQueueStatus queue={upstreamOfficialQueueInfo} />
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
                  {finalVideoUrl ? (
                    <button className="single-download-button" onClick={() => window.open(finalVideoUrl, '_blank')} type="button">
                      <Download size={16} />
                      下载 MP4
                    </button>
                  ) : null}
                </div>
              </div>
            </section>
          ) : null}

          {singleProjects.length > 0 ? (
            <section className="single-history-panel">
              <div className="single-section-heading">
                <div>
                  <span>历史</span>
                  <strong>最近的单片任务</strong>
                </div>
              </div>
              <div className="single-history-list">
                {singleProjects.slice(0, 8).map((project) => (
                  <div
                    className={`single-history-item ${activeRunId === project.id ? 'active' : ''}`}
                    key={project.id}
                  >
                    <button
                      className="single-history-open-button"
                      onClick={() => openProject(project)}
                      type="button"
                    >
                      <Film size={17} />
                      <span>
                        <strong>{project.idea || '未命名单片'}</strong>
                        <small>{formatProjectTime(project.createdAt)} / {formatProjectDuration(project.duration)}</small>
                      </span>
                      <em>{runStatusLabels[project.status] || project.status}</em>
                      <ChevronRight size={15} />
                    </button>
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
                ))}
              </div>
            </section>
          ) : null}
        </main>
      ) : (
        <>
      <main className="workspace-grid">
        <aside className="history-rail">
          <div className="rail-section">
            <p className="rail-label">项目</p>
            <button className="rail-primary" onClick={resetWorkspace}>
              <WandSparkles size={16} />
              新创作
            </button>
          </div>

          <div className="rail-section">
            <p className="rail-label">历史</p>
            <div className="project-list">
              {historyLoading ? <p className="project-list-state">正在读取任务...</p> : null}
              {!historyLoading && historyError ? (
                <p className="project-list-state error">{historyError}</p>
              ) : null}
              {!historyLoading && !historyError && longProjects.length === 0 ? (
                <p className="project-list-state">暂无历史任务</p>
              ) : null}
              {longProjects.map((project) => (
                <div
                  className="project-history-row"
                  key={project.id}
                >
                  <button
                    className={`project-item ${activeRunId === project.id ? 'active' : ''}`}
                    onClick={() => openProject(project)}
                    type="button"
                  >
                    <span>
                      <strong>{project.idea || '未命名任务'}</strong>
                      <small>{formatProjectTime(project.createdAt)} / {formatProjectDuration(project.duration)}</small>
                    </span>
                    <em>{runStatusLabels[project.status] || project.status}</em>
                  </button>
                  <button
                    aria-label={`重新编辑${project.idea || '未命名任务'}`}
                    className="project-edit-button"
                    disabled={Boolean(restoringProjectId)}
                    onClick={() => restoreProjectForEditing(project)}
                    type="button"
                  >
                    {restoringProjectId === project.id
                      ? <Loader2 className="spin" size={13} />
                      : <PencilLine size={13} />}
                    <span>{restoringProjectId === project.id ? '恢复中' : '重新编辑'}</span>
                  </button>
                </div>
              ))}
            </div>
          </div>
        </aside>

        <section className="creation-panel">
          <div className="section-heading creation-heading">
            <div className="creation-title-block">
              <small>PROJECT / {activeRunId ? activeRunId.slice(-8).toUpperCase() : 'NEW'}</small>
              <h1>
                <Clapperboard size={20} />
                {activeRunId ? '任务详情' : '新建视频'}
              </h1>
            </div>
            <small className="service-status">
              <i />
              {apiStatus}
            </small>
          </div>

          <div className="creation-compose-grid">
            <section className="creation-brief-column" aria-label="创意简报">
              <div className="workspace-panel-label">
                <span>01</span>
                <strong>创意简报</strong>
              </div>

              <div className="idea-composer">
                <span>视频想法</span>
                <ReferenceMentionTextarea
                  aria-label="视频想法"
                  value={idea}
                  onChange={setIdea}
                  images={images}
                  placeholder="描述故事、画面氛围、人物和镜头语言..."
                  disabled={runLocked}
                />
              </div>

              <div className="upload-strip">
                <label className="upload-drop">
                  <input type="file" accept={REFERENCE_IMAGE_ACCEPT} multiple onChange={handleImageUpload} disabled={runLocked} />
                  <UploadCloud size={20} />
                  <span>添加参考图</span>
                </label>
                <div className="image-preview-row">
                  {images.length === 0 ? (
                    <div className="empty-image-slot">
                      <ImagePlus size={19} />
                      <span>人物 / 场景 / 风格</span>
                    </div>
                  ) : (
                    images.map((image) => (
                      <div className="reference-card" key={image.id}>
                        <div className="reference-thumb">
                          <img src={image.url} alt={image.name} />
                          <button
                            type="button"
                            className="reference-remove-button"
                            onClick={() => removeReferenceImage(image.id)}
                            disabled={runLocked}
                            title="移除参考图"
                          >
                            <Trash2 size={14} />
                          </button>
                        </div>
                        <label className="reference-role-field">
                          <span>名称</span>
                          <input
                            type="text"
                            value={image.roleName}
                            onChange={(event) => updateImageRole(image.id, event.target.value)}
                            placeholder="如：林夏 / 场景 A"
                            disabled={runLocked}
                            maxLength={24}
                          />
                        </label>
                      </div>
                    ))
                  )}
                </div>
              </div>
            </section>

            <section className="creation-settings-column" aria-label="镜头设置">
              <div className="workspace-panel-label">
                <span>02</span>
                <strong>镜头设置</strong>
              </div>

              <div className="control-group duration-control-group">
                <div className="control-head">
                  <Clock3 size={16} />
                  <span>目标时长</span>
                </div>
                <div className="duration-slider-control">
                  <div className="duration-slider-value">
                    <strong>{selectedDuration?.label}</strong>
                    <span>预计 {Math.ceil(duration / segmentDuration)} 段</span>
                  </div>
                  <input
                    aria-label="目标时长"
                    type="range"
                    min="0"
                    max={durationOptions.length - 1}
                    step="1"
                    value={selectedDurationIndex}
                    onChange={(event) => setDuration(durationOptions[Number(event.target.value)].value)}
                    disabled={runLocked}
                  />
                  <div className="duration-slider-labels">
                    {durationOptions.map((option) => (
                      <button
                        className={duration === option.value ? 'selected' : ''}
                        key={option.value}
                        onClick={() => setDuration(option.value)}
                        disabled={runLocked}
                        type="button"
                      >
                        {option.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>

              <div className="control-group segment-control-group">
                <div className="control-head">
                  <Scissors size={16} />
                  <span>单段时长</span>
                </div>
                <div className="segmented-control segment-duration-control">
                  {segmentDurationOptions.map((option) => {
                    const exceedsLimit = Math.ceil(duration / option) > 40;
                    return (
                      <button
                        className={segmentDuration === option ? 'selected' : ''}
                        key={option}
                        onClick={() => setSegmentDuration(option)}
                        disabled={runLocked || exceedsLimit}
                        title={exceedsLimit ? '该总时长最多支持 40 段，请选择更长的单段时长' : ''}
                      >
                        <strong>{option}秒</strong>
                        <small>{Math.ceil(duration / option)}段</small>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="control-split visual-control-grid">
                <div className="control-group">
                  <div className="control-head">
                    <GalleryVerticalEnd size={16} />
                    <span>视觉风格</span>
                  </div>
                  <div className="segmented-control wrap">
                    {styleOptions.map((option) => (
                      <button
                        className={style === option ? 'selected' : ''}
                        key={option}
                        onClick={() => setStyle(option)}
                        disabled={runLocked}
                      >
                        {option}
                      </button>
                    ))}
                  </div>
                </div>

                <div className="control-group">
                  <div className="control-head">
                    <Layers3 size={16} />
                    <span>画幅</span>
                  </div>
                  <div className="segmented-control wrap">
                    {ratioOptions.map((option) => (
                      <button
                        className={ratio === option ? 'selected' : ''}
                        key={option}
                        onClick={() => setRatio(option)}
                        disabled={runLocked}
                      >
                        {option}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            </section>
          </div>

          <div className="creation-billing-row">
            <CreditConsole
              activeCreditCost={activeCreditCost}
              balance={creditBalance}
              billingError={billingError}
              hasEnoughCredits={hasEnoughCredits}
              onOpenCredits={onShowCredits}
            />
          </div>

          <div className="control-group model-control-group">
            <div className="control-head">
              <Zap size={16} />
              <span>生成模型</span>
            </div>
            <div className="model-choice-grid">
              {jimengModelOptions.map((option) => (
                <button
                  className={jimengModel === option.value ? 'selected' : ''}
                  key={option.value}
                  onClick={() => setJimengModel(option.value)}
                  disabled={runLocked}
                  type="button"
                >
                  <span>
                    <strong>{option.label}</strong>
                    <em>{option.priceLabel}</em>
                  </span>
                  <small>当前时长预计 {calculateCreditCost(option.value, [duration])} 积分</small>
                </button>
              ))}
            </div>
          </div>

          <div className="creation-action-row">
            <div className="advanced-row">
              <div>
                <Lock size={15} />
                <span>角色一致性</span>
              </div>
              <div>
                <RefreshCw size={15} />
                <span>自动转场</span>
              </div>
              <div>
                <Bot size={15} />
                <span>智能分镜</span>
              </div>
            </div>

            <button className="submit-button" onClick={handleSubmit} disabled={!idea.trim() || runLocked || submissionPaused}>
              {isGenerating ? <Loader2 className="spin" size={18} /> : <WandSparkles size={18} />}
              {isGenerating
                ? activeRunActionLabels[runStatus] || '任务处理中'
                : runStatus === 'awaiting_confirmation' ? '请先确认分镜' : '生成分镜剧本'}
            </button>
          </div>
          {apiError ? (
            <div className="api-error">
              <AlertTriangle size={15} />
              <span>{apiError}</span>
            </div>
          ) : null}
          {runStatus === 'completed' && finalVideoUrl ? (
            <div className="api-success" aria-live="polite">
              <BadgeCheck size={16} />
              <span>即梦 CLI 已完成所有分镜，视频片段结果已返回。</span>
            </div>
          ) : null}
        </section>

        <section className="director-panel">
          <div className="preview-panel">
            <div className="section-heading">
              <span>
                <Play size={18} />
                成片预览
              </span>
              <small>{ratio} / {selectedDuration?.label} / {selectedJimengModel.shortLabel}</small>
            </div>
            <div className="video-preview">
              {finalVideoUrl ? (
                <video className="preview-image preview-video" src={finalVideoUrl} controls playsInline />
              ) : (
                <div className="preview-empty" aria-hidden="true">
                  <Film size={32} />
                </div>
              )}
              <div className="preview-caption">
                <strong>
                  {finalVideoUrl
                    ? '首段视频预览'
                    : runStatus === 'awaiting_confirmation'
                      ? '等待确认分镜'
                      : isGenerating ? '任务处理中' : '等待最新任务'}
                </strong>
                <span>{completeCount}/{scenes.length} 段完成</span>
              </div>
            </div>
            <div className="export-row">
              <button onClick={() => finalVideoUrl && window.open(finalVideoUrl, '_blank')} disabled={!finalVideoUrl}>
                <Download size={16} />
                下载 MP4
              </button>
              <button onClick={handleDownloadStoryboard} disabled={scenes.length === 0}>
                <Clapperboard size={16} />
                分镜脚本
              </button>
            </div>
          </div>

          <div className="progress-panel">
            <div className="section-heading">
              <span>
                <Bot size={18} />
                后台进度
              </span>
              <small>{progress}%</small>
            </div>
            <div className="progress-track">
              <span style={{ width: `${progress}%` }} />
            </div>
            <LiveQueueStatus queue={queueInfo} />
            <LiveQueueStatus queue={officialQueueInfo} />
            <LiveQueueStatus queue={upstreamOfficialQueueInfo} />
            <div className="stage-list">
              {agentStages.map((stage, index) => (
                <div
                  className={`stage-item ${index < stageIndex ? 'done' : ''} ${index === stageIndex ? 'active' : ''}`}
                  key={stage}
                >
                  <span>{index < stageIndex ? <Check size={12} /> : index + 1}</span>
                  <p>{stage}</p>
                </div>
              ))}
            </div>
          </div>
        </section>
      </main>

      {isStoryboardReview ? (
        <section className="storyboard-review-panel">
          <div className="section-heading">
            <span>
              <Workflow size={18} />
              分镜剧本
            </span>
            <small>查看生成结果，可逐段修改，也可以重新生成一版</small>
          </div>
          <div className="storyboard-plan-summary">
            <span>
              <strong>{candidates[0]?.title || '分镜剧本'}</strong>
              <small>{candidates[0]?.summary || '已生成一套可编辑分镜'}</small>
            </span>
            <em>{scenes.length} 段 / {storyboardTotalDuration} 秒 / {selectedJimengModel.label}</em>
          </div>
          <div className="storyboard-submit-row">
            <div>
              <strong>当前分镜总长 {storyboardTotalDuration} / {duration} 秒</strong>
              <span>
                {storyboardDurationValid
                  ? `确认提交将扣除 ${storyboardCreditCost} 积分，当前余额 ${creditBalance} 积分。`
                  : '请调整单段时长，让总时长与目标时长一致。'}
              </span>
            </div>
            <button
              className="secondary-link-button"
              onClick={handleRegenerateStoryboard}
              disabled={controlsLocked || !idea.trim() || submissionPaused}
              type="button"
            >
              {isGenerating ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
              重新生成分镜
            </button>
            <button
              className="primary-button"
              onClick={handleConfirmStoryboard}
              disabled={isConfirming || !storyboardDurationValid || !storyboardPromptsValid || !hasEnoughCredits || submissionPaused}
              type="button"
            >
              {isConfirming ? <Loader2 className="spin" size={18} /> : <Check size={18} />}
              {isConfirming ? '正在提交' : hasEnoughCredits ? '确认提交' : '积分不足'}
            </button>
          </div>
        </section>
      ) : null}

      <section className="timeline-panel">
        <div className="section-heading">
          <span>
            <Film size={18} />
            分镜时间线
          </span>
          <small>
            {isStoryboardReview
              ? '当前分镜可编辑，确认后将按顺序生成'
              : `每段最长 15 秒，共 ${scenes.length} 段`}
          </small>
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
        {runStatus === 'failed' && activeProject?.creditRefundedAt && Number(activeProject.creditRefund) > 0 ? (
          <div className="scene-refund-notice" role="status">
            <BadgeCheck size={15} />
            <span>生成未交付，已自动退回 <strong>{formatNumber(activeProject.creditRefund)} 积分</strong>，当前余额已更新。</span>
          </div>
        ) : null}
        <div className="scene-list">
          {scenes.length === 0 ? (
            <div className="scene-list-empty">
              <Film size={20} />
              <span>暂无分镜</span>
            </div>
          ) : null}
          {scenes.map((scene, index) => (
            <article className={`scene-card ${isStoryboardReview ? 'editable' : ''}`} key={scene.id}>
              <div className="scene-index">{scene.number}</div>
              <div className="scene-main">
                <div className="scene-title-row">
                  {isStoryboardReview ? (
                    <input
                      aria-label={`分镜 ${scene.number} 标题`}
                      className="scene-title-input"
                      value={scene.title}
                      onChange={(event) => updateDraftScene(index, 'title', event.target.value)}
                    />
                  ) : (
                    <strong>{scene.title}</strong>
                  )}
                  <StatusPill status={scene.status} />
                </div>
                {isStoryboardReview ? (
                  <ReferenceMentionTextarea
                    aria-label={`分镜 ${scene.number} 提示词`}
                    className="scene-prompt-editor"
                    value={scene.prompt}
                    onChange={(value) => updateDraftScene(index, 'prompt', value)}
                    images={images}
                  />
                ) : (
                  <p>{scene.prompt}</p>
                )}
                {scene.officialQueue && !['success', 'done', 'completed', 'failed', 'error'].includes(scene.officialQueue.status) ? (
                  <div className="scene-official-queue">
                    <Workflow size={13} />
                    <span>
                      即梦官方：{scene.officialQueue.position && scene.officialQueue.total
                        ? `${formatQueueNumber(scene.officialQueue.position)}/${formatQueueNumber(scene.officialQueue.total)}`
                        : Number.isInteger(scene.officialQueue.tasksAhead)
                          ? `前方 ${formatQueueNumber(scene.officialQueue.tasksAhead)} 个任务`
                          : '正在查询排队详情'}
                    </span>
                    {Number.isFinite(scene.officialQueue.estimatedWaitSeconds) ? (
                      <em>预计 {formatQueueEta(scene.officialQueue.estimatedWaitSeconds)}</em>
                    ) : null}
                  </div>
                ) : null}
                {scene.error ? (
                  <small className="scene-error">
                    {formatGenerationError(
                      scene.error,
                      runStatus === 'failed' && Boolean(activeProject?.creditRefundedAt),
                    )}
                  </small>
                ) : null}
                <div className="mini-progress">
                  <span style={{ width: `${scene.progress}%` }} />
                </div>
                {scene.videoUrl ? (
                  <div className="scene-result-actions">
                    <button
                      className="scene-result-link"
                      onClick={() => setPreviewScene({ ...scene, videoUrl: scene.videoUrl })}
                      type="button"
                    >
                      <Play size={13} />
                      单独预览
                    </button>
                    <a
                      className="scene-result-link download"
                      download={getSceneDownloadName(activeRunId, scene)}
                      href={getVideoDownloadUrl(scene.videoUrl)}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <Download size={13} />
                      下载此分镜
                    </a>
                  </div>
                ) : null}
              </div>
              <div className="scene-time">
                {isStoryboardReview ? (
                  <label className="scene-duration-edit">
                    <span>时长</span>
                    <input
                      aria-label={`分镜 ${scene.number} 时长`}
                      min="4"
                      max="15"
                      type="number"
                      value={scene.duration}
                      onChange={(event) => updateDraftScene(index, 'duration', event.target.value)}
                    />
                    <em>秒</em>
                  </label>
                ) : (
                  scene.time
                )}
              </div>
            </article>
          ))}
        </div>
      </section>
        </>
      )}
      {previewScene ? (
        <div
          className="scene-preview-backdrop"
          onMouseDown={(event) => {
            if (event.currentTarget === event.target) setPreviewScene(null);
          }}
          role="presentation"
        >
          <section
            aria-labelledby="scene-preview-title"
            aria-modal="true"
            className="scene-preview-dialog"
            role="dialog"
          >
            <header>
              <div>
                <span>分镜 {previewScene.number}</span>
                <strong id="scene-preview-title">{previewScene.title || '视频片段'}</strong>
              </div>
              <button aria-label="关闭分镜预览" onClick={() => setPreviewScene(null)} type="button">
                <X size={18} />
              </button>
            </header>
            <video
              aria-label={`分镜 ${previewScene.number}：${previewScene.title || '视频片段'}`}
              autoPlay
              controls
              playsInline
              src={previewScene.videoUrl}
            />
            <footer>
              <span>{previewScene.time || `${previewScene.duration || 0} 秒`}</span>
              <div>
                <a href={previewScene.videoUrl} target="_blank" rel="noreferrer">
                  <Play size={15} />
                  新窗口查看
                </a>
                <a
                  className="primary"
                  download={getSceneDownloadName(activeRunId, previewScene)}
                  href={getVideoDownloadUrl(previewScene.videoUrl)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <Download size={15} />
                  下载此分镜
                </a>
              </div>
            </footer>
          </section>
        </div>
      ) : null}
    </div>
  );
}

export default function App() {
  const [page, setPage] = useState(() => getPageFromHash());
  const [auth, setAuth] = useState(() => readStoredAuth());

  useEffect(() => {
    const handleHashChange = () => {
      setPage(getPageFromHash());
      if (window.location.hash.startsWith('#/')) {
        window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
      }
    };

    window.addEventListener('hashchange', handleHashChange);
    if (!window.location.hash) window.history.replaceState(null, '', HOME_ROUTE);

    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  useEffect(() => {
    let isMounted = true;
    const storedAuth = readStoredAuth();
    const authToken = storedAuth?.token;
    if (!authToken) {
      clearStoredAuth();
      return undefined;
    }

    apiRequest('/auth/refresh', { method: 'POST', authToken })
      .then((nextAuth) => {
        if (!isMounted) return;
        setAuth(nextAuth);
        writeStoredAuth(nextAuth);
      })
      .catch(() => {
        if (!isMounted) return;
        setAuth(null);
        clearStoredAuth();
        if (getPageFromHash() !== 'home') goTo(LOGIN_ROUTE);
      });

    return () => {
      isMounted = false;
    };
  }, []);

  function enterWorkspace() {
    goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE);
  }

  function showIntroAgain() {
    goTo(HOME_ROUTE);
  }

  function handleAuthSuccess(nextAuth) {
    setAuth(nextAuth);
    writeStoredAuth(nextAuth);
    goTo(nextAuth.user.role === 'admin' ? ADMIN_ROUTE : CREATE_ROUTE);
  }

  function handleLogout() {
    setAuth(null);
    clearStoredAuth();
    goTo(HOME_ROUTE);
  }

  if (page === 'login') {
    return (
      <AuthPage
        key="login"
        mode="login"
        onAuthSuccess={handleAuthSuccess}
        onSwitchMode={() => goTo(REGISTER_ROUTE)}
        onShowHome={showIntroAgain}
      />
    );
  }

  if (page === 'register') {
    return (
      <AuthPage
        key="register"
        mode="register"
        onAuthSuccess={handleAuthSuccess}
        onSwitchMode={() => goTo(LOGIN_ROUTE)}
        onShowHome={showIntroAgain}
      />
    );
  }

  if (page === 'credits') {
    if (!auth?.user) {
      return (
        <AuthPage
          key="credits-login"
          mode="login"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(REGISTER_ROUTE)}
          onShowHome={showIntroAgain}
        />
      );
    }

    return (
      <CreditsPage
        auth={auth}
        onShowAdmin={() => goTo(ADMIN_ROUTE)}
        onShowCreate={() => goTo(CREATE_ROUTE)}
        onShowIntro={showIntroAgain}
        onLogout={handleLogout}
      />
    );
  }

  if (page === 'admin') {
    return (
      <AdminPage
        auth={auth}
        onShowIntro={showIntroAgain}
        onShowCreate={() => goTo(auth?.user ? CREATE_ROUTE : LOGIN_ROUTE)}
        onLogout={handleLogout}
      />
    );
  }

  if (page === 'create') {
    if (!auth?.user) {
      return (
        <AuthPage
          key="create-login"
          mode="login"
          onAuthSuccess={handleAuthSuccess}
          onSwitchMode={() => goTo(REGISTER_ROUTE)}
          onShowHome={showIntroAgain}
        />
      );
    }

    return (
      <Workspace
        auth={auth}
        onShowIntro={showIntroAgain}
        onShowAdmin={() => goTo(ADMIN_ROUTE)}
        onShowCredits={() => goTo(CREDITS_ROUTE)}
        onLogout={handleLogout}
      />
    );
  }

  return <HomePage onStart={enterWorkspace} />;
}
