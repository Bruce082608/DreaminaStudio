import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BadgeCheck,
  CircleOff,
  Clock3,
  Loader2,
  LogIn,
  Plus,
  RefreshCw,
  ServerCog,
  ShieldCheck,
  ToggleLeft,
  ToggleRight,
  Workflow,
} from 'lucide-react';
import { apiBlobRequest } from '../utils/api';
import '../styles/jimeng-accounts.css';

const loginLabels = {
  not_logged_in: '未登录',
  logging_in: '等待扫码',
  logged_in: '已登录',
  login_failed: '登录失败',
};

const dispatchLabels = {
  disabled: '已停用',
  logging_in: '登录中',
  busy: '执行中',
  idle: '空闲',
  offline: '不可调度',
};

function formatPoolTime(value) {
  if (!Number.isFinite(Number(value))) return '暂无';
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(Number(value) * 1000));
}

function SummaryCard({ icon: Icon, label, value, tone = '' }) {
  return (
    <article className={`jimeng-pool-summary-card ${tone}`}>
      <span><Icon size={16} />{label}</span>
      <strong>{value}</strong>
    </article>
  );
}

export default function JimengAccountsPanel({
  actionKey,
  authToken,
  error,
  message,
  onCreate,
  onHealth,
  onLogin,
  onRefresh,
  onToggle,
  pool,
}) {
  const [displayName, setDisplayName] = useState('');
  const [region, setRegion] = useState('cn');
  const [qrUrls, setQrUrls] = useState({});
  const qrUrlsRef = useRef({});
  const accounts = Array.isArray(pool?.accounts) ? pool.accounts : [];
  const summary = pool?.summary || {};
  const loggingKey = accounts
    .filter((account) => account.login?.running)
    .map((account) => `${account.id}@${account.login?.startedAt || 0}`)
    .join('|');

  useEffect(() => {
    if (!loggingKey) {
      Object.values(qrUrlsRef.current).forEach((entry) => URL.revokeObjectURL(entry.url));
      qrUrlsRef.current = {};
      return undefined;
    }
    let cancelled = false;
    const loggingSessions = loggingKey
      .split('|')
      .map((session) => {
        const [accountId, sessionKey] = session.split('@');
        return { accountId, sessionKey };
      })
      .filter((session) => session.accountId);

    async function refreshQrCodes() {
      await Promise.all(loggingSessions.map(async ({ accountId, sessionKey }) => {
        try {
          const blob = await apiBlobRequest(
            `/admin/jimeng/accounts/${encodeURIComponent(accountId)}/login-qr?t=${Date.now()}`,
            { authToken },
          );
          if (cancelled) return;
          const nextUrl = URL.createObjectURL(blob);
          const previousUrl = qrUrlsRef.current[accountId]?.url;
          if (previousUrl) URL.revokeObjectURL(previousUrl);
          qrUrlsRef.current = {
            ...qrUrlsRef.current,
            [accountId]: { url: nextUrl, sessionKey },
          };
          setQrUrls(qrUrlsRef.current);
        } catch {
          // The helper needs a moment to open Chrome and render the first QR code.
        }
      }));
    }

    refreshQrCodes();
    const timer = window.setInterval(refreshQrCodes, 1800);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
      Object.values(qrUrlsRef.current).forEach((entry) => URL.revokeObjectURL(entry.url));
      qrUrlsRef.current = {};
    };
  }, [authToken, loggingKey]);

  async function handleCreate(event) {
    event.preventDefault();
    const name = displayName.trim();
    if (!name) return;
    const created = await onCreate({ displayName: name, region });
    if (created) setDisplayName('');
  }

  return (
    <section className="admin-panel jimeng-pool-panel">
      <div className="section-heading jimeng-pool-heading">
        <span><ServerCog size={18} />即梦账号池</span>
        <div>
          <small>{summary.available ?? 0} 个账号可接单，当前 {summary.active ?? 0} 个任务执行中</small>
          <button disabled={actionKey === 'refresh'} onClick={onRefresh} type="button">
            <RefreshCw className={actionKey === 'refresh' ? 'spin' : ''} size={14} />
            刷新
          </button>
        </div>
      </div>

      <div className="jimeng-pool-summary">
        <SummaryCard icon={ServerCog} label="账号总数" value={summary.total ?? 0} />
        <SummaryCard icon={BadgeCheck} label="当前可用" tone="good" value={summary.available ?? 0} />
        <SummaryCard icon={Workflow} label="执行中" tone="active" value={summary.busy ?? 0} />
        <SummaryCard icon={Clock3} label="等待扫码" value={summary.loggingIn ?? 0} />
        <SummaryCard icon={CircleOff} label="不可调度" tone="warning" value={summary.offline ?? 0} />
        <SummaryCard
          icon={ShieldCheck}
          label="可用并发"
          tone="primary"
          value={`${summary.availableConcurrency ?? 0}/${summary.totalConcurrency ?? 0}`}
        />
      </div>

      <form className="jimeng-account-create" onSubmit={handleCreate}>
        <label>
          <span>新增账号栏位</span>
          <input
            maxLength={80}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder="例如：即梦高级账号 02"
            value={displayName}
          />
        </label>
        <label>
          <span>账号区域</span>
          <select onChange={(event) => setRegion(event.target.value)} value={region}>
            <option value="cn">中国大陆</option>
            <option value="hk">中国香港</option>
            <option value="sg">新加坡</option>
            <option value="jp">日本</option>
            <option value="us">美国</option>
          </select>
        </label>
        <button disabled={!displayName.trim() || actionKey === 'create'} type="submit">
          {actionKey === 'create' ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}
          创建栏位
        </button>
      </form>

      {error ? <div className="jimeng-pool-notice error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
      {message ? <div className="jimeng-pool-notice success" role="status"><BadgeCheck size={15} />{message}</div> : null}

      <div className="jimeng-account-rows">
        {accounts.length === 0 ? (
          <div className="jimeng-pool-empty">
            <ServerCog size={24} />
            <strong>账号池还是空的</strong>
            <span>创建第一个栏位后，点击登录并扫码即可加入号池。</span>
          </div>
        ) : accounts.map((account) => {
          const loginAction = actionKey === `${account.id}:login`;
          const healthAction = actionKey === `${account.id}:health`;
          const toggleAction = actionKey === `${account.id}:toggle`;
          const qrEntry = qrUrls[account.id];
          const currentQrUrl = qrEntry?.sessionKey === String(account.login?.startedAt || 0)
            ? qrEntry.url
            : '';
          return (
            <article className={`jimeng-account-row ${account.enabled ? '' : 'disabled'}`} key={account.id}>
              <div className="jimeng-account-row-main">
                <div className="jimeng-account-identity">
                  <span className={`jimeng-dispatch-dot ${account.dispatchState}`} />
                  <div>
                    <strong>{account.displayName}</strong>
                    <small>{account.id} · {account.region.toUpperCase()} 区</small>
                  </div>
                </div>
                <div className="jimeng-account-statuses">
                  <em className={`jimeng-state-pill ${account.dispatchState}`}>
                    {dispatchLabels[account.dispatchState] || account.dispatchState}
                  </em>
                  <em className={`jimeng-state-pill login-${account.loginState}`}>
                    {loginLabels[account.loginState] || account.loginState}
                  </em>
                </div>
                <div className="jimeng-account-metrics">
                  <span><small>任务槽</small><strong>{account.active ?? 0}/{account.maxConcurrency ?? 1}</strong></span>
                  <span><small>登录令牌</small><strong>{account.tokenCount ?? 0}</strong></span>
                  <span><small>即梦积分</small><strong>{account.totalCredit ?? '待同步'}</strong></span>
                  <span><small>累计完成</small><strong>{account.completed ?? 0}</strong></span>
                  <span><small>最近使用</small><strong>{formatPoolTime(account.lastUsedAt)}</strong></span>
                </div>
                <div className="jimeng-account-actions">
                  <button
                    disabled={loginAction}
                    onClick={() => onLogin(account.id, Boolean(account.login?.running))}
                    type="button"
                  >
                    {loginAction
                      ? <Loader2 className="spin" size={15} />
                      : account.login?.running
                        ? <RefreshCw size={15} />
                        : <LogIn size={15} />}
                    {account.login?.running
                      ? '重新获取'
                      : account.loginState === 'logged_in' ? '重新登录' : '登录'}
                  </button>
                  <button disabled={healthAction || account.login?.running} onClick={() => onHealth(account.id)} type="button">
                    <RefreshCw className={healthAction ? 'spin' : ''} size={15} />
                    检测
                  </button>
                  <button
                    className={account.enabled ? 'danger' : 'enable'}
                    disabled={toggleAction}
                    onClick={() => onToggle(account.id, !account.enabled)}
                    type="button"
                  >
                    {account.enabled ? <ToggleRight size={17} /> : <ToggleLeft size={17} />}
                    {account.enabled ? '停用' : '启用'}
                  </button>
                </div>
              </div>

              <div className="jimeng-account-foot">
                <span>最近检测：{formatPoolTime(account.lastHealthAt)}</span>
                <span>连续失败：{account.consecutiveFailures ?? 0}</span>
                {Number(account.cooldownSeconds) > 0 ? <span>冷却 {Math.ceil(account.cooldownSeconds)} 秒</span> : null}
                {!account.enabled && Number(account.active) > 0 ? <strong>已停止接收新任务，当前任务完成后释放</strong> : null}
              </div>

              {account.lastError ? (
                <div className="jimeng-account-error"><AlertTriangle size={14} />{account.lastError}</div>
              ) : null}

              {account.login?.running ? (
                <div className="jimeng-login-session" role="status">
                  <div>
                    <Loader2 className="spin" size={18} />
                    <span>
                      <strong>即梦 CLI 登录程序正在运行</strong>
                      <small>请使用抖音 App 扫描右侧二维码。若二维码长时间未出现，可点击“重新获取”。</small>
                    </span>
                  </div>
                  {currentQrUrl
                    ? <img alt={`${account.displayName} 登录二维码`} src={currentQrUrl} />
                    : <div className="jimeng-qr-wait"><Loader2 className="spin" size={20} />正在打开抖音授权页</div>}
                </div>
              ) : null}
            </article>
          );
        })}
      </div>
    </section>
  );
}
