import { useEffect, useState } from 'react';
import { Download, Loader2 } from 'lucide-react';
import { apiRequest } from '../utils/api';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';

const codesPath = '/admin/recharge-codes';

function downloadCodesFile(codes, filename) {
  const file = new Blob([`${codes.join('\n')}\n`], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(file);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function AdminRechargeCodes({ packages = [], token, exports: codeExports = [], setExports }) {
  const eligiblePackages = packages.filter((item) => !item.firstPurchaseOnly);
  const [packageId, setPackageId] = useState('');
  const [quantity, setQuantity] = useState('10');
  const [batches, setBatches] = useState([]);
  const [batchError, setBatchError] = useState('');
  const [code, setCode] = useState('');
  const [codeInfo, setCodeInfo] = useState(null);
  const [action, setAction] = useState('');
  const [error, setError] = useState('');
  const selectedId = packageId || eligiblePackages[0]?.id || '';
  const selectedPackage = eligiblePackages.find((item) => item.id === selectedId);

  useEffect(() => {
    const controller = new AbortController();
    apiRequest(`${codesPath}/batches`, { authToken: token, signal: controller.signal, requestPolicy: { timeoutMs: 12000 } })
      .then(data => { if (!controller.signal.aborted) { setBatches(data); setBatchError(''); } })
      .catch((cause) => { if (!controller.signal.aborted) setBatchError(cause.message); });
    return () => controller.abort();
  }, [token]);

  async function refreshBatches() {
    try {
      setBatches(await apiRequest(`${codesPath}/batches`, { authToken: token, cache: 'no-store', requestPolicy: { timeoutMs: 12000 } }));
      setBatchError('');
    } catch {
      setBatchError('批次列表暂未更新，请刷新列表，无需重复操作。');
    }
  }

  async function issue(event) {
    event.preventDefault();
    if (action || !selectedPackage) return;
    setAction('issue');
    setError('');
    try {
      const batch = await apiRequest(`${codesPath}/batches`, {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({
          packageId: selectedId,
          quantity: Number(quantity),
          credits: selectedPackage.credits,
          priceCny: selectedPackage.priceCny,
        }),
      });
      setExports((current) => [{ ...batch, packageId: selectedId, label: selectedPackage.label, downloaded: false }, ...current]);
      await refreshBatches();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setAction('');
    }
  }

  function downloadCodes(issued) {
    downloadCodesFile(issued.codes, `recharge-${issued.packageId}-${issued.id}.txt`);
    setExports(current => current.map(item => item.id === issued.id ? { ...item, downloaded: true } : item));
  }

  function forgetCodes(issued) {
    if (!window.confirm('清除此批次的下载内容？已生成的兑换码仍有效，清除后无法重新下载。')) return;
    setExports(current => current.filter(item => item.id !== issued.id));
  }

  async function checkCode(operation) {
    if (action || !code.trim()) return;
    if (operation === 'revoke' && !window.confirm('确认作废此兑换码？作废后用户将无法兑换。')) return;
    setAction(operation);
    setError('');
    try {
      setCodeInfo(await apiRequest(`${codesPath}/${operation}`, {
        method: 'POST',
        authToken: token,
        body: JSON.stringify({ code: code.trim() }),
      }));
      await refreshBatches();
    } catch (cause) {
      setError(cause.message);
    } finally {
      setAction('');
    }
  }

  return (
    <section className="admin-pricing-config" aria-labelledby="admin-recharge-codes-title">
      <div className="admin-billing-subhead">
        <div>
          <strong id="admin-recharge-codes-title">链动小铺兑换码</strong>
          <small>核对常规商品的积分和售价后生成卡密。每行一枚，导入对应档位。</small>
        </div>
      </div>
      <form className="admin-pricing-group admin-code-form" onSubmit={issue}>
        <label>
          <span>充值套餐</span>
          <select value={selectedId} disabled={Boolean(action)} onChange={(event) => setPackageId(event.target.value)}>
            {eligiblePackages.map((item) => (
              <option key={item.id} value={item.id}>{item.label} · {formatNumber(item.credits)} 积分 · {formatCny(item.priceCny)}</option>
            ))}
          </select>
        </label>
        <label>
          <span>生成数量</span>
          <input type="number" min="1" max="200" step="1" required value={quantity}
            disabled={Boolean(action)} onChange={(event) => setQuantity(event.target.value)} />
        </label>
        <button className="primary-button" type="submit" disabled={!selectedPackage || Boolean(action)}>
          {action === 'issue' ? <Loader2 className="spin" size={15} /> : null} 生成兑换码
        </button>
      </form>
      {codeExports.map(issued => (
        <div key={issued.id} className="admin-billing-message admin-code-export" role="status">
          <span>{issued.label} · 已生成 {issued.codes.length} 枚 · 批次 {issued.id.slice(0, 8)}。
            {issued.downloaded ? '已发起下载，请检查 TXT 文件。' : '请在刷新或离开后台前下载 TXT，后台仅保留校验摘要。'}</span>
          <button className="ghost-button" type="button" onClick={() => downloadCodes(issued)}><Download size={15} /> 下载 TXT</button>
          <button className="ghost-button" type="button" onClick={() => forgetCodes(issued)}>清除此批下载</button>
        </div>
      ))}
      <form className="admin-pricing-group admin-code-form" onSubmit={(event) => { event.preventDefault(); checkCode('lookup'); }}>
        <label>
          <span>售后查询</span>
          <input autoComplete="off" disabled={Boolean(action)} maxLength={80} placeholder="粘贴订单发出的兑换码"
            spellCheck={false} value={code} onChange={(event) => { setCode(event.target.value); setCodeInfo(null); }} />
        </label>
        <button className="ghost-button" type="submit" disabled={!code.trim() || Boolean(action)}>查询兑换状态</button>
        {codeInfo && !codeInfo.redeemedAt && !codeInfo.revokedAt ? (
          <button className="ghost-button" type="button" disabled={Boolean(action)} onClick={() => checkCode('revoke')}>作废此码</button>
        ) : null}
        {codeInfo ? (
          <small role="status">
            {codeInfo.packageLabel} · {formatNumber(codeInfo.credits)} 积分 · {codeInfo.revokedAt ? '已作废' : codeInfo.redeemedAt
              ? `已兑换 · ${formatDate(codeInfo.redeemedAt)} · 账号 ID ${codeInfo.redeemedBy}` : '未兑换'}
          </small>
        ) : null}
      </form>
      {error ? <div className="admin-billing-message error" role="alert">{error}</div> : null}
      <div className="admin-billing-subhead">
        <div><strong>最近生成批次</strong><small>未核销包含链动小铺未售和售出后尚未兑换的卡密。</small></div>
        <button className="ghost-button" type="button" disabled={Boolean(action)} onClick={refreshBatches}>刷新</button>
      </div>
      {batchError ? <p className="admin-billing-message error" role="alert">{batchError}</p> : null}
      <div className="admin-recharge-list">
        {batches.length === 0 ? (batchError ? null : <p>暂无批次</p>) : batches.map((batch) => (
          <article className="admin-code-batch" key={batch.id}>
            <div>
              <strong>{batch.packageLabel} · {formatNumber(batch.credits)} 积分 · {formatCny(batch.priceFen / 100)}</strong>
              <small>{formatDate(batch.createdAt)} · {batch.id}</small>
            </div>
            <span>生成 {batch.quantity} · 未核销 {batch.quantity - batch.redeemed - batch.revoked} · 已兑换 {batch.redeemed} · 已作废 {batch.revoked}</span>
          </article>
        ))}
      </div>
    </section>
  );
}
