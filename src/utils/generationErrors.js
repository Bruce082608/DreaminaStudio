import { formatGenerationReason } from './userErrors.js';

export function formatGenerationError(error) {
  const raw = typeof error === 'string' ? error : error?.responseBody || error?.message || '';
  const refund = String(raw).match(/已(?:自动)?退回\s*[\d,]+\s*积分。/)?.[0] || '';
  const reason = formatGenerationReason(error);
  return refund && !reason.includes(refund) ? `${reason}${/[。！？.!?]$/.test(reason) ? '' : '。'}${refund}` : reason;
}
