import catalog from '../../backend/generation_error_catalog.json' with { type: 'json' };

// Admin surfaces keep original errors; these rules translate only user-facing reasons.
const rules = catalog.map(({ pattern, message }) => [new RegExp(pattern, 'i'), message]);
const accountRules = rules.filter((_, i) => catalog[i].account);
const moderation = /(?:输入内容|生成结果|内容)未通过即梦(?:内容)?审核[，, ]*(?:请调整提示词或参考素材)?[。.]?/;
const feedbackPrefix = '即梦反馈：';
const generic = /^(?:ok|success|error|failed?|generation failed|生成失败|未知错误|即梦官方未提供失败原因)[。.!]?$/i;

function extractReason(value, depth = 0) {
  if (depth > 8 || value == null) return '';
  if (Array.isArray(value)) return value.map(item => extractReason(item, depth + 1)).find(Boolean) || '';
  if (typeof value === 'object') {
    for (const key of ['fail_reason', 'failure_reason', 'error_message', 'data', 'result', 'reason', 'detail', 'message', 'error']) {
      const reason = extractReason(value[key], depth + 1);
      if (reason && !generic.test(reason)) {
        if (['message', 'error'].includes(key) && value.ret != null && String(value.ret) !== '0') return `api error: ret=${value.ret}, message=${reason}`;
        return reason;
      }
    }
    for (const item of Object.values(value)) {
      if (item && typeof item === 'object') {
        const reason = extractReason(item, depth + 1);
        if (reason) return reason;
      }
    }
    return '';
  }
  if (typeof value !== 'string') return '';
  const text = value.trim();
  try {
    const parsed = JSON.parse(text);
    if (parsed !== text) return extractReason(parsed, depth + 1);
  } catch { /* Older records contain prefixes and sometimes truncated JSON. */ }
  const embedded = text.match(/"(?:fail_reason|failure_reason|error_message)"\s*:\s*("(?:[^"\\]|\\.)*")/);
  if (embedded) {
    try { return JSON.parse(embedded[1]); } catch { /* Use plain text below. */ }
  }
  return text;
}

const labels = { model_version: '模型', video_resolution: '视频分辨率', resolution_type: '图片分辨率', duration: '时长', ratio: '画幅比例', prompt: '提示词', generate_num: '生成数量', image: '参考图片', images: '参考图片', video: '参考视频', audio: '参考音频', width: '宽度', height: '高度', first: '首帧图片', last: '尾帧图片', submit_id: '任务编号' };

function parameterError(message) {
  const match = message.match(/(?:--)?(model_version|video_resolution|resolution_type|duration|ratio|prompt|generate_num|images?|video|audio|width|height|first|last|submit_id)\b[\s=:]*(.*)/i);
  if (!match) return '';
  const label = labels[match[1].toLowerCase()];
  const detail = match[2];
  if (/required|must (?:be provided|not be empty)|is empty/i.test(detail)) return `缺少${label}，请补充后重试。`;
  if (/must be an? int(?:eger)?/i.test(detail)) return `${label}必须为整数，请调整后重试。`;
  if (/not supported|unsupported|invalid|must be|must .*between/i.test(detail)) {
    const range = detail.match(/(?:between|range[: ]|must be)\s*(\d+(?:\.\d+)?\s*(?:-|and|to)\s*\d+(?:\.\d+)?)/i)?.[1];
    return range ? `${label}超出允许范围（${range.replace(/and|to/g, '至')}），请调整后重试。` : `${label}不符合所选模型要求，请调整后重试。`;
  }
  return '';
}

function cleanReason(message) {
  return message
    .replace(/已(?:自动)?退回\s*[\d,]+\s*积分。/g, '')
    .replace(/[,，;；]?\s*logid\s*[=:]\s*[A-Za-z0-9_-]+/gi, '')
    .replace(/^(?:\d+ 个分镜生成失败，已成功 \d+ 个分镜。失败原因[：:]|(?:视频|图像|图片)?生成失败[：:]|即梦 CLI (?:命令|生成)失败[：:]|即梦生成失败[：:]|generation failed[：:]?)+/gi, '')
    .replace(/https?:\/\/[^\s"<>]+|(?:\/[\w.-]+){2,}|[A-Za-z]:[\\/][^\s"<>]+/g, '（内部路径已省略）')
    .split(/Traceback|\n\s*at /)[0].trim();
}

// Older tasks, cached cards and admin-owned runs can still carry the raw CLI
// envelope. A specific node rejection wins over its generic fail_reason.
function jimengFeedback(raw, reason) {
  if (/方舟|MiniMax|ComfyUI|泽西/i.test(reason)) return '';
  const text = typeof raw === 'string' ? raw : JSON.stringify(raw ?? '');
  const matches = [...text.matchAll(/"error_message"\s*:\s*("(?:[^"\\]|\\.)*")/g)];
  let detail = '';
  if (matches.length === 1) {
    try { detail = JSON.parse(matches[0][1]); } catch { /* incomplete old record */ }
  }
  if (!detail) {
    const lines = text.split('{', 1)[0].split(/\r?\n/);
    detail = lines.find((_, i) => i > 0 && moderation.test(lines[i - 1])) || '';
  }
  if (!detail && (reason.startsWith(feedbackPrefix) || /版权审核|第三方享有权利|涉及游戏\s*IP/i.test(reason))) {
    detail = reason.replace(/^即梦反馈：/, '');
  }
  detail = detail.replace(/已(?:自动)?退回\s*[\d,]+\s*积分。?/g, '').replace(/\s+/g, ' ')
    .replace(/[\s,，;；]*\b(?:log_?id|request_?id|invocation_?id)\s*[:=：].*/i, '').trim();
  if (!detail || detail.match(moderation)?.[0] === detail || generic.test(detail)) return '';
  if (!/[\u4e00-\u9fff]|copyright|intellectual property|reference image/i.test(detail) || /\b(?:log_?id|request_?id|invocation_?id|run_?id|thread_?id|project_?id|node_?id|user_?id|token|authorization|bearer|api[_-]?key|cookie|traceback)\b|https?:\/\/|(?:\/[\w.-]+){2,}|[A-Za-z]:[\\/]|[{}<>]/i.test(detail)) return '';
  const account = accountRules.find(([pattern]) => pattern.test(detail));
  return account?.[1] || feedbackPrefix + detail.slice(0, 1000);
}

export function formatGenerationReason(error) {
  const raw = error?.responseBody || error;
  const reason = extractReason(raw);
  const account = accountRules.find(([pattern]) => pattern.test(reason));
  if (account) return account[1];
  const feedback = jimengFeedback(raw, reason);
  if (feedback) return feedback;
  if (reason.match(moderation)?.[0] === reason) return '未通过即梦审核，平台未提供更具体的原因。';
  if (reason.includes('node writeback could not be confirmed')) return '即梦未能确认生成结果已写回画布，请先核对任务状态。';
  for (const [pattern, text] of rules) if (pattern.test(reason)) return text;
  const parameter = parameterError(reason);
  if (parameter) return parameter;
  const text = cleanReason(reason);
  if (!text || generic.test(text) || /^[{}]+$/.test(text)) return '即梦未提供具体失败原因，请联系管理员查询任务详情。';
  const api = text.match(/(?:api error:\s*)?(?:ret|code)\s*[=:]\s*([\w-]+).*?(?:message|msg)\s*[=:]\s*([^\n]+)/i);
  if (api) return `即梦返回错误 ${api[1]}：${api[2].slice(0, 180).trim()}`;
  // Keep new upstream identifiers traceable until an evidenced translation exists.
  return /[\u4e00-\u9fff]/.test(text) ? text.slice(0, 300) : `即梦返回的失败原因：${text.slice(0, 240)}`;
}

export function formatUserError(error, fallback = '操作失败，请稍后重试。') {
  const raw = error?.responseBody || error;
  const message = extractReason(raw);
  // This site could not be reached (api.js, desktop proxy). Jimeng was never involved.
  if (/当前网络连接不稳定，请检查网络后重试|^无法连接至后端服务/.test(message)) {
    return /超时/.test(message) ? '服务器响应超时，请检查网络后重试。' : '无法连接到服务器，请检查网络后重试。';
  }
  const refund = String(typeof raw === 'object' ? JSON.stringify(raw) : raw).match(/已(?:自动)?退回\s*[\d,]+\s*积分。/)?.[0] || '';
  const finish = text => refund && !text.includes(refund)
    ? `${text}${/[。！？.!?]$/.test(text) ? '' : '。'}${refund}` : text;
  if (!message) return finish(fallback);
  if (/连接临时中断.*自动重试/.test(message)) return finish('连接暂时中断，正在自动重试。');
  if (rules.some(([pattern]) => pattern.test(message)) || /即梦|dreamina|生成|fail_reason|api error|ret=|版权审核|第三方享有权利/i.test(message)) return finish(formatGenerationReason(raw));
  const businessRules = [
    [/积分不足|余额不足/i, '积分不足，请充值后重试。'],
    [/已取消|cancelled|canceled/i, '操作已取消。'],
    [/登录.*(?:过期|失效)|token.*expired|unauthorized|未登录/i, '登录已过期，请重新登录。'],
    [/invalid.*(?:password|credentials)|密码错误|邮箱或密码|账号或密码/i, '账号或密码错误，请重新输入。'],
    [/存在无效或无权访问的参考(?:图片|视频|音频)|参考(?:图片|视频|音频).*不存在或已失效/i, '部分参考素材已失效或不存在，请重新选择或上传后再试。'],
    [/permission|forbidden|无权|无权限/i, '暂无操作权限，请联系管理员。'],
    [/下载链接已过期|output link.*(?:invalid|expired)/i, '下载链接已过期，请刷新后重试。'],
    [/上传.*(?:异常|失败)/i, '素材上传失败，请稍后重试。'],
    [/下载.*失败|文件为空/i, '下载失败，请刷新后重试。'],
    [/failed to fetch/i, '网络连接异常，请稍后重试。'],
    [/输出文件夹不存在或已删除/, '输出文件夹不存在或已删除，请重新选择输出位置。'],
    [/文件夹不存在或已删除/, '文件夹不存在或已删除，请刷新文件夹列表。'],
    [/not found|不存在|找不到/i, '记录不存在或已删除，请刷新后重试。'],
  ];
  for (const [pattern, text] of businessRules) if (pattern.test(message)) return finish(text);
  if (message.length <= 300 && /[\u4e00-\u9fff]/.test(message) && !/traceback|stack|https?:|[{}<>]/i.test(message)) return finish(cleanReason(message));
  return finish(fallback);
}
