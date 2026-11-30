export const REASONING_LEVELS = ['low', 'high', 'max'];

export function normalizeReasoning(value) {
  return REASONING_LEVELS.includes(value) ? value : 'high';
}

// Live draft estimate in the server's local units (about 1.5 per CJK character,
// 0.3 per ASCII character); the server's calibration scale converts it.
// Images are not counted: the server keeps room for them in every request.
export function estimateDraftTokens(text) {
  const chars = Array.from(String(text || ''));
  const nonAscii = chars.filter((char) => char.codePointAt(0) > 127).length;
  return Math.ceil(nonAscii * 1.5 + (chars.length - nonAscii) * 0.3);
}

export function composerContext(usage, text) {
  if (!usage) return null;
  const max = Number(usage.maxTokens);
  if (!(max > 0)) return null;
  const scale = Number(usage.scale) > 0 ? Number(usage.scale) : 1;
  const used = Math.max(0, Number(usage.usedTokens) || 0) + Math.ceil(estimateDraftTokens(text) * scale);
  return {
    used,
    max,
    window: Number(usage.windowTokens) || 0,
    reserved: Number(usage.reservedTokens) || 0,
    percent: Math.min(100, used / max * 100),
    calibrated: Boolean(usage.calibrated),
    samples: Math.max(0, Number(usage.calibrationSamples) || 0),
    omittedTurns: Math.max(0, Number(usage.omittedTurns) || 0),
  };
}

/** Tooltip text: how the number was obtained and what 100% means. */
export function contextTitle(context) {
  if (!context) return '正在读取上下文占用';
  const number = (value) => Math.round(value).toLocaleString('zh-CN');
  const lines = [
    `网站保留的对话历史预算为 ${number(context.max)} tokens。`,
    context.calibrated
      ? `已按最近 ${context.samples} 次实际用量校准，并留出 10% 余量。`
      : '暂无实际用量数据，当前按通用分词估算。回复一次后自动校准。',
    '达到 100% 后会自动省略较早的对话，最初的需求始终保留。',
  ];
  if (context.window > 0 && context.reserved > 0) {
    lines.splice(1, 0, `网站按 ${number(context.window)} tokens 规划，其中 ${number(context.reserved)} tokens 预留给回复、指令、工具和参考图。`);
  }
  if (context.omittedTurns > 0) {
    lines.push(`当前已省略较早的 ${context.omittedTurns} 轮对话；方案和镜头的最新进度可以让 AI 导演重新查询。`);
  }
  return lines.join('\n');
}

export function formatContextTokens(value) {
  return new Intl.NumberFormat('en-US', { notation: 'compact', maximumFractionDigits: 1 }).format(value);
}
