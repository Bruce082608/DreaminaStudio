import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  Bot,
  ChevronRight,
  Clapperboard,
  Clock3,
  Coins,
  CreditCard,
  FileText,
  Loader2,
  Lock,
  LogOut,
  Menu,
  Megaphone,
  Play,
  RefreshCw,
  Route,
  Search,
  Settings2,
  Shield,
  ShieldCheck,
  TrendingUp,
  UserPlus,
  Users,
  WandSparkles,
  Workflow,
  X,
} from 'lucide-react';
import { getTaskTypeOption, jimengCliDocs, jimengModelOptions, modelDisplayName, taskMediaKind } from '../config/creation';
import useAdminTasks from '../hooks/useAdminTasks';
import { formatNumber } from '../utils/formatters';
import { LOGIN_ROUTE, goTo } from '../config/routes';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { RECHARGE_CLOSED_MESSAGE, REGISTRATION_CLOSED_MESSAGE, activeRunStatuses, runStatusLabels } from '../utils/appConstants';
import { formatProjectDuration, formatQueueEta, formatQueueNumber, formatQueuePosition, formatTaskSubmitTime, isOfficialQueueInfo } from '../utils/queueFormat';
import { registerNativeBackHandler } from '../utils/nativeBridge';
import { isAdminRole, isSuperAdminRole, roleDisplayLabel } from '../utils/roles';
import AdminAppReleasePanel from '../components/AdminAppReleasePanel';
import AdminBillingPanel from '../components/AdminBillingPanel';
import AdminNotificationsPanel from '../components/AdminNotificationsPanel';
import AdminOperatingPanel from '../components/AdminOperatingPanel';
import AdminStudioAgentPanel from '../components/AdminStudioAgentPanel';
import AdminStudioGatewayPanel from '../components/AdminStudioGatewayPanel';
import AdminStudioAgentPromptPanel from '../components/AdminStudioAgentPromptPanel';
import AdminProvidersPanel from '../components/AdminProvidersPanel';
import AdminSubTabs, { AdminTabPanel } from '../components/AdminSubTabs';
import AdminUsersPanel from '../components/AdminUsersPanel';
import JimengAccountsPanel from '../components/JimengAccountsPanel';
import NotificationCenter from '../components/NotificationCenter';
import { currentSiteControl, SITE_CONTROL_EVENT } from '../utils/notificationFormat';
import ThemeToggle from '../components/ThemeToggle';
import BrandLogo from '../components/BrandLogo';
import useModelAvailability from '../hooks/useModelAvailability';
import '../styles/studio-surfaces.css';
import '../styles/admin.css';

const TASK_GROUP_MIN_SIZE = 3;

function taskSummary(run) {
  if (run.taskType === 'image_upscale') return run.imageNames?.[0] || '图片放大';
  return run.idea || run.transitionPrompts?.find(Boolean) || run.imageNames?.[0] || '（无提交内容）';
}

function taskLabel(run) {
  return getTaskTypeOption(run.taskType || 'text2video')?.label || run.taskType;
}

async function fetchAdminUsers(token, signal) {
  const list = await apiRequest('/admin/users', { authToken: token, signal, requestPolicy: { timeoutMs: 12000 } });
  if (!Array.isArray(list)) throw new Error('用户列表暂时不可用，请稍后同步数据。');
  return list;
}

function runStatusTone(status) {
  if (status === 'failed') return 'failed';
  if (status === 'completed') return 'done';
  if (status === 'cancelled') return 'cancelled';
  return 'active';
}

function AdminPage({ auth, onShowCreate, onLogout }) {
  const token = auth?.token;
  const isAdmin = isAdminRole(auth?.user?.role);
  const isSuperAdmin = isSuperAdminRole(auth?.user?.role);
  const [activeAdminView, setActiveAdminView] = useState('overview');
  const currentAdminView = !isSuperAdmin && activeAdminView === 'jimeng' ? 'overview' : activeAdminView;
  const [agentSection, setAgentSection] = useState('agent-jimeng');
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const menuTriggerRef = useRef(null);
  const sidebarRef = useRef(null);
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
  const [poolRefreshError, setPoolRefreshError] = useState('');
  const [agentForm, setAgentForm] = useState({
    jimengMode: 'cli',
    jimengApiUrl: '',
    jimengModel: 'seedance2.0fast',
    jimengRegion: 'cn',
  });
  const [agentMessage, setAgentMessage] = useState('');
  const [agentConfigError, setAgentConfigError] = useState('');
  const [isSavingAgentConfig, setIsSavingAgentConfig] = useState(false);
  const [adminBilling, setAdminBilling] = useState(null);
  const [creditTransactions, setCreditTransactions] = useState([]);
  const [codeExports, setCodeExports] = useState([]);
  const pendingExports = codeExports.filter(batch => !batch.downloaded).length;
  useEffect(() => {
    if (!pendingExports) return undefined;
    function warnBeforeLeaving(event) {
      event.preventDefault();
      event.returnValue = true;
    }
    window.addEventListener('beforeunload', warnBeforeLeaving);
    return () => window.removeEventListener('beforeunload', warnBeforeLeaving);
  }, [pendingExports]);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [moreFunding, setMoreFunding] = useState(false);
  const [ledgerError, setLedgerError] = useState('');
  const [billingActionKey, setBillingActionKey] = useState('');
  const [billingMessage, setBillingMessage] = useState('');
  const [billingError, setBillingError] = useState('');
  const [generationPricing, setGenerationPricing] = useState(null);
  const [pricingAction, setPricingAction] = useState('');
  const [pricingMessage, setPricingMessage] = useState('');
  const [pricingError, setPricingError] = useState('');
  const modelSettings = useModelAvailability(auth?.token, true);
  // Kept here: saving the notification settings remounts the panel, which must stay on its tab.
  const [billingSection, setBillingSection] = useState('billing-ledger');
  const modelToggleRef = useRef(false);
  const [modelAction, setModelAction] = useState('');
  const [modelMessage, setModelMessage] = useState('');
  const [modelError, setModelError] = useState('');
  const [userGrantMessage, setUserGrantMessage] = useState('');
  const [userGrantError, setUserGrantError] = useState('');
  const [userListError, setUserListError] = useState('');
  const [notificationConfig, setNotificationConfig] = useState(null);
  const [notificationConfigMessage, setNotificationConfigMessage] = useState('');
  const [notificationConfigError, setNotificationConfigError] = useState('');
  const [notificationConfigAction, setNotificationConfigAction] = useState('');
  const [notificationSendAction, setNotificationSendAction] = useState('');
  const [notificationSendMessage, setNotificationSendMessage] = useState('');
  const [notificationSendError, setNotificationSendError] = useState('');
  const [bannerListRevision, setBannerListRevision] = useState(0);
  const [operatingRevision, setOperatingRevision] = useState(0);
  const [stoppingRunId, setStoppingRunId] = useState('');
  const [submissionControl, setSubmissionControl] = useState(null);
  useEffect(() => {
    const sync = ({ detail }) => setSubmissionControl(current => currentSiteControl(current, detail));
    window.addEventListener(SITE_CONTROL_EVENT, sync);
    return () => window.removeEventListener(SITE_CONTROL_EVENT, sync);
  }, []);
  const [taskUserFilter, setTaskUserFilter] = useState('all');
  const [taskStatusFilter, setTaskStatusFilter] = useState('all');
  const [taskSearch, setTaskSearch] = useState('');
  const tasks = useAdminTasks({
    active: isSuperAdmin && currentAdminView === 'tasks', token: auth?.token,
    status: taskStatusFilter, user: taskUserFilter, search: taskSearch,
  });
  const agentRuns = tasks.runs;
  const [submissionControlAction, setSubmissionControlAction] = useState('');
  const [submissionControlMessage, setSubmissionControlMessage] = useState('');
  const [submissionControlError, setSubmissionControlError] = useState('');
  const [siteControlAction, setSiteControlAction] = useState('');
  const [siteControlMessage, setSiteControlMessage] = useState('');
  const [siteControlError, setSiteControlError] = useState('');
  const adminGrantAttemptRef = useRef({ signature: '', key: '' });
  const userGrantAttemptRef = useRef({ signature: '', key: '' });
  const notificationSendAttemptRef = useRef({ signature: '', key: '' });
  const loadedSectionsRef = useRef({ users: false, billing: false });

  // Back returns to 运营概览 first; only there does it leave the console.
  useEffect(() => registerNativeBackHandler(() => {
    if (activeAdminView === 'overview') return false;
    setActiveAdminView('overview');
    window.scrollTo({ top: 0, behavior: 'auto' });
    return true;
  }, { layer: 'page' }), [activeAdminView]);

  useEffect(() => {
    if (!mobileMenuOpen) return undefined;
    const previousOverflow = document.body.style.overflow;
    const menuTrigger = menuTriggerRef.current;
    document.body.style.overflow = 'hidden';
    sidebarRef.current?.querySelector('.admin-menu-close')?.focus();
    function handleMenuKeyDown(event) {
      if (event.key === 'Escape') setMobileMenuOpen(false);
      if (event.key !== 'Tab') return;
      const buttons = sidebarRef.current?.querySelectorAll('button:not(:disabled)');
      if (!buttons?.length) return;
      const first = buttons[0];
      const last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first.focus();
      }
    }
    function handleMenuResize() {
      if (window.innerWidth > 900) setMobileMenuOpen(false);
    }
    window.addEventListener('keydown', handleMenuKeyDown);
    window.addEventListener('resize', handleMenuResize);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleMenuKeyDown);
      window.removeEventListener('resize', handleMenuResize);
      menuTrigger?.focus();
    };
  }, [mobileMenuOpen]);

  const loadUsersSection = useCallback(async (force = false) => {
    if (!token || !isAdmin) return null;
    if (!force && loadedSectionsRef.current.users) return null;
    const nextUsers = await fetchAdminUsers(token);
    loadedSectionsRef.current.users = true;
    setUsers(nextUsers);
    setUserListError('');
    return nextUsers;
  }, [token, isAdmin]);

  const overviewVersion = useRef(0);
  const agentFormDirty = useRef(false);
  const [overviewWarning, setOverviewWarning] = useState('');
  const [statsWarning, setStatsWarning] = useState('');
  const [billingWarning, setBillingWarning] = useState('');
  const billingVersion = useRef(0);

  // A failure in one provider must not hide the rest of the dashboard.
  const readSections = useCallback(async (entries, current, signal) => {
    const failures = await Promise.all(entries.map(async ([label, path, accept]) => {
      try {
        const value = await apiRequest(path, { authToken: token, signal,
          requestPolicy: { requestLabel: label, timeoutMs: 12000 } });
        if (current()) accept(value);
        return '';
      } catch {
        return label;
      }
    }));
    const missing = failures.filter(Boolean);
    return missing.length ? `${missing.join('、')}未能更新，请点击「同步数据」重试。` : '';
  }, [token]);

  const loadOverview = useCallback(async (signal) => {
    const version = ++overviewVersion.current;
    const current = () => !signal?.aborted && version === overviewVersion.current;
    const fields = [
      ['统计数据', '/admin/stats', setStats],
      ['服务配置', '/admin/agent/config', (value) => {
        setAgentConfig(value);
        if (!agentFormDirty.current) setAgentForm({
          jimengMode: value.jimengMode, jimengApiUrl: value.jimengApiUrl || '',
          jimengModel: value.jimengModel, jimengRegion: value.jimengRegion,
        });
      }],
      ['任务状态', '/admin/agent/status', setAgentStatus],
      ['站点开关', '/admin/submission-control', value => setSubmissionControl(current => currentSiteControl(current, value))],
    ];
    if (isSuperAdmin) fields.push(['即梦账号', '/admin/jimeng/accounts', setJimengPool]);
    const warning = await readSections(fields, current, signal);
    if (current()) {
      setOverviewWarning(warning);
      setStatsWarning('');
    }
  }, [isSuperAdmin, readSections]);

  const loadBillingSection = useCallback(async (force = false) => {
    if (!auth?.token || !isAdmin || (!force && loadedSectionsRef.current.billing)) return;
    const version = ++billingVersion.current;
    const current = () => version === billingVersion.current;
    const warning = await readSections([
      ['通知配置', '/admin/notification-config', setNotificationConfig],
      ['积分余额', '/billing/me', setAdminBilling],
      ['积分流水', '/admin/credit-transactions?funding_only=true&limit=51', (items) => {
        setCreditTransactions(Array.isArray(items) ? items.slice(0, 50) : []);
        setMoreFunding(items?.length > 50);
        setLedgerError('');
      }],
      ['模型定价', '/admin/pricing', setGenerationPricing],
    ], current);
    if (current()) {
      loadedSectionsRef.current.billing = !warning;
      setBillingWarning(warning);
    }
  }, [auth?.token, isAdmin, readSections]);

  useEffect(() => {
    loadedSectionsRef.current = { users: false, billing: false };
    if (!isAdmin || !auth?.token) return undefined;
    const controller = new AbortController();
    loadOverview(controller.signal).finally(() => {
      if (!controller.signal.aborted) setIsLoading(false);
    });
    return () => {
      controller.abort();
      overviewVersion.current += 1;
      billingVersion.current += 1;
    };
  }, [auth?.token, isAdmin, loadOverview]);

  useEffect(() => {
    if (!isAdmin || !auth?.token) return undefined;
    let cancelled = false;
    const needsUsers = ['tasks', 'billing', 'notifications'].includes(currentAdminView);
    const needsBilling = currentAdminView === 'billing';
    if (!needsUsers && !needsBilling) return undefined;

    Promise.all([
      needsUsers ? loadUsersSection(currentAdminView === 'notifications') : Promise.resolve(null),
      needsBilling ? loadBillingSection(true) : Promise.resolve(null),
    ]).catch((requestError) => {
      if (!cancelled) setError(requestError.message);
    });

    return () => {
      cancelled = true;
    };
  }, [auth?.token, currentAdminView, isAdmin, loadBillingSection, loadUsersSection]);

  useEffect(() => {
    if (!isSuperAdmin || currentAdminView !== 'jimeng' || !auth?.token || jimengPoolAction) return undefined;
    let cancelled = false;
    let loading = false;

    async function refreshPoolSilently() {
      if (loading || document.visibilityState !== 'visible') return;
      loading = true;
      try {
        const nextPool = await apiRequest('/admin/jimeng/accounts', { authToken: auth.token, requestPolicy: { timeoutMs: 12000 } });
        if (!cancelled) {
          setJimengPool(nextPool);
          setPoolRefreshError('');
        }
      } catch (requestError) {
        if (!cancelled) setPoolRefreshError(`账号池未能同步，${requestError.message}`);
      } finally {
        loading = false;
      }
    }

    refreshPoolSilently();
    const timer = window.setInterval(refreshPoolSilently, 3000);
    document.addEventListener('visibilitychange', refreshPoolSilently);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshPoolSilently);
    };
  }, [auth?.token, currentAdminView, isSuperAdmin, jimengPoolAction]);

  useEffect(() => {
    if (!isAdmin || currentAdminView !== 'users' || !auth?.token || isLoading || billingActionKey) return undefined;
    const controller = new AbortController();
    let refreshing = false;

    async function refreshUsers() {
      if (refreshing || document.visibilityState !== 'visible') return;
      refreshing = true;
      try {
        const nextUsers = await fetchAdminUsers(auth.token, controller.signal);
        if (!controller.signal.aborted) {
          loadedSectionsRef.current.users = true;
          setUsers(nextUsers);
          setUserListError('');
        }
      } catch (requestError) {
        if (!controller.signal.aborted) setUserListError(requestError.message);
      } finally {
        refreshing = false;
      }
    }

    refreshUsers();
    const timer = window.setInterval(refreshUsers, 30000);
    document.addEventListener('visibilitychange', refreshUsers);
    return () => {
      controller.abort();
      window.clearInterval(timer);
      document.removeEventListener('visibilitychange', refreshUsers);
    };
  }, [auth?.token, billingActionKey, currentAdminView, isAdmin, isLoading]);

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
      '账号栏位已创建，请按需要选择官方授权、短剧 CLI 授权或旧版登录。',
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

  function handleJimengOfficialLogin(accountId, restart = false) {
    return runJimengPoolAction(
      `${accountId}:official-login`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}/official-login${restart ? '/restart' : ''}`, {
        method: 'POST',
        authToken: auth?.token,
      }),
      restart
        ? '官方授权流程已重新启动，请打开新的授权链接完成授权。'
        : '官方授权流程已启动，请打开授权链接完成授权。',
    );
  }

  function handleJimengNovelLogin(accountId, restart = false) {
    return runJimengPoolAction(
      `${accountId}:novel-login`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}/novel-login${restart ? '/restart' : ''}`, {
        method: 'POST',
        authToken: auth?.token,
      }),
      restart
        ? '短剧 CLI 授权已重新发起，请打开新的授权链接完成授权。'
        : '短剧 CLI 授权已发起，请打开授权链接完成授权。',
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

  function handleJimengAccountDelete(accountId) {
    return runJimengPoolAction(
      `${accountId}:delete`,
      () => apiRequest(`/admin/jimeng/accounts/${encodeURIComponent(accountId)}`, {
        method: 'DELETE',
        authToken: auth?.token,
      }),
      '账号已删除，保存的登录凭证已清除。',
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
      agentFormDirty.current = false;
      setAgentConfig(savedConfig);
      setAgentMessage('服务配置已保存');
      void loadOverview();
    } catch (requestError) {
      setAgentMessage('');
      setAgentConfigError(requestError.message);
    } finally {
      setIsSavingAgentConfig(false);
    }
  }

  function updateAgentForm(field, value) {
    agentFormDirty.current = true;
    setAgentMessage('');
    setAgentForm((current) => ({ ...current, [field]: value }));
  }

  function switchAdminView(view) {
    if (view === 'overview' && currentAdminView !== view) void loadOverview();
    setActiveAdminView(view);
    window.requestAnimationFrame(() => window.scrollTo({ top: 0, left: 0 }));
  }

  async function loadEarlierFunding() {
    if (loadingLedger || !moreFunding || !creditTransactions.length) return;
    const before = creditTransactions.at(-1).id;
    const version = billingVersion.current;
    setLoadingLedger(true);
    setLedgerError('');
    try {
      const older = await apiRequest(`/admin/credit-transactions?funding_only=true&limit=51&before=${encodeURIComponent(before)}`, {
        authToken: auth.token, requestPolicy: { timeoutMs: 12000, requestLabel: '读取流水' },
      });
      if (version !== billingVersion.current) return;
      setMoreFunding(older.length > 50);
      setCreditTransactions(current => current.at(-1)?.id !== before ? current : [...current, ...older.slice(0, 50)]);
    } catch (cause) {
      if (version === billingVersion.current) setLedgerError(cause.message);
    } finally {
      setLoadingLedger(false);
    }
  }

  async function handleReconciliation(runId, review) {
    if (!auth?.token || !runId || stoppingRunId) return;
    setStoppingRunId(runId);
    setError('');
    try {
      const action = review ? 'confirm-undelivered' : 'stop-reconciliation';
      const updatedRun = await apiRequest(`/admin/agent/runs/${encodeURIComponent(runId)}/${action}`, {
        method: 'POST',
        authToken: auth.token,
        body: review ? JSON.stringify(review) : undefined,
      });
      tasks.replace(updatedRun);
      try {
        const nextStatus = await apiRequest('/admin/agent/status', { authToken: auth.token });
        setAgentStatus(nextStatus);
      } catch {
        // Non-critical status summary refresh failure is ignored after state update.
      }
    } catch (requestError) {
      setError(requestError.message);
      if (review) tasks.refresh();
    } finally {
      setStoppingRunId('');
    }
  }

  async function refreshAdminData() {
    setIsLoading(true);
    setError('');
    setBannerListRevision((current) => current + 1);
    if (currentAdminView === 'operating') setOperatingRevision((current) => current + 1);

    try {
      const needsUsers = loadedSectionsRef.current.users || ['users', 'tasks', 'billing', 'notifications'].includes(currentAdminView);
      const needsBilling = loadedSectionsRef.current.billing || currentAdminView === 'billing';
      if (isSuperAdmin && currentAdminView === 'tasks') tasks.refresh();
      await Promise.all([
        loadOverview(),
        needsUsers ? loadUsersSection(true) : null,
        needsBilling ? loadBillingSection(true) : null,
        modelSettings.refresh().catch(() => {}),
      ]);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }

  async function handleModelToggle(model, enabled) {
    if (modelToggleRef.current) return;
    modelToggleRef.current = true;
    setModelAction(model);
    setModelMessage('');
    setModelError('');
    try {
      const saved = await apiRequest(`/admin/models/availability/${encodeURIComponent(model)}`, {
        method: 'PATCH', authToken: auth?.token, body: JSON.stringify({ enabled }),
      });
      modelSettings.mergeSaved(model, saved);
      setModelMessage(enabled ? '模型已重新上架，用户可提交新任务。' : '模型已下架，已创建的任务继续执行。');
    } catch (requestError) {
      setModelError(requestError.message);
    } finally {
      modelToggleRef.current = false;
      setModelAction('');
    }
  }

  async function handlePricingSave(payload) {
    setPricingAction('save');
    setPricingMessage('');
    setPricingError('');
    try {
      const saved = await apiRequest('/admin/pricing', {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify(payload),
      });
      setGenerationPricing(saved);
      setAdminBilling((current) => current ? { ...current, pricing: saved } : current);
      setPricingMessage('模型积分定价已保存并立即生效。');
      return saved;
    } catch (requestError) {
      setPricingError(requestError.message);
      return null;
    } finally {
      setPricingAction('');
    }
  }

  // A confirmed write remains successful even if a secondary dashboard read fails.
  async function updateStatsAfterWrite() {
    try {
      const latest = await apiRequest('/admin/stats', { authToken: auth.token, requestPolicy: { timeoutMs: 12000 } });
      setStats(latest);
      setStatsWarning('');
    } catch {
      setStatsWarning('操作已生效，概览统计暂未同步。请点击「同步数据」刷新，无需重复提交。');
    }
  }

  async function handleAdminSelfGrant({ amount, reason }) {
    if (billingActionKey) return null;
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
        requestPolicy: { timeoutMs: 15000, requestLabel: '增加积分' },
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
      setUsers((current) => current.map(user => user.id === auth.user.id
        ? { ...user, creditBalance: result.billing.balance } : user));
      setBillingMessage(`已给当前管理员增加 ${formatNumber(amount)} 积分。`);
      adminGrantAttemptRef.current = { signature: '', key: '' };
      void updateStatsAfterWrite();
      return result;
    } catch (requestError) {
      setBillingError(requestError.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleAdminUserGrant({ userId, amount, reason }) {
    if (billingActionKey) return null;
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
        requestPolicy: { timeoutMs: 15000, requestLabel: '增加积分' },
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
      setUserGrantMessage(`已给 ${result.user.email} 增加 ${formatNumber(amount)} 积分。`);
      userGrantAttemptRef.current = { signature: '', key: '' };
      void updateStatsAfterWrite();
      return result;
    } catch (requestError) {
      setUserGrantError(requestError.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleAdminUserRoleChange({ userId, role }) {
    if (billingActionKey) return null;
    setBillingActionKey(`user-role:${userId}`);
    setUserGrantMessage('');
    setUserGrantError('');

    try {
      const result = await apiRequest(`/admin/users/${encodeURIComponent(userId)}/role`, {
        method: 'PUT',
        authToken: auth?.token,
        body: JSON.stringify({ role }),
      });
      setUsers((current) => current.map((item) => (
        item.id === result.user.id ? result.user : item
      )));
      void updateStatsAfterWrite();
      setUserGrantMessage(
        role === 'admin'
          ? `已将 ${result.user.email} 设为管理员。`
          : `已取消 ${result.user.email} 的管理员权限。`,
      );
      return result;
    } catch (requestError) {
      setUserGrantError(requestError.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleRevokeUser(user) {
    if (billingActionKey) return null;
    setBillingActionKey(`revoke:${user.id}`);
    setUserGrantMessage('');
    setUserGrantError('');
    try {
      const result = await apiRequest(`/admin/users/${encodeURIComponent(user.id)}/revoke-sessions`, {
        method: 'POST', authToken: auth.token, requestPolicy: { timeoutMs: 15000, requestLabel: '退出设备' },
      });
      setUserGrantMessage(`已让 ${user.email} 的所有设备退出登录。`);
      return result;
    } catch (cause) {
      setUserGrantError(cause.message);
      return null;
    } finally {
      setBillingActionKey('');
    }
  }

  async function handleAdminNotificationSend(payload) {
    const signature = JSON.stringify(payload);
    if (notificationSendAttemptRef.current.signature !== signature) {
      notificationSendAttemptRef.current = {
        signature,
        key: globalThis.crypto?.randomUUID?.() || `admin-notification-${Date.now()}-${Math.random()}`,
      };
    }
    setNotificationSendAction('send');
    setNotificationSendMessage('');
    setNotificationSendError('');

    try {
      const result = await apiRequest('/admin/notifications', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({
          ...payload,
          idempotencyKey: notificationSendAttemptRef.current.key,
        }),
      });
      setNotificationSendMessage(`${payload.presentation === 'banner' ? '横幅' : '通知'}已发送给 ${result.notifiedUsers} 位用户。`);
      if (payload.presentation === 'banner') setBannerListRevision((current) => current + 1);
      notificationSendAttemptRef.current = { signature: '', key: '' };
      return result;
    } catch (requestError) {
      setNotificationSendError(requestError.message);
      return null;
    } finally {
      setNotificationSendAction('');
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
      setSubmissionControl(current => currentSiteControl(current, saved));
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
      setSubmissionControl(current => currentSiteControl(current, saved));
      if (isRegistration) {
        setSiteControlMessage(
          saved.registrationEnabled ? '已恢复新用户注册。' : '已停止新用户注册，现有用户登录不受影响。',
        );
      } else {
        setSiteControlMessage(
          saved.rechargeEnabled ? '已恢复用户充值。' : '已暂停售卖，已售出的兑换码仍可兑换。',
        );
      }
    } catch (requestError) {
      setSiteControlError(requestError.message);
    } finally {
      setSiteControlAction('');
    }
  }

  const usersById = useMemo(
    () => new Map(users.map((userItem) => [userItem.id, userItem])),
    [users],
  );
  const filteredAgentRuns = agentRuns.filter(run => (taskUserFilter === 'all' || run.userId === taskUserFilter)
    && (taskStatusFilter === 'all' || (taskStatusFilter === 'active' ? activeRunStatuses.has(run.status) : run.status === taskStatusFilter)));
  const recentRuns = (agentStatus?.recentRuns || []).slice(0, 6);

  if (!auth?.user || !isAdmin) {
    return (
      <main className="admin-shell">
        <div className="empty-admin-state">
          <Shield size={36} />
          <h1>需要管理员权限</h1>
          <p>请使用管理员账号登录后再进入后台管理页面。</p>
          <div className="admin-access-actions">
            <button className="primary-button" onClick={() => goTo(LOGIN_ROUTE)}>
              去登录
              <ArrowRight size={18} />
            </button>
            <ThemeToggle />
          </div>
        </div>
      </main>
    );
  }

  const jimengPoolSummary = jimengPool?.summary || {};
  const runningRunCount = agentStatus?.runningRuns ?? stats?.activeAgentRuns;
  const failedRunCount = agentStatus?.failedRuns ?? stats?.failedAgentRuns;
  const queueSize = agentStatus?.queueSize ?? stats?.queueSize;
  const mockMode = agentConfig?.jimengMode === 'mock';
  const jimengAvailable = Number(jimengPoolSummary.dispatchable ?? jimengPoolSummary.available ?? 0);
  const jimengTotal = Number(jimengPoolSummary.total ?? 0);

  const kpiCards = [
    {
      label: '注册用户',
      value: formatNumber(stats?.totalUsers, '-'),
      icon: Users,
      detail: `启用 ${formatNumber(stats?.activeUsers, '—')} · 7 日活跃 ${formatNumber(stats?.recentActiveUsers, '—')} · 7 日登录 ${formatNumber(stats?.recentLogins, '—')}`,
    },
    {
      label: '创作任务',
      value: formatNumber(stats?.agentRuns, '-'),
      icon: Bot,
      detail: `视频 ${formatNumber(stats?.videoAgentRuns, '—')} · 图片 ${formatNumber(stats?.imageAgentRuns, '—')} · 失败 ${formatNumber(stats?.failedAgentRuns, '—')}`,
    },
    {
      label: '已入账充值金额',
      value: stats ? `¥${formatNumber(stats.rechargeRevenueCny ?? 0)}` : '—',
      icon: CreditCard,
      detail: '按充值到账记录汇总',
    },
    {
      label: '用户积分余额',
      value: formatNumber(stats?.userCreditBalance, '—'),
      icon: Coins,
      detail: '全站用户可用积分合计',
    },
  ];

  const healthItems = [
    {
      label: '生成服务',
      value: !agentConfig ? '待同步' : agentConfig.jimengMode === 'mock' ? '本地测试' : agentConfig.jimengCliAvailable ? '已接入' : '不可用',
      detail: !agentConfig ? '暂未读取服务状态' : agentConfig.jimengMode === 'mock' ? '当前使用模拟生成结果'
        : agentConfig.jimengCliAvailable ? '即梦 CLI 已内置' : '请检查后端镜像中的即梦 CLI',
      tone: agentConfig ? (agentConfig.jimengMode === 'mock' ? 'warn' : agentConfig.jimengCliAvailable ? 'good' : 'bad') : 'idle',
      view: 'agent',
    },
    ...(isSuperAdmin ? [{
      label: '即梦账号',
      value: jimengPool?.summary ? `${jimengAvailable}/${jimengTotal} 可用` : '待同步',
      detail: !jimengPool?.summary ? '暂未读取账号状态' : mockMode ? '测试模式下模拟生成无需授权'
        : `普通并发 ${jimengPoolSummary.availableConcurrency ?? 0} · VIP / 图片执行中 ${jimengPoolSummary.parallelActive ?? 0}`,
      tone: jimengPool?.summary && !mockMode ? (jimengAvailable > 0 ? 'good' : 'bad') : 'idle',
      view: 'jimeng',
    }] : []),
    {
      label: '任务队列',
      value: queueSize == null ? '待同步' : `${queueSize} 排队`,
      detail: `${runningRunCount ?? '—'} 个运行中 · ${failedRunCount ?? '—'} 个失败`,
      tone: failedRunCount == null ? 'idle' : failedRunCount > 0 ? 'warn' : 'good',
      view: 'tasks',
    },
    {
      label: '任务提交',
      value: !submissionControl ? '待同步' : submissionControl.paused ? '已暂停' : '开放',
      detail: !submissionControl ? '暂未读取站点开关' : submissionControl.paused ? '普通用户暂时不能提交' : '普通用户可以正常提交',
      tone: submissionControl ? (submissionControl.paused ? 'warn' : 'good') : 'idle',
      view: 'tasks',
    },
    {
      label: '注册与充值',
      value: !submissionControl ? '待同步' : `${submissionControl.registrationEnabled === false ? '注册关闭' : '注册开放'} · ${submissionControl.rechargeEnabled === false ? '充值关闭' : '充值开放'}`,
      detail: '在系统配置中调整站点开关',
      tone: submissionControl
        ? (submissionControl.registrationEnabled === false || submissionControl.rechargeEnabled === false ? 'warn' : 'good')
        : 'idle',
      view: 'system',
    },
  ];

  const todoItems = [
    { id: 'tasks', status: 'active', icon: Loader2, label: '运行中任务', count: runningRunCount, tone: runningRunCount ? 'active' : '' },
    { id: 'tasks', status: 'failed', icon: AlertTriangle, label: '失败任务', count: failedRunCount, tone: failedRunCount ? 'bad' : '' },
    ...(isSuperAdmin ? [
      { id: 'jimeng', icon: Clapperboard, label: '不可调度账号', count: Number(jimengPoolSummary.offline ?? 0), tone: Number(jimengPoolSummary.offline ?? 0) ? 'bad' : '' },
    ] : []),
  ];

  const adminMenuItems = [
    { id: 'overview', label: '运营概览', icon: BarChart3, description: '平台运行状态、关键指标与待处理事项' },
    { id: 'tasks', label: '任务管理', icon: Workflow, description: '用户提交记录、生成进度与全站提交开关' },
    { id: 'users', label: '用户管理', icon: Users, description: '账号、角色、积分与登录状态' },
    { id: 'billing', label: '积分与充值', icon: CreditCard, description: '积分流水、充值套餐、兑换码与模型定价' },
    { id: 'operating', label: '营业分析', icon: TrendingUp, description: '充值收入、成本开销和每日及每月收支' },
    { id: 'notifications', label: '通知发送', icon: Megaphone, description: '向指定用户或全站发送站内通知' },
    { id: 'agent', label: '服务配置', icon: Bot, description: '即梦生成服务、AI 导演与第三方模型通道' },
    { id: 'jimeng', label: '即梦账号', icon: Clapperboard, description: '账号池、授权状态与调度并发' },
    { id: 'jimengDocs', label: 'CLI 文档', icon: FileText, description: '即梦官方 CLI 的命令、参数与示例' },
    { id: 'system', label: '系统配置', icon: Settings2, description: '注册与充值开关、Android 客户端版本发布及运行环境' },
  ];
  const adminMenuGroups = [
    { label: '运营', items: ['overview', 'tasks', 'users', 'billing', 'operating', 'notifications'] },
    { label: '服务', items: isSuperAdmin ? ['agent', 'jimeng', 'jimengDocs'] : ['agent', 'jimengDocs'] },
    { label: '系统', items: ['system'] },
  ];
  const adminMenuById = new Map(adminMenuItems.map((item) => [item.id, item]));
  const activeAdminMeta = adminMenuById.get(currentAdminView) || adminMenuItems[0];
  const pageDescription = currentAdminView === 'overview'
    ? `你好，${auth.user.name}（${roleDisplayLabel(auth.user.role)}）。这里是平台当前的运行情况。`
    : activeAdminMeta.description;
  const agentTabs = [
    { id: 'agent-jimeng', label: '即梦生成服务', icon: Clapperboard },
    ...(isSuperAdmin ? [
      { id: 'agent-director', label: 'AI 导演', icon: WandSparkles },
      { id: 'agent-providers', label: '第三方通道', icon: Route },
    ] : []),
  ];

  function openTasks(status = 'all') {
    tasks.first();
    setTaskSearch('');
    setTaskUserFilter('all');
    setTaskStatusFilter(status);
    switchAdminView('tasks');
  }

  return (
    <main className={`admin-shell admin-dashboard-shell${mobileMenuOpen ? ' admin-menu-open' : ''}`}>
      {mobileMenuOpen ? <button className="admin-menu-backdrop" type="button" tabIndex={-1} aria-label="关闭后台导航" onClick={() => setMobileMenuOpen(false)} /> : null}
      <aside className="admin-sidebar" id="admin-navigation" ref={sidebarRef} role={mobileMenuOpen ? 'dialog' : undefined} aria-modal={mobileMenuOpen || undefined} aria-label="管理员导航">
        <div className="admin-sidebar-brand">
          <button className="brand-mark brand-button" type="button" onClick={onShowCreate}>
            <BrandLogo />
            <span className="studio-brand-copy">
              <strong>梦之镜</strong>
              <small>管理控制台</small>
            </span>
          </button>
          <button className="admin-menu-close" type="button" aria-label="关闭后台导航" onClick={() => setMobileMenuOpen(false)}>
            <X size={18} />
          </button>
        </div>
        <nav className="admin-menu" aria-label="后台功能目录">
          {adminMenuGroups.map((group) => (
            <div className="admin-menu-group" key={group.label}>
              <p className="admin-menu-group-label">{group.label}</p>
              {group.items.map((id) => {
                const item = adminMenuById.get(id);
                const Icon = item.icon;
                const isActive = currentAdminView === item.id;
                return (
                  <button
                    className={isActive ? 'active' : ''}
                    key={item.id}
                    type="button"
                    aria-current={isActive ? 'page' : undefined}
                    title={item.description}
                    onClick={() => { switchAdminView(item.id); setMobileMenuOpen(false); }}
                  >
                    <Icon size={16} />
                    <span><strong>{item.label}</strong></span>
                  </button>
                );
              })}
            </div>
          ))}
        </nav>
        <div className="header-actions">
          <button className="icon-text-button admin-sidebar-create" type="button" onClick={onShowCreate}>
            <WandSparkles size={16} />
            进入创作台
            <ArrowRight size={14} />
          </button>
          <div className="admin-sidebar-account">
            <span aria-hidden="true">{auth.user.name.slice(0, 1).toUpperCase()}</span>
            <div><strong>{auth.user.name}</strong><small>{auth.user.email}</small></div>
            <button className="admin-sidebar-logout" type="button" onClick={onLogout} aria-label="退出登录" title="退出登录">
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </aside>

      <section className={`admin-main${currentAdminView === 'users' ? ' admin-main-users' : ''}`} inert={mobileMenuOpen || undefined}>
        <header className="admin-topbar">
          <div className="admin-topbar-heading">
            <button ref={menuTriggerRef} className="admin-menu-trigger" type="button" aria-label="打开后台导航" aria-expanded={mobileMenuOpen} aria-controls="admin-navigation" onClick={() => setMobileMenuOpen(true)}><Menu size={19} /></button>
            <div className="admin-topbar-title">
              <h1>{activeAdminMeta.label}</h1>
              <p>{pageDescription}</p>
            </div>
          </div>
          <div className="admin-topbar-actions">
            <ThemeToggle />
            <NotificationCenter auth={auth} />
            <button className="ghost-button admin-sync-button" onClick={refreshAdminData} disabled={isLoading} title="重新加载后台数据">
              {isLoading ? <Loader2 className="spin" size={15} /> : <RefreshCw size={15} />}
              <span>同步数据</span>
            </button>
          </div>
        </header>

        <div className="admin-content">
          {isSuperAdmin && pendingExports > 0 && (currentAdminView !== 'billing' || billingSection !== 'billing-codes') ? (
            <div className="admin-task-pager" role="status">
              <span>有 {pendingExports} 批兑换码尚未下载，刷新或离开后台后无法找回。</span>
              <button className="ghost-button" type="button" onClick={() => {
                setBillingSection('billing-codes');
                switchAdminView('billing');
              }}>前往下载</button>
            </div>
          ) : null}
          {overviewWarning || statsWarning || (currentAdminView === 'billing' && billingWarning) ? (
            <div className="agent-message error admin-page-error" role="alert">
              <AlertTriangle size={15} />
              <span>{[overviewWarning, statsWarning, currentAdminView === 'billing' && billingWarning].filter(Boolean).join(' ')}</span>
            </div>
          ) : null}
          {error && currentAdminView !== 'users' ? (
            <p className="agent-message error admin-page-error" role="alert"><AlertTriangle size={15} />{error}</p>
          ) : null}

          {currentAdminView === 'overview' ? (
            <div className="admin-page-stack admin-overview">
              <section className="admin-kpi-grid" aria-label="关键指标">
                {kpiCards.map((card) => {
                  const Icon = card.icon;
                  return (
                    <article className="admin-kpi-card" key={card.label}>
                      <div className="admin-kpi-label"><span>{card.label}</span><Icon size={16} /></div>
                      <strong>{card.value}</strong>
                      <small>{card.detail}</small>
                    </article>
                  );
                })}
              </section>

              <div className="admin-overview-grid">
                {isSuperAdmin ? (
                  <section className="admin-card admin-recent-runs" aria-labelledby="admin-recent-runs-title">
                    <div className="admin-card-head">
                      <div>
                        <h2 id="admin-recent-runs-title">最近任务</h2>
                        <p>最新提交的 {recentRuns.length} 条创作任务</p>
                      </div>
                      <button className="admin-link-button" type="button" onClick={() => openTasks()}>
                        查看全部<ChevronRight size={14} />
                      </button>
                    </div>
                    {recentRuns.length === 0 ? (
                      <div className="admin-empty"><FileText size={20} /><span>还没有用户提交任务。</span></div>
                    ) : (
                      <ul className="admin-run-list">
                        {recentRuns.map((run) => {
                          const runUser = usersById.get(run.userId);
                          return (
                            <li key={run.id}>
                              <span className="admin-avatar" aria-hidden="true">{(runUser?.name || run.userEmail || '?').slice(0, 1).toUpperCase()}</span>
                              <div>
                                <strong title={taskSummary(run)}>{taskSummary(run)}</strong>
                                <small>{runUser?.name || run.userEmail || '未知用户'} · {taskLabel(run)}{run.jimengModel ? ` · ${modelDisplayName(run.taskType || 'text2video', run.jimengModel)}` : ''}</small>
                              </div>
                              <time>{formatTaskSubmitTime(run.createdAt)}</time>
                              <em className={`status-pill ${runStatusTone(run.status)}`}>{runStatusLabels[run.status] || run.status}</em>
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </section>
                ) : (
                  <section className="admin-card admin-recent-runs" aria-labelledby="admin-recent-runs-title">
                    <div className="admin-card-head">
                      <div>
                        <h2 id="admin-recent-runs-title">任务隐私保护</h2>
                        <p>当前账号可调整站点提交开关，用户提交内容仅超级管理员可查看</p>
                      </div>
                    </div>
                    <div className="admin-empty"><Lock size={20} /><span>仅超级管理员可查看用户提交任务详情。</span></div>
                  </section>
                )}

                <div className="admin-overview-side">
                  <section className="admin-card" aria-labelledby="admin-todo-title">
                    <div className="admin-card-head">
                      <div><h2 id="admin-todo-title">待处理</h2><p>需要关注的事项</p></div>
                    </div>
                    <div className="admin-todo-list">
                      {todoItems.map((item) => {
                        const Icon = item.icon;
                        return (
                          <button
                            className={`admin-todo-item ${item.tone}`}
                            key={item.label}
                            type="button"
                            onClick={() => (item.id === 'tasks' ? openTasks(item.status) : switchAdminView(item.id))}
                          >
                            <span className="admin-todo-icon"><Icon size={15} /></span>
                            <span>{item.label}</span>
                            <strong>{item.count ?? '—'}</strong>
                            <ChevronRight size={14} />
                          </button>
                        );
                      })}
                    </div>
                  </section>

                  <section className="admin-card" aria-labelledby="admin-health-title">
                    <div className="admin-card-head">
                      <div><h2 id="admin-health-title">服务状态</h2><p>生成服务与站点开关</p></div>
                    </div>
                    <ul className="admin-health-list">
                      {healthItems.map((item) => (
                        <li key={item.label}>
                          <button type="button" onClick={() => switchAdminView(item.view)}>
                            <i className={`admin-status-dot ${item.tone}`} aria-hidden="true" />
                            <span>
                              <strong>{item.label}</strong>
                              <small>{item.detail}</small>
                            </span>
                            <em>{item.value}</em>
                          </button>
                        </li>
                      ))}
                    </ul>
                  </section>
                </div>
              </div>
            </div>
          ) : null}

          {currentAdminView === 'tasks' ? (
            <div className="admin-page-stack">
              <div className={`submission-control-card ${submissionControl?.paused ? 'paused' : 'open'}`}>
                <div className="submission-control-copy">
                  <span className="submission-control-icon">
                    {submissionControl?.paused ? <Lock size={17} /> : <ShieldCheck size={17} />}
                  </span>
                  <div>
                    <strong>{!submissionControl ? '暂未读取站点开关' : submissionControl.paused ? '普通用户提交已暂停' : '普通用户可以正常提交'}</strong>
                    <p>
                      {submissionControl?.paused
                        ? submissionControl.message
                        : '暂停后，普通用户的新任务提交将被拒绝，管理员仍可继续测试。'}
                    </p>
                  </div>
                </div>
                <button
                  className={submissionControl?.paused ? 'primary-button' : 'submission-pause-button'}
                  disabled={!submissionControl || Boolean(submissionControlAction)}
                  onClick={handleSubmissionControlToggle}
                  type="button"
                >
                  {submissionControlAction ? <Loader2 className="spin" size={15} /> : submissionControl?.paused ? <Play size={15} /> : <Lock size={15} />}
                  {submissionControlAction
                    ? '正在更新...'
                    : submissionControl?.paused ? '恢复用户提交' : '暂停普通用户提交'}
                </button>
              </div>

              {submissionControlMessage ? <p className="agent-message" role="status">{submissionControlMessage}</p> : null}
              {submissionControlError ? <p className="agent-message error" role="alert">{submissionControlError}</p> : null}

              {isSuperAdmin ? (
                <section className="admin-card admin-task-panel" aria-labelledby="admin-task-title">
                  <div className="admin-card-head">
                    <div>
                      <h2 id="admin-task-title">用户任务记录</h2>
                      <p>按提交时间排序 · 同一用户本页有 {TASK_GROUP_MIN_SIZE} 条及以上记录时默认折叠</p>
                    </div>
                    <span className="admin-count">{filteredAgentRuns.length} 条</span>
                  </div>

                  <div className="admin-task-filters">
                    <label className="admin-search-field">
                      <Search size={15} aria-hidden="true" />
                      <input
                        aria-label="搜索提交内容"
                        maxLength={200}
                        onChange={(event) => { tasks.first(); setTaskSearch(event.target.value); }}
                        placeholder="搜索全部任务、邮箱、昵称或素材名"
                        type="search"
                        value={taskSearch}
                      />
                    </label>
                    <select
                      aria-label="筛选提交用户"
                      onChange={(event) => { tasks.first(); setTaskUserFilter(event.target.value); }}
                      value={taskUserFilter}
                    >
                      <option value="all">全部用户</option>
                      {users.map((userItem) => (
                        <option key={userItem.id} value={userItem.id}>{userItem.name} · {userItem.email}</option>
                      ))}
                    </select>
                    <select
                      aria-label="筛选任务状态"
                      onChange={(event) => { tasks.first(); setTaskStatusFilter(event.target.value); }}
                      value={taskStatusFilter}
                    >
                      <option value="all">全部状态</option>
                      <option value="active">运行中（含排队与回收）</option>
                      {Object.entries(runStatusLabels).map(([status, label]) => (
                        <option key={status} value={status}>{label}</option>
                      ))}
                    </select>
                  </div>

                  {tasks.error ? <div className="admin-task-pager" role="alert">
                    <span>任务同步失败。{tasks.error}</span>
                    <button className="ghost-button" type="button" onClick={tasks.refresh}>重新读取任务</button>
                  </div> : null}
                  {tasks.loading ? <div className="admin-empty" role="status">正在读取任务…</div>
                  : filteredAgentRuns.length === 0 ? (
                    <div className="admin-empty">
                      <FileText size={20} />
                      <span>{tasks.error ? '任务列表暂不可用' : tasks.number > 1 || taskSearch.trim() || taskUserFilter !== 'all' || taskStatusFilter !== 'all'
                        ? '没有符合当前筛选条件的任务。' : '还没有用户提交任务。'}</span>
                      {taskSearch || taskUserFilter !== 'all' || taskStatusFilter !== 'all' ? (
                        <button type="button" className="admin-link-button" onClick={() => openTasks()}>清除筛选</button>
                      ) : null}
                    </div>
                  ) : (
                    <AdminTaskList
                      onReconcile={isSuperAdmin ? handleReconciliation : undefined}
                      runs={filteredAgentRuns}
                      stoppingRunId={stoppingRunId}
                      usersById={usersById}
                    />
                  )}
                  {tasks.hasNext || tasks.number > 1 ? (
                    <nav aria-label="任务翻页" className="admin-task-pager">
                      <span>第 {tasks.number} 页</span>
                      <button className="ghost-button" type="button" disabled={tasks.number === 1} onClick={tasks.previous}>上一页</button>
                      <button className="ghost-button" type="button" disabled={!tasks.hasNext} onClick={tasks.next}>下一页</button>
                    </nav>
                  ) : null}
                </section>
              ) : (
                <section className="admin-card admin-task-panel" aria-labelledby="admin-task-title">
                  <div className="admin-card-head">
                    <div>
                      <h2 id="admin-task-title">用户任务记录</h2>
                      <p>为保护用户隐私，其他用户的任务提交内容与生成记录仅超级管理员可查看</p>
                    </div>
                  </div>
                  <div className="admin-empty">
                    <Lock size={20} />
                    <span>普通管理员可使用上方提交开关，无权查看其他用户的任务内容。</span>
                  </div>
                </section>
              )}
            </div>
          ) : null}

          {currentAdminView === 'agent' ? (
            <div className="admin-page-stack agent-admin-panel">
              <AdminSubTabs label="服务配置分区" tabs={agentTabs} active={agentSection} onChange={setAgentSection} />

              <AdminTabPanel id="agent-jimeng" active={agentSection}>
                <div className="agent-console-grid">
                  <section className="admin-card" aria-labelledby="admin-jimeng-config-title">
                    <div className="admin-card-head">
                      <div><h2 id="admin-jimeng-config-title">即梦接入</h2><p>保存时会先验证配置，再应用到新任务</p></div>
                    </div>
                    <form className="agent-config-form" onSubmit={handleAgentConfigSubmit}>
                      <label className="auth-field">
                        <span>即梦接入模式</span>
                        <div>
                          <Clapperboard size={16} />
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
                          <Route size={16} />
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
                          <Route size={16} />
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

                      <button className="submit-button" disabled={!agentConfig || isSavingAgentConfig} type="submit">
                        {isSavingAgentConfig ? <Loader2 className="spin" size={16} /> : <ShieldCheck size={16} />}
                        {isSavingAgentConfig ? '正在验证并保存...' : '保存服务配置'}
                      </button>
                      {agentMessage ? <p className="agent-message" role="status">{agentMessage}</p> : null}
                      {agentConfigError ? <p className="agent-message error" role="alert">{agentConfigError}</p> : null}
                    </form>
                  </section>

                  <div className="agent-status-panel">
                    <div className="agent-status-grid">
                      <div className="agent-status-card">
                        <span>当前接入模式</span>
                        <strong>{!agentConfig ? '待同步' : mockMode ? '本地测试' : agentConfig.jimengCliAvailable ? '内置 CLI' : 'CLI 不可用'}</strong>
                        <small>默认模型：{agentConfig ? modelDisplayName('text2video', agentConfig.jimengModel) : '—'}</small>
                      </div>
                      <div className="agent-status-card">
                        <span>运行中任务</span>
                        <strong>{runningRunCount ?? '—'}</strong>
                        <small>{failedRunCount ?? '—'} 个失败任务</small>
                      </div>
                    </div>

                    {isSuperAdmin ? <section className="admin-card agent-run-list" aria-labelledby="admin-agent-runs-title">
                      <div className="admin-card-head">
                        <div><h2 id="admin-agent-runs-title">最近运行</h2></div>
                        <span className="admin-count">{agentStatus?.recentRuns?.length ?? '—'} 条</span>
                      </div>
                      {(agentStatus?.recentRuns || []).length === 0 ? (
                        <div className="admin-empty"><FileText size={20} /><span>{agentStatus ? '还没有创作运行记录。' : '暂未读取到运行记录，请同步数据。'}</span></div>
                      ) : (
                        <ul className="admin-run-list compact">
                          {agentStatus.recentRuns.map((run) => (
                            <li key={run.id}>
                              <div>
                                <strong title={taskSummary(run)}>{taskSummary(run)}</strong>
                                <small>{run.userEmail} · {taskLabel(run)}{run.jimengModel ? ` · ${modelDisplayName(run.taskType || 'text2video', run.jimengModel)}` : ''}</small>
                              </div>
                              <em className={`status-pill ${runStatusTone(run.status)}`}>{runStatusLabels[run.status] || run.status}</em>
                            </li>
                          ))}
                        </ul>
                      )}
                    </section> : null}
                  </div>
                </div>
              </AdminTabPanel>

              {isSuperAdmin ? (
                <>
                  <AdminTabPanel id="agent-director" active={agentSection} className="admin-page-stack">
                    <AdminStudioAgentPanel auth={auth} />
                    <AdminStudioGatewayPanel auth={auth} />
                    <AdminStudioAgentPromptPanel auth={auth} />
                  </AdminTabPanel>

                  <AdminTabPanel id="agent-providers" active={agentSection}>
                    <AdminProvidersPanel auth={auth} />
                  </AdminTabPanel>
                </>
              ) : null}
            </div>
          ) : null}

          {currentAdminView === 'billing' ? (
            <AdminBillingPanel
              key={`billing-${notificationConfig?.updatedAt || 'loading'}`}
              actionKey={billingActionKey}
              billing={adminBilling}
              canSelfGrant={isSuperAdmin}
              error={billingError}
              message={billingMessage}
              notificationAction={notificationConfigAction}
              notificationConfig={notificationConfig}
              notificationError={notificationConfigError}
              notificationMessage={notificationConfigMessage}
              onGrant={handleAdminSelfGrant}
              onSaveNotificationConfig={handleNotificationConfigSave}
              onSavePricing={handlePricingSave}
              authToken={auth?.token}
              onRechargePackageSaved={(saved) => {
                setAdminBilling((current) => {
                  if (!current) return current;
                  const nextUrls = { ...(current.rechargeProductUrls || {}) };
                  if (saved.enabled === false) {
                    delete nextUrls[saved.id];
                  } else if (saved.purchaseUrl) {
                    nextUrls[saved.id] = saved.purchaseUrl;
                  } else {
                    delete nextUrls[saved.id];
                  }
                  return {
                    ...current,
                    packages: (current.packages || []).map((item) => (item.id === saved.id ? saved : item)),
                    rechargeProductUrls: nextUrls,
                  };
                });
                if (auth?.token) {
                  apiRequest('/billing/me', { authToken: auth.token, cache: 'no-store' })
                    .then((fresh) => {
                      if (fresh?.packages) setAdminBilling(fresh);
                    })
                    .catch(() => {});
                }
              }}
              onPricingSnapshotImported={(snapshot) => {
                if (snapshot?.pricing) setGenerationPricing(snapshot.pricing);
                setAdminBilling((current) => (current
                  ? {
                    ...current,
                    ...(snapshot?.pricing ? { pricing: snapshot.pricing } : {}),
                    ...(snapshot?.packages ? { packages: snapshot.packages } : {}),
                  }
                  : current));
                if (auth?.token) {
                  apiRequest('/billing/me', { authToken: auth.token, cache: 'no-store' })
                    .then((fresh) => {
                      if (fresh?.packages) setAdminBilling(fresh);
                    })
                    .catch(() => {});
                }
              }}
              availability={modelSettings.availability}
              modelAction={modelAction}
              modelError={modelError || modelSettings.error}
              modelMessage={modelMessage}
              onModelToggle={handleModelToggle}
              onModelsChanged={() => Promise.all([modelSettings.refresh(), loadBillingSection(true)])}
              onSectionChange={(id) => {
                setBillingSection(id);
                if (id === 'billing-ledger') void loadBillingSection(true);
              }}
              codeExports={codeExports}
              setCodeExports={setCodeExports}
              loadingLedger={loadingLedger}
              moreFunding={moreFunding}
              ledgerError={ledgerError}
              onLoadEarlierFunding={loadEarlierFunding}
              section={billingSection}
              onTestNotificationConfig={handleNotificationConfigTest}
              pricing={generationPricing}
              pricingAction={pricingAction}
              pricingError={pricingError}
              pricingMessage={pricingMessage}
              transactions={creditTransactions}
            />
          ) : null}

          {currentAdminView === 'operating' ? (
            <AdminOperatingPanel authToken={auth.token} refreshVersion={operatingRevision} />
          ) : null}

          {isSuperAdmin && currentAdminView === 'jimeng' ? (
            <JimengAccountsPanel
              actionKey={jimengPoolAction}
              authToken={auth?.token}
              error={jimengPoolError || poolRefreshError}
              mockMode={mockMode}
              message={jimengPoolMessage}
              onCreate={handleJimengAccountCreate}
              onDelete={handleJimengAccountDelete}
              onHealth={handleJimengAccountHealth}
              onLogin={handleJimengAccountLogin}
              onNovelLogin={handleJimengNovelLogin}
              onOfficialLogin={handleJimengOfficialLogin}
              onRefresh={handleJimengPoolRefresh}
              onToggle={handleJimengAccountToggle}
              pool={jimengPool}
            />
          ) : null}

          {currentAdminView === 'jimengDocs' ? (
            <section className="admin-panel jimeng-docs-panel">
              <div className="section-heading">
                <span>
                  <FileText size={18} />
                  即梦官方 CLI（{jimengCliDocs.tool}）文档
                </span>
                <small>{jimengCliDocs.source}</small>
              </div>

              <article className="jimeng-doc-card jimeng-docs-overview">
                <span>
                  <FileText size={16} />
                  概览：{jimengCliDocs.tagline}
                </span>
                <div className="jimeng-docs-overview-cols">
                  <div className="jimeng-cmd-block">
                    <strong>快速上手</strong>
                    <ul>
                      {jimengCliDocs.quickStart.map((step) => (
                        <li key={step}>{step}</li>
                      ))}
                    </ul>
                  </div>
                  <div className="jimeng-cmd-block">
                    <strong>使用提示</strong>
                    <ul>
                      {jimengCliDocs.tips.map((tip) => (
                        <li key={tip}>{tip}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              </article>

              {jimengCliDocs.sections.map((section) => (
                <div className="jimeng-doc-section" key={section.title}>
                  <div className="agent-run-list-head">
                    <strong>{section.title}</strong>
                    <small>共 {section.commands.length} 个命令</small>
                  </div>
                  {section.commands.map((command) => (
                    <article className="jimeng-cmd-card" key={command.name}>
                      <span className="jimeng-cmd-name">
                        <FileText size={15} />
                        <code>
                          {jimengCliDocs.tool} {command.name}
                        </code>
                      </span>
                      <p className="jimeng-cmd-summary">{command.summary}</p>
                      {command.combinations && command.combinations.length ? (
                        <div className="jimeng-cmd-block">
                          <strong>支持的组合</strong>
                          <ul>
                            {command.combinations.map((item) => (
                              <li key={item}>{item}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                      {command.flags && command.flags.length ? (
                        <div className="jimeng-cmd-block">
                          <strong>参数</strong>
                          <div className="jimeng-flag-table">
                            {command.flags.map((flag) => (
                              <div className="jimeng-flag-row" key={flag.flag}>
                                <code>{flag.flag}</code>
                                <span>{flag.help}</span>
                              </div>
                            ))}
                          </div>
                        </div>
                      ) : null}
                      {command.notes && command.notes.length ? (
                        <div className="jimeng-cmd-block">
                          <strong>说明</strong>
                          <ul>
                            {command.notes.map((note) => (
                              <li key={note}>{note}</li>
                            ))}
                          </ul>
                        </div>
                      ) : null}
                      {command.examples && command.examples.length ? (
                        <div className="jimeng-cmd-block">
                          <strong>示例</strong>
                          <pre className="jimeng-cmd-examples">
                            {command.examples.map((example) => `$ ${example}`).join('\n')}
                          </pre>
                        </div>
                      ) : null}
                    </article>
                  ))}
                </div>
              ))}

            </section>
          ) : null}

          {currentAdminView === 'users' ? (
            <AdminUsersPanel
              actionKey={billingActionKey}
              canManageRoles={isSuperAdmin}
              canSelfGrant={isSuperAdmin}
              currentUserId={auth?.user?.id || ''}
              error={userListError || (users.length ? '' : error)}
              grantError={userGrantError}
              grantMessage={userGrantMessage}
              isLoading={isLoading}
              onGrant={handleAdminUserGrant}
              onRoleChange={handleAdminUserRoleChange}
              onRevoke={handleRevokeUser}
              onClearFeedback={() => { setUserGrantError(''); setUserGrantMessage(''); }}
              users={users}
            />
          ) : null}

          {currentAdminView === 'notifications' ? (
            <AdminNotificationsPanel
              authToken={auth?.token}
              bannerListRevision={bannerListRevision}
              error={notificationSendError}
              isSending={notificationSendAction === 'send'}
              message={notificationSendMessage}
              onSend={handleAdminNotificationSend}
              users={users}
            />
          ) : null}

          {currentAdminView === 'system' ? (
            <div className="admin-page-stack admin-system-panel">
              <div className="admin-section-title"><h2>站点开关</h2><p>即时生效，不影响已登录用户与已提交的申请</p></div>
              <div className="admin-site-control-grid">
                <article className={`admin-site-control-card ${submissionControl?.registrationEnabled === false ? 'paused' : 'open'}`}>
                  <div>
                    <span className="admin-site-control-icon">
                      {submissionControl?.registrationEnabled === false ? <Lock size={20} /> : <UserPlus size={20} />}
                    </span>
                    <div>
                      <small>新用户注册</small>
                      <strong>{!submissionControl ? '待同步' : submissionControl.registrationEnabled === false ? '注册已停止' : '允许新用户注册'}</strong>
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
                      <strong>{!submissionControl ? '待同步' : submissionControl.rechargeEnabled === false ? '充值已停止' : '允许用户充值'}</strong>
                      <p>
                        {submissionControl?.rechargeEnabled === false
                          ? submissionControl.rechargeMessage || RECHARGE_CLOSED_MESSAGE
                          : '关闭后积分页不再显示购买链接，已售出的兑换码仍可兑换，管理员加积分不受影响。'}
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
              <AdminAppReleasePanel auth={auth} />
              <div className="admin-section-title"><h2>运行环境</h2><p>当前后台的访问与接入信息</p></div>
              <div className="admin-system-grid">
                <article className="admin-system-card">
                  <span>
                    <ShieldCheck size={17} />
                    登录权限
                  </span>
                  <strong>{roleDisplayLabel(auth.user.role)}专用</strong>
                  <p>当前后台仅允许超级管理员与管理员访问，未授权用户会被引导到登录页。</p>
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
                  <p>可在服务配置里调整即梦接入模式、默认视频模型与区域。</p>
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
            </div>
          ) : null}
        </div>
      </section>
    </main>
  );
}


function AdminTaskList({ onReconcile, runs, stoppingRunId, usersById }) {
  const runsByUser = new Map();
  for (const run of runs) {
    if (!run.userId) continue;
    const userRuns = runsByUser.get(run.userId) || [];
    userRuns.push(run);
    runsByUser.set(run.userId, userRuns);
  }

  return (
    <div className="admin-task-list">
      {runs.map((run) => {
        const runUser = usersById.get(run.userId);
        const userRuns = runsByUser.get(run.userId);
        if (userRuns?.length >= TASK_GROUP_MIN_SIZE) {
          return userRuns[0] === run ? (
            <AdminTaskGroup
              key={`user:${run.userId}`}
              onReconcile={onReconcile}
              runs={userRuns}
              runUser={runUser}
              stoppingRunId={stoppingRunId}
            />
          ) : null;
        }
        return (
          <AdminTaskRow
            key={`run:${run.id}`}
            onReconcile={onReconcile}
            run={run}
            runUser={runUser}
            stoppingRunId={stoppingRunId}
          />
        );
      })}
    </div>
  );
}

function AdminTaskGroup({ onReconcile, runs, runUser, stoppingRunId }) {
  const [hasOpened, setHasOpened] = useState(false);
  const latestRun = runs[0];
  const email = runUser?.email || latestRun.userEmail;
  const activeCount = runs.filter((run) => activeRunStatuses.has(run.status)).length;
  const failedCount = runs.filter((run) => run.status === 'failed').length;
  const heldCount = runs.filter((run) => run.stage === 'manual_reconciliation').length;

  return (
    <details className="admin-task-group" onToggle={(event) => {
      if (event.target === event.currentTarget && event.currentTarget.open) setHasOpened(true);
    }}>
      <summary>
        <span className="admin-avatar" aria-hidden="true">{(runUser?.name || email || '?').slice(0, 1).toUpperCase()}</span>
        <span className="admin-task-group-user">
          <strong>{runUser?.name || '未知用户'}</strong>
          {email ? <small title={email}>{email}</small> : null}
        </span>
        <span className="admin-task-group-meta">
          <span className="admin-count">{runs.length} 条任务</span>
          {activeCount ? <span>进行中 {activeCount}</span> : null}
          {failedCount ? <span className="admin-task-group-failed">失败 {failedCount}</span> : null}
          {heldCount ? <span className="admin-task-group-failed">待人工核对 {heldCount}</span> : null}
          <time>最近提交 {formatTaskSubmitTime(latestRun.createdAt)}</time>
        </span>
        <ChevronRight className="admin-task-group-chevron" size={16} aria-hidden="true" />
      </summary>
      {hasOpened ? runs.map((run) => (
        <AdminTaskRow
          key={run.id}
          grouped
          onReconcile={onReconcile}
          run={run}
          stoppingRunId={stoppingRunId}
        />
      )) : null}
    </details>
  );
}

function AdminTaskRow({ grouped = false, onReconcile, run, runUser, stoppingRunId }) {
  const image = (run.mediaType || taskMediaKind(run.taskType)) === 'image';
  const output = image ? `${formatNumber(run.generateNum || 1)} 张` : formatProjectDuration(run.duration);
  const inputs = [
    run.imageIds?.length && `${run.imageIds.length} 张参考图`,
    run.videoIds?.length && `${run.videoIds.length} 段视频`,
    run.audioIds?.length && `${run.audioIds.length} 段音频`,
  ].filter(Boolean);
  const dimensions = run.width && run.height ? `${run.width} × ${run.height}` : run.ratio;
  const parameters = [taskLabel(run), output, dimensions, run.resolution].filter(Boolean);
  const refund = Number(run.creditRefund || 0);
  return (
    <article className="admin-task-row">
      <div className={`admin-task-row-main${grouped ? ' grouped' : ''}`}>
        {grouped ? null : <span className="admin-avatar" aria-hidden="true">{(runUser?.name || run.userEmail || '?').slice(0, 1).toUpperCase()}</span>}
        <div className="admin-task-body">
          <p className="admin-task-idea">{taskSummary(run)}</p>
          <div className="admin-task-meta">
            {grouped ? null : <>
              <span className="admin-task-author" title={run.userEmail}>{runUser?.name || '未知用户'}</span>
              <span className="admin-task-email">{run.userEmail}</span>
            </>}
            <span>{taskLabel(run)}</span>
            {run.jimengModel ? <span>{modelDisplayName(run.taskType || 'text2video', run.jimengModel)}</span> : null}
            <span>{output}</span>
            {inputs.map(text => <span key={text}>{text}</span>)}
            {refund > 0 ? <span>已退 {formatNumber(refund)} 积分</span> : null}
            <span className="admin-task-id" title={run.id}>{run.id}</span>
          </div>
          <AdminTaskQueueSummary run={run} />
          <details className="admin-task-details">
            <summary>查看完整提交内容</summary>
            <div className="admin-task-detail-grid">
              <div>
                <strong>创作参数</strong>
                <p>{parameters.join(' · ')}</p>
                {run.creditCost != null ? <p>扣除 {formatNumber(run.creditCost)} 积分{refund > 0
                  ? ` · 退回 ${formatNumber(refund)} 积分 · 实扣 ${formatNumber(run.creditCost - refund)} 积分` : ''}</p> : null}
              </div>
              <div>
                <strong>参考素材</strong>
                {run.imageNames?.length || run.videoNames?.length || run.audioNames?.length ? (
                  <ul>
                    {(run.imageNames || []).map((name, index) => (
                      <li key={`image-${index}`}>图 {index + 1} · {name}{run.imageRoles?.[index] ? `（${run.imageRoles[index]}）` : ''}</li>
                    ))}
                    {(run.videoNames || []).map((name, index) => <li key={`video-${index}`}>视频 {index + 1} · {name}</li>)}
                    {(run.audioNames || []).map((name, index) => <li key={`audio-${index}`}>音频 {index + 1} · {name}</li>)}
                  </ul>
                ) : <p>未提交参考素材。</p>}
              </div>
            </div>
            {run.transitionPrompts?.length ? (
              <div className="admin-task-scenes">
                <strong>逐段转场</strong>
                {run.transitionPrompts.map((prompt, index) => (
                  <div key={index}>
                    <span>图 {index + 1} → 图 {index + 2} · {formatProjectDuration(run.transitionDurations?.[index])}</span>
                    <p>{prompt}</p>
                  </div>
                ))}
              </div>
            ) : run.scenes?.some(scene => scene.prompt) ? (
              <div className="admin-task-scenes">
                <strong>生成提示词</strong>
                {run.scenes.map((scene) => (
                  <div key={scene.id}>
                    <span>{[scene.number, scene.title, !image && scene.duration && formatProjectDuration(scene.duration)].filter(Boolean).join(' · ')}</span>
                    <p>{scene.prompt}</p>
                  </div>
                ))}
              </div>
            ) : null}
            {run.error ? <p className="admin-task-error">失败原因：{run.error}</p> : null}
            {(run.scenes || []).filter((scene) => scene.error && scene.error !== run.error).map((scene) => (
              <p className="admin-task-error" key={scene.id}>
                镜头 {scene.number} · 账号 {scene.accountId || '未分配'}：{scene.error}
              </p>
            ))}
          </details>
        </div>
        <div className="admin-task-side">
          <em className={`status-pill ${runStatusTone(run.status)}`}>
            {run.stage === 'manual_reconciliation' ? '待人工核对' : runStatusLabels[run.status] || run.status}
          </em>
          <time>{formatTaskSubmitTime(run.createdAt)}</time>
          {run.status === 'reconciling' && onReconcile ? (
            <button
              className="secondary-link-button"
              disabled={Boolean(stoppingRunId)}
              onClick={() => onReconcile(run.id)}
              type="button"
            >
              {stoppingRunId === run.id ? '终止中...' : '停止回收'}
            </button>
          ) : null}
        </div>
      </div>
      {onReconcile && run.status === 'failed' && run.stage === 'manual_reconciliation' &&
        run.creditChargedAt && !run.creditRefundedAt && !refund && run.creditCost > 0 && run.updatedAt ? (
        <ManualRefund
          key={`${run.id}:${run.updatedAt}:${run.creditCost}:${run.scenes?.[0]?.accountId}`}
          busy={Boolean(stoppingRunId)}
          onReconcile={onReconcile}
          run={run}
        />
      ) : null}
    </article>
  );
}

function ManualRefund({ busy, onReconcile, run }) {
  // A change in revision remounts this form and discards the previous consent.
  const [reviewing, setReviewing] = useState(false);
  const [reason, setReason] = useState('');
  const [verified, setVerified] = useState(false);
  const accountId = run.scenes?.length === 1 && run.scenes[0].accountId;
  if (!accountId) return <span>缺少生成账号，请先核对任务记录</span>;
  function close() {
    setReviewing(false);
    setReason('');
    setVerified(false);
  }
  if (!reviewing) return (
    <button className="secondary-link-button" disabled={busy} onClick={() => setReviewing(true)} type="button">
      核实未交付
    </button>
  );
  function confirm() {
    if (busy || !verified || !reason.trim()) return;
    onReconcile(run.id, {
      confirmedUndelivered: true, expectedUpdatedAt: run.updatedAt,
      expectedCreditCost: run.creditCost, expectedAccountId: accountId, reason: reason.trim(),
    });
    close();
  }
  return (
    <fieldset className="admin-manual-refund" disabled={busy}>
      <legend>人工核对退款</legend>
      <div>用户 {run.userEmail} · 任务 {run.id} · 生成账号 {accountId}</div>
      <strong>请先查阅上游记录。仍在处理或结果不明时请勿退款。</strong>
      <label>核实依据
        <textarea maxLength={200} rows={2} value={reason} onChange={event => setReason(event.target.value)}
          placeholder="填写核对记录或工单号，请勿填写密钥" />
      </label>
      <label>
        <input type="checkbox" checked={verified} onChange={event => setVerified(event.target.checked)} />
        已核实上游未交付，确认退回原单积分
      </label>
      <div className="admin-manual-actions">
        <button className="ghost-button" onClick={close} type="button">取消</button>
        <button className="primary-button" disabled={!verified || !reason.trim()} onClick={confirm} type="button">
          确认退回 {formatNumber(run.creditCost)} 积分
        </button>
      </div>
    </fieldset>
  );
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


export default AdminPage;
