import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  Clock3,
  Coins,
  Copy,
  CreditCard,
  Headphones,
  History,
  Loader2,
  LogOut,
  RefreshCw,
  Shield,
  Sparkles,
  X,
} from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatUserError } from '../utils/userErrors';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';
import { isAdminRole } from '../utils/roles';
import NotificationCenter from './NotificationCenter';
import ThemeToggle from './ThemeToggle';
import { PageMobileTabBar } from './MobileTabBar';
import useMediaQuery from '../hooks/useMediaQuery';
import usePresence from '../hooks/usePresence';
import CountUpNumber from './CountUpNumber';
import { PHONE_QUERY } from '../utils/mobileNav';
import { isNativeAndroid, openNativeExternalUrl } from '../utils/nativeBridge';
import { PROFILE_ROUTE, goTo } from '../config/routes';
import '../styles/workspace.css';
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

const QQ_TECH_GROUP = '466685111';
const RECHARGE_CLOSED_MESSAGE = '充值功能暂时关闭，请稍后再试或联系客服。';
const SHOP_ORDER_LOOKUP_URL = 'https://wzyp.cn/order';
const configuredTrialGate = import.meta.env.VITE_LDXP_FIRST_TRIAL_GATE_URL || '';
const firstTrialGateUrl = /^https:\/\/wzyp\.cn\/plugin\/KlGoods\/shop\/go\?k=[A-Za-z0-9]+$/.test(configuredTrialGate)
  ? configuredTrialGate : '';

function isPlainClick(event) {
  return event.button === 0 && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
}

export default function CreditsPage({ auth, onShowAdmin, onShowCreate, onLogout }) {
  const isPhone = useMediaQuery(PHONE_QUERY);
  const [billing, setBilling] = useState(null);
  const [requests, setRequests] = useState([]);
  const [siteControl, setSiteControl] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [rechargingPackageId, setRechargingPackageId] = useState('');
  const [redeemCode, setRedeemCode] = useState('');
  const [redeeming, setRedeeming] = useState(false);
  const [redeemFeedback, setRedeemFeedback] = useState(null);
  const shopCheckoutRef = useRef(null);
  const [trialCheckout, setTrialCheckout] = useState(null);
  const [loadingTrial, setLoadingTrial] = useState(false);
  const trialCheckoutRef = useRef(null);
  const [selectedPackage, setSelectedPackage] = useState(null);
  const [openingPackageId, setOpeningPackageId] = useState('');
  const [paymentSubmitted, setPaymentSubmitted] = useState(false);
  const [contactOpen, setContactOpen] = useState(false);
  const [contactCopied, setContactCopied] = useState(false);
  const [contactError, setContactError] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [ledgerScrollable, setLedgerScrollable] = useState(false);
  const ledgerScrollRef = useRef(null);

  const pendingPackageIds = useMemo(
    () => new Set(requests.filter((item) => item.status === 'pending').map((item) => item.packageId)),
    [requests],
  );
  const rechargeEnabled = siteControl?.rechargeEnabled !== false;
  const rechargeMessage = siteControl?.rechargeMessage || RECHARGE_CLOSED_MESSAGE;
  const redeemRechargeEnabled = billing?.redeemRechargeEnabled === true;
  // Both dialogs animate out; the payment dialog keeps its package while it leaves.
  const paymentRef = useRef(null);
  const contactRef = useRef(null);
  const payment = usePresence(Boolean(selectedPackage && !redeemRechargeEnabled), paymentRef);
  const contact = usePresence(contactOpen, contactRef);
  const [shownPackage, setShownPackage] = useState(null);
  if (selectedPackage && selectedPackage !== shownPackage) setShownPackage(selectedPackage);

  useEffect(() => {
    if (trialCheckout) trialCheckoutRef.current?.focus();
  }, [trialCheckout]);

  useEffect(() => {
    let isMounted = true;

    Promise.all([
      apiRequest('/billing/me', { authToken: auth?.token }),
      apiRequest('/billing/recharge-requests', { authToken: auth?.token }),
      apiRequest('/submission-control'),
    ])
      .then(([nextBilling, nextRequests, nextSiteControl]) => {
        if (!isMounted) return;
        setBilling(nextBilling);
        setRequests(nextRequests);
        setSiteControl(nextSiteControl);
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

  useEffect(() => {
    const viewport = ledgerScrollRef.current;
    if (!viewport || typeof ResizeObserver === 'undefined') return undefined;

    const observer = new ResizeObserver(() => {
      setLedgerScrollable(viewport.scrollHeight > viewport.clientHeight);
    });
    observer.observe(viewport);
    observer.observe(viewport.firstElementChild);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!selectedPackage && !contactOpen) return undefined;
    const previousOverflow = document.body.style.overflow;
    const handleKeyDown = (event) => {
      if (event.key !== 'Escape') return;
      if (contactOpen) {
        setContactOpen(false);
      } else if (!rechargingPackageId) {
        setSelectedPackage(null);
        setPaymentSubmitted(false);
      }
    };
    document.body.style.overflow = 'hidden';
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.body.style.overflow = previousOverflow;
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [contactOpen, rechargingPackageId, selectedPackage]);

  async function refreshBilling() {
    setIsLoading(true);
    setError('');
    try {
      const [nextBilling, nextRequests, nextSiteControl] = await Promise.all([
        apiRequest('/billing/me', { authToken: auth?.token }),
        apiRequest('/billing/recharge-requests', { authToken: auth?.token }),
        apiRequest('/submission-control'),
      ]);
      setBilling(nextBilling);
      setRequests(nextRequests);
      setSiteControl(nextSiteControl);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIsLoading(false);
    }
  }

  async function openPayment(packageItem) {
    if (openingPackageId || rechargingPackageId || pendingPackageIds.has(packageItem.id)) return;
    setMessage('');
    setError('');
    if (!rechargeEnabled) {
      setError(rechargeMessage);
      return;
    }
    setOpeningPackageId(packageItem.id);
    try {
      const nextBilling = await apiRequest('/billing/me', { authToken: auth?.token, cache: 'no-store' });
      setBilling(nextBilling);
      const currentPackage = nextBilling.packages.find((item) => item.id === packageItem.id);
      if (!currentPackage || (currentPackage.firstPurchaseOnly && !nextBilling.firstRechargeAvailable)) return;
      setPaymentSubmitted(false);
      setSelectedPackage({ ...currentPackage, quote: nextBilling.rechargeQuotes?.[packageItem.id] });
    } catch (cause) {
      setError(cause.message);
    } finally {
      setOpeningPackageId('');
    }
  }

  function closePayment() {
    if (rechargingPackageId) return;
    setSelectedPackage(null);
    setPaymentSubmitted(false);
  }

  function openShopCheckout(event) {
    if (!isPlainClick(event)) return;
    if (isNativeAndroid()) {
      event.preventDefault();
      void openNativeExternalUrl(event.currentTarget.href);
      return;
    }
    const checkoutTab = window.open('about:blank', '_blank');
    if (!checkoutTab) return;

    // Keep a handle for switching tabs, and detach the opener before visiting the shop.
    checkoutTab.opener = null;
    const shopLink = checkoutTab.document.createElement('a');
    shopLink.href = event.currentTarget.href;
    shopLink.rel = 'noreferrer';
    checkoutTab.document.body.append(shopLink);
    shopCheckoutRef.current = { tab: checkoutTab, userId: auth?.user?.id };
    event.preventDefault();
    shopLink.click();
  }

  function returnToShopCheckout(event) {
    const checkout = shopCheckoutRef.current;
    if (!isPlainClick(event) || !checkout || checkout.userId !== auth?.user?.id || checkout.tab.closed) return;

    event.preventDefault();
    checkout.tab.focus();
  }

  function openContact() {
    setContactCopied(false);
    setContactError('');
    setContactOpen(true);
  }

  function closeContact() {
    setContactOpen(false);
  }

  async function copyContactGroup() {
    try {
      await navigator.clipboard.writeText(QQ_TECH_GROUP);
      setContactCopied(true);
      setContactError('');
    } catch {
      setContactCopied(false);
      setContactError('复制失败，请手动复制群号。');
    }
  }

  async function handleRecharge() {
    const packageItem = selectedPackage;
    if (!packageItem || rechargingPackageId || pendingPackageIds.has(packageItem.id)) return;
    if (!rechargeEnabled) {
      setError(rechargeMessage);
      return;
    }
    setRechargingPackageId(packageItem.id);
    setMessage('');
    setError('');

    try {
      const result = await apiRequest('/billing/recharge', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({ packageId: packageItem.id, quote: packageItem.quote }),
      });
      const nextRequests = await apiRequest('/billing/recharge-requests', { authToken: auth?.token });
      setBilling(result.billing || result);
      setRequests(nextRequests);
      if (result.request?.status === 'pending') {
        setSelectedPackage((current) => ({ ...current, credits: result.request.credits }));
        setPaymentSubmitted(true);
        setMessage(`${packageItem.label}付款确认已提交，管理员正在审核中。`);
      } else {
        setSelectedPackage(null);
        setMessage(`${packageItem.credits} 积分已到账。`);
      }
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setRechargingPackageId('');
    }
  }

  async function handleRedeem(event) {
    event.preventDefault();
    const code = redeemCode.trim();
    if (!code || redeeming) return;
    setRedeeming(true);
    setRedeemFeedback(null);
    try {
      const result = await apiRequest('/billing/redeem', {
        method: 'POST',
        authToken: auth?.token,
        body: JSON.stringify({ code }),
        requestPolicy: { requestLabel: '兑换积分', timeoutMs: 15000 },
      });
      setBilling(result.billing);
      setRedeemCode('');
      if (!result.billing.firstTrialCheckoutAvailable) setTrialCheckout(null);
      const credits = formatNumber(result.transaction.amount);
      setRedeemFeedback({
        type: 'success',
        text: result.alreadyRedeemed ? `此码已为当前账号兑换 ${credits} 积分。` : `已兑换 ${credits} 积分。`,
      });
    } catch (cause) {
      const text = cause.message?.startsWith('兑换码不存在') ? cause.message : formatUserError(cause);
      setRedeemFeedback({ type: 'error', text });
    } finally {
      setRedeeming(false);
    }
  }

  async function openTrialCheckout() {
    if (loadingTrial) return;
    setLoadingTrial(true);
    setMessage('');
    setError('');
    try {
      setTrialCheckout(await apiRequest('/billing/first-trial/checkout', {
        method: 'POST', authToken: auth?.token,
        requestPolicy: { requestLabel: '查看旧首充名额', timeoutMs: 15000 },
      }));
    } catch (cause) {
      setError(cause.message);
    } finally {
      setLoadingTrial(false);
    }
  }

  return (
    <div className={`workspace-shell credits-shell ${isPhone ? 'has-mobile-tabbar' : ''}`}>
      <header className="app-header">
        <button className="brand-mark workspace-brand credits-brand" type="button" onClick={onShowCreate}>
          <img className="brand-logo-image" src="/dreamina-logo-192.png" alt="" />
          <span className="workspace-brand-copy">
            <strong>Dreamina Studio</strong>
            <small>CREDIT CENTER</small>
          </span>
        </button>
        <div className="header-actions">
          <ThemeToggle />
          <NotificationCenter
            auth={auth}
            onNotification={(notification) => {
              if (['recharge_approved', 'recharge_rejected'].includes(notification.type)) {
                refreshBilling();
              }
            }}
          />
          <button className="credit-header-button" type="button" disabled>
            <Coins size={16} />
            <span>剩余积分</span>
            <strong><CountUpNumber value={billing?.balance ?? auth?.user?.creditBalance ?? 0} /></strong>
          </button>
          <button className="icon-text-button workspace-back-button" type="button" onClick={onShowCreate}>
            <ArrowLeft size={16} />
            返回创作台
          </button>
          {isAdminRole(auth?.user?.role) ? (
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

      <main className="credits-page">
        <section className="credits-overview-band">
          <div>
            <span className="credits-kicker">
              <Sparkles size={14} />
              积分中心
            </span>
            <h1>管理创作预算与充值记录</h1>
            <p>本站的积分与即梦官网的积分为1:1等量消耗，无需在即梦充值昂贵的高级会员也能在这里享受到廉价积分。</p>
          </div>
          <div className="credits-balance-display">
            <span>可用积分</span>
            <strong>{isLoading ? '...' : <CountUpNumber value={billing?.balance ?? 0} duration={900} />}</strong>
            <small>{billing?.transactions?.length ?? 0} 条近期积分流水</small>
          </div>
        </section>

        <div className="credits-page-toolbar">
          <span>充值与流水</span>
          <div className="credits-toolbar-actions">
            <button className="ghost-button credits-contact-button" type="button" onClick={openContact}>
              <Headphones size={16} />
              联系客服
            </button>
            <button className="ghost-button" type="button" onClick={refreshBilling} disabled={isLoading}>
              {isLoading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
              刷新余额
            </button>
          </div>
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
            {formatUserError(error)}
          </div>
        ) : null}
        {!rechargeEnabled ? (
          <div className="credits-message maintenance" role="status">
            <AlertTriangle size={16} />
            <div>
              <strong>{redeemRechargeEnabled ? '暂停售卖新的兑换码' : '充值功能暂时关闭'}</strong>
              <span>{rechargeMessage}</span>
              {redeemRechargeEnabled ? <span>已购买的兑换码仍可在下方兑换。</span> : null}
            </div>
          </div>
        ) : null}

        {redeemRechargeEnabled ? (
          <section className="credits-section credits-redeem credits-redeem-panel" aria-labelledby="credit-redeem-title">
            <header className="credits-section-heading">
              <div>
                <h2 id="credit-redeem-title">兑换积分</h2>
                <p id="credit-redeem-hint">付款后需要手动兑换。兑换成功后，积分立即到账。</p>
              </div>
            </header>
            <ol className="credits-redeem-steps">
              <li>
                <strong>选择套餐并付款</strong>
                <span>在下方选择套餐，点击「去购买」，在新页面的链动小铺付款。</span>
              </li>
              <li>
                <strong>从订单复制兑换码</strong>
                <span>
                  在付款成功页复制兑换码（卡密）。找不到时，可到链动小铺的
                  <a href={SHOP_ORDER_LOOKUP_URL} target="_blank" rel="noopener noreferrer">订单查询</a>找回。
                </span>
              </li>
              <li>
                <strong>回到本站兑换</strong>
                <span>登录要充值的账号，在下方粘贴兑换码，点击「立即兑换」。</span>
              </li>
            </ol>
            <form className="credits-redeem-form" onSubmit={handleRedeem}>
              <input
                aria-label="积分兑换码"
                aria-describedby="credit-redeem-hint"
                autoCapitalize="none"
                autoComplete="off"
                disabled={redeeming}
                maxLength={80}
                onChange={(event) => setRedeemCode(event.target.value)}
                placeholder="粘贴订单中的兑换码"
                required
                spellCheck={false}
                value={redeemCode}
              />
              <button className="primary-button" type="submit" disabled={redeeming || !redeemCode.trim()}>
                {redeeming ? <Loader2 className="spin" size={16} /> : <Check size={16} />}
                {redeeming ? '兑换中' : '立即兑换'}
              </button>
            </form>
            {redeemFeedback ? (
              <div
                className={`credits-message credits-redeem-feedback ${redeemFeedback.type}`}
                role={redeemFeedback.type === 'error' ? 'alert' : 'status'}
              >
                {redeemFeedback.type === 'error' ? <AlertTriangle size={16} /> : <Check size={16} />}
                {redeemFeedback.text}
              </div>
            ) : null}
            <details className="credits-redeem-help">
              <summary>已付款却没到账？</summary>
              <div>
                <p><strong>订单已付款但没有发码</strong> 请核对链动小铺的订单详情。仍未看到兑换码时，请带上订单号和付款时间联系客服。</p>
                <p><strong>兑换时提示失败</strong> 请确认复制了完整的兑换码。仍无法兑换时，请把页面的报错提示告诉客服，保管好兑换码。</p>
                <button className="ghost-button" type="button" onClick={openContact}>联系充值客服</button>
              </div>
            </details>
          </section>
        ) : null}

        {redeemRechargeEnabled && billing?.firstTrialCheckoutAvailable && !trialCheckout ? (
          <button className="ghost-button" type="button" onClick={openTrialCheckout} disabled={loadingTrial}>
            {loadingTrial ? '正在查询' : '查看已领取的首充名额'}
          </button>
        ) : null}

        {trialCheckout ? (
          <section className="credits-section credits-redeem" aria-labelledby="first-trial-checkout-title" ref={trialCheckoutRef} tabIndex={-1}>
            <div className="credits-section-heading compact">
              <div>
                <h2 id="first-trial-checkout-title">你的首充名额</h2>
                <span>{formatCny(trialCheckout.priceFen / 100)}购买 {formatNumber(trialCheckout.credits)} 积分。付款后，复制订单发放的兑换码并用当前账号兑换。</span>
              </div>
              <button className="ghost-button" type="button" onClick={() => setTrialCheckout(null)}>关闭</button>
            </div>
            <p>{firstTrialGateUrl ? '复制购买口令，打开链动小铺的口令页粘贴，即可进入专属商品。'
              : '复制购买口令，在链动小铺的店铺首页点击「口令」并粘贴，即可进入专属商品。'}</p>
            <div className="credits-redeem-form">
              <input aria-label="首充购买口令" readOnly value={trialCheckout.purchasePass} onFocus={(event) => event.target.select()} />
              <a className="primary-button" href={firstTrialGateUrl || trialCheckout.productUrl} target="_blank" rel="noopener noreferrer" onClick={openShopCheckout}>打开链动小铺</a>
            </div>
          </section>
        ) : null}

        <section className="credits-section" aria-labelledby="credit-packages-title">
          <div className="credits-section-heading">
            <div>
              <span>充值套餐</span>
              <h2 id="credit-packages-title">选择本次需要的积分</h2>
            </div>
            {redeemRechargeEnabled ? (
              <a
                className="ghost-button credits-redeem-shortcut"
                href={SHOP_ORDER_LOOKUP_URL}
                target="_blank"
                rel="noopener noreferrer"
                onClick={returnToShopCheckout}
              >
                已付款？找兑换码
              </a>
            ) : (
              <small>{rechargeEnabled ? '付款后提交审核，审核通过即到账' : '当前暂停接收新的充值申请'}</small>
            )}
          </div>
          <div className="credit-package-grid">
            {(billing?.packages || []).filter((item) => !item.firstPurchaseOnly).map((packageItem) => {
              const pending = pendingPackageIds.has(packageItem.id);
              const packageEnabled = packageItem.enabled !== false;
              const disabled = !rechargeEnabled || !packageEnabled || Boolean(openingPackageId || rechargingPackageId) || pending;
              const purchaseUrl = billing?.rechargeProductUrls?.[packageItem.id];
              return (
                <article key={packageItem.id}>
                  <div>
                    <span>{packageItem.label}</span>
                    {packageItem.badge ? <em>{packageItem.badge}</em> : null}
                  </div>
                  <strong>{formatNumber(packageItem.credits)}<small>积分</small></strong>
                  <p>
                    <span className="credit-package-prices">
                      {packageItem.originalPriceCny ? <del>{formatCny(packageItem.originalPriceCny)}</del> : null}
                      <b>{formatCny(packageItem.priceCny)}</b>
                    </span>
                    {packageItem.priceCny > 0 ? (
                      <small className="credit-package-unit-price">
                        1元={formatNumber(Math.round(packageItem.credits / packageItem.priceCny))}积分
                      </small>
                    ) : null}
                  </p>
                  {redeemRechargeEnabled ? (
                    rechargeEnabled && packageEnabled && purchaseUrl ? (
                      <a href={purchaseUrl} target="_blank" rel="noopener noreferrer" onClick={openShopCheckout}>
                        <CreditCard size={16} /> 去购买
                      </a>
                    ) : (
                      <button type="button" disabled>暂未开放购买</button>
                    )
                  ) : (
                    <button type="button" onClick={() => openPayment(packageItem)} disabled={disabled}>
                      {openingPackageId === packageItem.id || rechargingPackageId === packageItem.id
                        ? <Loader2 className="spin" size={16} /> : <CreditCard size={16} />}
                      {!rechargeEnabled ? '充值暂时关闭' : !packageEnabled ? '暂未开放购买' : pending ? '申请审核中' : '立即充值'}
                    </button>
                  )}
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
            <div
              ref={ledgerScrollRef}
              className="credit-ledger-scroll"
              data-scrollable={ledgerScrollable}
              role="group"
              aria-labelledby="credit-transactions-title"
              tabIndex={ledgerScrollable ? 0 : undefined}
            >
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
            </div>
          </section>

          <section className="credits-section" aria-labelledby="recharge-requests-title">
            <div className="credits-section-heading compact">
              <div>
                <span>充值进度</span>
                <h2 id="recharge-requests-title">{redeemRechargeEnabled ? '人工充值申请' : '申请记录'}</h2>
              </div>
              <Clock3 size={19} />
            </div>
            {redeemRechargeEnabled ? (
              <p className="credits-request-note">链动小铺订单请在小铺查看，兑换到账后可在「余额变动」里查看积分记录。</p>
            ) : null}
            <div className="credit-request-list">
              {requests.length === 0 ? (
                <p className="credits-empty">{redeemRechargeEnabled ? '暂无人工充值申请。' : '暂无充值申请。'}</p>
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

      {payment.rendered && shownPackage ? createPortal(
        <div
          className="payment-modal-backdrop studio-layer"
          data-state={payment.state}
          inert={payment.closing}
          onClick={(event) => {
            if (event.target === event.currentTarget) closePayment();
          }}
        >
          <section
            aria-hidden={contactOpen || undefined}
            aria-labelledby="payment-modal-title"
            aria-modal="true"
            className="payment-modal"
            ref={paymentRef}
            role="dialog"
          >
            <header>
              <div>
                <span>人工充值</span>
                <h2 id="payment-modal-title">
                  {paymentSubmitted ? '管理员正在审核中' : `确认充值 ${shownPackage.label}`}
                </h2>
              </div>
              <button
                aria-label="关闭付款窗口"
                className="payment-modal-close"
                disabled={Boolean(rechargingPackageId)}
                type="button"
                onClick={closePayment}
              >
                <X size={19} />
              </button>
            </header>

            {paymentSubmitted ? (
              <div className="payment-review-state" role="status">
                <span><Check size={26} /></span>
                <strong>付款确认已提交</strong>
                <p>可在「申请记录」查看进度。审核通过后，{formatNumber(shownPackage.credits)} 积分将计入余额。</p>
                <div className="payment-review-actions">
                  <button className="payment-support-button" type="button" onClick={openContact}>
                    <Headphones size={17} />
                    联系客服
                  </button>
                  <button className="payment-confirm-button" type="button" onClick={closePayment}>
                    完成
                  </button>
                </div>
              </div>
            ) : (
              <div className="payment-modal-grid">
                <div className="payment-order-panel">
                  <span>本次充值</span>
                  <strong>{formatNumber(shownPackage.credits)}<small> 积分</small></strong>
                  <dl>
                    <div>
                      <dt>充值套餐</dt>
                      <dd>{shownPackage.label}</dd>
                    </div>
                    <div>
                      <dt>实际支付</dt>
                      <dd>{formatCny(shownPackage.priceCny)}</dd>
                    </div>
                    <div>
                      <dt>到账方式</dt>
                      <dd>管理员审核后到账</dd>
                    </div>
                  </dl>
                  <ol className="payment-order-steps">
                    <li>联系客服确认付款方式，然后完成付款。</li>
                    <li>付款后回到此窗口，点击「我已付款，提交审核」。</li>
                  </ol>
                  {error ? (
                    <div className="payment-modal-error" role="alert">
                      <AlertTriangle size={16} />
                      {formatUserError(error)}
                    </div>
                  ) : null}
                  <button className="payment-support-link" type="button" onClick={openContact}>
                    <Headphones size={16} />
                    联系客服确认付款方式
                  </button>
                  <div className="payment-modal-actions">
                    <button type="button" onClick={closePayment} disabled={Boolean(rechargingPackageId)}>
                      取消
                    </button>
                    <button
                      className="payment-confirm-button"
                      type="button"
                      onClick={handleRecharge}
                      disabled={Boolean(rechargingPackageId)}
                    >
                      {rechargingPackageId ? <Loader2 className="spin" size={17} /> : <Check size={17} />}
                      {rechargingPackageId ? '正在提交...' : '我已付款，提交审核'}
                    </button>
                  </div>
                </div>
              </div>
            )}
          </section>
        </div>,
        document.body,
      ) : null}

      {contact.rendered ? createPortal(
        <div
          className="contact-modal-backdrop studio-layer"
          data-state={contact.state}
          inert={contact.closing}
          onClick={(event) => {
            if (event.target === event.currentTarget) closeContact();
          }}
        >
          <section
            aria-labelledby="contact-modal-title"
            aria-modal="true"
            className="contact-modal"
            ref={contactRef}
            role="dialog"
          >
            <header>
              <div>
                <span>Dreamina Studio 技术支持</span>
                <h2 id="contact-modal-title">添加 QQ 技术服务群</h2>
              </div>
              <button aria-label="关闭联系方式" type="button" onClick={closeContact}>
                <X size={19} />
              </button>
            </header>
            <div className="contact-modal-body">
              <span className="contact-modal-icon"><Headphones size={26} /></span>
              <p>充值、积分到账或创作服务遇到问题，可加入 QQ 技术服务群联系管理员。</p>
              <div className="contact-group-number">
                <span>QQ 技术服务群</span>
                <strong>{QQ_TECH_GROUP}</strong>
                <button type="button" onClick={copyContactGroup}>
                  {contactCopied ? <Check size={17} /> : <Copy size={17} />}
                  {contactCopied ? '群号已复制' : '复制群号'}
                </button>
              </div>
              <small>打开 QQ 搜索群号并申请加入。</small>
              {contactError ? <div className="contact-modal-error" role="alert">{formatUserError(contactError)}</div> : null}
              <button className="contact-modal-done" type="button" onClick={closeContact}>知道了</button>
            </div>
          </section>
        </div>,
        document.body,
      ) : null}
      {isPhone ? (
        <PageMobileTabBar active="" onShowCreate={onShowCreate} onShowMe={() => goTo(PROFILE_ROUTE)} />
      ) : null}
    </div>
  );
}
