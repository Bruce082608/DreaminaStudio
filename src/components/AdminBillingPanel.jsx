import { useEffect, useMemo, useRef, useState } from 'react';
import { AlertTriangle, BellRing, Check, Clapperboard, Coins, CreditCard, Download, Gauge, Image, Loader2, Lock, Package, Plus, Save, Send, Upload, Video } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { reviewPricingImport } from '../utils/pricingImport';
import { formatDate, formatNumber } from '../utils/formatters';
import { arkEstimatedCostYuan, calculateArkCreditCost, calculateMinimaxCreditCost, minimaxEstimatedCostFen, modelDisplayName, novelDraftFinalModels, novelUpscaleModel, videoModelDisplayNames, videoUpscaleModeLabels } from '../config/creation';
import { calculateZexiCreditCost, isModelAvailable, zexiEstimatedCostYuan, zexiModels, zexiPricing, zexiStatusLabels, zexiUnitLabels } from '../config/creation';
import '../styles/admin-billing.css';
import AdminRechargePricing from './AdminRechargePricing';
import AdminRechargeCodes from './AdminRechargeCodes';
import AdminModelCatalog, { AdminProviderLocks } from './AdminModelCatalog';
import AdminSubTabs, { AdminTabPanel } from './AdminSubTabs';
import ModalLayer from './ModalLayer';

const transactionLabels = {
  admin_grant: '管理员加分',
  recharge: '用户充值到账',
};

const MINIMAX_MODELS = ['minimax_h3', 'minimax_h3_highspeed', 'minimax_h3_lite', 'minimax_h3_max'];
const MINIMAX_PREVIEW_SPECS = [
  ['minimax_h3_lite', '480p'],
  ['minimax_h3_highspeed', '768p'],
  ['minimax_h3_max', '768p'],
  ['minimax_h3', '768p'],
  ['minimax_h3', '2k'],
];
const ARK_MODELS = ['ark_seedance2.0', 'ark_seedance2.0_fast', 'ark_seedance2.0_mini'];
const LOCAL_MODEL = 'local_wan2.2';
const ARK_PREVIEW_SPECS = [
  ['ark_seedance2.0_mini', '480p'],
  ['ark_seedance2.0_mini', '720p'],
  ['ark_seedance2.0_fast', '720p'],
  ['ark_seedance2.0', '720p'],
  ['ark_seedance2.0', '1080p'],
  ['ark_seedance2.0', '4k'],
];

// 即梦短剧 CLI 官方报价（即梦积分 / 5 秒，2026-11-14 用 credit estimate 实测），
// 仅作为定价参考展示；实际成本以服务日志里每条任务的「实扣」和账号的积分余额为准。
const NOVEL_OFFICIAL_CREDITS = {
  'novel_seedance2.5': { '480p': 60, '720p': 100, '1080p': 320, '4k': 495 },
  'novel_seedance2.5_flash': { '480p': 45, '720p': 95 },
  'novel_seedance2.5_draft': { '480p': 45 },
  'novel_seedance2.5_final': { '1080p': 320 },
  'novel_seedance2.0_vip': { '480p': 40, '720p': 70, '1080p': 165, '4k': 400 },
  'novel_seedance2.0fast_vip': { '480p': 15, '720p': 30 },
  'novel_seedance2.0mini': { '480p': 25, '720p': 30 },
  'novel_wan3.0': { '480p': 35, '720p': 70, '1080p': 165 },
  'novel_happyhorse1.1': { '720p': 70, '1080p': 90 },
};

const IMAGE_PRICE_RESOLUTIONS = ['1k', '1.5k', '2k', '4k'];

function ModelListingSwitch({ model, label, availability, action, onToggle }) {
  const enabled = isModelAvailable('', model, availability);
  const lockReason = enabled ? availability?.locked?.[model] : '';
  return (
    <div className="admin-model-listing">
      {lockReason ? <span className="admin-model-lock" title={`已对用户锁定：${lockReason}`}><Lock size={12} aria-hidden="true" />已锁定</span> : null}
      <span className={`admin-model-status ${enabled ? 'is-listed' : 'is-unlisted'}`}>
        <i aria-hidden="true" />{availability ? (enabled ? '已上架' : '已下架') : '读取中'}
      </span>
      <button
        aria-label={`${label}上下架`}
        aria-checked={enabled}
        className="admin-model-switch"
        disabled={!availability || Boolean(action)}
        onClick={() => onToggle(model, !enabled)}
        role="switch"
        title={enabled ? '点击下架，停止接收新任务' : '点击重新上架'}
        type="button"
      >
        {action === model ? <Loader2 className="spin" size={12} /> : <span />}
      </button>
    </div>
  );
}

const PRICING_SOURCE_LABELS = {
  database: '线上数据库',
  file: '外部 pricing.json',
  partial: '部分未保存（含默认项）',
  bootstrap: '初始默认（请核对保存）',
};

function PricingSnapshotBar({ token, onImported, onSnapshotLoaded, refreshKey = 0, unsavedPrices }) {
  const [snapshotInfo, setSnapshotInfo] = useState(null);
  const [busy, setBusy] = useState('');
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [review, setReview] = useState(null);
  const fileInputRef = useRef(null);

  useEffect(() => {
    let active = true;
    if (!token) return undefined;
    apiRequest('/admin/pricing/snapshot', { authToken: token })
      .then((data) => {
        if (active && data?.pricingSource) {
          setSnapshotInfo(data);
          onSnapshotLoaded?.(data);
        }
      })
      .catch(() => {});
    return () => { active = false; };
  }, [token, refreshKey, onSnapshotLoaded]);

  async function handleExport() {
    if (busy || !token) return;
    setBusy('export');
    setMessage('');
    setError('');
    try {
      const data = await apiRequest('/admin/pricing/snapshot', { authToken: token });
      if (data?.pricingSource) {
        setSnapshotInfo(data);
        onSnapshotLoaded?.(data);
      }
      const stamp = new Date().toLocaleDateString('sv-SE', { timeZone: 'Asia/Shanghai' });
      const blob = new Blob([`${JSON.stringify(data, null, 2)}\n`], { type: 'application/json;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `dreamina-pricing-${stamp}.json`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      setMessage('已导出线上完整定价 JSON（模型定价 + 充值套餐）');
    } catch (cause) {
      setError(cause.message || '导出定价配置失败');
    } finally {
      setBusy('');
    }
  }

  async function handleFileChange(event) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || busy || !token) return;
    setBusy('review');
    setMessage('');
    setError('');
    try {
      const text = await file.text();
      let parsed;
      try {
        parsed = JSON.parse(text.replace(/^\uFEFF/, ''));
      } catch {
        throw new Error('所选文件不是有效的 JSON');
      }
      const current = await apiRequest('/admin/pricing/snapshot', { authToken: token }).catch(cause => {
        // Strict mode supports an initial import before any prices exist.
        if (cause.status === 503 && cause.message.includes('尚未配置')) return null;
        throw cause;
      });
      setReview({ name: file.name, initial: !current, ...reviewPricingImport(parsed, current) });
    } catch (cause) {
      setError(cause.message || '预览定价配置失败');
    } finally {
      setBusy('');
    }
  }

  async function confirmImport() {
    if (!review || busy || !token) return;
    setBusy('import');
    setMessage('');
    setError('');
    try {
      const saved = await apiRequest('/admin/pricing/snapshot', {
        method: 'PUT',
        authToken: token,
        body: JSON.stringify(review.payload),
      });
      if (saved?.pricingSource) {
        setSnapshotInfo(saved);
        onSnapshotLoaded?.(saved);
      }
      onImported?.(saved);
      setMessage('定价 JSON 已导入并立即生效');
    } catch (cause) {
      setError(cause.message || '导入定价配置失败');
    } finally {
      setReview(null);
      setBusy('');
    }
  }

  const hasBootstrapFallback = snapshotInfo && (
    snapshotInfo.pricingSource === 'bootstrap'
    || snapshotInfo.packagesSource === 'bootstrap'
    || snapshotInfo.packagesSource === 'partial'
  );

  return (
    <div className="admin-pricing-snapshot-bar">
      <div className="admin-pricing-snapshot-info">
        <strong>定价配置备份与迁移</strong>
        <small>
          价格以线上数据库与外部 <code>pricing.json</code> 为准，不依赖代码硬编码。
          {snapshotInfo ? (
            <span className={`admin-pricing-source-tag ${hasBootstrapFallback ? 'is-warning' : ''}`}>
              模型：{PRICING_SOURCE_LABELS[snapshotInfo.pricingSource] || snapshotInfo.pricingSource}
              {' · '}
              套餐：{PRICING_SOURCE_LABELS[snapshotInfo.packagesSource] || snapshotInfo.packagesSource}
            </span>
          ) : null}
        </small>
      </div>
      <div className="admin-pricing-snapshot-actions">
        <button className="secondary-link-button" disabled={Boolean(busy)} onClick={handleExport} type="button">
          {busy === 'export' ? <Loader2 className="spin" size={14} /> : <Download size={14} />}
          导出价格 JSON
        </button>
        <button
          className="secondary-link-button"
          disabled={Boolean(busy)}
          onClick={() => fileInputRef.current?.click()}
          type="button"
        >
          {busy === 'review' ? <Loader2 className="spin" size={14} /> : <Upload size={14} />}
          导入价格 JSON
        </button>
        <input
          ref={fileInputRef}
          accept="application/json,.json"
          aria-label="选择定价配置文件"
          hidden
          onChange={handleFileChange}
          type="file"
        />
      </div>
      {message ? <div className="admin-billing-message success" role="status"><Check size={15} />{message}</div> : null}
      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
      {review ? (
        <ModalLayer className="admin-pricing-review-layer" onDismiss={() => !busy && setReview(null)} aria-labelledby="pricing-review-title">
          <section className="admin-pricing-review">
            <header>
              <h2 id="pricing-review-title">核对定价变更</h2>
              <small>{review.name}</small>
            </header>
            <p>{review.initial ? '当前未完成首次配置，请核对导入内容。' : review.changes.length
              ? `共 ${review.changes.length} 项变化。确认后立即生效，未列出的配置保持不变。`
              : '与当前定价一致。确认后将这份配置保存到数据库。'}</p>
            {unsavedPrices && review.payload.pricing ? <p role="alert">导入将替换尚未保存的模型定价编辑。</p> : null}
            {review.changes.length ? (
              <ul aria-label="变更明细" tabIndex={0}>
                {review.changes.map((change, index) => (
                  <li key={index}>
                    <span>{change.label}</span>
                    <span><del>{change.before}</del> → <strong>{change.after}</strong></span>
                  </li>
                ))}
              </ul>
            ) : null}
            <footer>
              <button type="button" className="secondary-link-button" disabled={Boolean(busy)} onClick={() => setReview(null)}>取消</button>
              <button type="button" className="primary-button" disabled={Boolean(busy)} onClick={confirmImport}>
                {busy === 'import' ? '导入中…' : '确认导入'}
              </button>
            </footer>
          </section>
        </ModalLayer>
      ) : null}
    </div>
  );
}

export default function AdminBillingPanel({
  actionKey,
  authToken,
  billing,
  canSelfGrant = false,
  error,
  message,
  notificationAction,
  notificationConfig,
  notificationError,
  notificationMessage,
  onGrant,
  onPricingSnapshotImported,
  onSaveNotificationConfig,
  onSavePricing,
  onRechargePackageSaved,
  onTestNotificationConfig,
  pricing,
  pricingAction,
  pricingError,
  pricingMessage,
  transactions,
  moreFunding,
  loadingLedger,
  ledgerError,
  onLoadEarlierFunding,
  codeExports,
  setCodeExports,
  availability,
  modelAction,
  modelError,
  modelMessage,
  onModelToggle,
  onModelsChanged,
  onSectionChange: setSection,
  section,
}) {
  const [amount, setAmount] = useState('500');
  const [reason, setReason] = useState('管理员创作额度补充');
  const [formError, setFormError] = useState('');
  const [qqForm, setQqForm] = useState(() => ({
    qqBotEnabled: Boolean(notificationConfig?.qqBotEnabled),
    qqBotAppId: notificationConfig?.qqBotAppId || '',
    qqBotClientSecret: '',
    qqBotGroupOpenId: notificationConfig?.qqBotGroupOpenId || '',
  }));
  const [pricingForm, setPricingForm] = useState(pricing);
  // Start over from the server's prices whenever they change (saved, imported,
  // or a model was added); a refresh without changes keeps unsaved edits.
  const pricingVersion = JSON.stringify(pricing);
  const [shownVersion, setShownVersion] = useState(pricingVersion);
  if (shownVersion !== pricingVersion) {
    setShownVersion(pricingVersion);
    setPricingForm(pricing);
  }
  // Official quotes of the last catalog check, by site model and resolution.
  const [officialQuotes, setOfficialQuotes] = useState({});
  const [snapshotInfo, setSnapshotInfo] = useState(null);
  const [snapshotRevision, setSnapshotRevision] = useState(0);
  const billingTransactions = useMemo(
    () => transactions.filter((item) => ['admin_grant', 'recharge'].includes(item.type)),
    [transactions],
  );

  async function handleGrant(event) {
    event.preventDefault();
    if (actionKey) return;
    const numericAmount = Number(amount);
    if (!Number.isInteger(numericAmount) || numericAmount < 1 || numericAmount > 1_000_000) {
      setFormError('请输入 1 到 1,000,000 之间的整数积分。');
      return;
    }
    if (Array.from(reason.trim()).length < 2) {
      setFormError('请填写本次加分原因。');
      return;
    }
    setFormError('');
    const saved = await onGrant({ amount: numericAmount, reason: reason.trim() });
    if (saved) setAmount('');
  }

  async function handleNotificationSubmit(event) {
    event.preventDefault();
    const saved = await onSaveNotificationConfig({
      qqBotEnabled: qqForm.qqBotEnabled,
      qqBotAppId: qqForm.qqBotAppId.trim(),
      qqBotClientSecret: qqForm.qqBotClientSecret.trim(),
      qqBotGroupOpenId: qqForm.qqBotGroupOpenId.trim(),
    });
    if (saved) setQqForm((current) => ({ ...current, qqBotClientSecret: '' }));
  }

  function updateQqForm(field, value) {
    setQqForm((current) => ({ ...current, [field]: value }));
  }

  function parsePrice(value) {
    const numeric = Number(value);
    return Number.isInteger(numeric) ? numeric : value;
  }

  function parseDecimal(value) {
    const numeric = Number(value);
    return value !== '' && Number.isFinite(numeric) ? numeric : value;
  }

  function updatePricingMap(group, key, value) {
    setPricingForm((current) => ({
      ...current,
      [group]: { ...current[group], [key]: parsePrice(value) },
    }));
  }

  function updateImagePricing(model, resolution, value) {
    setPricingForm((current) => ({
      ...current,
      imageModels: {
        ...current.imageModels,
        [model]: { ...current.imageModels[model], [resolution]: parsePrice(value) },
      },
    }));
  }

  function updateNestedPricing(group, key, field, value) {
    setPricingForm((current) => ({
      ...current,
      [group]: {
        ...current[group],
        [key]: { ...current[group][key], [field]: parsePrice(value) },
      },
    }));
  }

  async function handlePricingSubmit(event) {
    event.preventDefault();
    if (!pricingForm) return;
    await onSavePricing(pricingForm);
  }

  const modelEntries = Object.entries(availability?.enabled || {});
  const listedCount = modelEntries.filter(([, enabled]) => enabled).length;
  const novelFinalModels = Object.values(novelDraftFinalModels);
  const officialCredits = (model, resolution) => officialQuotes[model]?.[resolution] ?? NOVEL_OFFICIAL_CREDITS[model]?.[resolution] ?? '待核价';
  const imageResolutions = IMAGE_PRICE_RESOLUTIONS.filter((resolution) => (
    resolution !== '1k' || Object.values(pricingForm?.imageModels || {}).some((prices) => resolution in prices)));
  const pricesChanged = JSON.stringify(pricingForm) !== pricingVersion;
  const billingTabs = [
    { id: 'billing-ledger', label: '积分流水', icon: Coins },
    { id: 'billing-packages', label: '充值套餐', icon: Package },
    ...(canSelfGrant ? [{ id: 'billing-codes', label: '兑换码', icon: CreditCard,
      badge: codeExports?.some(item => !item.downloaded) ? '待下载' : null }] : []),
    { id: 'billing-models', label: '模型定价', icon: Gauge, badge: pricesChanged ? '未保存' : null },
    { id: 'billing-notify', label: 'QQ 群通知', icon: BellRing },
  ];
  function listingSwitch(model, label) {
    return <ModelListingSwitch model={model} label={label} availability={availability} action={modelAction} onToggle={onModelToggle} />;
  }

  return (
    <section className="billing-admin-panel admin-page-stack">
      <AdminSubTabs label="积分与充值分区" tabs={billingTabs} active={section} onChange={setSection} />

      <AdminTabPanel id="billing-ledger" active={section}>
      <div className="admin-credit-summary">
        <div>
          <span>我的可用积分</span>
          <strong>{billing?.balance == null ? '—' : formatNumber(billing.balance, '0')}</strong>
          <small>{canSelfGrant ? '管理员加分不会计入充值收入' : '仅超级管理员可给自己增加积分'}</small>
        </div>
        {canSelfGrant ? (
          <form onSubmit={handleGrant}>
            <label>
              <span>增加积分</span>
              <input
                type="number"
                min="1"
                max="1000000"
                step="1"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
              />
            </label>
            <label>
              <span>操作原因</span>
              <input
                type="text"
                maxLength="200"
                value={reason}
                onChange={(event) => setReason(event.target.value)}
              />
            </label>
            <button className="primary-button" type="submit" disabled={actionKey === 'self-grant'}>
              {actionKey === 'self-grant' ? <Loader2 className="spin" size={17} /> : <Plus size={17} />}
              给自己增加积分
            </button>
          </form>
        ) : null}
      </div>

      {formError || error ? (
        <div className="admin-billing-message error" role="alert">
          <AlertTriangle size={16} />
          {formError || error}
        </div>
      ) : null}
      {message ? (
        <div className="admin-billing-message success" role="status">
          <Check size={16} />
          {message}
        </div>
      ) : null}

      <div className="admin-billing-grid">
        <section>
          <div className="admin-billing-subhead">
            <div>
              <span>充值与加分流水</span>
              <strong>{moreFunding ? '已加载 ' : ''}{billingTransactions.length} 条记录</strong>
            </div>
            <CreditCard size={18} />
          </div>
          <div className="admin-credit-transaction-list">
            {billingTransactions.length === 0 ? (
              <p>暂无充值或管理员加分流水。</p>
            ) : (
              billingTransactions.map((transaction) => (
                <article key={transaction.id}>
                  <div>
                    <strong>{transaction.userEmail}</strong>
                    <span>{transaction.type === 'admin_grant' && transaction.runId?.startsWith('admin-grant:')
                      ? '管理员自助加分' : transactionLabels[transaction.type] || transaction.type}</span>
                    <small>{transaction.description} / {formatDate(transaction.createdAt)}</small>
                  </div>
                  <div>
                    <strong>{transaction.amount >= 0 ? '+' : ''}{formatNumber(transaction.amount)}</strong>
                    <small>余额 {formatNumber(transaction.balanceAfter)}</small>
                  </div>
                </article>
              ))
            )}
            {ledgerError ? <p className="admin-billing-message error" role="alert">{ledgerError}</p> : null}
            {moreFunding ? <button className="ghost-button" disabled={loadingLedger} type="button" onClick={onLoadEarlierFunding}>
              {loadingLedger ? '正在读取…' : '加载更早的入账记录'}
            </button> : null}
          </div>
        </section>
      </div>
      </AdminTabPanel>

      <AdminTabPanel id="billing-packages" active={section}>
        {section === 'billing-packages' ? (
          <PricingSnapshotBar
            token={authToken}
            onImported={onPricingSnapshotImported}
            onSnapshotLoaded={setSnapshotInfo}
            refreshKey={snapshotRevision}
            unsavedPrices={pricesChanged}
          />
        ) : null}
        <AdminRechargePricing
          packages={billing?.packages}
          token={authToken}
          onSaved={(saved) => {
            onRechargePackageSaved(saved);
            setSnapshotRevision((current) => current + 1);
          }}
          redeemRechargeEnabled={Boolean(billing?.redeemRechargeEnabled)}
          rechargeProductUrls={billing?.rechargeProductUrls || {}}
          envPurchaseUrls={snapshotInfo?.envPurchaseUrls || {}}
        />
      </AdminTabPanel>

      {canSelfGrant ? (
        <AdminTabPanel id="billing-codes" active={section}>
          {section === 'billing-codes' ? (
            <AdminRechargeCodes packages={billing?.packages} token={authToken} exports={codeExports} setExports={setCodeExports} />
          ) : null}
        </AdminTabPanel>
      ) : null}

      <AdminTabPanel id="billing-models" active={section}>
      {section === 'billing-models' ? (
        <>
          <AdminProviderLocks authToken={authToken} onChanged={onModelsChanged} refreshKey={JSON.stringify(availability?.locked || {})} />
          <AdminModelCatalog
            authToken={authToken}
            onModelsChanged={onModelsChanged}
            onQuotes={setOfficialQuotes}
            pricing={pricing}
            unsavedPrices={pricesChanged}
          />
          <PricingSnapshotBar token={authToken} onImported={onPricingSnapshotImported} unsavedPrices={pricesChanged} />
        </>
      ) : null}
      <section className="admin-pricing-config">
        <div className="admin-billing-subhead">
          <div>
            <span>模型管理</span>
            <strong>模型上下架与积分定价</strong>
          </div>
          <Gauge size={18} />
        </div>
        <div className="admin-model-overview">
          <p>开关即时生效，定价修改后统一保存。下架仅停止接收新任务，已创建的任务继续执行。</p>
          {availability ? <div><span><i className="listed-dot" />{listedCount} 款已上架</span><span>{modelEntries.length - listedCount} 款已下架</span></div> : null}
        </div>
        {modelError ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{modelError}</div> : null}
        {modelMessage ? <div className="admin-billing-message success" role="status"><Check size={16} />{modelMessage}</div> : null}
        {pricingForm ? (
          <form onSubmit={handlePricingSubmit}>
            <div className="admin-pricing-group">
              <div className="admin-pricing-group-title"><Video size={17} /><strong>视频模型</strong><span>基础价格 · 积分 / 5 秒</span></div>
              <div className="admin-video-model-grid">
                {Object.entries(pricingForm.videoModels).map(([model, value]) => (
                  <article className={`admin-video-model-card ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                    <div className="admin-model-card-heading"><strong>{videoModelDisplayNames[model] || model}</strong>{listingSwitch(model, videoModelDisplayNames[model] || model)}</div>
                    <label className="admin-model-price-field">
                      <span>基础积分</span>
                      <div><input aria-label={`${videoModelDisplayNames[model] || model}基础积分`} min="1" max="1000000" onChange={(event) => updatePricingMap('videoModels', model, event.target.value)} required step="1" type="number" value={value} /><small>/ 5 秒</small></div>
                    </label>
                  </article>
                ))}
              </div>
            </div>

            <div className="admin-pricing-group">
              <div className="admin-pricing-group-title"><Coins size={17} /><strong>按条计价通道</strong><span>MiniMax H3 与方舟 Seedance 2.0 按官方成本报价 · 本地 Wan2.2 固定价</span></div>
              <div className="admin-video-model-grid">
                {MINIMAX_MODELS.map((model) => (
                  <article className={`admin-video-model-card ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                    <div className="admin-model-card-heading"><strong>{videoModelDisplayNames[model]}</strong>{listingSwitch(model, videoModelDisplayNames[model])}</div>
                    <small className="admin-per-video-hint">5 秒成本 ¥{(minimaxEstimatedCostFen(model, '768p', 5) / 100).toFixed(2)}（768P）</small>
                  </article>
                ))}
                {ARK_MODELS.map((model) => (
                  <article className={`admin-video-model-card ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                    <div className="admin-model-card-heading"><strong>{videoModelDisplayNames[model]}</strong>{listingSwitch(model, videoModelDisplayNames[model])}</div>
                    <small className="admin-per-video-hint">5 秒 720p 成本 ¥{arkEstimatedCostYuan(model, '720p', '16:9', 5).toFixed(2)}</small>
                  </article>
                ))}
                <article className={`admin-video-model-card ${availability?.enabled?.[LOCAL_MODEL] === false ? 'is-unlisted' : ''}`}>
                  <div className="admin-model-card-heading"><strong>{videoModelDisplayNames[LOCAL_MODEL]}</strong>{listingSwitch(LOCAL_MODEL, videoModelDisplayNames[LOCAL_MODEL])}</div>
                  <label className="admin-model-price-field">
                    <span>每条积分（仅管理员）</span>
                    <div><input aria-label="本地 Wan2.2 每条积分" min="1" max="1000000" onChange={(event) => setPricingForm((current) => ({ ...current, localVideoPerVideo: parsePrice(event.target.value) }))} required step="1" type="number" value={pricingForm.localVideoPerVideo ?? ''} /><small>/ 条</small></div>
                  </label>
                </article>
              </div>
              <div className="admin-pricing-fields admin-per-video-fields">
                <label>
                  <span>MiniMax 定价倍率 · 积分 / 每 1 元成本</span>
                  <input aria-label="MiniMax 定价倍率" min="1" max="1000" onChange={(event) => setPricingForm((current) => ({ ...current, minimaxCreditsPerYuan: parseDecimal(event.target.value) }))} required step="0.01" type="number" value={pricingForm.minimaxCreditsPerYuan ?? ''} />
                </label>
                <label>
                  <span>MiniMax 每条最低积分</span>
                  <input aria-label="MiniMax 每条最低积分" min="1" max="1000000" onChange={(event) => setPricingForm((current) => ({ ...current, minimaxMinimumCredits: parsePrice(event.target.value) }))} required step="1" type="number" value={pricingForm.minimaxMinimumCredits ?? ''} />
                </label>
                <label>
                  <span>方舟定价倍率 · 积分 / 每 1 元成本</span>
                  <input aria-label="方舟定价倍率" min="1" max="1000" onChange={(event) => setPricingForm((current) => ({ ...current, arkCreditsPerYuan: parseDecimal(event.target.value) }))} required step="0.01" type="number" value={pricingForm.arkCreditsPerYuan ?? ''} />
                </label>
                <label>
                  <span>方舟每条最低积分</span>
                  <input aria-label="方舟每条最低积分" min="1" max="1000000" onChange={(event) => setPricingForm((current) => ({ ...current, arkMinimumCredits: parsePrice(event.target.value) }))} required step="1" type="number" value={pricingForm.arkMinimumCredits ?? ''} />
                </label>
                <label>
                  <span>积分折合人民币（仅展示）</span>
                  <input aria-label="积分折合人民币" min="0.001" max="100" onChange={(event) => setPricingForm((current) => ({ ...current, creditYuanHint: parseDecimal(event.target.value) }))} required step="0.001" type="number" value={pricingForm.creditYuanHint ?? ''} />
                </label>
              </div>
              <div className="admin-per-video-preview" aria-label="按条报价预览">
                <div className="admin-per-video-preview-head"><span>规格（5 秒，无参考视频）</span><span>官方成本</span><span>用户报价</span><span>毛利率</span></div>
                {MINIMAX_PREVIEW_SPECS.map(([model, resolution]) => {
                  const cost = minimaxEstimatedCostFen(model, resolution, 5) / 100;
                  const credits = calculateMinimaxCreditCost(model, resolution, 5, 0, 0, pricingForm);
                  const hint = Number(pricingForm.creditYuanHint);
                  const revenue = credits != null && Number.isFinite(hint) && hint > 0 ? credits * hint : null;
                  const margin = revenue != null && revenue > 0 ? Math.round((1 - cost / revenue) * 100) : null;
                  return (
                    <div className="admin-per-video-preview-row" key={`${model}-${resolution}`}>
                      <span>{videoModelDisplayNames[model]} {resolution.toUpperCase()}</span>
                      <span>¥{cost.toFixed(2)}</span>
                      <span>{credits == null ? '—' : `${formatNumber(credits)} 积分${revenue != null ? ` ≈ ¥${revenue.toFixed(2)}` : ''}`}</span>
                      <span className={margin != null && margin < 0 ? 'is-negative' : ''}>{margin == null ? '—' : `${margin}%`}</span>
                    </div>
                  );
                })}
                {ARK_PREVIEW_SPECS.map(([model, resolution]) => {
                  const cost = arkEstimatedCostYuan(model, resolution, '16:9', 5);
                  const credits = calculateArkCreditCost(model, resolution, '16:9', 5, 0, pricingForm);
                  const hint = Number(pricingForm.creditYuanHint);
                  const revenue = credits != null && Number.isFinite(hint) && hint > 0 ? credits * hint : null;
                  const margin = revenue != null && revenue > 0 ? Math.round((1 - cost / revenue) * 100) : null;
                  return (
                    <div className="admin-per-video-preview-row" key={`${model}-${resolution}`}>
                      <span>{videoModelDisplayNames[model].replace(' · 方舟按条', '')} · 方舟 {resolution.toUpperCase()}</span>
                      <span>¥{cost.toFixed(2)}</span>
                      <span>{credits == null ? '—' : `${formatNumber(credits)} 积分${revenue != null ? ` ≈ ¥${revenue.toFixed(2)}` : ''}`}</span>
                      <span className={margin != null && margin < 0 ? 'is-negative' : ''}>{margin == null ? '—' : `${margin}%`}</span>
                    </div>
                  );
                })}
              </div>
            </div>

            {Object.keys(zexiModels).length > 0 && (
              <div className="admin-pricing-group">
                <div className="admin-pricing-group-title"><Video size={17} /><strong>泽西视频</strong><span>默认下架，配置对应分组密钥并查询权限后可手动上架。官网维护中的模型可能调用失败。</span></div>
                <div className="admin-pricing-fields admin-per-video-fields">
                  <label>
                    <span>泽西定价倍率 · 积分 / 每 1 元成本</span>
                    <input aria-label="泽西定价倍率" min="1" max="1000" onChange={(event) => setPricingForm((current) => ({ ...current, zexiCreditsPerYuan: parseDecimal(event.target.value) }))} required step="0.01" type="number" value={pricingForm.zexiCreditsPerYuan ?? ''} />
                  </label>
                  <label>
                    <span>泽西每条最低积分</span>
                    <input aria-label="泽西每条最低积分" min="1" max="1000000" onChange={(event) => setPricingForm((current) => ({ ...current, zexiMinimumCredits: parsePrice(event.target.value) }))} required step="1" type="number" value={pricingForm.zexiMinimumCredits ?? ''} />
                  </label>
                </div>
                <p className="admin-per-video-hint">报价示例为 16:9、5 秒、无参考视频。输入和成片合计计费时，万相参考视频总秒数向上取整，HappyWan 四舍五入。</p>
                <div className="admin-video-model-grid">
                  {Object.entries(zexiModels).map(([model, info]) => (
                    <article key={model} className={`admin-video-model-card ${isModelAvailable('', model, availability) ? '' : 'is-unlisted'}`}>
                      <div className="admin-model-card-heading"><strong title={info.id}>{info.label}</strong>{listingSwitch(model, videoModelDisplayNames[model])}</div>
                      <div className="admin-per-video-hint">{zexiStatusLabels[info.status]} · {zexiUnitLabels[zexiPricing[model]?.unit]}</div>
                      {Object.keys(zexiPricing[model]?.rates || {}).map((resolution) => {
                        const cost = zexiEstimatedCostYuan(model, resolution, '16:9', 5);
                        const credits = calculateZexiCreditCost(model, resolution, '16:9', 5, 0, pricingForm);
                        return <div className="admin-per-video-hint" key={resolution}>{resolution.toUpperCase()} · 成本 {cost == null ? '—' : `¥${cost.toFixed(2)}`} · {credits ?? '—'} 积分</div>;
                      })}
                    </article>
                  ))}
                </div>
              </div>
            )}

            {pricingForm.novelVideoModels ? (
              <div className="admin-pricing-group">
                <div className="admin-pricing-group-title"><Clapperboard size={17} /><strong>即梦新版通道（短剧 CLI）</strong><span>按模型 × 分辨率定价 · 积分 / 5 秒 · 按秒线性计费</span></div>
                <p className="admin-per-video-hint">
                  新模型只在即梦短剧 CLI 提供，使用同一批即梦账号，但需要在「即梦账号」页单独完成「短剧 CLI 授权」。
                  默认价格是按官方报价推算的暂定值，默认全部下架；请核对后再逐个上架。标「待核价」的是占位价，先点上方「检测新模型」取得官方报价，再改价上架。Seedream 5.5 的价格在下方「图片模型」里。
                </p>
                <div className="admin-extra-pricing-grid">
                  {Object.entries(pricingForm.novelVideoModels).filter(([model]) => !novelFinalModels.includes(model)).map(([model, resolutions]) => {
                    const label = modelDisplayName('text2video', model);
                    return (
                      <div className={`admin-extra-pricing-card ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                        <div className="admin-model-card-heading"><strong>{label}</strong>{listingSwitch(model, label)}</div>
                        <div className="admin-pricing-fields">
                          {Object.entries(resolutions).map(([resolution, value]) => (
                            <label key={`${model}-${resolution}`}>
                              <span>{resolution.toUpperCase()} · 官方约 {officialCredits(model, resolution)}</span>
                              <input aria-label={`${label} ${resolution.toUpperCase()}积分`} min="1" max="1000000" onChange={(event) => updateNestedPricing('novelVideoModels', model, resolution, event.target.value)} required step="1" type="number" value={value} />
                            </label>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                </div>
                <div className="admin-extra-pricing-grid">
                  {Object.entries(novelDraftFinalModels).map(([draftModel, finalModel]) => {
                    const label = `${modelDisplayName('text2video', draftModel)}转正片`;
                    return (
                      <div className={`admin-extra-pricing-card ${availability?.enabled?.[finalModel] === false ? 'is-unlisted' : ''}`} key={finalModel}>
                        <div className="admin-model-card-heading"><strong>{label}</strong>{listingSwitch(finalModel, label)}</div>
                        <small className="admin-per-video-hint">样片在 7 天内转 1080p 正片，另行计费；上架后历史卡片上出现「转为正片」。</small>
                        <div className="admin-pricing-fields">
                          {Object.entries(pricingForm.novelVideoModels[finalModel] || {}).map(([resolution, value]) => (
                            <label key={`final-${resolution}`}>
                              <span>{resolution.toUpperCase()} · 积分 / 5 秒 · 官方约 {officialCredits(finalModel, resolution)}</span>
                              <input aria-label={`${label} ${resolution.toUpperCase()}积分`} min="1" max="1000000" onChange={(event) => updateNestedPricing('novelVideoModels', finalModel, resolution, event.target.value)} required step="1" type="number" value={value} />
                            </label>
                          ))}
                        </div>
                      </div>
                    );
                  })}
                  {pricingForm.videoUpscale ? (
                    <div className={`admin-extra-pricing-card ${availability?.enabled?.[novelUpscaleModel] === false ? 'is-unlisted' : ''}`}>
                      <div className="admin-model-card-heading"><strong>视频超分</strong>{listingSwitch(novelUpscaleModel, '视频超分')}</div>
                      <small className="admin-per-video-hint">积分 / 每秒视频。官方无法预估此项价格：快速版实测约 1 即梦积分 / 秒，其余为暂定值，请对照服务日志里的实扣积分校准后再上架。</small>
                      {Object.entries(pricingForm.videoUpscale).map(([mode, targets]) => (
                        <div className="admin-pricing-fields" key={`upscale-${mode}`}>
                          {Object.entries(targets).map(([resolution, value]) => (
                            <label key={`upscale-${mode}-${resolution}`}>
                              <span>{videoUpscaleModeLabels[mode] || mode} · {resolution.toUpperCase()}</span>
                              <input aria-label={`视频超分 ${videoUpscaleModeLabels[mode] || mode} ${resolution.toUpperCase()}积分`} min="1" max="1000000" onChange={(event) => updateNestedPricing('videoUpscale', mode, resolution, event.target.value)} required step="1" type="number" value={value} />
                            </label>
                          ))}
                        </div>
                      ))}
                    </div>
                  ) : null}
                </div>
              </div>
            ) : null}

            <div className="admin-pricing-group">
              <div className="admin-pricing-group-title"><Image size={17} /><strong>图片模型</strong><span>按输出分辨率计价 · 积分 / 张</span></div>
              <div className="admin-image-pricing-table" style={{ '--image-price-columns': imageResolutions.length }}>
                <div className="admin-image-pricing-head" aria-hidden="true"><span>模型名称</span>{imageResolutions.map((resolution) => <span key={resolution}>{resolution.toUpperCase()}</span>)}<span>上架状态</span></div>
                {Object.entries(pricingForm.imageModels).map(([model, resolutions]) => (
                  <div className={`admin-image-pricing-row ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                    <strong>{modelDisplayName('text2image', model)}</strong>
                    {imageResolutions.map((resolution) => (
                      resolution in resolutions ? (
                        <label key={resolution} className="admin-image-resolution-field">
                          <span>{resolution.toUpperCase()}</span>
                          <input aria-label={`${modelDisplayName('text2image', model)} ${resolution.toUpperCase()}积分`} min="1" max="1000000" onChange={(event) => updateImagePricing(model, resolution, event.target.value)} required step="1" type="number" value={resolutions[resolution]} />
                        </label>
                      ) : <span className="admin-price-unsupported" key={resolution} aria-label={`${resolution.toUpperCase()}不支持`}>—</span>
                    ))}
                    {listingSwitch(model, modelDisplayName('text2image', model))}
                  </div>
                ))}
              </div>
            </div>

            <div className="admin-pricing-group compact">
              <div className="admin-pricing-group-title"><Coins size={17} /><strong>其他生成项</strong><span>独立服务与分辨率倍率</span></div>
              <div className="admin-extra-pricing-grid">
                <div className="admin-extra-pricing-card">
                  <div className="admin-model-card-heading"><strong>图片放大</strong>{listingSwitch('image_upscale', '图片放大')}</div>
                  <div className="admin-pricing-fields">
                {Object.entries(pricingForm.imageUpscale).map(([resolution, value]) => (
                  <label key={`upscale-${resolution}`}>
                    <span>{resolution.toUpperCase()} · 积分 / 张</span>
                    <input aria-label={`图片放大 ${resolution.toUpperCase()}积分`} min="1" max="1000000" onChange={(event) => updatePricingMap('imageUpscale', resolution, event.target.value)} required step="1" type="number" value={value} />
                  </label>
                ))}
                  </div>
                </div>
                <div className="admin-extra-pricing-card">
                  <div className="admin-model-card-heading"><strong>智能多帧</strong>{listingSwitch('multiframe2video', '智能多帧')}</div>
                  <label className="admin-model-price-field">
                    <span>基础积分</span>
                    <div><input aria-label="智能多帧基础积分" min="1" max="1000000" onChange={(event) => setPricingForm((current) => ({ ...current, multiframePer5Seconds: parsePrice(event.target.value) }))} required step="1" type="number" value={pricingForm.multiframePer5Seconds} /><small>/ 5 秒</small></div>
                  </label>
                </div>
              </div>
              <div className="admin-resolution-pricing">
                <div><strong>视频分辨率倍率</strong><small>基础积分 × 时长计费份数 × 分辨率倍率</small></div>
                <div className="admin-pricing-fields">
                {Object.entries(pricingForm.videoResolutionMultipliers).map(([resolution, value]) => (
                  <label key={`multiplier-${resolution}`}>
                    <span>{resolution.toUpperCase()} 倍率</span>
                    <input aria-label={`${resolution.toUpperCase()}分辨率倍率`} min="1" max="1000000" onChange={(event) => updatePricingMap('videoResolutionMultipliers', resolution, event.target.value)} required step="1" type="number" value={value} />
                  </label>
                ))}
                </div>
              </div>
            </div>

            <div className="admin-pricing-actions">
              <div className="admin-pricing-save-status"><span className={pricesChanged ? 'is-dirty' : ''}>{pricesChanged ? '有未保存的定价修改' : '定价已同步'}</span><small>{pricingForm.updatedAt ? `最近保存 ${formatDate(pricingForm.updatedAt)}` : '当前使用系统默认价格'}</small></div>
              <button className="primary-button" disabled={pricingAction === 'save' || !pricesChanged} type="submit">
                {pricingAction === 'save' ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
                {pricingAction === 'save' ? '保存中' : '保存全部定价'}
              </button>
            </div>
          </form>
        ) : <p className="admin-pricing-loading">正在读取价格配置...</p>}
        {pricingError ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={16} />{pricingError}</div> : null}
        {pricingMessage ? <div className="admin-billing-message success" role="status"><Check size={16} />{pricingMessage}</div> : null}
      </section>
      </AdminTabPanel>

      <AdminTabPanel id="billing-notify" active={section}>
      <section className="admin-notification-config">
        <div className="admin-billing-subhead">
          <div>
            <span>QQ 群通知</span>
            <strong>QQ 群机器人</strong>
          </div>
          <BellRing size={18} />
        </div>
        <form onSubmit={handleNotificationSubmit}>
          <label className="admin-notification-toggle">
            <input
              type="checkbox"
              checked={qqForm.qqBotEnabled}
              onChange={(event) => updateQqForm('qqBotEnabled', event.target.checked)}
            />
            <span aria-hidden="true" />
            <strong>启用 QQ 群告警推送</strong>
          </label>
          <label>
            <span>机器人 AppID</span>
            <input
              type="text"
              value={qqForm.qqBotAppId}
              onChange={(event) => updateQqForm('qqBotAppId', event.target.value)}
              placeholder="QQ 开放平台 AppID"
              maxLength="128"
              autoComplete="off"
            />
          </label>
          <label>
            <span>ClientSecret</span>
            <input
              type="password"
              value={qqForm.qqBotClientSecret}
              onChange={(event) => updateQqForm('qqBotClientSecret', event.target.value)}
              placeholder={notificationConfig?.qqBotClientSecretSet ? '留空保持当前密钥' : 'QQ Bot ClientSecret'}
              maxLength="4096"
              autoComplete="new-password"
            />
          </label>
          <label>
            <span>QQ群 OpenID</span>
            <input
              type="text"
              value={qqForm.qqBotGroupOpenId}
              onChange={(event) => updateQqForm('qqBotGroupOpenId', event.target.value)}
              placeholder="group_openid"
              maxLength="512"
              autoComplete="off"
            />
          </label>
          <div className="admin-notification-actions">
            <button className="primary-button" disabled={Boolean(notificationAction)} type="submit">
              {notificationAction === 'save' ? <Loader2 className="spin" size={16} /> : <Save size={16} />}
              {notificationAction === 'save' ? '正在验证' : '保存配置'}
            </button>
            <button
              className="secondary-link-button"
              disabled={Boolean(notificationAction) || !notificationConfig?.qqBotEnabled || !notificationConfig?.qqBotClientSecretSet}
              onClick={onTestNotificationConfig}
              type="button"
            >
              {notificationAction === 'test' ? <Loader2 className="spin" size={16} /> : <Send size={16} />}
              {notificationAction === 'test' ? '正在发送' : '发送测试通知'}
            </button>
            <em className={notificationConfig?.qqBotEnabled ? 'enabled' : ''}>
              {notificationConfig?.qqBotEnabled ? '已启用' : '未启用'}
            </em>
          </div>
        </form>
        {notificationError ? (
          <div className="admin-billing-message error" role="alert">
            <AlertTriangle size={16} />
            {notificationError}
          </div>
        ) : null}
        {notificationMessage ? (
          <div className="admin-billing-message success" role="status">
            <Check size={16} />
            {notificationMessage}
          </div>
        ) : null}
      </section>

      </AdminTabPanel>
    </section>
  );
}
