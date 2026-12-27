import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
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
import { currentSiteControl, SITE_CONTROL_EVENT } from '../utils/notificationFormat';
import { formatUserError } from '../utils/userErrors';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';
import { isAdminRole } from '../utils/roles';
import NotificationCenter from './NotificationCenter';
import ModalLayer from './ModalLayer';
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

const QQ_TECH_GROUP = '466685111';
const RECHARGE_CLOSED_MESSAGE = '充值功能暂时关闭，请稍后再试或联系客服。';
const SHOP_ORDER_LOOKUP_URL = 'https://wzyp.cn/order';
const configuredTrialGate = import.meta.env.VITE_LDXP_FIRST_TRIAL_GATE_URL || '';
const firstTrialGateUrl = /^https:\/\/wzyp\.cn\/plugin\/KlGoods\/shop\/go\?k=[A-Za-z0-9]+$/.test(configuredTrialGate)
  ? configuredTrialGate : '';

function isPlainClick(event) {
  return event.button === 0 && !event.altKey && !event.ctrlKey && !event.metaKey && !event.shiftKey;
}

function unitPrice(credits, price) {
  const rate = credits / price;
  return Number.isInteger(rate)
    ? `1元=${formatNumber(rate)}积分`
    : `1元≈${formatNumber(Number(rate.toFixed(2)))}积分`;
}

export default function CreditsPage({ auth, onShowAdmin, onShowCreate, onLogout }) {
  const isPhone = useMediaQuery(PHONE_QUERY);
  const [billing, setBilling] = useState(null);
  const [siteControl, setSiteControl] = useState(null);
  const [isLoading, setIsLoading] = useState(true);
  const [revision, setRevision] = useState(0);
  const [billingError, setBillingError] = useState('');
  const [controlError, setControlError] = useState('');
  const [ledgerError, setLedgerError] = useState('');
  const [loadingMore, setLoadingMore] = useState(false);
  const balanceVersion = useRef(0);
  const [redeemCode, setRedeemCode] = useState('');
  const [redeeming, setRedeeming] = useState(false);
  const [redeemFeedback, setRedeemFeedback] = useState(null);
  const shopCheckoutRef = useRef(null);
  const [trialCheckout, setTrialCheckout] = useState(null);
  const [loadingTrial, setLoadingTrial] = useState(false);
  const trialCheckoutRef = useRef(null);
  const [contactOpen, setContactOpen] = useState(false);
  const [contactCopied, setContactCopied] = useState(false);
  const [contactError, setContactError] = useState('');
  const [error, setError] = useState('');
  const [ledgerScrollable, setLedgerScrollable] = useState(false);
  const ledgerScrollRef = useRef(null);

  const rechargeEnabled = siteControl && siteControl.rechargeEnabled !== false && !billingError;
  const rechargeMessage = siteControl?.rechargeMessage || RECHARGE_CLOSED_MESSAGE;
  const redeemRechargeEnabled = billing?.redeemRechargeEnabled === true;
  const packages = (billing?.packages || []).filter((item) => !item.firstPurchaseOnly);
  const canPurchase = rechargeEnabled && redeemRechargeEnabled && packages.some((item) =>
    item.enabled !== false && billing.rechargeProductUrls?.[item.id]);
  const contactRef = useRef(null);
  const contact = usePresence(contactOpen, contactRef);

  useEffect(() => {
    if (trialCheckout) trialCheckoutRef.current?.focus();
  }, [trialCheckout]);

  useEffect(() => {
    const sync = ({ detail }) => {
      setSiteControl(current => currentSiteControl(current, detail));
      setControlError('');
    };
    window.addEventListener(SITE_CONTROL_EVENT, sync);
    return () => window.removeEventListener(SITE_CONTROL_EVENT, sync);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const version = ++balanceVersion.current;
    const requestPolicy = { timeoutMs: 12000 };
    // Loading the sales switch must never hide a valid balance or ledger.
    const overview = apiRequest('/billing/me', { authToken: auth?.token, signal, requestPolicy })
      .then((next) => {
        if (signal.aborted || version !== balanceVersion.current) return;
        setBilling(next);
        setBillingError('');
        setLedgerError('');
        if (!next.firstTrialCheckoutAvailable) setTrialCheckout(null);
      }).catch((cause) => {
        if (!signal.aborted && version === balanceVersion.current) setBillingError(formatUserError(cause));
      });
    const sales = apiRequest('/submission-control', { signal, requestPolicy })
      .then((control) => {
        if (signal.aborted) return;
        setSiteControl(current => currentSiteControl(current, control));
        setControlError('');
      }).catch(() => {
        if (signal.aborted) return;
        setSiteControl(null);
        setControlError('暂时无法确认充值状态，购买入口已暂停。请刷新余额后重试。');
      });
    Promise.all([overview, sales]).then(() => {
      if (!signal.aborted) setIsLoading(false);
    });
    return () => controller.abort();
  }, [auth?.token, auth?.user?.creditBalance, revision]);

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

  function refreshBilling() {
    setIsLoading(true);
    setError('');
    setRevision((value) => value + 1);
  }

  async function loadOlderTransactions() {
    const before = billing?.transactions?.at(-1)?.id;
    if (!before || loadingMore || !billing.hasMoreTransactions) return;
    setLoadingMore(true);
    setLedgerError('');
    try {
      const page = await apiRequest(`/billing/transactions?before=${encodeURIComponent(before)}`, {
        authToken: auth?.token, requestPolicy: { requestLabel: '读取积分流水', timeoutMs: 12000 },
      });
      setBilling((current) => current !== billing ? current : {
        ...current, transactions: [...current.transactions, ...page.transactions],
        hasMoreTransactions: page.hasMoreTransactions,
      });
    } catch (cause) {
      setLedgerError(formatUserError(cause));
    } finally {
      setLoadingMore(false);
    }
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
      // A slower pre-redemption refresh must not overwrite the new balance.
      balanceVersion.current += 1;
      setBilling(result.billing);
      setBillingError('');
      setLedgerError('');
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
            <strong>梦之镜</strong>
            <small>CREDIT CENTER</small>
          </span>
        </button>
        <div className="header-actions">
          <ThemeToggle />
          <NotificationCenter auth={auth} />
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
            <p>生成前可在创作台查看预计消耗。每次扣费、退款和充值都能在下方的积分流水中核对。</p>
          </div>
          <div className="credits-balance-display">
            <span>可用积分</span>
            <strong>{billing ? <CountUpNumber value={billing.balance} duration={900} /> : isLoading ? '…' : '—'}</strong>
            <small>{billingError ? (billing ? '上次读取的余额' : '余额读取失败')
              : billing ? `已显示 ${billing.transactions?.length ?? 0} 条积分流水` : '正在读取余额'}</small>
          </div>
        </section>

        <div className="credits-page-toolbar">
          <span>充值与流水</span>
          <div className="credits-toolbar-actions">
            <button className="ghost-button credits-contact-button" type="button" onClick={openContact}>
              <Headphones size={16} />
              联系客服
            </button>
            <button className="ghost-button" type="button" onClick={refreshBilling} disabled={isLoading || redeeming}>
              {isLoading ? <Loader2 className="spin" size={16} /> : <RefreshCw size={16} />}
              刷新余额
            </button>
          </div>
        </div>

        {billingError || controlError || error ? (
          <div className="credits-message error" role="alert">
            <AlertTriangle size={16} />
            <div>
              {billingError ? <span>积分信息读取失败，请刷新重试。{billingError}</span> : null}
              {controlError ? <span>{controlError}</span> : null}
              {error ? <span>{formatUserError(error)}</span> : null}
            </div>
          </div>
        ) : null}
        {siteControl?.rechargeEnabled === false ? (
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
              {canPurchase ? <li>
                <strong>选择套餐并付款</strong>
                <span>在下方选择套餐，点击「去购买」，在新页面的链动小铺付款。</span>
              </li> : <li>
                <strong>核对充值账号</strong>
                <span>积分将充入 {auth.user.email}，请确认这是你的账号。</span>
              </li>}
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
                onChange={(event) => { setRedeemCode(event.target.value); setRedeemFeedback(null); }}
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
              <small>{billing ? '站内购买暂未开放' : isLoading ? '正在读取套餐…' : '套餐读取失败'}</small>
            )}
          </div>
          <div className="credit-package-grid">
            {packages.map((packageItem) => {
              const packageEnabled = packageItem.enabled !== false;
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
                        {unitPrice(packageItem.credits, packageItem.priceCny)}
                      </small>
                    ) : null}
                  </p>
                  {redeemRechargeEnabled && rechargeEnabled && packageEnabled && purchaseUrl ? (
                    <a href={purchaseUrl} target="_blank" rel="noopener noreferrer" onClick={openShopCheckout}>
                      <CreditCard size={16} /> 去购买
                    </a>
                  ) : (
                    <button type="button" disabled>暂未开放购买</button>
                  )}
                </article>
              );
            })}
          </div>
        </section>

        <section className="credits-section credits-ledger-section" aria-labelledby="credit-transactions-title">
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
                <p className="credits-empty">{billing ? '暂无积分流水。' : isLoading ? '正在读取流水…' : '积分流水读取失败，请刷新重试。'}</p>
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
              {ledgerError ? <p className="credits-message error" role="alert">{ledgerError}</p> : null}
              {billing?.hasMoreTransactions ? (
                <button className="ghost-button credit-ledger-more" type="button" disabled={loadingMore || isLoading}
                  onClick={loadOlderTransactions}>
                  {loadingMore ? '正在读取…' : ledgerError ? '重试读取流水' : '加载更早的流水'}
                </button>
              ) : null}
            </div>
          </div>
        </section>
      </main>

      {contact.rendered ? createPortal(
        <ModalLayer
          className="contact-modal-backdrop studio-layer"
          aria-labelledby="contact-modal-title"
          data-state={contact.state}
          closing={contact.closing}
          onDismiss={closeContact}
        >
          <section
            className="contact-modal"
            inert={contact.closing}
            ref={contactRef}
          >
            <header>
              <div>
                <span>梦之镜技术支持</span>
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
        </ModalLayer>,
        document.body,
      ) : null}
      {isPhone ? (
        <PageMobileTabBar active="" onShowCreate={onShowCreate} onShowMe={() => goTo(PROFILE_ROUTE)} />
      ) : null}
    </div>
  );
}
