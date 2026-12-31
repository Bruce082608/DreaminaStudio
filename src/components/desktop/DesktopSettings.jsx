import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { CircleHelp, LogOut, MonitorDown, RefreshCw, Server, Settings, Shield, Type, UserRound } from 'lucide-react';
import usePresence from '../../hooks/usePresence';
import {
  desktopCreateShortcut, desktopGetAppInfo, desktopGetShortcutStatus, isMacDesktop, isRealDesktopHost, onDesktopShortcutChange,
} from '../../utils/desktopBridge';
import { checkForDesktopUpdate, getLastUpdateCheck, openUpdateDialog, subscribeLastUpdateCheck, triggerOtaUpdate } from '../../utils/appUpdater';
import { showNativeToast } from '../../utils/nativeBridge';
import { isAdminRole } from '../../utils/roles';
import { DESKTOP_TEXT_SIZE_OPTIONS, getDesktopTextSize, setDesktopTextSize } from '../../utils/desktopTextSize';
import ThemeToggle from '../ThemeToggle';

export default function DesktopSettings({
  placement = 'top',
  auth,
  serviceState,
  serviceStateLabel,
  onShowProfile,
  onShowAdmin,
  onOpenServerConfig,
  onOpenSupport,
  onLogout,
}) {
  const [open, setOpen] = useState(false);
  // A bottom menu is positioned from the trigger, so the rail's overflow
  // clip never cuts it off.
  const [anchor, setAnchor] = useState(null);
  const [textSize, setTextSize] = useState(getDesktopTextSize);
  const [appInfo, setAppInfo] = useState(null);
  const [shortcut, setShortcut] = useState(null);
  const [update, setUpdate] = useState(getLastUpdateCheck);
  const [checking, setChecking] = useState(false);
  const [placing, setPlacing] = useState(false);
  const rootRef = useRef(null);
  const buttonRef = useRef(null);
  const menuRef = useRef(null);
  const menu = usePresence(open, menuRef);
  const realHost = isRealDesktopHost();
  const macDesktop = isMacDesktop();
  const hasUpdate = Boolean(update?.hasUpdate || update?.ota?.hasUpdate);
  const versionLabel = appInfo?.versionName
    ? `v${appInfo.versionName}${appInfo.localWebLabel ? ` · ${appInfo.localWebLabel}` : ''}`
    : '';

  useLayoutEffect(() => {
    if (!open || placement !== 'bottom') return;
    const trigger = buttonRef.current;
    if (!trigger) return;
    const triggerRect = trigger.getBoundingClientRect();
    const railRect = trigger.closest('.dt-rail')?.getBoundingClientRect();
    setAnchor({
      left: Math.round((railRect?.left ?? triggerRect.left) + 10),
      bottom: Math.round(window.innerHeight - triggerRect.top + 8),
    });
  }, [open, placement]);

  useEffect(() => {
    let active = true;
    desktopGetAppInfo().then((info) => { if (active) setAppInfo(info); }).catch(() => {});
    if (realHost) {
      desktopGetShortcutStatus().then((status) => { if (active) setShortcut(status); }).catch(() => {});
    }
    const unsubscribeUpdate = subscribeLastUpdateCheck(setUpdate);
    const unsubscribeShortcut = onDesktopShortcutChange(setShortcut);
    return () => {
      active = false;
      unsubscribeUpdate();
      unsubscribeShortcut();
    };
  }, [realHost]);

  useEffect(() => {
    function handleKeyDown(event) {
      if (event.defaultPrevented) return;
      if (event.key === ',' && (event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey
        && !document.querySelector('dialog[open], [aria-modal="true"]')) {
        event.preventDefault();
        buttonRef.current?.focus();
        setOpen((current) => !current);
      } else if (event.key === 'Escape' && open) {
        event.preventDefault();
        setOpen(false);
        buttonRef.current?.focus();
      }
    }
    function handleOutside(event) {
      if (!rootRef.current?.contains(event.target)) setOpen(false);
    }
    document.addEventListener('keydown', handleKeyDown);
    if (open) document.addEventListener('pointerdown', handleOutside);
    return () => {
      document.removeEventListener('keydown', handleKeyDown);
      document.removeEventListener('pointerdown', handleOutside);
    };
  }, [open]);

  function run(action) {
    setOpen(false);
    buttonRef.current?.focus({ preventScroll: true });
    action();
  }

  async function checkUpdate() {
    setChecking(true);
    try {
      const result = await checkForDesktopUpdate({ force: true });
      setUpdate(result);
      if (result.hasUpdate && result.latest) {
        run(() => openUpdateDialog(result));
      } else if (result.ota?.hasUpdate && result.ota.latest) {
        run(() => triggerOtaUpdate(result.ota));
      } else {
        const ver = result.currentVersionName || appInfo?.versionName || '1.1.0';
        const webSuffix = result.localWebLabel
          ? ` · ${result.localWebLabel}`
          : (result.currentWebVersion > 0 ? ` · 热更 #${result.currentWebVersion}` : '');
        await showNativeToast(`当前已是最新版本（v${ver}${webSuffix}）`);
      }
    } catch (error) {
      await showNativeToast(error?.message || '检查更新失败，请检查网络连接');
    } finally {
      setChecking(false);
    }
  }

  async function placeShortcut() {
    setPlacing(true);
    try {
      setShortcut(await desktopCreateShortcut({ includeStartMenu: true }));
      await showNativeToast('已在桌面和开始菜单创建 Dreamina Studio 快捷方式');
    } catch (error) {
      await showNativeToast(error?.message || '创建桌面快捷方式失败');
    } finally {
      setPlacing(false);
    }
  }

  return (
    <div className={`dt-settings dt-settings-${placement}`} ref={rootRef}>
      <button ref={buttonRef} type="button" className="dt-settings-trigger" aria-label="设置"
        title={hasUpdate ? '设置 · 有可用更新 (Ctrl+,)' : '设置 (Ctrl+,)'} aria-expanded={open} onClick={() => setOpen(!open)}>
        <Settings size={17} aria-hidden="true" />
        {hasUpdate ? <i className="dt-account-dot" aria-hidden="true" /> : null}
      </button>
      {menu.rendered ? (
        <section
          ref={menuRef}
          className="dt-menu dt-settings-panel"
          data-state={menu.state}
          inert={menu.closing || undefined}
          aria-label="桌面设置"
          style={placement === 'bottom' && anchor ? { left: anchor.left, bottom: anchor.bottom } : undefined}
        >
          <h2>设置</h2>
          {onShowProfile ? (
            <button className="dt-menu-item" type="button" onClick={() => run(onShowProfile)}>
              <UserRound size={15} />账号与偏好
            </button>
          ) : null}
          <ThemeToggle labeled className="dt-menu-item" />
          <label className="dt-menu-item dt-settings-field">
            <Type size={15} aria-hidden="true" />
            <span className="dt-settings-item-label">界面字号</span>
            <select value={textSize} onChange={(event) => {
              const next = event.target.value;
              setTextSize(next);
              setDesktopTextSize(next);
            }}>
              {DESKTOP_TEXT_SIZE_OPTIONS.map(({ value, label }) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          {onOpenServerConfig ? (
            <button className="dt-menu-item" type="button" onClick={() => run(onOpenServerConfig)}>
              <Server size={15} /><span className="dt-settings-item-label">服务器连接</span>
              {serviceStateLabel ? (
                <small className="dt-settings-service" title={serviceStateLabel}>
                  <i className={`dt-rail-status is-${serviceState}`} aria-hidden="true" />
                  {serviceState === 'online' ? '在线' : serviceState === 'offline' ? '离线' : '连接中'}
                </small>
              ) : null}
            </button>
          ) : null}
          <button className="dt-menu-item" type="button" disabled={checking} onClick={() => void checkUpdate()}>
            <RefreshCw size={15} className={checking ? 'dt-spin' : ''} />
            <span className="dt-settings-item-label dt-settings-update">
              <span>{checking ? '正在检查更新…' : '检查更新'}</span>
              {versionLabel ? <small className="dt-settings-version" title={versionLabel}>{versionLabel}</small> : null}
            </span>
            {hasUpdate ? <em className="dt-menu-pill">有新版本</em> : null}
          </button>
          {realHost && !macDesktop ? (
            <button className="dt-menu-item" type="button" disabled={placing} onClick={() => void placeShortcut()}>
              <MonitorDown size={15} />{shortcut?.desktopExists ? '重新创建快捷方式' : '放到桌面'}
            </button>
          ) : null}
          {isAdminRole(auth?.user?.role) && onShowAdmin ? (
            <button className="dt-menu-item" type="button" onClick={() => run(onShowAdmin)}><Shield size={15} />管理后台</button>
          ) : null}
          {onOpenSupport ? (
            <button className="dt-menu-item" type="button" onClick={() => run(onOpenSupport)}><CircleHelp size={15} />联系技术支持</button>
          ) : null}
          {onLogout ? (
            <>
              <div className="dt-menu-sep" />
              <button className="dt-menu-item is-danger" type="button" onClick={() => run(onLogout)}><LogOut size={15} />退出登录</button>
            </>
          ) : null}
        </section>
      ) : null}
    </div>
  );
}
