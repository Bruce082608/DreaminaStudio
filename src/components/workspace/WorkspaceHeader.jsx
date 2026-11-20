import { Bot, Coins, Images, Lightbulb } from 'lucide-react';
import BrandLogo from '../BrandLogo';
import NotificationCenter from '../NotificationCenter';
import { formatNumber } from '../../utils/formatters';
import { WorkspaceAccountMenu } from './WorkspaceControls';

/** Sticky top bar: brand, the two panel toggles, notifications, credits and account. */
export default function WorkspaceHeader({
  agentOpen,
  assetsOpen,
  auth,
  creditBalance,
  onLogout,
  onNotification,
  onPreloadAgent,
  onShowAdmin,
  onShowCredits,
  onShowProfile,
  onToggleAgent,
  onToggleAssets,
  onOpenInspiration,
  serviceState,
  serviceStateLabel,
}) {
  return (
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
            role="status"
            title={serviceStateLabel}
          />
        ) : null}
      </div>
      <div className="header-actions">
        <div className="header-panel-toggles" role="group" aria-label="侧边面板">
          <button aria-label="找灵感" className="header-toggle" onClick={onOpenInspiration} title="找灵感" type="button">
            <Lightbulb size={16} />
            <span>找灵感</span>
          </button>
          <button
            aria-label={assetsOpen ? '收起资产库' : '打开资产库'}
            aria-pressed={assetsOpen}
            className={`header-toggle asset-header-button ${assetsOpen ? 'active' : ''}`}
            onClick={onToggleAssets}
            title={assetsOpen ? '收起资产库' : '打开资产库'}
            type="button"
          >
            <Images size={16} />
            <span>资产库</span>
          </button>
          <button
            aria-label={agentOpen ? '收起 AI 导演' : '打开 AI 导演'}
            aria-pressed={agentOpen}
            className={`header-toggle agent-header-button ${agentOpen ? 'active' : ''}`}
            onClick={onToggleAgent}
            // Start fetching the sidebar on hover so the first open slides in without a hitch.
            onFocus={onPreloadAgent}
            onPointerEnter={onPreloadAgent}
            title={agentOpen ? '收起 AI 导演' : '打开 AI 导演'}
            type="button"
          >
            <Bot size={16} />
            <span>AI 导演</span>
          </button>
        </div>
        <NotificationCenter auth={auth} onNotification={onNotification} />
        <button
          aria-label={`积分中心，当前 ${formatNumber(creditBalance, '0')} 积分`}
          className="credit-header-button"
          onClick={onShowCredits}
          title="积分中心"
          type="button"
        >
          <Coins size={16} />
          <strong>{formatNumber(creditBalance, '0')}</strong>
          <span>积分</span>
        </button>
        <WorkspaceAccountMenu
          auth={auth}
          onLogout={onLogout}
          onShowAdmin={onShowAdmin}
          onShowProfile={onShowProfile}
        />
      </div>
    </header>
  );
}
