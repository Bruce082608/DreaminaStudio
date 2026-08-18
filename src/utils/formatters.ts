export type TaskStatusTone = 'done' | 'failed' | 'active' | 'queued';

export interface TaskStatusMeta {
  label: string;
  tone: TaskStatusTone | string;
}

const vipLabels: Record<string, string> = {
  maestro: '高级会员 Maestro',
  premium: '高级会员',
  pro: 'Pro 会员',
  standard: '标准账号',
};

const statusMetaMap: Record<string, TaskStatusMeta> = {
  success: { label: '成功', tone: 'done' },
  fail: { label: '失败', tone: 'failed' },
  failed: { label: '失败', tone: 'failed' },
  running: { label: '生成中', tone: 'active' },
  processing: { label: '生成中', tone: 'active' },
  pending: { label: '等待中', tone: 'queued' },
};

export function formatDate(timestamp?: number | null): string {
  if (!timestamp) return '尚未登录';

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
  if (!Number.isFinite(number)) return String(value);
  return new Intl.NumberFormat('zh-CN').format(number);
}

export function formatCny(value: unknown): string {
  const number = Number(value);
  if (!Number.isFinite(number)) return `${value}元`;
  return Number.isInteger(number) ? `${number}元` : `${number.toFixed(2)}元`;
}

export function formatJimengVip(level?: string | null): string {
  return vipLabels[level ?? ''] || level || '未登录';
}

export function getJimengTaskStatusMeta(status?: string | null): TaskStatusMeta {
  return statusMetaMap[status ?? ''] || { label: status || '未知', tone: 'queued' };
}

export function compactSubmitId(submitId?: string | null): string {
  if (!submitId) return '无任务 ID';
  const value = String(submitId);
  if (value.length <= 18) return value;
  return `${value.slice(0, 8)}...${value.slice(-6)}`;
}

interface JimengTask {
  commerce_info?: {
    credit_count?: number;
    triplets?: Array<{ benefit_type?: string } | null>;
    triplet?: { benefit_type?: string };
  };
  result_json?: {
    videos?: Array<{
      width?: number;
      height?: number;
      duration?: number | string;
      fps?: number | string;
      format?: string;
    }>;
  };
  fail_reason?: string;
}

export function getJimengTaskCredit(task?: JimengTask | null): number {
  return task?.commerce_info?.credit_count ?? 0;
}

export function getJimengTaskBenefit(task?: JimengTask | null): string {
  const triplets = task?.commerce_info?.triplets;
  if (Array.isArray(triplets) && triplets.length > 0) {
    return triplets.map((item) => item?.benefit_type).filter(Boolean).join(' / ') || '未标记权益';
  }
  return task?.commerce_info?.triplet?.benefit_type || '未标记权益';
}

export function getJimengTaskVideoMeta(task?: JimengTask | null): string {
  const video = task?.result_json?.videos?.[0];
  if (!video) return task?.fail_reason || '暂无视频结果';

  const size = video.width && video.height ? `${video.width}x${video.height}` : '未知尺寸';
  const duration = Number.isFinite(Number(video.duration)) ? `${Number(video.duration).toFixed(1)}秒` : '未知时长';
  const fps = video.fps ? `${video.fps}fps` : '未知帧率';
  return `${size} · ${duration} · ${fps} · ${video.format || 'mp4'}`;
}
