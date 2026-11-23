import { useState } from 'react';
import { AlertTriangle, Coins, Loader2, Save } from 'lucide-react';
import { apiRequest } from '../utils/api';

function PackagePricingForm({ item, token, onSaved }) {
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const values = draft || item;

  function update(field, value) {
    setDraft((current) => ({ ...(current || item), [field]: value }));
    setMessage('');
    setError('');
  }

  async function save(event) {
    event.preventDefault();
    if (!draft || saving) return;
    setSaving(true);
    setMessage('');
    setError('');
    try {
      const updated = await apiRequest(`/admin/recharge-packages/${encodeURIComponent(item.id)}`, {
        method: 'PUT',
        authToken: token,
        body: JSON.stringify({
          credits: Number(draft.credits),
          priceCny: draft.priceCny,
          originalPriceCny: draft.originalPriceCny === '' ? null : draft.originalPriceCny,
        }),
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

  return (
    <form className="admin-pricing-group admin-recharge-price-form" aria-label={item.label} onSubmit={save}>
      <strong>{item.label}</strong>
      <label>
        <span>到账积分</span>
        <input type="number" min="1" step="1" required disabled={saving}
          value={values.credits} onChange={(event) => update('credits', event.target.value)} />
      </label>
      <label>
        <span>售价（元）</span>
        <input type="number" min="0.01" step="0.01" required disabled={saving}
          value={values.priceCny} onChange={(event) => update('priceCny', event.target.value)} />
      </label>
      <label>
        <span>划线原价（选填）</span>
        <input type="number" min="0.01" step="0.01" disabled={saving}
          value={values.originalPriceCny ?? ''} onChange={(event) => update('originalPriceCny', event.target.value)} />
      </label>
      <button className="primary-button" type="submit" disabled={!draft || saving}>
        {saving ? <Loader2 className="spin" size={15} /> : <Save size={15} />}
        保存
      </button>
      {message ? <small role="status">{message}</small> : null}
      {error ? <div className="admin-billing-message error" role="alert"><AlertTriangle size={15} />{error}</div> : null}
    </form>
  );
}

export default function AdminRechargePricing({ packages, token, onSaved }) {
  if (!packages?.length) return null;
  return (
    <section className="admin-pricing-config" aria-labelledby="admin-recharge-pricing-title">
      <div className="admin-billing-subhead">
        <div>
          <strong id="admin-recharge-pricing-title">充值套餐定价</strong>
          <small>保存后更新用户充值页。已有申请和已生成的兑换码按原金额和积分处理。</small>
        </div>
        <Coins size={18} />
      </div>
      {packages.map((item) => <PackagePricingForm key={item.id} item={item} token={token} onSaved={onSaved} />)}
    </section>
  );
}
