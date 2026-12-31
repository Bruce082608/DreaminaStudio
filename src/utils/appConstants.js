const agentStageLabels = {
  queued: '任务已进入队列',
  jimeng_dispatch: '正在提交视频生成任务',
  jimeng_queued: '视频任务正在站内排队',
  jimeng_waiting_external: '正在查询即梦官方排队',
  late_reconciliation: '已退款，正在后台回收即梦结果',
  jimeng_generating: '即梦 CLI 正在生成视频',
  jimeng_retrying: '上游繁忙，正在自动重试',
  minimax_queued: 'MiniMax 任务正在站内排队',
  minimax_waiting_external: 'MiniMax 已受理，正在排队生成',
  minimax_generating: 'MiniMax 正在生成视频',
  ark_queued: '方舟任务正在站内排队',
  ark_waiting_external: '方舟已受理，正在排队生成',
  ark_generating: '火山方舟正在生成视频',
  zexi_queued: '泽西任务正在站内排队',
  zexi_waiting_external: '泽西已受理，正在排队生成',
  zexi_generating: '泽西正在生成视频',
  local_waiting_worker: '等待本地 ComfyUI 领取任务',
  local_generating: '本地 ComfyUI 正在生成视频',
  provider_retrying: '生成服务繁忙，正在自动重试',
  manual_reconciliation: '提交结果待人工核对',
  manual_refunded: '核实未交付，积分已退回',
  result_ready: '正在整理视频结果',
  completed: '视频片段已全部返回',
  failed: '任务处理失败',
  cancelled: '已取消排队',
};

/** The stage label for a run, worded for images when the run makes images. */
function runStageLabel(stage, mediaType) {
  const label = agentStageLabels[stage] || stage || '';
  if (mediaType !== 'image') return label;
  return label.replace('视频片段', '图片').replaceAll('视频', '图片');
}

const AGENT_POLL_INTERVAL = 1200;
const AGENT_POLL_FALLBACK_INTERVAL = 15000;
const SUBMISSION_PAUSED_MESSAGE = '开发者正在进行网站测试，暂停任务提交功能，请耐心等待或联系客服。';
const REGISTRATION_CLOSED_MESSAGE = '新用户注册暂时关闭，请稍后再试或联系客服。';
const RECHARGE_CLOSED_MESSAGE = '充值功能暂时关闭，请稍后再试或联系客服。';

const runStatusLabels = {
  queued: '排队中',
  generating: '生成中',
  reconciling: '结果回收中',
  completed: '已完成',
  failed: '失败',
  cancelled: '已取消',
};

const activeRunStatuses = new Set(['queued', 'generating', 'reconciling']);

export {
  AGENT_POLL_FALLBACK_INTERVAL,
  AGENT_POLL_INTERVAL,
  RECHARGE_CLOSED_MESSAGE,
  REGISTRATION_CLOSED_MESSAGE,
  SUBMISSION_PAUSED_MESSAGE,
  activeRunStatuses,
  agentStageLabels,
  runStageLabel,
  runStatusLabels,
};
