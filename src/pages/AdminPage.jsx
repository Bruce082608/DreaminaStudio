import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  BarChart3,
  Bot,
  CalendarClock,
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
  Settings2,
  Shield,
  ShieldCheck,
  UserPlus,
  Users,
  WandSparkles,
  Workflow,
  X,
} from 'lucide-react';
import { getJimengModelOption, jimengCliDocs, jimengModelOptions } from '../config/creation';
import { formatNumber } from '../utils/formatters';
import { LOGIN_ROUTE, goTo } from '../config/routes';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { RECHARGE_CLOSED_MESSAGE, REGISTRATION_CLOSED_MESSAGE, runStatusLabels } from '../utils/appConstants';
import { formatProjectDuration, formatQueueEta, formatQueueNumber, formatQueuePosition, formatTaskSubmitTime, isOfficialQueueInfo } from '../utils/queueFormat';
import AdminBillingPanel from '../components/AdminBillingPanel';
import AdminNotificationsPanel from '../components/AdminNotificationsPanel';
import AdminStudioAgentPanel from '../components/AdminStudioAgentPanel';
import AdminUsersPanel from '../components/AdminUsersPanel';
import JimengAccountsPanel from '../components/JimengAccountsPanel';
import NotificationCenter from '../components/NotificationCenter';
import BrandLogo from '../components/BrandLogo';
import useModelAvailability from '../hooks/useModelAvailability';
import '../styles/studio-surfaces.css';
import '../styles/admin.css';

function AdminPage({ auth, onShowIntro, onShowCreate, onLogout }) {
  const [activeAdminView, setActiveAdminView] = useState('overview');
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
  const [rechargeRequests, setRechargeRequests] = useState([]);
  const [creditTransactions, setCreditTransactions] = useState([]);
  const [billingActionKey, setBillingActionKey] = useState('');
  const [billingMessage, setBillingMessage] = useState('');
  const [billingError, setBillingError] = useState('');
  const [generationPricing, setGenerationPricing] = useState(null);
  const [pricingAction, setPricingAction] = useState('');
  const [pricingMessage, setPricingMessage] = useState('');
  const [pricingError, setPricingError] = useState('');
  const modelSettings = useModelAvailability(auth?.token, true);
  const modelToggleRef = useRef(false);
  const [modelAction, setModelAction] = useState('');
  const [modelMessage, setModelMessage] = useState('');
  const [modelError, setModelError] = useState('');
  const [userGrantMessage, setUserGrantMessage] = useState('');
  const [userGrantError, setUserGrantError] = useState('');
  const [notificationConfig, setNotificationConfig] = useState(null);
  const [notificationConfigMessage, setNotificationConfigMessage] = useState('');
  const [notificationConfigError, setNotificationConfigError] = useState('');
  const [notificationConfigAction, setNotificationConfigAction] = useState('');
  const [notificationSendAction, setNotificationSendAction] = useState('');
  const [notificationSendMessage, setNotificationSendMessage] = useState('');
  const [notificationSendError, setNotificationSendError] = useState('');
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
  const notificationSendAttemptRef = useRef({ signature: '', key: '' });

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
          nextGenerationPricing,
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
          apiRequest('/admin/pricing', { authToken: auth?.token }),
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
          setGenerationPricing(nextGenerationPricing);
          setAgentForm({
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
      setAgentMessage('服务配置已保存');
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
        nextGenerationPricing,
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
        apiRequest('/admin/pricing', { authToken: auth?.token }),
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
      setGenerationPricing(nextGenerationPricing);
      setAgentForm((current) => ({
        ...current,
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
    const [nextStats, nextUsers, nextAdminBilling, nextRechargeRequests, nextCreditTransactions, nextGenerationPricing] = await Promise.all([
      apiRequest('/admin/stats', { authToken: auth?.token }),
      apiRequest('/admin/users', { authToken: auth?.token }),
      apiRequest('/billing/me', { authToken: auth?.token }),
      apiRequest('/admin/recharge-requests', { authToken: auth?.token }),
      apiRequest('/admin/credit-transactions?limit=200', { authToken: auth?.token }),
      apiRequest('/admin/pricing', { authToken: auth?.token }),
    ]);
    setStats(nextStats);
    setUsers(nextUsers);
    setAdminBilling(nextAdminBilling);
    setRechargeRequests(nextRechargeRequests);
    setCreditTransactions(nextCreditTransactions);
    setGenerationPricing(nextGenerationPricing);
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
      setNotificationSendMessage(`通知已发送给 ${result.notifiedUsers} 位用户。`);
      notificationSendAttemptRef.current = { signature: '', key: '' };
      return result;
    } catch (requestError) {
      setNotificationSendError(requestError.message);
      return null;
    } finally {
      setNotificationSendAction('');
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
    { label: '视频任务', value: stats?.generatedShots ?? '-', icon: Clapperboard },
    { label: '创作任务', value: stats?.agentRuns ?? '-', icon: Bot },
    { label: '用户积分', value: formatNumber(stats?.userCreditBalance ?? 0), icon: Coins },
    { label: '充值收入', value: `${formatNumber(stats?.rechargeRevenueCny ?? 0)}元`, icon: CreditCard },
    { label: '运行中', value: stats?.activeAgentRuns ?? '-', icon: Loader2 },
    { label: '失败任务', value: stats?.failedAgentRuns ?? '-', icon: AlertTriangle },
    { label: '队列长度', value: stats?.queueSize ?? '-', icon: Workflow },
  ];

  const adminInsights = [
    {
      label: '生成服务状态',
      value: agentConfig?.jimengCliAvailable ? '已接入' : '不可用',
      text: agentConfig?.jimengCliAvailable ? '即梦 CLI 已内置，可处理单片创作任务。' : '请检查后端镜像中的即梦 CLI。',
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
      text: `普通模型可用并发 ${jimengPoolSummary.availableConcurrency ?? 0}，VIP / 图片执行中 ${jimengPoolSummary.parallelActive ?? 0}，总执行中 ${jimengPoolSummary.active ?? 0} 个任务。`,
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
    { id: 'agent', label: '服务配置', icon: Bot, description: '即梦模式、AI 导演（DeepSeek）与最近运行' },
    { id: 'jimeng', label: '即梦账号', icon: Clapperboard, description: '会员、积分与调用明细' },
    { id: 'jimengDocs', label: 'CLI 文档', icon: FileText, description: '官方 CLI 完整命令与说明' },
    { id: 'users', label: '用户管理', icon: Users, description: '账号、角色与登录状态' },
    { id: 'notifications', label: '通知发送', icon: Megaphone, description: '定向通知与全站公告' },
    { id: 'system', label: '系统配置', icon: Settings2, description: '注册、充值与服务状态' },
  ];
  const activeAdminMeta = adminMenuItems.find((item) => item.id === activeAdminView) || adminMenuItems[0];
  const pendingRechargeCount = rechargeRequests.filter((request) => request.status === 'pending').length;
  const quickActions = [
    { id: 'tasks', icon: Workflow, label: '查看创作任务', description: '跟进生成进度与任务队列', detail: `${agentStatus?.runningRuns ?? 0} 个运行中` },
    { id: 'billing', icon: CreditCard, label: '处理充值申请', description: '审核充值与管理积分流水', detail: `${pendingRechargeCount} 条待审核` },
    { id: 'jimeng', icon: Clapperboard, label: '管理即梦账号', description: '查看账号池与可用并发', detail: `${jimengPoolSummary.available ?? 0} 个可用` },
  ];

  return (
    <main className={`admin-shell admin-dashboard-shell${mobileMenuOpen ? ' admin-menu-open' : ''}`}>
      {mobileMenuOpen ? <button className="admin-menu-backdrop" type="button" tabIndex={-1} aria-label="关闭后台导航" onClick={() => setMobileMenuOpen(false)} /> : null}
      <aside className="admin-sidebar" id="admin-navigation" ref={sidebarRef} role={mobileMenuOpen ? 'dialog' : undefined} aria-modal={mobileMenuOpen || undefined} aria-label="管理员导航">
        <div className="admin-sidebar-brand">
          <button className="brand-mark brand-button" type="button" onClick={onShowIntro}>
            <BrandLogo />
            <span className="studio-brand-copy">
              <strong>Dreamina Studio</strong>
              <small>ADMIN WORKSPACE</small>
            </span>
          </button>
          <button className="admin-menu-close" type="button" aria-label="关闭后台导航" onClick={() => setMobileMenuOpen(false)}>
            <X size={19} />
          </button>
        </div>
        <div className="admin-sidebar-label"><ShieldCheck size={13} />管理控制台<span>ADMIN</span></div>
        <nav className="admin-menu" aria-label="后台功能目录">
          {adminMenuItems.map((item) => {
            const Icon = item.icon;
            return (
              <button
                className={activeAdminView === item.id ? 'active' : ''}
                key={item.id}
                type="button"
                aria-current={activeAdminView === item.id ? 'page' : undefined}
                title={item.description}
                onClick={() => { switchAdminView(item.id); setMobileMenuOpen(false); }}
              >
                <Icon size={17} />
                <span>
                  <strong>{item.label}</strong>
                  <small>{item.description}</small>
                </span>
                {item.id === 'billing' && pendingRechargeCount > 0 ? <em className="admin-nav-count">{pendingRechargeCount}</em> : activeAdminView === item.id ? <ChevronRight className="admin-nav-chevron" size={14} /> : null}
              </button>
            );
          })}
        </nav>
        <div className="header-actions">
          <div className="admin-sidebar-account"><span>{auth.user.name.slice(0, 1).toUpperCase()}</span><div><strong>{auth.user.name}</strong><small>管理员</small></div><ShieldCheck size={15} /></div>
          <button className="icon-text-button" onClick={onShowCreate}>
            <WandSparkles size={16} />
            创作台
          </button>
          <button className="icon-text-button danger" onClick={onLogout}>
            <LogOut size={16} />
            退出登录
          </button>
        </div>
      </aside>

      <section className="admin-main" inert={mobileMenuOpen || undefined}>
        <div className="admin-topbar">
          <div className="admin-topbar-heading">
            <button ref={menuTriggerRef} className="admin-menu-trigger" type="button" aria-label="打开后台导航" aria-expanded={mobileMenuOpen} aria-controls="admin-navigation" onClick={() => setMobileMenuOpen(true)}><Menu size={20} /></button>
            <div className="admin-breadcrumb"><span>管理控制台</span><ChevronRight size={13} /><strong>{activeAdminMeta.label}</strong></div>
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
            <button className="ghost-button admin-create-link" onClick={onShowCreate}>
              <WandSparkles size={16} />
              创作台<ArrowRight size={14} />
            </button>
          </div>
        </div>

        <div className="admin-content">
          {activeAdminView !== 'overview' ? (
            <header className="admin-page-heading">
              <div>
                <p>管理控制台 / {activeAdminMeta.label}</p>
                <h1>{activeAdminMeta.label}</h1>
                <span>{activeAdminMeta.description}</span>
              </div>
              <span className="admin-page-tag"><ShieldCheck size={14} />管理员工作空间</span>
            </header>
          ) : null}
          {activeAdminView === 'overview' ? (
            <>
              <section className="admin-hero">
                <div>
                  <div className="eyebrow">
                    <ShieldCheck size={14} />
                    你的工作空间，一目了然
                  </div>
                  <h1>你好，{auth.user.name}。</h1>
                  <p>欢迎回到管理控制台。关注创作动态，让每一份灵感顺利发生。</p>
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
                    <strong>管理员工作空间</strong>
                    <small>{auth.user.email}</small>
                  </div>
                </div>
              </section>

              <div className="admin-overview-heading"><h2>平台运行概况</h2><span>用户、服务与创作动态</span></div>
              <section className="admin-insight-grid" aria-label="平台运行概况">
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

              <section className="admin-stat-grid" aria-label="运营数据">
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
              <div className="admin-overview-heading"><h2>常用管理</h2><span>快速处理日常事务</span></div>
              <section className="admin-quick-grid" aria-label="常用管理入口">
                {quickActions.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button className="admin-quick-card" type="button" key={item.id} onClick={() => switchAdminView(item.id)}>
                      <span className="admin-quick-icon"><Icon size={20} /></span>
                      <span>
                        <strong>{item.label}</strong>
                        <small>{item.description}</small>
                        <em>{item.detail}</em>
                      </span>
                      <ArrowRight size={17} />
                    </button>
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
                        : '关闭后，普通用户的新任务提交将暂停，管理员仍可继续测试。'}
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
                      : run.status === 'completed' ? 'done' : 'active';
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
                          <span>单片创作</span>
                          <span>{formatProjectDuration(run.duration)}</span>
                          <span>{getJimengModelOption(run.jimengModel).shortLabel}</span>
                          <span>{run.imageIds?.length || 0} 张参考图</span>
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
                              <p>画幅：{run.ratio} · 时长：{run.duration} 秒</p>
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
                              <strong>生成提示词</strong>
                              {run.scenes.map((scene) => (
                                <div key={scene.id}>
                                  <span>{scene.number} · {scene.title} · {scene.duration} 秒</span>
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
                <small>即梦视频生成服务</small>
              </div>

              <div className="agent-console-grid">
                <form className="agent-config-form" onSubmit={handleAgentConfigSubmit}>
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

              <AdminStudioAgentPanel auth={auth} />
            </section>
          ) : null}

          {activeAdminView === 'billing' ? (
            <AdminBillingPanel
              key={`billing-${notificationConfig?.updatedAt || 'loading'}-${generationPricing ? generationPricing.updatedAt || 'defaults' : 'pricing-loading'}`}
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
              onSavePricing={handlePricingSave}
              availability={modelSettings.availability}
              modelAction={modelAction}
              modelError={modelError || modelSettings.error}
              modelMessage={modelMessage}
              onModelToggle={handleModelToggle}
              onTestNotificationConfig={handleNotificationConfigTest}
              pricing={generationPricing}
              pricingAction={pricingAction}
              pricingError={pricingError}
              pricingMessage={pricingMessage}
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
              onOfficialLogin={handleJimengOfficialLogin}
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

          {activeAdminView === 'notifications' ? (
            <AdminNotificationsPanel
              error={notificationSendError}
              isSending={notificationSendAction === 'send'}
              message={notificationSendMessage}
              onSend={handleAdminNotificationSend}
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
            </section>
          ) : null}
        </div>
      </section>
    </main>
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
