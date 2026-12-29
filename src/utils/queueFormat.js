function createSubmissionIdempotencyKey(prefix = 'agent') {
  try {
    if (globalThis.crypto?.randomUUID) return globalThis.crypto.randomUUID();
  } catch {
    // Restricted WebViews can expose randomUUID but deny access.
  }
  return `${prefix}-${Date.now()}-${Math.random().toString(36).slice(2)}`;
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

const PROVIDER_QUEUE_LABELS = {
  minimax: { name: 'MiniMax', upstream: '已受理', processing: '生成中', queued: '排队中' },
  ark: { name: '火山方舟', upstream: '已受理', processing: '生成中', queued: '排队中' },
  zexi: { name: '泽西', upstream: '已受理', processing: '生成中', queued: '排队中' },
  comfyui: { name: '本地 ComfyUI', upstream: '已领取', processing: '生成中', queued: '等待领取' },
};

function providerQueueLabels(queue) {
  return PROVIDER_QUEUE_LABELS[queue?.source] || null;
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
  providerQueueLabels,
  createSubmissionIdempotencyKey,
  formatProjectDuration,
  formatProjectTime,
  formatQueueEta,
  formatQueueNumber,
  formatQueuePosition,
  formatTaskSubmitTime,
  isOfficialQueueInfo,
};
