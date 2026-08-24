function createSubmissionIdempotencyKey() {
  if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  return `agent-${new Date().getTime()}-${String(Math.random()).slice(2)}`;
}

function formatQueueNumber(value) {
  return Number(value || 0).toLocaleString('zh-CN');
}

function formatQueueEta(seconds) {
  const value = Number(seconds || 0);
  if (value < 60) return '少于 1 分钟';
  return `${Math.ceil(value / 60).toLocaleString('zh-CN')} 分钟`;
}

function formatProjectTime(timestamp) {
  if (!timestamp) return '时间未知';
  return new Intl.DateTimeFormat('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  }).format(new Date(timestamp * 1000));
}

function formatTaskSubmitTime(timestamp) {
  if (!timestamp) return '时间未知';
  return new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(timestamp * 1000));
}

function formatProjectDuration(seconds) {
  const value = Number(seconds || 0);
  if (value >= 60 && value % 60 === 0) return `${value / 60} 分钟`;
  return `${value} 秒`;
}

function isOfficialQueueInfo(queue) {
  return Boolean(
    queue
    && (
      queue.source === 'jimeng_cli'
      || queue.source === 'jimeng_cli_upstream'
      || queue.phase === 'jimeng_official'
      || queue.phase === 'jimeng_official_upstream'
    )
  );
}

function formatQueuePosition(queue) {
  if (Number.isInteger(queue?.position) && queue.position > 0 && Number.isInteger(queue?.total)) {
    return `${formatQueueNumber(queue.position)}/${formatQueueNumber(queue.total)}`;
  }
  if (Number.isInteger(queue?.tasksAhead) && queue.tasksAhead >= 0) {
    return `前方 ${formatQueueNumber(queue.tasksAhead)} 个任务`;
  }
  return queue?.status === 'processing' ? '官方生成中' : '等待实时位置';
}

export {
  createSubmissionIdempotencyKey,
  formatProjectDuration,
  formatProjectTime,
  formatQueueEta,
  formatQueueNumber,
  formatQueuePosition,
  formatTaskSubmitTime,
  isOfficialQueueInfo,
};
