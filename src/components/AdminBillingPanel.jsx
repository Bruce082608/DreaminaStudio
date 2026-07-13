import { useMemo, useState } from 'react';
import { AlertTriangle, Check, Coins, CreditCard, Loader2, Plus, X } from 'lucide-react';
import { formatCny, formatDate, formatNumber } from '../utils/formatters';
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

export default function AdminBillingPanel({
  actionKey,
  billing,
  error,
  message,
  onDecision,
  onGrant,
  rechargeRequests,
  transactions,
}) {
  const [amount, setAmount] = useState('500');
  const [reason, setReason] = useState('管理员创作额度补充');
  const [formError, setFormError] = useState('');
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
