import { useState } from 'react';
import { AlertTriangle, Coins, Link2, Loader2, Save } from 'lucide-react';
import { apiRequest } from '../utils/api';

function PackagePricingForm({
  item,
  token,
  onSaved,
  redeemRechargeEnabled,
  activePurchaseUrl,
  envPurchaseUrl,
}) {
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [toggling, setToggling] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');

  const values = draft ? { ...item, ...draft } : item;
  const hasChanges = Boolean(draft && Object.keys(draft).length > 0);
  const isEnabled = item.enabled !== false;
  const needsPurchaseUrl = isEnabled && redeemRechargeEnabled && !activePurchaseUrl;
  const currentUrlValue = String(values.purchaseUrl ?? '');

  function update(field, value) {
    setDraft((current) => ({ ...(current || {}), [field]: value }));
    setMessage('');
    setError('');
  }

  async function toggleEnabled() {
    if (toggling || saving) return;
    const nextEnabled = !isEnabled;
    setToggling(true);
    setMessage('');
    setError('');
    try {
      const updated = await apiRequest(`/admin/recharge-packages/${encodeURIComponent(item.id)}/enabled`, {
        method: 'PATCH',
        authToken: token,
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      onSaved(updated);
      setMessage(nextEnabled ? '已上线' : '已下架');
    } catch (cause) {
      setError(cause.message);
    } finally {
      setToggling(false);
    }
  }

  async function save(event) {
    event.preventDefault();
    if (!hasChanges || saving || toggling) return;
    setSaving(true);
    setMessage('');
    setError('');
    try {
      const payload = {
        credits: Number(values.credits),
        priceCny: values.priceCny,
        originalPriceCny:
          values.originalPriceCny === '' || values.originalPriceCny == null
            ? null
            : values.originalPriceCny,
      };
      if ('label' in draft) {
        payload.label = String(draft.label ?? '').trim();
      }
      if ('badge' in draft) {
        const trimmedBadge = String(draft.badge ?? '').trim();
        payload.badge = trimmedBadge === '' ? null : trimmedBadge;
      }
      if ('purchaseUrl' in draft) {
        const trimmedUrl = String(draft.purchaseUrl ?? '').trim();
        payload.purchaseUrl = trimmedUrl === '' ? null : trimmedUrl;
      }
      const updated = await apiRequest(`/admin/recharge-packages/${encodeURIComponent(item.id)}`, {
        method: 'PUT',
        authToken: token,
        body: JSON.stringify(payload),
      });
      onSaved(updated);
      setDraft(null);
      setMessage('已保存');
    } catch (cause) {
      setError(cause.message);
    } finally {
      setSaving(false);
    }
  }

  const statusText = !isEnabled
    ? '已下架'
    : needsPurchaseUrl
      ? '待绑定小铺链接'
      : '已开放购买';
  const statusClass = !isEnabled
    ? 'is-unlisted'
    : needsPurchaseUrl
      ? 'is-warning'
      : 'is-listed';

  return (
    <form
      className={`admin-pricing-group admin-recharge-price-form ${!isEnabled ? 'is-unlisted' : needsPurchaseUrl ? 'is-needs-url' : ''}`}
      aria-label={item.label}
      onSubmit={save}
    >
      <div className="admin-recharge-card-head">
        <div className="admin-recharge-card-title">
          <strong>{item.label}</strong>
          {item.badge ? <span className="admin-recharge-badge-preview">{item.badge}</span> : null}
          <code className="admin-recharge-id-tag">{item.id}</code>
        </div>
        <div className="admin-model-listing">
          <span className={`admin-model-status ${statusClass}`}>
            <i aria-hidden="true" />{statusText}
          </span>
          <button
            aria-label={`${item.label}上下架`}
            aria-checked={isEnabled}
            className="admin-model-switch"
            disabled={toggling || saving}
            onClick={toggleEnabled}
            role="switch"
            title={isEnabled ? '点击下架（前台显示暂未开放购买）' : '点击重新上线该充值档位'}
            type="button"
          >
            {toggling ? <Loader2 className="spin" size={12} /> : <span />}
          </button>
        </div>
      </div>

      <div className="admin-recharge-fields-grid">
        <label>
          <span>档位名称</span>
          <input
            type="text"
            maxLength={40}
            required
            disabled={saving}
            value={values.label ?? ''}
            onChange={(event) => update('label', event.target.value)}
            placeholder="例如 Light / 体验包"
          />
        </label>
        <label>
          <span>角标（选填）</span>
          <input
            type="text"
            maxLength={24}
            disabled={saving}
            value={values.badge ?? ''}
            onChange={(event) => update('badge', event.target.value)}
            placeholder="例如 推荐 / 长期创作"
          />
        </label>
        <label>
          <span>到账积分</span>
          <input
            type="number"
            min="1"
            step="1"
            required
            disabled={saving}
            value={values.credits}
            onChange={(event) => update('credits', event.target.value)}
          />
        </label>
        <label>
          <span>售价（元）</span>
          <input
            type="number"
            min="0.01"
            step="0.01"
            required
            disabled={saving}
            value={values.priceCny}
            onChange={(event) => update('priceCny', event.target.value)}
          />
        </label>
        <label>
          <span>划线原价（选填）</span>
          <input
            type="number"
            min="0.01"
            step="0.01"
            disabled={saving}
            value={values.originalPriceCny ?? ''}
            onChange={(event) => update('originalPriceCny', event.target.value)}
          />
        </label>
      </div>

      <div className="admin-recharge-url-row">
        <label className="admin-recharge-url-field">
          <span>链动小铺购买链接（选填）</span>
          <input
            type="url"
            maxLength={300}
            disabled={saving}
            value={currentUrlValue}
            onChange={(event) => update('purchaseUrl', event.target.value)}
            placeholder={
              envPurchaseUrl
                ? `留空则仅在价格匹配 .env 时生效（原链接：${envPurchaseUrl}）`
                : 'https://wzyp.cn/item/... 或 https://ldxp.cn/item/...'
            }
          />
        </label>
        <div className="admin-recharge-card-actions">
          {envPurchaseUrl && currentUrlValue.trim() !== envPurchaseUrl ? (
            <button
              className="secondary-link-button"
              type="button"
              disabled={saving || toggling}
              onClick={() => update('purchaseUrl', envPurchaseUrl)}
              title="填入服务器 .env 中该档位原先配置的链动小铺链接，请确认小铺端商品价格已同步"
            >
              <Link2 size={14} />
              填入原小铺链接
            </button>
          ) : null}
          <button className="primary-button" type="submit" disabled={!hasChanges || saving || toggling}>
            {saving ? <Loader2 className="spin" size={15} /> : <Save size={15} />}
            保存
          </button>
        </div>
      </div>

      {needsPurchaseUrl ? (
        <small className="admin-recharge-url-hint">
          {envPurchaseUrl
            ? '价格调整后，.env 旧链接因防串价保护已自动停用（前台显示「暂未开放购买」）。确认链动小铺商品价格与卡密已同步后，点「填入原小铺链接」并保存即可开放购买。'
            : '当前为兑换码充值模式，填写链动小铺商品链接并保存后，用户充值页才会显示「去购买」。'}
        </small>
      ) : null}
      {message ? <small role="status">{message}</small> : null}
      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
    </form>
  );
}

export default function AdminRechargePricing({
  packages,
  token,
  onSaved,
  redeemRechargeEnabled = false,
  rechargeProductUrls = {},
  envPurchaseUrls = {},
}) {
  if (!packages?.length) return null;
  const openCount = packages.filter((item) => {
    if (item.enabled === false) return false;
    return redeemRechargeEnabled ? Boolean(rechargeProductUrls?.[item.id]) : true;
  }).length;
  const closedCount = packages.length - openCount;

  return (
    <section className="admin-pricing-config" aria-labelledby="admin-recharge-pricing-title">
      <div className="admin-billing-subhead">
        <div>
          <strong id="admin-recharge-pricing-title">充值套餐管理与定价</strong>
          <small>可修改档位名称、角标、价格、购买链接及上下架状态；上下架开关即时生效。已生成的兑换码按原金额和积分处理。</small>
        </div>
        <Coins size={18} />
      </div>
      <div className="admin-model-overview">
        <p>{redeemRechargeEnabled ? '当前为链动小铺兑换码模式：档位需同时处于「已上线」且绑定有效小铺链接，前台才显示「去购买」。' : '当前未开启兑换码充值入口（DREAMINA_ENABLE_REDEEM_RECHARGE），积分页不显示购买链接。'}</p>
        <div>
          <span><i className="listed-dot" />{openCount} 个可购买</span>
          <span>{closedCount} 个暂未开放</span>
        </div>
      </div>
      {packages.map((item) => (
        <PackagePricingForm
          key={item.id}
          item={item}
          token={token}
          onSaved={onSaved}
          redeemRechargeEnabled={redeemRechargeEnabled}
          activePurchaseUrl={rechargeProductUrls?.[item.id] || ''}
          envPurchaseUrl={envPurchaseUrls?.[item.id] || ''}
        />
      ))}
    </section>
  );
}
