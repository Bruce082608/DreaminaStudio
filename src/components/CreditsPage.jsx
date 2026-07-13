import { useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Clock3,
  Coins,
  CreditCard,
  History,
  Loader2,
  LogOut,
  RefreshCw,
  Shield,
  Sparkles,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';
import '../styles/credits.css';

const transactionLabels = {
  admin_grant: '管理员加分',
  bonus: '注册赠送',
  debit: '创作消耗',
  recharge: '充值到账',
  refund: '任务退款',
};

const requestStatus = {
  approved: { label: '已到账', tone: 'done' },
  pending: { label: '待审核', tone: 'queued' },
  rejected: { label: '未通过', tone: 'failed' },
};

export default function CreditsPage({ auth, onShowAdmin, onShowCreate, onShowIntro, onLogout }) {
  const [billing, setBilling] = useState(null);
  const [requests, setRequests] = useState([]);
  const [isLoading, setIsLoading] = useState(true);
  const [rechargingPackageId, setRechargingPackageId] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const pendingPackageIds = useMemo(
    () => new Set(requests.filter((item) => item.status === 'pending').map((item) => item.packageId)),
    [requests],
  );

  useEffect(() => {
    let isMounted = true;

    Promise.all([
      apiRequest('/billing/me', { authToken: auth?.token }),
      apiRequest('/billing/recharge-requests', { authToken: auth?.token }),
    ])
      .then(([nextBilling, nextRequests]) => {
        if (!isMounted) return;
        setBilling(nextBilling);
        setRequests(nextRequests);
        setError('');
      })
      .catch((requestError) => {
        if (isMounted) setError(requestError.message);
      })
      .finally(() => {
        if (isMounted) setIsLoading(false);
      });

    return () => {
      isMounted = false;
    };
  }, [auth?.token]);

  async function refreshBilling() {
    setIsLoading(true);
    setError('');
    try {
      const [nextBilling, nextRequests] = await Promise.all([
        apiRequest('/billing/me', { authToken: auth?.token }),
        apiRequest('/billing/recharge-requests', { authToken: auth?.token }),
      ]);
      setBilling(nextBilling);
      setRequests(nextRequests);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }

  async function handleRecharge(packageItem) {
    if (rechargingPackageId || pendingPackageIds.has(packageItem.id)) return;
    setRechargingPackageId(packageItem.id);
    setMessage('');
    setError('');

    try {
      const result = await apiRequest('/billing/recharge', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({ packageId: packageItem.id }),
      });
      const nextRequests = await apiRequest('/billing/recharge-requests', { authToken: auth?.token });
      setBilling(result.billing || result);
      setRequests(nextRequests);
      setMessage(
        result.request?.status === 'pending'
          ? `${packageItem.label}充值申请已提交，管理员确认后积分到账。`
          : `${packageItem.credits} 积分已到账。`,
      );
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setRechargingPackageId('');
    }
  }

  return (
    <div className="workspace-shell credits-shell">
      <header className="app-header">
        <button className="brand-mark workspace-brand credits-brand" type="button" onClick={onShowIntro}>
          <img className="brand-logo-image" src="/dreamina-logo-192.png" alt="" />
          <span className="workspace-brand-copy">
            <strong>Dreamina Studio</strong>
            <small>CREDIT CENTER</small>
          </span>
        </button>
        <div className="header-actions">
          <button className="credit-header-button" type="button" disabled>
            <Coins size={16} />
            <span>剩余积分</span>
            <strong>{formatNumber(billing?.balance ?? auth?.user?.creditBalance ?? 0, '0')}</strong>
          </button>
          <button className="icon-text-button" type="button" onClick={onShowCreate}>
            <ArrowLeft size={16} />
            返回创作台
          </button>
          {auth?.user?.role === 'admin' ? (
            <button className="icon-text-button" type="button" onClick={onShowAdmin}>
              <Shield size={16} />
              管理后台
            </button>
          ) : null}
          <button className="icon-button" title="退出登录" type="button" onClick={onLogout}>
            <LogOut size={18} />
          </button>
        </div>
      </header>

      <main className="credits-page">
        <section className="credits-overview-band">
          <div>
            <span className="credits-kicker">
              <Sparkles size={14} />
              积分中心
            </span>
            <h1>管理创作预算与充值记录</h1>
            <p>积分用于视频生成任务。充值申请由管理员核对后入账，每一笔变化都会记录在流水中。</p>
          </div>
          <div className="credits-balance-display">
            <span>可用积分</span>
            <strong>{isLoading ? '...' : formatNumber(billing?.balance ?? 0, '0')}</strong>
            <small>{billing?.transactions?.length ?? 0} 条近期积分流水</small>
          </div>
        </section>

        <div className="credits-page-toolbar">
          <span>充值与流水</span>
          <button className="ghost-button" type="button" onClick={refreshBilling} disabled={isLoading}>
            {isLoading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
            刷新余额
          </button>
        </div>

        {message ? (
          <div className="credits-message success" role="status">
            <Check size={16} />
            {message}
          </div>
        ) : null}
        {error ? (
          <div className="credits-message error" role="alert">
            <AlertTriangle size={16} />
            {error}
          </div>
        ) : null}

        <section className="credits-section" aria-labelledby="credit-packages-title">
          <div className="credits-section-heading">
            <div>
              <span>充值套餐</span>
              <h2 id="credit-packages-title">选择本次需要的积分</h2>
            </div>
            <small>提交后进入管理员审核，审核通过即到账</small>
          </div>
          <div className="credit-package-grid">
            {(billing?.packages || []).map((packageItem) => {
              const firstUsed = packageItem.firstPurchaseOnly && !billing?.firstRechargeAvailable;
              const pending = pendingPackageIds.has(packageItem.id);
              const disabled = Boolean(rechargingPackageId) || firstUsed || pending;
              return (
                <article className={packageItem.firstPurchaseOnly ? 'featured' : ''} key={packageItem.id}>
                  <div>
                    <span>{packageItem.label}</span>
                    {packageItem.badge ? <em>{firstUsed ? '已使用' : packageItem.badge}</em> : null}
                  </div>
                  <strong>{formatNumber(packageItem.credits)}<small>积分</small></strong>
                  <p>
                    {packageItem.originalPriceCny ? <del>{formatCny(packageItem.originalPriceCny)}</del> : null}
                    <b>{formatCny(packageItem.priceCny)}</b>
                  </p>
                  <button type="button" onClick={() => handleRecharge(packageItem)} disabled={disabled}>
                    {rechargingPackageId === packageItem.id ? <Loader2 className="spin" size={16} /> : <CreditCard size={16} />}
                    {pending ? '申请审核中' : firstUsed ? '首充权益已使用' : '提交充值申请'}
                  </button>
                </article>
              );
            })}
          </div>
        </section>

        <div className="credits-ledger-layout">
          <section className="credits-section" aria-labelledby="credit-transactions-title">
            <div className="credits-section-heading compact">
              <div>
                <span>积分流水</span>
                <h2 id="credit-transactions-title">余额变动</h2>
              </div>
              <History size={19} />
            </div>
            <div className="credit-ledger-list">
              {(billing?.transactions || []).length === 0 ? (
                <p className="credits-empty">暂无积分流水。</p>
              ) : (
                billing.transactions.map((transaction) => (
                  <article key={transaction.id}>
                    <div>
                      <strong>{transactionLabels[transaction.type] || transaction.type}</strong>
                      <span>{transaction.description}</span>
                      <small>{formatDate(transaction.createdAt)}</small>
                    </div>
                    <div className={transaction.amount >= 0 ? 'positive' : 'negative'}>
                      <strong>{transaction.amount >= 0 ? '+' : ''}{formatNumber(transaction.amount)}</strong>
                      <small>余额 {formatNumber(transaction.balanceAfter)}</small>
                    </div>
                  </article>
                ))
              )}
            </div>
          </section>

          <section className="credits-section" aria-labelledby="recharge-requests-title">
            <div className="credits-section-heading compact">
              <div>
                <span>充值进度</span>
                <h2 id="recharge-requests-title">申请记录</h2>
              </div>
              <Clock3 size={19} />
            </div>
            <div className="credit-request-list">
              {requests.length === 0 ? (
                <p className="credits-empty">暂无充值申请。</p>
              ) : (
                requests.map((requestItem) => {
                  const meta = requestStatus[requestItem.status] || requestStatus.pending;
                  return (
                    <article key={requestItem.id}>
                      <div>
                        <strong>{requestItem.packageLabel}</strong>
                        <span>{requestItem.credits} 积分 / {formatCny(requestItem.priceCny)}</span>
                        <small>{formatDate(requestItem.createdAt)}</small>
                      </div>
                      <span className={`status-pill ${meta.tone}`}>{meta.label}</span>
                    </article>
                  );
                })
              )}
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
