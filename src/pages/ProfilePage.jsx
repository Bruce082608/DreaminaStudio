import { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  ArrowLeft,
  BarChart3,
  Bell,
  Camera,
  ChevronRight,
  Coins,
  Download,
  KeyRound,
  Loader2,
  LogOut,
  MonitorDown,
  MonitorSmartphone,
  RefreshCw,
  Server,
  Shield,
  SlidersHorizontal,
  Sparkles,
  UserRound,
} from 'lucide-react';
import NotificationCenter from '../components/NotificationCenter';
import ServerConfigSheet from '../components/ServerConfigSheet';
import ThemeToggle from '../components/ThemeToggle';
import CreationDefaultsCard from '../components/profile/CreationDefaultsCard';
import DevicesCard from '../components/profile/DevicesCard';
import DownloadLocationCard from '../components/profile/DownloadLocationCard';
import MotionSettingCard from '../components/profile/MotionSettingCard';
import NotificationSettingsCard from '../components/profile/NotificationSettingsCard';
import PasswordCard from '../components/profile/PasswordCard';
import TwoFactorCard from '../components/profile/TwoFactorCard';
import { ProfileSection, SaveFooter, SettingRow, StatusLine, Switch } from '../components/profile/ProfileParts';
import ProfileUsageCard from '../components/profile/ProfileUsageCard';
import { formatJoinDate } from '../components/profile/profileFormat';
import useModelAvailability from '../hooks/useModelAvailability';
import useMediaQuery from '../hooks/useMediaQuery';
import { PageMobileTabBar } from '../components/MobileTabBar';
import { PHONE_QUERY, requestMobileView } from '../utils/mobileNav';
import { stashProfileAssetsReturn } from '../utils/desktopNavigation';
import { apiRequest } from '../utils/api';
import { formatNumber } from '../utils/formatters';
import { isAdminRole, roleDisplayLabel } from '../utils/roles';
import { motionReduced } from '../utils/motionPreference';
import {
  checkForNativeUpdate,
  getLastUpdateCheck,
  openUpdateDialog,
  subscribeLastUpdateCheck,
  triggerOtaUpdate,
} from '../utils/appUpdater';
import {
  getNativeAppInfo,
  isNativeAndroid,
  isNativeDesktop,
  isRealDesktopHost,
  showNativeToast,
} from '../utils/nativeBridge';
import {
  desktopCreateShortcut,
  desktopGetPreferences,
  desktopGetShortcutStatus,
  desktopRemoveShortcut,
  desktopSetPreferences,
  onDesktopShortcutChange,
  requestDesktopAssets,
} from '../utils/desktopBridge';
import '../styles/workspace.css';
import '../styles/profile.css';

const AVATAR_TYPES = new Set(['image/jpeg', 'image/png', 'image/webp']);
const MAX_AVATAR_BYTES = 5 * 1024 * 1024;
const ASSETS_OPEN_STORAGE_KEY = 'dreamina_asset_library_open';

const SECTIONS = [
  { id: 'profile-usage', label: '创作数据', icon: BarChart3 },
  { id: 'profile-basic', label: '基本资料', icon: UserRound },
  { id: 'profile-creation', label: '创作偏好', icon: SlidersHorizontal },
  { id: 'profile-downloads', label: '下载位置', icon: Download },
  { id: 'profile-motion', label: '界面动效', icon: Sparkles },
  { id: 'profile-notifications', label: '通知设置', icon: Bell },
  { id: 'profile-password', label: '登录密码', icon: KeyRound },
  { id: 'profile-2fa', label: '两步验证', icon: Shield },
  { id: 'profile-devices', label: '登录设备', icon: MonitorSmartphone },
];

// Highlights the section nearest the top of the screen in the side menu.
function useActiveSection(revision) {
  const [active, setActive] = useState(SECTIONS[0].id);
  useEffect(() => {
    if (typeof IntersectionObserver === 'undefined') return undefined;
    const observer = new IntersectionObserver((entries) => {
      const visible = entries.filter((entry) => entry.isIntersecting)
        .sort((left, right) => left.boundingClientRect.top - right.boundingClientRect.top);
      if (visible[0]) setActive(visible[0].target.id);
    }, { rootMargin: '-15% 0px -70% 0px' });
    SECTIONS.forEach((section) => {
      const element = document.getElementById(section.id);
      if (element) observer.observe(element);
    });
    return () => observer.disconnect();
  }, [revision]);
  return [active, setActive];
}

export default function ProfilePage({
  auth,
  onAuthUpdated,
  onChangeCredentials,
  onLogout,
  onShowAdmin,
  onShowCreate,
  onShowCredits,
}) {
  const fieldId = useId();
  const isPhone = useMediaQuery(PHONE_QUERY);
  const fileInputRef = useRef(null);
  const previewUrlRef = useRef('');
  const user = auth?.user;
  const token = auth?.token;
  const isAdmin = isAdminRole(user?.role);
  const { availability, error: modelsError, refresh: refreshModels } = useModelAvailability(token);
  const [name, setName] = useState(user?.name || '');
  const [avatarPreview, setAvatarPreview] = useState(user?.avatarUrl || '');
  const [uploadingAvatar, setUploadingAvatar] = useState(false);
  const [avatarStatus, setAvatarStatus] = useState(null);
  const [savingName, setSavingName] = useState(false);
  const [nameStatus, setNameStatus] = useState(null);
  const [settings, setSettings] = useState(null);
  const [settingsError, setSettingsError] = useState('');
  const [usage, setUsage] = useState(null);
  const [usageError, setUsageError] = useState('');
  const [logins, setLogins] = useState(null);
  const [loginsError, setLoginsError] = useState('');
  const [folders, setFolders] = useState(null);
  const [foldersError, setFoldersError] = useState('');
  const [loadRevision, setLoadRevision] = useState(0);
  const nativeAndroid = isNativeAndroid();
  const nativeDesktop = isNativeDesktop();
  const realDesktopHost = nativeDesktop && isRealDesktopHost();
  const isNativeClient = nativeAndroid || nativeDesktop;
  const [nativeInfo, setNativeInfo] = useState(null);
  const [shortcutStatus, setShortcutStatus] = useState(null);
  const [desktopPrefs, setDesktopPrefs] = useState({ closeToTray: false, autoCheckUpdates: true });
  const [shortcutBusy, setShortcutBusy] = useState(false);
  const [prefsBusy, setPrefsBusy] = useState(false);
  const [serverSheetOpen, setServerSheetOpen] = useState(false);
  const [updateSnapshot, setUpdateSnapshot] = useState(() => getLastUpdateCheck());
  const [checkingUpdate, setCheckingUpdate] = useState(false);
  const [updateCheckMessage, setUpdateCheckMessage] = useState(null);
  // Section cards are replaced once settings load; watch the new elements.
  const [activeSection, setActiveSection] = useActiveSection(Boolean(settings));

  useEffect(() => {
    if (!isNativeClient) return undefined;
    getNativeAppInfo().then(setNativeInfo).catch(() => {});
    const unsubUpdate = subscribeLastUpdateCheck(setUpdateSnapshot);
    let unsubShortcut = () => {};
    if (realDesktopHost) {
      desktopGetShortcutStatus().then(setShortcutStatus).catch(() => {});
      desktopGetPreferences().then(setDesktopPrefs).catch(() => {});
      unsubShortcut = onDesktopShortcutChange((st) => {
        if (st) setShortcutStatus(st);
      });
    }
    return () => {
      unsubUpdate();
      unsubShortcut();
    };
  }, [isNativeClient, realDesktopHost]);

  async function handleCheckAppUpdate() {
    if (!isNativeClient || checkingUpdate) return;
    setCheckingUpdate(true);
    setUpdateCheckMessage(null);
    try {
      const result = await checkForNativeUpdate({ force: true });
      setUpdateSnapshot(result);
      if (result.hasUpdate && result.latest) {
        openUpdateDialog(result);
      } else if (result.ota?.hasUpdate && result.ota?.latest) {
        triggerOtaUpdate(result.ota);
        setUpdateCheckMessage({
          tone: 'ok',
          text: `发现新热更新（${result.ota.latest.label || `热更 #${result.ota.latest.bundleVersion}`}），正在后台准备并提示刷新…`,
        });
      } else {
        const versionLabel = result.currentVersionName || nativeInfo?.versionName || '1.0.0';
        const webSuffix = result.localWebLabel
          ? ` · ${result.localWebLabel}`
          : (result.currentWebVersion > 0 ? ` · 热更 #${result.currentWebVersion}` : '');
        const message = (result.available || result.ota?.available || result.localDevAvailable)
          ? `当前已是最新版本（v${versionLabel}${webSuffix}）`
          : '服务器暂未发布新版本，当前已是最新状态。';
        setUpdateCheckMessage({ tone: 'ok', text: message });
        await showNativeToast(message);
      }
    } catch (cause) {
      const message = cause?.message || '检查更新失败，请检查网络连接后重试。';
      setUpdateCheckMessage({ tone: 'error', text: message });
    } finally {
      setCheckingUpdate(false);
    }
  }

  async function handlePlaceShortcut() {
    if (!realDesktopHost || shortcutBusy) return;
    setShortcutBusy(true);
    setUpdateCheckMessage(null);
    try {
      const next = await desktopCreateShortcut({ includeStartMenu: true });
      setShortcutStatus(next);
      const msg = '已在桌面和开始菜单创建 Dreamina Studio 快捷方式。';
      setUpdateCheckMessage({ tone: 'ok', text: msg });
      await showNativeToast(msg);
    } catch (cause) {
      setUpdateCheckMessage({ tone: 'error', text: cause?.message || '创建桌面快捷方式失败。' });
    } finally {
      setShortcutBusy(false);
    }
  }

  async function handleRemoveShortcut() {
    if (!realDesktopHost || shortcutBusy) return;
    setShortcutBusy(true);
    setUpdateCheckMessage(null);
    try {
      const next = await desktopRemoveShortcut();
      setShortcutStatus(next);
      setUpdateCheckMessage({ tone: 'ok', text: '已移除桌面快捷方式。' });
    } catch (cause) {
      setUpdateCheckMessage({ tone: 'error', text: cause?.message || '移除桌面快捷方式失败。' });
    } finally {
      setShortcutBusy(false);
    }
  }

  async function handleToggleDesktopPref(changes) {
    if (!realDesktopHost || prefsBusy) return;
    setPrefsBusy(true);
    try {
      const next = await desktopSetPreferences(changes);
      setDesktopPrefs((prev) => ({ ...prev, ...next }));
    } catch (cause) {
      setUpdateCheckMessage({ tone: 'error', text: cause?.message || '保存桌面端偏好失败。' });
    } finally {
      setPrefsBusy(false);
    }
  }

  useEffect(() => () => {
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const load = (path, onData, onError) => apiRequest(path, {
      authToken: token, signal, requestPolicy: { timeoutMs: 12000 },
    }).then((data) => {
      if (signal.aborted) return;
      onError('');
      onData(data);
    }).catch((cause) => { if (!signal.aborted) onError(cause.message); });
    load('/auth/me/settings', (data) => setSettings(data && typeof data === 'object' ? data : {}), setSettingsError);
    load('/auth/me/usage', (data) => {
      if (data?.month && data?.total && data?.storage) setUsage(data);
      else setUsageError('创作数据暂时无法读取，请稍后刷新');
    }, setUsageError);
    load('/auth/me/logins', (data) => setLogins(Array.isArray(data) ? data : []), setLoginsError);
    load('/agent/folders', (data) => setFolders(Array.isArray(data?.folders) ? data.folders : []), setFoldersError);
    return () => controller.abort();
  }, [token, loadRevision]);

  const saveSettings = useCallback(async (changes) => {
    const next = await apiRequest('/auth/me/settings', {
      method: 'PATCH',
      authToken: token,
      body: JSON.stringify(changes),
    });
    const saved = Object.fromEntries(Object.keys(changes).map((key) => [key, next[key]]));
    setSettings((current) => current ? { ...current, ...saved } : next);
    return next;
  }, [token]);

  async function updateProfile(body) {
    const request = () => apiRequest('/auth/me', {
      method: 'PATCH',
      authToken: token,
      body: JSON.stringify(body),
    });
    if (body.newPassword) return onChangeCredentials(request);
    const nextAuth = await request();
    onAuthUpdated(nextAuth);
    return nextAuth;
  }

  async function revokeOtherSessions() {
    await onChangeCredentials(() => apiRequest('/auth/revoke-sessions', { method: 'POST', authToken: token }));
  }

  async function handleAvatarChange(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file) return;
    if (!AVATAR_TYPES.has(file.type)) {
      setAvatarStatus({ tone: 'error', text: '头像仅支持 JPG、PNG 或 WebP 图片。' });
      return;
    }
    if (file.size > MAX_AVATAR_BYTES) {
      setAvatarStatus({ tone: 'error', text: '头像不能超过 5 MB。' });
      return;
    }
    if (previewUrlRef.current) URL.revokeObjectURL(previewUrlRef.current);
    previewUrlRef.current = URL.createObjectURL(file);
    setAvatarPreview(previewUrlRef.current);
    setUploadingAvatar(true);
    setAvatarStatus(null);
    try {
      const body = new FormData();
      body.append('avatar', file, file.name);
      const nextAuth = await apiRequest('/auth/me/avatar', { method: 'POST', authToken: token, body });
      onAuthUpdated(nextAuth);
      setAvatarPreview(nextAuth.user.avatarUrl || previewUrlRef.current);
      setAvatarStatus({ tone: 'success', text: '头像已更新' });
    } catch (requestError) {
      setAvatarPreview(user?.avatarUrl || '');
      setAvatarStatus({ tone: 'error', text: requestError.message });
    } finally {
      setUploadingAvatar(false);
    }
  }

  async function handleNameSubmit(event) {
    event.preventDefault();
    const nextName = name.trim();
    if (Array.from(nextName).length < 2) {
      setNameStatus({ tone: 'error', text: '昵称至少需要 2 个字符。' });
      return;
    }
    setSavingName(true);
    setNameStatus(null);
    try {
      const nextAuth = await updateProfile({ name: nextName });
      setName(nextAuth.user.name || nextName);
      setNameStatus({ tone: 'success', text: '昵称已保存' });
    } catch (requestError) {
      setNameStatus({ tone: 'error', text: requestError.message });
    } finally {
      setSavingName(false);
    }
  }

  function scrollToSection(sectionId) {
    setActiveSection(sectionId);
    const target = document.getElementById(sectionId);
    if (!target) return;
    const reduced = motionReduced();
    target.scrollIntoView({ behavior: reduced ? 'auto' : 'smooth', block: 'start' });
  }

  function openAssetLibrary() {
    if (nativeDesktop) {
      // The library's 返回 goes back to this page.
      stashProfileAssetsReturn(auth?.user?.id);
      requestDesktopAssets();
      onShowCreate();
      return;
    }
    requestMobileView('assets');
    try {
      if (!isPhone) window.localStorage.setItem(ASSETS_OPEN_STORAGE_KEY, '1');
    } catch {
      // Storage may be unavailable; the library button is in the workspace header.
    }
    onShowCreate();
  }

  const displayName = user?.name || '账户';
  const initial = Array.from(displayName)[0] || 'D';
  const nameChanged = name.trim() !== (user?.name || '');
  const nameId = `${fieldId}-name`;

  return (
    <div className={`workspace-shell profile-shell ${isPhone ? 'has-mobile-tabbar' : ''}`}>
      <header className="app-header">
        <button className="brand-mark workspace-brand profile-brand" type="button" onClick={onShowCreate}>
          <img className="brand-logo-image" src="/dreamina-logo-192.png" alt="" />
          <span className="workspace-brand-copy">
            <strong>梦之镜</strong>
            <small>PERSONAL CENTER</small>
          </span>
        </button>
        <div className="header-actions">
          <ThemeToggle />
          <NotificationCenter auth={auth} />
          <button className="credit-header-button" type="button" onClick={onShowCredits} title="打开积分中心">
            <Coins size={16} />
            <span>剩余积分</span>
            <strong>{formatNumber(user?.creditBalance ?? 0, '0')}</strong>
          </button>
          <button className="icon-text-button workspace-back-button" type="button" onClick={onShowCreate}>
            <ArrowLeft size={16} />
            返回创作台
          </button>
          {isAdmin ? (
            <button className="icon-text-button workspace-admin-button" type="button" onClick={onShowAdmin}>
              <Shield size={16} />
              管理后台
            </button>
          ) : null}
          <button className="icon-button" title="退出登录" aria-label="退出登录" type="button" onClick={onLogout}>
            <LogOut size={18} />
          </button>
        </div>
      </header>

      <main className="profile-page">
        <aside className="profile-aside">
          <section className="profile-card profile-summary" aria-label="账户概览">
            <button
              aria-label="更换头像"
              className="profile-avatar"
              disabled={uploadingAvatar}
              onClick={() => fileInputRef.current?.click()}
              title="更换头像（JPG、PNG 或 WebP，不超过 5 MB）"
              type="button"
            >
              {avatarPreview ? <img alt="" src={avatarPreview} /> : <span aria-hidden="true">{initial}</span>}
              <i className="profile-avatar-badge" aria-hidden="true">
                {uploadingAvatar ? <Loader2 className="spin" size={14} /> : <Camera size={14} />}
              </i>
            </button>
            <input
              accept="image/jpeg,image/png,image/webp"
              hidden
              onChange={handleAvatarChange}
              ref={fileInputRef}
              type="file"
            />
            <h1>{displayName}</h1>
            <p className="profile-email">{user?.email}</p>
            <span className={`profile-role${isAdmin ? ' is-admin' : ''}`}>
              {roleDisplayLabel(user?.role, { userLabel: '创作者' })}
            </span>
            {avatarStatus ? <StatusLine status={avatarStatus} /> : null}
            <dl className="profile-facts">
              <div>
                <dt>可用积分</dt>
                <dd>
                  <strong>{formatNumber(user?.creditBalance ?? 0, '0')}</strong>
                  <button type="button" onClick={onShowCredits}>充值<ChevronRight size={14} /></button>
                </dd>
              </div>
              <div>
                <dt>本月消耗</dt>
                <dd>{usage ? `${formatNumber(usage.month.creditsSpent, '0')} 积分` : '—'}</dd>
              </div>
              <div>
                <dt>注册时间</dt>
                <dd>{formatJoinDate(user?.createdAt) || '—'}</dd>
              </div>
            </dl>
          </section>

          <nav className="profile-card profile-nav" aria-label="个人中心分区">
            {(isNativeClient ? [...SECTIONS, { id: 'profile-app-server', label: nativeDesktop ? '桌面端与更新' : '服务器', icon: Server }] : SECTIONS).map(({ id, label, icon: Icon }) => (
              <button
                aria-current={activeSection === id ? 'true' : undefined}
                key={id}
                onClick={() => scrollToSection(id)}
                type="button"
              >
                <Icon size={16} />
                {label}
              </button>
            ))}
          </nav>
        </aside>

        <div className="profile-content">
          {settingsError || usageError || loginsError || foldersError || (!availability && modelsError) ? (
            <div className="profile-card profile-retry" role="alert">
              <span>部分资料未能更新，已填写的内容会保留。</span>
              <button className="profile-secondary" type="button" onClick={() => {
                setLoadRevision((current) => current + 1);
                if (!availability && modelsError) refreshModels().catch(() => {});
              }}>重新读取</button>
            </div>
          ) : null}
          <ProfileUsageCard error={usageError} id="profile-usage" onOpenLibrary={openAssetLibrary} usage={usage} />

          <ProfileSection
            description="点击头像即可更换头像。"
            id="profile-basic"
            onSubmit={handleNameSubmit}
            title="基本资料"
          >
            <SettingRow htmlFor={nameId} hint="2–80 个字符" label="昵称">
              <input
                autoComplete="nickname"
                id={nameId}
                maxLength={80}
                onChange={(event) => { setNameStatus(null); setName(event.target.value); }}
                readOnly={savingName}
                value={name}
              />
            </SettingRow>
            <SettingRow hint="用于登录，暂不支持修改" label="登录邮箱">
              <div className="profile-readonly">
                <span>{user?.email}</span>
                {user?.emailVerifiedAt ? <em>已验证</em> : null}
              </div>
            </SettingRow>
            <SaveFooter busy={savingName} disabled={!nameChanged} status={nameStatus} />
          </ProfileSection>

          {settings && availability ? (
            <CreationDefaultsCard
              availability={availability}
              defaults={settings.creationDefaults}
              directorDefaults={settings.directorDefaults}
              folders={folders}
              id="profile-creation"
              isAdmin={isAdmin}
              onSave={saveSettings}
            />
          ) : (
            <ProfileSection id="profile-creation" title="创作偏好">
              <p className={`profile-loading${settingsError ? ' is-error' : ''}`} role={settingsError ? 'alert' : 'status'}>
                {settingsError || (modelsError ? '模型列表读取失败，请重试。' : <><Loader2 className="spin" size={15} />正在读取设置</>)}
              </p>
            </ProfileSection>
          )}
          <DownloadLocationCard id="profile-downloads" key={user?.id} userId={user?.id} />
          <MotionSettingCard id="profile-motion" />
          {settings ? (
            <NotificationSettingsCard id="profile-notifications" onSave={saveSettings} settings={settings} />
          ) : (
            <ProfileSection id="profile-notifications" title="通知设置">
              <p className={`profile-loading${settingsError ? ' is-error' : ''}`}>
                {settingsError || '正在读取设置'}
              </p>
            </ProfileSection>
          )}

          <PasswordCard id="profile-password" onUpdate={updateProfile} />
          <TwoFactorCard auth={auth} id="profile-2fa" onChangeCredentials={onChangeCredentials} />
          <DevicesCard error={loginsError} id="profile-devices" logins={logins} onRevoke={revokeOtherSessions} />
          {isNativeClient ? (
            <ProfileSection
              description={nativeDesktop
                ? '当前为 Windows 桌面客户端。可在此检查更新、将快捷方式放到桌面，或切换连接的后端服务器。'
                : '当前为 Android 原生客户端。可在此切换线上服务器、本地开发后端或自定义局域网地址。'}
              id="profile-app-server"
              title={nativeDesktop ? '桌面客户端与自动更新' : '客户端与服务器'}
            >
              <SettingRow hint="支持线上服务与本地调试无缝切换" label="当前后端地址">
                <div className="profile-readonly">
                  <code>{nativeInfo?.serverUrl || 'https://dreamer3.com'}</code>
                  <button
                    className="profile-secondary"
                    onClick={() => setServerSheetOpen(true)}
                    type="button"
                  >
                    <Server size={14} />
                    切换服务器
                  </button>
                </div>
              </SettingRow>
              <SettingRow
                hint={nativeDesktop
                  ? '支持秒级热更新与整包自动替换重启'
                  : '日常更新支持秒级无感热更新，底层升级支持应用内直装'}
                label="客户端版本"
              >
                <div>
                  <div className="profile-readonly">
                    <span>
                      {nativeDesktop ? 'Windows' : 'Android'} v{nativeInfo?.versionName || (nativeDesktop ? '1.1.0' : '1.0.0')}
                      {nativeInfo?.versionCode ? ` (Build ${nativeInfo.versionCode})` : ''}
                      {nativeInfo?.webVersion > 0 ? ` · 热更 #${nativeInfo.webVersion}` : ''}
                    </span>
                    {updateSnapshot?.hasUpdate && updateSnapshot?.latest ? (
                      <span className="profile-update-badge">
                        新版本 v{updateSnapshot.latest.versionName}
                      </span>
                    ) : updateSnapshot?.ota?.hasUpdate && updateSnapshot?.ota?.latest ? (
                      <span className="profile-update-badge">
                        有热更新
                      </span>
                    ) : null}
                    <button
                      className="profile-secondary"
                      disabled={checkingUpdate}
                      onClick={() => void handleCheckAppUpdate()}
                      type="button"
                    >
                      {checkingUpdate ? <Loader2 className="spin" size={14} /> : <RefreshCw size={14} />}
                      {checkingUpdate
                        ? '正在检查…'
                        : ((updateSnapshot?.hasUpdate || updateSnapshot?.ota?.hasUpdate) ? '立即更新' : '检查更新')}
                    </button>
                  </div>
                  {updateCheckMessage ? (
                    <p
                      className={`profile-update-status${updateCheckMessage.tone === 'error' ? ' is-error' : ''}`}
                      role={updateCheckMessage.tone === 'error' ? 'alert' : 'status'}
                    >
                      {updateCheckMessage.text}
                    </p>
                  ) : null}
                </div>
              </SettingRow>
              {realDesktopHost ? (
                <>
                  <SettingRow hint="将客户端安装到本地程序目录并在桌面和开始菜单生成图标" label="桌面快捷方式">
                    <div className="profile-readonly">
                      <span>{shortcutStatus?.desktopExists ? '已放到桌面' : '尚未创建桌面快捷方式'}</span>
                      <button
                        className="profile-secondary"
                        disabled={shortcutBusy}
                        onClick={() => void handlePlaceShortcut()}
                        type="button"
                      >
                        <MonitorDown size={14} />
                        {shortcutStatus?.desktopExists ? '重新放到桌面' : '一键放到桌面'}
                      </button>
                      {shortcutStatus?.desktopExists ? (
                        <button
                          className="profile-link-button"
                          disabled={shortcutBusy}
                          onClick={() => void handleRemoveShortcut()}
                          type="button"
                        >
                          移除桌面快捷方式
                        </button>
                      ) : null}
                    </div>
                  </SettingRow>
                  <SettingRow hint="启动及恢复窗口时自动检查客户端更新与热更新" label="自动获取更新">
                    <Switch
                      checked={desktopPrefs.autoCheckUpdates !== false}
                      disabled={prefsBusy}
                      label="自动获取更新"
                      onChange={(checked) => void handleToggleDesktopPref({ autoCheckUpdates: checked })}
                    />
                  </SettingRow>
                  <SettingRow hint="开启后点击右上角关闭按钮会收起到系统托盘继续运行" label="关闭窗口最小化到托盘">
                    <Switch
                      checked={Boolean(desktopPrefs.closeToTray)}
                      disabled={prefsBusy}
                      label="关闭窗口最小化到托盘"
                      onChange={(checked) => void handleToggleDesktopPref({ closeToTray: checked })}
                    />
                  </SettingRow>
                </>
              ) : null}
            </ProfileSection>
          ) : null}
        </div>
      </main>
      {isNativeClient ? (
        <ServerConfigSheet
          open={serverSheetOpen}
          onClose={() => setServerSheetOpen(false)}
          onSaved={(next) => {
            setNativeInfo((prev) => ({ ...(prev || {}), ...next }));
            // Switching backend environments invalidates the previous server's token cleanly.
            if (next?.serverUrl && nativeInfo?.serverUrl && next.serverUrl !== nativeInfo.serverUrl) {
              onLogout();
            }
          }}
        />
      ) : null}
      {isPhone ? (
        <PageMobileTabBar
          onShowCreate={onShowCreate}
          onShowMe={() => window.scrollTo({ top: 0, behavior: motionReduced() ? 'auto' : 'smooth' })}
        />
      ) : null}
    </div>
  );
}
