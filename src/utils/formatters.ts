export function formatDate(timestamp?: number | null): string {
  if (timestamp == null || timestamp === 0) return '尚未登录';

  return new Intl.DateTimeFormat('zh-CN', {
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).format(new Date(timestamp * 1000));
}

export function formatNumber(value: unknown, emptyLabel = '暂无数据'): string {
  if (value === null || value === undefined || value === '') return emptyLabel;
  const number = Number(value);
  if (Number.isFinite(number) === false) return String(value);
  return new Intl.NumberFormat('zh-CN').format(number);
}

export function formatCny(value: unknown): string {
  const number = Number(value);
  if (Number.isFinite(number) === false) return `${value}元`;
  return Number.isInteger(number) ? `${number}元` : `${number.toFixed(2)}元`;
}
