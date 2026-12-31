import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  BadgeCheck,
  CircleOff,
  Clock3,
  Loader2,
  LogIn,
  Clapperboard,
  Plus,
  RefreshCw,
  ServerCog,
  ShieldCheck,
  ToggleLeft,
  ToggleRight,
  Trash2,
  Workflow,
} from 'lucide-react';
import { apiBlobRequest } from '../utils/api';
import '../styles/jimeng-accounts.css';

const loginLabels = {
  not_logged_in: '旧 CLI 未登录',
  logging_in: '旧 CLI 等待扫码',
  logged_in: '旧 CLI 已登录',
  login_failed: '旧 CLI 登录失败',
};

const officialLoginLabels = {
  not_logged_in: '官方 CLI 未授权',
  authorizing: '官方 CLI 授权中',
  logged_in: '官方 CLI 已授权',
  expired: '官方 CLI 授权过期',
};

// 即梦短剧 CLI（jimeng-novel）：新模型、样片转正片、视频超分都走这条通道。
const novelLoginLabels = {
  not_logged_in: '短剧 CLI 未授权',
  authorizing: '短剧 CLI 授权中',
  logged_in: '短剧 CLI 已授权',
  expired: '短剧 CLI 授权过期',
};

const dispatchLabels = {
  disabled: '已停用',
  logging_in: '登录中',
  busy: '执行中',
  idle: '空闲',
  offline: '不可调度',
};

function formatPoolTime(value) {
  if (!Number.isFinite(Number(value)) || Number(value) <= 0) return '暂无';
  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(Number(value) * 1000));
}

// Unfinished VIP-video / image tasks one account may hold upstream at once.
// The server lowers it after an upstream 1310 and restores it once quiet.
function formatParallelLimit(account) {
  const configured = account.parallelLimit;
  const learned = account.parallelLimits || {};
  if (configured == null && learned.video == null && learned.image == null) return '不限';
  const video = learned.video ?? configured ?? '不限';
  const image = learned.image ?? configured ?? '不限';
  return video === image ? String(video) : `视频 ${video} · 图片 ${image}`;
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
  mockMode,
  onCreate,
  onDelete,
  onHealth,
  onLogin,
  onNovelLogin,
  onOfficialLogin,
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
  const available = summary.dispatchable ?? summary.available ?? '—';
  const acting = Boolean(actionKey);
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

  function handleDelete(account) {
    const confirmed = window.confirm(
      `确认删除账号「${account.displayName}」？\n\n`
      + '删除后该栏位会从号池移除，服务器上保存的官方 CLI、短剧 CLI 与旧版登录凭证也会一并清除，无法恢复。',
    );
    if (confirmed) onDelete(account.id);
  }

  return (
    <section className="admin-panel jimeng-pool-panel">
      <div className="section-heading jimeng-pool-heading">
        <span><ServerCog size={18} />即梦账号池</span>
        <div>
          <small>{pool ? `${available} 个账号可接单，当前 ${summary.active ?? '—'} 个任务执行中` : '账号状态待同步'}</small>
          <button disabled={acting} onClick={onRefresh} type="button">
            <RefreshCw className={actionKey === 'refresh' ? 'spin' : ''} size={14} />
            刷新
          </button>
        </div>
      </div>

      {pool ? <div className="jimeng-pool-summary">
        <SummaryCard icon={ServerCog} label="账号总数" value={summary.total ?? 0} />
        <SummaryCard icon={BadgeCheck} label="当前可用" tone={available > 0 ? 'good' : ''} value={available} />
        <SummaryCard
          icon={ShieldCheck}
          label="官方 CLI 可用"
          tone={Number(summary.officialReady) > 0 ? 'good' : mockMode ? '' : 'warning'}
          value={summary.officialReady ?? 0}
        />
        <SummaryCard
          icon={Clapperboard}
          label="短剧 CLI 可用"
          tone={Number(summary.novelReady) > 0 ? 'good' : ''}
          value={summary.novelCliAvailable === false ? '未安装' : summary.novelReady ?? 0}
        />
        <SummaryCard icon={Workflow} label="忙碌账号" tone="active" value={summary.busy ?? 0} />
        <SummaryCard icon={Clock3} label="登录/授权中" value={summary.loggingIn ?? 0} />
        <SummaryCard icon={CircleOff} label="不可调度" tone="warning" value={summary.offline ?? 0} />
        <SummaryCard
          icon={ShieldCheck}
          label={mockMode ? '本地测试并发' : '普通模型可用并发'}
          tone="primary"
          value={`${summary.availableConcurrency ?? 0}/${summary.totalConcurrency ?? 0}`}
        />
      </div> : null}

      {mockMode ? (
        <div className="jimeng-pool-notice info" role="status">
          <ServerCog size={15} />当前为本地测试模式，模拟生成无需授权。切换到内置 CLI 前请核对账号状态。
        </div>
      ) : pool && Number(summary.officialReady) === 0 ? (
        <div className="jimeng-pool-notice warning" role="alert">
          <AlertTriangle size={15} />
          {summary.officialCliAvailable === false
            ? '服务器未安装官方 dreamina CLI，依赖官方授权的模型暂不可用。'
            : '暂无可用的官方授权账号。使用需要官方 CLI 的模型前，请先启用账号并完成下方的「官方授权」。'}
        </div>
      ) : null}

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
        <button disabled={!displayName.trim() || acting} type="submit">
          {actionKey === 'create' ? <Loader2 className="spin" size={16} /> : <Plus size={16} />}
          创建栏位
        </button>
      </form>

      {error ? <div className="jimeng-pool-notice error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
      {message ? <div className="jimeng-pool-notice success" role="status"><BadgeCheck size={15} />{message}</div> : null}

      <div className="jimeng-account-rows">
        {!pool ? null : accounts.length === 0 ? (
          <div className="jimeng-pool-empty">
            <ServerCog size={24} />
            <strong>账号池还是空的</strong>
            <span>创建第一个栏位后，按所用模型选择官方授权、短剧 CLI 授权或旧版登录。</span>
          </div>
        ) : accounts.map((account) => {
          const loginAction = actionKey === `${account.id}:login`;
          const officialAction = actionKey === `${account.id}:official-login`;
          const novelAction = actionKey === `${account.id}:novel-login`;
          const novelState = account.novelLoginState || 'not_logged_in';
          const healthAction = actionKey === `${account.id}:health`;
          const toggleAction = actionKey === `${account.id}:toggle`;
          const deleteAction = actionKey === `${account.id}:delete`;
          const accountBusy = Number(account.active) > 0 || Number(account.novelActive) > 0;
          const signingIn = account.login?.running || account.officialLogin?.running || account.novelLogin?.running;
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
                  <em className={`jimeng-state-pill official-${account.officialLoginState || 'not_logged_in'}`}>
                    {officialLoginLabels[account.officialLoginState] || `官方 CLI ${account.officialLoginState || '未授权'}`}
                  </em>
                  <em className={`jimeng-state-pill official-${novelState}`}>
                    {novelLoginLabels[novelState] || `短剧 CLI ${novelState}`}
                  </em>
                </div>
                <div className="jimeng-account-metrics">
                  <span><small>普通模型</small><strong>{account.serialActive ?? 0}/1</strong></span>
                  <span><small>VIP / 图片并发</small><strong>{account.parallelActive ?? 0}</strong></span>
                  <span title="每个账号同时在即梦官方未完成的 VIP 视频 / 图片任务上限。官方返回并发已满时会自动降低，空闲一段时间后逐步恢复。">
                    <small>VIP / 图片上限</small>
                    <strong>{formatParallelLimit(account)}</strong>
                  </span>
                  <span><small>旧版令牌</small><strong>{account.tokenCount ?? 0}</strong></span>
                  <span><small>官方积分</small><strong>{account.officialCredit ?? '待同步'}</strong></span>
                  <span>
                    <small>短剧 CLI 并发</small>
                    <strong>{account.novelActive ?? 0}{account.novelMaxConcurrency ? `/${account.novelMaxConcurrency}` : ''}</strong>
                  </span>
                  <span><small>短剧 CLI 积分</small><strong>{account.novelCredit ?? '待同步'}</strong></span>
                  <span><small>累计完成</small><strong>{(account.completed ?? 0) + (account.novelCompleted ?? 0)}</strong></span>
                  <span><small>最近使用</small><strong>{formatPoolTime(account.lastUsedAt)}</strong></span>
                </div>
                <div className="jimeng-account-actions">
                  <button
                    className="primary"
                    disabled={acting || account.login?.running || summary.officialCliAvailable === false}
                    title={summary.officialCliAvailable === false ? '服务器未安装官方 dreamina CLI' : undefined}
                    onClick={() => onOfficialLogin(
                      account.id,
                      Boolean(account.officialLogin?.running)
                        || account.officialLoginState === 'logged_in'
                        || account.officialLoginState === 'expired',
                    )}
                    type="button"
                  >
                    {officialAction
                      ? <Loader2 className="spin" size={15} />
                      : account.officialLogin?.running
                        ? <RefreshCw size={15} />
                        : <ShieldCheck size={15} />}
                    {account.officialLogin?.running
                      ? '重新获取授权链接'
                      : account.officialLoginState === 'logged_in'
                        ? '重新授权官方 CLI'
                        : '官方授权'}
                  </button>
                  <button
                    disabled={acting || summary.novelCliAvailable === false}
                    onClick={() => onNovelLogin(
                      account.id,
                      Boolean(account.novelLogin?.running) || novelState === 'logged_in' || novelState === 'expired',
                    )}
                    title={summary.novelCliAvailable === false ? '服务器未安装 jimeng-novel' : '新模型、样片转正片与视频超分使用该授权'}
                    type="button"
                  >
                    {novelAction
                      ? <Loader2 className="spin" size={15} />
                      : account.novelLogin?.running
                        ? <RefreshCw size={15} />
                        : <Clapperboard size={15} />}
                    {account.novelLogin?.running
                      ? '重新获取短剧授权链接'
                      : novelState === 'logged_in' ? '重新授权短剧 CLI' : '短剧 CLI 授权'}
                  </button>
                  <button
                    disabled={acting || account.officialLogin?.running}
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
                      : account.loginState === 'logged_in' ? '旧版重新登录' : '旧版登录'}
                  </button>
                  <button
                    disabled={acting || signingIn}
                    onClick={() => onHealth(account.id)}
                    type="button"
                  >
                    <RefreshCw className={healthAction ? 'spin' : ''} size={15} />
                    检测
                  </button>
                  {/* A switch: green while the account takes work, red once stopped. */}
                  <button
                    aria-checked={Boolean(account.enabled)}
                    className={`account-switch ${account.enabled ? 'on' : 'off'}`}
                    disabled={acting}
                    aria-label={`${account.displayName} 接收新任务`}
                    onClick={() => onToggle(account.id, !account.enabled)}
                    role="switch"
                    title={account.enabled ? '点击停用：不再接收新任务' : '点击启用：重新参与任务调度'}
                    type="button"
                  >
                    {toggleAction
                      ? <Loader2 className="spin" size={15} />
                      : account.enabled ? <ToggleRight size={17} /> : <ToggleLeft size={17} />}
                    {account.enabled ? '已启用' : '已停用'}
                  </button>
                  {!account.enabled && onDelete && account.source !== 'environment' ? (
                    <button
                      className="danger"
                      disabled={acting || accountBusy || signingIn}
                      onClick={() => handleDelete(account)}
                      title={accountBusy || signingIn ? '等该账号当前的任务或登录结束后才能删除' : '删除账号栏位并清除服务器上保存的登录凭证'}
                      type="button"
                    >
                      {deleteAction ? <Loader2 className="spin" size={15} /> : <Trash2 size={15} />}
                      删除
                    </button>
                  ) : null}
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

              {account.novelLastError && !account.novelLogin?.running ? (
                <div className="jimeng-account-error"><AlertTriangle size={14} />短剧 CLI：{account.novelLastError}</div>
              ) : null}

              {account.novelLogin?.running ? (
                <div className="jimeng-login-session" role="status">
                  <div>
                    <Loader2 className="spin" size={18} />
                    <span>
                      <strong>即梦短剧 CLI 授权进行中</strong>
                      <small>
                        请在已登录该即梦账号的浏览器中打开右侧授权链接并确认。
                        授权完成后此处会自动更新为“短剧 CLI 已授权”。
                      </small>
                    </span>
                  </div>
                  {account.novelLogin?.verificationUri ? (
                    <div className="jimeng-official-auth">
                      <a href={account.novelLogin.verificationUri} rel="noreferrer" target="_blank">
                        打开即梦授权页面
                      </a>
                      {account.novelLogin?.userCode ? <code>验证码：{account.novelLogin.userCode}</code> : null}
                      {Number.isFinite(Number(account.novelLogin?.expiresAt)) ? (
                        <small>链接有效期至 {formatPoolTime(account.novelLogin.expiresAt)}</small>
                      ) : null}
                    </div>
                  ) : (
                    <div className="jimeng-qr-wait"><Loader2 className="spin" size={20} />正在生成授权链接</div>
                  )}
                </div>
              ) : null}

              {account.loginState === 'logged_in' && account.officialLoginState !== 'logged_in' && !account.officialLogin?.running ? (
                <div className="jimeng-pool-notice warning" role="alert">
                  <AlertTriangle size={14} />
                  该账号只完成了旧版 CLI 登录（仅支持文生视频 / 全能参考视频）。
                  图片生成等其余任务类型需要官方 dreamina CLI，请点击“官方授权”完成 OAuth 登录。
                </div>
              ) : null}

              {account.officialLogin?.running ? (
                <div className="jimeng-login-session" role="status">
                  <div>
                    <Loader2 className="spin" size={18} />
                    <span>
                      <strong>官方 dreamina CLI 授权进行中</strong>
                      <small>
                        请在已登录即梦账号的浏览器中打开右侧授权链接并确认授权
                        （也可先在该页面用抖音扫码登录即梦）。授权完成后此处会自动更新为“官方 CLI 已授权”。
                      </small>
                    </span>
                  </div>
                  {account.officialLogin?.verificationUri ? (
                    <div className="jimeng-official-auth">
                      <a
                        href={account.officialLogin.verificationUri}
                        rel="noreferrer"
                        target="_blank"
                      >
                        打开即梦官方授权页面
                      </a>
                      {account.officialLogin?.userCode ? (
                        <code>用户码：{account.officialLogin.userCode}</code>
                      ) : null}
                      {Number.isFinite(Number(account.officialLogin?.expiresAt)) ? (
                        <small>链接有效期至 {formatPoolTime(account.officialLogin.expiresAt)}</small>
                      ) : null}
                    </div>
                  ) : (
                    <div className="jimeng-qr-wait"><Loader2 className="spin" size={20} />正在生成授权链接</div>
                  )}
                </div>
              ) : null}

              {account.login?.running ? (
                <div className="jimeng-login-session" role="status">
                  <div>
                    <Loader2 className="spin" size={18} />
                    <span>
                      <strong>旧版即梦 CLI 登录程序正在运行</strong>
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
