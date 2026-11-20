export function formatBytes(bytes) {
  const value = Number(bytes) || 0;
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} KB`;
  const megabytes = value / (1024 * 1024);
  return `${megabytes >= 100 ? Math.round(megabytes) : megabytes.toFixed(1).replace(/\.0$/, '')} MB`;
}

export function resolutionLabel(value) {
  return String(value || '').replace(/k$/i, 'K');
}

// Month numbers and dates follow China time, like the server's month boundary.
export function chinaMonth(timestamp) {
  return new Intl.DateTimeFormat('zh-CN', { month: 'numeric', timeZone: 'Asia/Shanghai' })
    .format(new Date(timestamp * 1000));
}

export function formatJoinDate(timestamp) {
  if (!timestamp) return '';
  return new Intl.DateTimeFormat('zh-CN', { year: 'numeric', month: 'long', day: 'numeric' })
    .format(new Date(timestamp * 1000));
}
