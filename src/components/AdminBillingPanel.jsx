import { useMemo, useState } from 'react';
import { AlertTriangle, BellRing, Check, Coins, CreditCard, Gauge, Image, Loader2, Plus, Save, Send, Video, X } from 'lucide-react';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';
import { modelDisplayName, videoModelDisplayNames } from '../config/creation';
import '../styles/admin-billing.css';

const transactionLabels = {
  admin_grant: '管理员自助加分',
  recharge: '用户充值到账',
};

const requestLabels = {
  approved: '已通过',
  pending: '待审核',
  rejected: '已拒绝',
};

function ModelListingSwitch({ model, label, availability, action, onToggle }) {
  const enabled = availability?.enabled?.[model] !== false;
  return (
    <div className="admin-model-listing">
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

export default function AdminBillingPanel({
  actionKey,
  billing,
  error,
  message,
  notificationAction,
  notificationConfig,
  notificationError,
  notificationMessage,
  onDecision,
  onGrant,
  onSaveNotificationConfig,
  onSavePricing,
  onTestNotificationConfig,
  pricing,
  pricingAction,
  pricingError,
  pricingMessage,
  rechargeRequests,
  transactions,
  availability,
  modelAction,
  modelError,
  modelMessage,
  onModelToggle,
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
  const billingTransactions = useMemo(
    () => transactions.filter((item) => ['admin_grant', 'recharge'].includes(item.type)),
    [transactions],
  );

  async function handleGrant(event) {
    event.preventDefault();
    const numericAmount = Number(amount);
    if (!Number.isInteger(numericAmount) || numericAmount < 1 || numericAmount > 1_000_000) {
      setFormError('请输入 1 到 1,000,000 之间的整数积分。');
      return;
    }
    if (reason.trim().length < 2) {
      setFormError('请填写本次加分原因。');
      return;
    }
    setFormError('');
    await onGrant({ amount: numericAmount, reason: reason.trim() });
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

  async function handlePricingSubmit(event) {
    event.preventDefault();
    if (!pricingForm) return;
    await onSavePricing(pricingForm);
  }

  const modelEntries = Object.entries(availability?.enabled || {});
  const listedCount = modelEntries.filter(([, enabled]) => enabled).length;
  const pricesChanged = JSON.stringify(pricingForm) !== JSON.stringify(pricing);
  function listingSwitch(model, label) {
    return <ModelListingSwitch model={model} label={label} availability={availability} action={modelAction} onToggle={onModelToggle} />;
  }

  return (
    <section className="admin-panel billing-admin-panel">
      <div className="section-heading">
        <span>
          <CreditCard size={18} />
          积分与充值
        </span>
        <small>充值审核、资金流水与管理员自助额度</small>
      </div>

      <div className="admin-credit-summary">
        <div>
          <span>我的可用积分</span>
          <strong>{formatNumber(billing?.balance ?? 0, '0')}</strong>
          <small>管理员加分不会计入充值收入</small>
        </div>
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
              <div className="admin-pricing-group-title"><Image size={17} /><strong>图片模型</strong><span>按输出分辨率计价 · 积分 / 张</span></div>
              <div className="admin-image-pricing-table">
                <div className="admin-image-pricing-head" aria-hidden="true"><span>模型名称</span><span>1.5K</span><span>2K</span><span>4K</span><span>上架状态</span></div>
                {Object.entries(pricingForm.imageModels).map(([model, resolutions]) => (
                  <div className={`admin-image-pricing-row ${availability?.enabled?.[model] === false ? 'is-unlisted' : ''}`} key={model}>
                    <strong>{modelDisplayName('text2image', model)}</strong>
                    {['1.5k', '2k', '4k'].map((resolution) => (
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

      <section className="admin-notification-config">
        <div className="admin-billing-subhead">
          <div>
            <span>充值通知</span>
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
            <strong>启用 QQ 群充值提醒</strong>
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

      <div className="admin-billing-grid">
        <section>
          <div className="admin-billing-subhead">
            <div>
              <span>充值申请</span>
              <strong>{rechargeRequests.length} 条记录</strong>
            </div>
            <Coins size={18} />
          </div>
          <div className="admin-recharge-list">
            {rechargeRequests.length === 0 ? (
              <p>暂无充值申请。</p>
            ) : (
              rechargeRequests.map((requestItem) => (
                <article key={requestItem.id}>
                  <div>
                    <strong>{requestItem.userEmail}</strong>
                    <span>{requestItem.packageLabel} / {requestItem.credits} 积分 / {formatCny(requestItem.priceCny)}</span>
                    <small>{formatDate(requestItem.createdAt)}</small>
                  </div>
                  <div>
                    <span className={`status-pill ${requestItem.status === 'approved' ? 'done' : requestItem.status === 'rejected' ? 'failed' : 'queued'}`}>
                      {requestLabels[requestItem.status] || requestItem.status}
                    </span>
                    {requestItem.status === 'pending' ? (
                      <div className="admin-recharge-actions">
                        <button
                          type="button"
                          title="通过充值申请"
                          disabled={Boolean(actionKey)}
                          onClick={() => onDecision(requestItem.id, true)}
                        >
                          {actionKey === requestItem.id ? <Loader2 className="spin" size={15} /> : <Check size={15} />}
                        </button>
                        <button
                          className="reject"
                          type="button"
                          title="拒绝充值申请"
                          disabled={Boolean(actionKey)}
                          onClick={() => onDecision(requestItem.id, false)}
                        >
                          <X size={15} />
                        </button>
                      </div>
                    ) : null}
                  </div>
                </article>
              ))
            )}
          </div>
        </section>

        <section>
          <div className="admin-billing-subhead">
            <div>
              <span>充值与加分流水</span>
              <strong>{billingTransactions.length} 条记录</strong>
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
                    <span>{transactionLabels[transaction.type] || transaction.type}</span>
                    <small>{transaction.description} / {formatDate(transaction.createdAt)}</small>
                  </div>
                  <div>
                    <strong>+{formatNumber(transaction.amount)}</strong>
                    <small>余额 {formatNumber(transaction.balanceAfter)}</small>
                  </div>
                </article>
              ))
            )}
          </div>
        </section>
      </div>
    </section>
  );
}
