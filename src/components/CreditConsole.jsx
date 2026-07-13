import { AlertTriangle, ArrowRight, Coins } from 'lucide-react';
import { formatNumber } from '../utils/formatters';
import '../styles/credit-console.css';

export default function CreditConsole({
  activeCreditCost,
  balance,
  billingError,
  hasEnoughCredits,
  onOpenCredits,
}) {
  return (
    <>
      <section className="credit-console" aria-label="当前任务积分预算">
        <div className="credit-balance-block">
          <span>
            <Coins size={17} />
            我的积分
          </span>
          <strong>{formatNumber(balance, '0')}</strong>
          <small className={hasEnoughCredits ? '' : 'warning'}>
            本次预计消耗 {activeCreditCost} 积分
          </small>
        </div>
        <div className="credit-console-action">
          <span>充值套餐、申请进度和完整流水已移至积分中心。</span>
          <button type="button" onClick={onOpenCredits}>
            前往积分中心
            <ArrowRight size={16} />
          </button>
        </div>
      </section>
      {billingError ? (
        <div className="api-error">
          <AlertTriangle size={15} />
          <span>{billingError}</span>
        </div>
      ) : null}
    </>
  );
}
